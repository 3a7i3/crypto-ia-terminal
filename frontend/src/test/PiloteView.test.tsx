import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { PiloteView } from "../views/PiloteView";
import { PILOTE_ENDPOINT } from "../lib/piloteClient";

// PILOTE-01 — LOCAL TEST FIXTURE (synthétique), jamais une preuve runtime.
const H = 3_600_000, T0 = Date.UTC(2026, 11, 8, 0);
const state = {
  schema: "pilote-state/1", paper_epoch_id: "MDL-PAPER-01", nature: "PAPER", execution_authority: false,
  accounting_authority: "paper_trading.paper_portfolio_ledger.project", symbol: "BTC/USDT",
  as_of_ms: T0 + 47 * H, written_ms: Date.now() - 120_000, mark_price: 91_000,
  capital: { initial: 10_000, equity: 10_120.5, cash: 7_900, engaged: 2_000, realized_pnl: 80.25, fees_paid: 16.4,
    roi_pct: 1.205, drawdown_pct: 0.4, max_drawdown_pct: 1.1 },
  risk: { mode: "ADAPTIVE", floor_pct: 0.001, ceiling_pct: 0.01, last_used_pct: 0.0042, max_open: 5 },
  equity_curve: [[T0, 10_000], [T0 + H, 9_990], [T0 + 2 * H, 10_120.5]],
  positions: [{ trade_id: "PILOTE-3", strategy: "S-MOM-1", side: "SHORT", entry: 91_500, stop: 92_500, target: 89_500,
    principal: 2_000, unrealized: 10.9, opened_ms: T0 + 46 * H, expires_ms: T0 + 94 * H, risk_pct: 0.0042 }],
  strategies: {
    "S-MOM-1": { closed_trades: 2, win_rate: 0.5, avg_r: 0.4, pnl: 80.25, open: 1, engaged: 2_000,
      last_decision: { as_of_ms: T0 + 47 * H, action: "ENTER_SHORT", refused: "ALREADY_OPEN_SAME_STRATEGY_SIDE", entry_sha256: "a".repeat(64) } },
    "S-CTRL-0": { closed_trades: 0, win_rate: null, avg_r: null, pnl: 0, open: 0, engaged: 0,
      last_decision: { as_of_ms: T0 + 47 * H, action: "NO_ENTRY", refused: null, entry_sha256: "b".repeat(64) } },
  },
  closed_trades: [{ trade_id: "PILOTE-1", strategy: "S-MOM-1", side: "LONG", opened_ms: T0, closed_ms: T0 + 5 * H,
    entry: 90_000, exit: 91_000, pnl: 120.5, exit_reason: "TARGET" }],
  refused_entries: {}, meo_status: "VERIFIED",
  candles_1h: Array.from({ length: 48 }, (_, i) => ({ ts_ms: T0 + i * H, open: 90_000 + i * 10, high: 90_200 + i * 10, low: 89_900 + i * 10, close: 90_050 + i * 10 })),
  recent_orders: [{ order_id: "o1", trade_id: "PILOTE-3", ts_ms: T0 + 46 * H, side: "SELL", intent: "OPEN", price: 91_500, fee: 8, position_side: "SHORT" }],
};
const reply = (status: number, body: unknown) =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("PiloteView", () => {
  it("affiche capital, courbe, bougies avec ordres, positions, stratégies et trades depuis le GET seul", async () => {
    reply(200, state);
    render(<PiloteView />);
    await screen.findByLabelText("Capital");
    expect(screen.getByLabelText("Capital")).toHaveTextContent(/10\s120,50 USDT/);
    expect(screen.getByTestId("pilote-equity").querySelector("polyline")).not.toBeNull();
    expect(screen.queryByTestId("pilote-candles")).toBeNull();
    expect(screen.queryByTestId("pilote-chain")).toBeNull();
    expect(screen.getByTestId("pilote-risk")).toHaveTextContent("Perte du jour");
    expect(screen.getByTestId("pilote-strategy-info")).toHaveTextContent("EMA50");
    expect(screen.getByTestId("pilote-slots").children.length).toBeGreaterThan(0);
    expect(within(screen.getByTestId("pilote-positions")).getByText("VENTE")).toBeInTheDocument();
    expect(within(screen.getByTestId("pilote-strategies")).getAllByText("Tendance (momentum)")[0]).toBeInTheDocument();
    expect(screen.queryByTestId("pilote-trades")).toBeNull();
    expect(screen.getByText(/MEO · vérifié/)).toBeInTheDocument();
    const fetchMock = globalThis.fetch as unknown as ReturnType<typeof vi.fn>;
    expect(fetchMock.mock.calls.every(c => c[0] === PILOTE_ENDPOINT && (c[1] as RequestInit).method === "GET")).toBe(true);
  });

  it("une panne n'est jamais un portefeuille vide", async () => {
    reply(503, { error_code: "PILOTE_STATE_UNAVAILABLE" });
    render(<PiloteView />);
    expect(await screen.findByTestId("pilote-unavailable")).toHaveTextContent("PILOTE_STATE_UNAVAILABLE");
    expect(screen.queryByLabelText("Capital")).toBeNull();
  });

  it("refuse un état qui revendique une autorité d'exécution", async () => {
    reply(200, { ...state, execution_authority: true });
    render(<PiloteView />);
    expect(await screen.findByTestId("pilote-unavailable")).toHaveTextContent("CONTRACT_INVALID");
  });
});

