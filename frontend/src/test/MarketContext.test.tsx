// EX-MKT-06 : positions ouvertes, financement et historique du classement, du contrat de l'API à l'écran.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { demoSources } from "../demo/marketDemo";
import { CONTEXT_REFRESH_MS, createContextStore, parseContext, type ContextDoc, type ContextState, type Measures } from "../market/contextClient";
import { MarketSourcesContext } from "../market/sources";

const S = "\u00a0", M = "\u2212", END = 1_798_092_000_000, NOW = END + 100_000;
const RADAR = "/paper-live/market", MICRO = "/paper-live/market/microstructure/BTC_USDT";
const steps = (first: Measures["15m"]): Measures => ({ "15m": first, "1h": { state: "ABSENT" }, "4h": { state: "PENDING" }, "24h": { state: "PENDING" } });
const asset = (over: object = {}) => ({ observed_ms: NOW, held_contracts: "1000", held_usdt: "5202901.55", held_changes: steps({ state: "READ", pct: 1.234 }),
  funding_pct: -0.0022, index_price: "2", fair_price: "1.9", gap_pct: -5, ...over });
const entry = (i: number, over: object = {}) => ({ symbol: `T${i}_USDT`, window_end_ms: END, rank: 1 + i % 10, multiple: 4.8, partial: false, venue: "OKX", price: "0.00120",
  observed_ms: NOW, after: steps({ state: "READ", pct: -0.5 }), ...over });
const doc = (over: object = {}) => ({ schema: "market-context/2", venue: "MEXC", product: "PERP", generated_ms: NOW, window_end_ms: END, top: 10,
  history: { since_ms: END, last_ms: END, day_read: 5, day_expected: 96, unverified: 0 }, assets: { BTC_USDT: asset() }, entries: [entry(0)], ...over }) as unknown as ContextDoc;
const served = (over: object = {}) => ({ ...doc(), served_ms: NOW + 1000, late: false, ...over });
const show = (path: string, state: ContextState, demo = true) => {
  window.history.replaceState({}, "", path);
  return render(<MarketSourcesContext.Provider value={{ ...demoSources("synthetic"), demo, useMarketContext: () => state }}><App /></MarketSourcesContext.Provider>);
};
const ready = (over: object = {}, late = false): ContextState => ({ kind: "ready", doc: doc(over), late });
beforeEach(() => { sessionStorage.clear(); vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 503 }))); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("Contrat du contexte", () => {
  it("garde la publication telle quelle", () => { expect(parseContext(served())).toEqual(served()); });
  it.each([
    ["schéma", { schema: "market-context/1" }], ["exchange inconnu", { entries: [entry(0, { venue: "BINANCE" })] }], ["sans heure du serveur", { served_ms: null }], ["mesure sans état", { assets: { BTC_USDT: asset({ held_changes: {} }) } }],
    ["zéro à la place d'un relevé", { entries: [entry(0, { after: steps({ state: "READ" } as never) })] }], ["montant flottant", { assets: { BTC_USDT: asset({ held_usdt: 5 }) } }],
    ["historique absent", { history: null }],
  ])("refuse : %s", (_, over) => { expect(() => parseContext(served(over))).toThrow("CONTRACT"); });
});

describe("Lecture partagée", () => {
  it("garde la dernière lecture pendant une coupure, la dit en retard, puis la retire", async () => {
    vi.useFakeTimers();
    let answer = () => new Response(JSON.stringify(served()));
    vi.stubGlobal("fetch", vi.fn(async () => answer()));
    const store = createContextStore();
    const stop = store.subscribe(() => undefined);
    await vi.advanceTimersByTimeAsync(0);
    expect(store.get()).toMatchObject({ kind: "ready", late: false });
    answer = () => new Response("{}", { status: 502 });
    await vi.advanceTimersByTimeAsync(CONTEXT_REFRESH_MS);
    expect(store.get()).toMatchObject({ kind: "ready", late: false });
    await vi.advanceTimersByTimeAsync(3 * CONTEXT_REFRESH_MS);
    expect(store.get()).toMatchObject({ kind: "ready", late: true });
    await vi.advanceTimersByTimeAsync(2 * 3_600_000);
    expect(store.get().kind).toBe("unavailable");
    stop();
    const calls = vi.mocked(fetch).mock.calls.length;
    await vi.advanceTimersByTimeAsync(5 * CONTEXT_REFRESH_MS);
    expect(vi.mocked(fetch).mock.calls.length).toBe(calls);
  });
  it("ignore une publication plus ancienne et nomme une source non installée", async () => {
    const answers = [new Response(JSON.stringify(served())), new Response(JSON.stringify(served({ generated_ms: NOW - 1 })))];
    vi.stubGlobal("fetch", vi.fn(async () => answers.shift()!));
    const store = createContextStore();
    await store.refresh(); await store.refresh();
    expect(store.get()).toMatchObject({ doc: { generated_ms: NOW } });
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"error_code":"CONTEXT_NOT_CONFIGURED"}', { status: 503 })));
    const other = createContextStore();
    await other.refresh();
    expect(other.get()).toEqual({ kind: "unavailable", detail: "relevés pas encore installés sur le serveur" });
  });
});

