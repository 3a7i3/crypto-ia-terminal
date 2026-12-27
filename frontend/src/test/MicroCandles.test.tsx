// EX-MKT-04, PR D : bougies réelles de Microstructure, du contrat de l'API au geste.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { candlesFreshness, CANDLES_REFRESH_MS, createCandlesStore, parseCandles } from "../market/candlesClient";
import { hourTicks } from "../market/CandleChart";
import { pan, resolve, reveal, zoom, type View } from "../market/chartView";

const S = "\u00a0", STEP = 300_000, END = 1_798_105_200_000, READ = END + 90_000;
const PATH = "/paper-live/market/microstructure/BTC_USDT";
type Row = [number, string, string, string, string, string, boolean];
const row = (i: number): Row => [END - (199 - i) * STEP, `${100 + i}.10`, `${101 + i}.50`, `${99 + i}.00`, `${101 + i}.00`, `${1000 + i}.12345`, i < 199];
const body = (over: object = {}) => ({
  schema: "market-candles/2", venue: "OKX", product: "PERP", symbol: "BTC_USDT", interval: "5m", step_ms: STEP, read_ms: READ, served_ms: READ + 1000,
  late: false, price_minute_ms: END + 60_000, price_until_ms: READ, price_late: false, price: "300.00", change_24h_pct: 2.5, rows: Array.from({ length: 200 }, (_, i) => row(i)), ...over,
});
/** Dernière minute publiée : 09:39, finie 90 s avant la lecture. */
const oldPrice = () => ({ price_minute_ms: END - 60_000, price_until_ms: END });
const answer = (json: unknown, status = 200) => new Response(JSON.stringify(json), { status });

describe("Fenêtre du graphique", () => {
  const extent = { first: 1000, end: 1200 }, start: View = { count: 60, end: null };
  it("suit la dernière bougie, puis garde sa place quand de nouvelles arrivent", () => {
    expect(resolve(start, extent)).toEqual({ start: 1140, end: 1200, count: 60 });
    expect(resolve(start, { first: 1001, end: 1201 }).end).toBe(1201);
    const back = pan(start, -20, extent);
    expect(back).toEqual({ count: 60, end: 1180 });
    expect(resolve(back, { first: 1005, end: 1205 })).toEqual({ start: 1120, end: 1180, count: 60 });
  });
  it("s'arrête aux deux bouts et reprend le suivi à droite", () => {
    expect(resolve(pan(start, -500, extent), extent).start).toBe(1000);
    expect(pan(pan(start, -20, extent), 20, extent).end).toBeNull();
  });
  it("zoome autour du doigt, entre 15 et 240 bougies", () => {
    const middle: View = { count: 60, end: 1150 };
    expect(resolve(zoom(middle, 0.5, 0.5, extent), extent)).toEqual({ start: 1105, end: 1135, count: 30 });
    expect(zoom(middle, 0.01, 0.5, extent).count).toBe(15);
    expect(zoom(start, 100, 1, extent).count).toBe(200);
    expect(zoom(start, 100, 1, { first: 0, end: 500 }).count).toBe(240);
    expect(resolve(start, { first: 0, end: 4 })).toEqual({ start: 0, end: 4, count: 4 });
  });
  it("se déplace juste assez pour montrer une bougie", () => {
    expect(resolve(reveal(start, 1139, extent), extent).start).toBe(1139);
    expect(reveal(start, 1150, extent)).toBe(start);
    expect(resolve(reveal({ count: 60, end: 1100 }, 1100, extent), extent).end).toBe(1101);
  });
});

describe("Contrat des bougies", () => {
  const parse = (over: object = {}) => parseCandles(body(over), "BTC_USDT", "5m");
  it("garde les textes publiés et ne donne aucune couleur d'agresseur", () => {
    const { doc } = parse();
    const candles = doc.candles.ok ? doc.candles.value : null;
    expect(candles!.rows[0].text).toEqual({ open: "100.10", high: "101.50", low: "99.00", close: "101.00", amount: "1000.12345" });
    expect([candles!.aggressorColours, candles!.step_ms, doc.price!.value]).toEqual([false, STEP, "300.00"]);
    for (const block of [doc.flow, doc.zones, doc.largeTrades]) expect(block).toEqual({ ok: false, reason: "les transactions ne sont pas encore collectées" });
  });
  it("une variation absente reste absente, une série vide n'est pas un zéro", () => {
    expect(parse({ change_24h_pct: null }).doc.change_24h_pct.ok).toBe(false);
    expect(parse({ rows: [] }).doc.candles.ok).toBe(false);
  });
  it.each<[string, object]>([
    ["schéma", { schema: "market-candles/1" }], ["exchange inconnu", { venue: "BINANCE" }], ["autre actif", { symbol: "ETH_USDT" }], ["autre unité", { interval: "1m" }], ["pas", { step_ms: 60_000 }],
    ["prix en nombre", { price: 300 }], ["retard absent", { late: undefined }], ["retard du prix absent", { price_late: undefined }], ["minute du prix absente", { price_minute_ms: undefined }],
    ["prix plus récent que la lecture", { price_until_ms: READ + 1 }], ["prix à l'heure de lecture d'une minute finie", { price_minute_ms: END }], ["ordre", { rows: [row(5), row(4)] }], ["doublon", { rows: [row(5), row(5)] }],
    ["heure décalée", { rows: [[END + 1, ...row(5).slice(1)]] }], ["valeur en nombre", { rows: [[END, 1, "2", "1", "2", "3", true]] }],
    ["plus haut trop bas", { rows: [[END, "10", "9", "8", "9", "3", true]] }], ["prix nul", { rows: [[END, "0", "9", "0", "9", "3", true]] }],
  ])("refuse : %s", (_, over) => { expect(() => parse(over)).toThrow("CONTRACT"); });
});

