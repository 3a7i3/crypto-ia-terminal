import React, { useMemo, useRef } from "react";
import { signedAmount } from "../format";
import { useChartView } from "../useChartView";
import { BookHeat } from "./BookHeat";
import { day, Reticle, Ticks, time } from "./ChartParts";
import type { TapeState } from "./client";
import type { BookColumn, BookmapDoc, Camp, DerivBar, DerivDoc, FundingPoint, HistoryDoc } from "./contract";
import { frameOf, PriceFrame, type Frame } from "./PriceFrame";
import { Gaps, names, NBSP, num, Pct, px, stamp, usd } from "./ui";
import { VENUE_LABEL } from "./venues";

/** Ce que l'on pose sur le graphique, au choix par « fx ». */
export const LAYERS = [["bookmap", "Bookmap, tous les exchanges"], ["levers", "Leviers estimés"], ["real", "Leviers réels (Hyperliquid)"], ["exits", "Sorties de force"], ["pane", "Petit graphique"]] as const;
export type Layers = Record<(typeof LAYERS)[number][0], boolean>;
/** Petit graphique sous les bougies : un seul à la fois. */
export const PANES = [["flow", "Paris"], ["funding", "Coût"], ["cvd", "CVD"], ["exits", "Sorties"]] as const;
export type Pane = (typeof PANES)[number][0];

/** `wide` : tous les exchanges choisis ; sinon seuls ceux qui publient leur passé. */
type ChartBar = Omit<DerivBar, "long_liq" | "short_liq"> & { long_liq: number | null; short_liq: number | null; wide: boolean };
const EMPTY = { o: null, h: null, l: null, c: null, gaps: [], oi_usdt: null, oi_flow: null, long_liq: null, short_liq: null, liq_known: false, delta: null, cvd: null, wide: true };
const DAY = 86_400_000, G = 6, FOOT = 20;
/** % par jour → dollars par jour pour 10 000 $ de position. */
export const dollars = (rate: number) => rate * 100;
const signed = (value: number) => `${value > 0 ? "+" : value < 0 ? "\u2212" : ""}${num(Math.abs(value), 2)}`;

/** Bougies du passé puis de la période lue ; une bougie manquante reste vide, à sa place. */
export function joined(doc: DerivDoc, history: HistoryDoc | null): ChartBar[] {
  const held = new Map<number, ChartBar>();
  for (const [at, o, h, l, c, oi_usdt, oi_flow, long_liq, short_liq, wide] of history?.bars ?? [])
    held.set(at, { ...EMPTY, at, o, h, l, c, oi_usdt, oi_flow, long_liq, short_liq, liq_known: long_liq !== null, wide });
  for (const bar of doc.bars) if (!held.has(bar.at) || (bar.o !== null && bar.oi_usdt !== null)) held.set(bar.at, { ...bar, wide: true });
  const first = Math.min(...held.keys()), last = doc.bars[doc.bars.length - 1].at;
  return Array.from({ length: (last - first) / doc.step_ms + 1 }, (_, i) => held.get(first + i * doc.step_ms) ?? { at: first + i * doc.step_ms, ...EMPTY });
}
type Limits = { high: number; low: number };
/** Échelle des prix : les bougies, puis les niveaux de levier proches ; un niveau lointain n'écrase pas les bougies. */
export function limitsOf(bars: ChartBar[], levels: number[]): Limits | undefined {
  const drawn = bars.filter(bar => bar.h !== null);
  if (!drawn.length) return undefined;
  const high = Math.max(...drawn.map(bar => bar.h!)), low = Math.min(...drawn.map(bar => bar.l!)), size = high - low || high * 0.001;
  const near = levels.filter(price => price < high + size && price > low - size);
  return { high: Math.max(high, ...near) + size * 0.08, low: Math.max(0, Math.min(low, ...near) - size * 0.08) };
}