describe("Wallet PAPER", () => {
  it("retient le dernier point publié par heure et laisse visibles les heures absentes", async () => {
    const { WalletView: PaperOrdersView } = await import("../views/WalletView");
    reply(200, { ...state, capital: {...state.capital, cash: 5959.08, reserved_orders: 5959.08},
      equity_curve: [[T0, 9990], [T0, 10000], [T0 + H, 9970], [T0 + 3*H, 9938.13]] });
    render(<PaperOrdersView/>);
    const chart = await screen.findByTestId("pilote-equity");
    expect(within(chart).getByRole("img")).toHaveAccessibleName(/3 valorisations/);
    expect(chart.querySelectorAll("polyline")).toHaveLength(1);
    expect(chart.querySelectorAll("circle")).toHaveLength(1);
    expect(screen.getByText("Disponible pour de nouveaux ordres").nextElementSibling).toHaveTextContent("0,00 USDT");
  });
  it.each([0,1])("affiche %i point sans extrapoler", async n => {
    const { WalletView: PaperOrdersView } = await import("../views/WalletView");
    reply(200, { ...state, equity_curve: [[T0, 10000]].slice(0,n) });
    render(<PaperOrdersView/>);
    const chart = await screen.findByTestId("pilote-equity");
    expect(chart.querySelectorAll("polyline")).toHaveLength(0);
    expect(chart.querySelectorAll("circle")).toHaveLength(n);
  });
  it("affiche les compteurs de santé sans inventer de valeur", async () => {
    const { WalletView } = await import("../views/WalletView");
    reply(200, { ...state, closed_trades: [] });
    render(<WalletView/>);
    expect(await screen.findByTestId("gauge-roi")).toBeInTheDocument();
    expect(screen.getByTestId("gauge-win")).toHaveAttribute("data-zone", "unknown");
    expect(screen.getByTestId("gauge-win")).toHaveTextContent("Inconnu");
    expect(screen.getByTestId("wallet-calendar")).toHaveTextContent("0 trade(s) clôturé(s)");
  });
  it("les Positions n'affichent plus la courbe du wallet", async () => {
    const { PaperOrdersView } = await import("../views/PaperOrdersView");
    reply(200, state);
    render(<PaperOrdersView/>);
    await screen.findByTestId("paper-orders-view");
    await screen.findByText(/en attente/);
    expect(screen.queryByTestId("pilote-equity")).toBeNull();
  });
});
