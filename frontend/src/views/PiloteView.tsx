// PILOTE-01 — domaine « Pilote · capital et stratégies » (remplace Décisions + Wallet, décision 2026-12-08).
// Un seul écran, sans flux de rapports : A bandeau, B courbe du capital (modèle : ruban MEO),
// C bougies 1h + ordres PAPER, D positions, E répartition (anneau), F stratégies, H MEO.
// Les ordres (en cours / passés) vivent dans le domaine Positions (décision Mathieu 2026-12-08 12:34Z).
// Présentation seule : aucune valeur recalculée (equity/PnL/frais viennent du ledger PAPER via project()).
import React from "react";
import "./pilote.css";
import {
  usePilote, type PiloteCandle, type PiloteOrder, type PiloteState, type PilotePosition,
} from "../lib/piloteClient";

const usd = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? "Inconnu" : v.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const signed = (v: number | null | undefined, suffix = "") =>
  v === null || v === undefined ? "Inconnu" : `${v > 0 ? "+" : ""}${usd(v)}${suffix}`;
const pct = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? "Inconnu" : `${v.toLocaleString("fr-FR", { maximumFractionDigits: digits })} %`;
const hhmm = (ms: number) => new Date(ms).toISOString().slice(11, 16);
const dayHour = (ms: number) => new Date(ms).toISOString().slice(5, 16).replace("T", " ");
const tone = (v: number | null | undefined) => (v === null || v === undefined || v === 0 ? "flat" : v > 0 ? "up" : "down");

const STRATEGY_LABELS: Record<string, string> = {
  "S-MOM-1": "Tendance (momentum)",
  "S-MR-1": "Retour à la moyenne",
  "S-VOL-1": "Cassure de volatilité",
  "S-ADV-1": "Ancien Advisor",
  "S-ADV-1M": "Advisor filtré MEO",
  "S-CTRL-0": "Témoin (n'entre jamais)",
};
const ACTION_LABELS: Record<string, string> = {
  ENTER_LONG: "Achat", ENTER_SHORT: "Vente", NO_ENTRY: "Pas d'entrée", ABSTAIN: "S'abstient",
};

function Tile({ label, value, sub, t }: { label: string; value: string; sub?: string; t?: string }) {
  return <div className="pilote-tile" data-tone={t}><dt>{label}</dt><dd>{value}{sub && <small>{sub}</small>}</dd></div>;
}

/** B — courbe du capital, même grammaire que la courbe du ruban MEO : heures en bas, max/min. */
function EquityLine({ s }: { s: PiloteState }) {
  const pts = s.equity_curve;
  if (pts.length < 2) {
    return <figure className="pilote-chart pilote-equity" data-testid="pilote-equity">
      <p className="pilote-muted">Courbe en construction : un point par heure ({pts.length} reçu{pts.length > 1 ? "s" : ""}).</p>
    </figure>;
  }
  const vals = pts.map(p => p[1]);
  const lo = Math.min(...vals, s.capital.initial), hi = Math.max(...vals, s.capital.initial), span = hi - lo || 1;
  const w = 300, h = 80;
  const x = (i: number) => (i / (pts.length - 1)) * w;
  const y = (v: number) => h - 4 - ((v - lo) / span) * (h - 8);
  const line = pts.map((p, i) => `${x(i)},${y(p[1])}`).join(" ");
  const first = pts[0], last = pts[pts.length - 1];
  return <figure className="pilote-chart pilote-equity" data-testid="pilote-equity" data-tone={tone(last[1] - s.capital.initial)}>
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
      aria-label={`Capital par heure, ${dayHour(first[0])} à ${dayHour(last[0])} UTC : de ${usd(first[1])} à ${usd(last[1])} USDT, max ${usd(Math.max(...vals))}, min ${usd(Math.min(...vals))}`}>
      <line x1="0" x2={w} y1={y(s.capital.initial)} y2={y(s.capital.initial)} className="pilote-baseline" />
      <polyline points={`0,${h} ${line} ${w},${h}`} className="pilote-area" />
      <polyline points={line} fill="none" />
    </svg>
    <figcaption><span>{hhmm(first[0])}</span><span>max {usd(Math.max(...vals))} · min {usd(Math.min(...vals))}</span><span>{hhmm(last[0])} UTC</span></figcaption>
  </figure>;
}

