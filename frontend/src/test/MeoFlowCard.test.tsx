import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MeoFlowCard } from "../views/MeoFlowCard";
import { latestBtcFlow } from "../lib/meoFlow";
import type { MeoCollection } from "../lib/meoPublication";
import type { SealedStates } from "../lib/meoSpot";

const rank = (p: number | null, reason: string | null = null) => ({ rank_pct: p, population: p === null ? 3 : 55, reason });
const a07 = (slice: string, ranks: Record<string, number | null>, reason: string | null = null) => JSON.stringify({
  report_id: `MEO-BTC-${slice}-A07`, slice_id: slice,
  facts: { latest: { start_ns: "1765552500000000000", end_ns: "1765552800000000000", reason,
    ranks: Object.fromEntries(Object.entries(ranks).map(([k, p]) => [k, { "24h": rank(p), "7d": rank(p) }])) } } });
const ALL = { volume_base: 83.6, trade_count: 73.6, mean_trade_size: 85.5, delta: 5.5, close_depth_imbalance: 20, spread_bps_median: 72.7 };
const feed = (...originals: string[]): MeoCollection => ({ kind: "connected", originals, evidenceKind: "HISTORICAL", generatedAt: "x" });
const sealed: SealedStates = { schema: "meo-market-states/1", states: [
  { bucket_start_ms: 1765552800000, file: "f", sha256: "a", verified: true, state: null, flow_summary: {
    method: "SPOT-FLOW-RANK-1", min_history: 36, pair_venues_ranked: 58, sentence: "s",
    highest_volume_change_rank: [{ pair: "ADA/EUR", venue: "MEXC", volume_change_rank_24h: 100 }, { pair: "SOL/USDT", venue: "Kraken", volume_change_rank_24h: 61.2 }] } }] };

describe("MeoFlowCard (F3)", () => {
  it("shows producer ranks and highlights only those outside 10–90 %", async () => {
    render(<MeoFlowCard loadFeed={async () => feed(a07("20261212T150000Z", { ...ALL, delta: 50 }), a07("20261212T151129Z", ALL))}
      loadSealed={async () => sealed} />);
    const delta = (await screen.findByText("Delta acheteurs − vendeurs")).closest("li")!;
    expect(within(delta).getByText("5,5 %")).toBeTruthy();
    expect(delta.hasAttribute("data-unusual")).toBe(true);
    expect(screen.getByText("Volume").closest("li")!.hasAttribute("data-unusual")).toBe(false);
    const ada = (await screen.findByText("ADA/EUR")).closest("li")!;
    expect(ada.hasAttribute("data-unusual")).toBe(true);
    expect(screen.getByText("SOL/USDT").closest("li")!.hasAttribute("data-unusual")).toBe(false);
  });

  it("says history too short and never turns a failed read into a calm flow", async () => {
    render(<MeoFlowCard loadFeed={async () => feed(a07("S", { delta: null }, "HISTORY_TOO_SHORT"))}
      loadSealed={async () => { throw new Error("x"); }} />);
    expect(await screen.findByText(/historique trop court/)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("pas un flux calme");
  });

  it("ignores non-A07 publications and unparsable originals", () => {
    expect(latestBtcFlow(feed("{bad", JSON.stringify({ report_id: "MEO-BTC-S-A03", facts: {} })))).toBeNull();
    expect(latestBtcFlow({ kind: "unavailable", code: "X" })).toBeNull();
  });
});
