import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PRODUCTION_AGENTS, displayStateOf, type ProductionAgentState } from "../agents/liveAgents";
import {
  EXPERT_CONTRACT,
  ExpertReviewBlock,
  expertReviewsUrl,
  latestReview,
  parseExpertReviews,
  type ExpertState,
} from "../agents/expertReviews";
import { GeneralAgentsPanel } from "../views/GeneralAgentsView";
import { MocVisualLabPanel } from "../views/MocVisualLab";

const summary = (verdict: string, extra: Record<string, unknown> = {}) => ({
  published_utc: "2026-12-06T20:40:30Z",
  verdict,
  lecture: ["market-observer · cycle 20261206T204300 · avis À surveiller.", "Nouveau constat ROW_STALE [WARN] : lignes anciennes."],
  rules: [
    { rule: "E1", outcome: "OK", text: "Enveloppe scellée valide, identité conforme." },
    { rule: "E4", outcome: "WARN", text: "Constats : 1 nouveau(x), 0 connu(s), 0 résolu(s)." },
  ],
  reviewed: { file: "20261206T204300Z_00.json", started_utc: "2026-12-06T20:43:00Z", result_status: "COMPLETE" },
  findings: { new: 1, known: 0, resolved: 0 },
  unknowns: { new: 0, known: 0, resolved: 0 },
  metrics_changed: [],
  ...extra,
});

const body = (items: unknown[], extra: Record<string, unknown> = {}) => ({
  contract: EXPERT_CONTRACT,
  connection: "AVAILABLE",
  total: items.length,
  pending_cycles: 0,
  items,
  ...extra,
});

describe("Avis de l'Expert Agent — lecture", () => {
  it("lit l'URL GET de chaque agent", () => {
    expect(expertReviewsUrl("market-observer")).toMatch(/\/agent-invocations\/market-observer\/expert-reviews$/);
  });

  it("garde l'avis serveur et refuse un contrat inconnu", () => {
    const s = parseExpertReviews(body([{ verdict: "VALID", reason: "ok", summary: summary("A_SURVEILLER") }]));
    expect(s.status).toBe("OK");
    expect(latestReview(s)?.verdict).toBe("A_SURVEILLER");
    expect(parseExpertReviews({ ...body([]), contract: "autre" }).status).toBe("UNREACHABLE");
  });

  it("une panne de lecture n'est jamais « aucun avis »", () => {
    expect(parseExpertReviews(body([], { connection: "ACCESS_DENIED", connection_reason: "accès refusé" }))).toEqual({
      status: "UNREACHABLE",
      reason: "accès refusé",
    });
    expect(parseExpertReviews(body([], { connection: "ABSENT", pending_cycles: 2 }))).toEqual({
      status: "NONE",
      reason: "aucun avis publié pour l’instant",
      pending: 2,
    });
  });

  it("un avis invalide reste visible comme tel et n'est jamais présenté comme RAS", () => {
    const s = parseExpertReviews(body([{ verdict: "INVALID", reason: "empreinte du contenu altérée", summary: summary("RAS") }]));
    expect(latestReview(s)).toBeNull();
    render(<ExpertReviewBlock state={s} />);
    expect(screen.getByTestId("expert-review-invalid")).toHaveTextContent("INVALID : empreinte du contenu altérée");
    expect(screen.getByTestId("expert-verdict")).toHaveTextContent("Non attesté");
  });

  it("affiche l'avis, ses phrases et ses règles, sans aucune action", () => {
    const s = parseExpertReviews(body([{ verdict: "VALID", reason: "ok", summary: summary("ANOMALIE") }], { pending_cycles: 1 }));
    render(<ExpertReviewBlock state={s} />);
    const block = screen.getByTestId("expert-review");
    expect(block).toHaveAttribute("data-verdict", "ANOMALIE");
    expect(screen.getByTestId("expert-verdict")).toHaveTextContent("Anomalie");
    expect(block).toHaveTextContent("Nouveau constat ROW_STALE");
    expect(block).toHaveTextContent("1 cycle(s) en attente");
    expect(within(block).queryAllByRole("button")).toHaveLength(0);
    expect(block.querySelectorAll("input, textarea, form")).toHaveLength(0);
  });
});

