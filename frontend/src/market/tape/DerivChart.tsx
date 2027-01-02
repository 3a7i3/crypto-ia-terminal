/** Dérivés : ce qui se pose sur le graphique commun (carnet, leviers, sorties de force, petit graphique). */
import React, { useMemo } from "react";
import { signedAmount } from "../format";
import type { ChartBar as StudyBar, ChartData, ChartView, Cursor } from "../LiveStudies";
import { useSpot, type Spot } from "../studies/spot";
import { spanText } from "../studies/view";
import { BookHeat } from "./BookHeat";
import type { BookColumn, BookmapDoc, Camp, DerivBar, DerivDoc, FundingPoint, HistoryDoc, MicroTape } from "./contract";
import type { Frame } from "./PriceFrame";
import { names, NBSP, num, Pct, px, usd } from "./ui";
import { VENUE_LABEL } from "./venues";

/** Ce que l'on pose sur le graphique, au choix par « ƒx ». */
export const LAYERS = [["bookmap", "Bookmap, tous les exchanges", "Ordres en attente, à chaque prix. Un prix que personne ne publie reste vide."], ["levers", "Leviers estimés", "Prix où des paris ×10 à ×100 seraient sortis de force. Estimation, pas une mesure."],
  ["real", "Leviers réels (Hyperliquid)", "Prix de liquidation publiés des adresses lues."], ["exits", "Sorties de force", "Liquidations lues, à leur heure et à leur prix."], ["pane", "Petit graphique", "Paris, coût, CVD ou sorties, sous les prix."]] as const;
export type Layers = Record<(typeof LAYERS)[number][0], boolean>;
/** Petit graphique sous les bougies : un seul à la fois. */
export const PANES = [["flow", "Paris"], ["funding", "Coût"], ["cvd", "CVD"], ["exits", "Sorties"]] as const;
export type Pane = (typeof PANES)[number][0];

/** `wide` : tous les exchanges choisis ; sinon seuls ceux qui publient leur passé. */
type PastBar = Omit<DerivBar, "long_liq" | "short_liq"> & { long_liq: number | null; short_liq: number | null; wide: boolean };
const EMPTY = { o: null, h: null, l: null, c: null, gaps: [], oi_usdt: null, oi_flow: null, long_liq: null, short_liq: null, liq_known: false, delta: null, cvd: null, wide: true };
const G = 6;
/** % par jour → dollars par jour pour 10 000 $ de position. */
export const dollars = (rate: number) => rate * 100;
const signed = (value: number) => `${value > 0 ? "+" : value < 0 ? "\u2212" : ""}${num(Math.abs(value), 2)}`;

/** Bougies du passé puis de la période lue ; une bougie manquante reste vide, à sa place. */
export function joined(doc: DerivDoc, history: HistoryDoc | null): PastBar[] {
  const held = new Map<number, PastBar>();
  for (const [at, o, h, l, c, oi_usdt, oi_flow, long_liq, short_liq, wide] of history?.bars ?? [])
    held.set(at, { ...EMPTY, at, o, h, l, c, oi_usdt, oi_flow, long_liq, short_liq, liq_known: long_liq !== null, wide });
  for (const bar of doc.bars) if (!held.has(bar.at) || (bar.o !== null && bar.oi_usdt !== null)) held.set(bar.at, { ...bar, wide: true });
  const first = Math.min(...held.keys()), last = doc.bars[doc.bars.length - 1].at;
  return Array.from({ length: (last - first) / doc.step_ms + 1 }, (_, i) => held.get(first + i * doc.step_ms) ?? { at: first + i * doc.step_ms, ...EMPTY });
}
const forced = (value: number | null, known: boolean) => value === null || (!known && !value) ? "non lu" : `${known ? "" : "≥ "}${usd(value)}${NBSP}$`;
const said = (pane: Pane, bar: PastBar, funding: FundingPoint | null | undefined): React.ReactNode => {
  if (pane === "flow") return <>Paris <b>{bar.oi_flow === null ? "non lus" : bar.oi_flow === 0 ? "stables" : `${signedAmount(bar.oi_flow)}${NBSP}$ ${bar.oi_flow > 0 ? "ouverts" : "fermés"}`}</b></>;
  if (pane === "exits") return <>Sorties : longs <b>{forced(bar.long_liq, bar.liq_known)}</b>, shorts <b>{forced(bar.short_liq, bar.liq_known)}</b></>;
  if (pane === "cvd") return <>Delta <b>{bar.delta === null ? "non lu" : `${signedAmount(bar.delta)}${NBSP}$`}</b> CVD <b>{bar.cvd === null ? "non lu" : `${signedAmount(bar.cvd)}${NBSP}$`}</b></>;
  return !funding ? <>Coût estimé <b>non lu</b></> : <>Coût estimé <b>{signed(dollars(funding[0]))}{NBSP}$/jour</b> ({VENUE_LABEL[funding[2]]} {signed(dollars(funding[1]))}, {VENUE_LABEL[funding[4]]} {signed(dollars(funding[3]))})</>;
};

