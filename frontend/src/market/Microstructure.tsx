import { Quality } from "./Quality";
import React, { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams, Navigate } from "react-router-dom";
import { AssetLogo } from "./AssetLogo";
import { candlesFreshness } from "./candlesClient";
import { LiveStudies } from "./LiveStudies";
import { CandleChart } from "./CandleChart";
import { Choice } from "./Choice";
import { baseOf, nativeDecimal, pairLabel, shortAmount, signedAmount, signedPct, utcTime } from "./format";
import { Icon } from "./icons";
import { INTERVAL_LABEL, INTERVALS, isInterval, type CandleBlock, type LargeTrade, type MicroDoc, type Sourced, type ZoneBlock } from "./microContract";
import { DEFAULT_PAIR, INTERVAL_PARAM, VENUE_PARAM, microPath, validPair } from "./paths";
import { PositionsBlock } from "./PositionsBlock";
import { VENUE_LABEL } from "./radarContract";
import { useMarketSources } from "./sources";
import { useTape, useTapeAssets, type TapeState } from "./tape/client";
import { TAPE_ASSETS, type Followed, type MicroTape } from "./tape/contract";
import { CandleTrades, FlowPanel, FlowViews, RecentTrades, ZonesPanel } from "./tape/FlowViews";
import { NOT_READ, ScopeBar, stamp, SubTabs, useScope, VenueChoice } from "./tape/ui";

const toneOf = (text: string) => text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
const Signed: React.FC<{ text: string }> = ({ text }) => <b className="mk-change" data-dir={toneOf(text)}>{text}</b>;
const value = <T,>(source: Sourced<T>) => source.ok ? source.value : undefined;
const Missing: React.FC<{ title: string; reason: string }> = ({ title, reason }) =>
  <section className="mk-block"><h3>{title}</h3><p className="mk-missing">Indisponible · {reason}</p></section>;

const Panels: React.FC<{ doc: MicroDoc; demo: boolean }> = ({ doc, demo }) => {
  const flow = value(doc.flow), zones = value(doc.zones);
  return <><div className="mk-panels">
    <PositionsBlock symbol={doc.symbol} />
    {flow ? <section className="mk-block" aria-label={`Flux exécuté sur ${flow.minutes} minutes`}>
      <header><h3>Flux exécuté · {flow.minutes} min</h3><b>{shortAmount(flow.total_usdt)} USDT</b></header>
      <div className="mk-flow" aria-hidden="true">
        {([["buy", flow.buy_pct], ["sell", flow.sell_pct], ["unknown", flow.unknown_pct]] as const).filter(([, pct]) => pct > 0).map(([side, pct]) =>
          <span key={side} data-side={side} style={{ width: `${pct}%` }}>{pct >= 5 ? `${pct}\u00a0%` : ""}</span>)}
      </div>
      <ul className="mk-legend"><li data-side="buy">{flow.buy_pct}&nbsp;% achats</li><li data-side="sell">{flow.sell_pct}&nbsp;% ventes</li><li data-side="unknown">{flow.unknown_pct}&nbsp;% inconnu</li></ul>
      <dl><div><dt>Delta classé</dt><dd><Signed text={`${signedAmount(flow.delta_usdt)} USDT`} /></dd></div>
        <div><dt>Prix</dt><dd><Signed text={signedPct(flow.price_change_pct)} /></dd></div></dl>
    </section> : <Missing title="Flux exécuté · 15 min" reason={doc.flow.ok ? "" : doc.flow.reason} />}
    {zones ? <section className="mk-block" aria-label="Zones de fort volume">
      <h3>Zones de fort volume · {zones.minutes === 60 ? "1 h" : `${zones.minutes} min`}</h3>
      <ul className="mk-zones">{zones.rows.map(z => <li key={z.low}><span>{nativeDecimal(String(z.low))} – {nativeDecimal(String(z.high))}</span><span>{shortAmount(z.volume_usdt)} USDT</span></li>)}</ul>
    </section> : <Missing title="Zones de fort volume · 1 h" reason={doc.zones.ok ? "" : doc.zones.reason} />}
    {!demo && !doc.largeTrades.ok && <Missing title="Grosses transactions" reason={doc.largeTrades.reason} />}
    </div>
    <p className="mk-info mk-micro-info"><Icon name="info" size={16} />Volumes exécutés{demo ? " · Données simulées" : ""}</p>
  </>;
};

export const Microstructure: React.FC = () => {
  const { symbol } = useParams();
  const [params, setParams] = useSearchParams();
  useEffect(() => { window.scrollTo(0, 0); }, [symbol]);
  if (!validPair(symbol)) return <Navigate to={microPath(DEFAULT_PAIR)} replace />;
  const asked = params.get(INTERVAL_PARAM);
  const interval = isInterval(asked) ? asked : "5m";
  return <MicroPair key={symbol} symbol={symbol} interval={interval} onInterval={next =>
    setParams(previous => { const query = new URLSearchParams(previous); query.set(INTERVAL_PARAM, next); return query; }, { replace: true })} />;
};

