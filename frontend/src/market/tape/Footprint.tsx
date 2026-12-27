/** EX-MKT-23 · footprint en un seul graphique : indicateurs au choix (fx), zoom et plein écran. Les agents lisent l'API, pas cet écran. */
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { baseOf, nativeDecimal } from "../format";
import { Icon } from "../icons";
import { footprintPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import { TAPE_INTERVAL_LABEL, type Execution, type FootBar, type FootDoc, type OrdersDoc } from "./contract";
import { CandleTrades } from "./FlowViews";
import { clock, names, num, px, Ready, ScopeBar, stamp, usd, useScope, useSetting, useWidth } from "./ui";

/** Indicateurs posés sur le graphique : aucun n'ajoute de tableau en dessous. */
const TOOLS = [["imbalance", "Déséquilibres ×3"], ["candle", "Bougies"], ["profile", "Volume par prix"], ["totals", "Delta et volume"], ["book", "Carnet d’ordres"], ["trades", "Transactions"], ["vwap", "VWAP"], ["absorption", "Absorption"]] as const;
type Tool = (typeof TOOLS)[number][0];
export type Tools = Record<Tool, boolean>;
export const START: Tools = { imbalance: true, candle: true, profile: true, totals: true, book: true, trades: false, vwap: false, absorption: false };
const RATIO = 3, WIDE = 700, BAR = 48;
export const ROWS = 12, ZOOM = { in: -3, out: 4 };
const exact = (value: number) => `${nativeDecimal(value.toFixed(0))} $`;

/** `zoom` négatif : moins de bougies, plus grandes. Positif : plus de bougies ; trop étroites, elles perdent leurs nombres et gardent leur couleur. */
export interface Look { columns: number; cell: number; price: number; book: number; trades: number; row: number; line: number; rows: number; width: number; numbers: boolean; totals: boolean; height: number }
export function lookOf(width: number, tools: Tools, zoom = 0, height: number | null = null): Look {
  const wide = width >= WIDE && (height === null || height > 500), line = wide ? 32 : 23, side = wide ? 84 : 62, book = tools.book ? wide ? 84 : 50 : 0, trades = tools.trades ? wide ? 190 : 72 : 0;
  const plot = Math.max(60, width - side - book - trades), base = Math.max(2, Math.min(12, Math.floor(plot / (wide ? 84 : 60))));
  const columns = Math.max(1, Math.min(48, Math.floor(plot / 9), zoom < 0 ? Math.max(1, base + zoom) : Math.round(base * 1.5 ** zoom))), cell = Math.floor(plot / columns);
  const totals = tools.totals && cell >= 36, fixed = line * (totals ? 3 : 1), room = height === null ? line * (ROWS + (tools.totals && !totals ? 2 : 0)) : height - fixed;
  const row = Math.max(9, Math.floor(room / 40), Math.round(line * (zoom < 0 ? 1.2 ** -zoom : 0.8 ** zoom))), rows = Math.max(6, Math.min(40, Math.floor(room / row)));
  return { columns, cell, price: side + plot - cell * columns, book, trades, row, line, rows, width, numbers: cell >= (wide ? 64 : 46) && row >= 15, totals, height: rows * row + fixed };
}
/** Quatre signes au plus dans une case ; la valeur exacte se lit en la touchant. */
export const amountOf = (value: number, millions: boolean): string => millions ? value < 5e3 ? "0" : num(value / 1e6, value < 9.95e5 ? 2 : value < 9.95e7 ? 1 : 0).replace(/\s/g, "") : num(value / 1e3, 0).replace(/\s/g, "");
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
  const part = (a: number | null, b: number | null) => { if (a === null || b === null) return null; const h = Math.min(Math.max(a, b), top), l = Math.max(Math.min(a, b), top - step); return h > l ? { top: `${(top - h) / step * 100}%`, height: `${(h - l) / step * 100}%` } : null; };
  const wick = tools.candle ? part(bar.h, bar.l) : null, body = tools.candle ? part(bar.o, bar.c) : null, way = bar.o !== null && bar.c !== null && bar.c >= bar.o ? "up" : "down";
  const delta = level ? level[2] - level[1] : 0, vwap = tools.vwap && bar.vwap !== null && bar.vwap <= top && bar.vwap > top - step;
  return <td data-side={level ? delta > 0 ? "buy" : delta < 0 ? "sell" : "even" : undefined} data-poc={level && bar.poc === y || undefined} onClick={level ? onPick : undefined}
    style={level && { "--force": `${Math.round(10 + 50 * Math.min(1, Math.abs(delta) / most))}%` } as React.CSSProperties}>
    {wick && <i className="fp-wick" data-way={way} style={wick} />}{body && <i className="fp-body" data-way={way} style={body} />}
    {vwap && <i className="fp-vwap" style={{ top: `${(top - bar.vwap!) / step * 100}%` }} />}{absorbed && <em title="Absorption">A</em>}
    {level && text && <div><span className="fp-sell" data-imb={mark?.[1] === 1 || undefined}>{text(level[1])}</span><span className="fp-buy" data-imb={mark?.[2] === 1 || undefined}>{text(level[2])}</span></div>}</td>;
};

