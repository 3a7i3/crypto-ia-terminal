// Market navigation. EX-MKT-04 (2026-12-24, décision Mathieu) : Marché s'ouvre sur le Scanner Radar, avec
// Microstructure en second onglet. 2026-12-26 : les carnets du Terminal MEO sont une vue d'Exchanges, l'Accueil la ligne Machine du Radar, réuni en un seul bloc.
// 2027-01-01 (mandat Marché V3) : cinq blocs ; Market Pulse remplace Microstructure, le Footprint devient un style des Dérivés.
// Remplace le choix du 2026-12-08 (Terminal MEO seul). L'ancien Scanner spot reste archivé.
// Les tests du Scanner tournent sur le composant archivé (ArchivedScanner).
// LOCAL TEST FIXTURES ONLY: every response below is either a committed test
// fixture replayed unchanged (spotRadar-*.json, intradayS1.json,
// microstructureFixture()) or a 503 carrying the explicit marker
// M1C1_LOCAL_TEST_FIXTURE_NOT_CONFIGURED. Nothing here is runtime evidence.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import scanner from "./fixtures/spotRadar-scanner.json";
import ohlcv from "./fixtures/spotRadar-ohlcv.json";
import intraday from "./fixtures/intradayS1.json";
import { microstructureFixture } from "./marketMicrostructureFixtures";
import { marketProduct } from "../views/MarketView";
import { universeFixture } from "./scannerUniverseFixtures";
import { ArchivedScanner } from "./archivedScanner";

// Scanner V1: the universe admits every fixture row, so the sub-view tests below keep
// their rows; universe gating itself is covered by ScannerUniverse.test.tsx.
const admitAll = () => universeFixture(scanner.rows.map(r => [r.base_asset, r.quote_asset] as [string, string]));

const MARKER = "M1C1_LOCAL_TEST_FIXTURE_NOT_CONFIGURED";
const RADAR = "/paper-live/market/radar";
const MARKET = "/paper-live/market";
const RADAR_API = "/api/operator/v1/market/scanner-radar";
const CANDLES_API = "/api/operator/v1/market/candles?symbol=BTC_USDT&interval=5m";
const CONTEXT_API = "/api/operator/v1/market/context";
const CHAIN_API = "/api/operator/v1/chain-health", PILOTE_API = "/api/operator/v1/pilote/state", DEPTH_API = "/api/operator/v1/meo/perp-depth?contract=3";
const BOOKS = MARKET + "/exchanges/BTC_USDT";
const TAPE = "/api/operator/v1/market/tape/";
const TAPE_VIEWS: Record<string, string[]> = { footprint: ["assets", "derivatives", "live"], derives: ["assets", "bookmap", "derivatives", "history", "live", "micro"], exchanges: ["assets", "live", "venues"] };
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const serve = (url: string): Response => {
  if (url === "/api/operator/v1/scanner-universe") return json(admitAll());
  if (url.startsWith("/api/operator/v1/spot-radar/scanner")) return json(scanner);
  if (url.startsWith("/api/operator/v1/spot-radar/ohlcv")) return json(ohlcv);
  if (url.startsWith("/api/operator/v1/intraday/")) {
    const kind = url.slice("/api/operator/v1/intraday/".length).split("?")[0] as keyof typeof intraday;
    if (kind in intraday) return json(intraday[kind]);
  }
  if (url === "/api/operator/v1/market-microstructure") return json(microstructureFixture());
  return json({ error_code: MARKER }, 503);
};

