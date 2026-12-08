import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchMeoLive, readMeoLiveTape, type MeoLiveTape } from "../lib/meoLive";
import { MeoLiveTape as MeoLiveTapeView } from "../views/MeoLiveTape";
import { MeoTerminalRoute, MeoTerminalView } from "../views/MeoTerminalView";

const tape: MeoLiveTape & Record<string, unknown> = {
  schema: "cat.meo.live-trades/0.1", label: "LIVE · brut, non analysé", nature: "LIVE_RAW", evidence_kind: "LIVE",
  venue: "Kraken", market_type: "Spot", instrument_id: "BTC/USDT", generated_at: "2026-12-06T20:01:05.000Z",
  state: "RECEIVING", state_reason: null, state_since: null, slice_id: "20261206T200000Z",
  last_frame_at: "2026-12-06T20:01:04.250Z", counts: { trades_seen: 3, duplicates: 0, refused_items: 0, refused_frames: 0 },
  trades: [
    { trade_id: "12", side: "sell", price: "89012.40", qty: "0.00120000", time: "2026-12-06T20:01:04.120345Z", received_at: "2026-12-06T20:01:04.250Z", snapshot: false },
    { trade_id: "11", side: "buy", price: "89013.1", qty: "0.5", time: "2026-12-06T20:00:59.000001Z", received_at: "2026-12-06T20:00:59.100Z", snapshot: false },
    { trade_id: "10", side: "buy", price: "89001", qty: "0.01", time: "2026-12-06T19:59:30.5Z", received_at: "2026-12-06T20:00:00.400Z", snapshot: true },
  ],
  minutes: [
    { minute: "2026-12-06T19:59:00Z", trades: 1, buy_qty: "0.01", sell_qty: "0", unknown_side_qty: "0", open: "89001", high: "89001", low: "89001", close: "89001", partial: true },
    { minute: "2026-12-06T20:00:00Z", trades: 1, buy_qty: "0.5", sell_qty: "0", unknown_side_qty: "0", open: "89013.1", high: "89013.1", low: "89013.1", close: "89013.1", partial: true },
    { minute: "2026-12-06T20:01:00Z", trades: 1, buy_qty: "0", sell_qty: "0.00120000", unknown_side_qty: "0", open: "89012.40", high: "89012.40", low: "89012.40", close: "89012.40", partial: false },
  ],
};

afterEach(() => vi.restoreAllMocks());

describe("Terminal MEO raw live tape (MEO-LIVE-01)", () => {
  it("2026-12-08: the terminal no longer shows the trade tape (the machine reads it, the operator does not)", () => {
    render(<MeoTerminalView live={{ kind: "live", tape: readMeoLiveTape(tape)! }} />);
    expect(screen.queryByRole("region", { name: "Ruban live" })).toBeNull();
    expect(screen.queryByText("0.00120000")).toBeNull();
  });

  it("shows the live lines with their exact Kraken text, the current minute and the price line", () => {
    render(<MeoLiveTapeView live={{ kind: "live", tape: readMeoLiveTape(tape)! }} />);
    const section = screen.getByRole("region", { name: "Ruban live" });
    expect(within(section).getByText("LIVE · brut, non analysé")).toBeInTheDocument();
    expect(within(section).getByRole("status")).toHaveTextContent("EN DIRECT · dernière trame 20:01:04 UTC");
    const lines = within(section).getByRole("list", { name: "3 derniers trades, du plus récent au plus ancien" });
    const first = within(lines).getAllByRole("listitem")[0];
    expect(first).toHaveTextContent("20:01:04.120");
    expect(first).toHaveTextContent("VENTE");
    expect(first).toHaveTextContent("89012.40");   // trailing zero kept: text, never a float
    expect(first).toHaveTextContent("0.00120000");
    expect(within(lines).getAllByRole("listitem")[2]).toHaveTextContent("instantané");
    expect(within(section).getByText("0.00120000 BTC")).toBeInTheDocument();
    expect(within(section).getByRole("img")).toHaveAccessibleName(/de 89001 à 89012.40/);
    expect(within(section).getByText(/n’alimentent aucun rapport/)).toBeInTheDocument();
  });

  it("states an interruption with its time and reason, never as an empty tape", () => {
    const stopped = { ...tape, state: "INTERRUPTED", state_reason: "SLICE_SEALED", state_since: "2026-12-06T20:15:00.100Z" };
    render(<MeoLiveTapeView live={{ kind: "live", tape: readMeoLiveTape(stopped)! }} />);
    expect(screen.getByRole("region", { name: "Ruban live" })).toHaveAttribute("data-state", "INTERRUPTED");
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("INTERROMPU depuis 20:15:00 UTC · tranche scellée, la suivante démarre");
  });

  it("keeps a server refusal visible", () => {
    render(<MeoLiveTapeView live={{ kind: "unavailable", code: "MEO_LIVE_STALE" }} />);
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("INDISPONIBLE · le ruban n’a pas été mis à jour depuis plus de 10 s");
    expect(screen.getByText(/Ruban indisponible \(MEO_LIVE_STALE\)/)).toBeInTheDocument();
  });

  it("refuses a tape that breaks the contract", () => {
    expect(readMeoLiveTape({ ...tape, trades: [{ ...tape.trades[0], price: 1.5 }] })).toBeNull();
    expect(readMeoLiveTape({ ...tape, nature: "REAL" })).toBeNull();
    expect(readMeoLiveTape({ ...tape, state_reason: "SILENT" })).toBeNull();
    expect(readMeoLiveTape({ ...tape, extra: 1 })).toBeNull();
  });

  it("maps 200 to live and keeps the server code of a 503", async () => {
    const body = (v: unknown, status: number) => new Response(JSON.stringify(v), { status });
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(body(tape, 200))
      .mockResolvedValueOnce(body({ error_code: "MEO_LIVE_STALE" }, 503));
    expect((await fetchMeoLive()).kind).toBe("live");
    expect(await fetchMeoLive()).toEqual({ kind: "unavailable", code: "MEO_LIVE_STALE" });
  });

  it("polls the live tape on its own rhythm next to the report feed", async () => {
    const loadLive = vi.fn(async () => ({ kind: "live" as const, tape: readMeoLiveTape(tape)! }));
    render(<MeoTerminalRoute load={async () => ({ kind: "unavailable", code: "X" })} loadLive={loadLive} liveRefreshMs={20} />);
    await vi.waitFor(() => expect(loadLive.mock.calls.length).toBeGreaterThan(1));
  });
});
