/** EX-MKT-23 · footprint en un seul graphique : indicateurs au choix (fx), zoom et plein écran. Les agents lisent l'API, pas cet écran. */
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { baseOf, nativeDecimal } from "../format";
import { Icon } from "../icons";
import { footprintPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import { TAPE_INTERVAL_LABEL, type BookRow, type FootBar, type FootDoc, type LiveDoc, type OiKind, type OrdersDoc } from "./contract";
import { CandleTrades } from "./FlowViews";
import { Instruments } from "./Instruments";
import { clock, names, num, px, Ready, ScopeBar, stamp, usd, useScope, useSetting, useWidth } from "./ui";

/** Indicateurs posés sur le graphique : aucun n'ajoute de tableau en dessous. */
const TOOLS = [["imbalance", "Déséquilibres ×3"], ["candle", "Bougies"], ["profile", "Profil de volume"], ["totals", "Delta et volume"], ["flow", "Max / min et CVD"], ["pane", "Longs / shorts, CVD, liquidations"],
  ["book", "Carnet d’ordres"], ["trades", "Transactions"], ["vwap", "VWAP"], ["absorption", "Absorption"]] as const;
type Tool = (typeof TOOLS)[number][0];
export type Tools = Record<Tool, boolean>;
const RATIO = 3, WIDE = 700, LARGE = 900, BAR = 48;
export const ROWS = 24;
/** Au départ, un écran étroit garde la place pour les bougies. */
export const startOf = (width: number): Tools => ({ imbalance: true, candle: true, profile: true, totals: true, flow: width >= WIDE - 40, pane: true, book: true, trades: width >= WIDE - 40, vwap: false, absorption: false });
const exact = (value: number) => `${nativeDecimal(value.toFixed(0))} $`;
const signed = (value: number | null) => value === null ? "—" : `${value > 0 ? "+" : value < 0 ? "\u2212" : ""}${exact(Math.abs(value))}`;

/** Petit graphique sous les bougies : un seul à la fois. */
const PANES = [["positions", "Longs / shorts"], ["cvd", "CVD et delta"], ["liquidations", "Liquidations"]] as const;
export type Pane = (typeof PANES)[number][0];

/** 1 : cadrage automatique. `x` agrandit les bougies ; `y` montre moins de prix, plus finement. */
export interface Zoom { x: number; y: number }
export const AUTO: Zoom = { x: 1, y: 1 };
export interface Look {
  columns: number; cell: number; base: number; plot: number; price: number; profile: number; book: number; cumulative: boolean; trades: number; line: number; /** hauteur visée d’un prix */ pitch: number;
  /** hauteur des prix, du bas (lignes et panneaux) et de l'ensemble */ room: number; panel: number; tabs: number; height: number; rows: number; width: number; wide: boolean;
  totals: boolean; flow: boolean; pane: boolean;
}
const between = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value));
export const holdZoom = (zoom: Zoom, look: Look): Zoom => ({ x: between(look.base / Math.min(48, look.plot / 9), zoom.x, look.base), y: between(0.25, zoom.y, 8) });
export function lookOf(width: number, tools: Tools, zoom: Zoom = AUTO, height: number | null = null): Look {
  const wide = width >= WIDE - 40 && (height === null || height > 500), large = wide && width >= LARGE, line = wide ? 23 : 20, pitch = wide ? 20 : 17, side = wide ? 74 : 62;
  const profile = tools.profile && wide ? large ? 90 : 60 : 0, book = tools.book ? large ? 116 : wide ? 56 : 46 : 0, trades = tools.trades ? large ? 190 : wide ? 68 : 62 : 0;
  const plot = Math.max(60, width - side - profile - book - trades), base = between(1, Math.floor(plot / (wide ? 58 : 52)), 16), most = Math.min(48, Math.floor(plot / 9));
  const columns = between(1, Math.round(base / zoom.x), most), cell = Math.floor(plot / columns);
  // Lignes et panneaux du bas : les moins utiles s'effacent quand la place manque.
  const on = { totals: tools.totals && cell >= 36, flow: tools.flow && cell >= 46, pane: tools.pane }, panel = wide ? 96 : 76, tabs = 45; // bouton de 44 px et son filet
  const fixed = () => line * (1 + (on.totals ? 2 : 0) + (on.flow ? 2 : 0)) + (on.pane ? panel + tabs : 0);
  if (height !== null) for (const name of ["flow", "pane", "totals"] as const) if (height - fixed() < 6 * pitch) on[name] = false;
  const all = height ?? ROWS * pitch + line * (1 + (tools.totals ? 2 : 0) + (tools.flow ? 2 : 0)) + (tools.pane ? panel + tabs : 0), room = Math.max(6 * 12, all - fixed());
  return { columns, cell, base, plot, price: side + plot - cell * columns, profile, book, cumulative: large, trades, line, pitch, room, panel, tabs, height: all, rows: between(6, Math.round(Math.floor(room / pitch) * zoom.y), 120), width, wide, ...on };
}
/** Hauteur d'une ligne : les prix des dernières bougies remplissent la place, multipliés par le zoom. */
export const rowOf = (look: Look, zoom: Zoom, prices: number) => Math.floor(between(4, look.room * zoom.y / Math.max(1, prices), Math.min(look.room / 2, look.pitch * 1.25 * Math.max(1, zoom.y))));
/** Unité des cases : la plus petite qui garde quatre signes au plus ; la valeur exacte se lit en touchant la case. */
export type Unit = 1 | 1e3 | 1e6;
export const unitOf = (most: number): Unit => most < 9_999.5 ? 1 : most < 9.9995e6 ? 1e3 : 1e6;
const UNIT: Record<Unit, [string, string]> = { 1: ["$", "dollars"], 1e3: ["k $", "milliers de dollars"], 1e6: ["M $", "millions de dollars"] };
export const amountOf = (value: number, unit: Unit): string => (unit === 1e6 ? value < 5e3 ? "0" : num(value / 1e6, value < 9.95e5 ? 2 : value < 9.95e7 ? 1 : 0) : num(value / unit, 0)).replace(/\s/g, "");
/** Prix montrés, du plus haut au plus bas : ceux des bougies visibles, complétés jusqu'à `count`. */
export function rowsOf(bars: FootBar[], first: number, columns: number, step: number, count = ROWS): number[] {
  let ranks = bars.slice(first, first + columns).flatMap(bar => bar.levels.map(level => level[0]));
  if (!ranks.length) ranks = [...bars].reverse().find(bar => bar.levels.length)?.levels.map(level => level[0]) ?? [];
  if (!ranks.length || !(step > 0)) return [];
  const low = Math.min(...ranks), high = Math.max(...ranks), more = Math.max(0, count - (high - low + 1)), top = high + Math.floor(more / 2);
  return Array.from({ length: high - low + 1 + more }, (_, i) => top - i);
}

