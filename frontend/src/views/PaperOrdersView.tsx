import { PaperWallet } from "./PaperWallet";
import React, { useMemo, useState } from "react";
import "./pilote.css";
import { usePilote, type PiloteCancelled, type PilotePosition, type PiloteState, type PiloteTrade } from "../lib/piloteClient";

const PAGE = 20;
const num = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? "Inconnu" : v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
// Prix : assez de décimales pour les petits actifs (DOGE, ADA…) sans changer la valeur publiée.
const px = (v: number | null | undefined) =>
  v === null || v === undefined ? "Inconnu" : num(v, Math.abs(v) >= 100 ? 2 : Math.abs(v) >= 1 ? 4 : 6);
const asset = (sym?: string | null) => (sym ? sym.replace("/USDT", "") : "Inconnu");
const signed = (v: number | null | undefined) => (v === null || v === undefined ? "Inconnu" : `${v > 0 ? "+" : ""}${num(v)}`);
const when = (ms: number) => new Date(ms).toISOString().slice(5, 16).replace("T", " ");
const sideFr = (s: string) => (s === "LONG" ? "Achat" : "Vente");
const REASONS: Record<string, string> = {
  STOP: "Stop", TARGET: "Objectif", TIMEOUT: "48 h",
  SIGNAL_INVALID: "Retiré · signal invalide", LOW_EDGE: "Retiré · rentabilité trop faible",
  MEO_ANOMALY: "Retiré · anomalie marché", NO_LIQUIDITY: "Retiré · volume insuffisant", EXPIRED: "Retiré · expiré (3 h)",
};
function OrderRow({ symbol, side, status, value, fields, children }: {
  symbol: string; side: string; status: string; value: string;
  fields?: Record<string, string>; children?: React.ReactNode;
}) {
  return <details className="activity-row" data-side={side}>
    <summary><span><strong>{symbol}</strong> · <span className="pilote-side">{sideFr(side)}</span></span>
      <span>{status}</span><b>{value}</b></summary>
    {fields && <dl className="activity-fields">{Object.entries(fields).map(([key,val]) =>
      <div key={key}><dt>{key}</dt><dd>{val}</dd></div>)}</dl>}
    {children}
  </details>;
}

function OpenOrders({ s }: { s: PiloteState }) {
  const groups = useMemo(() => {
    const m = new Map<string, PilotePosition[]>();
    for (const p of s.positions) {
      const g = p.group ?? p.trade_id;
      m.set(g, [...(m.get(g) ?? []), p].sort((a, b) => (a.add_no ?? 0) - (b.add_no ?? 0)));
    }
    return [...m.entries()];
  }, [s.positions]);
  const pending = s.pending_orders ?? [];
  if (!groups.length && !pending.length) return <p className="pilote-muted">Aucun ordre en cours.</p>;
  const symbol = (v?: string | null) => asset(v ?? (s.symbol === "MULTI" ? null : s.symbol));
  return <div data-testid="orders-open">
    {pending.map(o => <OrderRow key={o.order_id} symbol={symbol(o.symbol)} side={o.side} status="En attente"
      value={`Limite ${px(o.limit)}`} fields={{
        Ordre: o.order_id, Stratégie: o.strategy, Taille: num(o.principal) + " USDT",
        Stop: px(o.stop), Objectif: px(o.target), "Placé (UTC)": when(o.placed_ms),
        "Échéance (UTC)": when(o.expires_ms), Ajustements: `Déplacé ${o.reprices}/${o.max_reprices}`,
        Type: o.add_no ? `Ajout #${o.add_no}` : "Initial",
      }}/>)}
    {groups.map(([group, rows]) => {
      const pnl = rows.every(r => r.unrealized != null) ? rows.reduce((total,r) => total + (r.unrealized ?? 0), 0) : null;
      return <OrderRow key={group} symbol={symbol(rows[0].symbol)} side={rows[0].side} status={`Position ouverte · ${group}`}
        value={`PnL ${signed(pnl)} USDT`} fields={{ Groupe: group, Stratégie: rows[0].strategy,
          Taille: num(rows.reduce((sum,r) => sum + r.principal, 0)) + " USDT" }}>
        {rows.length > 1 && <p>Position · {rows.length} ordres</p>}
        {rows.map(r => <div key={r.trade_id} className="activity-leg">
          <strong>{r.add_no ? `Ajout #${r.add_no}` : "Initial"}</strong> · {r.trade_id}
          <p>Entrée {px(r.entry)} · Stop {px(r.stop)} · Objectif {px(r.target)}</p>
          <p>{num(r.principal)} USDT · PnL {signed(r.unrealized)} USDT</p>
          <p>Ouverture {when(r.opened_ms)} UTC · Échéance {when(r.expires_ms)} UTC</p>
        </div>)}
      </OrderRow>;
    })}
  </div>;
}

type Past = { id: string; ms: number; symbol: string; side: "LONG" | "SHORT"; strategy: string; order: string; prices: string;
  reason: string; size: number | undefined; pnl: number | null; sha?: string; cancelled: boolean };
