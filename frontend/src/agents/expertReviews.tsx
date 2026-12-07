// ── Avis de l'Expert Agent (MOC-EXPERT-01) — lecture seule ────────────────
//
// Source : GET /agent-invocations/<agent>/expert-reviews (20 avis les plus récents,
// revalidés par le serveur). L'interface ne recalcule rien : elle affiche l'avis
// publié, ses phrases et ses règles. Un avis invalide reste visible comme tel ;
// une panne de lecture n'est jamais « aucun avis ». Un avis n'active rien.
import React, { useEffect, useState } from "react";
import { invocationUrl } from "./invocationEvidence";

export const EXPERT_CONTRACT = "cat.operator.expert-reviews.v1";
export const EXPERT_POLL_MS = 30_000;

export type ExpertVerdict = "RAS" | "A_SURVEILLER" | "ANOMALIE" | "INDETERMINE";

export const EXPERT_VERDICT_LABEL: Record<ExpertVerdict, string> = {
  RAS: "RAS",
  A_SURVEILLER: "À surveiller",
  ANOMALIE: "Anomalie",
  INDETERMINE: "Indéterminé",
};

export interface ExpertRule {
  rule: string;
  outcome: string;
  text: string;
}

export interface ExpertReview {
  published_utc: string;
  verdict: ExpertVerdict;
  lecture: string[];
  rules: ExpertRule[];
  reviewed: { file: string; started_utc?: string | null; result_status?: string | null; validation?: string } | null;
  findings: { new: number; known: number; resolved: number };
  unknowns: { new: number; known: number; resolved: number };
  metrics_changed: { key: string; previous: unknown; current: unknown }[];
}

export interface ExpertItem {
  verdict: string; // validation serveur de l'avis : VALID, INVALID, UNREADABLE…
  reason: string | null;
  summary: ExpertReview | null;
}

export type ExpertState =
  | { status: "LOADING" }
  | { status: "UNREACHABLE"; reason: string }
  | { status: "NONE"; reason: string; pending: number | null }
  | { status: "OK"; total: number; pending: number | null; items: ExpertItem[] };

const VERDICTS = new Set<string>(Object.keys(EXPERT_VERDICT_LABEL));

function parseReview(s: unknown): ExpertReview | null {
  if (!s || typeof s !== "object") return null;
  const r = s as Record<string, unknown>;
  if (typeof r.verdict !== "string" || !VERDICTS.has(r.verdict) || typeof r.published_utc !== "string") return null;
  const lecture = Array.isArray(r.lecture) ? r.lecture.filter((x): x is string => typeof x === "string") : [];
  const rules = Array.isArray(r.rules)
    ? r.rules.filter(
        (x): x is ExpertRule =>
          !!x && typeof x === "object" && typeof (x as ExpertRule).rule === "string" && typeof (x as ExpertRule).text === "string",
      )
    : [];
  const counts = (v: unknown) => {
    const o = (v && typeof v === "object" ? v : {}) as Record<string, unknown>;
    const n = (k: string) => (typeof o[k] === "number" ? (o[k] as number) : 0);
    return { new: n("new"), known: n("known"), resolved: n("resolved") };
  };
  const reviewed = r.reviewed && typeof r.reviewed === "object" ? (r.reviewed as ExpertReview["reviewed"]) : null;
  return {
    published_utc: r.published_utc,
    verdict: r.verdict as ExpertVerdict,
    lecture,
    rules,
    reviewed,
    findings: counts(r.findings),
    unknowns: counts(r.unknowns),
    metrics_changed: Array.isArray(r.metrics_changed) ? (r.metrics_changed as ExpertReview["metrics_changed"]) : [],
  };
}

export function parseExpertReviews(body: unknown): ExpertState {
  if (!body || typeof body !== "object") return { status: "UNREACHABLE", reason: "réponse illisible" };
  const b = body as Record<string, unknown>;
  if (b.contract !== EXPERT_CONTRACT) return { status: "UNREACHABLE", reason: "contrat inconnu" };
  const pending = typeof b.pending_cycles === "number" ? b.pending_cycles : null;
  if (b.connection === "ABSENT") return { status: "NONE", reason: "aucun avis publié pour l’instant", pending };
  if (b.connection !== "AVAILABLE" || !Array.isArray(b.items))
    return { status: "UNREACHABLE", reason: typeof b.connection_reason === "string" ? b.connection_reason : "lecture impossible" };
  const items: ExpertItem[] = b.items.map((it) => {
    const o = (it && typeof it === "object" ? it : {}) as Record<string, unknown>;
    const summary = o.verdict === "VALID" ? parseReview(o.summary) : null;
    return {
      verdict: typeof o.verdict === "string" ? o.verdict : "UNREADABLE",
      reason: typeof o.reason === "string" ? o.reason : null,
      summary,
    };
  });
  if (items.length === 0) return { status: "NONE", reason: "aucun avis publié pour l’instant", pending };
  return { status: "OK", total: typeof b.total === "number" ? b.total : items.length, pending, items };
}