const Cell: React.FC<{ bar: FootBar; y: number; step: number; most: number; tools: Tools; absorbed: boolean; text: ((value: number) => string) | null; onPick: () => void }> = ({ bar, y, step, most, tools, absorbed, text, onPick }) => {
  const level = bar.levels.find(item => item[0] === y), mark = tools.imbalance ? bar.imbalance.find(item => item[0] === y) : undefined, top = (y + 1) * step;
  const part = (a: number | null, b: number | null) => { if (a === null || b === null) return null; const h = Math.min(Math.max(a, b), top), l = Math.max(Math.min(a, b), top - step); return h > l ? { top: `${(top - h) / step * 100}%`, height: `calc(${(h - l) / step * 100}% + ${l <= top - step ? 1 : 0}px)` } : null; }; // 1 px de plus : la bougie traverse le filet entre deux prix
  const wick = tools.candle ? part(bar.h, bar.l) : null, body = tools.candle ? part(bar.o, bar.c) : null, way = bar.o !== null && bar.c !== null && bar.c >= bar.o ? "up" : "down";
  const delta = level ? level[2] - level[1] : 0, vwap = tools.vwap && bar.vwap !== null && bar.vwap <= top && bar.vwap > top - step;
  return <td data-side={level ? delta > 0 ? "buy" : delta < 0 ? "sell" : "even" : undefined} data-poc={level && bar.poc === y || undefined} onClick={level ? onPick : undefined}
    style={level && { "--force": `${Math.round(6 + 34 * Math.min(1, Math.abs(delta) / most))}%` } as React.CSSProperties}>
    {wick && <i className="fp-wick" data-way={way} style={wick} />}{body && <i className="fp-body" data-way={way} style={body} />}
    {vwap && <i className="fp-vwap" style={{ top: `${(top - bar.vwap!) / step * 100}%` }} />}{absorbed && <em title="Absorption">A</em>}
    {level && text && <div><span className="fp-sell" data-imb={mark?.[1] === 1 || undefined}>{text(level[1])}</span><span className="fp-buy" data-imb={mark?.[2] === 1 || undefined}>{text(level[2])}</span></div>}</td>;
};

const tight = (value: number) => usd(value).replace(/\s/g, "");
/** Ordres en attente au prix de la ligne, puis leur cumul depuis le prix ; sans relevé à ce prix, la quantité est inconnue. */
const BookCell: React.FC<{ row: BookRow | undefined; depth: BookRow | undefined; most: number; text: boolean }> = ({ row, depth, most, text }) => {
  if (!row) return <td className="fp-book">{text && "—"}</td>;
  const [, buy, sell, lost] = row, side = buy >= sell ? 1 : 2, value = row[side];
  return <td className="fp-book" title={lost ? "Minimum : des exchanges ne publient pas ce prix" : undefined}><i data-way={side === 1 ? "up" : "down"} style={{ width: `${100 * value / most}%` }} />
    {text && <div><span>{lost ? "≥" : ""}{tight(value)}</span>{depth && <small>{depth[3] ? "≥" : ""}{tight(depth[side])}</small>}</div>}</td>;
};
/** Volume échangé à ce prix : achats puis ventes ; zone de valeur en bleu, prix le plus échangé en rouge. */
const ProfileCell: React.FC<{ doc: FootDoc; y: number; row: FootDoc["profile"][number] | undefined; most: number; text: boolean }> = ({ doc, y, row, most, text }) => {
  const area = doc.area, mark = !area ? "" : y === area.poc ? "POC" : y === area.vah ? "VAH" : y === area.val ? "VAL" : "", node = doc.nodes.high.includes(y) ? "high" : doc.nodes.low.includes(y) ? "low" : undefined;
  return <td className="fp-prof" data-zone={zoneOf(doc, y)} data-node={node} title={row ? `${exact(row[1])} : achats ${exact(row[2])}, ventes ${exact(row[1] - row[2])}` : undefined}>
    {row && <><i style={{ width: `${100 * row[2] / most}%` }} /><i style={{ left: `${100 * row[2] / most}%`, width: `${100 * (row[1] - row[2]) / most}%` }} /></>}{text && mark && <span>{mark}</span>}</td>;
};
const zoneOf = (doc: FootDoc, y: number) => !doc.area ? undefined : y === doc.area.poc ? "poc" : y >= doc.area.val && y <= doc.area.vah ? "in" : "out";

