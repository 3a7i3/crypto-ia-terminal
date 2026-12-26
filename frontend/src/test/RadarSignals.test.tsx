// EX-MKT-14 : volume en plus, propagation et cycle de vie, du contrat de l'API au bloc du Radar.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { demoSources, RADAR_DEMO } from "../demo/marketDemo";
import type { RadarDoc } from "../market/radarContract";
import type { AssetSignal, Signals } from "../market/signals";
import { parseSignals, SIGNALS_URL, useLiveSignals, type SignalsState } from "../market/signalsClient";
import { MarketSourcesContext } from "../market/sources";

const S = "\u00a0", M = "\u2212", END = RADAR_DEMO.window.end_ms, QUARTER = 900_000;
const asset = (over: Partial<AssetSignal>): AssetSignal => ({ excess_usdt: "1000", rank_excess: 1, rank_recent: null, spread: "NONE", venues: [], episode: null, episodes_24h: 0, history: Array(96).fill(1), ...over });
const episode = (over = {}) => ({ since_ms: END - QUARTER, since_known: true, quarters: 1, phase: "NEW" as const, peak: 4.8, peak_ms: END, ...over });
const signals = (over: Partial<Signals> = {}): Signals => ({
  schema: "market-signals/1", window_end_ms: END, basis: "a", unusual: 2, venue_usual_usdt: 1000,
  market: { ranked: 4, unusual: 2, new: 1, up: 2, down: 2, flat: 0, unknown: 0, volume_usdt: "470000000", usual_usdt: "300000000", multiple: 1.57 },
  assets: {
    SOL_USDT: asset({ excess_usdt: "333180.43", rank_excess: 2, rank_recent: 2, spread: "SEVERAL", episodes_24h: 3, episode: episode({ since_ms: END - 74 * QUARTER, quarters: 74, phase: "RISING" }),
      history: [...Array(94).fill(null), 3, 4.8], venues: [{ venue: "OKX", state: "ACTIVE", multiple: 25.7, since_ms: END - 2 * QUARTER }, { venue: "MEXC", state: "ACTIVE", multiple: 3, since_ms: END - QUARTER }, { venue: "GATE", state: "QUIET", multiple: 1.1, since_ms: null }, { venue: "HTX", state: "TOO_SMALL", multiple: null, since_ms: null }] }),
    BTC_USDT: asset({ excess_usdt: "93200000", rank_excess: 1 }),
    ETH_USDT: asset({ excess_usdt: "2000", rank_excess: 3, rank_recent: 1, spread: "ONE", episode: episode(), venues: [{ venue: "OKX", state: "ACTIVE", multiple: 3, since_ms: END - QUARTER }] }),
    DOGE_USDT: asset({ excess_usdt: "-500", rank_excess: 4, spread: "UNKNOWN" }),
  }, ...over });
