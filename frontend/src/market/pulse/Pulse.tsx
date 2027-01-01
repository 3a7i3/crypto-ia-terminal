/** Market Pulse, vue globale : un seul graphique des huit actifs, et la lecture de la bougie choisie. */
import React, { useEffect, useMemo } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { nativeDecimal, signedPct } from "../format";
import { StudyChart, type ChartBar, type ChartData, type ChartStyle, type Cursor } from "../LiveStudies";
import { isInterval } from "../microContract";
import { carried, derivativesPath, INSTANT_PARAM, INTERVAL_PARAM, RETURN_KEY, WEIGHTS_PARAM } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { session } from "../session";
import { useNewSpot, useSpot, type Spot } from "../studies/spot";
import { dayOf, spanText } from "../studies/view";
import { NBSP, px, Segments, stamp, usd, useSetting } from "../tape/ui";
import { usePulse, type PulseState } from "./client";
import { isWeights, WEIGHTS, type PulseBar, type PulseDoc } from "./contract";
import { MarketChoice } from "./MarketChoice";
import { useHeld } from "./held";

const REASON: Record<string, string> = { FILE_MISSING: "aucune bougie publiée", FILE_INVALID: "fichier illisible", SOURCE_CHANGED: "lu maintenant sur un autre exchange", LATE: "en retard", MINUTE_MISSING: "minute manquante",
  ANCHOR_MISSING: "prix de départ de la base manquant", WEIGHT_UNKNOWN: "poids inconnu" };
const reasonsOf = (reasons: Record<string, string>) => Object.entries(reasons).map(([asset, why]) => `${asset} : ${REASON[why] ?? why}`).join(" · ");

/** Bougies du graphique commun. Une valeur inconnue reste vide, à sa place. */
export function pulseInput(doc: PulseDoc): ChartData {
  const bars = doc.bars.map((bar, i): ChartBar => ({
    t: bar.start_ms, o: bar.ohlc?.[0] ?? null, h: bar.ohlc?.[1] ?? null, l: bar.ohlc?.[2] ?? null, c: bar.ohlc?.[3] ?? null, pv: null,
    a: null, b: null, v: bar.volume_usdt, d: null, partial: bar.volume_usdt === null && bar.volume_read_usdt > 0 ? { a: null, v: bar.volume_read_usdt, d: null } : null, n: null, big: null,
    gaps: [], pending: false, approx: false, archive: false, hasTrades: false,
    up: bar.up, down: bar.down, flat: bar.flat, unknown: bar.unknown, tag: bar.leader ?? undefined, cut: i > 0 && doc.bars[i - 1].base_ms !== bar.base_ms,
  }));
  return { bars, step: doc.step_ms / 60_000, reference: doc.basket.id, source: "ALL" };
}

const FLOW = "Le panier n’a pas les achats et les ventes séparés. Choisis un actif.";
const LEVELS = "L’indice n’est pas un prix échangé : aucun volume ne correspond à ces niveaux.";
const RANGE = "À 1 min, le haut et le bas de l’indice ne sont pas connus : seules l’ouverture et la clôture le sont.";
const NEEDS_FLOW = ["delta", "cvd", "trades", "norm", "speed", "div", "big", "impact"], NEEDS_PRICE = ["vwap", "vp", "zones"];
const NEEDS_RANGE = ["alpha", "fvg", "ob", "bos", "sweep", "sr", "cmf", "kc", "ichi", "st", "mfi", "ttm", "adx", "atr", "stoch", "cci", "will", "don", "psar"];
export const pulseBlocked = (interval: string) => (id: string): string | null =>
  NEEDS_FLOW.includes(id) ? FLOW : NEEDS_PRICE.includes(id) ? LEVELS : id === "daily" ? "La veille entière n’est pas dans les 24 h lues." : interval === "1m" && NEEDS_RANGE.includes(id) ? RANGE : null;

const points = (value: number) => `${value > 0 ? "+" : value < 0 ? "\u2212" : ""}${nativeDecimal(Math.abs(value).toFixed(3))}`;
const tone = (value: number | null) => value === null || value === 0 ? "flat" : value > 0 ? "up" : "down";

