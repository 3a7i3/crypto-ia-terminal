// EX-MKT-04 : comportement du Scanner Radar et de Microstructure sur les fixtures de démonstration.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { demoSources, RADAR_DEMO } from "../demo/marketDemo";
import { hourTicks, niceStep } from "../market/CandleChart";
import { multiple, nativeDecimal, shortAmount, signedAmount, signedPct } from "../market/format";
import type { RadarDoc, RadarState } from "../market/radarContract";
import { createRadarStore, parseRadar, RADAR_REFRESH_MS } from "../market/radarClient";
import { LIVE_SOURCES, MarketSourcesContext, type MarketSources } from "../market/sources";
import { segments } from "../market/Sparkline";

const S = "\u00a0", M = "\u2212";
const END = RADAR_DEMO.window.end_ms;
const MARKET = "/paper-live/market";
const show = (sources: MarketSources, path = MARKET) => {
  window.history.replaceState({}, "", path);
  return render(<MarketSourcesContext.Provider value={sources}><App /></MarketSourcesContext.Provider>);
};
const demo = () => demoSources("synthetic");
const card = (symbol: string) => screen.getByTestId(`radar-card-${symbol}`);
const order = () => screen.getAllByTestId(/^radar-card-/).map(e => e.dataset.testid!.replace("radar-card-", ""));
const selected = () => screen.getAllByRole("button", { pressed: true }).map(e => e.textContent).join("|");
const fetchMock = vi.fn(async () => new Response("{}", { status: 503 }));
beforeEach(() => { sessionStorage.clear(); fetchMock.mockClear(); vi.stubGlobal("fetch", fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Scanner Radar, démonstration", () => {
  it("reprend les cinq cartes de la référence, dans l'ordre, avec leurs valeurs", () => {
    show(demo());
    expect(order()).toEqual(["SOL_USDT", "BTC_USDT", "ETH_USDT", "DOGE_USDT", "SUI_USDT"]);
    for (const [symbol, ...texts] of [
      ["SOL_USDT", "142,60", "×4,8", `+2,10${S}%`, `3${S}gros achats`], ["BTC_USDT", `50${S}250,0`, "×3,2", `+0,04${S}%`, `60${S}% d’achats agressifs`],
      ["ETH_USDT", `2${S}840,50`, "×2,6", `${M}1,20${S}%`, `4${S}grosses ventes`], ["DOGE_USDT", "0,1452", "×1,7", `${M}0,48${S}%`, `68${S}% de ventes agressives`],
      ["SUI_USDT", "2,18", "—", "Flux interrompu · hors classement"],
    ]) for (const text of texts) expect(card(symbol).textContent).toContain(text);
    expect(screen.getByText("DÉMO")).toBeInTheDocument();
    expect(screen.getByText(/Données simulées · 14:30 UTC/)).toBeInTheDocument();
    expect(selected()).toContain("BTC/USDT");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("garde des fixtures cohérentes : variation = clôture / ouverture − 1", () => {
    for (const row of RADAR_DEMO.rows.filter(r => r.status === "RANKED")) {
      const first = row.closes[0]!, last = row.closes[14]!;
      expect(row.closes).toHaveLength(15);
      expect((last / first - 1) * 100).toBeCloseTo(row.change_pct!, 1);
      expect(Number(row.price!.value)).toBeCloseTo(last, 6);
    }
  });

  it("touche une carte pour la sélectionner, le chevron ou le bouton pour ouvrir son détail", async () => {
    show(demo());
    fireEvent.click(within(card("ETH_USDT")).getByRole("button"));
    expect(window.location.pathname + window.location.search).toBe(`${MARKET}?paire=ETH_USDT`);
    expect(selected()).toContain("ETH/USDT");
    fireEvent.click(screen.getByRole("button", { name: /Voir ETH en microstructure/ }));
    await waitFor(() => expect(window.location.pathname).toBe(`${MARKET}/microstructure/ETH_USDT`));
    act(() => window.history.back());
    await screen.findByTestId("scanner-radar");
    expect(selected()).toContain("ETH/USDT");
    fireEvent.click(screen.getByRole("link", { name: "Ouvrir SOL/USDT en microstructure" }));
    await waitFor(() => expect(window.location.pathname).toBe(`${MARKET}/microstructure/SOL_USDT`));
    act(() => window.history.back());
    await screen.findByTestId("scanner-radar");
    expect(selected()).toContain("SOL/USDT");
  });

  it("rend la position de défilement au retour", async () => {
    const scrollTo = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    show(demo());
    Object.defineProperty(window, "scrollY", { value: 240, configurable: true });
    fireEvent.scroll(window);
    fireEvent.click(screen.getByRole("link", { name: "Ouvrir DOGE/USDT en microstructure" }));
    await screen.findByTestId("microstructure");
    expect(scrollTo).toHaveBeenLastCalledWith(0, 0);
    act(() => window.history.back());
    await screen.findByTestId("scanner-radar");
    expect(scrollTo).toHaveBeenLastCalledWith(0, 240);
    Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
    scrollTo.mockRestore();
  });

  it("ne propose aucun bouton factice : durées et marché sans source sont désactivés avec leur motif", () => {
    show(demo());
    fireEvent.click(screen.getByRole("button", { name: "Durée de la fenêtre : 15 min" }));
    for (const name of [/^5 min/, /^1 h/]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
      expect(screen.getByRole("button", { name })).toHaveTextContent("Médiane non calculée");
    }
    fireEvent.click(screen.getByRole("button", { name: "Réglages du scanner" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Afficher les actifs hors classement" }));
    expect(order()).not.toContain("SUI_USDT");
    expect(screen.getByRole("link", { name: "Journal des événements" })).toHaveAttribute("href", "/paper-live/events");
  });

  it("ne remplace jamais une source absente par la démo", () => {
    show(demoSources("missing"));
    expect(screen.getByText("Source simulée indisponible")).toBeInTheDocument();
    expect(screen.queryAllByTestId(/^radar-card-/)).toHaveLength(0);
    expect(screen.queryByRole("button", { name: /en microstructure/ })).toBeNull();
  });
});

describe("Scanner Radar, source pilotée", () => {
  const sourced = (initial: RadarState) => {
    let push: (state: RadarState) => void = () => undefined;
    const sources: MarketSources = { ...demo(), demo: false, initialPair: null, useRadar: () => { const [state, set] = useState(initial); push = set; return state; } };
    return { sources, push: (state: RadarState) => act(() => push(state)) };
  };
  const reversed: RadarDoc = { ...RADAR_DEMO, rows: [...RADAR_DEMO.rows].reverse() };

  it("suit l'identité de la paire quand le classement change, avec ou sans choix explicite", () => {
    const { sources, push } = sourced({ kind: "loading" });
    show(sources);
    expect(screen.getByText("Lecture du classement…")).toBeInTheDocument();
    push({ kind: "ready", doc: RADAR_DEMO, asOf: END });
    expect(selected()).toContain("SOL/USDT");
    push({ kind: "ready", doc: reversed, asOf: END });
    expect(order()[0]).toBe("SUI_USDT");
    expect(selected()).toContain("SOL/USDT");
  });

  it("garde la dernière lecture avec le motif de coupure, date un prix ancien, puis récupère", () => {
    const { sources, push } = sourced({ kind: "ready", doc: RADAR_DEMO, asOf: END + 4 * 60_000, interrupted: "Lecture interrompue" });
    show(sources);
    expect(screen.getByText("Lecture interrompue")).toBeInTheDocument();
    expect(card("SOL_USDT")).toHaveTextContent("à 14:30");
    push({ kind: "ready", doc: RADAR_DEMO, asOf: END + 3 * 60_000 });
    expect(screen.queryByText("Lecture interrompue")).toBeNull();
    expect(card("SOL_USDT")).not.toHaveTextContent(/à \d\d:\d\d/);
  });

  it("affiche un tiret pour un prix ou une observation absents, jamais zéro", () => {
    const row = { ...RADAR_DEMO.rows[0], price: null, change_pct: null, observation: null, open: null, closes: Array(15).fill(null) };
    show(sourced({ kind: "ready", doc: { ...RADAR_DEMO, rows: [row] }, asOf: END }).sources);
    expect(card("SOL_USDT").textContent).toBe("SOL/USDTUSDT—×4,8———");
  });
});

/** Publication réelle simulée : `count` actifs classés, puis un actif sous le plancher. */
const served = (over: Record<string, unknown> = {}, count = 2) => {
  const base = RADAR_DEMO.rows[1];
  const rows = Array.from({ length: count }, (_, i) => ({ ...base, symbol: `A${i}_USDT`, base: `A${i}`, rank: i + 1, multiple: 9 - i / 10, price: { value: "1.50", observed_ms: END }, observation: { kind: "price_range", pct: 0.62 }, volume_usdt: "900000", median_usdt: "100000" }));
  const out = { ...base, symbol: "BAS_USDT", base: "BAS", rank: null, multiple: null, open: null, closes: [], observation: null, status: "EXCLUDED", reason: "BELOW_FLOOR" };
  return { ...RADAR_DEMO, generated_ms: END + 20_000, served_ms: END + 30_000, late: false,
    coverage: { contracts: count + 1, read: count + 1, ranked: count, unclassified: 0 }, rows: [...rows, out], ...over };
};
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("Scanner Radar, lecture réelle", () => {
  it("affiche le classement publié avec l'amplitude du prix, sans marque de démo", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply(served())));
    show(LIVE_SOURCES);
    await screen.findByTestId("radar-card-A0_USDT");
    expect(order()).toEqual(["A0_USDT", "A1_USDT", "BAS_USDT"]);
    expect(card("A0_USDT")).toHaveTextContent("×9,0");
    expect(card("A0_USDT").textContent).toContain(`Amplitude 0,62${S}%`);
    expect(card("BAS_USDT")).toHaveTextContent("Volume habituel trop faible · hors classement");
    expect(screen.getByText("2 actifs classés sur 3 contrats crypto en USDT")).toBeInTheDocument();
    const period = screen.getByText(/Quart d’heure observé/);
    expect(period).toHaveTextContent("Quart d’heure observé : 14:15–14:30 UTC");
    expect(period.compareDocumentPosition(card("A0_USDT")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); // au-dessus des cartes
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/DÉMO|simulées/)).toBeNull();
  });

  it("ouvre la suite du classement à la demande et la garde au retour", () => {
    const sources: MarketSources = { ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc: served({}, 30) as unknown as RadarDoc, asOf: END }) };
    show(sources);
    expect(order()).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Afficher la suite (11)" }));
    expect(order()).toHaveLength(31);
    expect(screen.queryByRole("button", { name: /Afficher la suite/ })).toBeNull();
    cleanup();
    show(sources);
    expect(order()).toHaveLength(31);
  });

  it("dit quand la lecture est partielle", () => {
    const doc = served({ coverage: { contracts: 541, read: 300, ranked: 2, unclassified: 0 } }) as unknown as RadarDoc;
    show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc, asOf: END }) });
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Classement partiel 300 contrats lus sur 541. Des actifs plus actifs peuvent manquer.");
    expect(alert.compareDocumentPosition(card("A0_USDT")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  // RADAR-01 : cartes contredites relevées dans les publications réelles du 24/12, formes réduites.
  it.each([[100, 100.4, 100.13, "up"], [100, 99.7, 99.84, "down"]])("trace la courbe depuis l'ouverture, comme la variation (%s → %s → %s)", (open, first, last, tone) => {
    const change = (last / open - 1) * 100;
    expect((last - first) * change).toBeLessThan(0); // sans l'ouverture, la courbe dirait l'inverse
    const row = { ...RADAR_DEMO.rows[0], change_pct: change, open, closes: [...Array(14).fill(first), last] };
    show({ ...demo(), useRadar: () => ({ kind: "ready", doc: { ...RADAR_DEMO, rows: [row] }, asOf: END }) });
    const spark = within(card("SOL_USDT")).getByRole("img", { name: "Ouverture puis clôtures à la minute" });
    expect(spark).toHaveAttribute("data-dir", tone);
    const points = segments([open, ...row.closes])[0];
    expect(points).toHaveLength(16);
    expect((points[0].y - points[15].y) * change).toBeGreaterThan(0); // y descend quand le prix monte
    expect(spark.querySelectorAll("path")[1].getAttribute("d")).toMatch(/^M1\.0 .*L83\.0 /);
  });

  it("n'admet que le contrat : ordre, observation qualifiée, motif et doublons", () => {
    const doc = served();
    expect(parseRadar(doc).rows).toHaveLength(3);
    const change = (i: number, over: object) => ({ ...doc, rows: doc.rows.map((r, j) => j === i ? { ...r, ...over } : r) });
    for (const bad of [null, {}, { ...doc, schema: "market-radar/1" }, { ...doc, rows: [] }, { ...doc, rows: [...doc.rows].reverse() }, { ...doc, served_ms: undefined },
      change(0, { observation: { kind: "large_trades", side: "buy", count: 3 } }), change(1, { symbol: "A0_USDT" }), change(0, { multiple: null }), change(0, { open: null }), change(0, { volume_usdt: 900_000 }),
      change(0, { price: { value: 1.5, observed_ms: END } }), change(2, { reason: null }), change(2, { multiple: 1 })]) expect(() => parseRadar(bad)).toThrow();
  });

  it("ignore une réponse plus ancienne que celle affichée, même arrivée après", async () => {
    const answers: ((r: Response) => void)[] = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(resolve => answers.push(resolve))));
    const store = createRadarStore();
    const generated = () => { const s = store.get(); return s.kind === "ready" ? s.doc.generated_ms - END : s.kind; };
    const [first, second, third] = [store.refresh(), store.refresh(), store.refresh()];
    answers[1](reply(served({ generated_ms: END + 60_000 }))); await second;
    expect(generated()).toBe(60_000);
    answers[0](reply({}, 503)); await first; // ancienne panne : ne coupe pas la lecture suivante
    expect(store.get()).not.toHaveProperty("interrupted");
    answers[2](reply(served({ generated_ms: END + 20_000 }))); await third;
    expect(generated()).toBe(60_000);
  });

  it("garde la dernière lecture pendant une panne, la retire après deux heures, puis reprend", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      const answer = vi.fn(async () => reply(served()));
      vi.stubGlobal("fetch", answer);
      const store = createRadarStore();
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "ready", asOf: END + 30_000 });
      answer.mockImplementation(async () => { throw new TypeError("réseau"); });
      vi.setSystemTime(Date.now() + 5 * 60_000);
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "ready", asOf: END + 330_000, interrupted: "Lecture interrompue · dernière à 14:30 UTC" });
      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "unavailable" });
      answer.mockImplementation(async () => reply(served({ late: true })));
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "ready", interrupted: "Classement arrêté à 14:30 UTC" });
      answer.mockImplementation(async () => reply({ error_code: "RADAR_TOO_OLD" }, 503));
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "unavailable", detail: expect.stringContaining("plus de deux heures") });
    } finally { vi.useRealTimers(); }
  });

  it("ne fait qu'une collecte pour tous les écrans et l'arrête avec le dernier", async () => {
    vi.useFakeTimers();
    try {
      const answer = vi.fn(async () => reply(served()));
      vi.stubGlobal("fetch", answer);
      const store = createRadarStore();
      const stops = [store.subscribe(() => undefined), store.subscribe(() => undefined)];
      expect(answer).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(RADAR_REFRESH_MS);
      expect(answer).toHaveBeenCalledTimes(2);
      stops.forEach(stop => stop());
      await vi.advanceTimersByTimeAsync(3 * RADAR_REFRESH_MS);
      expect(answer).toHaveBeenCalledTimes(2);
    } finally { vi.useRealTimers(); }
  });
});