const fetchMock = vi.fn<(url: string) => Promise<Response>>();
beforeEach(() => {
  sessionStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  // jsdom n'a pas de PointerEvent complet.
  vi.stubGlobal("PointerEvent", class extends MouseEvent {
    pointerId: number; pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) { super(type, init); this.pointerId = init.pointerId ?? 1; this.pointerType = init.pointerType ?? "touch"; }
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("Lecture répétée", () => {
  const kinds = (store: ReturnType<typeof createCandlesStore>) => { const s = store.get(); return s.kind === "ready" ? s.freshness : s; };
  it("coupure : garde les bougies avec leur heure, les fait vieillir, puis les retire après deux heures", async () => {
    vi.useFakeTimers({ now: 0 });
    const price = { price_minute_ms: END + 60_000, price_late: false };
    fetchMock.mockResolvedValueOnce(answer(body()));
    const store = createCandlesStore("BTC_USDT", "5m");
    await store.refresh();
    expect(kinds(store)).toEqual({ read_ms: READ, late: false, interrupted: false, ...price });
    fetchMock.mockRejectedValue(new TypeError("réseau"));
    vi.setSystemTime(179_000); await store.refresh();
    expect(kinds(store)).toEqual({ read_ms: READ, late: false, interrupted: true, ...price });
    vi.setSystemTime(179_001); await store.refresh();
    expect(kinds(store)).toEqual({ read_ms: READ, late: true, interrupted: true, ...price, price_late: true });
    vi.setSystemTime(7_199_001); await store.refresh();
    expect(store.get().kind).toBe("unavailable");
  });
  it("coupure : le prix vieillit depuis la fin de sa minute, avant la lecture", async () => {
    vi.useFakeTimers({ now: 0 });
    fetchMock.mockResolvedValueOnce(answer(body(oldPrice()))).mockRejectedValue(new TypeError("réseau"));
    const store = createCandlesStore("BTC_USDT", "5m");
    await store.refresh();
    for (const [at, late] of [[88_999, false], [89_000, false], [89_001, true]] as const) {
      vi.setSystemTime(at); await store.refresh();
      expect(kinds(store)).toEqual({ read_ms: READ, late: false, interrupted: true, price_minute_ms: END - 60_000, price_late: late });
    }
  });
  it("ignore une publication plus ancienne que celle affichée", async () => {
    fetchMock.mockResolvedValueOnce(answer(body())).mockResolvedValueOnce(answer(body({ read_ms: READ - 60_000, price_until_ms: READ - 60_000, price_minute_ms: END, price: "1.00" })));
    const store = createCandlesStore("BTC_USDT", "5m");
    await store.refresh(); await store.refresh();
    const state = store.get();
    expect(state.kind === "ready" && state.doc.price!.value).toBe("300.00");
  });
  it.each([["CANDLES_MISSING", /Seuls les actifs du classement/], ["CANDLES_NOT_CONFIGURED", /pas encore installée/], ["AUTRE", /La lecture a échoué/]])("explique %s", async (code, text) => {
    fetchMock.mockResolvedValueOnce(answer({ error_code: code }, 503));
    const store = createCandlesStore("BTC_USDT", "5m");
    await store.refresh();
    const state = store.get();
    expect(state.kind === "unavailable" && state.detail).toMatch(text);
  });
  it("écrit l'état en toutes lettres", () => {
    const at = { read_ms: READ, late: false, interrupted: false, price_minute_ms: END - 60_000, price_late: false };
    expect(candlesFreshness({ ...at, price_late: true })).toEqual({ text: "Lues à 09:41 UTC · prix de 09:39", warn: true });
    expect(candlesFreshness(at)).toEqual({ text: "Lues à 09:41 UTC", warn: false });
    expect(candlesFreshness({ ...at, late: true })).toEqual({ text: "En retard · lues à 09:41 UTC", warn: true });
    expect(candlesFreshness({ ...at, late: true, interrupted: true }).text).toBe("Lecture interrompue · bougies de 09:41 UTC");
  });
});

describe("Écran Microstructure réel", () => {
  let served: (url: string) => Response;
  const open = async (path = `${PATH}?intervalle=5m`) => {
    fetchMock.mockImplementation(async url => String(url).includes("/market/candles") ? served(String(url)) : answer({}, 503));
    window.history.replaceState({}, "", path);
    render(<App />);
    await screen.findByTestId("bougie-lue");
  };
  const chart = () => screen.getByRole("group", { name: /^Graphique/ });
  const bars = () => chart().querySelectorAll("title").length;
  const readout = () => screen.getByTestId("bougie-lue").textContent!;
  const touch = (type: "pointerDown" | "pointerMove" | "pointerUp" | "pointerCancel", x: number, id = 1) => fireEvent[type](chart(), { pointerId: id, clientX: x, pointerType: "touch" });
  /** Même géométrie que le composant : largeur 366, marge des prix 45 ou plus. */
  const first = () => /\d\d-\d\d \d\d:\d\d/.exec(chart().querySelector("title")!.textContent!)![0];
  beforeEach(() => { served = () => answer(body()); });

  it("montre 60 bougies, la dernière lue en entier, et l'heure de lecture", async () => {
    await open();
    expect(bars()).toBe(60);
    expect(readout()).toContain("24/12 09:40 UTC");
    expect(readout()).toContain("en cours");
    expect(readout()).toContain(`Volume 1${S}199,12345 USDT`.replace("Volume ", ""));
    expect(readout()).toContain("300,50");
    const text = screen.getByTestId("microstructure").textContent!;
    for (const part of ["300,00", `+2,50${S}%`, "Lues à 09:41 UTC", "Bougie en hausse"]) expect(text).toContain(part);
    expect(text).not.toMatch(/Achats agressifs|Données simulées/);
    expect(within(screen.getByRole("heading", { name: "Flux, zones et transactions" }).closest("section")!).getByText(/Indisponible · /)).toBeInTheDocument();
  });

  it("toucher lit une bougie, toucher encore la quitte, glisser remonte le temps sans réticule", async () => {
    await open();
    touch("pointerDown", 100); touch("pointerUp", 100);
    expect(screen.getByTestId("reticule")).toBeInTheDocument();
    expect(readout()).toContain("close");
    touch("pointerDown", 100); touch("pointerUp", 100);
    expect(screen.queryByTestId("reticule")).toBeNull();
    const before = first();
    expect(screen.queryByRole("button", { name: "Dernières" })).toBeNull();
    touch("pointerDown", 100); touch("pointerMove", 105);
    expect(first()).toBe(before);
    touch("pointerMove", 200); touch("pointerUp", 200);
    expect(first() < before).toBe(true);
    expect(screen.queryByTestId("reticule")).toBeNull();
    expect(readout()).not.toContain("en cours");
    fireEvent.click(screen.getByRole("button", { name: "Dernières" }));
    expect(first()).toBe(before);
  });

  it("deux doigts zooment, un défilement repris par la page ne choisit rien", async () => {
    await open();
    touch("pointerDown", 150, 1); touch("pointerDown", 200, 2);
    touch("pointerMove", 100, 1); touch("pointerMove", 250, 2);
    expect(bars()).toBe(20);
    touch("pointerUp", 100, 1); touch("pointerUp", 250, 2);
    expect(screen.queryByTestId("reticule")).toBeNull();
    touch("pointerDown", 100); touch("pointerCancel", 100);
    expect(screen.queryByTestId("reticule")).toBeNull();
  });

  it("sans boutons de zoom : clavier et molette avec Ctrl", async () => {
    await open();
    expect(screen.queryByRole("button", { name: /Zoom/ })).toBeNull();
    fireEvent.keyDown(chart(), { key: "+" });
    expect(bars()).toBe(42);
    fireEvent.keyDown(chart(), { key: "-" });
    expect(bars()).toBe(59);
    expect(fireEvent.wheel(chart(), { deltaY: -50 })).toBe(true); // la page défile
    expect(bars()).toBe(59);
    expect(fireEvent.wheel(chart(), { deltaY: -50, ctrlKey: true })).toBe(false);
    expect(bars()).toBeLessThan(42);
    for (let i = 0; i < 8; i++) fireEvent.keyDown(chart(), { key: "-" });
    expect(bars()).toBe(200);
    fireEvent.keyDown(chart(), { key: "ArrowLeft" }); fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(readout()).toContain("24/12 09:35 UTC");
    fireEvent.keyDown(chart(), { key: "Escape" });
    expect(readout()).toContain("24/12 09:40 UTC");
  });

  it("une bougie absente laisse un vide lisible", async () => {
    served = () => answer(body({ rows: body().rows.filter((_, i) => i !== 197) }));
    await open();
    expect(bars()).toBe(59);
    for (let i = 0; i < 3; i++) fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(readout()).toBe("24/12 09:30 UTCaucune bougie publiée");
  });

  it("change d'unité de temps par une nouvelle lecture", async () => {
    await open();
    served = () => answer(body({ interval: "1h", step_ms: 3_600_000, rows: [[END - END % 3_600_000, "1", "3", "1", "2", "5", false]] }));
    fireEvent.click(screen.getByRole("button", { name: `1 h` }));
    await waitFor(() => expect(readout()).toContain("24/12 09:00 UTC"));
    expect(fetchMock.mock.calls.map(([url]) => String(url)).filter(url => url.includes("candles")).at(-1)).toBe("/api/operator/v1/market/candles?symbol=BTC_USDT&interval=1h");
  });

  it("retard : l'heure du prix remplace la variation", async () => {
    served = () => answer(body({ late: true, price_late: true }));
    await open();
    const text = screen.getByTestId("microstructure").textContent!;
    expect(text).toContain("prix de 09:41 UTC");
    expect(text).toContain("En retard · lues à 09:41 UTC");
    expect(text).not.toContain("sur 24 h");
  });

  it("lecture récente mais prix ancien : la minute du prix remplace la variation, le graphique reste, puis tout revient", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    served = () => answer(body({ ...oldPrice(), served_ms: READ + 120_000, price_late: true }));
    await open();
    const text = () => screen.getByTestId("microstructure").textContent!;
    expect(text()).toContain("300,00");
    expect(text()).toContain("prix de 09:39 UTC");
    expect(text()).toContain("Lues à 09:41 UTC · prix de 09:39");
    expect(text()).not.toContain("prix de 09:41");
    expect(text()).not.toContain("sur 24 h");
    expect(bars()).toBe(60);
    served = () => answer(body({ read_ms: READ + 60_000, price_until_ms: READ + 60_000, price_minute_ms: END + 120_000 }));
    await act(async () => { await vi.advanceTimersByTimeAsync(CANDLES_REFRESH_MS + 100); });
    expect(text()).toContain("sur 24 h");
    expect(text()).not.toContain("prix de");
  });

  it("dézoome l'échelle des prix quand le doigt descend, et la rend avec « Dernières »", async () => {
    await open();
    const lines = () => [...chart().querySelectorAll("g > title + line")].map(line => Math.abs(Number(line.getAttribute("y1")) - Number(line.getAttribute("y2")))), start = Math.max(...lines());
    fireEvent.pointerDown(chart(), { pointerId: 1, clientX: 150, clientY: 60, pointerType: "touch" });
    for (const send of [fireEvent.pointerMove, fireEvent.pointerUp]) send(chart(), { pointerId: 1, clientX: 153, clientY: 200, pointerType: "touch" });
    expect(Math.max(...lines())).toBeLessThan(start * 0.6);
    fireEvent.click(screen.getByRole("button", { name: "Dernières" })); expect(Math.max(...lines())).toBeCloseTo(start, 3);
  });
  it("une vue déplacée ne bouge pas quand une bougie arrive", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open();
    touch("pointerDown", 100); touch("pointerMove", 200); touch("pointerUp", 200);
    const before = first();
    served = () => answer(body({ read_ms: READ + STEP, price_until_ms: READ + STEP, price_minute_ms: END + STEP + 60_000, rows: [...body().rows.slice(1), [END + STEP, "300", "301", "299", "300", "1", false]] }));
    await act(async () => { await vi.advanceTimersByTimeAsync(CANDLES_REFRESH_MS + 100); });
    expect(screen.getByTestId("microstructure").textContent).toContain("Lues à 09:46 UTC");
    expect(first()).toBe(before);
  });
});

it("240 heures gardent des repères de date espacés", () => {
  const rows = Array.from({ length: 240 }, (_, i) => ({ open_ms: 1_797_552_000_000 + i * 3_600_000, open: 1, high: 1, low: 1, close: 1, amount_usdt: 1, closed: true }));
  const ticks = hourTicks(rows);
  expect(ticks.length).toBeGreaterThanOrEqual(2);
  expect(ticks.length).toBeLessThanOrEqual(5);
});