function toPast(trades: PiloteTrade[], cancelled: PiloteCancelled[], symbol: string): Past[] {
  return [
    ...trades.map(t => ({ id: t.trade_id, ms: t.closed_ms, symbol: asset(t.symbol ?? (symbol === "MULTI" ? null : symbol)), side: t.side, strategy: t.strategy,
      order: t.add_no ? `Ajout #${t.add_no}` : "Initial", prices: `${px(t.entry)} → ${px(t.exit)}`,
      reason: t.exit_reason, size: t.principal, pnl: t.pnl, sha: t.decision_entry_sha256, cancelled: false })),
    ...cancelled.map(c => ({ id: c.order_id, ms: c.cancelled_ms, symbol: asset(c.symbol ?? (symbol === "MULTI" ? null : symbol)), side: c.side, strategy: c.strategy,
      order: `Limite${c.reprices ? ` · déplacé ${c.reprices}×` : ""}`, prices: `limite ${px(c.limit)} · prix ${px(c.mark)}`,
      reason: c.reason, size: undefined, pnl: null, sha: c.decision_entry_sha256, cancelled: true })),
  ].sort((a, b) => b.ms - a.ms);
}

function PastOrders({ trades: raw }: { trades: Past[] }) {
  const trades = raw;
  const [strategy, setStrategy] = useState("");
  const [side, setSide] = useState("");
  const [sym, setSym] = useState("");
  const [page, setPage] = useState(0);
  const strategies = [...new Set(trades.map(t => t.strategy))].sort();
  const assets = [...new Set(trades.map(t => t.symbol))].sort();
  const rows = trades.filter(t => (!strategy || t.strategy === strategy) && (!side || t.side === side) && (!sym || t.symbol === sym));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const shown = rows.slice(page * PAGE, page * PAGE + PAGE);
  if (!trades.length) return <p className="pilote-muted">Aucun ordre clôturé pour l'instant.</p>;
  return <>
    <div className="orders-filters">
      {assets.length > 1 && <label>Actif <select value={sym} onChange={e => { setSym(e.target.value); setPage(0); }}>
        <option value="">Tous</option>{assets.map(x => <option key={x}>{x}</option>)}</select></label>}
      <label>Stratégie <select value={strategy} onChange={e => { setStrategy(e.target.value); setPage(0); }}>
        <option value="">Toutes</option>{strategies.map(x => <option key={x}>{x}</option>)}</select></label>
      <label>Sens <select value={side} onChange={e => { setSide(e.target.value); setPage(0); }}>
        <option value="">Tous</option><option value="LONG">Achat</option><option value="SHORT">Vente</option></select></label>
      <span className="pilote-muted">{rows.length} ordre(s)</span>
    </div>
    <div data-testid="orders-closed">{shown.map(t => <OrderRow key={t.id} symbol={t.symbol} side={t.side}
      status={t.cancelled ? "Annulé" : "Clôturée"} value={t.cancelled ? REASONS[t.reason] ?? t.reason : `PnL ${signed(t.pnl)} USDT`}
      fields={{ Identifiant: t.id, Stratégie: t.strategy, Ordre: t.order, Prix: t.prices, Motif: REASONS[t.reason] ?? t.reason,
        Taille: t.size == null ? "—" : num(t.size) + " USDT", "Fin (UTC)": when(t.ms), Décision: t.sha ?? "—" }} />)}</div>
    {pages > 1 && <nav className="orders-pager" aria-label="Pages des ordres passés">
      <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Précédent</button>
      <span>{page + 1} / {pages}</span>
      <button type="button" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Suivant</button>
    </nav>}
  </>;
}

export const PaperOrdersView: React.FC = () => {
  const read = usePilote();
  const [history, setHistory] = useState(false);
  return <section className="pilote orders" data-testid="paper-orders-view" aria-label="Ordres PAPER du Pilote">
    {read.kind === "loading" && <p className="pilote-muted" role="status">Lecture des ordres du Pilote…</p>}
    {read.kind === "unavailable" && <p className="pilote-warn" role="status" data-testid="orders-unavailable">
      Ordres du Pilote indisponibles ({read.code}) : la source n'a pas répondu, ce n'est pas une absence d'ordres.</p>}
    {read.kind === "connected" && <>
      <PaperWallet state={read.state} />
      <div className="pilote-card">
        <p className="pilote-muted">Simulation PAPER · {read.state.paper_epoch_id} · {read.state.as_of_ms == null ? "Heure inconnue" : when(read.state.as_of_ms) + " UTC"}</p>
        <div className="activity-switch" aria-label="Période">
          <button type="button" aria-pressed={!history} onClick={() => setHistory(false)}>En cours</button>
          <button type="button" aria-pressed={history} onClick={() => setHistory(true)}>Historique</button>
        </div>
        {history ? <PastOrders key={read.state.paper_epoch_id} trades={toPast(read.state.closed_trades, read.state.cancelled_orders ?? [], read.state.symbol)}/> : <>
          <p>{read.state.pending_orders?.length ?? 0} en attente · {new Set(read.state.positions.map(p => p.group ?? p.trade_id)).size} position(s) ouverte(s)</p>
          <OpenOrders s={read.state}/>
        </>}
      </div>
    </>}
  </section>;
};