describe("Microstructure, fondations", () => {
  it("reprend les blocs de la référence, chacun avec sa durée", () => {
    show(demo(), `${MARKET}/microstructure/BTC_USDT`);
    const text = screen.getByTestId("microstructure").textContent!;
    for (const expected of [`50${S}250,0`, `+1,24${S}%`, "Flux exécuté · 15 min", `10${S}M USDT`, `60${S}% achats`, `35${S}% ventes`, `5${S}% inconnu`, `+2,5${S}M USDT`,
      "Zones de fort volume · 1 h", `50${S}380 – 50${S}420`, `8,2${S}M USDT`, `2,4${S}M`, `1,2${S}M`, "Données simulées"]) expect(text).toContain(expected);
    expect(screen.getByRole("button", { name: "5 min" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Créer une alerte de prix" })).toBeDisabled();
    expect(screen.getByText("Indisponible : l’application est en lecture seule.")).toBeInTheDocument();
  });
  it("change d'intervalle et de paire dans l'adresse, sans inventer les blocs absents", async () => {
    show(demo(), `${MARKET}/microstructure/BTC_USDT`);
    fireEvent.click(screen.getByRole("button", { name: "1 h" }));
    expect(window.location.search).toBe("?intervalle=1h");
    fireEvent.click(screen.getByRole("button", { name: "Paire : BTC/USDT" }));
    fireEvent.click(screen.getByRole("button", { name: "SOL/USDT" }));
    await waitFor(() => expect(window.location.pathname + window.location.search).toBe(`${MARKET}/microstructure/SOL_USDT?intervalle=1h`));
    expect(screen.getAllByText(/^Indisponible · /)).toHaveLength(2);
  });
});

describe("Mise en forme et tracés", () => {
  it("garde les décimales natives et les signes lisibles", () => {
    expect([nativeDecimal("50250.0"), nativeDecimal("0.00001234"), nativeDecimal("1234567.5")]).toEqual([`50${S}250,0`, "0,00001234", `1${S}234${S}567,5`]);
    expect([signedPct(0), signedPct(-0.001), signedPct(-1.2)]).toEqual([`0,00${S}%`, `0,00${S}%`, `${M}1,20${S}%`]);
    expect([multiple(4.8), shortAmount(10e6), shortAmount(950), shortAmount(999_960), signedAmount(-2.5e6)]).toEqual(["×4,8", `10${S}M`, "950", `1${S}M`, `${M}2,5${S}M`]);
  });
  it("coupe la mini-courbe sur une minute absente et garde un vrai zéro", () => {
    expect(segments([1, 2, null, 3, 4]).map(s => s.length)).toEqual([2, 2]);
    expect(segments([null, null])).toEqual([]);
    expect(segments([0, 1])[0]).toHaveLength(2);
    // Une fenêtre presque plate n'est pas étirée jusqu'à paraître agitée.
    const flat = segments([100, 100.01])[0], moving = segments([100, 110])[0];
    expect(Math.abs(flat[0].y - flat[1].y)).toBeLessThan(2);
    expect(Math.abs(moving[0].y - moving[1].y)).toBeGreaterThan(15);
  });
  it("choisit des graduations rondes et des heures UTC", () => {
    expect([niceStep(357), niceStep(0.004), niceStep(0)]).toEqual([100, 0.001, NaN]);
    const t = Date.UTC(2026, 11, 24, 11, 25);
    const rows = Array.from({ length: 48 }, (_, i) => ({ open_ms: t + i * 300_000, open: 1, high: 1, low: 1, close: 1, amount_usdt: 0, closed: true }));
    expect(hourTicks(rows).map(x => x.label)).toEqual(["12:00", "13:00", "14:00", "15:00"]);
  });
});

describe("Isolation", () => {
  const root = join(process.cwd(), "src");
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap(e => e.isDirectory() ? files(join(dir, e.name)) : [join(dir, e.name)]);
  it("n'importe la démo que depuis l'entrée de démonstration", () => {
    const importers = files(root).filter(f => /\.tsx?$/.test(f) && !f.includes("/test/") && /marketDemo["']/.test(readFileSync(f, "utf8")));
    expect(importers.map(f => f.slice(root.length + 1))).toEqual(["demo/main.tsx"]);
  });
  it("garde toutes les règles de style sous le cadre du Marché", () => {
    const css = readFileSync(join(root, "market/market.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/@media[^{]*\{((?:[^{}]*\{[^{}]*\})*)\s*\}/g, "$1");
    const selectors = [...css.matchAll(/([^{}]+)\{[^{}]*\}/g)].map(m => m[1].trim()).filter(s => !s.startsWith("@font-face"));
    expect(selectors.length).toBeGreaterThan(80);
    // Hors du préfixe mk-, seule une règle conditionnée à la présence du cadre est admise.
    expect(selectors.flatMap(s => s.split(/,(?![^(]*\))/)).filter(s => !/^\.mk-/.test(s.trim()) && !s.includes(":has(.mk-frame)"))).toEqual([]);
  });
});