/** Colonnes d'une même couleur en un seul tracé : une image de déplacement ne refait qu'un attribut. */
const Columns: React.FC<{ of: [x: number, y: number, width: number, height: number][]; fill: string; opacity?: string }> = ({ of, fill, opacity }) => of.length === 0 ? null
  : <path d={of.map(([x, y, width, height]) => `M${x.toFixed(2)} ${y.toFixed(2)}h${width.toFixed(2)}v${height.toFixed(2)}h${(-width).toFixed(2)}z`).join("")} fill={fill} opacity={opacity} />;

/** Bougie lue : celle du réticule, sinon la dernière visible. Puis le carnet au prix pointé. */
const Readout: React.FC<{ bar: PastBar; pane: Pane; funding: FundingPoint | null | undefined; venues: string; step: number; level: { price: number; buy: number; sell: number; exchanges: number } | null }> = ({ bar, pane, funding, venues, step, level }) =>
  <p className="mk-dv-read" data-testid="bougie-derives"><b>{spanText(bar.at, bar.at + step)}</b><span>{px(bar.c)} {bar.o !== null && bar.c !== null && <Pct value={(bar.c / bar.o - 1) * 100} />}</span>
    {level ? <span>Carnet à {px(level.price)} : {level.exchanges ? <>{level.buy > 0 && <>achats <b>{usd(level.buy)}{NBSP}$</b> </>}{level.sell > 0 && <>ventes <b>{usd(level.sell)}{NBSP}$</b> </>}{level.buy + level.sell === 0 && "vide "}({level.exchanges} exchange{level.exchanges > 1 ? "s" : ""})</> : "non publié"}</span> : <span>{said(pane, bar, funding)}</span>}
    {!bar.wide && <small>{venues}</small>}</p>;

/** Place prise sur le graphique : bougie, sortie de force, barre ou nom déjà écrit. */
export type Box = [left: number, top: number, right: number, bottom: number];
const LETTER = 6.9, LINE = 13;
/** Place libre pour un nom, de droite à gauche : juste au-dessus de son trait, sinon juste dessous. `null` : aucune, et rien n'est écrit. */
export function placeName(text: string, from: number, plot: number, middle: number, height: number, taken: Box[]): { x: number; y: number; box: Box } | null {
  const wide = text.length * LETTER, least = Math.min(from + wide + 4, plot - 4);
  for (const y of [middle - 4, middle + LINE]) {
    if (y - LINE < 0 || y > height - 2) continue;
    for (let x = plot - 4; x >= least; x -= 12) {
      const box: Box = [x - wide, y - LINE + 2, x, y + 3];
      if (box[0] >= 0 && !taken.some(other => other[0] < box[2] && other[2] > box[0] && other[1] < box[3] && other[3] > box[1])) return { x, y, box };
    }
  }
  return null;
}

