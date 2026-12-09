import React, { useMemo, useState } from "react";
import "./pilote.css";
import { usePilote, type PiloteState } from "../lib/piloteClient";
import { RangeSwitch, TimeChart, inRange, type Point, type RangeKey } from "./TimeChart";

// 2026-12-09 (Mathieu) : domaine Wallet = le portefeuille PAPER de la machine en un coup d'œil.
// Toutes les valeurs viennent de pilote-state/1 ; rien n'est inventé, une valeur absente reste « Inconnu ».
const money = (v: number | null | undefined) => typeof v === "number" && Number.isFinite(v)
  ? v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " USDT" : "Inconnu";
const pct = (v: number | null, d = 2) => v == null ? "Inconnu" : `${v > 0 ? "+" : ""}${v.toLocaleString("fr-FR", { maximumFractionDigits: d })} %`;

type Zone = "good" | "warn" | "bad";
type GaugeSpec = { id: string; title: string; value: number | null; min: number; max: number; text: string;
  zone: Zone | null; foot: string };

/** Compteur semi-circulaire façon tableau de bord : arc, aiguille, valeur au centre, pas de légende. */
export function Gauge({ g }: { g: GaugeSpec }) {
  const r = 40, cx = 50, cy = 50;
  const f = g.value == null ? null : Math.max(0, Math.min(1, (g.value - g.min) / (g.max - g.min)));
  const pt = (t: number, rr = r) => [cx - rr * Math.cos(Math.PI * t), cy - rr * Math.sin(Math.PI * t)];
  const arc = (a: number, b: number) => { const [x1, y1] = pt(a), [x2, y2] = pt(b);
    return `M${x1.toFixed(2)} ${y1.toFixed(2)} A${r} ${r} 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`; };
  const [nx, ny] = f == null ? [cx, cy] : pt(f, r - 8);
  return <figure className="wallet-gauge" data-testid={`gauge-${g.id}`} data-zone={g.zone ?? "unknown"}>
    <svg viewBox="0 0 100 58" role="img" aria-label={`${g.title} : ${g.text}`}>
      <path d={arc(0, 1)} className="wallet-gauge-track"/>
      {f != null && f > 0.005 && <path d={arc(0, f)} className="wallet-gauge-fill"/>}
      {f != null && <line x1={cx} y1={cy} x2={nx} y2={ny} className="wallet-gauge-needle"/>}
      <circle cx={cx} cy={cy} r="2.6" className="wallet-gauge-hub"/>
    </svg>
    <b>{g.text}</b>
    <figcaption><strong>{g.title}</strong><small>{g.foot}</small></figcaption>
  </figure>;
}

export function gauges(s: PiloteState): GaugeSpec[] {
  const c = s.capital, t = s.closed_trades;
  const roi = c.roi_pct;
  const dd = c.drawdown_pct == null ? null : Math.abs(c.drawdown_pct);
  const wins = t.filter(x => x.pnl > 0).length;
  const win = t.length ? 100 * wins / t.length : null;
  const gross = c.realized_pnl + c.fees_paid;
  const feeShare = t.length && gross > 0 ? 100 * c.fees_paid / gross : null;
  const daily = s.guards?.daily_loss;
  return [
    { id: "roi", title: "Rendement", value: roi, min: -5, max: 5, text: pct(roi),
      zone: roi == null ? null : roi >= 0 ? "good" : roi > -2 ? "warn" : "bad", foot: "depuis le départ" },
    { id: "drawdown", title: "Repli", value: dd, min: 0, max: 10, text: dd == null ? "Inconnu" : `${dd.toLocaleString("fr-FR", { maximumFractionDigits: 2 })} %`,
      zone: dd == null ? null : dd < 2 ? "good" : dd < 5 ? "warn" : "bad",
      foot: `pire ${Math.abs(c.max_drawdown_pct).toLocaleString("fr-FR", { maximumFractionDigits: 2 })} %` },
    { id: "win", title: "Réussite", value: win, min: 0, max: 100, text: win == null ? "Inconnu" : `${Math.round(win)} %`,
      zone: win == null ? null : win >= 50 ? "good" : win >= 35 ? "warn" : "bad", foot: `${wins}/${t.length} trades gagnants` },
    { id: "fees", title: "Frais", value: feeShare, min: 0, max: 100,
      text: feeShare == null ? (t.length ? "> gains" : "Inconnu") : `${Math.round(feeShare)} %`,
      zone: feeShare == null ? (t.length ? "bad" : null) : feeShare < 25 ? "good" : feeShare < 50 ? "warn" : "bad",
      foot: "part des gains bruts" },
    ...(daily && typeof daily.limit_pct === "number" && typeof daily.loss_pct === "number" ? [{
      id: "daily", title: "Perte du jour", value: Math.max(0, daily.loss_pct) * 100, min: 0, max: daily.limit_pct * 100,
      text: `${(Math.max(0, daily.loss_pct) * 100).toLocaleString("fr-FR", { maximumFractionDigits: 2 })} / ${(daily.limit_pct * 100).toLocaleString("fr-FR")} %`,
      zone: (daily.loss_pct < daily.limit_pct / 2 ? "good" : daily.loss_pct < daily.limit_pct ? "warn" : "bad") as Zone,
      foot: "limite journalière" }] : []),
  ];
}