/** C — bougies 1h des dernières 48 h, ordres PAPER posés dessus, stop/objectif des positions en lignes. */
function Candles({ candles, orders, positions }: { candles: PiloteCandle[]; orders: PiloteOrder[]; positions: PilotePosition[] }) {
  if (!candles.length) return <p className="pilote-muted">Bougies non publiées.</p>;
  const levels = positions.flatMap(p => [p.stop, p.target, p.entry]);
  const lo = Math.min(...candles.map(c => c.low), ...levels), hi = Math.max(...candles.map(c => c.high), ...levels);
  const span = hi - lo || 1, w = 480, h = 160, step = w / candles.length, bw = Math.max(1.5, step * 0.62);
  const y = (v: number) => 6 + (1 - (v - lo) / span) * (h - 12);
  const t0 = candles[0].ts_ms, t1 = candles[candles.length - 1].ts_ms + 3_600_000;
  const xAt = (ms: number) => ((ms - t0) / (t1 - t0)) * w;
  const shown = orders.filter(o => o.ts_ms >= t0 && o.ts_ms <= t1);
  return <figure className="pilote-chart pilote-candles" data-testid="pilote-candles">
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
      aria-label={`Bougies 1h BTC/USDT, ${candles.length} heures, ${shown.length} ordre(s) PAPER`}>
      {candles.map((c, i) => {
        const cx = i * step + step / 2, up = c.close >= c.open;
        return <g key={c.ts_ms} data-dir={up ? "up" : "down"}>
          <line x1={cx} x2={cx} y1={y(c.high)} y2={y(c.low)} />
          <rect x={cx - bw / 2} width={bw} y={y(Math.max(c.open, c.close))} height={Math.max(1, Math.abs(y(c.open) - y(c.close)))} />
        </g>;
      })}
      {positions.map(p => <g key={p.trade_id} className="pilote-levels">
        <line x1="0" x2={w} y1={y(p.stop)} y2={y(p.stop)} data-level="stop" />
        <line x1="0" x2={w} y1={y(p.target)} y2={y(p.target)} data-level="target" />
      </g>)}
      {shown.map(o => {
        const cx = xAt(o.ts_ms), cy = y(o.price);
        return <path key={o.order_id} data-side={o.side} className="pilote-order"
          d={o.side === "BUY" ? `M${cx} ${cy + 2} l-5 9 h10 Z` : `M${cx} ${cy - 2} l-5 -9 h10 Z`} />;
      })}
    </svg>
    <figcaption><span>{dayHour(t0)}</span><span>▲ achat · ▼ vente · pointillés : stop / objectif</span><span>{hhmm(t1)} UTC</span></figcaption>
  </figure>;
}

/** E — répartition cash libre / capital engagé par stratégie (vraie « part d'un tout »). */
function Allocation({ s }: { s: PiloteState }) {
  const parts = Object.entries(s.strategies).filter(([, v]) => v.engaged > 0).map(([k, v]) => ({ k, v: v.engaged }));
  const total = s.capital.cash + parts.reduce((a, p) => a + p.v, 0);
  const r = 15.9155, circ = 2 * Math.PI * r;
  let offset = 0;
  const segs = [...parts, { k: "Cash libre", v: s.capital.cash }].filter(p => p.v > 0);
  return <figure className="pilote-ring" data-testid="pilote-allocation">
    <svg viewBox="0 0 42 42" role="img" aria-label={segs.map(p => `${STRATEGY_LABELS[p.k] ?? p.k} ${pct((p.v / total) * 100, 1)}`).join(", ")}>
      <circle cx="21" cy="21" r={r} className="pilote-ring-track" />
      {segs.map((p, i) => {
        const len = total > 0 ? (p.v / total) * circ : 0;
        const el = <circle key={p.k} cx="21" cy="21" r={r} data-seg={p.k === "Cash libre" ? "cash" : i % 5}
          strokeDasharray={`${len} ${circ - len}`} strokeDashoffset={-offset} />;
        offset += len;
        return el;
      })}
    </svg>
    <figcaption>
      <strong>{pct(total > 0 ? (s.capital.engaged / total) * 100 : 0, 1)}</strong><small>engagé</small>
      <ul>{segs.map((p, i) => <li key={p.k} data-seg={p.k === "Cash libre" ? "cash" : i % 5}>{STRATEGY_LABELS[p.k] ?? p.k} · {usd(p.v, 0)}</li>)}</ul>
    </figcaption>
  </figure>;
}

