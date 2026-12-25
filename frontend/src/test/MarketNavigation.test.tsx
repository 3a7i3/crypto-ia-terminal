// Market navigation. EX-MKT-04 (2026-12-24, décision Mathieu) : Marché s'ouvre sur le Scanner Radar, avec
// Microstructure en second onglet ; le Terminal MEO reste joignable à /meo, en diagnostic secondaire.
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
const TAPE = "/api/operator/v1/market/tape/";
const TAPE_VIEWS: Record<string, string[]> = { footprint: ["footprint", "live"], derives: ["derivatives", "live"], exchanges: ["live", "venues"] };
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

const MICRO = MARKET + "/microstructure/BTC_USDT";
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
describe("Market = Scanner Radar and Microstructure, MEO as a diagnostic", () => {
  it.each([
    ["", MARKET, "scanner"], ["/", MARKET, "scanner"], ["/radar", MARKET, "scanner"], ["/radar?product=spot-radar", MARKET, "scanner"],
    ["/inconnue", MARKET, "scanner"], ["/historique", MARKET + "/historique", "historique"], ["/traders", MARKET + "/traders", "traders"], ["/footprint", MARKET + "/footprint/BTC_USDT", "footprint"], ["/derives", MARKET + "/derives/BTC_USDT", "derives"],
    ["/exchanges/..%2F", MARKET + "/exchanges/BTC_USDT", "exchanges"], ["/lmi", MICRO, "microstructure"], ["/microstructure", MICRO, "microstructure"],
    ["/microstructure/..%2F", MICRO, "microstructure"], ["/meo", MARKET + "/meo", "meo"], ["/venues", MARKET + "/meo", "meo"], ["/flow", MARKET + "/meo", "meo"],
  ])("sends /paper-live/market%s to its view, reads only that view and adds no history entry", async (slug, target, view) => {
    at(MARKET + slug);
    const before = window.history.length;
    render(<App />);
    await waitFor(() => expect(screen.getByTestId("market-panel")).toHaveAttribute("data-market-view", view));
    await waitFor(() => expect(window.location.pathname.replace(/\/$/, "")).toBe(target));
    expect(window.history.length).toBe(before);
    await settle();
    if (view === "scanner") expect([...new Set(urls())]).toEqual([RADAR_API]);
    else if (view === "microstructure") expect([...new Set(urls())].sort()).toEqual([CANDLES_API, CONTEXT_API, RADAR_API, TAPE + "micro?interval=5m&source=ALL&symbol=BTC_USDT"]); // le classement sert à la liste des paires
    else if (view === "traders") expect(new Set(urls().map(url => url.split("?")[0]))).toEqual(new Set(["live", "traders"].map(name => `/api/operator/v1/market/tape/${name}`)));
    else if (view in TAPE_VIEWS) expect([...new Set(urls().map(url => url.replace(/\?.*$/, "")))].sort()).toEqual(TAPE_VIEWS[view].map(name => TAPE + name))
    else if (view === "historique") expect([...new Set(urls())]).toEqual([CONTEXT_API]);
    else expect([...new Set(urls())].sort()).toEqual(["/api/operator/v1/meo/live", "/api/operator/v1/meo/perp-depth?contract=3", "/api/operator/v1/meo/publications", "/api/operator/v1/meo/spot-overview"]);
  });

  it("shows six tabs, one mounted view and no demo value without a source", async () => {
    at(MARKET);
    render(<App />);
    const tabs = within(screen.getByRole("navigation", { name: "Vues du marché" }));
    expect(tabs.getByRole("link", { name: "Radar" })).toHaveAttribute("aria-current", "page");
    expect(tabs.getAllByRole("link").map(link => link.textContent)).toEqual(["Radar", "Microstructure", "Footprint", "Dérivés", "Traders", "Exchanges"]);
    expect(await screen.findByText("Classement indisponible")).toBeInTheDocument();
    expect(screen.queryByText("DÉMO")).toBeNull();
    expect(screen.queryByText(/USDT$/)).toBeNull();
    fireEvent.click(tabs.getByRole("link", { name: "Microstructure" }));
    await waitFor(() => expect(window.location.pathname).toBe(MICRO));
    expect(screen.queryByTestId("scanner-radar")).toBeNull();
    expect(await screen.findByText("Bougies indisponibles")).toBeInTheDocument();
    await settle();
    expect([...new Set(urls())].sort()).toEqual([CANDLES_API, CONTEXT_API, RADAR_API, TAPE + "micro?interval=5m&source=ALL&symbol=BTC_USDT"]);
    fireEvent.click(tabs.getByRole("link", { name: "Radar" }));
    const sub = within(screen.getByRole("navigation", { name: "Vues du radar" }));
    fireEvent.click(sub.getByRole("link", { name: "Historique" }));
    expect(await screen.findByText("Historique indisponible")).toBeInTheDocument();
    expect(screen.queryByTestId("microstructure")).toBeNull();
    expect(sub.getByRole("link", { name: "Historique" })).toHaveAttribute("aria-current", "page");
    expect(sub.getByRole("link", { name: "Classement" })).not.toHaveAttribute("aria-current");
  });

  it("stops the MEO collection when its diagnostic is left", async () => {
    at(MARKET + "/meo");
    render(<App />);
    fireEvent.click(await screen.findByRole("link", { name: "← Scanner Radar" }));
    await screen.findByTestId("scanner-radar");
    await settle();
    const count = urls().length;
    await act(async () => { await new Promise((r) => setTimeout(r, 1300)); });
    expect(urls().length).toBe(count);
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

  it("points Accueil at the machine view, without a brand in the top bar; each tab keeps its own active state", async () => {
    at("/paper-live/decisions");
    render(<App />);
    await screen.findByTestId("paper-live-shell");
    const nav = screen.getByRole("navigation", { name: "Modules de la machine" });
    const home = within(nav).getByRole("link", { name: "Accueil" });
    expect(home).toHaveAttribute("href", "/paper-live/overview");
    // 2026-12-25 (décision Mathieu) : ni nom ni logo dans la barre du haut ; l'Accueil s'ouvre par le menu.
    const topbar = document.querySelector(".app-topbar")!;
    expect(topbar.querySelectorAll("a, img")).toHaveLength(0);
    expect(screen.queryByText(/Crypto AI/)).toBeNull();
    fireEvent.click(home);
    await waitFor(() => expect(window.location.pathname).toBe("/paper-live/overview"));
    expect(home).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-market")).not.toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByTestId("tab-market"));
    await waitFor(() => expect(window.location.pathname.replace(/\/$/, "")).toBe(MARKET));
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir les modules" }));
    expect(screen.getByTestId("tab-market")).toHaveAttribute("aria-current", "page");
    expect(urls().some((u) => u.includes("/burn-in"))).toBe(false);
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
    const bubble = await screen.findByRole("button", { name: /^BTC\/USDT$/ });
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
