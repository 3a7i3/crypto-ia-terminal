import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { GapTickerBar } from "../components/GapTickerBar";

const row = (pair: string, mid: number, gap = 0) => ({ pair, mid_diff_bp: mid, gap_bp: gap, observations: {} });
describe("GapTickerBar", () => {
  it("shows only pairs that moved apart, with the producer's gap, in GET only", async () => {
    const load = vi.fn().mockResolvedValue({ received_ms: 1, comparable: 3, rows: [row("AAA/USDT", 25), row("BBB/USDT", -12), row("CCC/USDT", 0.5)] });
    render(<MemoryRouter><GapTickerBar load={load as never} refreshMs={60_000} /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId("gap-bar").textContent).toContain("AAA/USDT"));
    const text = screen.getByTestId("gap-bar").textContent ?? "";
    expect(text).toContain("BBB/USDT");
    expect(text).toContain("Kraken plus cher");
    expect(text).not.toContain("CCC/USDT");
  });
  it("says unavailable, never 'aligned', when the read fails", async () => {
    const load = vi.fn().mockRejectedValue(new Error("x"));
    render(<MemoryRouter><GapTickerBar load={load as never} refreshMs={60_000} /></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId("gap-bar").textContent).toContain("indisponibles"));
  });
});
