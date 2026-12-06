// ── Agents généraux en production — lecture des verdicts serveur ──────────
//
// Les trois agents d'observation qui tournent sur la VM agents et dont l'API
// opérateur expose la preuve d'invocation en GET. Ce module ne lance, n'arrête
// ni ne programme aucun agent : il lit le verdict publié par le serveur et le
// classe pour l'affichage. Un verdict absent ou illisible reste « Non attesté ».

import {
  DPA_IDENTITY,
  EXPECTED_IDENTITY,
  INVOCATION_FLAG_ON,
  MARKET_OBSERVER_IDENTITY,
  invocationUrl,
  useInvocationEvidence,
  type ExpectedIdentity,
  type PollState,
} from "./invocationEvidence";
import { AGENT_REGISTRY, type ActivityVerdict } from "./agentRegistry";
import { useInvocationHistory, type HistoryState } from "./invocationHistory";
import { useExpertReviews, type ExpertState } from "./expertReviews";

export interface ProductionAgent {
  identity: ExpectedIdentity;
  title: string;
  role: string;
  host: string;
  rhythm: string;
}

/** Ordre fixe : l'ordre des hooks reste stable. */
export const PRODUCTION_AGENTS: readonly ProductionAgent[] = [
  {
    identity: MARKET_OBSERVER_IDENTITY,
    title: "Market Observer",
    role: "Surveille la fraîcheur et la cohérence des données de marché publiées.",
    host: "VM agents",
    rhythm: "toutes les 10 min",
  },
  {
    identity: DPA_IDENTITY,
    title: "Data Provenance Auditor",
    role: "Audite provenance, schémas, fraîcheur et traçabilité des datasets.",
    host: "VM agents",
    rhythm: "à chaque commit de main et une fois par jour",
  },
  {
    identity: EXPECTED_IDENTITY,
    title: "Repository Cartographer",
    role: "Cartographie le dépôt et signale les écarts de structure.",
    host: "VM agents",
    rhythm: "à chaque commit de main et une fois par jour",
  },
];

/** Catégories d'affichage, dérivées du voyant et du libellé publiés par le serveur. */
export type AgentDisplayState = "ACTIVE" | "DONE" | "FAILED" | "UNATTESTED";

export const DISPLAY_STATE_ORDER: readonly AgentDisplayState[] = ["ACTIVE", "DONE", "FAILED", "UNATTESTED"];

export const DISPLAY_STATE_LABEL: Record<AgentDisplayState, string> = {
  ACTIVE: "Actif",
  DONE: "Fin normale",
  FAILED: "Échec ou retard",
  UNATTESTED: "Non attesté",
};

export function displayStateOf(verdict: ActivityVerdict): AgentDisplayState {
  if (verdict.light === "GREEN") return "ACTIVE";
  if (verdict.light === "GRAY") return "UNATTESTED";
  // RED : « Inactif · fin normale » ou « Inactif · échec » (invocation_reader).
  const normal = verdict.label.includes("fin normale") && !verdict.label.includes("36 h");
  return normal ? "DONE" : "FAILED";
}

export interface ProductionAgentState {
  agent: ProductionAgent;
  verdict: ActivityVerdict;
  state: PollState;
  display: AgentDisplayState;
  mission: string | null;
  /** Historique des rapports (GET …/history) ; absent dans les rendus de test sans lecture. */
  history?: HistoryState;
  /** Avis de l'Expert Agent (GET …/expert-reviews) ; absent dans les rendus de test sans lecture. */
  expert?: ExpertState;
}

const HISTORY_DISABLED: HistoryState = { status: "UNREACHABLE", reason: "lecture des rapports désactivée dans cette version" };

const missionOf = (id: string) => AGENT_REGISTRY.agents.find((a) => a.id === id)?.mission ?? null;

function useOne(agent: ProductionAgent, pollMs?: number): ProductionAgentState {
  const { verdict, state } = useInvocationEvidence(INVOCATION_FLAG_ON, { pollMs, agent: agent.identity });
  const live = useInvocationHistory(INVOCATION_FLAG_ON, pollMs, `${invocationUrl(agent.identity.id)}/history`);
  const history = INVOCATION_FLAG_ON ? live : HISTORY_DISABLED;
  const expert = useExpertReviews(INVOCATION_FLAG_ON, agent.identity.id, pollMs);
  return { agent, verdict, state, display: displayStateOf(verdict), mission: missionOf(agent.identity.id), history, expert };
}

export function useProductionAgents(pollMs?: number): ProductionAgentState[] {
  const a = useOne(PRODUCTION_AGENTS[0], pollMs);
  const b = useOne(PRODUCTION_AGENTS[1], pollMs);
  const c = useOne(PRODUCTION_AGENTS[2], pollMs);
  return [a, b, c];
}

export function countDisplayStates(rows: { display: AgentDisplayState }[]): Record<AgentDisplayState, number> {
  const out: Record<AgentDisplayState, number> = { ACTIVE: 0, DONE: 0, FAILED: 0, UNATTESTED: 0 };
  rows.forEach((r) => (out[r.display] += 1));
  return out;
}
