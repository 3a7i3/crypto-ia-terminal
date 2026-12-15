import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { baseSnapshot } from "./fixtures";
const response = (body: unknown, status = 200) =>
  ({ ok: status === 200, status, json: async () => body }) as Response;
describe("Module workspace routing", () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    fetchMock = vi.fn().mockResolvedValue(response(baseSnapshot()));
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());
  // M1-C1 reconciliation (EO-022). Was: "/" opened the six-domain Direction home
  // (ModuleHome, six cards). Decision D-C5: Market stays the home during M1 and
  // the Direction home is not promoted (ModuleHome stays in the sources, unrouted).
  // Preserved: one home, one primary navigation, no scores or burn-in surface.
  it("opens one home with six modules and one primary navigation", async () => {
    render(<App />);
    await screen.findByTestId("home-view");
    // 2026-12-09 (simplification) : l'Accueil est la vue « la machine en un coup d'œil ».
    expect(window.location.pathname).toBe("/paper-live/overview");
    expect(screen.queryByTestId("module-home")).toBeNull();
    const primary = screen.getAllByRole("navigation", { name: "Modules de la machine" });
    expect(primary).toHaveLength(1);
    // Accueil, Marché, Pilote, Positions, Système (Laboratoire hors du menu depuis 2026-12-09).
    expect(within(primary[0]).getAllByRole("link")).toHaveLength(6);
    expect(screen.queryByText("Ordres & Burn-in")).toBeNull();
    expect(screen.queryByTestId("tab-scores")).toBeNull();
  });
  it("preserves Decisions deep links and its single validated source", async () => {
    window.history.replaceState({}, "", "/paper-live/decisions");
    render(<App />);
    await screen.findByTestId("decisions-view");
    expect(screen.getByTestId("paper-live-shell")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/snapshot", {
      method: "GET",
    });
  });
  it("home reads only approved sources, shares canonical metadata and never requests burn-in", async () => {
    render(<App />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    const urls = fetchMock.mock.calls.map((call) => String(call[0]));
    expect(urls.length).toBeGreaterThan(0);
    // 2026-12-09: the home reads the chain health, the Pilote state and the MEO market state only.
    // SYS-04 (2026-12-15): plus, for the shared System synthesis, the BTC 1 h indicators head (2 min),
    // the perp-depth publication (2 min, same URL as the coverage card) and the scanner universe (5 min) and VM capacity (75 s).
    expect(urls.every((url) => ["/api/operator/v1/chain-health", "/api/operator/v1/pilote/state", "/api/operator/v1/meo/perp-depth?contract=3",
      "/api/operator/v1/meo/indicators?asset=BTC&timeframe=1h&group=all", "/api/operator/v1/hosts", "/api/operator/v1/scanner-universe"].includes(url))).toBe(true);
    expect(urls).not.toContain("/api/operator/v1/burn-in");
    expect(urls).not.toContain("/api/operator/v1/snapshot");
    expect(urls).not.toContain("/api/operator/v1/market");
    expect(screen.getByTestId("home-view")).not.toHaveTextContent(
      "Capital disponible",
    );
  });
  it("keeps bounded source reads when StrictMode repeats development mount effects", async () => {
    const { StrictMode } = await import("react");
    render(<StrictMode><App /></StrictMode>);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    const urls = fetchMock.mock.calls.map(call => String(call[0]));
    // SYS-04: chain-health is shared by the System line and the timeline (one reader), indicators feed the synthesis.
    expect(new Set(urls)).toEqual(new Set(["/api/operator/v1/chain-health", "/api/operator/v1/pilote/state", "/api/operator/v1/meo/perp-depth?contract=3",
      "/api/operator/v1/meo/indicators?asset=BTC&timeframe=1h&group=all", "/api/operator/v1/hosts", "/api/operator/v1/scanner-universe"]));
    // perp-depth has two owners (coverage card stream + synthesis head): at most two reads each under StrictMode.
    for (const url of new Set(urls)) expect(urls.filter(u=>u===url).length).toBeLessThanOrEqual(url.includes("perp-depth") ? 4 : 2);
  });

  // M1-C1 reconciliation (EO-022). Was: a "Décisions" card of the Direction home.
  // Decision D-C5: no Direction home during M1; the home reaches each owned source
  // through the single primary navigation. Preserved: Décisions opens its own route.
  it("opens the owned source from a home card", async () => {
    render(<App />);
    await screen.findByTestId("home-view");
    fireEvent.click(
      within(
        screen.getByRole("navigation", { name: "Modules de la machine" }),
      ).getByRole("link", { name: /Pilote/ }),
    );
    await screen.findByTestId("pilote-view");
    expect(window.location.pathname).toBe("/paper-live/pilote");
  });
  // M1-C1 reconciliation (EO-022). Was: obsolete /paper-live and /paper-live/overview
  // -> /direction. Decisions D-C1/D-C5: they land on the canonical Market Radar route.
  // Preserved: obsolete routes redirect and never request burn-in.
  it.each([
    ["/paper-live", "/paper-live/overview"],
    ["/paper-live/burn-in", "/paper-live/portfolio"],
    ["/paper-live/scores", "/paper-live/system"],
  ])("redirects obsolete %s to %s", async (from, to) => {
    window.history.replaceState({}, "", from);
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe(to));
    expect(
      fetchMock.mock.calls.some((call) => String(call[0]).includes("/burn-in")),
    ).toBe(false);
  });
  it("keeps Research non-authoritative and independent", async () => {
    window.history.replaceState({}, "", "/research");
    render(<App />);
    expect(
      screen.getByTestId("research-header-domain-badge"),
    ).toHaveTextContent("RECHERCHE NON AUTORITAIRE");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/research-lab", {
      method: "GET",
    });
    expect(screen.queryByTestId("paper-live-shell")).toBeNull();
  });
  it("unknown routes show their path and never fetch data", () => {
    window.history.replaceState({}, "", "/route-inconnue");
    render(<App />);
    expect(screen.getByTestId("not-found-path")).toHaveTextContent(
      "/route-inconnue",
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
