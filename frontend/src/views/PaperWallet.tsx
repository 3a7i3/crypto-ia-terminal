import { usePilote } from "../lib/piloteClient";
import { EquityLine } from "./EquityLine";
import "./pilote.css";

const money = (v: number | null | undefined) => typeof v === "number" && Number.isFinite(v)
  ? v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " USDT" : "Inconnu";

export function PaperWallet() {
  const read = usePilote();
  if (read.kind !== "connected") return <p role="status">{read.kind === "loading" ? "Lecture du portefeuille PAPER…" : `Portefeuille PAPER indisponible (${read.code}).`}</p>;
  const s = read.state, c = s.capital;
  const free = c.reserved_orders == null ? null : c.cash - c.reserved_orders;
  return <section className="pilote" aria-label="Portefeuille PAPER">
    <div className="pilote-card">
      <p className="pilote-muted">Simulation PAPER · {s.paper_epoch_id}</p>
      <h2 className="wallet-amount">{money(c.equity)}</h2>
      <p>Variation depuis le départ · {money(c.equity == null ? null : c.equity - c.initial)}</p>
      <EquityLine s={s}/>
      <p className="pilote-muted">Dernier cycle · {s.as_of_ms == null ? "Inconnu" : new Date(s.as_of_ms).toISOString().slice(0,16).replace("T", " ") + " UTC"}</p>
    </div>
    <dl className="pilote-card wallet-metrics">{Object.entries({
      "Capital de départ": c.initial, "Capital engagé": c.engaged, "Cash total": c.cash,
      "Dont réservé aux ordres": c.reserved_orders, "Disponible pour de nouveaux ordres": free,
      "PnL réalisé": c.realized_pnl, "Frais cumulés": c.fees_paid,
    }).map(([name,value]) => <div key={name}><dt>{name}</dt><dd>{money(value)}</dd></div>)}</dl>
  </section>;
}
