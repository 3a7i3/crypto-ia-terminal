import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { ChainHealthCard, ChainHealthView } from "../views/ChainHealthCard";
import { validateChainHealth, type ChainHealth } from "../lib/chainHealth";

const response = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
afterEach(() => { vi.unstubAllGlobals(); });

const link = (key: string, status: string, detail: string, age: number | null) =>
  ({ key, label: `Maillon ${key}`, status, detail, observed_at: age === null ? null : "2026-12-08T22:00:00Z", age_s: age });
const fixture = (): ChainHealth => ({
  schema: "cat.operator.chain-health/1", observed_at: "2026-12-08T22:10:00Z",
  links: [
    link("meo_btc", "OK", "12 publications", 300),
    link("meo_live", "LATE", "interrompu : SOURCE_SILENT", 900),
    link("pilote_tick", "DOWN", "dernier passage en échec à l'étape TICK (code 1)", 480),
    link("disks", "UNKNOWN", "HOST_CAPACITY_NOT_CONFIGURED", null),
  ] as ChainHealth["links"],
  stability: { drawdown_pct: 0.42, max_drawdown_pct: 1.5, ticks_24h: { ok: 20, failed: 1 }, ticks_7d: { ok: 150, failed: 3 },
    consecutive_failures: 1, last_failure: { at: "2026-12-08T22:02:40Z", step: "TICK", exit_code: 1 } },
});

describe("STAB-1 chaîne MEO → Pilote", () => {
  it("shows every link with its own state and the stability measure", async () => {
    const body = fixture();
    expect(validateChainHealth(body)).toBe(true);
    const fetchMock = vi.fn().mockResolvedValue(response(body));
    vi.stubGlobal("fetch", fetchMock);
    render(<ChainHealthView />);
    await waitFor(() => expect(screen.getByTestId("chain-meo_btc")).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/chain-health", expect.objectContaining({ method: "GET" }));
    expect(screen.getByTestId("chain-meo_btc").getAttribute("data-status")).toBe("OK");
    expect(screen.getByTestId("chain-meo_live").textContent).toContain("En retard");
    expect(screen.getByTestId("chain-pilote_tick").textContent).toContain("Arrêté");
    expect(screen.getByTestId("chain-disks").textContent).toContain("Inconnu");
    const stab = screen.getByTestId("chain-stability").textContent ?? "";
    expect(stab).toContain("20 réussis · 1 en échec");
    expect(stab).toContain("étape TICK · code 1");
    expect(stab).toContain("1,5 %");
  });

  it("keeps unknown stability values visible as unknown, never as zero", () => {
    const body = fixture();
    body.stability = { drawdown_pct: null, max_drawdown_pct: null, ticks_24h: null, ticks_7d: null, consecutive_failures: null, last_failure: null };
    render(<ChainHealthCard state={{ status: "success", snapshot: body } as never} />);
    const stab = screen.getByTestId("chain-stability").textContent ?? "";
    expect(stab).not.toMatch(/\b0 réussis/);
    expect(stab.match(/inconnu/g)?.length).toBe(6);
  });

  it("refuses malformed payloads", () => {
    const dup = fixture(); dup.links.push(dup.links[0]);
    expect(validateChainHealth(dup)).toBe(false);
    const bad = fixture() as unknown as { links: { status: string }[] }; bad.links[0].status = "GREEN";
    expect(validateChainHealth(bad)).toBe(false);
    // Le ruban live publie des millisecondes (2026-12-10T01:31:55.148Z) : c'est une date valide.
    const ms = fixture(); ms.links[1] = { ...ms.links[1], observed_at: "2026-12-10T01:31:55.148Z" };
    expect(validateChainHealth(ms)).toBe(true);
    const extra = { ...fixture(), verdict: "OK" };
    expect(validateChainHealth(extra)).toBe(false);
  });

  it("reads once per interval, not in a render loop", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response({ error_code: "X" }, false));
    vi.stubGlobal("fetch", fetchMock);
    render(<ChainHealthView />);
    await waitFor(() => expect(screen.getByText("État de la chaîne indisponible")).toBeTruthy());
    await new Promise(r => setTimeout(r, 100));
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows a read failure as unavailable, not as a healthy chain", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({}, false)));
    render(<ChainHealthView />);
    await waitFor(() => expect(screen.getByText("État de la chaîne indisponible")).toBeTruthy());
  });
});