function Body({ s }: { s: PiloteState }) {
  const c = s.capital;
  const ageMin = s.written_ms ? Math.round((Date.now() - s.written_ms) / 60_000) : null;
  const stale = ageMin !== null && ageMin > 75;
  const strategies = Object.entries(s.strategies);
  return <>
    <header className="pilote-head">
      <span className="pilote-pill" data-meo={s.meo_status}>MEO · {s.meo_status === "VERIFIED" ? "vérifié" : s.meo_status === "UNKNOWN" ? "inconnu" : s.meo_status}</span>
      <span className="pilote-pill">{s.universe?.length ? `${s.universe.length} actifs` : s.symbol} · {s.paper_epoch_id} · PAPER</span>
      <span className="pilote-pill" data-stale={stale ? "true" : undefined}>
        {s.as_of_ms ? `Décision de ${hhmm(s.as_of_ms)} UTC` : "Aucune décision"}{ageMin !== null ? ` · écrite il y a ${ageMin} min` : ""}
      </span>
    </header>
    {s.guards && <p className="pilote-guards" data-testid="pilote-guards">
      <span className="pilote-pill" data-stale={s.guards.daily_loss.blocked ? "true" : undefined}>
        Perte du jour {s.guards.daily_loss.loss_pct === null ? "—" : pct(s.guards.daily_loss.loss_pct * 100)} / {pct(s.guards.daily_loss.limit_pct * 100, 0)}
        {s.guards.daily_loss.blocked ? " · entrées bloquées" : ""}</span>
      {s.guards.risk_budget.limit_pct !== null && <span className="pilote-pill">
        Risque engagé {s.guards.risk_budget.used_pct === null ? "—" : pct(s.guards.risk_budget.used_pct * 100)} / {pct(s.guards.risk_budget.limit_pct * 100, 0)}</span>}
      <span className="pilote-pill" data-stale={Object.keys(s.guards.stale_data.stale_symbols).length ? "true" : undefined}>
        Données périmées : {Object.keys(s.guards.stale_data.stale_symbols).length
          ? Object.keys(s.guards.stale_data.stale_symbols).map(x => x.replace("/USDT", "")).join(", ") : "aucune"}</span>
    </p>}
    {stale && <p className="pilote-warn" role="status">Le moteur n'a pas publié depuis plus d'une heure : valeurs du dernier tick connu.</p>}

    <section className="pilote-band" aria-label="Capital">
      <dl className="pilote-tiles">
        <Tile label="Capital" value={`${usd(c.equity)} USDT`} sub={`départ ${usd(c.initial, 0)}`} />
        <Tile label="ROI" value={pct(c.roi_pct)} t={tone(c.roi_pct)} />
        <Tile label="Drawdown" value={pct(c.drawdown_pct)} sub={`max ${pct(c.max_drawdown_pct)}`} t={c.drawdown_pct ? "down" : undefined} />
        <Tile label="Risque / trade" value={s.risk.last_used_pct !== null ? pct(s.risk.last_used_pct * 100) : "—"}
          sub={`${s.risk.mode === "ADAPTIVE" ? "adaptatif" : "fixe"} · ${pct(s.risk.floor_pct * 100, 1)}–${pct(s.risk.ceiling_pct * 100, 1)}`} />
        <Tile label="PnL réalisé" value={signed(c.realized_pnl)} sub={`frais ${usd(c.fees_paid)}`} t={tone(c.realized_pnl)} />
      </dl>
      <EquityLine s={s} />
    </section>

    <div className="pilote-grid">
      <section className="pilote-card pilote-wide" aria-label="Prix et ordres">
        <h3>{s.candles_symbol ?? s.symbol} · 48 h <small>dernier {usd(s.mark_price ?? s.marks?.[s.candles_symbol ?? ""] ?? null)}</small></h3>
        <Candles candles={s.candles_1h ?? []}
          orders={(s.recent_orders ?? []).filter(o => !o.symbol || o.symbol === (s.candles_symbol ?? s.symbol))}
          positions={s.positions.filter(p => !p.symbol || p.symbol === (s.candles_symbol ?? s.symbol))} />
      </section>
      <section className="pilote-card" aria-label="Répartition du capital">
        <h3>Répartition</h3>
        <Allocation s={s} />
      </section>
    </div>

    <section className="pilote-card" aria-label="Positions ouvertes" data-testid="pilote-positions">
      <h3>Positions ouvertes <small>{s.positions.length} / {s.risk.max_open}</small></h3>
      {s.positions.length === 0 ? <p className="pilote-muted">Aucune position : aucune stratégie n'a d'entrée validée en ce moment.</p> :
        <div className="pilote-positions">{s.positions.map(p => <article key={p.trade_id} className="pilote-position" data-side={p.side}>
          <header><span className="pilote-side">{p.side === "LONG" ? "ACHAT" : "VENTE"}{p.symbol ? ` ${p.symbol.replace("/USDT", "")}` : ""}</span><span>{STRATEGY_LABELS[p.strategy] ?? p.strategy}</span>
            <strong data-tone={tone(p.unrealized)}>{signed(p.unrealized)}</strong></header>
          <dl>
            <div><dt>Entrée</dt><dd>{usd(p.entry)}</dd></div>
            <div><dt>Stop</dt><dd>{usd(p.stop)}</dd></div>
            <div><dt>Objectif</dt><dd>{usd(p.target)}</dd></div>
            <div><dt>Taille</dt><dd>{usd(p.principal, 0)}</dd></div>
            <div><dt>Risque</dt><dd>{pct(p.risk_pct * 100)}</dd></div>
            <div><dt>Fin max</dt><dd>{dayHour(p.expires_ms)}</dd></div>
          </dl>
        </article>)}</div>}
    </section>

    <section className="pilote-card" aria-label="Stratégies" data-testid="pilote-strategies">
      <h3>Stratégies <small>le Pilote choisit parmi {strategies.length}</small></h3>
      <div className="pilote-strategies">{strategies.map(([id, v]) => {
        const d = v.last_decision;
        return <article key={id} className="pilote-strategy" data-active={v.open > 0 ? "true" : undefined}>
          <header><strong>{STRATEGY_LABELS[id] ?? id}</strong><code>{id}</code></header>
          <p className="pilote-decision" data-action={d?.action}>
            {d ? ACTION_LABELS[d.action] ?? d.action : "Pas encore décidé"}
            {d?.refused && <small> · refusé : {d.refused}</small>}
          </p>
          {s.roster && (() => {
            const off = s.roster.benched.filter(([, sid]) => sid === id).map(([sym]) => sym.replace("/USDT", ""));
            return <p className="pilote-muted" data-testid="pilote-roster">
              {off.length ? `Écartée par la fabrique sur ${off.length} actif(s) : ${off.slice(0, 6).join(", ")}${off.length > 6 ? "…" : ""}` : "Autorisée sur tous les actifs"}
            </p>;
          })()}
          <dl>
            <div><dt>Trades</dt><dd>{v.closed_trades}</dd></div>
            <div><dt>Réussite</dt><dd>{v.win_rate === null ? "—" : pct(v.win_rate * 100, 0)}</dd></div>
            <div><dt>R moyen</dt><dd>{v.avg_r === null ? "—" : v.avg_r.toFixed(2)}</dd></div>
            <div><dt>PnL</dt><dd data-tone={tone(v.pnl)}>{signed(v.pnl)}</dd></div>
          </dl>
        </article>;
      })}</div>
    </section>

  </>;
}

export const PiloteView: React.FC = () => {
  const read = usePilote();
  return <div className="pilote" data-testid="pilote-view">
    {read.kind === "loading" && <p className="pilote-muted" role="status">Lecture de l'état du Pilote…</p>}
    {read.kind === "unavailable" && <p className="pilote-warn" role="status" data-testid="pilote-unavailable">
      État du Pilote indisponible ({read.code}). Ce n'est pas un portefeuille vide : la source n'a pas répondu.</p>}
    {read.kind === "connected" && <Body s={read.state} />}
  </div>;
};
