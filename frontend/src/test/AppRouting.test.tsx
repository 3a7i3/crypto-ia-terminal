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
  it("opens Marché with five modules and one primary navigation", async () => {
    render(<App />);
    await screen.findByTestId("scanner-radar");
    // 2026-12-26 (décision Mathieu) : l'Accueil est supprimé, l'application s'ouvre sur Marché.
    expect(window.location.pathname).toBe("/paper-live/market");
    expect(screen.queryByTestId("module-home")).toBeNull();
    const primary = screen.getAllByRole("navigation", { name: "Modules de la machine" });
    expect(primary).toHaveLength(1);
    expect(within(primary[0]).getAllByRole("link").map(link => link.textContent)).toEqual(["Marché", "Pilote", "Positions", "Wallet", "Système"]);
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
  it("home reads four sources, shares canonical metadata and never requests burn-in", async () => {
    render(<App />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    const urls = fetchMock.mock.calls.map((call) => String(call[0]));
    expect(urls.length).toBeGreaterThan(0);
    // 2026-12-26: the home is the Radar: its ranking and history, the chain health and the Pilote state only.
    expect(urls.every((url) => ["/api/operator/v1/chain-health", "/api/operator/v1/pilote/state", "/api/operator/v1/market/scanner-radar", "/api/operator/v1/market/context"].includes(url))).toBe(true);
    expect(urls).not.toContain("/api/operator/v1/burn-in");
    expect(urls).not.toContain("/api/operator/v1/snapshot");
    expect(urls).not.toContain("/api/operator/v1/market");
    expect(screen.getByTestId("scanner-radar")).not.toHaveTextContent(
      "Capital disponible",
    );
  });
  it("keeps four source owners when StrictMode repeats development mount effects", async () => {
    const { StrictMode } = await import("react");
    render(<StrictMode><App /></StrictMode>);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    const urls = fetchMock.mock.calls.map(call => String(call[0]));
    expect(new Set(urls)).toEqual(new Set(["/api/operator/v1/chain-health", "/api/operator/v1/pilote/state", "/api/operator/v1/market/scanner-radar", "/api/operator/v1/market/context"]));
    for (const url of new Set(urls)) expect(urls.filter(u=>u===url).length).toBeLessThanOrEqual(2);
  });

  // M1-C1 reconciliation (EO-022). Was: a "Décisions" card of the Direction home.
  // Decision D-C5: no Direction home during M1; the home reaches each owned source
  // through the single primary navigation. Preserved: Décisions opens its own route.
  it("opens the owned source from a home card", async () => {
    render(<App />);
    await screen.findByTestId("scanner-radar");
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
    ["/paper-live", "/paper-live/market"],
    ["/paper-live/overview", "/paper-live/market"],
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