export const WalletView: React.FC = () => {
  const read = usePilote();
  return <section className="pilote wallet" data-testid="wallet-view" aria-label="Wallet PAPER de la machine">
    {read.kind === "loading" && <p className="pilote-muted" role="status">Lecture du wallet…</p>}
    {read.kind === "unavailable" && <p className="pilote-warn" role="status" data-testid="wallet-unavailable">
      Wallet indisponible ({read.code}) : la source n'a pas répondu, ce n'est pas un solde nul.</p>}
    {read.kind === "connected" && <Wallet s={read.state}/>}
  </section>;
};

const DAY = 86_400_000;
const dayKey = (ms: number) => new Date(ms).toISOString().slice(0, 10);
/** Calendrier des gains et pertes réalisés, jour par jour (UTC), à partir des trades clôturés publiés. */
export function PnlCalendar({ s }: { s: PiloteState }) {
  const byDay = useMemo(() => {
    const m = new Map<string, { pnl: number; n: number }>();
    for (const t of s.closed_trades) { const k = dayKey(t.closed_ms), v = m.get(k) ?? { pnl: 0, n: 0 };
      m.set(k, { pnl: v.pnl + t.pnl, n: v.n + 1 }); }
    return m;
  }, [s.closed_trades]);
  const now = s.as_of_ms ?? Date.now();
  const firstMs = Math.min(now, ...s.closed_trades.map(t => t.closed_ms));
  const cur = new Date(now), first = new Date(firstMs);
  const maxIdx = cur.getUTCFullYear() * 12 + cur.getUTCMonth(), minIdx = first.getUTCFullYear() * 12 + first.getUTCMonth();
  const [idx, setIdx] = useState(maxIdx);
  const y = Math.floor(idx / 12), mo = idx % 12;
  const start = Date.UTC(y, mo, 1), days = new Date(Date.UTC(y, mo + 1, 0)).getUTCDate();
  const lead = (new Date(start).getUTCDay() + 6) % 7;
  let total = 0, n = 0;
  const cells = Array.from({ length: days }, (_, i) => { const k = dayKey(start + i * DAY), v = byDay.get(k);
    if (v) { total += v.pnl; n += v.n; } return { d: i + 1, k, v }; });
  const fmt = (v: number) => `${v > 0 ? "+" : ""}${v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const label = new Date(start).toLocaleDateString("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });
  return <div className="pilote-card wallet-cal" data-testid="wallet-calendar">
    <div className="wallet-cal-head">
      <button type="button" aria-label="Mois précédent" disabled={idx <= minIdx} onClick={() => setIdx(idx - 1)}>‹</button>
      <h3>Gains et pertes · {label}</h3>
      <button type="button" aria-label="Mois suivant" disabled={idx >= maxIdx} onClick={() => setIdx(idx + 1)}>›</button>
    </div>
    <div className="wallet-cal-grid">
      {["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"].map(d => <span key={d}>{d}</span>)}
      {Array.from({ length: lead }, (_, i) => <div key={"x" + i}/>)}
      {cells.map(c => <div key={c.k} className="wallet-cal-day" data-has={c.v ? "true" : "false"}
        data-sign={c.v ? (c.v.pnl >= 0 ? "+" : "-") : "0"} data-today={c.k === dayKey(now) ? "true" : "false"}
        title={c.v ? `${c.v.n} trade(s) clôturé(s)` : undefined}>
        <strong>{c.d}</strong><small>{c.v ? fmt(c.v.pnl) : "--"}</small></div>)}
    </div>
    <div className="wallet-cal-foot"><span>{n} trade(s) clôturé(s)</span>
      <b data-sign={total >= 0 ? "+" : "-"}>{n ? fmt(total) + " USDT" : "--"}</b></div>
  </div>;
}

/** Séries publiées : valeur (dernier point par horodatage), PnL réalisé cumulé, rendement en %. */
export function walletSeries(s: PiloteState) {
  const last = new Map<number, number>();
  for (const p of s.equity_curve) if (Array.isArray(p) && typeof p[0] === "number" && Number.isFinite(p[1])) last.set(p[0], p[1]);
  const equity: Point[] = [...last].sort((a, b) => a[0] - b[0]);
  let acc = 0;
  const pnl: Point[] = [...s.closed_trades].sort((a, b) => a.closed_ms - b.closed_ms).map(t => [t.closed_ms, acc += t.pnl]);
  const ratio: Point[] = equity.map(([t, v]) => [t, 100 * (v - s.capital.initial) / s.capital.initial]);
  return { equity, pnl, ratio };
}

function Wallet({ s }: { s: PiloteState }) {
  const c = s.capital;
  const [range, setRange] = useState<RangeKey>("7J");
  const series = useMemo(() => walletSeries(s), [s]);
  const now = s.as_of_ms ?? Date.now();
  const free = c.reserved_orders == null ? null : c.cash - c.reserved_orders;
  const delta = c.equity == null ? null : c.equity - c.initial;
  const share = (v: number | null) => c.equity && v != null ? Math.max(0, Math.min(100, 100 * v / c.equity)) : 0;
  return <>
    <div className="wallet-hero">
      <div>
        <p className="pilote-muted">Valeur du portefeuille · PAPER {s.paper_epoch_id}</p>
        <h2 className="wallet-amount">{money(c.equity)}</h2>
        <p className="wallet-delta" data-sign={delta == null ? "0" : delta >= 0 ? "+" : "-"}>
          {delta == null ? "Inconnu" : `${delta >= 0 ? "+" : ""}${money(delta)}`} · {pct(c.roi_pct)}</p>
      </div>
      <div className="wallet-split" aria-label="Répartition du capital">
        <div className="wallet-split-bar">
          <span data-part="engaged" style={{ inlineSize: `${share(c.engaged)}%` }}/>
          <span data-part="reserved" style={{ inlineSize: `${share(c.reserved_orders ?? 0)}%` }}/>
        </div>
        <dl>
          <div><dt>Engagé</dt><dd>{money(c.engaged)}</dd></div>
          <div><dt>Réservé aux ordres</dt><dd>{money(c.reserved_orders)}</dd></div>
          <div><dt>Disponible</dt><dd>{money(free)}</dd></div>
        </dl>
      </div>
    </div>
    <div className="pilote-card tc-main">
      <RangeSwitch value={range} onChange={setRange}/>
      <TimeChart testId="pilote-equity" label="Valeur du portefeuille" unit="USDT" height={120}
        points={inRange(series.equity, range, now)} baseline={c.initial}/>
    </div>
    <div className="tc-pair">
      <div className="pilote-card"><TimeChart testId="wallet-pnl" label="PnL cumulé réalisé" unit="USDT" height={70} color="#5fd4a8"
        points={inRange(series.pnl, range, now)} baseline={0}/></div>
      <div className="pilote-card"><TimeChart testId="wallet-ratio" label="Rendement cumulé" unit="%" height={70} color="#f2c46d"
        points={inRange(series.ratio, range, now)} baseline={0}/></div>
    </div>
    <PnlCalendar s={s}/>
    <div className="wallet-gauges">{gauges(s).map(g => <Gauge key={g.id} g={g}/>)}</div>
    <dl className="pilote-card wallet-metrics">{Object.entries({
      "Capital de départ": c.initial, "Cash total": c.cash, "Disponible pour de nouveaux ordres": free,
      "PnL réalisé": c.realized_pnl, "Frais cumulés": c.fees_paid,
    }).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{money(value)}</dd></div>)}</dl>
    <p className="pilote-muted">Dernier cycle · {s.as_of_ms == null ? "Inconnu" : new Date(s.as_of_ms).toISOString().slice(0, 16).replace("T", " ") + " UTC"}</p>
  </>;
}