const forced = (value: number | null, known: boolean) => value === null || (!known && !value) ? "non lu" : `${known ? "" : "≥ "}${usd(value)}${NBSP}$`;
const said = (pane: Pane, bar: ChartBar, funding: FundingPoint | null | undefined): React.ReactNode => {
  if (pane === "flow") return <>Paris <b>{bar.oi_flow === null ? "non lus" : bar.oi_flow === 0 ? "stables" : `${signedAmount(bar.oi_flow)}${NBSP}$ ${bar.oi_flow > 0 ? "ouverts" : "fermés"}`}</b></>;
  if (pane === "exits") return <>Sorties : longs <b>{forced(bar.long_liq, bar.liq_known)}</b>, shorts <b>{forced(bar.short_liq, bar.liq_known)}</b></>;
  if (pane === "cvd") return <>Delta <b>{bar.delta === null ? "non lu" : `${signedAmount(bar.delta)}${NBSP}$`}</b> CVD <b>{bar.cvd === null ? "non lu" : `${signedAmount(bar.cvd)}${NBSP}$`}</b></>;
  return !funding ? <>Coût estimé <b>non lu</b></> : <>Coût estimé <b>{signed(dollars(funding[0]))}{NBSP}$/jour</b> ({VENUE_LABEL[funding[2]]} {signed(dollars(funding[1]))}, {VENUE_LABEL[funding[4]]} {signed(dollars(funding[3]))})</>;
};

/** Bougie lue : celle du réticule, sinon la dernière visible. Puis le carnet au prix pointé. */
const Readout: React.FC<{ bar: ChartBar; pane: Pane; funding: FundingPoint | null | undefined; venues: string; level: { price: number; buy: number; sell: number; exchanges: number } | null }> = ({ bar, pane, funding, venues, level }) =>
  <p className="mk-dv-read" data-testid="bougie-derives"><b>{day(bar.at)} {time(bar.at)} UTC</b><span>{px(bar.c)} {bar.o !== null && bar.c !== null && <Pct value={(bar.c / bar.o - 1) * 100} />}</span>
    {level ? <span>Carnet à {px(level.price)} : {level.exchanges ? <>{level.buy > 0 && <>achats <b>{usd(level.buy)}{NBSP}$</b> </>}{level.sell > 0 && <>ventes <b>{usd(level.sell)}{NBSP}$</b> </>}{level.buy + level.sell === 0 && "vide "}({level.exchanges} exchange{level.exchanges > 1 ? "s" : ""})</> : "non publié"}</span> : <span>{said(pane, bar, funding)}</span>}
    {!bar.wide && <small>{venues}</small>}</p>;

/** Leviers : bandes pointillées estimées, barres pleines réelles au bord droit. */
const Levers: React.FC<{ doc: DerivDoc; layers: Layers; frame: Frame; height: number; from: (at: number) => number }> = ({ doc, layers, frame, height, from }) => {
  const { zones, real } = doc.levers!, { plot, y } = frame, inside = (low: number, high: number) => low < frame.high && high > frame.low;
  const most = Math.max(1, ...real.map(row => row[3])), room = Math.min(150, plot * 0.3);
  const drawn = layers.levers ? zones.filter(zone => inside(zone[2], zone[3])) : [], bars = layers.real ? real.filter(row => inside(row[1], row[2])) : [];
  // Les noms les plus forts d'abord ; un nom qui en toucherait un autre n'est pas écrit.
  const free = (held: number[], at: number) => at > 12 && at < height - 4 && held.every(other => Math.abs(other - at) > 15) && held.push(at) > 0;
  const who = (side: Camp) => side === "long" ? "longs" : "shorts";
  const away = (above: boolean) => layers.levers ? [...new Set(zones.filter(zone => above ? zone[2] >= frame.high : zone[3] <= frame.low).map(zone => zone[1]))].sort((a, b) => b - a) : [];
  const edges = [...away(true).length ? [13] : [], ...away(false).length ? [height - 5] : []], left = [...edges], right: number[] = [];
  return <g data-testid="leviers">{[...drawn].sort((a, b) => b[5] - a[5]).map(([side, lever, low, high, at, force]) => {
    const x = Math.max(0, from(at)), top = y(high), middle = y((low + high) / 2);
    return <g key={`${side}|${lever}|${low}`} className="mk-dv-zone"><rect x={x} y={top} width={Math.max(0, plot - x)} height={Math.max(2, y(low) - top)} opacity={0.12 + 0.3 * force} /><path d={`M${x} ${middle}H${plot}`} opacity={0.45 + 0.55 * force} />
      {free(left, middle + 4) && <text x={x + 5} y={middle + 4}>×{lever} {who(side)}</text>}</g>;
  })}{bars.map(([side, low, high, amount, count, lever]) => {
    const wide = Math.max(3, room * amount / most), top = y(high), middle = y((low + high) / 2);
    return <g key={`${side}|${low}`} className="mk-dv-real"><rect x={plot - wide} y={top} width={wide} height={Math.max(3, y(low) - top - 1)}><title>{`${usd(amount)} $ de ${who(side)}, ${count} adresse${count > 1 ? "s" : ""}, levier moyen ×${num(lever)}`}</title></rect>
      {amount >= most / 6 && free(right, middle + 4) && <text x={plot - wide - 4} y={middle + 4} textAnchor="end">{usd(amount)}{NBSP}$ ×{Math.round(lever)}</text>}</g>;
  })}{([[true, 13], [false, height - 5]] as const).map(([above, at]) => away(above).length > 0 && <text key={at} x="5" y={at} className="mk-dv-away">{above ? "↑" : "↓"} {away(above).map(lever => `×${lever}`).join(" ")}</text>)}</g>;
};

