// EX-MKT-04 : comportement du Scanner Radar et de Microstructure sur les fixtures de démonstration.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { demoSources, RADAR_DEMO } from "../demo/marketDemo";
import { AssetLogo, LOGOS } from "../market/AssetLogo";
import { hourTicks, niceStep } from "../market/CandleChart";
import { multiple, nativeDecimal, shortAmount, signedAmount, signedPct } from "../market/format";
import { priceFreshness, rankingFreshness } from "../market/Freshness";
import { LONG_PRESS_MS } from "../market/longPress";
import { VENUES, type RadarDoc, type RadarState } from "../market/radarContract";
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
    expect(order()[0]).toBe("DOGE_USDT");
    expect(selected()).toContain("SOL/USDT");
  });

  it("garde la dernière lecture avec le motif de coupure, date un prix ancien, puis récupère", () => {
    const { sources, push } = sourced({ kind: "ready", doc: RADAR_DEMO, asOf: END + 4 * 60_000, interrupted: "dernière à 14:30" });
    show(sources);
    expect(screen.getByText("Lecture interrompue")).toBeInTheDocument();
    expect(screen.getByText("dernière à 14:30")).toBeInTheDocument();
    expect(card("SOL_USDT")).toHaveTextContent("à 14:30");
    push({ kind: "ready", doc: RADAR_DEMO, asOf: END + 3 * 60_000 });
    expect(screen.queryByText("Lecture interrompue")).toBeNull();
    expect(card("SOL_USDT")).not.toHaveTextContent(/à \d\d:\d\d/);
  });

  it("affiche un tiret pour un prix ou une observation absents, jamais zéro", () => {
    const row = { ...RADAR_DEMO.rows[0], positions: "SOL_USDT", price: null, change_pct: null, observation: null, open: null, closes: Array(15).fill(null) };
    show(sourced({ kind: "ready", doc: { ...RADAR_DEMO, rows: [row] }, asOf: END }).sources);
    expect(card("SOL_USDT").textContent).toBe("SOL/USDTUSDT—×4,8———");
  });
});

