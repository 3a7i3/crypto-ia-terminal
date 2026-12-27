import React from "react";
import { useChartView } from "../useChartView";
import { ChartTools, day, Reticle, Ticks, time } from "./ChartParts";
import type { TapeState } from "./client";
import type { HistoryDoc, Ohlc, TradersDoc } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { NBSP, Pct, px, stamp, usd, useWidth } from "./ui";

const blank = (at: number): Ohlc => ({ at, o: null, h: null, l: null, c: null, gaps: [] });

/** Prix, puis achats et ventes des adresses lues. Avant le premier relevé, les mouvements sont inconnus : rien n'est tracé. */
export const TraderChart: React.FC<{ doc: TradersDoc; past: TapeState<HistoryDoc> }> = ({ doc, past }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 220 : 290, F = 110, G = 22, step = doc.step_ms;
  const held = new Map<number, Ohlc>(past.kind === "ready" ? past.doc.bars.map(([at, o, h, l, c]) => [at, { at, o, h, l, c, gaps: [] }]) : []);
  for (const bar of doc.bars) if (bar.o !== null || !held.has(bar.at)) held.set(bar.at, bar);
  const oldest = Math.min(...held.keys()), all = Array.from({ length: (doc.end_ms - oldest) / step }, (_, i) => held.get(oldest + i * step) ?? blank(oldest + i * step)), first = oldest / step;
  const chart = useChartView(ref, { first, end: first + all.length }, doc.bars.length, true), { seen, cursor } = chart;
  const bars = all.slice(seen.start - first, seen.end - first), frame = frameOf(bars, width, P), plot = frame?.plot ?? width - 54, slot = plot / bars.length, x = (n: number) => (n - seen.start + 0.5) * slot;
  const { down, move, up } = chart.bind({ left: 0, right: plot, slot, lead: 0.5 });
  const flowTop = P + G, bottom = flowTop + F, height = bottom + 20, middle = flowTop + F / 2, from = bars[0].at, to = bars[bars.length - 1].at + step;
  // À 1 min, un relevé de mouvements couvre cinq bougies.
  const { flows } = doc, shown = flows?.bars.filter(([at]) => at + flows.step_ms > from && at < to) ?? [], most = Math.max(1, ...shown.map(row => Math.max(row[1], row[2])));
  const wide = flows ? flows.step_ms / step * slot : slot, left = (at: number) => (at - from) / step * slot, edge = flows && flows.since_ms > from && flows.since_ms < to ? left(flows.since_ms) : null;
  const read = all[(cursor ?? seen.end - 1) - first], row = flows?.bars.find(([at]) => at <= read.at && read.at < at + flows.step_ms), known = flows !== null && read.at + step > flows.since_ms;
  return <><div className="mk-readout mk-deriv-read mk-trader-read" data-testid="bougie-traders">
      <p><b>{day(read.at)} {time(read.at)} à {time(read.at + step)} UTC</b></p>
      <p><span>Prix <b>{px(read.c)}</b> {read.o !== null && read.c !== null && <Pct value={(read.c / read.o - 1) * 100} />}</span></p>
      <p>{!known ? <span>Mouvements des adresses : <b>pas encore relevés</b></span> : !row ? <span>Mouvements des adresses : <b>aucun</b></span> : <><span>Achats <b className="mk-change" data-dir="up">{usd(row[1])}{NBSP}$</b></span><span>Ventes <b className="mk-change" data-dir="down">{usd(row[2])}{NBSP}$</b></span></>}</p></div>
    <div ref={ref} className="mk-chart mk-invert" role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Début et Fin pour la première et la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={chart.leave} onKeyDown={chart.key}>
      <svg width={width} height={height} role="img" aria-label="Prix, achats et ventes des adresses lues">
        <Ticks bars={bars} slot={slot} plot={plot} bottom={bottom} height={height} />
        {frame ? <PriceFrame bars={bars} frame={frame} width={width} height={P} live={chart.following} /> : <text x="4" y={P / 2} className="mk-tick">aucun prix lu sur cette période</text>}
        <path d={`M0 ${flowTop - G + 5}H${width}`} className="mk-grid" /><text x="4" y={flowTop - 3} className="mk-tick">Ce que ces adresses achètent et vendent</text><path d={`M0 ${middle}H${plot}`} className="mk-axis" opacity=".5" />
        {shown.map(([at, buy, sell]) => { const a = Math.max(0, left(at) + 0.15 * wide), b = Math.min(plot, left(at) + 0.85 * wide), scale = (F / 2 - 4) / most; return b > a && <g key={at} data-testid="mouvement"><rect x={a} width={b - a} y={middle - buy * scale} height={buy * scale} fill="var(--mk-up)" /><rect x={a} width={b - a} y={middle} height={sell * scale} fill="var(--mk-down)" /></g>; })}
        {!shown.length && <text x="4" y={middle - 6} className="mk-tick">{flows ? "aucun mouvement relevé sur cette période" : "relevé des mouvements pas encore commencé"}</text>}
        <text x={width - 3} y={flowTop + 16} textAnchor="end" className="mk-tick" style={{ fill: "var(--mk-up)" }}>achats</text><text x={width - 3} y={bottom - 8} textAnchor="end" className="mk-tick" style={{ fill: "var(--mk-down)" }}>ventes</text>
        {edge !== null && <path d={`M${edge} 0V${bottom}`} className="mk-deriv-edge" data-testid="debut-mouvements" />}
        {cursor !== null && <Reticle bar={read} x={x(cursor)} frame={frame} level={chart.level} width={width} plot={plot} price={P} bottom={bottom} />}
      </svg></div>
    <ChartTools chart={chart} length={all.length} />
    <p className="mk-note">Glisse pour remonter le temps, écarte deux doigts pour zoomer, touche une bougie pour la lire. {flows && `Les mouvements sont relevés depuis le ${stamp(flows.since_ms, 0)} UTC, et gardés 60 jours.`} Un achat ouvre un long ou ferme un short.</p></>;
};