/** Leviers : bandes pointillées estimées, barres pleines réelles au bord droit. `taken` : bougies et sorties de force visibles, jamais couvertes par un nom. */
const Levers: React.FC<{ doc: DerivDoc; layers: Layers; frame: Frame; height: number; from: (at: number) => number; taken: Box[] }> = ({ doc, layers, frame, height, from, taken }) => {
  const { zones, real } = doc.levers!, { plot, y } = frame, inside = (low: number, high: number) => low < frame.high && high > frame.low;
  const most = Math.max(1, ...real.map(row => row[3])), room = Math.min(150, plot * 0.3);
  const drawn = layers.levers ? zones.filter(zone => inside(zone[2], zone[3])) : [], bars = (layers.real ? real.filter(row => inside(row[1], row[2])) : []).map(row => ({ row, wide: Math.max(3, room * row[3] / most), top: y(row[2]), bottom: y(row[1]) }));
  const who = (side: Camp) => side === "long" ? "longs" : "shorts";
  const away = (above: boolean) => layers.levers ? [...new Set(zones.filter(zone => above ? zone[2] >= frame.high : zone[3] <= frame.low).map(zone => zone[1]))].sort((a, b) => b - a) : [];
  const edges = ([[true, 13], [false, height - 5]] as const).map(([above, at]) => ({ above, at, list: away(above).map(lever => `×${lever}`).join(" ") })).filter(edge => edge.list);
  // Les noms les plus forts d'abord ; un nom sans place libre n'est pas écrit.
  const held: Box[] = [...taken, ...edges.map((edge): Box => [0, edge.at - LINE, 12 + (edge.list.length + 2) * LETTER, edge.at + 4]), ...bars.map((bar): Box => [plot - bar.wide, bar.top, plot, bar.bottom])];
  const name = (text: string, start: number, end: number, middle: number) => { const found = placeName(text, start, end, middle, height, held); if (found) held.push(found.box); return found && <text x={found.x} y={found.y} textAnchor="end">{text}</text>; };
  // Le nom d'une barre réelle reste contre elle : plus loin, on ne saurait plus à laquelle il appartient.
  const beside = (text: string, end: number, middle: number) => name(text, end - text.length * LETTER - 20, end, middle);
  return <g data-testid="leviers">{[...drawn].sort((a, b) => b[5] - a[5]).map(([side, lever, low, high, at, force]) => {
    const x = Math.max(0, from(at)), top = y(high), middle = y((low + high) / 2);
    return <g key={`${side}|${lever}|${low}`} className="mk-dv-zone"><rect x={x} y={top} width={Math.max(0, plot - x)} height={Math.max(2, y(low) - top)} opacity={0.12 + 0.3 * force}><title>{`×${lever} ${who(side)}, estimation`}</title></rect><path d={`M${x} ${middle}H${plot}`} opacity={0.45 + 0.55 * force} />
      {name(`×${lever} ${who(side)}`, x, plot, middle)}</g>;
  })}{bars.map(({ row: [side, low, , amount, count, lever], wide, top, bottom }) =>
    <g key={`${side}|${low}`} className="mk-dv-real"><rect x={plot - wide} y={top} width={wide} height={Math.max(3, bottom - top - 1)}><title>{`${usd(amount)} $ de ${who(side)}, ${count} adresse${count > 1 ? "s" : ""}, levier moyen ×${num(lever)}`}</title></rect>
      {amount >= most / 6 && beside(`${usd(amount)}${NBSP}$ ×${Math.round(lever)}`, plot - wide, (top + bottom) / 2 + 8)}</g>)}
    {edges.map(({ above, at, list }) => <text key={at} x="5" y={at} className="mk-dv-away">{above ? "↑" : "↓"} {list}</text>)}</g>;
};

