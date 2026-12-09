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


/** 2026-12-09 (lot 5b) : ce que fait chaque stratégie, d'après research/decision_lab/strategies (code installé). */
const STRATEGY_INFO: Record<string, { family: string; how: string }> = {
  "S-MOM-1": { family: "Suivi de tendance", how: "Achète quand la tendance 4 h (clôture au-dessus de l'EMA50) et la 1 h (EMA20 > EMA50, élan > 1 % sur 96 h) montent ensemble ; vend dans le cas inverse." },
  "S-MR-1": { family: "Retour à la moyenne", how: "Achète un excès de baisse (RSI < 30 et prix sous la bande de Bollinger basse), vend un excès de hausse (RSI > 70, bande haute) ; jamais contre une tendance 4 h établie." },
  "S-VOL-1": { family: "Cassure de volatilité", how: "Entre quand la clôture sort du canal des 24 dernières heures et que l'amplitude de la bougie s'élargit ; une cassure sans élargissement est refusée." },
  "S-ADV-1": { family: "Vote d'indicateurs (ancien Advisor)", how: "Reprend tel quel le moteur de l'ancien Advisor : score 0–100 (plusieurs unités de temps, régime, qualité, mémoire), entrée à partir de 70." },
  "S-ADV-1M": { family: "Ancien Advisor + filtre MEO", how: "Même moteur que l'ancien Advisor, mais s'abstient si l'état de marché MEO n'est pas vérifié et sain." },
  "S-CTRL-0": { family: "Témoin", how: "N'entre jamais : sert de référence pour voir si les autres stratégies font mieux que ne rien faire." },
};
const ROSTER_FR: Record<string, string> = { ACTIVE: "tient", BENCHED: "écartée", UNKNOWN: "à prouver" };

function rosterCounts(s: PiloteState, id: string): Record<string, number> | null {
  if (!s.roster) return null;
  const out: Record<string, number> = {};
  for (const bySid of Object.values(s.roster.pairs)) { const st = bySid[id]; if (st) out[st] = (out[st] ?? 0) + 1; }
  return out;
}

const EXIT_FR: Record<string, string> = { STOP: "stop touché", TARGET: "objectif atteint", TIMEOUT: "durée max", EXPIRED: "durée max" };