describe("Positions ouvertes, dans Microstructure", () => {
  const block = () => screen.getByRole("region", { name: "Positions et financement" });
  it("montre le montant, les quatre durées, le financement et l'écart, avec leurs heures", async () => {
    show(MICRO, ready());
    await screen.findByTestId("microstructure");
    for (const text of [`5,2${S}M${S}USDT`, `15 min+1,23${S}%`, "1 hmanquant", "4 hà venir", `${M}0,0022${S}% · vendeurs payeurs`, `${M}5,00${S}%`, "Lu à 06:01 UTC · variations au relevé de 06:00"])
      expect(block().textContent).toContain(text);
    expect(within(block()).getByText(/5,2/)).toHaveAttribute("title", `5${S}202${S}901,55${S}USDT`);
  });
  it("n'affiche jamais zéro pour une valeur absente", async () => {
    show(MICRO, ready({ assets: { BTC_USDT: asset({ held_usdt: null, funding_pct: null, gap_pct: null }) } }, true));
    await screen.findByTestId("microstructure");
    expect(within(block()).getAllByText("Indisponible")).toHaveLength(3);
    expect(block().textContent).not.toMatch(/\b0(,0+)?\s?%/);
    expect(block().textContent).toContain("En retard");
  });
  it.each([
    [{ assets: {} }, "relevé seulement pour les actifs classés présents sur MEXC"], [{ assets: { BTC_USDT: asset({ observed_ms: null }) } }, "MEXC n’a pas donné de relevé"],
  ])("explique une absence", async (over, reason) => {
    show(MICRO, ready(over));
    await screen.findByTestId("microstructure");
    expect(block().textContent).toContain(reason);
  });
});

describe("Historique du classement, dans le bloc du Radar", () => {
  const fold = () => screen.getByRole("button", { name: /^Passées dans le top 10 plus tôt/ });
  const listed = () => [...document.querySelectorAll("#mk-rb-past li")];
  it("replie les entrées passées, les ouvre dans l'ordre et mène à la paire", async () => {
    show(RADAR, ready({ entries: Array.from({ length: 15 }, (_, i) => entry(i, i === 1 ? { partial: true } : {})), history: { since_ms: END, last_ms: END, day_read: 5, day_expected: 96, unverified: 10 } }));
    await screen.findByTestId("scanner-radar");
    expect(listed()).toHaveLength(0);
    expect(fold()).toHaveTextContent("(15)");
    fireEvent.click(fold());
    expect(listed()).toHaveLength(10);
    for (const text of ["T0", `06:00 UTC · n°${S}1`, "×4,8", `${M}0,50${S}%`, "manquant", "à venir"]) expect(listed()[0].textContent).toContain(text);
    expect(listed()[1].textContent).toContain("partiel");
    expect(document.getElementById("mk-rb-past")!.textContent).toContain(`5${S}quarts d’heure relevés sur 96 en 24 h`);
    fireEvent.click(screen.getByRole("button", { name: "Afficher la suite (5)" }));
    expect(listed()).toHaveLength(15);
    act(() => { fireEvent.click(listed()[2].querySelector("a")!); });
    expect(window.location.pathname).toBe("/paper-live/market/microstructure/T2_USDT");
  });
  it("montre l'entrée d'une crypto classée dans son détail, avec le prix exact et son exchange", async () => {
    show(RADAR + "?paire=BTC_USDT", ready({ entries: [entry(0, { symbol: "BTC_USDT" })] }));
    const row = await screen.findByTestId("radar-card-BTC_USDT");
    for (const text of ["Entrée dans les premiers à 06:00 UTC", "prix 0,00120 sur OKX", `${M}0,50${S}%`]) expect(row.textContent).toContain(text);
    expect(fold()).toHaveTextContent("(0)");
  });
  it("dit qu'une source est indisponible, sans liste vide", async () => {
    show(RADAR, { kind: "unavailable", detail: "relevés pas encore installés sur le serveur" }, false);
    expect(await screen.findByText(/^Historique indisponible : relevés pas encore/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Passées/ })).toBeNull();
  });
});
