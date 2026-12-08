import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { readMeoLiveObservers, readMeoLiveTape, type MeoLiveObservers } from "../lib/meoLive";
import { MeoObserverBoard } from "../views/MeoObserverBoard";

const observers: MeoLiveObservers = {
  minute: "2026-12-08T03:12:00Z",
  A01: { open: "89001", high: "89013.1", low: "89000.5", last: "89012.40", reason: null },
  A02: { buy_qty: "0.51", sell_qty: "0.0012", delta: "0.5088", reason: null },
  A03: { bid: null, ask: null, mid: null, spread_bps: null, bid_depth: null, ask_depth: null, depth_imbalance: null,
    weighted_mid: null, reason: "TRANSPORT_SILENT_2S" },
  A04: { trades_minute: 0, trades_5m: 12, minutes_5m: 5, reason: null },
  A05: { returns_1m: ["0.000134", "-0.000021"], realized_variance: "0.000000018397", reason: null },
  A06: { trades_state: "RECEIVING", trades_reason: null, book_state: "INTERRUPTED", book_reason: "TRANSPORT_SILENT_2S",
    checksum_ok: 812, checksum_mismatch: 0, book_snapshots: 1, refused_frames: 0, reason: null },
};

const base = {
  label: "LIVE · brut, non analysé", nature: "LIVE_RAW", evidence_kind: "LIVE", venue: "Kraken", market_type: "Spot",
  instrument_id: "BTC/USDT", generated_at: "2026-12-08T03:12:05.000Z", state: "RECEIVING", state_reason: null,
  state_since: null, slice_id: null, last_frame_at: null, counts: {}, trades: [], minutes: [],
};

describe("Terminal MEO direct table A01–A06 (schema 0.2)", () => {
  it("accepts 0.1 without observers, 0.2 only with a valid observers block", () => {
    expect(readMeoLiveTape({ ...base, schema: "cat.meo.live-trades/0.1" })).not.toBeNull();
    expect(readMeoLiveTape({ ...base, schema: "cat.meo.live-trades/0.2" })).toBeNull();
    expect(readMeoLiveTape({ ...base, schema: "cat.meo.live-trades/0.2", observers })?.observers?.A01.last).toBe("89012.40");
    expect(readMeoLiveObservers({ ...observers, A07: { reason: null } })).toBeNull();
    expect(readMeoLiveObservers({ ...observers, A05: { realized_variance: 0.5, reason: null } })).toBeNull();
  });

  it("shows exact values, keeps the report button, and says why a value is missing (never 0)", () => {
    render(<MeoObserverBoard reports={[]} onOpen={() => {}} live={observers} />);
    const region = screen.getByRole("region", { name: "Observateurs" });
    expect(within(region).getByText(/LIVE · brut, non certifié · minute 03:12 UTC/)).toBeInTheDocument();
    const rows = within(region).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("89012.40");
    expect(rows[3]).toHaveTextContent("TRANSPORT_SILENT_2S");
    expect(rows[3]).not.toHaveTextContent(/Mid\s*0/);
    expect(rows[4]).toHaveTextContent("Trades/min 0");
    expect(rows[5]).toHaveTextContent("0.000134 · -0.000021");
    expect(rows[6]).toHaveTextContent("CRC OK 812");
    expect(rows[1]).toHaveTextContent("Aucun rapport publié");
  });

  it("says when the direct reading is unavailable", () => {
    render(<MeoObserverBoard reports={[]} onOpen={() => {}} live={null} />);
    expect(screen.getAllByText("Pas de lecture directe")).toHaveLength(6);
  });
});