/** Ordres en attente au prix de la ligne ; sans relevé à ce prix, la quantité est inconnue. */
const BookCell: React.FC<{ row: OrdersDoc["rows"][number] | undefined; most: number; text: boolean }> = ({ row, most, text }) => {
  if (!row) return <td className="fp-book">{text && "—"}</td>;
  const [, buy, sell, lost] = row, side = buy >= sell ? "up" : "down", value = Math.max(buy, sell);
  return <td className="fp-book" title={lost ? "Minimum : des exchanges ne publient pas ce prix" : undefined}><i data-way={side} style={{ width: `${100 * value / most}%` }} />{text && <span>{lost ? "≥" : ""}{usd(value).replace(/\s/g, "")}</span>}</td>;
};

const FootTable: React.FC<{ doc: FootDoc; orders: OrdersDoc | null; look: Look; tools: Tools; onCell: (bar: FootBar, level: number) => void; onBar: (bar: FootBar) => void }> = ({ doc, orders, look, tools, onCell, onBar }) => {
  const { bars, price_step: step } = doc, { columns, cell, price, row, line, numbers } = look, end = Math.max(0, bars.length - columns);
  const box = useRef<HTMLDivElement>(null);
  /** Première bougie visible ; `null` suit la dernière bougie close. */
  const [from, setFrom] = useState<number | null>(null);
  const found = from === null ? -1 : bars.findIndex(bar => bar.at === from), first = found < 0 ? end : Math.min(found, end);
  const placed = useRef(-1); // position posée par l'écran : seul un geste change la bougie suivie
  useLayoutEffect(() => { if (box.current) { box.current.scrollLeft = first * cell; placed.current = box.current.scrollLeft; } }, [doc.end_ms, look, bars.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const onScroll = () => { if (Math.abs(box.current!.clientWidth - (look.width - look.trades)) > 1 || Math.abs(box.current!.scrollLeft - placed.current) < 2) return; placed.current = -1; const at = Math.round(box.current!.scrollLeft / cell); setFrom(at >= end ? null : bars[Math.max(0, at)].at); };
  const rows = rowsOf(bars, first, columns, step, look.rows), seen = bars.slice(first, first + columns).flatMap(bar => bar.levels);
  const most = Math.max(1, ...seen.map(level => Math.abs(level[2] - level[1]))), millions = Math.max(0, ...seen.flatMap(level => [level[1], level[2]])) >= 1e6;
  const text = (value: number) => amountOf(value, millions);
  const total = (value: number | null, sign = false) => value === null ? "—" : `${!/[1-9]/.test(text(Math.abs(value))) ? "" : value < 0 ? "\u2212" : sign ? "+" : ""}${text(Math.abs(value))}`;
  const volumes = new Map(doc.profile), widest = Math.max(1, ...rows.map(y => volumes.get(y) ?? 0));
  const last = [...bars].reverse().find(bar => bar.c !== null)?.c ?? null, now = last === null ? null : Math.floor(last / step + 1e-9);
  const absorbed = new Set(tools.absorption ? doc.readings.absorption.map(item => `${item.bar}|${item.level}`) : []);
  const held = new Map(tools.book && orders && orders.middle !== null && Math.abs(orders.price_step / step - 1) < 1e-6 ? orders.rows.map(item => [item[0], item]) : []);
  const deepest = Math.max(1, ...rows.map(y => held.get(y)).map(item => item ? Math.max(item[1], item[2]) : 0));
  // Bougies ou lignes serrées : une étiquette sur plusieurs, jamais l'une sur l'autre.
  const every = Math.max(1, Math.ceil(44 / cell)), each = Math.max(1, Math.ceil(13 / row));
  if (!rows.length) return <p className="mk-state">Aucune transaction lue sur cette période.</p>;
  return <div className="fp-box" ref={box} onScroll={onScroll} tabIndex={0} role="region" aria-label={`Footprint, en ${millions ? "millions" : "milliers"} de dollars : ventes à gauche, achats à droite`} data-fine={!numbers || undefined}
    style={{ "--row": `${row}px`, "--line": `${line}px`, "--size": `${Math.min(line * 0.53 * Math.min(1.35, row / line), 22)}px`, height: look.height } as React.CSSProperties}>
    <table style={{ width: price + cell * bars.length + look.book }}>
      <colgroup><col style={{ width: price }} />{bars.map(bar => <col key={bar.at} style={{ width: cell }} />)}{look.book > 0 && <col style={{ width: look.book }} />}</colgroup>
      <thead><tr><th scope="col">{millions ? "M $" : "k $"}</th>{bars.map((bar, i) => { const label = (bars.length - 1 - i) % every === 0; return <th scope="col" key={bar.at} data-label={label || undefined}><button type="button" className="fp-hour" onClick={() => onBar(bar)} aria-label={`Transactions de ${stamp(bar.at, doc.served_ms)} UTC`}>{label && stamp(bar.at, bar.at)}{bar.gaps.length > 0 && cell >= 60 && <em title={`Lecture incomplète : ${names(bar.gaps)}`}>!</em>}</button></th>; })}{look.book > 0 && <th scope="col" className="fp-book">Carnet</th>}</tr></thead>
      <tbody>{rows.map((y, k) => <tr key={y} data-now={y === now || undefined}><th scope="row">{tools.profile && <i style={{ width: `${88 * (volumes.get(y) ?? 0) / widest}%` }} />}<span>{(k % each === 0 || y === now) && px(y * step, step)}</span></th>
        {bars.map((bar, i) => <Cell key={bar.at} bar={bar} y={y} step={step} most={most} tools={tools} absorbed={absorbed.has(`${i}|${y}`)} text={numbers ? text : null} onPick={() => onCell(bar, y)} />)}{look.book > 0 && <BookCell row={held.get(y)} most={deepest} text={each === 1} />}</tr>)}</tbody>
      {look.totals && <tfoot><tr><th scope="row">Delta</th>{bars.map(bar => <td key={bar.at} data-way={bar.delta === null ? undefined : bar.delta >= 0 ? "up" : "down"}>{total(bar.delta, true)}</td>)}{look.book > 0 && <td className="fp-book" />}</tr>
        <tr><th scope="row">Volume</th>{bars.map(bar => <td key={bar.at}>{total(bar.buy === null || bar.sell === null ? null : bar.buy + bar.sell)}</td>)}{look.book > 0 && <td className="fp-book" />}</tr></tfoot>}
    </table></div>;
};

/** Dernières exécutions, dans la même hauteur que le graphique. */
const Trades: React.FC<{ rows: Execution[]; look: Look }> = ({ rows, look }) => <ol className="fp-trades" aria-label="Dernières transactions" style={{ width: look.trades, height: look.height, lineHeight: `${look.line}px` }}>{rows.slice(0, 60).map((row, i) =>
  <li key={`${row[0]}|${row[1]}|${i}`} title={`${clock(row[0])} UTC · ${VENUE_LABEL[row[1]]} · ${px(row[2])} $`}>{look.trades > 100 && <><small>{clock(row[0])}</small><small>{VENUE_LABEL[row[1]]}</small></>}<b data-way={row[4] ? "up" : "down"}>{row[4] ? "+" : "\u2212"}{usd(row[3])}</b></li>)}</ol>;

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
  const [saved, setSaved] = useSetting<Partial<Tools>>("footprint.fx", {}), [zoom, setZoom] = useSetting("footprint.zoom", 0), [menu, setMenu] = useState(false);
  const tools = useMemo(() => ({ ...START, ...saved }), [saved]), active = TOOLS.filter(([key]) => tools[key]).length;
  const look = useMemo(() => lookOf(width, tools, zoom, full ? height - BAR - 28 : null), [width, tools, zoom, full, height]);
  const key = `${symbol}|${scope.source}|${scope.interval}`;
  const state = useSteady(useTape("footprint", { symbol, source: scope.source, interval: scope.interval, ratio: RATIO, fit: look.columns, rows: look.rows }), key);
  const group = state.kind === "ready" ? state.doc.group : null;
  const orders = useSteady(useTape("orders", tools.book && group ? { symbol, source: scope.source, step: group } : null), key), live = useTape("live", tools.trades ? { symbol, source: scope.source } : null);
  const [picked, setPicked] = useState<{ key: string; at: number; price: number | null } | null>(null), open = picked?.key === key ? picked : null;
  return <div data-testid="footprint-reel"><ScopeBar scope={scope} path={footprintPath} />
    <section className="mk-block fp-one-block" aria-label="Footprint" ref={root} data-full={full || undefined}>
      <div className="fp-bar"><button type="button" className="fp-fx" aria-expanded={menu} aria-label={`Indicateurs : ${active} affichés`} onClick={() => setMenu(!menu)}><i>fx</i><b>{active}</b></button>
        {full && <strong>{baseOf(symbol)} · {TAPE_INTERVAL_LABEL[scope.interval]}</strong>}
        <span><button type="button" aria-label="Dézoomer" disabled={zoom >= ZOOM.out} onClick={() => setZoom(zoom + 1)}><Icon name="minus" /></button><button type="button" aria-label="Zoomer" disabled={zoom <= ZOOM.in || look.columns <= 1} onClick={() => setZoom(zoom - 1)}><Icon name="plus" /></button>
          <button type="button" aria-label={full ? "Réduire" : "Plein écran"} aria-pressed={full} onClick={toggle}><Icon name={full ? "shrink" : "expand"} /></button></span></div>
      {menu && <><div className="fp-veil" onClick={() => setMenu(false)} /><div className="fp-tools" role="group" aria-label="Indicateurs">{TOOLS.map(([name, label]) => <label key={name}><input type="checkbox" checked={tools[name]} onChange={() => setSaved({ ...tools, [name]: !tools[name] })} />{label}</label>)}</div></>}
      <div ref={ref} className="fp-stage"><Ready state={state}>{doc => {
        const missing = [...new Set(doc.bars.slice(-look.columns).flatMap(bar => bar.gaps))];
        const bar = open && doc.bars.find(item => item.at === open.at), y = open?.price == null ? null : Math.floor(open.price / doc.price_step), level = bar?.levels.find(item => item[0] === y);
        return <><div className="fp-frame mk-invert">
          <FootTable key={key} doc={doc} orders={orders.kind === "ready" ? orders.doc : null} look={look} tools={tools} onCell={(item, rank) => setPicked({ key, at: item.at, price: (rank + 0.5) * doc.price_step })} onBar={item => setPicked({ key, at: item.at, price: null })} />
          {tools.trades && <Trades rows={live.kind === "ready" ? live.doc.recent : []} look={look} />}</div>
          {bar && level && <p className="fp-sheet fp-exact" role="status" aria-label="Détail du prix"><b>{stamp(bar.at, bar.at)} · {px(level[0] * doc.price_step, doc.price_step)}</b><span data-way="down">Ventes {exact(level[1])}</span><span data-way="up">Achats {exact(level[2])}</span><button type="button" aria-label="Fermer" onClick={() => setPicked(null)}>×</button></p>}
          {open && open.price === null && <div className="fp-sheet"><CandleTrades scope={scope} from={open.at} to={open.at + doc.step_ms} count={5} onClose={() => setPicked(null)} /></div>}
          {missing.length > 0 && <p className="fp-partial" role="note"><em>!</em> {names(missing)} incomplet : montants minimums</p>}</>;
      }}</Ready></div></section></div>;
};
