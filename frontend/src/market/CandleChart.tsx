import React, { useEffect, useRef, useState } from "react";
import { CandleMark } from "../components/RadarCandles";
import { nativeDecimal, shortAmount } from "./format";
import type { CandleBlock, LargeTrade, PerpCandle, ZoneBlock } from "./microContract";

const UP = "#1EDA7C", DOWN = "#FE757D", PANEL = "#142337";
const TOP = 5, PRICE_BOTTOM = 156, BASE = 187, HEIGHT = 206, LEFT = 4;

/** Pas « rond » (1, 2 ou 5 × 10^k) donnant au plus cinq intervalles environ. */
export function niceStep(range: number): number {
  if (!(range > 0) || !Number.isFinite(range)) return NaN;
  const power = 10 ** Math.floor(Math.log10(range / 5));
  return [1, 2, 5, 10].map(k => k * power).find(step => step >= range / 5) ?? 10 * power;
}
/** Repères aux heures UTC rondes, espacés pour ne jamais se chevaucher. */
export function hourTicks(rows: PerpCandle[]): { index: number; label: string }[] {
  if (rows.length < 2) return [];
  const span = rows[rows.length - 1].open_ms - rows[0].open_ms;
  const minute = 60_000;
  const step = [15, 30, 60, 120, 240, 360, 720, 1440, 2880].map(m => m * minute).find(s => span / s <= 4) ?? span;
  return rows.flatMap((row, index) => row.open_ms % step ? [] : [{
    index, label: step >= 1440 * minute ? new Date(row.open_ms).toISOString().slice(8, 10) + "/" + new Date(row.open_ms).toISOString().slice(5, 7)
      : new Date(row.open_ms).toISOString().slice(11, 16),
  }]);
}
const decimals = (step: number) => Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
const useWidth = () => {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(366);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => { if (node.clientWidth > 0) setWidth(node.clientWidth); });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
};

export const CandleChart: React.FC<{
  block: CandleBlock; price: string | null; zones?: ZoneBlock; trades?: LargeTrade[]; label: string;
}> = ({ block, price, zones, trades = [], label }) => {
  const { ref, width } = useWidth();
  const { rows } = block;
  const last = price === null ? null : Number(price);
  const all = [...rows.flatMap(r => [r.low, r.high]), ...(last === null ? [] : [last])];
  const low = Math.min(...all), high = Math.max(...all);
  const step = niceStep(high - low || Math.abs(high) * 0.001);
  if (!rows.length || !Number.isFinite(step)) return <div ref={ref}><p className="mk-state">Aucune bougie à afficher.</p></div>;
  const min = Math.floor(low / step + 1e-9) * step, max = Math.ceil(high / step - 1e-9) * step;
  const y = (v: number) => TOP + (max - v) / (max - min) * (PRICE_BOTTOM - TOP);
  const text = (v: number) => nativeDecimal(v.toFixed(decimals(step)));
  const tagText = last === null ? "" : nativeDecimal(String(last));
  // La marge des prix suit la longueur des libellés : un actif à cinq décimales reste lisible.
  const axis = Math.max(45, Math.max(...[text(min), text(max), tagText].map(t => t.length)) * 6.7 + 6);
  const right = width - axis, slot = (right - LEFT) / (rows.length + 3.5);
  const x = (i: number) => LEFT + (i + 0.75) * slot;
  const maxVolume = Math.max(...rows.map(r => r.amount_usdt ?? 0));
  const grid = Array.from({ length: Math.round((max - min) / step) + 1 }, (_, i) => max - i * step);
  const tag = last === null ? null : y(last);
  const ticks = block.ticks ?? hourTicks(rows);
  return <div className="mk-chart" ref={ref}>
    <svg width={width} height={HEIGHT} viewBox={`0 0 ${width} ${HEIGHT}`} role="img" aria-label={label}>
      {grid.map(v => <line key={v} x1={LEFT} x2={right} y1={y(v)} y2={y(v)} className="mk-grid" />)}
      {ticks.map(t => <line key={t.index} x1={x(t.index)} x2={x(t.index)} y1={TOP - 5} y2={BASE + 4} className="mk-grid" />)}
      {zones?.rows.map(z => <rect key={`${z.low}-${z.high}`} x={z.from_index === undefined ? LEFT : x(z.from_index)} width={right - (z.from_index === undefined ? LEFT : x(z.from_index))}
        y={y(z.high)} height={Math.max(2, y(z.low) - y(z.high))} fill={z.side === "buy" ? UP : DOWN} fillOpacity=".34" stroke={z.side === "buy" ? UP : DOWN} strokeOpacity=".4" strokeWidth=".6" />)}
      {rows.map((r, i) => {
        const color = r.close >= r.open ? UP : DOWN;
        return <CandleMark key={r.open_ms} x={x(i)} body={Math.max(1, slot * 0.68)} open={y(r.open)} close={y(r.close)} high={y(r.high)} low={y(r.low)}
          color={color} closed={r.closed} hollow={PANEL} minBody={1} wick="1"
          title={`${new Date(r.open_ms).toISOString().slice(5, 16).replace("T", " ")} UTC · O ${r.open} · H ${r.high} · B ${r.low} · C ${r.close} · ${r.amount_usdt === null ? "volume indisponible" : `${r.amount_usdt} USDT`}${r.closed ? "" : " · en cours"}`}
          volume={r.amount_usdt === null || !maxVolume ? undefined : { y: BASE - r.amount_usdt / maxVolume * 27, height: r.amount_usdt / maxVolume * 27 }} />;
      })}
      {tag !== null && <line x1={LEFT} x2={right} y1={tag} y2={tag} className="mk-last" />}
      {trades.filter(t => rows[t.index]).map(t => {
        const row = rows[t.index], cy = t.side === "sell" ? y(row.high) - 9 : y(row.low) + 7;
        return <g key={`${t.index}-${t.side}`} className="mk-bubble" data-side={t.side}><circle cx={x(t.index)} cy={cy} r="17.5" />
          <text x={x(t.index)} y={cy + 4} textAnchor="middle">{shortAmount(t.volume_usdt)}</text></g>;
      })}
      <path d={`M${right} ${TOP - 5}V${BASE}H${LEFT}`} className="mk-axis" />
      {grid.filter(v => tag === null || Math.abs(y(v) - tag) > 19).map(v => <g key={v}><line x1={right} x2={right + 4} y1={y(v)} y2={y(v)} className="mk-axis" />
        <text x={right + 7} y={y(v) + 4} className="mk-tick">{text(v)}</text></g>)}
      {tag !== null && <g className="mk-tag"><rect x={right + 1.5} y={tag - 8} width={axis - 2} height="16" rx="3" />
        <text x={right + 0.5 + axis / 2} y={tag + 4} textAnchor="middle">{tagText}</text></g>}
      {ticks.map(t => <text key={t.index} x={x(t.index)} y={HEIGHT - 5} textAnchor="middle" className="mk-tick">{t.label}</text>)}
    </svg>
  </div>;
};