const VIEWS: [string, string][] = [["ensemble", "Vue d’ensemble"], ["ruban", "Ruban"], ["grosses", "Grosses transactions"]];

/** Bulles : les cinq plus grosses exécutions des bougies affichées, à l'heure de leur bougie. */
export function bubblesOf(candles: CandleBlock | undefined, tape: MicroTape | undefined): LargeTrade[] {
  if (!candles || !tape) return [];
  const index = new Map(candles.rows.map((row, i) => [row.open_ms, i]));
  return tape.bars.flatMap(bar => bar.big && index.has(bar.at) ? [{ index: index.get(bar.at)!, side: bar.big[3] ? "buy" as const : "sell" as const, volume_usdt: bar.big[2] }] : [])
    .sort((a, b) => b.volume_usdt - a.volume_usdt).slice(0, 5);
}
const zonesOf = (tape: MicroTape | undefined): ZoneBlock | undefined => tape && { minutes: 60, rows: tape.zones.rows.map(zone => ({
  low: zone.level * tape.zones.step, high: (zone.level + 1) * tape.zones.step, volume_usdt: zone.buy + zone.sell, side: zone.buy >= zone.sell ? "buy" : "sell" })) };

/** Pourquoi cette crypto est lue, et depuis quand. */
const FollowNote: React.FC<{ item: Followed }> = ({ item }) => <p className="mk-note mk-followed" role="note">
  Suivie grâce au Radar depuis {stamp(item.since_ms, Date.now())} UTC · n° {item.rank} à {utcTime(item.seen_ms)} UTC</p>;

const LivePanels: React.FC<{ symbol: string; tape: TapeState<MicroTape>; scope: ReturnType<typeof useScope>; read: boolean }> = ({ symbol, tape, scope, read }) => <div className="mk-panels">
  {tape.kind === "ready" ? <><FlowPanel doc={tape.doc}><VenueChoice scope={scope} /></FlowPanel><ZonesPanel doc={tape.doc} /><RecentTrades scope={scope} /></>
    : <Missing title="Flux, zones et transactions" reason={!read ? `pas lus en ce moment. ${NOT_READ}` : tape.kind === "loading" ? "lecture en cours" : tape.detail} />}
  <PositionsBlock symbol={symbol} /></div>;

