// Marché V3 : Market Pulse, gestes tactiles et parcours jusqu'au Footprint. La base est l'exemple publié du contrat,
// prolongé ici pour les cas limites ; ces valeurs ne prouvent rien sur le marché.
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import example from "../../../docs/contracts/examples/market_pulse_1.json";
import { MarketFrame } from "../market/MarketFrame";
import { createPulseStore } from "../market/pulse/client";
import { parsePulse, type PulseBar, type PulseDoc } from "../market/pulse/contract";
import { pulseBlocked, pulseInput } from "../market/pulse/Pulse";
import { forgetViews } from "../market/studies/chart";
import { MarketView } from "../views/MarketView";
import tapeRaw from "./fixtures/marketTape.json";
import { click, finger, frame, inside, slide, solidsOf, tap } from "./studio";

const model = example as unknown as PulseDoc, MIN = 60_000;
/** `count` bougies contiguës finissant à `end`. */
const pulse = (count: number, end: number, minutes = 5, edit: (bar: PulseBar, i: number) => Partial<PulseBar> = () => ({})): PulseDoc => {
  const step = minutes * MIN, seen = end + 20_000, base = { ...model.basket.bases[0], at_ms: end - count * step - 3_600_000 };
  return { ...structuredClone(model), interval: (minutes === 60 ? "1h" : `${minutes}m`) as PulseDoc["interval"], step_ms: step, end_ms: end, served_ms: end + 30_000, basket: { ...model.basket, bases: [base] },
    bars: Array.from({ length: count }, (_, i) => { const start = end - (count - i) * step, close = 100 + Math.sin(i / 3), open = 100 + Math.sin((i - 1) / 3), bar: PulseBar = { ...model.bars[0], collector_read_ms: seen, published_ms: seen, first_observed_ms: seen, available_at_ms: seen, start_ms: start, end_ms: start + step, base_ms: base.at_ms, ohlc: [open, Math.max(open, close) + 0.1, Math.min(open, close) - 0.1, close] }; return { ...bar, ...edit(bar, i) }; }) };
};
const unknown = (bar: PulseBar): Partial<PulseBar> => ({ state: "INCOMPLETE", ohlc: null, volume_usdt: null, volume_read_usdt: 9_000, up: 4, down: 3, unknown: 1, contributions_pts: bar.contributions_pts.map((v, i) => i === 7 ? null : v), leader: null, available_at_ms: null, top3: [], top3_share_pct: null, usable: 7, reasons: { AVAX: "MINUTE_MISSING" } });
const END = Date.UTC(2027, 0, 1, 6);

