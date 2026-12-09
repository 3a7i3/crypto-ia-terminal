import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { coverageOf, quoteCurrencies, selectRows, shortlist, type SpotOverview, type SpotRow } from "../lib/meoSpot";
import { MeoSpotOverview } from "../views/MeoSpotOverview";

const obs = (spread: number | null, range: number | null, missing: string[] = []) =>
  ({ last: "1", spread_bp: spread, volume_base_24h: "1500000", range_pct_24h: range, missing });
const rows: SpotRow[] = [
  { pair: "BTC/USDT", books: { Kraken: ["99.9", "100"], MEXC: ["100.2", "100.35"] }, gap_bp: 20, direction: "Kraken → MEXC", streak: 3,
    observations: { Kraken: obs(1, 2.1), MEXC: obs(1.5, 2.3) } },
  { pair: "CC/USDT", books: { Kraken: ["0.06818", "0.0683"], MEXC: ["0.0586", "0.05874"] }, gap_bp: 1607, direction: "MEXC → Kraken", streak: 1,
    observations: { Kraken: obs(17, null, ["RANGE_UNAVAILABLE"]), MEXC: obs(24, 9) } },
  { pair: "ETH/USD", books: { Kraken: ["10", "11"] }, observations: { Kraken: obs(9, 4) } },
  { pair: "KAS/USDT", books: { Kraken: null, MEXC: ["1", "1.01"] }, gap_bp: -12, direction: "Kraken → MEXC", streak: 0,
    observations: { Kraken: obs(null, null, ["BBO_UNAVAILABLE", "LAST_UNAVAILABLE"]), MEXC: obs(99, 1) } },
];
const overview: SpotOverview = { schema: "meo-spot-overview/1", comparable: 3, receipt_skew_ms: 16, received_ms: Date.now() - 5000,
  coverage: { Kraken: { listed: 4, valid_bbo: 3 }, MEXC: { listed: 3, valid_bbo: 3 } }, source_errors: {}, aligned: true, rows };
const all = { query: "", venue: "Toutes" as const, quote: "", comparableOnly: false };

describe("MEO multi-exchange · helpers", () => {
  it("sorts by gap with unknown values last, both directions", () => {
    expect(selectRows([...rows], all, "gap", true).map(r => r.pair)).toEqual(["CC/USDT", "BTC/USDT", "KAS/USDT", "ETH/USD"]);
    expect(selectRows([...rows], all, "gap", false).map(r => r.pair)).toEqual(["KAS/USDT", "BTC/USDT", "CC/USDT", "ETH/USD"]);
  });
  it("never merges quote currencies and filters by venue / comparability", () => {
    expect(quoteCurrencies(rows)).toEqual(["USDT", "USD"]);
    expect(selectRows([...rows], { ...all, quote: "USD" }, "pair", false).map(r => r.pair)).toEqual(["ETH/USD"]);
    expect(selectRows([...rows], { ...all, venue: "MEXC" }, "pair", false).map(r => r.pair)).toEqual(["BTC/USDT", "CC/USDT", "KAS/USDT"]);
    expect(selectRows([...rows], { ...all, comparableOnly: true }, "pair", false)).toHaveLength(3);
  });
  it("shortlists positive gaps, the most persistent first", () => {
    expect(shortlist(rows).map(r => r.pair)).toEqual(["BTC/USDT", "CC/USDT"]);
  });
  it("keeps partial and absent coverage distinct", () => {
    expect(coverageOf(rows[0])).toBe("COMPLETE");
    expect(coverageOf(rows[1])).toBe("PARTIAL");
    expect(coverageOf({ pair: "X/USD", books: { Kraken: null }, observations: { Kraken: obs(null, null, ["BBO_UNAVAILABLE"]) } })).toBe("ABSENT");
  });
});