const PaneChart: React.FC<{ pane: Pane; bars: PastBar[]; funding: Map<number, FundingPoint>; slot: number; /** place de la première bougie */ left: number; plot: number; width: number; top: number; height: number }> = ({ pane, bars, funding, slot, left, plot, width, top, height }) => {
  const x = (i: number) => left + (i + 0.5) * slot;
  // 2026-12-28 (Mathieu) : le petit graphique a sa bande teintée au lieu d'une ligne de séparation.
  const band = <rect x="0" y={top - G / 2 + 1} width={width} height={height + G / 2 - 1} className="mk-pane-band" />;
  const label = (y: number, text: string, fill?: string) => <text x={width - 3} y={y} textAnchor="end" className="mk-tick" style={fill ? { fill } : undefined}>{text}</text>;
  const nothing = <>{band}<text x="4" y={top + height / 2} className="mk-tick">aucun relevé sur cette période</text></>;
  /** Une colonne par bougie, au-dessus ou au-dessous du milieu. */
  const column = (size: (bar: PastBar) => number, above: boolean, fill: string, opacity?: string) =>
    <Columns of={bars.flatMap((bar, i) => { const tall = size(bar); return tall > 0 ? [[left + (i + 0.15) * slot, top + height / 2 - (above ? tall : 0), slot * 0.7, tall] as [number, number, number, number]] : []; })} fill={fill} opacity={opacity} />;
  /** Courbe par morceaux : elle s'interrompt là où une valeur manque. */
  const line = (values: (number | null)[], y: (value: number) => number) => { let pen = false; return values.map((value, i) => { if (value === null) { pen = false; return ""; } const mark = `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(value).toFixed(1)}`; pen = true; return mark; }).join(""); };
  if (pane === "funding") {
    const points = bars.map(bar => funding.get(bar.at) ?? null), known = points.filter((point): point is FundingPoint => point !== null);
    if (!known.length) return nothing;
    const high = Math.max(0, ...known.map(point => point[3])), low = Math.min(0, ...known.map(point => point[1])), y = (rate: number) => top + 4 + (height - 8) * (high - rate) / (high - low || 1);
    return <>{band}<Columns of={points.flatMap((point, i) => point ? [[left + i * slot, y(point[3]), slot, Math.max(1, y(point[1]) - y(point[3]))] as [number, number, number, number]] : [])} fill="var(--mk-accent)" opacity=".2" />
      <path d={`M0 ${y(0)}H${plot}`} className="mk-axis" opacity=".6" /><path d={line(points.map(point => point && point[0]), y)} className="mk-dv-line" />{label(top + 12, `${signed(dollars(high))} $`)}{low < 0 && label(top + height - 3, `${signed(dollars(low))} $`)}</>;
  }
  if (pane === "cvd") {
    const values = bars.map(bar => bar.cvd), known = values.filter((value): value is number => value !== null);
    if (!known.length) return nothing;
    const high = Math.max(0, ...known), low = Math.min(0, ...known), y = (value: number) => top + 4 + (height - 8) * (high - value) / (high - low || 1), most = Math.max(1, ...bars.map(bar => Math.abs(bar.delta ?? 0)));
    return <>{band}{column(bar => (height / 2 - 3) * Math.max(0, bar.delta ?? 0) / most, true, "var(--mk-up)", ".45")}{column(bar => (height / 2 - 3) * Math.max(0, -(bar.delta ?? 0)) / most, false, "var(--mk-down)", ".45")}
      <path d={line(values, y)} className="mk-dv-line" />{label(top + 12, usd(high))}{low < 0 && label(top + height - 3, usd(low))}</>;
  }
  const flow = pane === "flow", up = (bar: PastBar) => flow ? Math.max(0, bar.oi_flow ?? 0) : bar.short_liq ?? 0, down = (bar: PastBar) => flow ? Math.max(0, -(bar.oi_flow ?? 0)) : bar.long_liq ?? 0;
  if (bars.every(bar => flow ? bar.oi_flow === null : bar.long_liq === null)) return nothing;
  const most = Math.max(1, ...bars.flatMap(bar => [up(bar), down(bar)])), middle = top + height / 2, size = (value: number) => (height / 2 - 3) * value / most;
  const [high, low] = flow ? ["var(--mk-accent)", "var(--mk-amber)"] : ["var(--mk-up)", "var(--mk-down)"];
  return <>{band}<path d={`M0 ${middle}H${plot}`} className="mk-axis" opacity=".5" />
    {column(bar => size(up(bar)), true, high)}{column(bar => size(down(bar)), false, low)}
    {label(top + 13, flow ? "ouverts" : "shorts", high)}{label(top + height - 4, flow ? "fermés" : "longs", low)}</>;
};