describe("Contrat market-pulse/1", () => {
  it("lit l'exemple publié tel quel, et le dessine sans rien calculer", () => {
    const doc = parsePulse(structuredClone(model), "15m", "equal")!; expect(doc).not.toBeNull();
    const { bars } = pulseInput(doc); expect(bars.map(bar => [bar.o, bar.h, bar.l, bar.c, bar.v])).toEqual(model.bars.map(bar => [...bar.ohlc ?? [null, null, null, null], bar.volume_usdt])); expect(bars.every(bar => bar.d === null)).toBe(true);
  });
  const broken: [string, (doc: PulseDoc) => unknown][] = [
    ["autre version", doc => ({ ...doc, schema: "market-pulse/2" })], ["droit de décision", doc => ({ ...doc, decision_allowed: true })], ["doublon", doc => ({ ...doc, bars: [doc.bars[0], doc.bars[0]] })], ["trou caché", doc => ({ ...doc, bars: [doc.bars[0], doc.bars[2]] })], ["ordre inversé", doc => ({ ...doc, bars: [...doc.bars].reverse() })],
    ["panier raccourci", doc => ({ ...doc, sources: doc.sources.slice(1) })], ["actif remplacé", doc => ({ ...doc, sources: doc.sources.map((row, i) => i ? row : { ...row, asset: "PEPE" }) })], ["compte d'actifs faux", doc => ({ ...doc, bars: [{ ...doc.bars[0], up: 9 }] })], ["haut sous la clôture", doc => ({ ...doc, bars: [{ ...doc.bars[0], ohlc: [100, 100, 99, 101] }] })],
    ["complète sans volume", doc => ({ ...doc, bars: [{ ...doc.bars[0], volume_usdt: null }] })], ["valeur en texte", doc => ({ ...doc, bars: [{ ...doc.bars[0], volume_usdt: "0" }] })], ["complète sans heure d'observation", doc => ({ ...doc, bars: [{ ...doc.bars[0], first_observed_ms: null, observed_at_start: null }] })], ["ancien champ known_at_ms", doc => ({ ...doc, bars: [(({ first_observed_ms, ...bar }) => ({ ...bar, known_at_ms: first_observed_ms }))(doc.bars[0])] })], ["disponible avant sa dernière valeur", doc => ({ ...doc, bars: [{ ...doc.bars[0], available_at_ms: doc.bars[0].first_observed_ms! - 1 }] })], ["disponible avant sa correction", doc => ({ ...doc, bars: [{ ...doc.bars[0], corrected_ms: doc.bars[0].available_at_ms! + 1 }] })], ["disponible après la réponse", doc => ({ ...doc, bars: [{ ...doc.bars[0], available_at_ms: doc.served_ms + 1 }] })], ["incomplète mais disponible", doc => ({ ...doc, bars: [{ ...doc.bars[1], available_at_ms: doc.served_ms }] })], ["disponibilité absente", doc => ({ ...doc, bars: [(({ available_at_ms: _, ...bar }) => bar)(doc.bars[0])] })], ["base non déclarée", doc => ({ ...doc, bars: [{ ...doc.bars[0], base_ms: 1 }] })],
  ];
  it.each(broken)("refuse en entier : %s", (_, edit) => { expect(parsePulse(edit(structuredClone(model)), "15m", "equal")).toBeNull(); });
  it("accepte un volume nul mesuré, distinct d'un volume inconnu", () => {
    const doc = pulse(3, END, 5, (bar, i) => i === 0 ? { volume_usdt: 0, volume_read_usdt: 0, top3: [], top3_share_pct: null } : i === 1 ? unknown(bar) : {}), { bars } = pulseInput(parsePulse(doc, "5m", "equal")!);
    expect(bars.map(bar => bar.v)).toEqual([0, null, 1_388_000]); expect(bars[1]).toMatchObject({ o: null, c: null, partial: { v: 9_000 } });
  });
  it("coupe le tracé au changement de base", () => {
    const doc = pulse(4, END), second = { ...doc.basket.bases[0], at_ms: doc.bars[2].start_ms }; doc.basket.bases.push(second); doc.bars.slice(2).forEach(bar => { bar.base_ms = second.at_ms; });
    expect(pulseInput(parsePulse(doc, "5m", "equal")!).bars.map(bar => bar.cut)).toEqual([false, false, true, false]);
  });
  it("explique les indicateurs qui n'ont pas de sens ici", () => {
    expect(pulseBlocked("5m")("delta")).toContain("achats et les ventes"); expect(pulseBlocked("5m")("vwap")).toContain("pas un prix échangé"); expect(pulseBlocked("5m")("ema20")).toBeNull(); expect(pulseBlocked("5m")("atr")).toBeNull(); expect(pulseBlocked("1m")("atr")).toContain("À 1 min");
  });
});

let served: Record<string, () => unknown>, asked: string[];
const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); forgetViews(); asked = [];
  served = { pulse: () => pulse(200, END) };
  const tape = structuredClone(tapeRaw) as Record<string, unknown>;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input), name = url.replace(/^.*\/market\/(tape\/)?/, "").split("?")[0]; asked.push(url);
    const body = name in served ? served[name]() : name in tape ? tape[name] : null;
    return body ? answer(body) : answer({ error_code: "TEST" }, 503);
  }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
