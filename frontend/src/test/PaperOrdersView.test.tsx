import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { PaperOrdersView } from "../views/PaperOrdersView";

// PILOTE-01 — LOCAL TEST FIXTURE (synthétique).
const H = 3_600_000, T0 = Date.UTC(2026, 11, 8, 0);
const pos = (id: string, add: number, entry: number) => ({ trade_id: id, strategy: "S-MOM-1", side: "LONG", entry,
  stop: 90_000, target: 95_000, principal: 1_000, unrealized: 10, opened_ms: T0 + add * H, expires_ms: T0 + 48 * H,
  risk_pct: 0.004, group: "PILOTE-1", add_no: add });
const trades = Array.from({ length: 25 }, (_, i) => ({ trade_id: `T-${i}`, strategy: i % 2 ? "S-MR-1" : "S-VOL-1",
  side: i % 3 ? "LONG" : "SHORT", opened_ms: T0, closed_ms: T0 + i * H, entry: 90_000, exit: 90_500, principal: 800,
  pnl: i % 2 ? 5 : -4, exit_reason: "STOP", group: `T-${i}`, add_no: 0, decision_entry_sha256: "c".repeat(64) }));
const state = { schema: "pilote-state/1", paper_epoch_id: "MDL-PAPER-02", nature: "PAPER", execution_authority: false,
  symbol: "BTC/USDT", as_of_ms: T0, mark_price: 91_000,
  capital: { initial: 10_000, equity: 10_000, cash: 7_000, engaged: 3_000, realized_pnl: 0, fees_paid: 0, roi_pct: 0, drawdown_pct: 0, max_drawdown_pct: 0 },
  risk: { mode: "ADAPTIVE", floor_pct: 0.001, ceiling_pct: 0.01, last_used_pct: 0.004, max_open: 5 },
  equity_curve: [], positions: [pos("PILOTE-1", 0, 90_500), pos("PILOTE-2", 1, 91_500), pos("PILOTE-3", 2, 92_500)],
  strategies: {}, closed_trades: trades, entry_mode: "LIMIT",
  pending_orders: [{ order_id: "P-O9", strategy: "S-VOL-1", side: "SHORT", limit: 92_000, stop: 93_000, target: 90_000,
    principal: 700, placed_ms: T0, expires_ms: T0 + 3 * H, reprices: 1, max_reprices: 2, add_no: 0 }],
  cancelled_orders: [{ order_id: "P-O8", strategy: "S-MR-1", side: "LONG", placed_ms: T0, cancelled_ms: T0 + 30 * H,
    limit: 89_000, mark: 91_000, reprices: 2, reason: "SIGNAL_INVALID", add_no: 0 }], refused_entries: {}, meo_status: "UNKNOWN" };
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("PaperOrdersView", () => {
  it("groupe l'ordre initial et ses ajouts, pagine et filtre les ordres passés", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(state), { status: 200 })));
    render(<PaperOrdersView />);
    const open = await screen.findByTestId("orders-open");
    expect(within(open).getByText(/Position · 3 ordres/)).toBeInTheDocument();
    expect(within(open).getByText("Ajout #2")).toBeInTheDocument();
    expect(within(open).getByText("Déplacé 1/2")).toBeInTheDocument();
    expect(screen.queryByTestId("orders-closed")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Historique" }));
    expect(within(screen.getByTestId("orders-closed")).getAllByText("Retiré · signal invalide").length).toBeGreaterThan(0);
    const closed = screen.getByTestId("orders-closed");
    expect(closed.querySelectorAll("details")).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Suivant" }));
    expect(screen.getByTestId("orders-closed").querySelectorAll("details")).toHaveLength(6);
    fireEvent.change(screen.getByLabelText("Sens"), { target: { value: "SHORT" } });
    expect(screen.getByTestId("orders-closed").querySelectorAll("details")).toHaveLength(9);
  });
  it("relie un remplissage partiel et conserve les limites des preuves", async () => {
    const trade = { ...trades[0], trade_id: "PILOTE-3" };
    const event = { order_id: "PILOTE-O6", decision_id: trade.decision_entry_sha256, ts_ms: T0, price: 34.547 };
    const recent_orders = [
      { ...event, intent: "CLOSE", trade_id: trade.trade_id, order_id: "close", reason: "STOP" },
      { ...event, intent: "OPEN", trade_id: trade.trade_id, order_id: "open" },
      { ...event, intent: "FILL", principal: 149.69, reason: "PARTIAL" },
      { ...event, intent: "PLACE", principal: 2004.12, estimated_loss_usd: 8 },
      { ...event, intent: "PLACE", order_id: "étranger", paper_epoch_id: "ancienne" },
    ];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
      url.endsWith("/MDL-PAPER-02/trade/PILOTE-3")
        ? { epoch: state.paper_epoch_id, id: trade.trade_id, kind: "trade", origin: "legacy_unique",
            events: recent_orders.slice(0, 4).reverse() }
        : { ...state, recent_orders: [], closed_trades: [trade], cancelled_orders: [] }
    ))));
    render(<PaperOrdersView />);
    fireEvent.click(await screen.findByRole("button", { name: "Historique" }));
    const row = screen.getByTestId("orders-closed").querySelector("details")!;
    fireEvent.click(row.querySelector("summary")!);
    const entries = await within(row).findAllByRole("listitem");
    expect(entries.map(x => x.querySelector("strong")?.textContent)).toEqual(["PLACE", "FILL", "OPEN", "CLOSE"]);
    expect(entries[0]).toHaveTextContent(/2.004,12 USDT/);
    expect(entries[1]).toHaveTextContent("149,69 USDT");
    expect(row).toHaveTextContent("8,00");
    expect(row).toHaveTextContent("Indéterminée");
  });
  it("une panne n'est pas une absence d'ordres", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"error_code":"PILOTE_STATE_UNAVAILABLE"}', { status: 503 })));
    render(<PaperOrdersView />);
    expect(await screen.findByTestId("orders-unavailable")).toHaveTextContent("PILOTE_STATE_UNAVAILABLE");
    expect(screen.queryByRole("table")).toBeNull();
  });
});
it("garde la grille sans ordre",async()=>{
 vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify({...state,positions:[],pending_orders:[]}))));
 render(<PaperOrdersView/>);
 expect(await screen.findByText("Aucun ordre en cours.")).toBeInTheDocument();
 expect(screen.getByRole("columnheader",{name:"Exchange"})).toBeInTheDocument();
});
