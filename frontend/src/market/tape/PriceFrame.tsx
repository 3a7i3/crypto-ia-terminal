import React from "react";
import type { Ohlc } from "./contract";
import { px } from "./ui";

export interface Frame { plot: number; slot: number; y: (price: number) => number; high: number; low: number; axis: number }
export function frameOf(bars: Ohlc[], width: number, height: number, pad = 0.08, limits?: { high: number; low: number }, fit = (range: { high: number; low: number }) => range): Frame | null {
  const drawn = bars.filter(bar => bar.h !== null);
  if (!drawn.length) return null;
  let high = Math.max(...drawn.map(bar => bar.h!)), low = Math.min(...drawn.map(bar => bar.l!));
  const room = (high - low || high * 0.001) * pad;
  ({ high, low } = fit(limits ?? { high: high + room, low: low - room }));
  const axis = Math.max(54, px(high).length * 7 + 10), plot = width - axis;
  return { plot, slot: plot / bars.length, high, low, axis, y: price => height * (high - price) / (high - low) };
}
/** Bougies, échelle et dernier prix : fond commun des graphiques des dérivés. */
export const PriceFrame: React.FC<{ bars: Ohlc[]; frame: Frame; width: number; height: number; /** Faux dans le passé : la dernière bougie visible n’est pas le dernier prix. */ live?: boolean }> = ({ bars, frame, width, height, live = true }) => {
  const { y, slot, plot, high, low, axis } = frame, last = [...bars].reverse().find(bar => bar.c !== null)!.c!, tag = Math.min(height - 9, Math.max(9, y(last)));
  return <>{[0, 1, 2, 3, 4].map(i => { const price = high - (high - low) * (i + 0.5) / 5; return <g key={i}><path d={`M0 ${y(price)}H${plot}`} className="mk-grid" />{(!live || last > high || last < low || Math.abs(y(price) - tag) > 16) && <text x={width - 3} y={y(price) + 4} textAnchor="end" className="mk-tick">{px(price)}</text>}</g>; })}
    <svg width={plot} height={height}>{bars.map((bar, i) => { if (bar.o === null) return null; const x = (i + 0.5) * slot, tone = bar.c! >= bar.o ? "var(--mk-up)" : "var(--mk-down)", top = y(Math.max(bar.o, bar.c!));
      return <g key={bar.at}><path d={`M${x} ${y(bar.h!)}V${y(bar.l!)}`} stroke={tone} /><rect x={x - slot * 0.35} y={top} width={slot * 0.7} height={Math.max(1, y(Math.min(bar.o, bar.c!)) - top)} fill={tone} /></g>; })}</svg>
    {live && last <= high && last >= low && <><path d={`M0 ${y(last)}H${plot}`} className="mk-last" /><g className="mk-tag"><rect x={plot + 1} y={tag - 9} width={axis - 2} height="18" rx="3" /><text x={width - 4} y={tag + 4} textAnchor="end">{px(last)}</text></g></>}</>;
};
