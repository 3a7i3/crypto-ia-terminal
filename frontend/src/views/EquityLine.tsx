import type { PiloteState } from "../lib/piloteClient";

const HOUR = 3_600_000;
const money = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const stamp = (ms: number) => new Date(ms).toISOString().slice(0, 16).replace("T", " ");

export function EquityLine({ s }: { s: PiloteState }) {
  // Older multi-asset publications contain intermediate portfolio marks at the same instant.
  const lastAt = new Map<number, number>();
  for (const point of s.equity_curve) {
    if (Array.isArray(point) && Number.isFinite(point[1]) && Number.isFinite(new Date(point[0]).getTime()) && typeof point[0] === "number")
      lastAt.set(point[0], point[1]);
  }
  const points = [...lastAt].sort(([a], [b]) => a - b);
  if (!points.length) return <p className="pilote-muted" data-testid="pilote-equity">Aucune valorisation horaire publiée.</p>;
  const first = points[0][0], last = points[points.length - 1][0];
  const values = points.map(([, value]) => value);
  const lo = Math.min(s.capital.initial, ...values), hi = Math.max(s.capital.initial, ...values);
  const x = (t: number) => last === first ? 150 : 2 + 296 * (t - first) / (last - first);
  const y = (v: number) => hi === lo ? 40 : 76 - 72 * (v - lo) / (hi - lo);
  const segments: [number, number][][] = [];
  for (const point of points) {
    const segment = segments[segments.length - 1];
    if (!segment || point[0] - segment[segment.length - 1][0] > HOUR) segments.push([point]);
    else segment.push(point);
  }
  return <figure className="pilote-chart pilote-equity" data-testid="pilote-equity">
    <svg viewBox="0 0 300 80" preserveAspectRatio="none" role="img" aria-label={`Capital PAPER, ${points.length} valorisations du ${stamp(first)} au ${stamp(last)} UTC`}>
      <line x1="0" x2="300" y1={y(s.capital.initial)} y2={y(s.capital.initial)} className="pilote-baseline"/>
      {segments.map(segment => segment.length === 1
        ? <circle key={segment[0][0]} cx={x(segment[0][0])} cy={y(segment[0][1])} r="2" fill="var(--accent)"/>
        : <polyline key={segment[0][0]} points={segment.map(([t,v]) => x(t) + "," + y(v)).join(" ")} fill="none"/>)}
    </svg>
    <figcaption><span>{stamp(first)} UTC<br/>{money.format(values[0])} USDT</span>
      {last !== first && <span>{stamp(last)} UTC<br/>{money.format(values[values.length - 1])} USDT</span>}</figcaption>
    {segments.length > 1 && <small>Interruption de publication entre les segments.</small>}
  </figure>;
}
