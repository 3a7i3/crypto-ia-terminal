import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { LINE, MachineDetail, useMachine } from "../views/HomeView";

const MachineView = () => <MachineDetail machine={useMachine()} />;
const MachineLine = () => { const { overall, controls } = useMachine(); return <p data-testid="machine-line" data-status={overall}>{LINE[overall]}{controls}</p>; };

// 2026-12-26 — vue Machine du Marché (ancien Accueil). LOCAL TEST FIXTURE (synthétique), jamais une preuve runtime.
const H = 3_600_000;
const now = Date.now();
const pilote = {
  schema: "pilote-state/1", paper_epoch_id: "MDL-PAPER-04", nature: "PAPER", execution_authority: false, symbol: "BTC/USDT",
  universe: ["BTC/USDT", "ETH/USDT"], as_of_ms: now - 30 * 60_000, written_ms: now - 28 * 60_000, mark_price: 91_000,
  capital: { initial: 10_000, equity: 10_120.5, cash: 7_900, engaged: 2_000, realized_pnl: 80.25, fees_paid: 16.4,
    roi_pct: 1.205, drawdown_pct: 0.4, max_drawdown_pct: 1.1 },
  risk: { mode: "ADAPTIVE", floor_pct: 0.001, ceiling_pct: 0.01, last_used_pct: 0.0042, max_open: 5 },
  guards: { stale_data: { max_age_h: 3, stale_symbols: {}, refused: 0 },
    daily_loss: { limit_pct: 0.03, equity_guard: true, day_start_equity: 10_000, loss_pct: 0, blocked: false, refused: 0 },
    risk_budget: { limit_pct: 0.05, used_pct: 0.01, refused: 0 } },
  equity_curve: [[now - 3 * H, 10_000], [now - 2 * H, 9_990], [now - H, 10_120.5], [now - 40 * H, 10_000]],
  positions: [{ trade_id: "P-3", strategy: "S-MR-1", side: "SHORT", entry: 91_500, stop: 92_500, target: 89_500,
    principal: 2_000, unrealized: 10.9, opened_ms: now - 2 * H, expires_ms: now + 40 * H, risk_pct: 0.0042 }],
  strategies: {}, refused_entries: { STALE: 2, BUDGET: 1 }, meo_status: "VERIFIED",
  closed_trades: [{ trade_id: "P-1", strategy: "S-MR-1", side: "LONG", opened_ms: now - 6 * H, closed_ms: now - 5 * H,
    entry: 90_000, exit: 91_000, pnl: 120.5, exit_reason: "TARGET" }],
  candles_1h: Array.from({ length: 48 }, (_, i) => ({ ts_ms: now - (48 - i) * H, open: 90_000, high: 90_200, low: 89_900, close: 90_000 + i * 10 })),
  recent_orders: [
    { order_id: "close", trade_id: "P-1", ts_ms: now - 5 * H, side: "SELL", intent: "CLOSE", price: 91_000 },
    { order_id: "o1", trade_id: "P-3", ts_ms: now - 2 * H, side: "SELL", intent: "OPEN", price: 91_500, fee: 8, position_side: "SHORT" },
    { order_id: "o0", trade_id: "P-0", ts_ms: now - 30 * H, side: "BUY", intent: "OPEN", price: 90_000, fee: 8, position_side: "LONG" },
  ],
  cancelled_orders: [{ order_id: "c1", strategy: "S-MR-1", side: "LONG", placed_ms: now - 4 * H, cancelled_ms: now - 3 * H,
    limit: 90_000, mark: 90_500, reprices: 2, reason: "EXPIRED", add_no: 0 }],
};
const link = (key: string, status: string) =>
  ({ key, label: key, status, detail: "d", observed_at: "2026-12-09T05:00:00Z", age_s: 60 });