const MicroPair: React.FC<{ symbol: string; interval: (typeof INTERVALS)[number]; onInterval: (value: string) => void }> = ({ symbol, interval, onInterval }) => {
  const { demo, useMicro, useRadar } = useMarketSources();
  const state = useMicro(symbol, interval);
  const scope = useScope(symbol, VIEWS.map(([key]) => key));
  const assets = useTapeAssets(!demo), follow = assets.followed.find(item => item.symbol === symbol);
  // Les cryptos fixes n'attendent pas la liste ; une autre est donnée pour lue seulement si le serveur la nomme.
  const collected = !demo && (assets.symbols.includes(symbol) || TAPE_ASSETS.includes(symbol));
  const read = collected || (!demo && assets.loading);
  const tape = useTape("micro", collected ? { symbol, source: scope.source, interval } : null);
  const flow = tape.kind === "ready" ? tape.doc : undefined;
  const [opened, setOpened] = useState<{ from: number; step: number } | null>(null);
  const radar = useRadar();
  const navigate = useNavigate();
  const doc = state.kind === "ready" ? state.doc : null;
  const fresh = state.kind === "ready" ? state.freshness : undefined;
  const freshLine = fresh && candlesFreshness(fresh);
  const listed = radar.kind === "ready" ? radar.doc.rows.filter(row => demo || row.status === "RANKED").map(row => row.symbol) : [];
  const pairs = listed.includes(symbol) ? listed : [symbol, ...listed];
  const candles = doc ? value(doc.candles) : undefined;
  const day = doc ? value(doc.change_24h_pct) : undefined;
  const bubbles = demo ? undefined : bubblesOf(candles, flow);
  const [advanced, setAdvanced] = useState<boolean | null>(null);
  const studies = !demo && !!candles?.rows.length && (advanced ?? (collected && tape.kind !== "unavailable"));
  // 2026-12-28 (Mathieu) : le passé public de l'actif (prix et volume de l'exchange des bougies) prolonge le graphique V3.
  // Il n'est lu que pendant que ce graphique est affiché.
  const history = useTape("history", collected && studies && scope.view === "ensemble" ? { symbol, source: scope.source, interval } : null);
  const tabs = !demo && <SubTabs label="Vues de microstructure" views={VIEWS} current={scope.view} />;
  if (!demo && scope.view !== "ensemble") return <div className="mk-micro" data-testid="microstructure">
    <ScopeBar scope={scope} path={microPath} interval={false} />{tabs}
    {collected ? <FlowViews scope={scope} tape={tape} /> : <LivePanels symbol={symbol} tape={tape} scope={scope} read={read} />}</div>;
  return <div className="mk-micro" data-testid="microstructure">
    <div className="mk-micro-head">
      <AssetLogo base={baseOf(symbol)} />
      <div><h2 className="mk-sr">{pairLabel(symbol)}</h2>
        <Choice name="Paire" value={symbol} className="mk-pair-choice" options={pairs.map(pair => ({ value: pair, label: pairLabel(pair) }))}
          onChange={pair => { if (pair !== symbol) navigate(`${microPath(pair)}?${INTERVAL_PARAM}=${interval}`, { replace: true }); }} />
        <small>{doc?.venue ? `${VENUE_LABEL[doc.venue]} · ` : ""}Perpétuel</small></div>
      <div className="mk-micro-price"><strong>{doc?.price ? nativeDecimal(doc.price.value) : "—"}</strong>
        <small>{fresh && freshLine?.warn ? <span className="mk-old-price">prix de {utcTime(fresh.price_minute_ms)} UTC</span> : day === undefined ? "24 h indisponible" : <><Signed text={signedPct(day)} /> <span data-dir={toneOf(signedPct(day))} className="mk-change">sur 24 h</span></>}</small></div>
    </div>
    {follow && <FollowNote item={follow} />}
    {tabs}
    {!demo && !!candles?.rows.length && <div className="mk-intervals" aria-label="Affichage du graphique">
      <button type="button" className="mk-interval" aria-pressed={studies} onClick={() => setAdvanced(true)}>Indicateurs V3</button>
      <button type="button" className="mk-interval" aria-pressed={!studies} onClick={() => setAdvanced(false)}>Classique</button>
    </div>}
    {studies && candles ? <>
      <LiveStudies symbol={symbol} interval={interval} candles={candles} source={scope.source}
        venue={doc?.venue ?? "—"} flow={flow} past={history.kind === "ready" ? history.doc : undefined} interrupted={tape.kind === "ready" && tape.interrupted}
        onInterval={onInterval} onSource={next => { setOpened(null); scope.set(VENUE_PARAM, next === "ALL" ? null : next); }}
        onTrades={(from, step) => setOpened({ from, step })} />
      {freshLine && <p data-warn={freshLine.warn} role="status">{freshLine.text}</p>}
      {tape.kind === "unavailable" && <p className="mk-missing">{tape.detail}</p>}
    </> : <section className="mk-block mk-chart-block" aria-label="Bougies">
      <div className="mk-intervals" role="group" aria-label="Intervalle des bougies">{INTERVALS.map(item =>
        <button type="button" key={item} className="mk-interval" aria-pressed={item === interval} disabled={state.kind === "unavailable"} onClick={() => onInterval(item)}><span>{INTERVAL_LABEL[item]}</span></button>)}</div>
      {state.kind === "loading" && <p className="mk-state mk-chart-wait" role="status">Lecture des bougies…</p>}
      {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>{state.title}</strong><p>{state.detail}</p></div>}
      {doc && (candles ? <>
        <CandleChart key={interval} block={candles} price={doc.price?.value ?? null} zones={demo ? value(doc.zones) : zonesOf(flow)} trades={demo ? value(doc.largeTrades) : bubbles}
          onTrade={demo || !candles.step_ms ? undefined : index => setOpened({ from: candles.rows[index].open_ms, step: candles.step_ms! })}
          label={`Bougies ${INTERVAL_LABEL[interval]} de ${pairLabel(symbol)}, volumes exécutés en USDT sous les prix`}
          footer={freshLine && <p data-warn={freshLine.warn} role="status">{freshLine.text}</p>} />
        <ul className="mk-legend"><li data-side="buy">{candles.aggressorColours ? "Achats agressifs" : "Bougie en hausse"}</li><li data-side="sell">{candles.aggressorColours ? "Ventes agressives" : "Bougie en baisse"}</li></ul>
      </> : <p className="mk-missing">Bougies indisponibles · {doc.candles.ok ? "" : doc.candles.reason}</p>)}
    </section>}
    {opened && <CandleTrades key={opened.from} scope={scope} from={opened.from} to={opened.from + opened.step} onClose={() => setOpened(null)} />}
    {!studies && (demo ? doc && <Panels doc={doc} demo={demo} /> : (doc || state.kind === "unavailable") && <LivePanels symbol={symbol} tape={tape} scope={scope} read={read} />)}
    {!demo && <Quality key={symbol} symbol={symbol} />}
    <button type="button" className="mk-cta" disabled aria-describedby="mk-alert-reason"><Icon name="alert" size={22} />Créer une alerte de prix</button>
    <p className="mk-cta-reason" id="mk-alert-reason">Indisponible : l’application est en lecture seule.</p>
  </div>;
};