let fetchMock: ReturnType<typeof vi.fn>;
const urls = () => fetchMock.mock.calls.map((call) => String(call[0]));
// La capture Footprint figée (fichier statique de Microstructure) est nommée à part.
const families = () => [...new Set(urls().map((u) => u.replace(/^\/observations\/footprint\/.*/, "footprint-capture").replace(/^\/api\/operator\/v1\//, "").replace(/^\//, "").replace(/[/?].*$/, "")))].sort();
const at = (path: string) => window.history.replaceState({}, "", path);
const where = () => window.location.pathname + window.location.search;

beforeEach(() => {
  fetchMock = vi.fn(async (input: RequestInfo | URL) => serve(String(input)));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const PULSE = MARKET + "/pulse", PULSE_API = "/api/operator/v1/market/pulse";
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
const SHOWN: Record<string, string> = { machine: "scanner", choix: "derives", footprint: "derives", actif: "pulse" };
describe("Market = five blocks, MEO books inside Exchanges", () => {
  it.each([
    ["", MARKET, "scanner"], ["/", MARKET, "scanner"], ["/radar", MARKET, "scanner"], ["/radar?product=spot-radar", MARKET, "scanner"],
    ["/inconnue", MARKET, "scanner"], ["/historique", MARKET, "scanner"], ["/traders", MARKET + "/traders", "traders"], ["/footprint", MARKET + "/derives", "choix"], ["/derives", MARKET + "/derives", "choix"],
    ["/footprint/ETH_USDT", MARKET + "/derives/ETH_USDT", "footprint"], ["/derives/ETH_USDT", MARKET + "/derives/ETH_USDT", "derives"], ["/derives/..%2F", MARKET + "/derives", "choix"], ["/microstructure/ETH_USDT", PULSE + "/ETH_USDT", "actif"],
    ["/exchanges/..%2F", MARKET + "/exchanges/BTC_USDT", "exchanges"], ["/lmi", PULSE, "pulse"], ["/microstructure", PULSE, "pulse"], ["/pulse", PULSE, "pulse"],
    ["/microstructure/..%2F", PULSE, "pulse"], ["/meo", BOOKS, "exchanges"], ["/venues", BOOKS, "exchanges"], ["/flow", BOOKS, "exchanges"], ["/machine", MARKET, "machine"],
  ])("sends /paper-live/market%s to its view, reads only that view and adds no history entry", async (slug, target, view) => {
    at(MARKET + slug);
    const before = window.history.length;
    render(<App />);
    await waitFor(() => expect(screen.getByTestId("market-panel")).toHaveAttribute("data-market-view", SHOWN[view] ?? view));
    await waitFor(() => expect(window.location.pathname.replace(/\/$/, "")).toBe(target));
    expect(window.history.length).toBe(before);
    await settle();
    if (view === "scanner") expect([...new Set(urls())].sort()).toEqual([CHAIN_API, CONTEXT_API, RADAR_API, PILOTE_API]);
    else if (view === "machine") expect([...new Set(urls())].sort()).toEqual([CHAIN_API, CONTEXT_API, RADAR_API, DEPTH_API, PILOTE_API]); // détail déplié
    else if (["/meo", "/venues", "/flow"].includes(slug)) {
      expect(window.location.search).toBe("?vue=carnets");
      expect(new Set(urls().map(url => url.split("?")[0]))).toEqual(new Set([DEPTH_API.split("?")[0], TAPE + "assets", TAPE + "live"]));
    }
    else if (view === "pulse") { expect(screen.getByTestId("pulse")).toBeInTheDocument(); expect([...new Set(urls())]).toEqual([PULSE_API + "?interval=5m&weights=equal"]); }
    else if (view === "actif") expect([...new Set(urls())].sort()).toEqual([CANDLES_API.replace("BTC", "ETH"), TAPE + "assets", ...["history", "micro"].map(name => `${TAPE}${name}?interval=5m&source=ALL&symbol=ETH_USDT`)].sort()); // diagnostics repliés : rien n'est lu pour eux
    else if (view === "choix") { expect(screen.getByTestId("choix-actif")).toHaveTextContent("Quel actif ouvrir ?"); expect([...new Set(urls())]).toEqual([TAPE + "assets"]); } // aucun actif ouvert d'office
    else if (view === "traders") expect(new Set(urls().map(url => url.split("?")[0]))).toEqual(new Set(["live", "traders"].map(name => `/api/operator/v1/market/tape/${name}`)));
    else if (view in TAPE_VIEWS) expect([...new Set(urls().map(url => url.replace(/\?.*$/, "")))].sort()).toEqual([...SHOWN[view] === "derives" || view === "derives" ? [CANDLES_API.replace(/\?.*$/, "")] : [], ...TAPE_VIEWS[view].map(name => TAPE + name)]); // ici les dérivés sont en panne : seuls les prix sont lus en plus
    else expect([...new Set(urls())]).toEqual([CONTEXT_API]);
  });

  it("shows five tabs, one mounted view and no demo value without a source", async () => {
    at(MARKET);
    render(<App />);
    const tabs = within(screen.getByRole("navigation", { name: "Vues du marché" }));
    expect(tabs.getByRole("link", { name: "Radar" })).toHaveAttribute("aria-current", "page");
    expect(tabs.getAllByRole("link").map(link => link.textContent)).toEqual(["Radar", "Market Pulse", "Dérivés", "Traders", "Exchanges"]);
    expect(await screen.findByText("Classement indisponible")).toBeInTheDocument();
    expect(screen.queryByText("DÉMO")).toBeNull();
    expect(screen.queryByText(/USDT$/)).toBeNull();
    fireEvent.click(tabs.getByRole("link", { name: "Market Pulse" }));
    await waitFor(() => expect(window.location.pathname).toBe(PULSE));
    expect(screen.queryByTestId("scanner-radar")).toBeNull();
    expect(await screen.findByText("Market Pulse indisponible")).toBeInTheDocument();
    await settle();
    expect([...new Set(urls())].sort()).toEqual([CHAIN_API, CONTEXT_API, RADAR_API, PULSE_API + "?interval=5m&weights=equal", PILOTE_API].sort());
    fireEvent.click(tabs.getByRole("link", { name: "Radar" }));
    expect(await screen.findByText(/^Historique indisponible/)).toBeInTheDocument();
    expect(screen.queryByTestId("pulse")).toBeNull();
    // 2026-12-26 (décision Mathieu) : un seul bloc, sans sous-onglets ni favoris.
    expect(screen.queryByRole("navigation", { name: "Vues du radar" })).toBeNull();
    expect(screen.queryByText(/favori/i)).toBeNull();
  });

  it("reads the spot universe and the BTC reports only once opened, and stops everything when left", async () => {
    at(MARKET + "/meo");
    render(<App />);
    const fold = await screen.findByText("Univers spot et rapports BTC");
    await settle();
    expect(urls().some(url => /meo\/(live|publications|spot-overview)/.test(url))).toBe(false);
    const box = fold.closest("details")!;
    box.open = true; fireEvent(box, new Event("toggle"));
    await waitFor(() => expect(urls()).toContain("/api/operator/v1/meo/publications"));
    expect(screen.queryByRole("heading", { name: "MEO" })).toBeNull();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Vues du marché" })).getByRole("link", { name: "Radar" }));
    await screen.findByTestId("scanner-radar");
    await settle();
    const count = urls().filter(url => url.includes("/meo/")).length;
    await act(async () => { await new Promise((r) => setTimeout(r, 1300)); });
    expect(urls().filter(url => url.includes("/meo/")).length).toBe(count);
  });

  it("keeps the modules on their own routes and sends the retired /direction/travaux to Système", async () => {
    at("/paper-live/decisions");
    render(<App />);
    await screen.findByTestId("paper-live-shell");
    expect(window.location.pathname).toBe("/paper-live/decisions");
    expect(screen.queryByTestId("market-workspace")).toBeNull();
    cleanup();
    at("/direction/travaux");
    const before = window.history.length;
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe("/paper-live/system"));
    expect(window.history.length).toBe(before);
    expect(screen.queryByTestId("machine-workboard")).toBeNull();
    expect(screen.queryByText("Travaux et roadmap")).toBeNull();
  });

  it("has Accueil and no brand in the top bar; each module keeps its own active state", async () => {
    at("/paper-live/decisions");
    render(<App />);
    await screen.findByTestId("paper-live-shell");
    expect(screen.getByTestId("tab-home")).toHaveAttribute("href", "/accueil");
    // 2026-12-25 (décision Mathieu) : ni nom ni logo dans la barre du haut.
    expect(document.querySelector(".app-topbar")!.querySelectorAll("a, img")).toHaveLength(0);
    expect(screen.queryByText(/Crypto AI/)).toBeNull();
    fireEvent.click(screen.getByTestId("tab-market"));
    await waitFor(() => expect(window.location.pathname.replace(/\/$/, "")).toBe(MARKET));
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir les modules" }));
    expect(screen.getByTestId("tab-market")).toHaveAttribute("aria-current", "page");
    expect(urls().some((u) => u.includes("/burn-in"))).toBe(false);
  });

  it("a swipe to the right opens the domains, a swipe to the left, the cross or a tap outside closes them; a chart keeps its own gesture", async () => {
    at(MARKET);
    render(<App />);
    const main = await screen.findByTestId("scanner-radar"), side = document.getElementById("module-sidebar")!;
    const swipe = (target: Element, from: number, to: number, down = 0) => {
      fireEvent.touchStart(target, { touches: [{ clientX: from, clientY: 300 }], changedTouches: [{ clientX: from, clientY: 300 }] });
      fireEvent.touchEnd(target, { touches: [], changedTouches: [{ clientX: to, clientY: 300 + down }] });
    };
    swipe(main, 380, 500, 200); expect(side).not.toHaveClass("is-open"); // défilement
    swipe(main, 10, 200); swipe(main, window.innerWidth - 5, 400); expect(side).not.toHaveClass("is-open"); // bords : geste Retour d'Android
    swipe(main, 380, 500); expect(side).toHaveClass("is-open");
    swipe(main, 500, 380); expect(side).not.toHaveClass("is-open");
    swipe(main, 380, 500); fireEvent.click(document.querySelector(".domain-veil")!); expect(side).not.toHaveClass("is-open");
    swipe(main, 380, 500); fireEvent.click(screen.getByRole("button", { name: "Fermer la liste" })); expect(side).not.toHaveClass("is-open");
    const chart = document.createElement("div"); chart.className = "mk-chart"; main.append(chart);
    swipe(chart, 380, 500); expect(side).not.toHaveClass("is-open");
    chart.remove();
    // Le graphique commun vit dans son propre arbre : vu d'ici, le geste vient de son hôte.
    const studies = document.createElement("div"); studies.className = "mk-studies"; main.append(studies);
    swipe(studies, 380, 500); expect(side).not.toHaveClass("is-open");
    studies.remove();
  });
});

describe("Archived Scanner (component kept out of the navigation)", () => {
  it("documents the parameter priority after the Scanner refonte (Intraday retired)", () => {
    const p = (q: string) => marketProduct(new URLSearchParams(q));
    expect(p("")).toBe("spot");
    expect(p("radar=0")).toBe("spot");
    expect(p("intraday=1")).toBe("spot");
    expect(p("product=intraday")).toBe("spot");
    expect(p("product=live")).toBe("spot");
    expect(p("product=spot-radar")).toBe("spot-radar");
    expect(p("product=autre")).toBe("spot");
  });

  it.each([RADAR + "?radar=0", RADAR + "?product=intraday", RADAR + "?product=live", RADAR + "?radar=0&intraday=1"])(
    "drops the obsolete parameters of %s with replace", async (from) => {
      at(from);
      const before = window.history.length;
      render(<ArchivedScanner />);
      await waitFor(() => expect(where()).toBe(RADAR));
      expect(window.history.length).toBe(before);
      expect(screen.getByRole("button", { name: "Moniteur de marché" })).toHaveAttribute("aria-pressed", "true");
      await waitFor(() => expect(families()).toEqual(["scanner-universe", "spot-radar"]));
    });

  it("switches products without new history entries", async () => {
    at(RADAR);
    render(<ArchivedScanner />);
    await screen.findByRole("heading", { name: "Moniteur de marché" });
    expect(within(screen.getByRole("group", { name: "Produit du scanner" })).getAllByRole("button").map((b) => b.textContent)).toEqual(["Moniteur de marché", "Radar Spot", "Radar de signaux · Démo"]);
    const before = window.history.length;
    fireEvent.click(screen.getByRole("button", { name: "Radar Spot" }));
    await waitFor(() => expect(where()).toBe(RADAR + "?product=spot-radar"));
    expect(window.history.length).toBe(before);
    fireEvent.click(screen.getByRole("button", { name: "Moniteur de marché" }));
    await waitFor(() => expect(where()).toBe(RADAR));
    expect(families()).not.toContain("market");
  });

  it("keeps the Radar detail dialog without history entry, closes it with Escape and restores focus", async () => {
    at(RADAR);
    render(<ArchivedScanner />);
    const bubble = await screen.findByRole("button", { name: /^BTC\/USDT$/ }, { timeout: 5000 });
    const before = window.history.length;
    bubble.focus();
    fireEvent.click(bubble);
    const dialog = await screen.findByRole("dialog");
    expect(window.history.length).toBe(before);
    expect(where()).toBe(RADAR);
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(bubble);
  });
});