const PaneChart: React.FC<{ pane: Pane; bars: ChartBar[]; funding: Map<number, FundingPoint>; slot: number; plot: number; width: number; top: number; height: number }> = ({ pane, bars, funding, slot, plot, width, top, height }) => {
  const x = (i: number) => (i + 0.5) * slot;
  // 2026-12-28 (Mathieu) : le petit graphique a sa bande teintée au lieu d'une ligne de séparation.
  const band = <rect x="0" y={top - G / 2 + 1} width={width} height={height + G / 2 - 1} className="mk-pane-band" />;
  const label = (y: number, text: string, fill?: string) => <text x={width - 3} y={y} textAnchor="end" className="mk-tick" style={fill ? { fill } : undefined}>{text}</text>;
  const nothing = <>{band}<text x="4" y={top + height / 2} className="mk-tick">aucun relevé sur cette période</text></>;
  /** Courbe par morceaux : elle s'interrompt là où une valeur manque. */
  const line = (values: (number | null)[], y: (value: number) => number) => { let pen = false; return values.map((value, i) => { if (value === null) { pen = false; return ""; } const mark = `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(value).toFixed(1)}`; pen = true; return mark; }).join(""); };
  if (pane === "funding") {
    const points = bars.map(bar => funding.get(bar.at) ?? null), known = points.filter((point): point is FundingPoint => point !== null);
    if (!known.length) return nothing;
    const high = Math.max(0, ...known.map(point => point[3])), low = Math.min(0, ...known.map(point => point[1])), y = (rate: number) => top + 4 + (height - 8) * (high - rate) / (high - low || 1);
    return <>{band}{points.map((point, i) => point && <rect key={bars[i].at} x={i * slot} width={slot + 0.5} y={y(point[3])} height={Math.max(1, y(point[1]) - y(point[3]))} fill="var(--mk-accent)" opacity=".2" />)}
      <path d={`M0 ${y(0)}H${plot}`} className="mk-axis" opacity=".6" /><path d={line(points.map(point => point && point[0]), y)} className="mk-dv-line" />{label(top + 12, `${signed(dollars(high))} $`)}{low < 0 && label(top + height - 3, `${signed(dollars(low))} $`)}</>;
  }
  if (pane === "cvd") {
    const values = bars.map(bar => bar.cvd), known = values.filter((value): value is number => value !== null);
    if (!known.length) return nothing;
    const high = Math.max(0, ...known), low = Math.min(0, ...known), y = (value: number) => top + 4 + (height - 8) * (high - value) / (high - low || 1), most = Math.max(1, ...bars.map(bar => Math.abs(bar.delta ?? 0)));
    return <>{band}{bars.map((bar, i) => bar.delta ? <rect key={bar.at} x={(i + 0.15) * slot} width={slot * 0.7} y={bar.delta > 0 ? top + height / 2 - (height / 2 - 3) * bar.delta / most : top + height / 2} height={(height / 2 - 3) * Math.abs(bar.delta) / most} fill={bar.delta > 0 ? "var(--mk-up)" : "var(--mk-down)"} opacity=".45" /> : null)}
      <path d={line(values, y)} className="mk-dv-line" />{label(top + 12, usd(high))}{low < 0 && label(top + height - 3, usd(low))}</>;
  }
  const flow = pane === "flow", up = (bar: ChartBar) => flow ? Math.max(0, bar.oi_flow ?? 0) : bar.short_liq ?? 0, down = (bar: ChartBar) => flow ? Math.max(0, -(bar.oi_flow ?? 0)) : bar.long_liq ?? 0;
  if (bars.every(bar => flow ? bar.oi_flow === null : bar.long_liq === null)) return nothing;
  const most = Math.max(1, ...bars.flatMap(bar => [up(bar), down(bar)])), middle = top + height / 2, size = (value: number) => (height / 2 - 3) * value / most;
  const [high, low] = flow ? ["var(--mk-accent)", "var(--mk-amber)"] : ["var(--mk-up)", "var(--mk-down)"];
  return <>{band}<path d={`M0 ${middle}H${plot}`} className="mk-axis" opacity=".5" />
    {bars.map((bar, i) => <g key={bar.at}>{up(bar) > 0 && <rect x={(i + 0.15) * slot} width={slot * 0.7} y={middle - size(up(bar))} height={size(up(bar))} fill={high} />}{down(bar) > 0 && <rect x={(i + 0.15) * slot} width={slot * 0.7} y={middle} height={size(down(bar))} fill={low} />}</g>)}
    {label(top + 13, flow ? "ouverts" : "shorts", high)}{label(top + height - 4, flow ? "fermés" : "longs", low)}</>;
};