const live = { ...RADAR_DEMO, rows: RADAR_DEMO.rows.slice(0, 4) } as RadarDoc;
const show = (state: SignalsState, path = "/paper-live/market") => {
  window.history.replaceState({}, "", path);
  return render(<MarketSourcesContext.Provider value={{ ...demoSources("synthetic"), demo: false, useRadar: () => ({ kind: "ready", doc: live, asOf: END, late: false }), useSignals: () => state }}><App /></MarketSourcesContext.Provider>);
};
const row = (base: string) => screen.getByTestId(`radar-card-${base}_USDT`);
const order = () => screen.getAllByTestId(/^radar-card-/).map(e => e.dataset.testid!.slice(11, -5) + e.querySelector(".mk-rb-rank")!.textContent);
beforeEach(() => { sessionStorage.clear(); vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 503 }))); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Signaux du Radar", () => {
  it("dit où en est chaque activité, depuis quand et sur combien d'exchanges", () => {
    show({ doc: signals(), detail: null });
    expect(row("SOL")).toHaveTextContent("Accélère depuis 20:00 (18 h) · 2 exchanges sur 3");
    expect(row("SOL").textContent).toContain(`+333${S}k`);
    expect(row("ETH")).toHaveTextContent("Vient d’apparaître · OKX seul");
    expect(row("BTC")).toHaveTextContent("Sous le seuil de ×2");
    expect(row("DOGE").textContent).toContain(`${M}500`);
    expect(document.querySelector(".mk-rb-market")!.textContent).toBe(`Inhabituelles2 sur 41${S}nouvellePrix 15 min2 ↑ 2 ↓0${S}stableVolume total×1,6470${S}M USDT`);
  });
  it("trie par les rangs publiés, sans recalcul", () => {
    show({ doc: signals(), detail: null });
    const sort = (name: string) => fireEvent.click(within(screen.getByRole("group", { name: "Trier par" })).getByRole("button", { name }));
    expect(order()).toEqual(["SOL1", "BTC2", "ETH3", "DOGE4"]);
    sort("Volume en plus"); expect(order()).toEqual(["BTC1", "SOL2", "ETH3", "DOGE4"]);
    sort("Récentes"); expect(order()).toEqual(["ETH1", "SOL2"]);
    expect(window.location.search).toBe("?tri=recentes");
    sort("Multiple"); expect(order()).toEqual(["SOL1", "BTC2", "ETH3", "DOGE4"]);
  });
  it("détaille les 24 h et chaque exchange ; un trou reste un trou, un petit exchange n'est pas jugé", () => {
    show({ doc: signals(), detail: null }, "/paper-live/market?paire=SOL_USDT");
    expect(row("SOL").querySelectorAll(".mk-rb-history rect")).toHaveLength(2);
    expect(row("SOL")).toHaveTextContent("plus haut ×4,8 à 14:30");
    expect([...row("SOL").querySelectorAll(".mk-rb-venues li")].map(li => li.textContent)).toEqual(["OKX×25,7depuis 14:00", "MEXC×3,0depuis 14:15", "Gate×1,1habituel", "HTX—volume habituel trop petit"]);
    expect(row("SOL").textContent).toContain(`333${S}180,43${S}USDT`); // valeur exacte
  });
  it("sans signaux, garde le classement et dit pourquoi", () => {
    show({ doc: null, detail: "pas encore publiés" });
    expect(order()).toHaveLength(4);
    expect(screen.getByText("Volume en plus et propagation indisponibles : pas encore publiés.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Trier par" })).toBeNull();
  });
  it("n'associe jamais les signaux d'un autre quart d'heure ni ceux de tous les exchanges à un seul", () => {
    show({ doc: signals({ window_end_ms: END - QUARTER }), detail: null });
    expect(document.querySelector(".mk-rb-signal")).toBeNull();
    cleanup();
    show({ doc: signals(), detail: null }, "/paper-live/market?exchange=OKX");
    expect(document.querySelector(".mk-rb-market")).toBeNull();
  });
});

describe("Lecture des signaux", () => {
  it("refuse une publication hors contrat", () => {
    expect(parseSignals(signals())).toEqual(signals());
    const bad = (over: object) => ({ ...signals(), assets: { SOL_USDT: { ...asset({}), ...over } } });
    for (const body of [null, {}, { ...signals(), schema: "market-signals/2" }, bad({ excess_usdt: 5 }), bad({ spread: "MANY" }), bad({ history: null }), bad({ venues: [{ venue: "BINANCE" }] }), bad({ episode: {} })]) expect(() => parseSignals(body)).toThrow("CONTRACT");
  });
  it("relit quand le classement change, et réessaie seulement si la lecture a manqué", async () => {
    let answer = () => new Response(JSON.stringify({ error_code: "SIGNALS_MISSING" }), { status: 503 });
    const fetched = vi.fn(async (_: string) => answer());
    vi.stubGlobal("fetch", fetched);
    let seen: SignalsState | null = null;
    const Probe = ({ doc }: { doc: RadarDoc }) => { seen = useLiveSignals({ kind: "ready", doc, asOf: END, late: false }); return null; };
    const settle = () => act(async () => { await new Promise(r => setTimeout(r, 5)); });
    const view = render(<Probe doc={live} />); await settle();
    expect(seen).toEqual({ doc: null, detail: "pas encore publiés" });
    answer = () => new Response(JSON.stringify(signals()));
    view.rerender(<Probe doc={{ ...live, generated_ms: END + 1 }} />); await settle();
    expect(seen!.doc?.window_end_ms).toBe(END);
    view.rerender(<Probe doc={{ ...live, generated_ms: END + 2 }} />); await settle();
    expect(fetched).toHaveBeenCalledTimes(2);
    expect(fetched.mock.calls[0][0]).toBe(SIGNALS_URL);
    view.rerender(<Probe doc={{ ...live, window: { ...live.window, end_ms: END + QUARTER } }} />); await settle();
    expect(fetched).toHaveBeenCalledTimes(3);
  });
});
