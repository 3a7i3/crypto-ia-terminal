// PILOTE-01 — domaine « Pilote · capital et stratégies » (remplace Décisions + Wallet, décision 2026-12-08).
// Un seul écran, sans flux de rapports : A bandeau, B courbe du capital (modèle : ruban MEO),
// 2026-12-09 lot 5 : chaîne du MDL, capital, garde-fous (jauges), répartition, tableaux stratégies / positions / refus ; bougies BTC retirées.
// Les ordres (en cours / passés) vivent dans le domaine Positions (décision Mathieu 2026-12-08 12:34Z).
// Présentation seule : aucune valeur recalculée (equity/PnL/frais viennent du ledger PAPER via project()).
import React from "react";
import "./pilote.css";
import { EquityLine } from "./EquityLine";
import {
  usePilote, type PiloteState,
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
/** 2026-12-09 : motifs de refus en clair ; un code inconnu reste affiché tel quel (jamais masqué). */
const REFUSAL_LABELS: Record<string, string> = {
  ALREADY_OPEN_SAME_STRATEGY_SIDE: "position déjà ouverte dans ce sens",
  ORDER_PENDING_SAME_STRATEGY_SIDE: "ordre déjà en attente dans ce sens",
  MAX_OPEN_REACHED: "nombre maximal de positions atteint",
  MAX_PER_ASSET_REACHED: "maximum par actif atteint",
  MAX_ADDS_REACHED: "renforts maximaux atteints",
  ADD_NOT_IN_PROFIT: "renfort refusé : position pas en gain",
  CORRELATION_CAP: "trop corrélé aux positions ouvertes",
  DAILY_LOSS_LIMIT: "perte du jour atteinte",
  DAILY_EQUITY_LOSS: "perte du jour atteinte",
  RISK_BUDGET_FULL: "budget de risque plein",
  STALE_DATA: "données périmées",
  LOW_LIQUIDITY: "liquidité insuffisante",
  NO_LIQUIDITY: "pas de liquidité",
  LIQUIDITY: "liquidité insuffisante",
  LOW_EDGE: "avantage trop faible",
  ATR_UNKNOWN: "volatilité inconnue",
  MEO_ANOMALY: "anomalie MEO",
  SIGNAL_INVALID: "signal invalide",
  STRATEGY_BENCHED: "stratégie écartée sur cet actif",
};
const ACTION_LABELS: Record<string, string> = {
  ENTER_LONG: "Achat", ENTER_SHORT: "Vente", NO_ENTRY: "Pas d'entrée", ABSTAIN: "S'abstient",
};

function Tile({ label, value, sub, t }: { label: string; value: string; sub?: string; t?: string }) {
  return <div className="pilote-tile" data-tone={t}><dt>{label}</dt><dd>{value}{sub && <small>{sub}</small>}</dd></div>;
}

/** E — répartition cash libre / capital engagé par stratégie (vraie « part d'un tout »). */
function Allocation({ s }: { s: PiloteState }) {
  const parts = Object.entries(s.strategies).filter(([, v]) => v.engaged > 0).map(([k, v]) => ({ k, v: v.engaged }));
  const total = s.capital.cash + parts.reduce((a, p) => a + p.v, 0);
  const r = 15.9155, circ = 2 * Math.PI * r;
  let offset = 0;
  const segs = [...parts, { k: "Cash total", v: s.capital.cash }].filter(p => p.v > 0);
  return <figure className="pilote-ring" data-testid="pilote-allocation">
    <svg viewBox="0 0 42 42" role="img" aria-label={segs.map(p => `${STRATEGY_LABELS[p.k] ?? p.k} ${pct((p.v / total) * 100, 1)}`).join(", ")}>
      <circle cx="21" cy="21" r={r} className="pilote-ring-track" />
      {segs.map((p, i) => {
        const len = total > 0 ? (p.v / total) * circ : 0;
        const el = <circle key={p.k} cx="21" cy="21" r={r} data-seg={p.k === "Cash total" ? "cash" : i % 5}
          strokeDasharray={`${len} ${circ - len}`} strokeDashoffset={-offset} />;
        offset += len;
        return el;
      })}
    </svg>
    <figcaption>
      <strong>{pct(total > 0 ? (s.capital.engaged / total) * 100 : 0, 1)}</strong><small>engagé</small>
      <ul>{segs.map((p, i) => <li key={p.k} data-seg={p.k === "Cash total" ? "cash" : i % 5}>{STRATEGY_LABELS[p.k] ?? p.k} · {usd(p.v, 0)}</li>)}</ul>
    </figcaption>
  </figure>;
}

/** 2026-12-09 (lot 5) : jauge horizontale « valeur / limite » ; inconnu reste « — », jamais 0. */
function Gauge({ label, value, limit, unit = "%", sub }: { label: string; value: number | null; limit: number | null; unit?: string; sub?: string }) {
  const ratio = value === null || !limit ? null : Math.min(1, Math.max(0, value / limit));
  const level = ratio === null ? "unknown" : ratio >= 1 ? "full" : ratio >= 0.7 ? "high" : "ok";
  const fmt = (v: number | null) => v === null ? "—" : `${v.toLocaleString("fr-FR", { maximumFractionDigits: 2 })}${unit === "%" ? " %" : ""}`;
  return <div className="pilote-gauge" data-level={level}>
    <div className="pilote-gauge-head"><span>{label}</span><b>{fmt(value)} <small>/ {fmt(limit)}</small></b></div>
    <div className="pilote-gauge-bar" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={limit ?? undefined} aria-valuenow={value ?? undefined}>
      <span style={{ inlineSize: `${ratio === null ? 0 : ratio * 100}%` }} /></div>
    {sub && <small className="pilote-gauge-sub">{sub}</small>}
  </div>;
}

/** Les étapes du MDL, chacune avec ce qu'elle a fait au dernier tick (valeurs publiées, jamais recalculées). */
function Chain({ s }: { s: PiloteState }) {
  const strategies = Object.values(s.strategies);
  const decided = strategies.filter(v => v.last_decision).length;
  const entries = strategies.filter(v => v.last_decision && v.last_decision.action.startsWith("ENTER")).length;
  const pairs = s.universe?.length ?? (s.roster ? Object.keys(s.roster.pairs).length : null);
  const benched = s.roster?.benched.length ?? null;
  const stale = s.guards ? Object.keys(s.guards.stale_data.stale_symbols).length : null;
  const refusedTotal = Object.values(s.refused_entries ?? {}).reduce((a, b) => a + b, 0);
  const steps = [
    { k: "obs", n: "1", t: "Observer", d: "MEO + bougies", v: s.meo_status === "VERIFIED" ? "MEO vérifié" : `MEO ${s.meo_status === "UNKNOWN" ? "inconnu" : s.meo_status}`,
      f: `${pairs ?? "—"} actifs · ${stale === null ? "fraîcheur inconnue" : stale ? `${stale} périmé(s)` : "données à jour"}`, ok: s.meo_status === "VERIFIED" && !stale },
    { k: "dec", n: "2", t: "Décider", d: "stratégies", v: `${decided} / ${strategies.length} ont décidé`, f: `${entries} veulent entrer`, ok: decided > 0 },
    { k: "sel", n: "3", t: "Sélectionner", d: "roster", v: s.roster ? `${benched} couple(s) écarté(s)` : "pas de roster", f: s.roster ? `empreinte ${s.roster.roster_sha256.slice(0, 8)}` : "toutes autorisées", ok: true },
    { k: "grd", n: "4", t: "Filtrer", d: "garde-fous", v: s.guards?.daily_loss.blocked ? "Entrées bloquées" : "Entrées ouvertes", f: `${refusedTotal} refus cumulés`, ok: !s.guards?.daily_loss.blocked },
    { k: "exe", n: "5", t: "Exécuter", d: `PAPER · ${s.entry_mode === "LIMIT" ? "ordres limites" : s.entry_mode ?? "au marché"}`,
      v: `${(s.pending_orders ?? []).length} ordre(s) en attente`, f: `frais payés ${usd(s.capital.fees_paid)}`, ok: true },
    { k: "mgt", n: "6", t: "Gérer", d: "positions et risque", v: `${s.positions.length} / ${s.risk.max_open} positions`, f: `drawdown ${pct(s.capital.drawdown_pct)}`, ok: s.positions.length <= s.risk.max_open },
  ];
  return <ol className="pilote-chain" aria-label="Chaîne du MDL" data-testid="pilote-chain">
    {steps.map(st => <li key={st.k} data-ok={st.ok ? "true" : "false"}>
      <span className="pilote-chain-n">{st.n}</span><strong>{st.t}</strong><small>{st.d}</small>
      <b>{st.v}</b><span className="pilote-chain-f">{st.f}</span></li>)}
  </ol>;
}

function Body({ s }: { s: PiloteState }) {
  const c = s.capital;
  const ageMin = s.written_ms ? Math.round((Date.now() - s.written_ms) / 60_000) : null;
  const stale = ageMin !== null && ageMin > 75;
  const strategies = Object.entries(s.strategies);
  const refusals = Object.entries(s.refused_entries ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  const g = s.guards;
  const benchedOf = (id: string) => s.roster ? s.roster.benched.filter(([, sid]) => sid === id).length : null;
  const pairs = s.universe?.length ?? null;
  return <>
    <p className="pilote-status-line" data-testid="pilote-guards">
      <span data-meo={s.meo_status} data-alert={s.meo_status !== "VERIFIED" ? "true" : undefined}>
        MEO · {s.meo_status === "VERIFIED" ? "vérifié" : s.meo_status === "UNKNOWN" ? "inconnu" : s.meo_status}</span>
      <span data-alert={stale || !s.as_of_ms ? "true" : undefined}>
        {s.as_of_ms ? `Décision de ${hhmm(s.as_of_ms)} UTC` : "Aucune décision"}{ageMin !== null ? ` (il y a ${ageMin} min)` : ""}
        {s.universe?.length ? ` · ${s.universe.length} actifs` : ` · ${s.symbol}`}</span>
      <span>Époque {s.paper_epoch_id} · PAPER</span>
    </p>
    {stale && <p className="pilote-warn" role="status">Le moteur n'a pas publié depuis plus d'une heure : valeurs du dernier tick connu.</p>}

    <Chain s={s} />

    <section className="pilote-card pilote-band" aria-label="Capital">
      <h3>Capital PAPER</h3>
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
      <section className="pilote-card" aria-label="Garde-fous" data-testid="pilote-gauges">
        <h3>Garde-fous <small>ce qui peut bloquer une entrée</small></h3>
        <Gauge label="Perte du jour" value={g?.daily_loss.loss_pct == null ? null : g.daily_loss.loss_pct * 100} limit={g ? g.daily_loss.limit_pct * 100 : null}
          sub={g?.daily_loss.blocked ? "limite atteinte : entrées bloquées" : `${g?.daily_loss.refused ?? 0} refus`} />
        <Gauge label="Risque engagé" value={g?.risk_budget.used_pct == null ? null : g.risk_budget.used_pct * 100} limit={g?.risk_budget.limit_pct == null ? null : g.risk_budget.limit_pct * 100}
          sub={`${g?.risk_budget.refused ?? 0} refus`} />
        <Gauge label="Positions ouvertes" value={s.positions.length} limit={s.risk.max_open} unit="" />
        <Gauge label="Actifs aux données périmées" value={g ? Object.keys(g.stale_data.stale_symbols).length : null} limit={pairs} unit=""
          sub={g && Object.keys(g.stale_data.stale_symbols).length ? Object.keys(g.stale_data.stale_symbols).map(x => x.replace("/USDT", "")).join(", ") : `${g?.stale_data.refused ?? 0} refus`} />
      </section>
      <section className="pilote-card" aria-label="Répartition du capital">
        <h3>Répartition</h3>
        <Allocation s={s} />
      </section>
    </div>

    <section className="pilote-card" aria-label="Stratégies" data-testid="pilote-strategies">
      <h3>Stratégies <small>le Pilote choisit parmi {strategies.length}{s.roster ? ` · roster ${s.roster.roster_sha256.slice(0, 8)}` : ""}</small></h3>
      <div className="pilote-scroll"><table className="pilote-table">
        <thead><tr><th scope="col">Stratégie</th><th scope="col">Dernière décision</th><th scope="col">Actifs</th>
          <th scope="col">Ouvertes</th><th scope="col">Trades</th><th scope="col">Réussite</th><th scope="col">R moyen</th><th scope="col">PnL</th></tr></thead>
        <tbody>{strategies.map(([id, v]) => {
          const d = v.last_decision, off = benchedOf(id);
          return <tr key={id} data-active={v.open > 0 ? "true" : undefined}>
            <th scope="row" title={id}>{STRATEGY_LABELS[id] ?? id}</th>
            <td className="pilote-decision" data-action={d?.action}>{d ? ACTION_LABELS[d.action] ?? d.action : "Pas encore décidé"}
              {d?.refused && <small title={d.refused}> · {REFUSAL_LABELS[d.refused] ?? d.refused}</small>}</td>
            <td data-testid="pilote-roster">{off === null ? "tous" : off ? `${off} écarté(s)` : "tous"}</td>
            <td>{v.open}</td><td>{v.closed_trades}</td>
            <td>{v.win_rate === null ? "—" : pct(v.win_rate * 100, 0)}</td>
            <td>{v.avg_r === null ? "—" : v.avg_r.toFixed(2)}</td>
            <td data-tone={tone(v.pnl)}>{signed(v.pnl)}</td>
          </tr>;
        })}</tbody>
      </table></div>
    </section>

    <section className="pilote-card" aria-label="Positions ouvertes" data-testid="pilote-positions">
      <h3>Positions ouvertes <small>{s.positions.length} / {s.risk.max_open}</small></h3>
      {s.positions.length === 0 ? <p className="pilote-muted">Aucune position : aucune stratégie n'a d'entrée validée en ce moment.</p> :
        <div className="pilote-scroll"><table className="pilote-table">
          <thead><tr><th scope="col">Sens</th><th scope="col">Actif</th><th scope="col">Stratégie</th><th scope="col">Entrée</th><th scope="col">Stop</th>
            <th scope="col">Objectif</th><th scope="col">Taille</th><th scope="col">Risque</th><th scope="col">Fin max</th><th scope="col">Latent</th></tr></thead>
          <tbody>{s.positions.map(p => <tr key={p.trade_id} data-side={p.side}>
            <td className="pilote-side">{p.side === "LONG" ? "ACHAT" : "VENTE"}</td><td>{p.symbol ?? s.symbol}</td>
            <td>{STRATEGY_LABELS[p.strategy] ?? p.strategy}</td><td>{usd(p.entry)}</td><td>{usd(p.stop)}</td><td>{usd(p.target)}</td>
            <td>{usd(p.principal, 0)}</td><td>{pct(p.risk_pct * 100)}</td><td>{dayHour(p.expires_ms)}</td>
            <td data-tone={tone(p.unrealized)}>{signed(p.unrealized)}</td></tr>)}</tbody>
        </table></div>}
    </section>

    <section className="pilote-card" aria-label="Refus" data-testid="pilote-refusals">
      <h3>Pourquoi le Pilote n'est pas entré <small>refus cumulés sur l'époque</small></h3>
      {refusals.length === 0 ? <p className="pilote-muted">Aucun refus publié.</p> :
        <table className="pilote-table pilote-refusals"><tbody>{refusals.map(([code, n]) => <tr key={code}>
          <th scope="row" title={code}>{REFUSAL_LABELS[code] ?? code}</th><td>{n}</td></tr>)}</tbody></table>}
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
