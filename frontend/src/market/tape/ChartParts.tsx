import React from "react";
import { hourTicks } from "../CandleChart";
import type { useChartView } from "../useChartView";
import type { Ohlc } from "./contract";
import type { Frame } from "./PriceFrame";
import { px } from "./ui";

/** Morceaux communs aux graphiques que l'on fait glisser : Dérivés et Traders. */
type Chart = ReturnType<typeof useChartView>;
export const day = (ms: number) => { const iso = new Date(ms).toISOString(); return `${iso.slice(8, 10)}/${iso.slice(5, 7)}`; };
export const time = (ms: number) => new Date(ms).toISOString().slice(11, 16);

/** Repères horaires, avec la date à minuit. */
export const Ticks: React.FC<{ bars: Ohlc[]; slot: number; plot: number; bottom: number; height: number }> = ({ bars, slot, plot, bottom, height }) =>
  <>{hourTicks(bars.map(bar => ({ open_ms: bar.at }))).map(tick => ({ x: (tick.index + 0.5) * slot, label: tick.label === "00:00" ? day(bars[tick.index].at) : tick.label })).filter(tick => tick.x > 18 && tick.x < plot - 14)
    .map(tick => <g key={tick.x}><path d={`M${tick.x} 0V${bottom + 4}`} className="mk-grid" /><text x={tick.x} y={height - 5} textAnchor="middle" className="mk-tick">{tick.label}</text></g>)}</>;

const LABEL = 92;
/** Barre de l'heure et barre du prix : à la hauteur pointée dans la zone des prix, sinon à la clôture de la bougie. */
export const Reticle: React.FC<{ bar: Ohlc; x: number; frame: Frame | null; level: number | null; width: number; plot: number; price: number; bottom: number }> = ({ bar, x, frame, level, width, plot, price: zone, bottom }) => {
  const aimed = level !== null && level >= 0 && level <= zone, price = !frame ? null : aimed ? frame.high - level / zone * (frame.high - frame.low) : bar.c;
  const line = price === null ? null : frame!.y(price), top = Math.min(zone - 19, Math.max(1, (line ?? 0) - 9)), foot = Math.min(width - LABEL / 2 - 1, Math.max(LABEL / 2 + 1, x));
  return <g className="mk-cursor" data-testid="reticule"><line x1={x} x2={x} y1="0" y2={bottom} />
    {line !== null && <><line x1="0" x2={plot} y1={line} y2={line} /><rect x={plot + 1} y={top} width={width - plot - 2} height="18" rx="3" /><text x={width - 4} y={top + 13} textAnchor="end">{px(price)}</text></>}
    <rect x={foot - LABEL / 2} y={bottom + 1} width={LABEL} height="18" rx="3" /><text x={foot} y={bottom + 14} textAnchor="middle">{day(bar.at)} {time(bar.at)}</text></g>;
};

export const ChartTools: React.FC<{ chart: Chart; length: number }> = ({ chart, length }) =>
  <div className="mk-chart-tools"><button type="button" className="mk-tool" aria-label="Voir plus de bougies" disabled={chart.seen.count >= Math.min(240, length)} onClick={() => chart.scale(1.5)}>−</button>
    <button type="button" className="mk-tool" aria-label="Agrandir les bougies" disabled={chart.seen.count <= 15} onClick={() => chart.scale(1 / 1.5)}>+</button>
    <button type="button" className="mk-tool" disabled={chart.following && chart.auto} onClick={chart.latest}>Dernières</button></div>;
