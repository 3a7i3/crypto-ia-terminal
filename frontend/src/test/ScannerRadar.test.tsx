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
import { MarketSourcesContext, type MarketSources } from "../market/sources";
import { segments } from "../market/Sparkline";

const S = "\u00a0", M = "\u2212";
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
    push({ kind: "ready", doc: RADAR_DEMO });
    expect(selected()).toContain("SOL/USDT");
    push({ kind: "ready", doc: reversed });
    expect(order()[0]).toBe("SUI_USDT");
    expect(selected()).toContain("SOL/USDT");
  });

  it("garde la dernière lecture avec le motif de coupure, date un prix ancien, puis récupère", () => {
    const { sources, push } = sourced({ kind: "ready", doc: RADAR_DEMO, interrupted: "Lecture interrompue" });
    show(sources);
    expect(screen.getByText("Lecture interrompue")).toBeInTheDocument();
    expect(card("SOL_USDT")).toHaveTextContent("à 14:30");
    const now = Date.now();
    push({ kind: "ready", doc: { ...RADAR_DEMO, rows: RADAR_DEMO.rows.map(r => ({ ...r, price: r.price && { ...r.price, observed_ms: now } })) } });
    expect(screen.queryByText("Lecture interrompue")).toBeNull();
    expect(card("SOL_USDT")).not.toHaveTextContent(/à \d\d:\d\d/);
  });

  it("affiche un tiret pour un prix ou une observation absents, jamais zéro", () => {
    const row = { ...RADAR_DEMO.rows[0], price: null, change_pct: null, observation: null, closes: Array(15).fill(null) };
    show(sourced({ kind: "ready", doc: { ...RADAR_DEMO, rows: [row] } }).sources);
    expect(card("SOL_USDT").textContent).toBe("SOL/USDTUSDT—×4,8———");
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