/** Règles de gestion du risque : valeurs publiées par le Pilote quand elles existent, sinon règle du moteur installé. */
function RiskRules({ s }: { s: PiloteState }) {
  const g = s.guards;
  const rules: [string, string][] = [
    ["Risque par trade", `${s.risk.mode === "ADAPTIVE" ? "adaptatif" : "fixe"}, entre ${pct(s.risk.floor_pct * 100, 1)} et ${pct(s.risk.ceiling_pct * 100, 1)} du capital ; dernier utilisé ${s.risk.last_used_pct === null ? "—" : pct(s.risk.last_used_pct * 100)}`],
    ["Taille d'une position", "risque ÷ distance du stop, plafonnée par le cash disponible"],
    ["Stop et objectif", "stop à 2 × ATR 1 h ; objectif à 2 fois la distance du stop (2 R) ; si les deux sont touchés dans la même heure, le stop est retenu"],
    ["Durée", "sortie forcée après 48 h"],
    ["Positions", `au plus ${s.risk.max_open} ouvertes, 2 par actif ; une seule par stratégie et par sens`],
    ["Risque total", g?.risk_budget.limit_pct == null ? "pas de plafond publié" : `risque ouvert total ≤ ${pct(g.risk_budget.limit_pct * 100, 0)} du capital`],
    ["Perte du jour", g ? `plus aucune entrée si le capital du jour baisse de ${pct(g.daily_loss.limit_pct * 100, 0)}` : "non publiée"],
    ["Données périmées", g?.stale_data.max_age_h ? `pas d'entrée sur un actif dont la dernière bougie a plus de ${g.stale_data.max_age_h} h` : "contrôle non publié"],
    ["Corrélation", "pas plus de 2 actifs corrélés (≥ 0,8 sur 72 h) exposés dans le même sens"],
    ["Liquidité", "pas d'entrée sous 250 000 de volume sur 24 h ; remplissage limité à 5 % du volume de l'heure"],
    ["Entrée", s.entry_mode === "LIMIT" ? "ordre limite légèrement sous le prix, valable 3 h, déplacé au plus 2 fois, retiré si le signal ou l'avantage disparaît" : "au marché"],
    ["Renfort", "un ajout possible si la position gagne déjà 1 R, à moitié du risque ; le stop du groupe remonte à l'entrée"],
  ];
  return <details className="pilote-more"><summary>Toutes les règles de risque</summary>
    <table className="pilote-table pilote-rules"><tbody>{rules.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody></table>
  </details>;
}

/** 2026-12-09 (lot 5c) : le risque en un coup d'œil, sans légende. Chaque barre dit elle-même ce qu'elle mesure. */
function RiskPanel({ s }: { s: PiloteState }) {
  const g = s.guards;
  const cap = g?.risk_budget.limit_pct == null ? null : g.risk_budget.limit_pct * 100;
  const used = s.positions.map(p => ({ k: p.trade_id, name: (p.symbol ?? s.symbol).replace(/\/USDT$/, ""), v: p.risk_pct * 100, side: p.side }));
  const usedSum = used.reduce((a, u) => a + u.v, 0);
  const scale = Math.max(cap ?? 0, usedSum) || 1;
  const loss = g?.daily_loss.loss_pct == null ? null : Math.max(0, g.daily_loss.loss_pct * 100), lossCap = g ? g.daily_loss.limit_pct * 100 : null;
  const lo = s.risk.floor_pct * 100, hi = s.risk.ceiling_pct * 100, last = s.risk.last_used_pct === null ? null : s.risk.last_used_pct * 100;
  const stale = g ? Object.keys(g.stale_data.stale_symbols) : null;
  const slots = Array.from({ length: s.risk.max_open }, (_, i) => s.positions[i]);
  const fmt = (v: number) => `${v.toLocaleString("fr-FR", { maximumFractionDigits: 2 })} %`;
  return <section className="pilote-card pilote-risk" aria-label="Gestion du risque" data-testid="pilote-risk">
    <h3>Gestion du risque</h3>
    <div className="risk-row">
      <span className="risk-label">Risque ouvert</span>
      <div className="risk-stack" role="img" aria-label={`Risque ouvert ${fmt(usedSum)}${cap !== null ? ` sur ${fmt(cap)} autorisés` : ""}`}>
        {used.map(u => <span key={u.k} data-side={u.side} style={{ inlineSize: `${(u.v / scale) * 100}%` }} title={`${u.name} ${fmt(u.v)}`}>{u.name}</span>)}
        {cap !== null && cap > usedSum && <span className="risk-free" style={{ inlineSize: `${((cap - usedSum) / scale) * 100}%` }}>libre</span>}
      </div>
      <span className="risk-end">{fmt(usedSum)} sur {cap === null ? "sans plafond" : fmt(cap)}</span>
    </div>
    <div className="risk-row">
      <span className="risk-label">Places</span>
      <div className="risk-slots" data-testid="pilote-slots">{slots.map((p, i) => <span key={i} data-side={p?.side} title={p ? `${p.symbol ?? s.symbol}` : "place libre"}>
        {p ? (p.symbol ?? s.symbol).replace(/\/USDT$/, "") : ""}</span>)}</div>
      <span className="risk-end">{s.positions.length} sur {s.risk.max_open}</span>
    </div>
    <div className="risk-row">
      <span className="risk-label">Perte du jour</span>
      <div className="risk-track" data-level={g?.daily_loss.blocked ? "full" : loss !== null && lossCap && loss / lossCap >= 0.7 ? "high" : "ok"}>
        <span style={{ inlineSize: `${loss === null || !lossCap ? 0 : Math.min(100, (loss / lossCap) * 100)}%` }} /></div>
      <span className="risk-end">{loss === null ? "inconnue" : fmt(loss)} sur {lossCap === null ? "—" : fmt(lossCap)}{g?.daily_loss.blocked ? " · bloqué" : ""}</span>
    </div>
    <div className="risk-row">
      <span className="risk-label">Mise par trade</span>
      <div className="risk-range" role="img" aria-label={`Mise par trade entre ${fmt(lo)} et ${fmt(hi)}, dernière ${last === null ? "inconnue" : fmt(last)}`}>
        <span className="risk-range-lo">{fmt(lo)}</span>
        {last !== null && <i style={{ insetInlineStart: `${hi > lo ? Math.min(100, Math.max(0, ((last - lo) / (hi - lo)) * 100)) : 50}%` }} />}
        <span className="risk-range-hi">{fmt(hi)}</span>
      </div>
      <span className="risk-end">{last === null ? "pas encore de mise" : `dernière ${fmt(last)}`} · {s.risk.mode === "ADAPTIVE" ? "s'ajuste seule" : "fixe"}</span>
    </div>
    <div className="risk-row">
      <span className="risk-label">Données</span>
      <span className="risk-chip" data-ok={stale !== null && !stale.length ? "true" : "false"}>
        {stale === null ? "fraîcheur inconnue" : stale.length ? `périmées : ${stale.map(x => x.replace("/USDT", "")).join(", ")}` : "toutes à jour"}</span>
      <span className="risk-end">{Object.values(s.refused_entries ?? {}).reduce((a, b) => a + b, 0)} entrée(s) refusée(s)</span>
    </div>
    <RiskRules s={s} />
  </section>;
}

function Body({ s }: { s: PiloteState }) {
  const c = s.capital;
  const ageMin = s.written_ms ? Math.round((Date.now() - s.written_ms) / 60_000) : null;
  const stale = ageMin !== null && ageMin > 75;
  const strategies = Object.entries(s.strategies);
  const refusals = Object.entries(s.refused_entries ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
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
      <RiskPanel s={s} />
      <section className="pilote-card" aria-label="Répartition du capital">
        <h3>Répartition</h3>
        <Allocation s={s} />
      </section>
    </div>

    <section className="pilote-card" aria-label="Stratégies" data-testid="pilote-strategies">
      <h3>Stratégies <small>le Pilote choisit parmi {strategies.length}{s.roster ? ` · roster ${s.roster.roster_sha256.slice(0, 8)}` : ""}</small></h3>
      <div className="pilote-scroll"><table className="pilote-table">
        <thead><tr><th scope="col">Stratégie</th><th scope="col">Famille</th><th scope="col">Dernière décision</th><th scope="col">Sur les actifs</th>
          <th scope="col">Ouvertes</th><th scope="col">Trades</th><th scope="col">Réussite</th><th scope="col">R moyen</th><th scope="col">PnL</th></tr></thead>
        <tbody>{strategies.map(([id, v]) => {
          const d = v.last_decision, rc = rosterCounts(s, id);
          return <tr key={id} data-active={v.open > 0 ? "true" : undefined}>
            <th scope="row" title={id}>{STRATEGY_LABELS[id] ?? id}</th>
            <td>{STRATEGY_INFO[id]?.family ?? "—"}</td>
            <td className="pilote-decision" data-action={d?.action}>{d ? ACTION_LABELS[d.action] ?? d.action : "Pas encore décidé"}
              {d?.refused && <small title={d.refused}> · {REFUSAL_LABELS[d.refused] ?? d.refused}</small>}</td>
            <td data-testid="pilote-roster">{rc === null ? "toutes autorisées" : ["ACTIVE", "BENCHED", "UNKNOWN"].filter(k => rc[k]).map(k => `${rc[k]} ${ROSTER_FR[k]}`).join(" · ") || "—"}</td>
            <td>{v.open}</td><td>{v.closed_trades}</td>
            <td>{v.win_rate === null ? "—" : pct(v.win_rate * 100, 0)}</td>
            <td>{v.avg_r === null ? "—" : v.avg_r.toFixed(2)}</td>
            <td data-tone={tone(v.pnl)}>{signed(v.pnl)}</td>
          </tr>;
        })}</tbody>
      </table></div>
      <details className="pilote-more" data-testid="pilote-strategy-info"><summary>Comment chaque stratégie décide</summary>
        <dl className="pilote-explain">{strategies.map(([id]) => STRATEGY_INFO[id] && <div key={id}>
          <dt>{STRATEGY_LABELS[id] ?? id}</dt><dd>{STRATEGY_INFO[id].how}</dd></div>)}</dl>
        <p className="pilote-note">Tient = assez de preuves et elles sont bonnes ; écartée = assez de preuves et elles sont mauvaises ; à prouver = pas encore assez de trades.</p>
      </details>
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

    <section className="pilote-card" aria-label="Historique des trades" data-testid="pilote-history">
      <h3>Historique des trades fermés <small>{s.closed_trades.length} trade(s) sur l'époque, le plus récent d'abord</small></h3>
      {s.closed_trades.length === 0 ? <p className="pilote-muted">Aucun trade fermé sur cette époque.</p> :
        <div className="pilote-scroll"><table className="pilote-table">
          <thead><tr><th scope="col">Fermé</th><th scope="col">Actif</th><th scope="col">Stratégie</th><th scope="col">Sens</th>
            <th scope="col">Entrée</th><th scope="col">Sortie</th><th scope="col">Motif</th><th scope="col">PnL</th></tr></thead>
          <tbody>{[...s.closed_trades].sort((a, b) => b.closed_ms - a.closed_ms).slice(0, 30).map(t => <tr key={t.trade_id} data-side={t.side}>
            <td>{dayHour(t.closed_ms)}</td><td>{t.symbol ?? s.symbol}</td><td>{STRATEGY_LABELS[t.strategy] ?? t.strategy}</td>
            <td className="pilote-side">{t.side === "LONG" ? "ACHAT" : "VENTE"}</td><td>{usd(t.entry)}</td><td>{usd(t.exit)}</td>
            <td>{EXIT_FR[t.exit_reason] ?? t.exit_reason}</td><td data-tone={tone(t.pnl)}>{signed(t.pnl)}</td></tr>)}</tbody>
        </table></div>}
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
