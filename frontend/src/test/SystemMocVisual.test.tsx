import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { baseSnapshot } from "./fixtures";
import {
  PRODUCTION_AGENTS,
  countDisplayStates,
  displayStateOf,
  type ProductionAgentState,
} from "../agents/liveAgents";
import { AgentStateDonut, GeneralAgentsPanel } from "../views/GeneralAgentsView";
import { MocVisualLabPanel } from "../views/MocVisualLab";
import evidence from "../demo/mocVisualLab-rv05-synthetic.json";

const response = (body: unknown, status = 200) =>
  ({ ok: status === 200, status, json: async () => body }) as Response;

const verdict = (light: "GREEN" | "RED" | "GRAY", label: string) => ({
  light,
  label,
  reason: "motif serveur",
  last_proof_at_utc: light === "GRAY" ? null : "2026-12-06T12:00:00Z",
});

const rows = (): ProductionAgentState[] =>
  [
    verdict("GREEN", "Actif"),
    verdict("RED", "Inactif · fin normale"),
    verdict("RED", "Inactif · échec"),
  ].map((v, i) => ({
    agent: PRODUCTION_AGENTS[i],
    verdict: v,
    state: { status: "LOADING" },
    display: displayStateOf(v),
    mission: null,
  }));

describe("Agents généraux — classement d'affichage", () => {
  it("garde le verdict serveur et sépare fin normale, échec et non attesté", () => {
    expect(displayStateOf(verdict("GREEN", "Actif"))).toBe("ACTIVE");
    expect(displayStateOf(verdict("RED", "Inactif · fin normale"))).toBe("DONE");
    expect(displayStateOf(verdict("RED", "Inactif · échec"))).toBe("FAILED");
    expect(displayStateOf(verdict("RED", "Inactif · fin normale · aucune mission depuis plus de 36 h"))).toBe("FAILED");
    expect(displayStateOf(verdict("GRAY", "Non attesté"))).toBe("UNATTESTED");
  });

  it("le graphique circulaire compte exactement les agents par état", () => {
    const counts = countDisplayStates(rows());
    expect(counts).toEqual({ ACTIVE: 1, DONE: 1, FAILED: 1, UNATTESTED: 0 });
    render(<AgentStateDonut counts={counts} />);
    expect(screen.getByRole("img", { name: /3 agents/ })).toBeInTheDocument();
    expect(screen.getByTestId("agent-donut-ACTIVE")).toHaveTextContent("1");
    expect(screen.getByTestId("agent-donut-UNATTESTED")).toHaveTextContent("0");
    expect(document.querySelectorAll("circle[data-state]")).toHaveLength(3);
  });

  it("affiche les trois agents en production avec leur voyant serveur, sans bouton d'action", () => {
    render(<GeneralAgentsPanel rows={rows()} connected />);
    for (const a of PRODUCTION_AGENTS) {
      expect(screen.getByTestId(`general-agent-${a.identity.id}`)).toBeInTheDocument();
    }
    expect(screen.getByTestId("general-agent-market-observer")).toHaveTextContent("Vert · Actif");
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("affiche les rapports live dans une console style terminal Windows, sans saisie", () => {
    const withHistory = rows().map((r) => ({
      ...r,
      history: { status: "OK" as const, connection: "ABSENT", connection_reason: null, total: 0, items: [] },
    }));
    render(<GeneralAgentsPanel rows={withHistory} connected />);
    const consoles = screen.getAllByTestId("miniterm-win");
    expect(consoles).toHaveLength(3);
    expect(consoles[0]).toHaveTextContent("PS C:\\cat\\agents\\market-observer>");
    expect(consoles[0]).toHaveTextContent("Aucun rapport pour l'instant");
    expect(document.querySelectorAll(".miniterm-win input, .miniterm-win textarea, .miniterm-win button")).toHaveLength(0);
  });

  it("sans lecture branchée, tout reste gris et le dit", () => {
    const gray = rows().map((r) => ({ ...r, verdict: verdict("GRAY", "Non attesté"), display: "UNATTESTED" as const }));
    render(<GeneralAgentsPanel rows={gray} connected={false} />);
    expect(screen.getByTestId("general-agents-not-connected")).toBeInTheDocument();
    expect(screen.getByTestId("agent-donut-UNATTESTED")).toHaveTextContent("3");
  });
});

describe("MOC Visual Lab", () => {
  it("annonce SYNTHETIC, garde la provenance et ouvre les six espaces", () => {
    render(<MocVisualLabPanel rows={rows()} connected />);
    expect(screen.getByTestId("moc-synthetic-banner")).toHaveTextContent("SYNTHETIC");
    expect(screen.getByTestId("moc-reference")).toHaveTextContent("8e388c5c35a1ce3b1d4cf7481f98f0b1dc91392b");
    expect(screen.getByTestId("moc-reference")).toHaveTextContent("BLOCKED");
    const spaces = within(screen.getByTestId("moc-spaces")).getAllByRole("button");
    expect(spaces.map((b) => b.textContent)).toEqual([
      "Architecture",
      "Centre MOC",
      "Observateurs",
      "Interruptions",
      "Mémoire MEO",
      "Expert Agent",
    ]);
    fireEvent.click(spaces[1]);
    expect(screen.getByText("68/68")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Étape suivante" }));
    expect(screen.getByRole("status")).toHaveTextContent("Étape 2 / 6");
  });

  it("montre les agents réels dans Observateurs, séparés de l'aperçu SYNTHETIC", () => {
    render(<MocVisualLabPanel rows={rows()} connected />);
    fireEvent.click(within(screen.getByTestId("moc-spaces")).getByRole("button", { name: "Observateurs" }));
    const live = screen.getByTestId("moc-production-agents");
    expect(live).toHaveTextContent("données réelles");
    expect(within(live).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByTestId("moc-live-data-provenance-auditor")).toHaveTextContent("Fin normale");
    fireEvent.click(screen.getByRole("button", { name: "A06" }));
    expect(screen.getByText("Ouvrir le rapport SYNTHETIC validé")).toBeInTheDocument();
  });

  it("la fixture est la copie déclarée SYNTHETIC du bloc #evidence", () => {
    expect(evidence._provenance.evidence_kind).toBe("SYNTHETIC");
    expect(evidence._provenance.evidence_commit_on_github).toBe(false);
    expect(evidence.tests).toHaveLength(68);
    expect(Object.keys(evidence.reports).sort()).toEqual(["A02", "A06"]);
  });
});

describe("Domaine Système — État de la machine", () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    fetchMock = vi.fn().mockResolvedValue(response(baseSnapshot()));
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("Système = placard d'outils (chaîne, machine, données ; agents retirés), en GET seulement", async () => {
    window.history.replaceState({}, "", "/paper-live/system/moc");
    render(<App />);
    await screen.findByTestId("system-overview");
    expect(screen.queryByTestId("general-agents")).toBeNull();
    // Les anciens liens /system/agents et /system/moc reviennent sur la page unique.
    await waitFor(() => expect(window.location.pathname).toBe("/paper-live/system"));
    expect(screen.queryByTestId("system-subnav")).toBeNull();
    expect(screen.queryByTestId("moc-visual-lab")).toBeNull();
    expect(screen.queryByText("Vue machine")).toBeNull();
    // SYS-04 : la synthèse commune en tête ; le placard ne monte ses outils qu'une fois ouvert.
    expect(screen.getByTestId("sys-header")).toBeInTheDocument();
    expect(screen.queryByTestId("host-capacity")).toBeNull();
    const placard = screen.getByTestId("fold-services");
    placard.setAttribute("open", ""); fireEvent(placard, new Event("toggle"));
    expect(await screen.findByTestId("host-capacity")).toBeInTheDocument();
    expect(screen.getByText(/^Placard à outils/)).toBeInTheDocument();
    expect(screen.getByTestId("tab-system")).toHaveClass("is-active");
    for (const call of fetchMock.mock.calls) {
      const init = call[1] as RequestInit | undefined;
      expect((init?.method ?? "GET").toUpperCase()).toBe("GET");
    }
  });

  it("MOC reste hors du Marché : aucun onglet MOC dans le Terminal MEO", async () => {
    window.history.replaceState({}, "", "/paper-live/market/meo");
    render(<App />);
    await screen.findByTestId("market-workspace");
    expect(screen.queryByTestId("moc-visual-lab")).toBeNull();
    expect(screen.queryByTestId("system-subnav")).toBeNull();
  });
});