/** Bougies du graphique commun : prix et paris lus par le serveur, achats et ventes seulement sur la même période et le même exchange. */
export function derivInput(doc: DerivDoc, all: PastBar[], history: HistoryDoc | null, flow: MicroTape | null): ChartData {
  const read = new Map((flow && !flow.late && flow.symbol === doc.symbol && flow.source === doc.source && flow.step_ms === doc.step_ms ? flow.bars : []).map(bar => [bar.at, bar]));
  const volumes = new Map(history && history.price_venue === doc.reference ? history.bars.map(row => [row[0], row[10] ?? null]) : []);
  const bars = all.map((bar): StudyBar => {
    const row = read.get(bar.at), known = row && row.buy !== null && row.sell !== null ? row as typeof row & { buy: number; sell: number } : null, whole = known && !known.gaps.length ? known : null;
    return { t: bar.at, o: bar.o, h: bar.h, l: bar.l, c: bar.c, pv: whole ? null : volumes.get(bar.at) ?? null, a: whole?.buy ?? null, b: whole?.sell ?? null, v: whole ? whole.buy + whole.sell : null, d: whole ? whole.buy - whole.sell : null,
      partial: known && !whole && known.count ? { a: known.buy, v: known.buy + known.sell, d: known.buy - known.sell } : null, n: whole?.count ?? null, big: whole?.big && whole.big[0] >= bar.at && whole.big[0] < bar.at + doc.step_ms ? [whole.big[1], whole.big[2], whole.big[3]] : null,
      gaps: [...new Set([...bar.gaps, ...row?.gaps ?? []])], pending: false, approx: bar.gaps.includes(doc.reference), archive: !row, hasTrades: !!row };
  });
  return { bars, step: doc.step_ms / 60_000, reference: doc.reference, source: doc.source };
}

/** Le graphique commun garde 5 px en haut et 10 en bas de la zone des prix : les couches suivent la même échelle. */
const TOP = 5, ROOM = 15;
const frameOf = (view: ChartView): Frame => { const { plot, slot, high, low } = view, height = view.price - ROOM; return { plot, slot, high, low, axis: view.width - plot, y: price => height * (high - price) / (high - low) }; };
const columnsOf = (book: BookmapDoc | null, step: number) => {
  // La colonne du moment prend la place de la bougie en cours, si elle est affichée.
  const held = new Map<number, BookColumn>();
  for (const column of book ? [...book.columns, book.now && [Math.floor(book.now[0] / step) * step, ...book.now.slice(1)] as BookColumn] : []) if (column) held.set(column[0], column);
  return held;
};
const pointsOf = (book: BookmapDoc | null, step: number) => new Map((book?.columns ?? []).flatMap((_, i) => { const point = book!.funding[i]; return point ? [[book!.start_ms + i * step, point] as [number, FundingPoint]] : []; }));

