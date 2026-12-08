// PILOTE-01 — Positions : ordres PAPER du Pilote (MDL-PAPER), décision Mathieu 2026-12-08 12:34Z.
// Deux tableaux seulement : ordres en cours (groupés par position : ordre initial + ajouts sur élan)
// et ordres passés (paginés, filtrables). Présentation seule : valeurs du ledger PAPER, rien de recalculé
// sauf les totaux d'affichage d'un groupe (somme des tailles et du PnL latent publiés).
import React, { useMemo, useState } from "react";
import "./pilote.css";
import { usePilote, type PilotePosition, type PiloteState, type PiloteTrade } from "../lib/piloteClient";

const PAGE = 20;
const num = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? "Inconnu" : v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (v: number | null | undefined) => (v === null || v === undefined ? "Inconnu" : `${v > 0 ? "+" : ""}${num(v)}`);
const when = (ms: number) => new Date(ms).toISOString().slice(5, 16).replace("T", " ");
const tone = (v: number | null | undefined) => (!v ? "flat" : v > 0 ? "up" : "down");
const sideFr = (s: string) => (s === "LONG" ? "Achat" : "Vente");
const REASONS: Record<string, string> = { STOP: "Stop", TARGET: "Objectif", TIMEOUT: "48 h" };
const left = (ms: number) => {
  const h = Math.max(0, Math.round((ms - Date.now()) / 3_600_000));
  return `${h} h`;
};

function OpenOrders({ s }: { s: PiloteState }) {
  const groups = useMemo(() => {
    const m = new Map<string, PilotePosition[]>();
    for (const p of s.positions) {
      const g = p.group ?? p.trade_id;
      m.set(g, [...(m.get(g) ?? []), p].sort((a, b) => (a.add_no ?? 0) - (b.add_no ?? 0)));
    }
    return [...m.entries()];
  }, [s.positions]);
  if (!groups.length) return <p className="pilote-muted">Aucun ordre en cours.</p>;
  return <div className="technical-table" role="region" aria-label="Ordres en cours" tabIndex={0}>
    <table className="orders-table" data-testid="orders-open">
      <thead><tr>{["Ouvert", "Sens", "Stratégie", "Ordre", "Entrée", "Stop", "Objectif", "Taille", "PnL latent", "Reste"].map(h =>
        <th key={h} scope="col">{h}</th>)}</tr></thead>
      {groups.map(([g, rows]) => {
        const size = rows.reduce((a, r) => a + r.principal, 0);
        const avg = rows.reduce((a, r) => a + r.entry * r.principal, 0) / (size || 1);
        const pnl = rows.every(r => r.unrealized !== null) ? rows.reduce((a, r) => a + (r.unrealized ?? 0), 0) : null;
        return <tbody key={g} data-side={rows[0].side}>
          {rows.length > 1 && <tr className="orders-group">
            <td>{when(rows[0].opened_ms)}</td><td className="pilote-side">{sideFr(rows[0].side).toUpperCase()}</td>
            <td>{rows[0].strategy}</td><td>Position · {rows.length} ordres</td><td>moy. {num(avg)}</td>
            <td>{num(rows[0].stop)}</td><td>—</td><td>{num(size, 0)}</td>
            <td data-tone={tone(pnl)}>{signed(pnl)}</td><td>{left(rows[0].expires_ms)}</td>
          </tr>}
          {rows.map(r => <tr key={r.trade_id} className={rows.length > 1 ? "orders-child" : undefined}>
            <td>{when(r.opened_ms)}</td><td className="pilote-side">{sideFr(r.side).toUpperCase()}</td>
            <td>{r.strategy}</td><td>{r.add_no ? `Ajout #${r.add_no}` : "Initial"}</td><td>{num(r.entry)}</td>
            <td>{num(r.stop)}</td><td>{num(r.target)}</td><td>{num(r.principal, 0)}</td>
            <td data-tone={tone(r.unrealized)}>{signed(r.unrealized)}</td><td>{left(r.expires_ms)}</td>
          </tr>)}
        </tbody>;
      })}
    </table>
  </div>;
}

function PastOrders({ trades }: { trades: PiloteTrade[] }) {
  const [strategy, setStrategy] = useState("");
  const [side, setSide] = useState("");
  const [page, setPage] = useState(0);
  const strategies = [...new Set(trades.map(t => t.strategy))].sort();
  const rows = trades.filter(t => (!strategy || t.strategy === strategy) && (!side || t.side === side));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const shown = rows.slice(page * PAGE, page * PAGE + PAGE);
  if (!trades.length) return <p className="pilote-muted">Aucun ordre clôturé pour l'instant.</p>;
  return <>
    <div className="orders-filters">
      <label>Stratégie <select value={strategy} onChange={e => { setStrategy(e.target.value); setPage(0); }}>
        <option value="">Toutes</option>{strategies.map(x => <option key={x}>{x}</option>)}</select></label>
      <label>Sens <select value={side} onChange={e => { setSide(e.target.value); setPage(0); }}>
        <option value="">Tous</option><option value="LONG">Achat</option><option value="SHORT">Vente</option></select></label>
      <span className="pilote-muted">{rows.length} ordre(s)</span>
    </div>
    <div className="technical-table" role="region" aria-label="Ordres passés" tabIndex={0}>
      <table className="orders-table" data-testid="orders-closed">
        <thead><tr>{["Clôturé", "Sens", "Stratégie", "Ordre", "Entrée → sortie", "Motif", "Taille", "PnL net", "Décision"].map(h =>
          <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{shown.map(t => <tr key={t.trade_id} data-side={t.side}>
          <td>{when(t.closed_ms)}</td><td className="pilote-side">{sideFr(t.side).toUpperCase()}</td><td>{t.strategy}</td>
          <td>{t.add_no ? `Ajout #${t.add_no}` : "Initial"}</td><td>{num(t.entry)} → {num(t.exit)}</td>
          <td>{REASONS[t.exit_reason] ?? t.exit_reason}</td><td>{t.principal === undefined ? "—" : num(t.principal, 0)}</td>
          <td data-tone={tone(t.pnl)}>{signed(t.pnl)}</td>
          <td>{t.decision_entry_sha256 ? <code title={t.decision_entry_sha256}>{t.decision_entry_sha256.slice(0, 10)}</code> : "—"}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {pages > 1 && <nav className="orders-pager" aria-label="Pages des ordres passés">
      <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Précédent</button>
      <span>{page + 1} / {pages}</span>
      <button type="button" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Suivant</button>
    </nav>}
  </>;
}

export const PaperOrdersView: React.FC = () => {
  const read = usePilote();
  return <section className="pilote orders" data-testid="paper-orders-view" aria-label="Ordres PAPER du Pilote">
    {read.kind === "loading" && <p className="pilote-muted" role="status">Lecture des ordres du Pilote…</p>}
    {read.kind === "unavailable" && <p className="pilote-warn" role="status" data-testid="orders-unavailable">
      Ordres du Pilote indisponibles ({read.code}) : la source n'a pas répondu, ce n'est pas une absence d'ordres.</p>}
    {read.kind === "connected" && <>
      <div className="pilote-card">
        <h3>Ordres en cours <small>{read.state.positions.length} / {read.state.risk.max_open} · {read.state.paper_epoch_id} · PAPER</small></h3>
        <OpenOrders s={read.state} />
      </div>
      <div className="pilote-card">
        <h3>Ordres passés</h3>
        <PastOrders trades={read.state.closed_trades} />
      </div>
    </>}
  </section>;
};
