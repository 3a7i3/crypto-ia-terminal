import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MeoIndicators } from "../views/MeoIndicators";
import type { IndicatorsView } from "../lib/meoIndicators";

const view = (over: Partial<IndicatorsView> = {}): IndicatorsView => ({
  schema: "meo-indicators-view/1", base: "DOGE", as_of: "2026-12-12T22:52:38.000Z", status: "PARTIAL", timeframe: "1h",
  group: "all", code_sha: "x", fixture: "SYNTHETIC", failures: 3, assets: ["BTC", "DOGE"],
  venues: [{ id: "okx_perp", exchange: "okx", kind: "perp", check: "VERIFIED" },
           { id: "htx_perp", exchange: "htx", kind: "perp", check: "VERIFIED" }],
  categories: [{ id: "momentum", label: "Momentum", scope: "timeframe", rows: [
    { name: "macd_pct", compared: true,
      consensus: { state: "OK", value: "0.01234567", venues_used: 2, dispersion: "0.00100000", method: "MEDIAN_OF_VERIFIED_VENUES" },
      by_venue: { okx_perp: { state: "OK", value: "0.01184567" }, htx_perp: { state: "NOT_AVAILABLE", reason: "BAR_MISALIGNED" } } }] },
    { id: "volume", label: "Volume et flux", scope: "timeframe", rows: [
    { name: "cvd_session", compared: false, consensus: { state: "NOT_AVAILABLE", reason: "NOT_COMPARED" }, by_venue: {} }] }],
  ...over });

const open = () => {
  const d = screen.getByTestId("meo-indicators") as HTMLDetailsElement;
  d.open = true;
  fireEvent(d, new Event("toggle"));
};

describe("MeoIndicators", () => {
  it("shows one consensus per indicator with the exact value kept in title", async () => {
    render(<MeoIndicators load={async () => view()} />);
    open();
    const table = await screen.findByRole("table", { name: "Momentum" });
    const row = within(table).getByText("MACD (% du prix)").closest("tr")!;
    const exact = within(row).getByTitle("0.01234567");
    expect(exact.textContent).toBe("0,0123");
    expect(within(row).queryByText("OKX perp")).toBeNull();
    expect(screen.getByText(/médiane des plateformes vérifiées/)).toBeTruthy();
    expect(within(screen.getByRole("table", { name: "Volume et flux" })).getByText("non comparé")).toBeTruthy();
  });

  it("per-venue detail shows each platform and the reason of a refusal, never a zero", async () => {
    render(<MeoIndicators load={async () => view()} />);
    open();
    fireEvent.click(await screen.findByLabelText(/Détail par plateforme/));
    const table = screen.getByRole("table", { name: "Momentum" });
    expect(within(table).getByText("OKX perp")).toBeTruthy();
    expect(within(table).getByText("bougie décalée")).toBeTruthy();
  });

  it("a failed read is an alert, not an empty market", async () => {
    render(<MeoIndicators load={async () => { throw new Error("INDICATORS_MISSING"); }} />);
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("INDICATORS_MISSING");
  });

  it("asks the producer again when the timeframe changes", async () => {
    const asked: string[] = [];
    render(<MeoIndicators load={async (a, tf) => { asked.push(`${a}/${tf}`); return view({ timeframe: tf }); }} />);
    open();
    await screen.findByRole("table", { name: "Momentum" });
    fireEvent.change(screen.getByLabelText("Unité"), { target: { value: "4h" } });
    await screen.findByText(/DOGE · 4h/);
    expect(asked).toEqual(["BTC/1h", "BTC/4h"]);
  });
});