/** Publication réelle simulée : `count` actifs classés, puis un actif sous le plancher. */
const served = (over: Record<string, unknown> = {}, count = 2) => {
  const base = RADAR_DEMO.rows[1];
  const rows = Array.from({ length: count }, (_, i) => ({ ...base, symbol: `A${i}_USDT`, base: `A${i}`, rank: i + 1, multiple: 9 - i / 10, price: { value: "1.50", observed_ms: END }, observation: { kind: "price_range", pct: 0.62 }, volume_usdt: "900000", usual_usdt: "100000", median_7d_usdt: "120000", positions: `A${i}_USDT`,
    lead: { venue: "OKX", contract: `A${i}-USDT-SWAP`, per: 1 }, venues: [share("OKX", 59.4, i + 1), share("MEXC", 40.2, i ? null : 1), share("HTX", 0.4, null)] }));
  const out = { ...base, symbol: "BAS_USDT", base: "BAS", rank: null, multiple: null, open: null, closes: [], observation: null, status: "EXCLUDED", reason: "BELOW_FLOOR" };
  return { ...RADAR_DEMO, generated_ms: END + 20_000, served_ms: END + 30_000, late: false,
    coverage: { contracts: count + 1, read: count + 1, ranked: count, unclassified: 0 }, rows: [...rows, out],
    venues: VENUES.map(venue => ({ venue, listed: true, contracts: 5, read: 5, ranked: 0, unclassified: 0 })), ...over };
};
const share = (venue: string, share_pct: number, rank: number | null) =>
  ({ venue, contract: "A", rank, multiple: rank && 3 + rank, volume_usdt: String(share_pct * 9000), usual_usdt: "50000", median_7d_usdt: "50000", share_pct });
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("Scanner Radar, lecture réelle", () => {
  it("affiche le classement publié avec l'amplitude du prix, sans marque de démo", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply(served())));
    show(LIVE_SOURCES);
    await screen.findByTestId("radar-card-A0_USDT");
    expect(order()).toEqual(["A0_USDT", "A1_USDT"]);
    expect(card("A0_USDT")).toHaveTextContent("×9,0");
    expect(card("A0_USDT").textContent).toContain(`Amplitude 0,62${S}%`);
    expect(screen.getByRole("button", { name: "Hors classement (1)" })).toHaveAttribute("aria-expanded", "false");
    expect(card("A0_USDT")).toHaveTextContent(`Volume 15 min 900${S}k${S}USDT`.replaceAll(S, " "));
    const period = screen.getByText("14:15–14:30 UTC");
    expect(period.parentElement!.textContent).toBe(`2${S}classés · 3${S}lusClassement complet14:15–14:30 UTCpublié à 14:30Prix à jour2/2 récents`);
    expect(period.compareDocumentPosition(card("A0_USDT")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); // au-dessus des cartes
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/DÉMO|simulées/)).toBeNull();
  });

  it("ouvre la suite du classement à la demande et la garde au retour", () => {
    const sources: MarketSources = { ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc: served({}, 30) as unknown as RadarDoc, asOf: END }) };
    show(sources);
    expect(order()).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Afficher la suite des classés (10)" }));
    expect(order()).toHaveLength(30);
    expect(screen.queryByRole("button", { name: /Afficher la suite/ })).toBeNull();
    cleanup();
    show(sources);
    expect(order()).toHaveLength(30);
  });

  const live = (over = {}) => show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc: served(over) as unknown as RadarDoc, asOf: END }) });
  const venue = (name: string) => {
    fireEvent.click(screen.getByRole("button", { name: /^Marché observé/ }));
    fireEvent.click(within(screen.getByRole("list", { name: "Marché observé" })).getByRole("button", { name }));
  };

  it("dit où chaque crypto s'échange, et classe un seul exchange avec ses rangs publiés", () => {
    live();
    const where = (symbol: string) => card(symbol).querySelector(".mk-where")!;
    expect(where("A0_USDT").textContent).toBe(`Surtout OKX 59${S}% · 3 exchanges`);
    expect(where("A0_USDT")).toHaveAttribute("title", `OKX 59${S}%, MEXC 40${S}%, HTX moins de 1${S}%`);
    venue("MEXC");
    expect(window.location.search).toBe("?exchange=MEXC");
    expect(order()).toEqual(["A0_USDT"]); // A1 : volume habituel trop faible sur MEXC seul
    expect(card("A0_USDT")).toHaveTextContent("×4,0");
    expect(document.querySelector(".mk-fresh p")!.textContent).toBe(`0${S}classé · 3${S}lus`); // compte publié pour MEXC
    expect(where("A0_USDT").textContent).toBe(`40${S}% du volume des 3 exchanges · prix OKX`);
    expect(screen.queryByRole("button", { name: /Hors classement/ })).toBeNull();
    venue("Gate");
    expect(screen.getByText("Aucun actif classé sur Gate.")).toBeInTheDocument();
    venue("Tous les exchanges");
    expect(window.location.search).toBe("");
    expect(order()).toEqual(["A0_USDT", "A1_USDT"]);
  });

  it("ne montre un logo que si le contrat MEXC vérifié est compté", () => {
    const doc = served() as unknown as RadarDoc;
    Object.assign(doc.rows[0], { symbol: "BTC_USDT", base: "BTC", positions: "BTC_USDT" });
    Object.assign(doc.rows[1], { symbol: "ETH_USDT", base: "ETH", positions: null });
    show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc, asOf: END }) });
    expect(card("BTC_USDT").querySelector("img.mk-logo")).not.toBeNull();
    expect(card("ETH_USDT").querySelector("img.mk-logo")).toBeNull();
  });

  it("range un exchange par le rang publié, pas par le rang de l'ensemble", () => {
    const doc = served({}, 3) as unknown as RadarDoc;
    doc.rows.slice(0, 3).forEach((row, i) => { row.venues[1] = { ...row.venues[1], rank: 3 - i, multiple: 1 + i }; });
    show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc, asOf: END }) }, `${MARKET}?exchange=MEXC`);
    expect(order()).toEqual(["A2_USDT", "A1_USDT", "A0_USDT"]);
  });

  it("nomme les exchanges absents et ceux qui manquent à cette lecture", () => {
    const states = served().venues.map(item => item.venue === "KUCOIN" ? { ...item, listed: false, read: 0, contracts: 0 } : item.venue === "GATE" ? { ...item, read: 3 } : item);
    live({ venues: states });
    expect(screen.getByRole("alert")).toHaveTextContent("Classement partiel Gate 3 contrats sur 5, KuCoin non lu.");
    expect(screen.getByText("Classement partiel", { selector: ".mk-fresh-state" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Marché observé/ }));
    for (const name of [/^Binance/, /^Bybit/]) expect(screen.getByRole("button", { name })).toBeDisabled();
  });

  it("dit quand la lecture est partielle", () => {
    const doc = served({ coverage: { contracts: 541, read: 300, ranked: 2, unclassified: 0 } }) as unknown as RadarDoc;
    show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc, asOf: END }) });
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Classement partiel 300 cryptos lues sur 541. Des actifs plus actifs peuvent manquer.");
    expect(document.querySelector(".mk-fresh p")!.textContent).toBe(`2${S}classés · 300${S}lus`);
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
    for (const bad of [null, {}, { ...doc, schema: "market-radar/3" }, { ...doc, venues: doc.venues.slice(1) }, { ...doc, same_hour_windows: undefined }, { ...doc, rows: [] }, { ...doc, rows: [...doc.rows].reverse() }, { ...doc, served_ms: undefined },
      change(0, { observation: { kind: "large_trades", side: "buy", count: 3 } }), change(1, { symbol: "A0_USDT" }), change(0, { multiple: null }), change(0, { open: null }), change(0, { volume_usdt: 900_000 }), change(0, { median_7d_usdt: null }),
      change(0, { price: { value: 1.5, observed_ms: END } }), change(2, { reason: null }), change(2, { multiple: 1 }), change(0, { lead: null }), change(0, { venues: [] }), change(0, { venues: [share("BINANCE", 100, 1)] })]) expect(() => parseRadar(bad)).toThrow();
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
      expect(store.get()).toMatchObject({ kind: "ready", asOf: END + 330_000, interrupted: "dernière à 14:30" });
      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "unavailable" });
      answer.mockImplementation(async () => reply(served({ late: true })));
      await store.refresh();
      expect(store.get()).toMatchObject({ kind: "ready", late: true });
      expect(store.get()).not.toHaveProperty("interrupted");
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