describe("MEO multi-exchange · vue", () => {
  it("shows the status band, the shortlist with its limits and the universe", async () => {
    render(<MeoSpotOverview load={async () => overview} loadHistory={async () => { throw new Error("x"); }} />);
    const band = await screen.findByLabelText("État du relevé");
    expect(within(band).getByText("16 ms")).toBeInTheDocument();
    expect(within(band).getByText("2/2 répondent")).toBeInTheDocument();
    const n2 = screen.getByRole("heading", { name: /À approfondir/ }).closest("section")!;
    expect(within(n2).getByText("Écart ≥ 1 % : vérifier d’abord l’identité de l’actif")).toBeInTheDocument();
    expect(within(n2).queryByText(/opportunit/i)).toBeNull();
    const table = screen.getByRole("table");
    expect(within(table).getAllByText("non comparable")).toHaveLength(1);
    expect(within(table).getByText("non listée")).toBeInTheDocument();
    expect(within(table).getByText("indisponible")).toBeInTheDocument();
  });

  it("opens the market detail with history and the detailed-observer status", async () => {
    const loadHistory = vi.fn(async (pair: string) => ({ schema: "meo-spot-history/1" as const, pair, window_ms: 86_400_000,
      updated_ms: 3, points: [[1, 5, "K>M"], [2, 8, "K>M"], [3, 20, "K>M"]] as [number, number, "K>M"][] }));
    const openDetailed = vi.fn();
    render(<MeoSpotOverview load={async () => overview} loadHistory={loadHistory} onOpenDetailed={openDetailed} />);
    fireEvent.click(await screen.findByRole("button", { name: "BTC/USDT" }));
    expect(loadHistory).toHaveBeenCalledWith("BTC/USDT", expect.anything());
    expect(await screen.findByRole("img", { name: /3 relevés/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir l’observation détaillée" }));
    expect(openDetailed).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "← Univers" }));
    fireEvent.click(await screen.findByRole("button", { name: "KAS/USDT" }));
    expect(await screen.findByText(/Observation détaillée encore indisponible pour KAS\/USDT/)).toBeInTheDocument();
    expect(screen.getByText("meilleurs prix absents, dernier prix absent · heure du prix à la source inconnue")).toBeInTheDocument();
  });

  it("an unavailable source is not an empty universe", async () => {
    render(<MeoSpotOverview load={async () => { throw new Error("503"); }} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ce n’est pas un univers vide");
  });

  it("every button carries a class (MOC button styles)", async () => {
    const { container } = render(<MeoSpotOverview load={async () => overview} />);
    await screen.findByRole("table");
    await waitFor(() => expect(container.querySelectorAll("button:not([class])")).toHaveLength(0));
  });
});

describe("MEO multi-exchange · état du marché", () => {
  const state = { overall: { comparable: 78, mexc_above: 48, mexc_above_pct: 61.5, median_mid_diff_bp: 3.1, p90_abs_mid_diff_bp: 42,
    positive_gaps: 9, persistent_gaps: 4, identity_checks: 1 }, persistent_streak: 5, identity_check_bp: 100,
    sentence: "Sur 78 paires comparables, MEXC cote au-dessus de Kraken pour 61,5 % (milieu de fourchette).",
    by_quote: { USDT: { comparable: 60, mexc_above_pct: 65, median_mid_diff_bp: 4, p90_abs_mid_diff_bp: 40 }, USD: { comparable: 12 } } };
  it("shows the producer sentence, the large figures and the last sealed state with its fingerprint", async () => {
    const loadSealed = vi.fn(async () => ({ schema: "meo-market-states/1" as const, states: [
      { bucket_start_ms: Date.UTC(2026, 11, 8, 7, 15), file: "20261208/x.json", sha256: "abcdef0123456789", verified: true, state: null }] }));
    render(<MeoSpotOverview load={async () => ({ ...overview, state })} loadSealed={loadSealed} />);
    expect(await screen.findByText(state.sentence)).toBeInTheDocument();
    const kpis = screen.getByRole("heading", { name: "État du marché entre plateformes" }).closest("section")!;
    expect(within(kpis).getByText("61,5 %")).toBeInTheDocument();
    expect(within(kpis).getByText("+3,1 pb")).toBeInTheDocument();
    expect(within(kpis).getByRole("table")).toHaveTextContent("USDT");
    expect(await within(kpis).findByText(/Dernier état scellé 07:15:00 UTC · empreinte vérifiée · sha abcdef012345/)).toBeInTheDocument();
  });
  it("an unavailable sealed ledger is not an absence of state", async () => {
    render(<MeoSpotOverview load={async () => ({ ...overview, state })} loadSealed={async () => { throw new Error("503"); }} />);
    expect(await screen.findByText(/États scellés indisponibles/)).toBeInTheDocument();
  });
  it("shows the quantity shown on both legs of a positive gap", async () => {
    const rows2 = overview.rows.map(r => r.pair === "BTC/USDT" ? { ...r, top_qty_base: "0.5", top_notional_quote: "50.2" } : r);
    render(<MeoSpotOverview load={async () => ({ ...overview, rows: rows2 })} loadSealed={async () => { throw new Error("x"); }} />);
    expect(await screen.findByText(/sur 0,5 BTC affichés ≈ 50,2 USDT/)).toBeInTheDocument();
    expect(screen.getAllByText("quantité affichée inconnue").length).toBeGreaterThan(0);
  });
});

describe("MEO multi-exchange · graphiques (simplification 2026-12-09)", () => {
  it("maps every pair by its published 24 h range, most agitated first; a missing range stays grey", async () => {
    render(<MeoSpotOverview load={async () => overview} loadHistory={async () => { throw new Error("x"); }} />);
    const map = await screen.findByTestId("meo-heatmap");
    const tiles = within(map).getAllByRole("button");
    expect(tiles.map(t => t.querySelector("strong")?.textContent)).toEqual(["CC", "ETH", "BTC", "KAS"]);
    // CC: Kraken range absent → the MEXC value is shown, never zero.
    expect(tiles[0]).toHaveTextContent("9,00 %");
    fireEvent.click(tiles[2]);
    expect(await screen.findByRole("heading", { name: /BTC\/USDT/ })).toBeInTheDocument();
  });
  it("draws the median gap over verified sealed states only, with a hole after a missing bucket", async () => {
    const at = (m: number) => Date.UTC(2026, 11, 9, 5, m);
    const st = (m: number, bp: number | undefined, verified = true) => ({ bucket_start_ms: at(m), file: `f${m}`, sha256: "ab".repeat(8), verified,
      state: bp === undefined ? null : { overall: { comparable: 10, median_mid_diff_bp: bp }, sentence: "s", persistent_streak: 5, identity_check_bp: 100, by_quote: {} } });
    const states = [st(30, 2), st(25, 3), st(20, 9, false), st(5, -1), st(0, 1)];
    const state = { overall: { comparable: 10 }, persistent_streak: 5, identity_check_bp: 100, sentence: "Phrase.", by_quote: {} };
    render(<MeoSpotOverview load={async () => ({ ...overview, state })} loadSealed={async () => ({ schema: "meo-market-states/1" as const, states })} />);
    const trend = await screen.findByTestId("meo-sealed-trend");
    expect(within(trend).getByRole("img")).toHaveAccessibleName("4 états scellés, écart médian de -1,0 à +3,0 pb");
    // 05:00–05:05 then 05:25–05:30: the unverified 05:20 state is not drawn and leaves a hole.
    expect(trend.querySelectorAll("path.meo-mx-line")).toHaveLength(2);
  });
});
