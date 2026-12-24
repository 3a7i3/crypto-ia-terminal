import React, { useId } from "react";

const W = 84, H = 24, PAD = 2, FLAT = 0.002;
/** Clôtures à la minute. Une minute absente coupe la courbe : elle n'est ni reliée, ni remplacée par zéro. */
export function segments(closes: (number | null)[]): { x: number; y: number }[][] {
  const known = closes.filter((v): v is number => v !== null && Number.isFinite(v));
  if (!known.length) return [];
  // Une fenêtre presque plate reste plate à l'œil : l'échelle couvre au moins 0,2 % du prix.
  const min = Math.min(...known), max = Math.max(...known);
  const span = Math.max(max - min, Math.abs(max) * FLAT), low = (min + max - span) / 2;
  const out: { x: number; y: number }[][] = [];
  let current: { x: number; y: number }[] = [];
  closes.forEach((value, i) => {
    if (value === null || !Number.isFinite(value)) { if (current.length) out.push(current); current = []; return; }
    current.push({
      x: closes.length > 1 ? 1 + i / (closes.length - 1) * (W - 2) : W / 2,
      y: span ? PAD + (1 - (value - low) / span) * (H - 2 * PAD - 2) : H / 2,
    });
  });
  if (current.length) out.push(current);
  return out;
}
const d = (points: { x: number; y: number }[]) => points.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join("");

export const Sparkline: React.FC<{ closes: (number | null)[]; tone: "up" | "down" | "flat" }> = ({ closes, tone }) => {
  const id = useId();
  const parts = segments(closes);
  const missing = closes.filter(v => v === null).length;
  if (!parts.length) return <span className="mk-spark mk-muted">—</span>;
  return <svg className="mk-spark" data-dir={tone} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
    aria-label={`Clôtures à la minute${missing ? `, ${missing} minute${missing > 1 ? "s" : ""} absente${missing > 1 ? "s" : ""}` : ""}`}>
    <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="currentColor" stopOpacity=".42" /><stop offset="1" stopColor="currentColor" stopOpacity="0" /></linearGradient></defs>
    {parts.map((points, i) => points.length > 1
      ? <g key={i}><path d={`${d(points)}L${points[points.length - 1].x.toFixed(1)} ${H}L${points[0].x.toFixed(1)} ${H}Z`} fill={`url(#${id})`} />
        <path d={d(points)} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" /></g>
      : <circle key={i} cx={points[0].x} cy={points[0].y} r="1.3" fill="currentColor" />)}
  </svg>;
};