describe("Scanner Radar, améliorations validées le 24/12", () => {
  const live = (doc: unknown, over: object = {}) => show({ ...demo(), demo: false, useRadar: () => ({ kind: "ready", doc: doc as RadarDoc, asOf: END, ...over }) });

  it("montre le volume abrégé, sa valeur exacte à l'appui long, et un vrai zéro", () => {
    const doc = served();
    live({ ...doc, rows: doc.rows.map((r, i) => ({ ...r, volume_usdt: ["433512.1870", "0", null][i] })) });
    const line = (symbol: string) => card(symbol).querySelector(".mk-volume")!;
    const volume = (symbol = "A0_USDT") => line(symbol).querySelector("b")!.textContent;
    expect(line("A0_USDT").querySelector(".mk-sr")!.textContent).toBe(`433${S}512,1870${S}USDT`);
    expect(volume()).toBe(`434${S}k${S}USDT`);
    vi.useFakeTimers();
    try {
      const button = card("A1_USDT").querySelector<HTMLElement>(".mk-card-main")!, first = card("A0_USDT").querySelector<HTMLElement>(".mk-card-main")!;
      const hold = (target: HTMLElement, ms: number) => { fireEvent.pointerDown(target, { button: 0 }); act(() => { vi.advanceTimersByTime(ms); }); fireEvent.pointerUp(target); fireEvent.click(target); };
      hold(first, LONG_PRESS_MS);
      expect(volume()).toBe(`433${S}512,1870${S}USDT`);
      expect(window.location.search).toBe(""); // l'appui long ne sélectionne pas
      fireEvent.pointerDown(first, { button: 0 }); fireEvent.pointerCancel(first); act(() => { vi.advanceTimersByTime(LONG_PRESS_MS); }); // défilement
      expect(volume()).toBe(`433${S}512,1870${S}USDT`);
      hold(button, LONG_PRESS_MS - 1);
      expect(window.location.search).toBe("?paire=A1_USDT");
    } finally { vi.useRealTimers(); }
    expect(volume("A1_USDT")).toBe(`0${S}USDT`);
  });

  const base = (over: object = {}) => ({ kind: "ready" as const, doc: served({}, 59) as unknown as RadarDoc, late: false, asOf: END, ...over });
  /** Âge en ms du prix de chaque actif classé ; `null` = prix absent. L'actif hors classement garde un prix récent. */
  const aged = (ages: (number | null)[], asOf = END) => {
    const doc = served({}, ages.length) as unknown as RadarDoc;
    return base({ asOf, doc: { ...doc, rows: doc.rows.map((r, i) => ({ ...r, price: i < ages.length && ages[i] === null ? null : { value: "1", observed_ms: asOf - (ages[i] ?? 0) } })) } });
  };

  it("ne dit les prix à jour que si tous les actifs classés ont un prix récent (RADAR-02)", () => {
    const n = (count: number, age: number | null) => Array<number | null>(count).fill(age);
    for (const [ages, label, tone, recent, old, missing] of [
      [n(59, 180_000), "Prix à jour", "ok", 59, 0, 0],
      [[...n(58, 0), 180_001], `1${S}prix ancien ou absent`, "warn", 58, 1, 0],
      [[...n(52, 0), ...n(4, 600_000), ...n(3, null)], `7${S}prix anciens ou absents`, "warn", 52, 4, 3],
      [n(59, 600_000), "Aucun prix récent", "bad", 0, 59, 0], // le cas reproduit : un prix récent hors classement
      [n(59, null), "Aucun prix récent", "bad", 0, 0, 59],
      [[], "Aucun actif classé", "none", 0, 0, 0],
    ] as const) expect(priceFreshness(aged([...ages]))).toEqual({ label, tone, recent, old, missing });
  });

  it("dit l'état du classement à part, du plus grave au plus léger", () => {
    const partial = served({ coverage: { contracts: 60, read: 40, ranked: 59, unclassified: 0 } }, 59) as unknown as RadarDoc;
    const label = (over: object) => rankingFreshness(base(over)).label;
    expect(rankingFreshness(base())).toEqual({ label: "Classement complet", detail: "publié à 14:30", tone: "ok" });
    expect(label({ doc: partial })).toBe("Classement partiel");
    expect(label({ doc: partial, late: true })).toBe("Classement en retard");
    expect(rankingFreshness(base({ doc: partial, late: true, interrupted: "dernière à 14:30" }))).toEqual({ label: "Lecture interrompue", detail: "dernière à 14:30", tone: "bad" });
  });

  it("montre les deux états et les trois nombres au-dessus des cartes", () => {
    const { doc } = aged([...Array(52).fill(0), ...Array(4).fill(600_000), null, null, null]);
    live(doc);
    expect([...document.querySelectorAll(".mk-fresh p")].map(p => p.textContent)).toEqual([`59${S}classés · 60${S}lus`, "Classement complet", "14:15–14:30 UTC",
      "publié à 14:30", `7${S}prix anciens ou absents`, "52/59 récents", `4${S}anciens (plus de 3 min) · 3${S}absents`]);
    cleanup();
    live(served({ coverage: { contracts: 1, read: 1, ranked: 0, unclassified: 0 } }, 0));
    expect(screen.getByText("Aucun actif classé")).toHaveAttribute("data-tone", "none");
    expect(screen.queryByText(/récents/)).toBeNull();
    expect(screen.getByRole("button", { name: "Hors classement (1)" })).toBeInTheDocument();
  });

  it("laisse les prix vieillir pendant une coupure du réseau", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      const answer = vi.fn(async () => reply(served()));
      vi.stubGlobal("fetch", answer);
      const store = createRadarStore();
      const seen = () => { const s = store.get(); if (s.kind !== "ready") throw new Error(s.kind); return [rankingFreshness(s).label, priceFreshness(s).label]; };
      await store.refresh();
      expect(seen()).toEqual(["Classement complet", "Prix à jour"]);
      answer.mockImplementation(async () => { throw new TypeError("réseau"); });
      vi.setSystemTime(Date.now() + 150_000); // 30 s à la lecture + 150 s : 180 000 ms
      await store.refresh();
      expect(seen()).toEqual(["Lecture interrompue", "Prix à jour"]);
      vi.setSystemTime(Date.now() + 1);
      await store.refresh();
      expect(seen()).toEqual(["Lecture interrompue", "Aucun prix récent"]);
    } finally { vi.useRealTimers(); }
  });

  it("replie les actifs hors classement, les compte par motif, les filtre et les cherche", () => {
    const doc = served(), out = doc.rows[2];
    const reasons = [...Array(23).fill("BELOW_FLOOR"), "HISTORY_SHORT", "HISTORY_SHORT", "MOTIF_NOUVEAU"];
    const rows = [...doc.rows.slice(0, 2), ...reasons.map((reason, i) => ({ ...out, symbol: `X${i}_USDT`, base: `X${i}`, reason }))];
    live({ ...doc, rows });
    expect(screen.queryByRole("searchbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Hors classement (26)" }));
    const buttons = within(screen.getByRole("group", { name: "Motifs d’exclusion" })).getAllByRole("button");
    expect(buttons.map(b => b.textContent)).toEqual(["Volume habituel trop faible23", "Historique incomplet2", "Donnée indisponible1"]);
    expect(buttons.reduce((sum, b) => sum + Number(b.querySelector("b")!.textContent), 0)).toBe(26);
    const listed = () => within(screen.getByRole("list", { name: "Actifs hors classement" })).getAllByRole("listitem").map(a => a.textContent);
    expect(listed()).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Afficher la suite (6)" }));
    expect(listed()).toHaveLength(26);
    fireEvent.click(buttons[1]);
    expect(listed()).toEqual(["X23/USDTHistorique incomplet", "X24/USDTHistorique incomplet"]);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: " x24" } });
    expect(listed()).toEqual(["X24/USDTHistorique incomplet"]);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "A0" } }); // classé : jamais dans cette section
    expect(screen.getByText("Aucun actif hors classement ne correspond.")).toBeInTheDocument();
    cleanup();
    live({ ...doc, rows });
    expect(screen.getByRole("searchbox")).toHaveValue(""); // ouverte au retour, sans filtre caché
  });

  it("sert un logo local relu, sinon la pastille ; un fichier illisible retombe sur la pastille", () => {
    const files = readdirSync(join(process.cwd(), "src/market/assets/logos"));
    expect([...LOGOS.keys()].sort()).toEqual(files.map(f => f.slice(0, -4)).sort());
    for (const f of files) {
      const svg = readFileSync(join(process.cwd(), "src/market/assets/logos", f), "utf8");
      expect(svg, f).toMatch(/^<svg [^>]*viewBox=/);
      expect(svg, f).not.toMatch(/<script|<image|<foreignObject|\son\w+=|href="(?!#)|url\((?!#)/i);
    }
    // Homonymes : le logo disponible est celui d'un autre projet.
    for (const base of ["LIT", "EDEN", "CAT", "PI", "MOVE", "LAYER", "FRAX"]) expect(LOGOS.has(base)).toBe(false);
    // Traçabilité : une ligne par fichier, avec sa ressource exacte et la preuve qui la relie au contrat.
    const trace = JSON.parse(readFileSync(join(process.cwd(), "src/market/assets/logos.json"), "utf8")) as Record<string, Record<string, string | boolean | null>>;
    expect(Object.keys(trace).sort()).toEqual([...LOGOS.keys()].sort());
    for (const [base, line] of Object.entries(trace)) {
      expect(line.contrat).toBe(`${base}_USDT`);
      expect(line.sha256, base).toBe(createHash("sha256").update(readFileSync(join(process.cwd(), "src/market/assets/logos", `${base}.svg`))).digest("hex"));
      if (base !== "ETH") expect(line.ressource, base).toMatch(line.origine === "réseau" ? /^networks\/background\// : /^tokens\/background\//);
      expect(line.methode === "adresse" ? line.reseau_adresse && line.adresse : line.methode === "prix du projet" ? line.coingecko : line.methode === "nom" && line.projet_mexc, base).toBeTruthy();
    }
    expect([trace.CTR, trace.KAT].map(t => [t.nom_ressource, t.origine])).toEqual([["Citrea", "réseau"], ["Katana", "réseau"]]);
    const { container, rerender } = render(<AssetLogo base="AVAX" />);
    expect(container.querySelector("img")).toHaveAttribute("loading", "lazy");
    fireEvent.error(container.querySelector("img")!);
    expect(container).toHaveTextContent("AVA");
    rerender(<AssetLogo base="LIT" />);
    expect(container.querySelector("img")).toBeNull();
    expect(container).toHaveTextContent("LIT");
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
    expect(screen.getAllByText(/^Indisponible · /)).toHaveLength(3); // flux, zones, positions ouvertes
  });
});