let where = "", go: (to: number | string) => void;
const Spy = () => { const { pathname, search } = useLocation(), navigate = useNavigate(); where = pathname.replace("/paper-live/market", "") + search; go = to => typeof to === "number" ? navigate(to) : navigate(to); return null; };
const open = async (path: string) => { render(<MemoryRouter initialEntries={["/paper-live/market/" + path]}><Spy /><MarketFrame><Routes><Route path="/paper-live/market/*" element={<MarketView />} /></Routes></MarketFrame></MemoryRouter>); await frame(); await frame(); };
const graph = () => inside("graphique-pulse"), range = () => graph().read("range"), /** Au centième de pixel. */ drawn = () => graph().root.getElementById("base")!.innerHTML.replace(/-?\d+\.\d{3,}/g, value => String(Math.round(Number(value) * 100) / 100 + 0));
const detail = () => screen.getByTestId("bougie-pulse").textContent!.replace(/\s/g, " ");
const labels = () => graph().all("#base text").filter(item => item.getAttribute("text-anchor") === "end").slice(0, 6).map(item => item.textContent).join("|"); // échelle des prix
const two = async (from: [number, number, number, number], to: [number, number, number, number]) => { const c = graph().chart; finger(c, "pointerdown", 1, from[0], from[1]); finger(c, "pointerdown", 2, from[2], from[3]); finger(c, "pointermove", 1, to[0], to[1]); finger(c, "pointermove", 2, to[2], to[3]); await frame(); };
const lift = async (...ids: number[]) => { for (const id of ids) finger(graph().chart, "pointerup", id, 150, 150); await frame(); };
const pause = () => act(async () => { await new Promise(done => setTimeout(done, 340)); });

describe("Écran Market Pulse", () => {
  it("s'ouvre sur tout le marché : un graphique, la lecture d'une bougie, une seule requête", async () => {
    await open("pulse");
    expect(asked).toEqual(["/api/operator/v1/market/pulse?interval=5m&weights=equal"]); expect(document.querySelectorAll(".mk-studies")).toHaveLength(1);
    for (const gone of [/Carnet/, /Ruban/, /Heatmap/, /Diagnostics/, /207/]) expect(document.body.textContent).not.toMatch(gone);
    expect(graph().all("button").map(item => item.textContent)).not.toEqual(expect.arrayContaining(["‹"]));
    expect(detail()).toContain("Dernière bougie 01/01 05:55 – 06:00 UTC"); expect(detail()).toContain("Top 3 du volume39,6 %ADA, LINK, AVAX"); expect(detail()).toContain("Couverture 8 sur 8");
    expect(within(screen.getByRole("list", { name: "Contributions" })).getAllByRole("link").map(item => item.textContent)).toEqual(["BTC−0,074↗", "ETH+0,056↗", "SOL−0,042↗", "DOGE+0,016↗", "LINK+0,007↗", "AVAX−0,005↗", "XRP+0,002↗", "ADA−0,002↗"]);
  });
  it("toucher une bougie change la date, les prix, le volume, la couverture et les contributions", async () => {
    served.pulse = () => pulse(200, END, 5, (_, i) => i === 180 ? { volume_usdt: 123_456, volume_read_usdt: 123_456 } : {});
    await open("pulse"); const before = detail(); await tap(graph().chart, 120);
    expect(detail()).not.toBe(before); expect(detail()).toMatch(/^Bougie choisie 01\/01 \d\d:\d\d/); expect(detail()).toMatch(/O 9\d|O 10\d/);
  });
  it("une bougie incomplète reste inconnue, avec un avertissement court ; aucune substitution", async () => {
    served.pulse = () => pulse(60, END, 5, (bar, i) => i === 59 ? unknown(bar) : {});
    await open("pulse");
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("Couverture partielle · AVAX : minute manquante");
    await act(async () => { graph().chart.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft" })); graph().chart.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" })); });
    expect(detail()).toContain("Indice inconnu"); expect(detail()).toContain("≥ 9 k USDT"); expect(detail()).toContain("Couverture 7 sur 8 · AVAX : minute manquante"); expect(detail()).toContain("AVAX—"); expect(detail()).not.toMatch(/NaN|null|undefined/);
  });
  it("dit une panne au lieu d'un graphique vide", async () => { served = {}; await open("pulse"); expect(screen.getByText("Market Pulse indisponible")).toBeInTheDocument(); expect(document.querySelector(".mk-studies")).toBeNull(); });
  it("marque un historique court sans l'étirer", async () => { served.pulse = () => pulse(3, END); await open("pulse"); expect(detail()).toContain("05:55 – 06:00"); expect(drawn()).not.toMatch(/NaN|Infinity/); });
  it("minuit UTC : un trait et la date, pas à l'heure du téléphone", async () => {
    const before = process.env.TZ; process.env.TZ = "America/Mexico_City"; served.pulse = () => pulse(200, END - 4 * 3_600_000);
    try { await open("pulse"); expect(graph().all("#base [data-midnight]").map(item => Number(item.dataset.midnight))).toContain(Date.UTC(2027, 0, 1)); expect(drawn()).toContain(">01/01<"); } finally { if (before === undefined) delete process.env.TZ; else process.env.TZ = before; }
  });
  it("une réponse partie plus tôt et arrivée en retard ne remplace jamais la plus récente", async () => {
    const release: ((body: unknown) => void)[] = []; vi.stubGlobal("fetch", vi.fn(() => new Promise(done => release.push(body => done(answer(body))))));
    const store = createPulseStore("5m", "equal"), first = store.refresh(), second = store.refresh();
    release[1](pulse(10, END)); await second; release[0](pulse(10, END - 5 * MIN)); await first;
    const state = store.get(); expect(state.kind === "ready" && state.doc.end_ms).toBe(END);
  });
  it("les 49 indicateurs : catégories, recherche, modèles, actifs, compteur, effacer ; les incompatibles disent pourquoi", async () => {
    await open("pulse"); const { root, all } = graph(), dialog = root.getElementById("library") as HTMLDialogElement; dialog.showModal = () => dialog.setAttribute("open", ""); dialog.close = () => dialog.removeAttribute("open");
    await click(root.getElementById("open")!);
    expect(all("[data-id]").length).toBe(49); expect(all("[data-preset]").length).toBeGreaterThanOrEqual(10); expect(all("#categories button").length).toBeGreaterThan(3);
    const off = all("[data-id]").filter(item => (item as HTMLButtonElement).disabled); expect(off.length).toBeGreaterThan(5); off.forEach(item => expect(item.querySelector(".why")!.textContent!.length).toBeGreaterThan(20));
    await click(all('[data-id="ema20"]')[0]); expect(JSON.parse(localStorage.getItem("cat.market.pulse.indicateurs")!)).toContain("ema20"); expect(graph().read("count")).toMatch(/1/);
    const search = root.getElementById("search") as HTMLInputElement; search.value = "RSI"; search.dispatchEvent(new Event("input")); expect(all("[data-id]").length).toBeLessThan(49); expect(all("[data-id]").length).toBeGreaterThan(0);
    await click(root.getElementById("clear")!); expect(JSON.parse(localStorage.getItem("cat.market.pulse.indicateurs")!)).not.toContain("ema20");
  });
  it("une moyenne trop courte n'est pas tracée au lieu d'être inventée", async () => {
    localStorage.setItem("cat.market.pulse.indicateurs", JSON.stringify(["ema50"])); served.pulse = () => pulse(20, END); await open("pulse");
    expect(graph().all("#base path").filter(item => !item.hasAttribute("data-line") && !item.hasAttribute("data-bars") && (item.getAttribute("d") ?? "").length > 4)).toHaveLength(0);
  });
});

