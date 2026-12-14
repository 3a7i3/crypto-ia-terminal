import React, { useEffect, useMemo, useState } from "react";
import "./pilote.css";
import "./session.css";
import { usePilote, type PiloteOrder, type PiloteCancelled, type PilotePosition, type PiloteState, type PiloteTrade } from "../lib/piloteClient";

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
function Change({ entry, price }: { entry?: number; price?: number | null }) {
  if (!entry || !price || entry <= 0 || price <= 0) return <>—</>;
  const v = (price / entry - 1) * 100;
  return <span className="price-change" data-sign={v > 0 ? "+" : v < 0 ? "-" : "0"}>
    {v > 0 ? "↑" : v < 0 ? "↓" : "→"} {signed(v)} %
  </span>;
}
function OrderRow({ row, fields, children }: {
  row: Past; fields: Record<string, string>; children: React.ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  return <tr data-side={row.side}>
    <td><details onToggle={e => setExpanded(e.currentTarget.open)}>
      <summary><strong>{row.symbol}</strong> · {row.id}</summary>
      {expanded && <div className="paper-detail">
        <dl className="activity-fields">{Object.entries(fields).map(([key,val]) =>
          <div key={key}><dt>{key}</dt><dd>{val}</dd></div>)}</dl>
        {children}
      </div>}
    </details></td>

    <td data-sign={row.pnl == null || !row.pnl ? "0" : row.pnl>0 ? "+" : "-"}>{row.pnl==null ? "—" : signed(row.pnl)}</td>
    <td><Change entry={row.entry} price={row.exit}/></td><td>{sideFr(row.side)}</td><td>{row.cancelled ? "Annulé" : "Clôturée"}</td><td>{when(row.ms)}</td>
    <td>{row.prices}</td><td>{row.exchange || "Non renseigné"}</td>
    <td>{num(row.size)}</td><td>{row.strategy}</td><td>{REASONS[row.reason] ?? row.reason}</td>
  </tr>;
}

/** Où en est le prix entre le stop (0 %) et l'objectif (100 %) ; repère = entrée. Pas de prix publié → « — ». */
export function Progress({ stop, target, entry, mark }: { stop: number; target: number; entry: number; mark: number | null }) {
  if (mark == null || !Number.isFinite(mark) || target === stop) return <span className="pilote-muted">—</span>;
  const f = (v: number) => Math.max(0, Math.min(100, 100 * (v - stop) / (target - stop)));
  const p = f(mark), e = f(entry);
  return <span className="orders-progress" data-testid="orders-progress" role="img"
    aria-label={`${Math.round(p)} % du chemin entre le stop et l'objectif`} data-gain={p >= e ? "true" : "false"}>
    <i style={{ insetInlineStart: `${e}%` }}/><b style={{ insetInlineStart: `${p}%` }}/></span>;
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

  const symbol = (v?: string | null) => asset(v ?? (s.symbol === "MULTI" ? null : s.symbol));
  const marks = s.marks ?? {};
  const total = s.positions.every(r => r.unrealized != null) ? s.positions.reduce((t, r) => t + (r.unrealized ?? 0), 0) : null;
  const engaged = s.positions.reduce((t, r) => t + r.principal, 0);
  const sign = (v: number | null | undefined) => v == null ? "0" : v >= 0 ? "+" : "-";
  return <div data-testid="orders-open">
    <dl className="orders-kpis">
      <div><dt>Positions ouvertes</dt><dd>{groups.length}</dd></div>
      <div><dt>Ordres en attente</dt><dd>{pending.length}</dd></div>
      <div><dt>Montant engagé</dt><dd>{num(engaged)} USDT</dd></div>
      <div><dt>PnL latent</dt><dd data-sign={sign(total)}>{signed(total)} USDT</dd></div>
    </dl>
    <div className="pilote-table-wrap"><table className="pilote-table orders-table" aria-label="Positions ouvertes">
      <thead><tr><th>Actif</th><th>Δ prix</th><th>PnL USDT</th><th>Sens</th><th>Stratégie</th><th>Ordre</th><th>Entrée</th><th>Prix actuel</th><th>Exchange</th><th>Ouverture UTC</th><th>Stop</th><th>Objectif</th><th>Stop → objectif</th><th>Taille</th><th>Échéance (UTC)</th></tr></thead>
      <tbody>{!groups.length && <tr><td colSpan={15}>{pending.length ? "Aucune position ouverte." : "Aucun ordre en cours."}</td></tr>}{groups.flatMap(([group, rows]) => {
        const pnl = rows.every(r => r.unrealized != null) ? rows.reduce((t, r) => t + (r.unrealized ?? 0), 0) : null;
        const sym = rows[0].symbol ?? s.symbol;
        const head = <tr key={group} className="orders-group" data-side={rows[0].side}>
          <td><strong>{symbol(rows[0].symbol)}</strong>{rows.length > 1 && <small> · Position · {rows.length} ordres</small>}</td>
          <td><Change entry={rows[0].entry} price={marks[sym]}/></td><td data-sign={sign(pnl)}>{signed(pnl)}</td><td><span className="pilote-side">{sideFr(rows[0].side)}</span></td><td>{rows[0].strategy}</td>
          <td>{rows.length > 1 ? "Groupe" : "Initial"}</td><td>{px(rows[0].entry)}</td><td>{px(marks[sym] ?? null)}</td>
          <td>{rows[0].exchange || "Non renseigné"}</td><td>{when(rows[0].opened_ms)}</td>
          <td>{px(rows[0].stop)}</td><td>{px(rows[0].target)}</td>
          <td><Progress stop={rows[0].stop} target={rows[0].target} entry={rows[0].entry} mark={marks[sym] ?? null}/></td>
          <td>{num(rows.reduce((t, r) => t + r.principal, 0))}</td>
          <td>{when(rows[0].expires_ms)}</td></tr>;
        return rows.length < 2 ? [head] : [head, ...rows.map(r => <tr key={r.trade_id} className="orders-leg">
          <td>{r.trade_id}</td><td><Change entry={r.entry} price={marks[sym]}/></td><td data-sign={sign(r.unrealized)}>{signed(r.unrealized)}</td><td></td><td></td><td>{r.add_no ? `Ajout #${r.add_no}` : "Initial"}</td><td>{px(r.entry)}</td><td></td>
          <td>{r.exchange || "Non renseigné"}</td><td>{when(r.opened_ms)}</td><td>{px(r.stop)}</td><td>{px(r.target)}</td><td></td><td>{num(r.principal)}</td>
          <td>{when(r.expires_ms)}</td></tr>)];
      })}</tbody></table></div>
    {pending.length > 0 && <>
      <h3 className="orders-sub">Ordres limites en attente</h3>
      <div className="pilote-table-wrap"><table className="pilote-table orders-table" aria-label="Ordres en attente">
        <thead><tr><th>Actif</th><th>Sens</th><th>Stratégie</th><th>Ordre</th><th>Limite</th><th>Exchange</th><th>Placement UTC</th><th>Stop</th><th>Objectif</th><th>Taille</th><th>Ajustements</th><th>Échéance (UTC)</th></tr></thead>
        <tbody>{pending.map(o => <tr key={o.order_id} data-side={o.side}>
          <td><strong>{symbol(o.symbol)}</strong></td><td><span className="pilote-side">{sideFr(o.side)}</span></td><td>{o.strategy}</td>
          <td>{o.add_no ? `Ajout #${o.add_no}` : "Initial"}</td><td>{px(o.limit)}</td><td>{o.exchange || "Non renseigné"}</td><td>{when(o.placed_ms)}</td><td>{px(o.stop)}</td><td>{px(o.target)}</td>
          <td>{num(o.principal)}</td><td>{`Déplacé ${o.reprices}/${o.max_reprices}`}</td><td>{when(o.expires_ms)}</td></tr>)}</tbody>
      </table></div></>}
  </div>;
}

type Past = { entry?: number; exit?: number; exchange?: string; id: string; ms: number; symbol: string; side: "LONG" | "SHORT"; strategy: string; order: string; prices: string;
  reason: string; size: number | undefined; pnl: number | null; sha?: string; cancelled: boolean };
function toPast(trades: PiloteTrade[], cancelled: PiloteCancelled[], symbol: string): Past[] {
  return [
    ...trades.map(t => ({ entry:t.entry, exit:t.exit, exchange:t.exchange, id: t.trade_id, ms: t.closed_ms, symbol: asset(t.symbol ?? (symbol === "MULTI" ? null : symbol)), side: t.side, strategy: t.strategy,
      order: t.add_no ? `Ajout #${t.add_no}` : "Initial", prices: `${px(t.entry)} → ${px(t.exit)}`,
      reason: t.exit_reason, size: t.principal, pnl: t.pnl, sha: t.decision_entry_sha256, cancelled: false })),
    ...cancelled.map(c => ({ exchange:c.exchange, id: c.order_id, ms: c.cancelled_ms, symbol: asset(c.symbol ?? (symbol === "MULTI" ? null : symbol)), side: c.side, strategy: c.strategy,
      order: `Limite${c.reprices ? ` · déplacé ${c.reprices}×` : ""}`, prices: `limite ${px(c.limit)} · prix ${px(c.mark)}`,
      reason: c.reason, size: undefined, pnl: null, sha: c.decision_entry_sha256, cancelled: true })),
  ].sort((a, b) => b.ms - a.ms);
}

function OrderHistory({ row, epoch }: { row: Past; epoch: string }) {
  const kind = row.cancelled ? "order" : "trade";
  const [history, setHistory] = useState<{ origin: string; events: PiloteOrder[] } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const timer = setTimeout(() => controller.abort(), 5000);
    setHistory(null);
    setFailed(false);
    async function load() {
      const path = [epoch, kind, row.id].map(encodeURIComponent).join("/");
      const response = await fetch("/api/operator/v1/pilote/history/" + path,
        { signal: controller.signal, cache: "no-store" });
      if (!response.ok) throw new Error("history unavailable");
      const result = await response.json();
      if (result.id !== row.id || result.epoch !== epoch || result.kind !== kind ||
          !Array.isArray(result.events) || !["direct", "legacy_unique", "unknown"].includes(result.origin))
        throw new Error("invalid history");
      if (active) setHistory(result);
    }
    load().catch(() => { if (active) setFailed(true); }).finally(() => clearTimeout(timer));
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [epoch, kind, row.id]);
  if (failed) return <p role="status">Historique détaillé indisponible.</p>;
  if (!history) return <p role="status">Lecture du journal…</p>;
  const linked = history.events;
  const place = linked.find(e => e.intent === "PLACE");
  return <>
    <dl className="activity-fields">
      <div><dt>Stop initial</dt><dd>{px(place?.stop)}</dd></div>
      <div><dt>Objectif initial</dt><dd>{px(place?.target)}</dd></div>
      <div><dt>Perte estimée au placement (USDT)</dt><dd>{num(place?.estimated_loss_usd)}</dd></div>
      <div><dt>Exécution sur carnet</dt><dd>Indéterminée · aucun reçu associé</dd></div>
    </dl>
    {history.origin === "unknown" && <p>Ordre d’origine indéterminé.</p>}
    <ol aria-label="Événements PAPER">{linked.map((e, i) => <li key={i}>
      <strong>{e.intent}</strong> · {when(e.ts_ms)} UTC · {e.order_id}
      {e.price != null && <> · prix {px(e.price)}</>}
      {e.principal != null && <> · montant {num(e.principal)} USDT</>}
      {e.fee != null && <> · frais {num(e.fee, 6)} USDT</>}
      {e.reason && <> · {REASONS[e.reason] ?? e.reason}</>}
    </li>)}</ol>
    {!place && <p className="pilote-muted">Placement absent des événements identifiables du journal.</p>}
  </>;
}