interface Props { doc: DerivDoc; past: TapeState<HistoryDoc>; book: BookmapDoc | null; layers: Layers; pane: Pane; onPane: (pane: Pane) => void; width: number; /** Hauteur imposée en plein écran. */ height: number | null; chart: React.MutableRefObject<ChartControls | null> }
export type ChartControls = { scale: (factor: number) => void; latest: () => void };

export const DerivChart: React.FC<Props> = ({ doc, past, book, layers, pane, onPane, width, height: whole, chart: controls }) => {
  const ref = useRef<HTMLDivElement>(null), narrow = width < 600, F = layers.pane ? narrow ? 76 : 96 : 0, P = whole === null ? narrow ? 340 : 440 : Math.max(120, whole - F - FOOT - 104);
  const history = past.kind === "ready" ? past.doc : null, all = useMemo(() => joined(doc, history), [doc, history]), step = doc.step_ms, first = all[0].at / step;
  const chart = useChartView(ref, { first, end: first + all.length }, Math.min(doc.bars.length, narrow ? 48 : 96), true), { seen, cursor, following } = chart;
  controls.current = { scale: chart.scale, latest: chart.latest };
  const bars = all.slice(seen.start - first, seen.end - first), levels = doc.levers ? [...layers.levers ? doc.levers.zones.map(zone => (zone[2] + zone[3]) / 2) : [], ...layers.real ? doc.levers.real.slice(0, 6).map(row => (row[1] + row[2]) / 2) : []] : [];
  const frame = frameOf(bars, width, P, 0.08, limitsOf(bars, following ? levels : []), chart.fit), flowTop = P + G, bottom = P + (F ? G + F : 0), height = bottom + FOOT;
  const plot = frame?.plot ?? width - 54, slot = plot / bars.length, x = (at: number) => (at / step - seen.start) * slot;
  const { down, move, up } = chart.bind({ left: 0, right: plot, slot, lead: 0.5, top: 0, bottom: P });
  // La colonne du moment prend la place de la bougie en cours, si elle est affichée.
  const books = useMemo(() => { const held = new Map<number, BookColumn>(); for (const column of book ? [...book.columns, book.now && [Math.floor(book.now[0] / step) * step, ...book.now.slice(1)] as BookColumn] : []) if (column) held.set(column[0], column); return held; }, [book, step]);
  const funding = useMemo(() => new Map((book?.columns ?? []).flatMap((_, i) => { const point = book!.funding[i]; return point ? [[book!.start_ms + i * step, point] as [number, FundingPoint]] : []; })), [book, step]);
  const shown = useMemo(() => all.slice(seen.start - first, seen.end - first).flatMap((bar, i) => { const held = books.get(bar.at); return held ? [{ x: i * slot, book: held }] : []; }), [all, books, seen.start, seen.end, first, slot]);
  const exits = !layers.exits || !frame ? [] : (book?.exits ?? doc.liquidations.largest).filter(row => row[0] / step >= seen.start && row[0] / step < seen.end && row[3] < frame.high && row[3] > frame.low), widest = Math.max(1, ...exits.map(row => row[4]));
  const bar = all[(cursor ?? seen.end - 1) - first], aimed = cursor !== null && chart.level !== null && chart.level >= 0 && chart.level <= P && frame ? frame.high - chart.level / P * (frame.high - frame.low) : null, column = books.get(bar.at);
  const rank = aimed !== null && column && layers.bookmap ? Math.floor(aimed / book!.price_step) - column[1] : null;
  const level = rank === null ? null : { price: (rank + column![1]) * book!.price_step, buy: column![2][rank] ?? 0, sell: column![3][rank] ?? 0, exchanges: column![4][rank] ?? 0 };
  const narrowPast = all.reduce((found, item, i) => item.wide ? found : i, -1), since = narrowPast >= 0 && narrowPast + 1 < all.length ? all[narrowPast + 1].at : null;
  const oldest = all.find(item => item.o !== null), venues = names(history?.past_sources ?? []).replace(", ", " et ");
  return <><Readout bar={bar} pane={pane} funding={funding.get(bar.at)} venues={venues} level={level} />
    <div ref={ref} className="mk-chart mk-invert mk-heat" role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Majuscule et flèches haut ou bas pour l’échelle des prix, Début et Fin pour la première et la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={chart.leave} onKeyDown={chart.key}>
      {frame && layers.bookmap && shown.length > 0 && <BookHeat columns={shown} step={book!.price_step} frame={frame} height={P} />}
      <svg width={width} height={height} role="img" aria-label="Prix, carnet, leviers et sorties de force">
        <Ticks bars={bars} slot={slot} plot={plot} bottom={bottom} height={height} />
        {frame ? <PriceFrame bars={bars} frame={frame} width={width} height={P} live={following} /> : <text x="4" y={P / 2} className="mk-tick">aucun prix lu sur cette période</text>}
        {frame && doc.levers && (layers.levers || layers.real) && <Levers doc={doc} layers={layers} frame={frame} height={P} from={x} />}
        {frame && exits.map((row, i) => <circle key={i} className="mk-dv-exit" data-long={row[2] || undefined} cx={x(row[0])} cy={frame.y(row[3])} r={2.5 + 9 * Math.sqrt(row[4] / widest)}><title>{`${row[2] ? "Long" : "Short"} sorti de force : ${usd(row[4])} $ sur ${VENUE_LABEL[row[1]]}`}</title></circle>)}
        {F > 0 && <PaneChart pane={pane} bars={bars} funding={funding} slot={slot} plot={plot} width={width} top={flowTop} height={F} />}
        {since !== null && since / step > seen.start && since / step < seen.end && <path d={`M${x(since)} 0V${bottom}`} className="mk-deriv-edge" data-testid="debut-large" />}
        {cursor !== null && <Reticle bar={bar} x={(cursor - seen.start + 0.5) * slot} frame={frame} level={chart.level} width={width} plot={plot} price={P} bottom={bottom} />}
      </svg></div>
    <div className="mk-dv-foot">{F > 0 && <div className="mk-seg" role="group" aria-label="Petit graphique">{PANES.map(([key, name]) => <button type="button" className="mk-seg-item" key={key} aria-pressed={key === pane} onClick={() => onPane(key)}>{name}</button>)}</div>}
      <button type="button" className="mk-tool" disabled={following && chart.auto} onClick={chart.latest}>Dernières</button></div>
    {whole === null && <><p className="mk-dv-key">{layers.bookmap && <span className="mk-scale"><i />ordres en attente</span>}{layers.levers && <span><i className="mk-dv-dash" />levier estimé</span>}{layers.real && <span><i className="mk-dv-solid" />levier réel, adresses Hyperliquid</span>}{layers.exits && <span><i className="mk-dv-dots" />sorties de force</span>}</p>
      <p className="mk-note">{layers.bookmap && !shown.length && "Carnet pas encore lu sur cette période. "}{past.kind === "loading" ? "Lecture de l’historique…" : !oldest || !history?.bars.length ? "L’historique de cette crypto n’est pas encore lu." : <>Depuis le {stamp(oldest.at, oldest.at + 2 * DAY)} UTC{since !== null && venues && `, ${venues} seulement avant le ${stamp(since, since + 2 * DAY)}`}.</>}</p>
      <Gaps venues={[...new Set(bars.flatMap(item => item.gaps))].filter(venue => venue === doc.reference)} what="Prix" /></>}</>;
};