describe("Deux doigts et un doigt (évènements simulés)", () => {
  it("horizontal : seul le temps change, rien ne bouge au relâchement, pincer revient", async () => {
    await open("pulse"); await slide(graph().chart, [60, 100], [160, 100]); const start = range(), prices = labels();
    await two([100, 150, 200, 150], [60, 152, 240, 151]); const wide = range(), picture = drawn(); expect(wide).not.toBe(start); expect(labels()).toBe(prices);
    await lift(1, 2); expect(range()).toBe(wide); expect(drawn()).toBe(picture);
    await two([60, 150, 240, 150], [100, 150, 200, 150]); await lift(1, 2); expect(range()).toBe(start); expect(graph().all('[data-step][aria-pressed="true"]')[0].dataset.step).toBe("5"); // durée inchangée
  });
  it("vertical : seuls les prix changent", async () => {
    await open("pulse"); const start = range(), prices = labels(); await two([150, 120, 152, 220], [150, 70, 151, 270]);
    expect(range()).toBe(start); expect(labels()).not.toBe(prices); const reached = drawn(); await lift(2, 1); expect(drawn()).toBe(reached);
  });
  it("diagonale : les deux", async () => { await open("pulse"); const start = range(), prices = labels(); await two([100, 100, 200, 200], [60, 60, 240, 240]); expect(range()).not.toBe(start); expect(labels()).not.toBe(prices); });
  it("un doigt levé : l'autre ne fait sauter ni le temps ni les prix, puis défile", async () => {
    await open("pulse"); await two([100, 150, 200, 150], [60, 150, 240, 150]); const held = drawn(), at = range(); await lift(2); expect(drawn()).toBe(held);
    finger(graph().chart, "pointermove", 1, 62, 150); await frame(); expect(range()).toBe(at); finger(graph().chart, "pointermove", 1, 160, 150); await frame(); expect(range()).not.toBe(at);
  });
  it.each<[string, () => void]>([["annulation", () => { finger(graph().chart, "pointercancel", 1, 0); finger(graph().chart, "pointercancel", 2, 0); }], ["rotation", () => { window.dispatchEvent(new Event("resize")); }],
    ["onglet quitté puis repris", () => { Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true }); document.dispatchEvent(new Event("visibilitychange")); Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true }); }]])("%s : la vue atteinte reste, le geste suivant repart de zéro", async (_, cut) => {
    await open("pulse"); await two([100, 150, 200, 150], [60, 150, 240, 150]); const reached = range(); await act(async () => { cut(); }); await frame(); expect(range()).toBe(reached);
    finger(graph().chart, "pointermove", 1, 10, 150); finger(graph().chart, "pointermove", 2, 290, 150); await frame(); expect(range()).toBe(reached); // doigts d'avant : sans effet
    finger(graph().chart, "pointerup", 1, 10, 150); finger(graph().chart, "pointerup", 2, 290, 150); await slide(graph().chart, [100, 100], [200, 100]); expect(range()).not.toBe(reached);
  });
  it("des bougies qui arrivent pendant le geste ne déplacent pas l'écran", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true }); await open("pulse"); await slide(graph().chart, [60, 100], [200, 100]);
    await two([100, 150, 200, 150], [60, 150, 240, 150]); const at = range(); served.pulse = () => pulse(200, END + 5 * MIN);
    await act(async () => { await vi.advanceTimersByTimeAsync(30_100); }); await frame(); expect(asked).toHaveLength(2); expect(range()).toBe(at); await lift(1, 2); expect(range()).toBe(at);
  });
  it("appui long : la croix suit le doigt sans déplacer le graphique ; double appui : recentre", async () => {
    await open("pulse"); const home = drawn(), chart = graph().chart; finger(chart, "pointerdown", 1, 100, 120); await pause(); await pause(); expect(graph().all("#overlay line")).toHaveLength(2); const first = detail(), at = range();
    finger(chart, "pointermove", 1, 200, 120); await frame(); expect(detail()).not.toBe(first); expect(range()).toBe(at); finger(chart, "pointerup", 1, 200, 120); await pause();
    await two([150, 120, 152, 220], [150, 70, 151, 270]); await lift(1, 2); await slide(chart, [60, 100], [160, 100]); expect(drawn()).not.toBe(home);
    await pause(); await tap(chart, 150, 100); await tap(chart, 150, 100); expect(drawn()).toBe(home);
  });
  it("hors du graphique la page garde son défilement ; au-dessus, le bouton ⌖ le lui rend", async () => { await open("pulse"); await click(graph().root.getElementById("touch")!); const at = range(); await slide(graph().chart, [60, 100], [200, 100]); expect(range()).toBe(at); expect(graph().chart.classList.contains("scroll")).toBe(true); });
});