const Detail: React.FC<{ doc: PulseDoc; bar: PulseBar; picked: boolean }> = ({ doc, bar, picked }) => {
  const { search } = useLocation(), assets = doc.basket.instruments, all = assets.length;
  const order = assets.map((asset, i) => ({ asset, value: bar.contributions_pts[i] })).sort((a, b) => Math.abs(b.value ?? 0) - Math.abs(a.value ?? 0));
  const to = (asset: string) => derivativesPath(`${asset}_USDT`) + carried(search, { [INTERVAL_PARAM]: doc.interval, [INSTANT_PARAM]: String(bar.start_ms) });
  const rate = bar.ohlc ? (bar.ohlc[3] / bar.ohlc[0] - 1) * 100 : null;
  return <div className="mk-pl-detail" data-testid="bougie-pulse">
    <p className="mk-pl-when"><b>{picked ? "Bougie choisie" : "Dernière bougie"}</b> <span>{spanText(bar.start_ms, bar.end_ms)}</span></p>
    {bar.ohlc ? <p className="mk-pl-ohlc">{(["O", "H", "B", "C"] as const).map((name, i) => <span key={name}>{name} <b>{nativeDecimal(bar.ohlc![i].toFixed(3))}</b></span>)}<b className="mk-change" data-dir={tone(rate)}>{signedPct(rate!, 3)}</b></p>
      : <p className="mk-pl-ohlc">Indice inconnu sur cette bougie</p>}
    <dl className="mk-measures mk-pl-tiles">
      <div><dt>Volume</dt><dd><b>{bar.volume_usdt === null ? `≥ ${usd(bar.volume_read_usdt)}` : usd(bar.volume_usdt)}{NBSP}USDT</b></dd></div>
      <div><dt>En hausse</dt><dd><b>{bar.up} sur {all}</b><small>{bar.down} en baisse{bar.flat > 0 && `, ${bar.flat} stable${bar.flat > 1 ? "s" : ""}`}{bar.unknown > 0 && `, ${bar.unknown} inconnu${bar.unknown > 1 ? "s" : ""}`}</small></dd></div>
      <div><dt>Top 3 du volume</dt><dd><b>{bar.top3_share_pct === null ? "—" : `${nativeDecimal(bar.top3_share_pct.toFixed(1))}${NBSP}%`}</b><small>{bar.top3.length ? bar.top3.join(", ") : "volume incomplet"}</small></dd></div>
    </dl>
    <p className="mk-pl-cover" data-warn={bar.usable < all || undefined}>Couverture {bar.usable} sur {all}{bar.usable < all && ` · ${reasonsOf(bar.reasons)}`}{bar.corrected_ms !== null && ` · correction vue à ${stamp(bar.corrected_ms, doc.served_ms)} UTC`}</p>
    <h3>Contribution de chaque actif, en points</h3>
    <ul className="mk-pl-parts" aria-label="Contributions">{order.map(({ asset, value }) => <li key={asset}>
      <Link to={to(asset)} onClick={() => session.set(RETURN_KEY, search)} aria-label={`${asset} ${value === null ? "inconnue" : points(value)}, ouvrir dans Dérivés à la même heure`}>
        <span>{asset}</span><b className="mk-change" data-dir={tone(value)}>{value === null ? "—" : points(value)}</b><i aria-hidden="true">↗</i></Link></li>)}</ul>
    <p className="mk-note">Touche un actif pour l’ouvrir dans Dérivés, sur la même bougie.</p>
  </div>;
};
const Reading: React.FC<{ doc: PulseDoc; cursor: Spot<Cursor | null> }> = ({ doc, cursor }) => {
  const at = useSpot(cursor), bar = (at && doc.bars.find(item => item.start_ms === at.at)) ?? [...doc.bars].reverse().find(item => item.ohlc) ?? doc.bars[doc.bars.length - 1];
  return bar ? <Detail doc={doc} bar={bar} picked={!!at?.picked && at.at === bar.start_ms} /> : null;
};

/** Un seul avertissement, court : lecture coupée, en retard, ou actif manquant sur la dernière bougie. */
const Warning: React.FC<{ state: Extract<PulseState, { kind: "ready" }> }> = ({ state }) => {
  const { doc } = state, last = doc.bars[doc.bars.length - 1], faults = Object.fromEntries(doc.sources.filter(row => row.fault).map(row => [row.asset, row.fault!])), missing = { ...last?.reasons, ...faults };
  const text = state.interrupted ? "Connexion interrompue : dernières valeurs reçues" : Object.keys(missing).length ? `Couverture partielle · ${reasonsOf(missing)}` : state.late ? "Lecture en retard" : !last ? "Aucune bougie calculée" : null;
  return text && <p className="mk-gap" role="status">{text}</p>;
};

