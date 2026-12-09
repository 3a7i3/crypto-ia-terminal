import { useMemo, useRef, useState } from "react";

// 2026-12-09 (Mathieu, modèle MEXC) : courbe dans le temps, zone remplie, curseur qui suit le doigt
// avec valeur + date, dates qui défilent sous l'axe. Les points viennent tels quels de la source.
export type Point = [number, number];
export const RANGES = [["1J", 86_400_000], ["7J", 7 * 86_400_000], ["1M", 30 * 86_400_000], ["1A", 365 * 86_400_000]] as const;
export type RangeKey = typeof RANGES[number][0];

export function RangeSwitch({ value, onChange }: { value: RangeKey; onChange: (v: RangeKey) => void }) {
  return <div className="tc-ranges" role="group" aria-label="Période">
    {RANGES.map(([k]) => <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}>{k}</button>)}
  </div>;
}

export function inRange(points: Point[], range: RangeKey, now: number): Point[] {
  const span = RANGES.find(r => r[0] === range)![1];
  return points.filter(([t]) => t >= now - span && t <= now);
}

const W = 300;
const fmtDate = (ms: number, span: number) => {
  const d = new Date(ms).toISOString();
  return span <= 86_400_000 ? d.slice(11, 16) : d.slice(5, 10).replace("-", "/");
};

export function TimeChart({ points, label, unit, height = 90, testId, color = "#7dd3fc", baseline }: {
  points: Point[]; label: string; unit: string; height?: number; testId: string; color?: string; baseline?: number;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const pts = useMemo(() => [...points].sort((a, b) => a[0] - b[0]), [points]);
  const fmt = (v: number) => `${v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${unit}`;
  if (pts.length < 2) return <figure className="tc" data-testid={testId}><figcaption>{label}</figcaption>
    <p className="pilote-muted">{pts.length ? `Un seul point : ${fmt(pts[0][1])}` : "Aucune donnée sur cette période."}</p></figure>;
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0], span = t1 - t0 || 1;
  const vals = pts.map(p => p[1]).concat(baseline == null ? [] : [baseline]);
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.08 || 1;
  const H = height, x = (t: number) => W * (t - t0) / span, y = (v: number) => 4 + (H - 8) * (1 - (v - lo + pad) / (hi - lo + 2 * pad));
  const line = pts.map(([t, v], i) => `${i ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
  const area = `${line} L${W} ${H} L0 ${H} Z`;
  const pick = (clientX: number) => {
    const r = ref.current?.getBoundingClientRect(); if (!r) return;
    const t = t0 + span * Math.max(0, Math.min(1, (clientX - r.left) / r.width));
    let best = 0; for (let i = 1; i < pts.length; i++) if (Math.abs(pts[i][0] - t) < Math.abs(pts[best][0] - t)) best = i;
    setHover(best);
  };
  const h = hover == null ? null : pts[hover];
  const gid = `tc-g-${testId}`;
  return <figure className="tc" data-testid={testId}>
    <figcaption>{label}<b>{fmt((h ?? pts[pts.length - 1])[1])}</b>
      <small>{new Date((h ?? pts[pts.length - 1])[0]).toISOString().slice(0, 16).replace("T", " ")} UTC</small></figcaption>
    <div className="tc-plot">
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
        aria-label={`${label}, ${pts.length} points, de ${fmt(pts[0][1])} à ${fmt(pts[pts.length - 1][1])}`}
        onPointerMove={e => pick(e.clientX)} onPointerDown={e => pick(e.clientX)} onPointerLeave={() => setHover(null)}
        style={{ blockSize: H }}>
        <defs><linearGradient id={gid} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity=".28"/><stop offset="1" stopColor={color} stopOpacity="0"/></linearGradient></defs>
        {baseline != null && <line x1="0" x2={W} y1={y(baseline)} y2={y(baseline)} className="tc-base"/>}
        <path d={area} fill={`url(#${gid})`}/>
        <path d={line} fill="none" stroke={color} strokeWidth="1.4" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/>
        {h && <line x1={x(h[0])} x2={x(h[0])} y1="0" y2={H} className="tc-cross" vectorEffect="non-scaling-stroke"/>}
      </svg>
      {h && <span className="tc-dot" style={{ insetInlineStart: `${100 * (h[0] - t0) / span}%`, insetBlockStart: y(h[1]) }}/>}
    </div>
    <div className="tc-axis"><span>{fmtDate(t0, span)}</span><span>{fmtDate(t0 + span / 2, span)}</span><span>{fmtDate(t1, span)}</span></div>
  </figure>;
}