describe("Parcours global → contribution → Dérivés → Footprint → retour", () => {
  const derivs = () => inside("graphique-derives"), bars = (tapeRaw as unknown as { derivatives: { bars: { at: number }[] } }).derivatives.bars, last = bars[bars.length - 1].at;
  beforeEach(() => { served.pulse = () => pulse(200, last + 5 * MIN); });
  it("garde l'actif, la bougie UTC, la durée, la pondération, la position et le zoom", async () => {
    served.pulse = () => ({ ...pulse(200, last + 5 * MIN), weights: "volume" });
    await open("pulse?ponderation=volume&intervalle=5m"); await two([100, 150, 200, 150], [60, 150, 240, 150]); await lift(1, 2);
    const width = Number(graph().chart.clientWidth) || 300; await tap(graph().chart, width - 90); const picked = detail().match(/\d\d\/\d\d \d\d:\d\d – [\d:]+/)![0], view = range(), picture = drawn();
    await click(screen.getByRole("link", { name: /^LINK .*Dérivés/ })); await frame(); await frame();
    const query = new URLSearchParams(where.split("?")[1]), instant = Number(query.get("instant"));
    expect(where).toMatch(/^\/derives\/LINK_USDT\?/); expect(query.get("intervalle")).toBe("5m"); expect(new Date(instant).toISOString().slice(11, 16)).toBe(picked.slice(6, 11));
    expect(screen.getAllByRole("status").map(item => item.textContent).join()).toContain(picked); expect(screen.getByTestId("bougie-derives")).toHaveTextContent(picked); expect(asked.some(url => url.includes("/market/candles"))).toBe(false); // dérivés lus : pas de lecture de secours
    await act(async () => { const kind = derivs().root.getElementById("kind") as HTMLSelectElement; expect([...kind.options].map(item => item.textContent)).toEqual(["Bougies", "Ligne", "Footprint", "Déséquilibres"]); kind.value = "footprint"; kind.dispatchEvent(new Event("change", { bubbles: true })); }); await frame(); await frame();
    expect(where).toContain("style=footprint"); const ask = new URLSearchParams([...asked].reverse().find(url => url.includes("/tape/footprint?"))!.split("?")[1]); expect([ask.get("symbol"), Number(ask.get("end"))]).toEqual(["LINK_USDT", instant + 5 * MIN]);
    await click(screen.getByRole("link", { name: "← Market Pulse" })); await frame(); await frame();
    expect(where).toBe("/pulse?ponderation=volume&intervalle=5m"); expect(range()).toBe(view); expect(drawn()).toBe(picture); expect(detail()).toContain(picked);
  });
  it("depuis le global, Dérivés demande un actif ; BTC n'est jamais choisi d'office", async () => {
    await open("pulse?intervalle=15m"); served.pulse = () => pulse(200, END, 15); const tabs = within(screen.getByRole("navigation", { name: "Vues du marché" }));
    await click(tabs.getByRole("link", { name: "Dérivés" })); expect(where).toMatch(/^\/derives(\?|$)/); expect(screen.getByText("Quel actif ouvrir ?")).toBeInTheDocument(); expect(asked.some(url => url.includes("symbol=BTC"))).toBe(false);
    await frame(); await click(within(screen.getByTestId("choix-actif")).getByRole("link", { name: /LINK/ })); expect(where).toBe("/derives/LINK_USDT?intervalle=15m");
    await click(tabs.getByRole("link", { name: "Market Pulse" })); expect(where).toBe("/pulse?intervalle=15m&paire=LINK_USDT"); await click(tabs.getByRole("link", { name: "Dérivés" })); expect(where).toBe("/derives/LINK_USDT?intervalle=15m");
  });
  it("les anciennes adresses gardent l'actif, l'exchange et la durée, sans boucle dans l'historique", async () => {
    await open("traders?paire=LINK_USDT"); await act(async () => { go("/paper-live/market/footprint/LINK_USDT?exchange=OKX&intervalle=15m"); }); await frame(); expect(where).toBe("/derives/LINK_USDT?exchange=OKX&intervalle=15m&style=footprint");
    await act(async () => { go(-1); }); expect(where).toBe("/traders?paire=LINK_USDT"); await act(async () => { go("/paper-live/market/microstructure/LINK_USDT?intervalle=1h"); }); await frame(); expect(where).toBe("/pulse/LINK_USDT?intervalle=1h");
  });
  it("changer vite d'actif ne laisse ni l'ancien à l'écran, ni ses lectures en cours", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true }); await open("derives/LINK_USDT"); await act(async () => { go("/paper-live/market/derives/ETH_USDT"); }); await act(async () => { go("/paper-live/market/traders?paire=LINK_USDT"); }); await frame();
    const left = asked.length; await act(async () => { await vi.advanceTimersByTimeAsync(120_000); });
    expect(asked.slice(left).filter(url => /derivatives|bookmap|micro|footprint|pulse/.test(url))).toEqual([]); expect(document.querySelector('[data-testid="graphique-derives"]')).toBeNull();
  });
  describe("actif dont les dérivés ne sont pas lus", () => {
    const end = last + 5 * MIN, candles = () => ({ schema: "market-candles/2", venue: "GATE", product: "PERP", symbol: "AVAX_USDT", interval: "5m", step_ms: 5 * MIN, read_ms: end + 90_000, served_ms: end + 95_000, late: false, price_minute_ms: end + 30_000 - 30_000,
      price_until_ms: end + 60_000, price_late: false, price: "5.505", change_24h_pct: -0.7, rows: Array.from({ length: 200 }, (_, i) => [end - (200 - i) * 5 * MIN, "5.50", "5.60", "5.40", i % 2 ? "5.55" : "5.45", "1000", true]) });
    const missing = ["derivatives", "history", "bookmap", "micro", "live", "footprint"];
    beforeEach(() => { vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => { const url = String(input), name = url.replace(/^.*\/market\/(tape\/)?/, "").split("?")[0]; asked.push(url);
      return name === "pulse" ? answer(served.pulse()) : name === "candles" ? answer(served.candles()) : missing.includes(name) ? answer({ error_code: "TAPE_ASSET_NOT_COLLECTED" }, 404) : answer({ error_code: "TEST" }, 503); })); served.candles = candles; });
    it("garde les prix, dit pourquoi, et rend Market Pulse là où on l'a quitté", async () => {
      await open("pulse?intervalle=5m"); await two([100, 150, 200, 150], [60, 150, 240, 150]); await lift(1, 2); await tap(graph().chart, 210); const picked = detail().match(/\d\d\/\d\d \d\d:\d\d – [\d:]+/)![0], view = range(), picture = drawn();
      await click(screen.getByRole("link", { name: /^AVAX .*Dérivés/ })); await frame(); await frame();
      const alone = screen.getByTestId("prix-seuls"), said = alone.textContent!.replace(/\s/g, " "); expect(said).toContain("Dérivés indisponibles pour AVAX"); expect(said).toContain("ne sont pas lues en ce moment"); expect(said).toContain("Prix de Gate seulement"); expect(said).not.toMatch(/0 \$|NaN/);
      expect(solidsOf(inside("micro-v3").root)).toBeGreaterThan(30); expect(inside("micro-v3").read("when") + inside("micro-v3").read("overlay")).toContain(picked.slice(6, 11)); // même bougie, montrée par la croix
      expect(screen.queryByRole("region", { name: "À la demande" })).toBeNull(); expect(screen.queryByText("Lecture…")).toBeNull();
      await click(screen.getByRole("link", { name: "← Market Pulse" })); await frame(); await frame(); expect(where).toBe("/pulse?intervalle=5m"); expect(range()).toBe(view); expect(drawn()).toBe(picture); expect(detail()).toContain(picked);
    });
    it("ne demande plus que l'état et les prix : aucune lecture de plus pour un actif absent", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true }); await open("derives/AVAX_USDT"); await frame(); const from = asked.length; await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60_000); });
      expect([...new Set(asked.slice(from).map(url => url.replace(/^.*\/market\//, "").split("?")[0]))].filter(name => /history|bookmap|micro|footprint|profile/.test(name))).toEqual([]);
    });
    it("sans prix non plus, dit les deux raisons et laisse repartir vers l'actif", async () => {
      served.candles = () => ({}); await open("derives/AVAX_USDT?intervalle=5m"); await waitFor(() => expect(screen.getByTestId("prix-seuls")).toHaveTextContent("Prix indisponibles aussi"));
      expect(document.querySelector('[data-testid="micro-v3"]')).toBeNull(); await click(screen.getByRole("link", { name: "← Market Pulse" })); expect(where).toBe("/pulse/AVAX_USDT?intervalle=5m");
    });
  });
  it("une réponse d'un autre actif est refusée", async () => { await open("derives/ETH_USDT"); await waitFor(() => expect(document.body.textContent).toContain("ne respectent pas leur contrat")); expect(document.querySelector('[data-testid="graphique-derives"]')).toBeNull(); });
});