const About: React.FC<{ doc: PulseDoc }> = ({ doc }) => {
  const { basket } = doc, base = basket.bases[basket.bases.length - 1];
  return <details className="mk-block mk-dv-lesson mk-pl-about"><summary>Comprendre ces données</summary>
    <ul><li>Panier {basket.id}, version {basket.version} : {basket.instruments.length} contrats perpétuels, toujours les mêmes. Ce n’est pas tout le marché.</li>
      {base && <li>Base 100 le {dayOf(base.at_ms)}/{new Date(base.at_ms).getUTCFullYear()} à 00:00 UTC, chaque lundi. Les poids sont figés à cet instant{doc.weights === "equal" ? ", égaux pour tous." : ", selon le volume des 24 h d’avant."}{base.retrospective && " Cette base précède la création du panier : elle décrit le passé, elle ne prouve rien."}</li>}
      <li>Haut et bas : extrêmes des prix lus à la même minute sur les huit actifs. Ce ne sont pas des mèches de transactions.{doc.interval === "1m" && " À 1 min, seules l’ouverture et la clôture sont connues."}</li>
      <li>Le nom posé sur une bougie est l’actif qui a le plus pesé sur son mouvement. Ce n’est ni la cause, ni le premier à avoir bougé.</li>
      <li>Si un seul actif manque, la bougie reste vide : les autres ne prennent pas son poids.</li></ul>
    <div className="mk-scroll" tabIndex={0} role="region" aria-label="Sources du panier"><table className="mk-table"><thead><tr><th scope="col">Actif</th><th scope="col">Exchange</th><th scope="col">Poids</th><th scope="col">Prix de base</th></tr></thead>
      <tbody>{doc.sources.map((row, i) => <tr key={row.asset}><td>{row.asset}</td><td>{VENUE_LABEL[row.venue]}</td><td>{base?.weights[i] == null ? "—" : `${nativeDecimal((base.weights[i]! * 100).toFixed(1))}${NBSP}%`}</td><td>{base?.prices[i] == null ? "—" : px(Number(base.prices[i]))}</td></tr>)}</tbody></table></div></details>;
};

export const Pulse: React.FC = () => {
  const [params, setParams] = useSearchParams(), asked = params.get(INTERVAL_PARAM), weighted = params.get(WEIGHTS_PARAM);
  const interval = isInterval(asked) ? asked : "5m", weights = isWeights(weighted) ? weighted : "equal";
  const live = usePulse(interval, weights), held = useHeld(live.kind === "ready" ? live : null, "pulse", live.kind === "loading"), doc = held?.doc ?? null;
  const [style, setStyle] = useSetting<ChartStyle>("pulse.style", "candles");
  const cursor = useNewSpot<Cursor | null>(null), data = useMemo(() => doc && pulseInput(doc), [doc]);
  const set = (name: string, value: string | null) => setParams(previous => { const next = new URLSearchParams(previous); if (value === null) next.delete(name); else next.set(name, value); return next; }, { replace: true });
  useEffect(() => { window.scrollTo(0, 0); }, []);
  const last = doc && [...doc.bars].reverse().find(bar => bar.ohlc), base = doc?.basket.bases[doc.basket.bases.length - 1];
  return <div className="mk-micro" data-testid="pulse">
    <div className="mk-micro-head"><div><h2 className="mk-sr">Market Pulse, tout le marché</h2>
      <MarketChoice symbol={null} basket={doc?.basket.instruments} /><small>{doc ? `${doc.basket.instruments.length} contrats perpétuels` : "Contrats perpétuels"}</small></div>
      <div className="mk-micro-price"><strong>{last ? nativeDecimal(last.ohlc![3].toFixed(3)) : "—"}</strong><small>{base ? `base 100 le ${dayOf(base.at_ms)}` : "indice"}</small></div></div>
    {held && live.kind !== "unavailable" && <Warning state={held} />}
    {live.kind === "unavailable" ? <div className="mk-block" role="status"><h3>Market Pulse indisponible</h3><p className="mk-missing">{live.detail}</p></div>
      : !doc || !data ? <p className="mk-state mk-chart-wait" role="status">Lecture du marché…</p>
      : <section className="mk-block fp-one-block mk-pl-block" aria-label="Graphique du marché">
        <StudyChart data={data} remember="pulse.indicateurs" start={[]} onInterval={value => set(INTERVAL_PARAM, value)} testId="graphique-pulse"
          settings={{ steps: [1, 5, 15, 30, 60], styles: ["candles", "line"], style, onStyle: setStyle, blocked: pulseBlocked(doc.interval), why: doc.interval, memory: "pulse", onCursor: cursor.set,
            fixed: ["vol", "part"], tags: true, gaps: true, pick: true, decimals: 3, sum: false, ohlc: false, head: false, venue: false, label: `Indice ${doc.basket.id} · base 100 le ${base ? dayOf(base.at_ms) : "—"} 00:00 UTC` }} />
        <Segments label="Pondération" value={weights} options={WEIGHTS.map(([key, name]) => [key, name])} onChange={value => set(WEIGHTS_PARAM, value === "equal" ? null : value)} />
        <Reading doc={doc} cursor={cursor} /></section>}
    {doc && <About doc={doc} />}
  </div>;
};