interface Common { bars: PastBar[]; view: Spot<ChartView | null>; book: BookmapDoc | null }
/** Derrière les bougies : les ordres en attente. */
export const BookLayer: React.FC<Common> = ({ bars, view: spot, book }) => {
  const view = useSpot(spot), step = view?.step ?? 0, held = useMemo(() => columnsOf(book, step), [book, step]);
  const shown = useMemo(() => view ? bars.slice(view.from, view.to).flatMap((bar, i) => { const column = held.get(bar.at); return column ? [{ x: 6 + (view.from + i - view.left) * view.slot, book: column }] : []; }) : [], [bars, held, view]);
  if (!view || !book || !shown.length || book.step_ms !== step) return null;
  return <div className="mk-heat mk-dv-heat" style={{ top: TOP }}><BookHeat columns={shown} step={book.price_step} frame={frameOf(view)} height={view.price - ROOM} /></div>;
};
/** Devant les bougies : leviers, sorties de force, petit graphique. Rien n'est dessiné sur l'échelle des prix. */
export const FrontLayer: React.FC<Common & { doc: DerivDoc; layers: Layers; pane: Pane }> = ({ bars, view: spot, book, doc, layers, pane }) => {
  const view = useSpot(spot), step = doc.step_ms, funding = useMemo(() => pointsOf(book, step), [book, step]);
  const narrow = useMemo(() => { const last = bars.reduce((found, item, i) => item.wide ? found : i, -1); return last >= 0 && last + 1 < bars.length ? bars[last + 1].at : null; }, [bars]);
  if (!view || view.step !== step) return null;
  const frame = frameOf(view), height = view.price - ROOM, x = (at: number) => 6 + ((at - view.first) / step - view.left) * view.slot, since = view.first + view.left * step, until = since + view.span * step;
  const exits = !layers.exits ? [] : (book?.exits ?? doc.liquidations.largest).filter(row => row[0] >= since && row[0] < until && row[3] < frame.high && row[3] > frame.low), widest = Math.max(1, ...exits.map(row => row[4]));
  const named = doc.levers !== null && (layers.levers || layers.real), radius = (amount: number) => 2.5 + 9 * Math.sqrt(amount / widest);
  const taken: Box[] = !named ? [] : [...bars.slice(view.from, view.to).flatMap((bar): Box[] => bar.h === null || bar.l === null ? [] : [[x(bar.at), frame.y(bar.h), x(bar.at) + view.slot, frame.y(bar.l)]]),
    ...exits.map((row): Box => { const r = radius(row[4]); return [x(row[0]) - r, frame.y(row[3]) - r, x(row[0]) + r, frame.y(row[3]) + r]; })];
  // Un déplacement ne change que le décalage du groupe ; chaque sortie garde son élément.
  const same = (row: (typeof exits)[number], until: number) => exits.slice(Math.max(0, until - 8), until).filter(other => other[0] === row[0] && other[3] === row[3] && other[4] === row[4] && other[1] === row[1]).length;
  const shown = bars.slice(view.from, view.to), left = 6 + (view.from - view.left) * view.slot;
  return <svg className="mk-invert mk-dv-front" width={view.width} height={view.height} role="img" aria-label="Leviers, sorties de force et petit graphique">
    {narrow !== null && narrow > since && narrow < until && <path d={`M${x(narrow)} 0V${view.height - 23}`} className="mk-deriv-edge" data-testid="debut-large" />}
    <svg x="0" y={TOP} width={view.plot} height={height}>
      {named && <Levers doc={doc} layers={layers} frame={frame} height={height} from={x} taken={taken} />}
      <g transform={`translate(${x(view.first).toFixed(2)} 0)`}>{exits.map((row, i) => <circle key={`${row[0]}|${row[1]}|${row[3]}|${row[4]}|${row[2]}|${same(row, i)}`} className="mk-dv-exit" data-long={row[2] || undefined} cx={(row[0] - view.first) / step * view.slot} cy={frame.y(row[3])} r={radius(row[4])}><title>{`${row[2] ? "Long" : "Short"} sorti de force : ${usd(row[4])} $ sur ${VENUE_LABEL[row[1]]}`}</title></circle>)}</g></svg>
    {view.pane && <PaneChart pane={pane} bars={shown} funding={funding} slot={view.slot} left={left} plot={view.plot} width={view.width} top={view.pane.top + G} height={view.pane.height - G} />}</svg>;
};
/** Ligne de lecture : la bougie choisie, sinon la dernière. */
export const DerivReadout: React.FC<{ doc: DerivDoc; history: HistoryDoc | null; bars: PastBar[]; book: BookmapDoc | null; layers: Layers; pane: Pane; cursor: Spot<Cursor | null> }> = ({ doc, history, bars, book, layers, pane, cursor }) => {
  const at = useSpot(cursor), step = doc.step_ms, held = useMemo(() => columnsOf(book, step), [book, step]), funding = useMemo(() => pointsOf(book, step), [book, step]);
  const bar = (at && bars.find(item => item.at === at.at)) ?? bars[bars.length - 1], column = held.get(bar.at), price = at?.at === bar.at ? at.price : null;
  const rank = price !== null && column && layers.bookmap ? Math.floor(price / book!.price_step) - column[1] : null;
  const level = rank === null ? null : { price: (rank + column![1]) * book!.price_step, buy: column![2][rank] ?? 0, sell: column![3][rank] ?? 0, exchanges: column![4][rank] ?? 0 };
  return <Readout bar={bar} pane={pane} funding={funding.get(bar.at)} venues={names(history?.past_sources ?? []).replace(", ", " et ")} step={step} level={level} />;
};