const withExpert = (expert: ExpertState[]): ProductionAgentState[] =>
  PRODUCTION_AGENTS.map((agent, i) => {
    const v = { light: "RED" as const, label: "Inactif · fin normale", reason: "motif", last_proof_at_utc: "2026-12-06T20:43:00Z" };
    return { agent, verdict: v, state: { status: "LOADING" }, display: displayStateOf(v), mission: null, expert: expert[i] };
  });

describe("Avis de l'Expert Agent — Système", () => {
  const ok = parseExpertReviews(body([{ verdict: "VALID", reason: "ok", summary: summary("RAS") }]));
  const states: ExpertState[] = [ok, { status: "NONE", reason: "aucun avis publié pour l’instant", pending: 3 }, { status: "UNREACHABLE", reason: "HTTP 503" }];

  it("Agents généraux : un bloc d'avis par agent et la carte Expert Agent", () => {
    render(<GeneralAgentsPanel rows={withExpert(states)} connected />);
    const blocks = screen.getAllByTestId("expert-review");
    expect(blocks.map((b) => b.getAttribute("data-verdict"))).toEqual(["RAS", "NONE", "UNATTESTED"]);
    expect(blocks[2]).toHaveTextContent("Non attesté · HTTP 503");
    const card = screen.getByTestId("expert-agent-card");
    expect(screen.getByTestId("expert-agent-latest")).toHaveTextContent("2026-12-06T20:40:30Z");
    expect(screen.getByTestId("expert-agent-pending")).toHaveTextContent("Inconnu"); // une lecture en échec : pas de total inventé
    expect(card).toHaveTextContent("1 lecture(s) en échec");
  });

  it("MOC Visual : avis réels au-dessus de la démo SYNTHETIC", () => {
    render(<MocVisualLabPanel rows={withExpert(states)} connected />);
    fireEvent.click(within(screen.getByTestId("moc-spaces")).getByRole("button", { name: "Expert Agent" }));
    const live = screen.getByTestId("moc-expert-live");
    expect(within(live).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByTestId("moc-expert-market-observer")).toHaveTextContent("RAS");
    expect(screen.getByTestId("moc-expert-repository-cartographer")).toHaveTextContent("Non attesté");
    expect(screen.getByText(/démonstration SYNTHETIC/)).toBeInTheDocument();
  });
});


describe("Expert Agent · périmètre MEO dans Agents généraux", () => {
  it("shows the MEO slice review inside the expert card with M1–M5 rules", () => {
    const meo: ExpertState = { status: "OK", total: 1, pending: 2, items: [{ verdict: "VALID", reason: null, summary: {
      ...summary("RAS"),
      lecture: ["MEO BTC/USDT · tranche 20261206T221500Z · avis RAS.", "Tranche complète et conforme, rien de nouveau dans la chaîne MEO."],
      rules: [{ rule: "M1", outcome: "OK", text: "5 publication(s) conformes (identité, nature REAL, marché)." }],
      reviewed: { file: "20261206T221500Z", started_utc: "2026-12-06T22:15:00Z", result_status: "READ" },
    } as never }] };
    const none: ExpertState = { status: "NONE", reason: "aucun avis publié pour l’instant", pending: 0 };
    const rows = withExpert([none, none, none]);
    render(<GeneralAgentsPanel rows={rows} connected meo={meo} />);
    const card = screen.getByTestId("expert-agent-card");
    expect(card).toHaveTextContent("Avis sur les tranches MEO");
    expect(card).toHaveTextContent("Règles appliquées (M1–M5)");
    expect(card).toHaveTextContent("2 tranche(s) en attente");
    expect(card).toHaveTextContent("tranches MEO : 5 min");
    expect(card).toHaveTextContent("Avis publiés");
  });
});