function PastOrders({ trades: raw, epoch }: { trades: Past[]; epoch: string }) {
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
    <div className="pilote-table-wrap" data-testid="orders-closed">
      <table className="pilote-table orders-table" aria-label="Historique PAPER">
      <thead><tr>{["Actif · Fiche","PnL USDT","Δ prix","Sens","État","Fin UTC","Prix","Exchange","Taille USDT","Stratégie","Motif"].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{!shown.length && <tr><td colSpan={11}>Aucun ordre pour cette sélection.</td></tr>}
      {shown.map(t => <OrderRow key={t.id} row={t}
      fields={{ Identifiant: t.id, Stratégie: t.strategy, Ordre: t.order, Prix: t.prices, Motif: REASONS[t.reason] ?? t.reason,
        Taille: t.size == null ? "—" : num(t.size) + " USDT", "Fin (UTC)": when(t.ms), Décision: t.sha ?? "—" }}><OrderHistory row={t} epoch={epoch}/></OrderRow>)}</tbody></table></div>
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
      <div className="pilote-card">
        <p className="pilote-muted">Simulation PAPER · {read.state.paper_epoch_id} · {read.state.as_of_ms == null ? "Heure inconnue" : when(read.state.as_of_ms) + " UTC"}</p>
        <div className="activity-switch" aria-label="Période">
          <button type="button" aria-pressed={!history} onClick={() => setHistory(false)}>En cours</button>
          <button type="button" aria-pressed={history} onClick={() => setHistory(true)}>Historique</button>
        </div>
        <p className="pilote-muted">Δ prix · cours depuis l’entrée initiale. Faites glisser pour voir la suite.</p>
        {history ? <PastOrders key={read.state.paper_epoch_id} epoch={read.state.paper_epoch_id} trades={toPast(read.state.closed_trades, read.state.cancelled_orders ?? [], read.state.symbol)}/> : <>
          <OpenOrders s={read.state}/>
        </>}
      </div>
    </>}
  </section>;
};