const chain = (tick = "OK") => ({
  schema: "cat.operator.chain-health/1", observed_at: "2026-12-09T05:00:00Z",
  links: [link("meo_btc", "OK"), link("meo_live", "LATE"), link("meo_overview", "OK"), link("meo_states", "OK"),
    link("pilote_tick", tick), link("pilote_state", "OK"), link("disks", "OK")],
  stability: { drawdown_pct: 0.4, max_drawdown_pct: 1.1, ticks_24h: { ok: 23, failed: 1 }, ticks_7d: { ok: 160, failed: 1 },
    consecutive_failures: 0, last_failure: { at: new Date(now - 10 * H).toISOString().slice(0, 19) + "Z", step: "TICK", exit_code: 1 } },
});
const spot = { schema: "meo-spot-overview/1", comparable: 30, receipt_skew_ms: 10, received_ms: now, rows: [],
  state: { sentence: "Kraken et MEXC alignés sur 30 paires.", overall: { comparable: 30 }, persistent_streak: 0, identity_check_bp: 1, by_quote: {} } };

function serve(over: Partial<Record<string, [number, unknown]>> = {}) {
  const routes: Record<string, [number, unknown]> = {
    "/api/operator/v1/chain-health": [200, chain()],
    "/api/operator/v1/pilote/state": [200, pilote],
    "/api/operator/v1/meo/spot-overview": [200, spot],
    ...over,
  };
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    expect((init?.method ?? "GET").toUpperCase()).toBe("GET");
    const [status, body] = routes[url] ?? [404, { error_code: "UNEXPECTED" }];
    return new Response(JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
const show = () => render(<MemoryRouter><MachineView /></MemoryRouter>);
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Vue Machine · la machine en un coup d'œil", () => {
  it("sums up the machine in one headline from the worst stage, in GET only", async () => {
    const fetchMock = serve();
    show();
    // Pire état des flux MEO (un ruban en retard), jamais une moyenne.
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Une étape est en retard."));
    expect(screen.queryByTestId("home-stage-observe")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Une étape est en retard.");
    // 2026-12-11 (doublons D8) : le compte des ticks 24 h vit dans Système, plus dans le titre.
    expect(screen.getByRole("status")).not.toHaveTextContent("tick(s) réussi(s)");
    expect(new Set(fetchMock.mock.calls.map(c => c[0]))).toEqual(new Set(Object.keys({
      "/api/operator/v1/chain-health": 1, "/api/operator/v1/pilote/state": 1, "/api/operator/v1/meo/perp-depth?contract=3": 1 })));
  });

  it("la ligne du Radar suit la pire étape ; le détail nomme les contrôles en défaut", async () => {
    serve({ "/api/operator/v1/chain-health": [200, chain("DOWN")] });
    render(<MemoryRouter><MachineLine /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId("machine-line").dataset.status).toBe("DOWN"));
    expect(screen.getByTestId("machine-line")).toHaveTextContent("Machine : étape arrêtée5/7 contrôles OK");
    cleanup(); show();
    const list = await screen.findByRole("list", { name: "Contrôles à regarder" });
    expect(within(list).getAllByRole("listitem").map(item => item.textContent)).toEqual(["meo_live en retard", "pilote_tick arrêté"]);
  });

  it("without boot time puts only the last 24 hours on the timeline: ticks, orders, cancellations, closures and a tick failure", async () => {
    serve();
    show();
    const timeline = await screen.findByTestId("home-timeline");
    expect(timeline.querySelectorAll(".home-mark-tick")).toHaveLength(3);
    expect(timeline.querySelectorAll(".home-mark-order")).toHaveLength(1);
    expect(timeline.querySelector('.home-mark-order[data-side="SELL"]')).not.toBeNull();
    expect(timeline.querySelectorAll(".home-mark-cancel")).toHaveLength(1);
    expect(timeline.querySelector('.home-mark-close[data-tone="up"]')).not.toBeNull();
    await waitFor(() => expect(timeline.querySelectorAll(".home-mark-fail")).toHaveLength(1));
    expect(within(screen.getByTestId("home-capital")).getAllByText(/10\s120,50 USDT/)[0]).toBeInTheDocument();
    expect(screen.getByTestId("home-events").textContent).toContain("Position fermée");
    // 2026-12-11 (doublons D9/D10) : ni tableaux « en chiffres » ni phrase MEO sur l'Accueil.
    expect(screen.queryByText("Kraken et MEXC alignés sur 30 paires.")).toBeNull();
    expect(screen.queryByText(/en chiffres/)).toBeNull();
  });

  it("shows a blocked guard and a stopped tick as stopped, never as running", async () => {
    serve({
      "/api/operator/v1/chain-health": [200, chain("DOWN")],
      "/api/operator/v1/pilote/state": [200, { ...pilote, guards: { ...pilote.guards,
        daily_loss: { ...pilote.guards.daily_loss, loss_pct: 0.031, blocked: true } } }],
    });
    show();
    await waitFor(() => expect(screen.getByRole("status").dataset.status).toBe("DOWN"));
    expect(screen.getByRole("status")).toHaveTextContent("Une étape est arrêtée ou bloquée.");
  });

  it("keeps an unreadable source unknown: no timeline, no capital, no invented state", async () => {
    serve({
      "/api/operator/v1/chain-health": [503, { error_code: "CHAIN_HEALTH_UNAVAILABLE" }],
      "/api/operator/v1/pilote/state": [503, { error_code: "PILOTE_STATE_UNAVAILABLE" }],
    });
    show();
    expect(await screen.findByText(/PILOTE_STATE_UNAVAILABLE/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("status").dataset.status).toBe("UNKNOWN"));
    expect(screen.queryByTestId("home-timeline")).toBeNull();
    expect(screen.queryByTestId("home-capital")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Une partie de l'état est inconnue.");
  });
});
it("borne les événements au démarrage et revient au direct", async () => {
  serve({"/api/operator/v1/chain-health":[200,{...chain(),boot_ms:now-36*H}]});
  show();
  await screen.findByText(/Démarrage VPS/);
  expect(screen.getByRole("button",{name:"Session"})).toHaveAttribute("aria-pressed","true");
  expect(document.querySelector(".home-axis")?.textContent).toMatch(/^\d{2}\/\d{2}\/\d{4}$/);
  fireEvent.click(document.querySelector(".home-mark-order")!);
  expect(document.querySelector(".event-detail")).toHaveTextContent("UTC");
  expect(document.querySelectorAll(".home-mark-order")).toHaveLength(2);
  expect(document.querySelectorAll(".home-mark-tick")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button",{name:"Direct"}));
  expect(document.querySelectorAll(".home-mark-order")).toHaveLength(2);
  fireEvent.click(screen.getByRole("button",{name:"24 h"}));
  expect(document.querySelectorAll(".home-mark-order")).toHaveLength(1);
});

it("sépare absence de publication et carnets périmés", async () => {
  const row = {status:"ok",freshness:"FRESH",book_ref:"synthetic",time_basis:"exchange",remaining_ms:2000,bid:1,ask:2,received_ms:now};
  serve({"/api/operator/v1/meo/perp-depth?contract=3":[200,{schema:"perp-depth/3",served_ms:now,published_ms:now,assets:{
    DOGE:{gate:row,okx:{...row,freshness:"STALE",received_ms:now-2001}},SOL:{htx:{...row,freshness:"INVALID",ask:0}}
  }}]});
  show();
  expect(await screen.findByText("1/8")).toBeTruthy();
  expect(screen.getByText("0/8")).toBeTruthy();
  expect(screen.getAllByText("Non publié")).toHaveLength(3);
});

import contract from "./fixtures/depth-v3.json";

it("counts only 2 of 8 in the actual C43 HTTP response",async()=>{
  serve({"/api/operator/v1/meo/perp-depth?contract=3":[200,contract]});
  show();
  const card=within(screen.getByTestId("home-market"));
  await waitFor(()=>expect(card.getByLabelText("BTC")).toHaveAttribute("value","2"));
  expect(card.getByText(/3 en réception seule/)).toBeTruthy();
});

it("B05 removes coverage immediately on interruption while the tab remains open", async () => {
  serve({"/api/operator/v1/meo/perp-depth?contract=3":[200,contract]});
  show();
  const card = within(screen.getByTestId("home-market"));
  expect(await card.findByLabelText("BTC")).toHaveAttribute("value","2");
  fireEvent(window, new Event("offline"));
  expect(card.queryByLabelText("BTC")).toBeNull();
  expect(card.getByText("Aucun relevé récent disponible.")).toBeTruthy();
});
