/** EX-MKT-23 · footprint court : hauteur fixe, puis carnet et transactions côte à côte. Les agents lisent l'API, pas cet écran. */
import React, { useLayoutEffect, useMemo, useRef, useState } from "react";
import { nativeDecimal } from "../format";
import { footprintPath } from "../paths";
import { useSteady, useTape } from "./client";
import type { FootBar, FootDoc } from "./contract";
import { DomTape } from "./Dom";
import { CandleTrades } from "./FlowViews";
import { names, num, px, Ready, ScopeBar, stamp, useScope, useWidth } from "./ui";

/** Prix visibles, quelle que soit la crypto : le serveur regroupe les prix pour que les bougies affichées y tiennent. */
export const ROWS = 12;
const RATIO = 3, WIDE = 700;
const exact = (value: number) => `${nativeDecimal(value.toFixed(0))} $`;
export interface Look { columns: number; cell: number; price: number; row: number; width: number }
export function lookOf(width: number): Look {
  const wide = width >= WIDE, side = wide ? 84 : 58, columns = Math.max(3, Math.min(10, Math.floor((width - side) / (wide ? 84 : 60))));
  const cell = Math.max(48, Math.floor((width - side) / columns));
  return { columns, cell, price: Math.max(side, width - cell * columns), row: wide ? 32 : 23, width };
}
/** Quatre signes au plus dans une case ; la valeur exacte se lit en la touchant. */
export const amountOf = (value: number, millions: boolean): string => millions ? value < 5e3 ? "0" : num(value / 1e6, value < 9.95e5 ? 2 : value < 9.95e7 ? 1 : 0).replace(/\s/g, "") : num(value / 1e3, 0).replace(/\s/g, "");
/** Prix montrés, du plus haut au plus bas : ceux des bougies visibles, complétés jusqu'à `ROWS`. */
export function rowsOf(bars: FootBar[], first: number, columns: number, step: number): number[] {
  let ranks = bars.slice(first, first + columns).flatMap(bar => bar.levels.map(level => level[0]));
  if (!ranks.length) ranks = [...bars].reverse().find(bar => bar.levels.length)?.levels.map(level => level[0]) ?? [];
  if (!ranks.length || !(step > 0)) return [];
  const low = Math.min(...ranks), high = Math.max(...ranks), more = Math.max(0, ROWS - (high - low + 1)), top = high + Math.floor(more / 2);
  return Array.from({ length: high - low + 1 + more }, (_, i) => top - i);
}

const Cell: React.FC<{ bar: FootBar; y: number; step: number; most: number; text: (value: number) => string; onPick: () => void }> = ({ bar, y, step, most, text, onPick }) => {
  const level = bar.levels.find(item => item[0] === y), mark = bar.imbalance.find(item => item[0] === y), top = (y + 1) * step;
  const part = (a: number | null, b: number | null) => { if (a === null || b === null) return null; const h = Math.min(Math.max(a, b), top), l = Math.max(Math.min(a, b), top - step); return h > l ? { top: `${(top - h) / step * 100}%`, height: `${(h - l) / step * 100}%` } : null; };
  const wick = part(bar.h, bar.l), body = part(bar.o, bar.c), way = bar.o !== null && bar.c !== null && bar.c >= bar.o ? "up" : "down";
  const delta = level ? level[2] - level[1] : 0;
  return <td data-side={level ? delta > 0 ? "buy" : delta < 0 ? "sell" : "even" : undefined} data-poc={level && bar.poc === y || undefined} onClick={level ? onPick : undefined}
    style={level && { "--force": `${Math.round(10 + 50 * Math.min(1, Math.abs(delta) / most))}%` } as React.CSSProperties}>
    {wick && <i className="fp-wick" data-way={way} style={wick} />}{body && <i className="fp-body" data-way={way} style={body} />}
    {level && <div><span className="fp-sell" data-imb={mark?.[1] === 1 || undefined}>{text(level[1])}</span><span className="fp-buy" data-imb={mark?.[2] === 1 || undefined}>{text(level[2])}</span></div>}</td>;
};

