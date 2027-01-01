/** Market Pulse, un seul actif : son graphique, et les diagnostics repliés. */
import React, { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { AssetLogo } from "../AssetLogo";
import { candlesFreshness } from "../candlesClient";
import { baseOf, nativeDecimal, pairLabel, signedPct, utcTime } from "../format";
import { LiveStudies, type ChartStyle, type Cursor } from "../LiveStudies";
import { isInterval, type CandleBlock } from "../microContract";
import { carried, derivativesPath, INSTANT_PARAM, instantOf, INTERVAL_PARAM, PULSE_PATH, RETURN_KEY, VENUE_PARAM } from "../paths";
import { PositionsBlock } from "../PositionsBlock";
import { Quality } from "../Quality";
import { VENUE_LABEL } from "../radarContract";
import { session } from "../session";
import { useMarketSources } from "../sources";
import { useNewSpot, useSpot, type Spot } from "../studies/spot";
import { useTape, useTapeAssets, type TapeState } from "../tape/client";
import { TAPE_ASSETS, type Followed, type MicroTape } from "../tape/contract";
import { CandleTrades, FlowPanel, FlowViews, RecentTrades, ZonesPanel } from "../tape/FlowViews";
import { NOT_READ, Segments, stamp, toneOf, useScope, useSetting, VenueChoice } from "../tape/ui";
import { useHeld } from "./held";
import { MarketChoice } from "./MarketChoice";

const PANELS: [string, string][] = [["ensemble", "Achats et ventes"], ["ruban", "Ruban"], ["grosses", "Grosses transactions"], ["qualite", "Qualité"]];
const NO_CANDLES: CandleBlock = { rows: [], aggressorColours: false };

/** Pourquoi cette crypto est lue, et depuis quand. */
const FollowNote: React.FC<{ item: Followed }> = ({ item }) => <p className="mk-note mk-followed" role="note">
  Suivie grâce au Radar depuis {stamp(item.since_ms, Date.now())} UTC · n° {item.rank} à {utcTime(item.seen_ms)} UTC</p>;

/** Anciens panneaux de Microstructure. Rien n'est lu tant qu'ils restent repliés. */
const Diagnostics: React.FC<{ symbol: string; scope: ReturnType<typeof useScope>; tape: TapeState<MicroTape>; read: boolean; collected: boolean }> = ({ symbol, scope, tape, read, collected }) => {
  const [open, setOpen] = useState(scope.view !== PANELS[0][0]), [view, setView] = useState(scope.view);
  return <details className="mk-block mk-dv-lesson mk-pl-diag" open={open} onToggle={event => setOpen((event.target as HTMLDetailsElement).open)}><summary>Diagnostics</summary>
    {open && <><Segments label="Diagnostics" value={view} options={PANELS} onChange={setView} />
      {view === "qualite" ? <Quality symbol={symbol} /> : !collected ? <><p className="mk-missing">Transactions indisponibles · {read ? "lecture en cours" : `pas lues en ce moment. ${NOT_READ}`}</p><PositionsBlock symbol={symbol} /></>
        : view === "ensemble" ? <div className="mk-panels">{tape.kind === "ready" ? <><FlowPanel doc={tape.doc}><VenueChoice scope={scope} /></FlowPanel><ZonesPanel doc={tape.doc} /></> : <p className="mk-missing">{tape.kind === "loading" ? "Lecture…" : tape.detail}</p>}<RecentTrades scope={scope} /><PositionsBlock symbol={symbol} /></div>
          : <FlowViews scope={{ ...scope, view }} tape={tape} />}</>}</details>;
};

/** Même bougie dans Dérivés : celle qu'on a choisie, sinon le direct. */
const Onward: React.FC<{ symbol: string; cursor: Spot<Cursor | null> }> = ({ symbol, cursor }) => {
  const at = useSpot(cursor), { pathname } = useLocation(), [params] = useSearchParams(), search = carried(params.toString(), { [INSTANT_PARAM]: at?.picked ? String(at.at) : null });
  return <Link className="mk-cta" to={derivativesPath(symbol) + search} onClick={() => session.set(RETURN_KEY, pathname.slice(PULSE_PATH.length) + (params.size ? `?${params}` : ""))}>{at?.picked ? `Ouvrir cette bougie dans Dérivés` : `Voir ${baseOf(symbol)} dans Dérivés`}</Link>;
};

export const AssetPulse: React.FC<{ symbol: string }> = ({ symbol }) => {
  const { useMicro } = useMarketSources(), [params] = useSearchParams(), asked = params.get(INTERVAL_PARAM), interval = isInterval(asked) ? asked : "5m";
  const scope = useScope(symbol, PANELS.map(([key]) => key)), source = scope.source, state = useMicro(symbol, interval);
  const assets = useTapeAssets(), follow = assets.followed.find(item => item.symbol === symbol);
  // Les cryptos fixes n'attendent pas la liste ; une autre est donnée pour lue seulement si le serveur la nomme.
  const collected = assets.symbols.includes(symbol) || TAPE_ASSETS.includes(symbol), read = collected || assets.loading;
  const tape = useTape("micro", collected ? { symbol, source, interval } : null), past = useTape("history", collected ? { symbol, source, interval } : null);
  const [opened, setOpened] = useState<{ from: number; step: number } | null>(null), [style, setStyle] = useSetting<ChartStyle>("pulse.actif.style", "candles"), cursor = useNewSpot<Cursor | null>(null);
  useEffect(() => { window.scrollTo(0, 0); }, [symbol]);
  const doc = state.kind === "ready" ? state.doc : null, fresh = state.kind === "ready" ? state.freshness : undefined, line = fresh && candlesFreshness(fresh);
  const flow = tape.kind === "ready" ? tape.doc : undefined, candles = doc?.candles.ok ? doc.candles.value : undefined;
  // Bougies absentes du classement : le graphique garde le prix de l'exchange de référence des transactions, et le dit.
  const ready = candles ? { candles, venue: doc!.venue as string, interval } : state.kind !== "loading" && flow?.interval === interval ? { candles: NO_CANDLES, venue: flow.reference as string, interval } : null;
  const shown = useHeld(ready, `${symbol}|${source}`, state.kind === "loading" || tape.kind === "loading"), day = doc?.change_24h_pct.ok ? signedPct(doc.change_24h_pct.value) : null;
  return <div className="mk-micro" data-testid="pulse-actif">
    <div className="mk-micro-head"><AssetLogo base={baseOf(symbol)} />
      <div><h2 className="mk-sr">{pairLabel(symbol)}</h2><MarketChoice symbol={symbol} others={assets.symbols} /><small>{doc?.venue ? `${VENUE_LABEL[doc.venue]} · ` : ""}Perpétuel</small></div>
      <div className="mk-micro-price"><strong>{doc?.price ? nativeDecimal(doc.price.value) : "—"}</strong>
        <small>{fresh && line?.warn ? <span className="mk-old-price">prix de {utcTime(fresh.price_minute_ms)} UTC</span> : day === null ? "24 h indisponible" : <><b className="mk-change" data-dir={toneOf(doc!.change_24h_pct.ok ? doc!.change_24h_pct.value : 0)}>{day}</b> sur 24 h</>}</small></div></div>
    {follow && <FollowNote item={follow} />}
    {state.kind === "unavailable" && <div className={shown ? "mk-gap" : "mk-block"} role="status"><strong>{state.title}</strong><p>{state.detail}{shown && ` Prix de ${VENUE_LABEL[shown.venue as keyof typeof VENUE_LABEL] ?? shown.venue}, lus avec les transactions.`}</p></div>}
    {state.kind === "loading" && !shown && <p className="mk-state mk-chart-wait" role="status">Lecture des bougies…</p>}
    {shown && <section className="mk-block fp-one-block" aria-label="Bougies">
      <LiveStudies symbol={symbol} interval={shown.interval} candles={shown.candles} source={source} venue={shown.venue} flow={flow} past={past.kind === "ready" ? past.doc : undefined} interrupted={tape.kind === "ready" && tape.interrupted}
        settings={{ steps: [1, 5, 15, 30, 60], styles: ["candles", "line"], style, onStyle: setStyle, memory: `pulse|${symbol}`, at: instantOf(params), onCursor: cursor.set }}
        onInterval={next => scope.set(INTERVAL_PARAM, next)} onSource={next => { setOpened(null); scope.set(VENUE_PARAM, next === "ALL" ? null : next); }} onTrades={(from, step) => setOpened({ from, step })} />
      {line && <p className="mk-note" data-warn={line.warn} role="status">{line.text}</p>}
      {tape.kind === "unavailable" && <p className="mk-missing">{tape.detail}</p>}</section>}
    {!collected && !assets.loading && <p className="mk-note">Transactions pas lues en ce moment. {NOT_READ}</p>}
    {opened && <CandleTrades key={opened.from} scope={scope} from={opened.from} to={opened.from + opened.step} onClose={() => setOpened(null)} />}
    <Onward symbol={symbol} cursor={cursor} />
    <Diagnostics symbol={symbol} scope={scope} tape={tape} read={read} collected={collected} />
  </div>;
};