describe("Mise en forme et tracés", () => {
  it("garde les décimales natives et les signes lisibles", () => {
    expect([nativeDecimal("50250.0"), nativeDecimal("0.00001234"), nativeDecimal("1234567.5")]).toEqual([`50${S}250,0`, "0,00001234", `1${S}234${S}567,5`]);
    expect([signedPct(0), signedPct(-0.001), signedPct(-1.2)]).toEqual([`0,00${S}%`, `0,00${S}%`, `${M}1,20${S}%`]);
    expect([multiple(4.8), shortAmount(10e6), shortAmount(950), shortAmount(999_960), signedAmount(-2.5e6)]).toEqual(["×4,8", `10${S}M`, "950", `1${S}M`, `${M}2,5${S}M`]);
    // Bornes : jamais « 1 000 k », et un vrai zéro reste un zéro.
    expect([0, 999, 1000, 99_960, 999_499, 999_500, 999_950, 1e6].map(shortAmount)).toEqual(["0", "999", `1${S}k`, `100${S}k`, `999${S}k`, `1${S}M`, `1${S}M`, `1${S}M`]);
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
    const selectors = [...css.matchAll(/([^{}]+)\{[^{}]*\}/g)].map(m => m[1].trim());
    expect(selectors.length).toBeGreaterThan(80);
    // Hors du préfixe mk-, seule une règle conditionnée à la présence du cadre est admise.
    expect(selectors.flatMap(s => s.split(/,(?![^(]*\))/)).filter(s => !/^\.mk-/.test(s.trim()) && !s.includes(":has(.mk-frame)") && !/^:root\[data-theme="dark"\] \.mk-/.test(s.trim()))).toEqual([]);
  });
  it("n'a aucune couleur propre : le Marché suit le thème de l'engrenage", () => {
    const sources = files(join(root, "market")).filter(f => /\.(css|tsx?)$/.test(f)).map(f => readFileSync(f, "utf8").replace(/\/\*[\s\S]*?\*\//g, "")
      // Exceptions voulues : la palette inverse des graphiques (Mathieu, 2026-12-25) et l'échelle de densité.
      .replace(/^[^\n{]*(?:\.mk-invert|\.mk-scale i) \{[^}]*\}/gm, "")).join("\n");
    expect(sources.match(/#[0-9a-f]{3,8}\b/gi) ?? []).toEqual([]);
    expect(sources).not.toMatch(/color-scheme|@font-face/);
    show(demo());
    expect(screen.getByRole("navigation", { name: "Modules de la machine" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Paramètres de l’application" }));
    for (const [name, theme] of [["Clair", "light"], ["Sombre", "dark"]]) {
      fireEvent.click(screen.getByRole("radio", { name }));
      expect(document.documentElement.dataset.theme).toBe(theme);
    }
    expect(screen.getByTestId("scanner-radar")).toBeInTheDocument();
    localStorage.clear(); delete document.documentElement.dataset.theme; document.documentElement.style.colorScheme = "";
  });
});