const FootTable: React.FC<{ doc: FootDoc; look: Look; onCell: (bar: FootBar, level: number) => void; onBar: (bar: FootBar) => void }> = ({ doc, look, onCell, onBar }) => {
  const { bars, price_step: step } = doc, { columns, cell, price, row } = look, end = Math.max(0, bars.length - columns);
  const box = useRef<HTMLDivElement>(null);
  /** Première bougie visible ; `null` suit la dernière bougie close. */
  const [from, setFrom] = useState<number | null>(null);
  const found = from === null ? -1 : bars.findIndex(bar => bar.at === from), first = found < 0 ? end : Math.min(found, end);
  const placed = useRef(-1); // position posée par l'écran : seul un geste change la bougie suivie
  useLayoutEffect(() => { if (box.current) { box.current.scrollLeft = first * cell; placed.current = box.current.scrollLeft; } }, [doc.end_ms, look, bars.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const onScroll = () => { if (Math.abs(box.current!.clientWidth - look.width) > 1 || Math.abs(box.current!.scrollLeft - placed.current) < 2) return; placed.current = -1; const at = Math.round(box.current!.scrollLeft / cell); setFrom(at >= end ? null : bars[Math.max(0, at)].at); };
  const rows = rowsOf(bars, first, columns, step), seen = bars.slice(first, first + columns).flatMap(bar => bar.levels);
  const most = Math.max(1, ...seen.map(level => Math.abs(level[2] - level[1]))), millions = Math.max(0, ...seen.flatMap(level => [level[1], level[2]])) >= 1e6;
  const text = (value: number) => amountOf(value, millions);
  const total = (value: number | null, sign = false) => value === null ? "—" : `${!/[1-9]/.test(text(Math.abs(value))) ? "" : value < 0 ? "\u2212" : sign ? "+" : ""}${text(Math.abs(value))}`;
  const volumes = new Map(doc.profile), widest = Math.max(1, ...rows.map(y => volumes.get(y) ?? 0));
  const last = [...bars].reverse().find(bar => bar.c !== null)?.c ?? null, now = last === null ? null : Math.floor(last / step + 1e-9);
  if (!rows.length) return <p className="mk-state">Aucune transaction lue sur cette période.</p>;
  return <div className="fp-box mk-invert" ref={box} onScroll={onScroll} tabIndex={0} role="region" aria-label={`Footprint, en ${millions ? "millions" : "milliers"} de dollars : ventes à gauche, achats à droite`} style={{ "--row": `${row}px`, "--rows": ROWS } as React.CSSProperties}>
    <table style={{ width: price + cell * bars.length }}>
      <colgroup><col style={{ width: price }} />{bars.map(bar => <col key={bar.at} style={{ width: cell }} />)}</colgroup>
      <thead><tr><th scope="col">{millions ? "M $" : "k $"}</th>{bars.map(bar => <th scope="col" key={bar.at}><button type="button" className="fp-hour" onClick={() => onBar(bar)} aria-label={`Transactions de ${stamp(bar.at, doc.served_ms)} UTC`}>{stamp(bar.at, bar.at)}{bar.gaps.length > 0 && <em title={`Lecture incomplète : ${names(bar.gaps)}`}>!</em>}</button></th>)}</tr></thead>
      <tbody>{rows.map(y => <tr key={y} data-now={y === now || undefined}><th scope="row"><i style={{ width: `${88 * (volumes.get(y) ?? 0) / widest}%` }} /><span>{px(y * step, step)}</span></th>
        {bars.map(bar => <Cell key={bar.at} bar={bar} y={y} step={step} most={most} text={text} onPick={() => onCell(bar, y)} />)}</tr>)}</tbody>
      <tfoot><tr><th scope="row">Delta</th>{bars.map(bar => <td key={bar.at} data-way={bar.delta === null ? undefined : bar.delta >= 0 ? "up" : "down"}>{total(bar.delta, true)}</td>)}</tr>
        <tr><th scope="row">Volume</th>{bars.map(bar => <td key={bar.at}>{total(bar.buy === null || bar.sell === null ? null : bar.buy + bar.sell)}</td>)}</tr></tfoot>
    </table></div>;
};

export const Footprint: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["footprint"]), { ref, width } = useWidth(), look = useMemo(() => lookOf(width), [width]);
  const key = `${symbol}|${scope.source}|${scope.interval}`;
  const state = useSteady(useTape("footprint", { symbol, source: scope.source, interval: scope.interval, ratio: RATIO, fit: look.columns, rows: ROWS }), key);
  const [picked, setPicked] = useState<{ key: string; at: number; price: number | null } | null>(null), open = picked?.key === key ? picked : null;
  return <div data-testid="footprint-reel"><ScopeBar scope={scope} path={footprintPath} />
    <section className="mk-block fp-one-block" aria-label="Footprint, carnet et transactions"><div ref={ref}>
      <Ready state={state}>{doc => {
        const missing = [...new Set(doc.bars.slice(-look.columns).flatMap(bar => bar.gaps))];
        const bar = open && doc.bars.find(item => item.at === open.at), y = open?.price == null ? null : Math.floor(open.price / doc.price_step), level = bar?.levels.find(item => item[0] === y);
        return <><FootTable key={key} doc={doc} look={look} onCell={(item, rank) => setPicked({ key, at: item.at, price: (rank + 0.5) * doc.price_step })} onBar={item => setPicked({ key, at: item.at, price: null })} />
          {bar && level && <p className="fp-exact" role="status" aria-label="Détail du prix"><b>{stamp(bar.at, bar.at)} · {px(level[0] * doc.price_step, doc.price_step)}</b><span data-way="down">Ventes {exact(level[1])}</span><span data-way="up">Achats {exact(level[2])}</span><button type="button" aria-label="Fermer" onClick={() => setPicked(null)}>×</button></p>}
          {open && open.price === null && <CandleTrades scope={scope} from={open.at} to={open.at + doc.step_ms} count={5} onClose={() => setPicked(null)} />}
          {missing.length > 0 && <p className="fp-partial" role="note"><em>!</em> {names(missing)} incomplet : montants minimums</p>}</>;
      }}</Ready></div>
      <DomTape key={`${symbol}|${scope.source}`} symbol={symbol} source={scope.source} /></section></div>;
};