export const KIND: Record<OiKind, string> = { new_longs: "Nouveaux longs", new_shorts: "Nouveaux shorts", short_cover: "Shorts rachetés", long_exit: "Longs sortis" };
/** Une bougie du petit graphique : barres depuis la ligne du milieu, et courbes qui se suivent d'une bougie à l'autre. */
const PaneCell: React.FC<{ bars: FootBar[]; i: number; pane: Pane; most: number; widest: number; onPick: () => void }> = ({ bars, i, pane, most, widest, onPick }) => {
  const bar = bars[i], line = (key: "net_longs" | "net_shorts" | "cvd", way: string) => <polyline data-way={way} points={[i - 1, i, i + 1].flatMap((k, n) => { const value = bars[k]?.[key]; return value === null || value === undefined ? [] : [`${n * 100 - 50},${50 - 44 * value / widest}`]; }).join(" ")} />;
  const block = (value: number, way: string) => { const size = 44 * Math.abs(value) / most; return <i data-way={way} style={{ height: `${size}%`, top: `${value > 0 ? 50 - size : 50}%` }} />; };
  const known = pane === "positions" ? bar.oi_delta !== null : pane === "cvd" ? bar.delta !== null : bar.liq_known || bar.long_liq > 0 || bar.short_liq > 0;
  if (!known) return <td className="fp-panel" onClick={onPick}>—</td>;
  return <td className="fp-panel" onClick={onPick}>{pane === "positions" ? block(bar.oi_delta!, bar.oi_kind ?? "flat") : pane === "cvd" ? block(bar.delta!, bar.delta! >= 0 ? "up" : "down") : <>{block(bar.short_liq, "up")}{block(-bar.long_liq, "down")}</>}
    {pane !== "liquidations" && <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">{pane === "cvd" ? line("cvd", "cvd") : <>{line("net_longs", "up")}{line("net_shorts", "down")}</>}</svg>}</td>;
};
const LEGEND: Record<Pane, [string, string][]> = { positions: [["new_longs", "Nouveaux longs"], ["new_shorts", "Nouveaux shorts"], ["short_cover", "Shorts rachetés"], ["long_exit", "Longs sortis"]], cvd: [["up", "Achats"], ["down", "Ventes"], ["cvd", "CVD"]], liquidations: [["up", "Shorts"], ["down", "Longs"]] };

type Hold = { price: number; y: number };
interface TableProps { doc: FootDoc; orders: OrdersDoc | null; look: Look; tools: Tools; pane: Pane; onPane: (pane: Pane) => void; short: boolean; zoom: Zoom; /** réglage en cours, doigts posés */ moving: Zoom | null; onZoom: (zoom: Zoom, done: boolean) => void; onCell: (bar: FootBar, level: number) => void; onBar: (bar: FootBar) => void; onPanel: (bar: FootBar) => void }
const FootTable: React.FC<TableProps> = ({ doc, orders, look, tools, pane, onPane, short, zoom, moving, onZoom, onCell, onBar, onPanel }) => {
  const { bars, price_step: step } = doc, { columns, price, line } = look, end = Math.max(0, bars.length - columns), left = price + look.profile;
  const box = useRef<HTMLDivElement>(null), scale = moving ?? zoom, cell = moving ? Math.round(between(9, look.plot * moving.x / look.base, look.plot)) : look.cell;
  /** Première bougie visible ; `null` suit la dernière bougie close. */
  const [from, setFrom] = useState<number | null>(null);
  const found = from === null ? -1 : bars.findIndex(bar => bar.at === from), first = found < 0 ? end : Math.min(found, end);
  const row = useMemo(() => { const ranks = bars.slice(end).flatMap(bar => bar.levels.map(level => level[0])); return rowOf(look, scale, ranks.length ? Math.max(...ranks) - Math.min(...ranks) + 1 : look.rows); }, [bars, end, look, scale]);
  const fresh = useMemo(() => rowsOf(bars, first, columns, step, Math.max(1, Math.floor(look.room / row))), [bars, first, columns, step, look.room, row]);
  // Doigts posés : mêmes prix, seule leur taille change ; ils sont relus au relâchement.
  const steady = useRef(fresh); if (!moving) steady.current = fresh;
  const rows = steady.current;
  const last = [...bars].reverse().find(bar => bar.c !== null)?.c ?? null, now = last === null ? null : Math.floor(last / step + 1e-9);

  // Position : ce qui est sous les doigts y reste ; sinon la bougie et le prix suivis.
  const placed = useRef({ x: -1, y: -1 }), under = useRef<{ index: number; x: number } | null>(null), hold = useRef<Hold | null>(null);
  useLayoutEffect(() => {
    const node = box.current; if (!node || !rows.length) return;
    if (under.current) node.scrollLeft = under.current.index * cell + left - under.current.x; else node.scrollLeft = first * cell;
    const at = hold.current ?? { price: last ?? (rows[0] + rows[rows.length - 1]) / 2 * step, y: line + look.room / 2 };
    node.scrollTop = line + (rows[0] + 1 - at.price / step) * row - at.y;
    if (under.current && !moving) { const index = between(0, Math.round(node.scrollLeft / cell), end); under.current = null; node.scrollLeft = index * cell; setFrom(index >= end ? null : bars[index].at); }
    placed.current = { x: node.scrollLeft, y: node.scrollTop };
  }, [doc.end_ms, step, look, bars.length, cell, row, rows[0], moving === null]); // eslint-disable-line react-hooks/exhaustive-deps
  const priceAt = (y: number) => (rows[0] + 1 - (box.current!.scrollTop + y - line) / row) * step;
  const onScroll = () => {
    const node = box.current!; if (moving || Math.abs(node.clientWidth - (look.width - look.trades)) > 1) return;
    if (Math.abs(node.scrollTop - placed.current.y) >= 2) { placed.current.y = -9; const y = line + look.room / 2; hold.current = { price: priceAt(y), y }; }
    if (Math.abs(node.scrollLeft - placed.current.x) >= 2) { placed.current.x = -9; const at = Math.round(node.scrollLeft / cell); setFrom(at >= end ? null : bars[Math.max(0, at)].at); }
  };

  // Colonne des prix, tirée d'un doigt ou à la souris : vers le bas condense les prix, vers le haut les agrandit.
  const pull = useRef<{ y: number; from: Zoom; value: Zoom } | null>(null);
  // Deux doigts, ou Ctrl et la molette : largeur et hauteur séparément.
  const grip = (x: number, y: number) => { const node = box.current!, area = node.getBoundingClientRect(), at = x - area.left; under.current = { index: (node.scrollLeft + at - left) / cell, x: at }; hold.current = { price: priceAt(y - area.top), y: y - area.top }; };
  const tie = useRef({ grip, scale, look, onZoom }); tie.current = { grip, scale, look, onZoom };
  useEffect(() => {
    const node = box.current; if (!node) return;
    let start: { dx: number; dy: number; zoom: Zoom } | null = null, wheel = 0, value: Zoom = AUTO;
    const send = (next: Zoom, done: boolean) => { value = holdZoom(next, tie.current.look); tie.current.onZoom(value, done); };
    const spread = (event: TouchEvent) => { const [a, b] = [event.touches[0], event.touches[1]]; return { dx: Math.abs(a.clientX - b.clientX), dy: Math.abs(a.clientY - b.clientY), x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 }; };
    const down = (event: TouchEvent) => { if (event.touches.length !== 2) return; pull.current = null; if (event.cancelable) event.preventDefault(); const { dx, dy, x, y } = spread(event); tie.current.grip(x, y); start = { dx, dy, zoom: tie.current.scale }; send(start.zoom, false); };
    const move = (event: TouchEvent) => {
      if (!start || event.touches.length < 2) return; if (event.cancelable) event.preventDefault();
      const { dx, dy, x, y } = spread(event), area = node.getBoundingClientRect(), far = Math.max(start.dx, start.dy) * 0.4;
      if (under.current) under.current.x = x - area.left; if (hold.current) hold.current.y = y - area.top;
      // Un geste presque droit ne règle que son sens.
      send({ x: start.dx > far ? start.zoom.x * dx / start.dx : start.zoom.x, y: start.dy > far ? start.zoom.y * dy / start.dy : start.zoom.y }, false);
    };
    const up = (event: TouchEvent) => { if (start && event.touches.length < 2) { start = null; send(value, true); } };
    const turn = (event: WheelEvent) => {
      if (!event.ctrlKey) return; event.preventDefault(); if (!wheel) tie.current.grip(event.clientX, event.clientY); window.clearTimeout(wheel);
      const by = Math.exp(-(event.deltaY || event.deltaX) / 300), { x, y } = tie.current.scale; send(event.shiftKey ? { x, y: y * by } : { x: x * by, y }, false); wheel = window.setTimeout(() => { wheel = 0; send(value, true); }, 250);
    };
    node.addEventListener("touchstart", down, { passive: false }); node.addEventListener("touchmove", move, { passive: false }); node.addEventListener("touchend", up); node.addEventListener("touchcancel", up); node.addEventListener("wheel", turn, { passive: false });
    return () => { window.clearTimeout(wheel); node.removeEventListener("touchstart", down); node.removeEventListener("touchmove", move); node.removeEventListener("touchend", up); node.removeEventListener("touchcancel", up); node.removeEventListener("wheel", turn); };
  }, [rows.length === 0]); // eslint-disable-line react-hooks/exhaustive-deps

  const onAxis = (event: React.PointerEvent) => (event.target as Element).closest("tbody th") !== null;
  const drag = {
    onPointerDown: (event: React.PointerEvent<HTMLDivElement>) => {
      if (!event.isPrimary || event.button > 0 || !onAxis(event)) return;
      const area = event.currentTarget.getBoundingClientRect(); grip(area.left + left, event.clientY); under.current = null; pull.current = { y: event.clientY, from: scale, value: scale }; event.currentTarget.setPointerCapture?.(event.pointerId);
    },
    onPointerMove: (event: React.PointerEvent) => { const held = pull.current; if (!held || !event.isPrimary) return; held.value = holdZoom({ x: held.from.x, y: held.from.y * Math.exp((held.y - event.clientY) / 160) }, look); onZoom(held.value, false); },
    onPointerUp: () => { const held = pull.current; if (held) { pull.current = null; onZoom(held.value, true); } },
    onPointerCancel: () => { const held = pull.current; if (held) { pull.current = null; onZoom(held.value, true); } },
  };

  const seen = bars.slice(first, first + columns).flatMap(bar => bar.levels), sizes = seen.flatMap(level => [level[1], level[2]]), unit = unitOf(Math.max(0, ...sizes));
  const text = (value: number) => amountOf(value, unit), signs = Math.max(2, ...sizes.map(value => text(value).length));
  const total = (value: number | null, sign = false) => value === null ? "—" : `${!/[1-9]/.test(text(Math.abs(value))) ? "" : value < 0 ? "\u2212" : sign ? "+" : ""}${text(Math.abs(value))}`;
  const way = (value: number | null) => value === null ? undefined : value >= 0 ? "up" : "down";
  // Bougies ou lignes serrées : une étiquette sur plusieurs, jamais l'une sur l'autre.
  const numbers = cell >= 46 && row >= 14, every = Math.max(1, Math.ceil(44 / cell)), each = Math.max(1, Math.ceil(13 / row));
  const body = useMemo(() => {
    const most = Math.max(1, ...seen.map(level => Math.abs(level[2] - level[1]))), volumes = new Map(doc.profile.map(item => [item[0], item])), widest = Math.max(1, ...rows.map(y => volumes.get(y)?.[1] ?? 0));
    const absorbed = new Set(tools.absorption ? doc.readings.absorption.map(item => `${item.bar}|${item.level}`) : []);
    const same = tools.book && orders && orders.middle !== null && Math.abs(orders.price_step / step - 1) < 1e-6 ? orders : null, held = new Map(same?.rows.map(item => [item[0], item])), depth = new Map(look.cumulative ? same?.depth.map(item => [item[0], item]) : []);
    const deepest = Math.max(1, ...rows.map(y => held.get(y)).map(item => item ? Math.max(item[1], item[2]) : 0));
    return <tbody>{rows.map((y, k) => <tr key={y} data-now={y === now || undefined}><th scope="row" data-zone={tools.profile ? zoneOf(doc, y) : undefined}>{tools.profile && !look.profile && <i style={{ width: `${88 * (volumes.get(y)?.[1] ?? 0) / widest}%` }} />}<span>{(k % each === 0 || y === now) && px(y * step, step)}</span></th>
      {look.profile > 0 && <ProfileCell doc={doc} y={y} row={volumes.get(y)} most={widest} text={each === 1} />}
      {bars.map((bar, i) => <Cell key={bar.at} bar={bar} y={y} step={step} most={most} tools={tools} absorbed={absorbed.has(`${i}|${y}`)} text={numbers ? text : null} onPick={() => onCell(bar, y)} />)}{look.book > 0 && <BookCell row={held.get(y)} depth={depth.get(y)} most={deepest} text={each === 1} />}</tr>)}</tbody>;
  }, [doc, orders, tools, rows, first, columns, numbers, each, look.profile, look.book, look.cumulative]); // eslint-disable-line react-hooks/exhaustive-deps

  const foot = useMemo(() => {
    const amounts: [string, (bar: FootBar) => React.ReactNode, ((bar: FootBar) => number | null)?][] = [
      ...(look.totals ? [["Delta", (bar: FootBar) => total(bar.delta, true), (bar: FootBar) => bar.delta], ["Volume", (bar: FootBar) => total(bar.buy === null || bar.sell === null ? null : bar.buy + bar.sell)]] as typeof amounts : []),
      ...(look.flow ? [["Max / min", (bar: FootBar) => bar.max === null || bar.min === null ? "—" : <><b data-way="up">{total(bar.max)}</b>/<b data-way="down">{total(bar.min)}</b></>], ["CVD", (bar: FootBar) => total(bar.cvd, true), (bar: FootBar) => bar.cvd]] as typeof amounts : [])];
    if (!amounts.length && !look.pane) return null;
    // « Max / min » porte deux montants : sa police se réduit pour qu’ils tiennent dans la colonne.
    const pair = Math.max(1, ...bars.map(bar => `${total(bar.max)}/${total(bar.min)}`.length)), fit = (name: string) => name === "Max / min" ? { fontSize: `min(calc(var(--line) * .5), ${(cell - 4) / pair / 0.62}px)` } : undefined;
    const max = (pick: (bar: FootBar) => (number | null)[]) => Math.max(0, ...bars.slice(first, first + columns).flatMap(pick).map(value => Math.abs(value ?? 0)));
    const most = max(bar => pane === "positions" ? [bar.oi_delta] : pane === "cvd" ? [bar.delta] : [bar.long_liq, bar.short_liq]), widest = max(bar => pane === "cvd" ? [bar.cvd] : [bar.net_longs, bar.net_shorts]);
    // Résumé du profil et du carnet, sous leur colonne.
    const nodes: React.ReactNode[] = [<b data-way={way(doc.profile_delta)}>{total(doc.profile_delta, true)}</b>, `HVN ${doc.nodes.high.length}`, `LVN ${doc.nodes.low.length}`];
    const balance = orders?.balance, gap = orders?.spread, buying = balance ? Math.round(balance.buy_pct) : null, note = balance ? `Ordres jusqu’à ${num(balance.pct, 2)} % du prix` : undefined;
    const share: React.ReactNode[] = [buying === null ? "—" : <b data-way="up" title={note}>{look.cumulative && "Achats "}{buying} %</b>, buying === null ? "—" : <b data-way="down" title={note}>{look.cumulative && "Ventes "}{100 - buying} %</b>], spread = gap ? <span title={`Écart ${VENUE_LABEL[gap.venue]}`}>{look.cumulative && "Écart "}{num(gap.bps, gap.bps < 0.095 ? 2 : gap.bps < 9.95 ? 1 : 0)} pb</span> : "—";
    const books = amounts.length > 2 ? [...share, spread] : [share[0], spread];
    return <tfoot>{amounts.map(([name, show, tone], k) => <tr key={name}><th scope="row">{name}</th>{look.profile > 0 && <td className="fp-prof">{nodes[k]}</td>}{bars.map(bar => <td key={bar.at} style={fit(name)} data-way={tone && way(tone(bar))}>{show(bar)}</td>)}{look.book > 0 && <td className="fp-book">{books[k]}</td>}</tr>)}
      {look.pane && <><tr className="fp-tabs"><td colSpan={bars.length + 1 + Number(look.profile > 0) + Number(look.book > 0)}><div style={{ width: look.width - look.trades }} role="group" aria-label="Petit graphique">
        {PANES.map(([name, label]) => <button type="button" className="fp-key" key={name} aria-pressed={pane === name} onClick={() => onPane(name)}>{label}</button>)}
        {look.cumulative && <span>{LEGEND[pane].map(([way, label]) => <small key={way}><i data-way={way} />{label}</small>)}</span>}</div></td></tr>
        <tr className="fp-tall"><th scope="row">{pane === "positions" && short ? <small>dès 5 min</small> : pane === "liquidations" && !doc.liq_sources.length ? <small>non publié</small> : most > 0 && <><small>+{tight(most)}</small><small>{"\u2212"}{tight(most)}</small></>}</th>{look.profile > 0 && <td className="fp-prof" />}
          {bars.map((bar, i) => <PaneCell key={bar.at} bars={bars} i={i} pane={pane} most={most || 1} widest={widest || 1} onPick={() => onPanel(bar)} />)}{look.book > 0 && <td className="fp-book" />}</tr></>}</tfoot>;
  }, [doc, orders, look, unit, pane, short, first]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!rows.length) return <p className="mk-state">Aucune transaction lue sur cette période.</p>;
  return <div className="fp-box" ref={box} onScroll={onScroll} {...drag} tabIndex={0} role="region" aria-label={`Footprint, en ${UNIT[unit][1]} : ventes à gauche, achats à droite`} data-fine={!numbers || undefined}
    style={{ "--row": `${row}px`, "--line": `${line}px`, "--panel": `${look.panel}px`, "--tabs": `${look.tabs}px`, "--price": `${price}px`, "--size": `${between(7.5, row * 0.62, Math.min(14, (cell - 14) / 2 / signs / 0.62))}px`, height: look.height } as React.CSSProperties}>
    <table style={{ width: left + cell * bars.length + look.book }}>
      <colgroup><col style={{ width: price }} />{look.profile > 0 && <col style={{ width: look.profile }} />}{bars.map(bar => <col key={bar.at} style={{ width: cell }} />)}{look.book > 0 && <col style={{ width: look.book }} />}</colgroup>
      <thead><tr><th scope="col">{UNIT[unit][0]}</th>{look.profile > 0 && <th scope="col" className="fp-prof">Profil</th>}{bars.map((bar, i) => { const label = (bars.length - 1 - i) % every === Math.floor(every / 2); return <th scope="col" key={bar.at} data-label={label || undefined}><button type="button" className="fp-hour" onClick={() => onBar(bar)} aria-label={`Transactions de ${stamp(bar.at, doc.served_ms)} UTC`}>{label && stamp(bar.at, bar.at)}{bar.gaps.length > 0 && cell >= 60 && <em title={`Lecture incomplète : ${names(bar.gaps)}`}>!</em>}</button></th>; })}{look.book > 0 && <th scope="col" className="fp-book">{look.cumulative ? <div><span>Carnet</span><small>Cumul</small></div> : "Carnet"}</th>}</tr></thead>
      {body}{foot}
    </table></div>;
};

const FLOORS = [0, 10_000, 50_000];
/** Dernières exécutions, dans la même hauteur que le graphique ; l'en-tête filtre par montant. */
const Trades: React.FC<{ live: LiveDoc | null; look: Look }> = ({ live, look }) => {
  const [floor, setFloor] = useSetting("footprint.montant", 0), rows = (live?.recent ?? []).filter(row => row[3] >= floor), wide = look.trades > 100;
  return <div className="fp-trades" style={{ width: look.trades, height: look.height, lineHeight: `${look.line}px` }}>
    <button type="button" className="fp-key" style={{ height: look.line }} aria-label={`Montant minimum : ${floor ? `${floor / 1000} k$` : "aucun"}`} onClick={() => setFloor(FLOORS[(FLOORS.indexOf(floor) + 1) % FLOORS.length])}><b>{floor ? `≥ ${floor / 1000}k` : "Tout"}</b>{wide && live?.per_second != null && <small>{num(live.per_second, live.per_second < 1 ? 2 : 1)} /s</small>}</button>
    <ol aria-label="Dernières transactions">{rows.slice(0, Math.max(1, Math.floor(look.height / look.line) - 1)).map((row, i) =>
      <li key={`${row[0]}|${row[1]}|${i}`} title={`${clock(row[0])} UTC · ${VENUE_LABEL[row[1]]} · ${px(row[2])} $`}>{wide && <><small>{clock(row[0])}</small><small>{px(row[2])}</small></>}<b data-way={row[4] ? "up" : "down"}>{row[4] ? "+" : "\u2212"}{usd(row[3])}</b></li>)}{!rows.length && <li>—</li>}</ol></div>;
};

/** Plein écran : la page reste derrière, figée. Retour d'Android, Échap ou le même bouton : tout redevient normal. */
function useFull(): { full: boolean; height: number; toggle: () => void; root: React.RefObject<HTMLElement> } {
  const root = useRef<HTMLElement>(null), [full, setFull] = useState(false), [height, setHeight] = useState(() => window.innerHeight);
  useEffect(() => {
    if (!full) return;
    const node = root.current, page = document.documentElement, before = page.style.overflow;
    let entered = false;
    const size = () => setHeight(window.innerHeight), key = (event: KeyboardEvent) => { if (event.key === "Escape") setFull(false); };
    const change = () => { if (document.fullscreenElement) entered = true; else if (entered) setFull(false); size(); };
    page.style.overflow = "hidden"; size();
    window.addEventListener("resize", size); document.addEventListener("keydown", key); document.addEventListener("fullscreenchange", change);
    // Refusé ou absent (iPhone) : le graphique couvre quand même toute la page.
    node?.requestFullscreen?.().catch(() => undefined);
    return () => {
      page.style.overflow = before;
      window.removeEventListener("resize", size); document.removeEventListener("keydown", key); document.removeEventListener("fullscreenchange", change);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
  }, [full]);
  return { full, height, toggle: () => setFull(value => !value), root };
}

export const Footprint: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["footprint"]), { ref, width } = useWidth(), { full, height, toggle, root } = useFull();
  const [pane, setPane] = useSetting<Pane>("footprint.panneau", "positions");
  const [saved, setSaved] = useSetting<Partial<Tools>>("footprint.fx", {}), [zoom, setZoom] = useSetting<Zoom>("footprint.vue", AUTO), [moving, setMoving] = useState<Zoom | null>(null), [centered, setCentered] = useState(0), [menu, setMenu] = useState(false);
  const tools = useMemo(() => ({ ...startOf(width), ...saved }), [saved, width]), active = TOOLS.filter(([key]) => tools[key]).length;
  const look = useMemo(() => lookOf(width, tools, zoom, full ? height - BAR - 28 : null), [width, tools, zoom, full, height]);
  const auto = zoom.x === 1 && zoom.y === 1, by = (factor: number) => setZoom(holdZoom({ ...zoom, x: zoom.x * factor }, look));
  const key = `${symbol}|${scope.source}|${scope.interval}`;
  const state = useSteady(useTape("footprint", { symbol, source: scope.source, interval: scope.interval, ratio: RATIO, fit: look.columns, rows: look.rows }), key);
  const group = state.kind === "ready" ? state.doc.group : null;
  const orders = useSteady(useTape("orders", tools.book && group ? { symbol, source: scope.source, step: group } : null), key), live = useTape("live", tools.trades ? { symbol, source: scope.source } : null);
  const [picked, setPicked] = useState<{ key: string; at: number; price: number | null; panel?: boolean } | null>(null), open = picked?.key === key ? picked : null;
  return <div data-testid="footprint-reel"><ScopeBar scope={scope} path={footprintPath} />
    <section className="mk-block fp-one-block" aria-label="Footprint" ref={root} data-full={full || undefined}>
      <div className="fp-bar"><button type="button" className="fp-fx" aria-expanded={menu} aria-label={`Indicateurs : ${active} affichés`} onClick={() => setMenu(!menu)}><i>fx</i><b>{active}</b></button>
        {full && <strong>{baseOf(symbol)} · {TAPE_INTERVAL_LABEL[scope.interval]}</strong>}
        <span>{!auto && <button type="button" className="fp-auto" onClick={() => { setZoom(AUTO); setCentered(centered + 1); }}>Auto</button>}<button type="button" className="fp-key" aria-label="Dézoomer" disabled={look.columns >= Math.min(48, Math.floor(look.plot / 9))} onClick={() => by(1 / 1.5)}><Icon name="minus" /></button><button type="button" className="fp-key" aria-label="Zoomer" disabled={look.columns <= 1} onClick={() => by(1.5)}><Icon name="plus" /></button>
          <button type="button" className="fp-key" aria-label={full ? "Réduire" : "Plein écran"} aria-pressed={full} onClick={toggle}><Icon name={full ? "shrink" : "expand"} /></button></span></div>
      {menu && <><div className="fp-veil" onClick={() => setMenu(false)} /><div className="fp-tools" role="group" aria-label="Indicateurs">{TOOLS.map(([name, label]) => <label key={name}><input type="checkbox" checked={tools[name]} onChange={() => setSaved({ ...saved, [name]: !tools[name] })} />{label}</label>)}</div></>}
      <div ref={ref} className="fp-stage"><Ready state={state}>{doc => {
        const missing = [...new Set(doc.bars.slice(-look.columns).flatMap(bar => bar.gaps))];
        const bar = open && doc.bars.find(item => item.at === open.at), y = open?.price == null ? null : Math.floor(open.price / doc.price_step), level = bar?.levels.find(item => item[0] === y);
        return <><div className="fp-frame mk-invert">
          <FootTable key={`${key}|${centered}`} doc={doc} orders={orders.kind === "ready" ? orders.doc : null} look={look} tools={tools} pane={pane} onPane={setPane} short={scope.interval === "1m"} zoom={zoom} moving={moving} onZoom={(next, done) => { if (done) setZoom(next); setMoving(done ? null : next); }} onPanel={item => setPicked({ key, at: item.at, price: null, panel: true })} onCell={(item, rank) => setPicked({ key, at: item.at, price: (rank + 0.5) * doc.price_step })} onBar={item => setPicked({ key, at: item.at, price: null })} />
          {tools.trades && <Trades live={live.kind === "ready" ? live.doc : null} look={look} />}</div>
          {bar && level && <p className="fp-sheet fp-exact" role="status" aria-label="Détail du prix"><b>{stamp(bar.at, bar.at)} · {px(level[0] * doc.price_step, doc.price_step)}</b><span data-way="down">Ventes {exact(level[1])}</span><span data-way="up">Achats {exact(level[2])}</span><button type="button" className="fp-key" aria-label="Fermer" onClick={() => setPicked(null)}>×</button></p>}
          {bar && open?.panel && <p className="fp-sheet fp-exact" role="status" aria-label="Détail du petit graphique"><b>{stamp(bar.at, bar.at)}</b>
            {pane === "positions" ? <><span className="fp-kind" data-kind={bar.oi_kind ?? undefined}>{bar.oi_kind ? KIND[bar.oi_kind] : "Positions"} {signed(bar.oi_delta)}</span><span data-way="up">Longs nets {signed(bar.net_longs)}</span><span data-way="down">Shorts nets {signed(bar.net_shorts)}</span></>
              : pane === "cvd" ? <><span>Delta {signed(bar.delta)}</span><span>CVD {signed(bar.cvd)}</span></> : !doc.liq_sources.length ? <span>Cet exchange ne publie pas ses liquidations</span> : <><span data-way="up">Shorts liquidés {bar.liq_known ? "" : "≥ "}{exact(bar.short_liq)}</span><span data-way="down">Longs liquidés {bar.liq_known ? "" : "≥ "}{exact(bar.long_liq)}</span><small>{names(doc.liq_sources)}</small></>}<button type="button" className="fp-key" aria-label="Fermer" onClick={() => setPicked(null)}>×</button></p>}
          {open && open.price === null && !open.panel && <div className="fp-sheet"><CandleTrades scope={scope} from={open.at} to={open.at + doc.step_ms} count={5} onClose={() => setPicked(null)} /></div>}
          {missing.length > 0 && <p className="fp-partial" role="note"><em>!</em> {names(missing)} incomplet : montants minimums</p>}</>;
      }}</Ready></div></section>
    <Instruments scope={scope} doc={state.kind === "ready" ? state.doc : null} /></div>;
};