/** Périmètre 2 de l'expert (É5 V4) : un avis par tranche MEO publiée. */
export const MEO_EXPERT_TARGET = "meo-btc";

export const expertReviewsUrl = (agentId: string) => `${invocationUrl(agentId)}/expert-reviews`;

export function useExpertReviews(enabled: boolean, agentId: string, pollMs = EXPERT_POLL_MS): ExpertState {
  const [state, setState] = useState<ExpertState>(
    enabled ? { status: "LOADING" } : { status: "UNREACHABLE", reason: "lecture désactivée dans cette version" },
  );
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let ctrl: AbortController | null = null;
    const tick = async () => {
      ctrl = new AbortController();
      const guard = setTimeout(() => ctrl?.abort(), 10_000);
      try {
        const res = await fetch(expertReviewsUrl(agentId), { cache: "no-store", signal: ctrl.signal });
        const next = res.ok ? parseExpertReviews(await res.json()) : ({ status: "UNREACHABLE", reason: `HTTP ${res.status}` } as const);
        if (alive) setState(next);
      } catch {
        if (alive) setState({ status: "UNREACHABLE", reason: "coupure API" });
      } finally {
        clearTimeout(guard);
        if (alive) timer = setTimeout(() => void tick(), pollMs);
      }
    };
    void tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      ctrl?.abort();
    };
  }, [enabled, agentId, pollMs]);
  return state;
}

/** Dernier avis valide, ou null. */
export const latestReview = (s: ExpertState | undefined): ExpertReview | null =>
  s && s.status === "OK" ? s.items.find((i) => i.summary)?.summary ?? null : null;

const fmt = (utc?: string | null) => {
  if (!utc) return "—";
  const d = new Date(utc);
  return Number.isNaN(d.getTime())
    ? utc
    : d.toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};

/** Bloc « Avis de l'expert » sous la carte d'un agent (ou, périmètre 2, sous le Terminal MEO). */
export const ExpertReviewBlock: React.FC<{
  state: ExpertState;
  title?: string;
  rulesLabel?: string;
  unit?: "cycle" | "tranche";
}> = ({ state, title = "Avis de l’expert", rulesLabel = "E1–E6", unit = "cycle" }) => {
  const reviewedLabel = unit === "tranche" ? "Tranche revue" : "Cycle revu";
  const pendingLabel = unit === "tranche" ? "tranche(s)" : "cycle(s)";
  if (state.status === "LOADING") {
    return (
      <div className="expert-review" data-testid="expert-review" data-verdict="LOADING">
        <h4>{title}</h4>
        <p className="expert-review-muted">Lecture en cours…</p>
      </div>
    );
  }
  if (state.status !== "OK") {
    const pending = state.status === "NONE" && state.pending ? ` · ${state.pending} ${pendingLabel} en attente d’avis` : "";
    return (
      <div className="expert-review" data-testid="expert-review" data-verdict={state.status === "NONE" ? "NONE" : "UNATTESTED"}>
        <h4>{title}</h4>
        <p className="expert-review-muted">
          {state.status === "NONE" ? "Aucun avis publié" : "Non attesté"} · {state.reason}
          {pending}
        </p>
      </div>
    );
  }
  const latest = latestReview(state);
  const first = state.items[0];
  return (
    <div className="expert-review" data-testid="expert-review" data-verdict={latest?.verdict ?? "UNATTESTED"}>
      <h4>
        {title}
        {latest ? (
          <span className={`expert-pill expert-pill-${latest.verdict}`} data-testid="expert-verdict">
            {EXPERT_VERDICT_LABEL[latest.verdict]}
          </span>
        ) : (
          <span className="expert-pill expert-pill-INDETERMINE" data-testid="expert-verdict">
            Non attesté
          </span>
        )}
      </h4>
      {first && !first.summary ? (
        <p className="expert-review-bad" data-testid="expert-review-invalid">
          Dernier avis {first.verdict} : {first.reason ?? "motif non fourni"}
        </p>
      ) : null}
      {latest ? (
        <>
          <ul className="expert-lecture">
            {latest.lecture.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
          <details className="expert-rules">
            <summary>Règles appliquées ({rulesLabel})</summary>
            <ul>
              {latest.rules.map((r) => (
                <li key={r.rule} data-outcome={r.outcome}>
                  <strong>{r.rule}</strong> {r.outcome} · {r.text}
                </li>
              ))}
            </ul>
          </details>
          <p className="expert-review-muted">
            {reviewedLabel} {fmt(latest.reviewed?.started_utc)} · avis publié {fmt(latest.published_utc)} · {state.total} avis
            {state.pending !== null ? ` · ${state.pending} ${pendingLabel} en attente` : ""}
          </p>
        </>
      ) : null}
    </div>
  );
};
