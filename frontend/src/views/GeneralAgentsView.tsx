// ── GeneralAgentsView — agents généraux de la machine (Système) ────────────
//
// Les agents en production qui surveillent le bon fonctionnement de la machine.
// Lecture seule : verdicts serveur lus en GET, aucun bouton de lancement,
// d'arrêt ou de programmation. Le graphique circulaire compte les agents par
// état publié ; il n'en déduit aucune santé globale.

import React from "react";
import "./moc-visual.css";
import {
  DISPLAY_STATE_LABEL,
  DISPLAY_STATE_ORDER,
  countDisplayStates,
  useProductionAgents,
  type AgentDisplayState,
  type ProductionAgentState,
} from "../agents/liveAgents";
import { INVOCATION_FLAG_ON } from "../agents/invocationEvidence";
import { MiniTermConsole } from "../agents/invocationHistory";
import {
  EXPERT_VERDICT_LABEL,
  ExpertReviewBlock,
  MEO_EXPERT_TARGET,
  latestReview,
  useExpertReviews,
  type ExpertState,
} from "../agents/expertReviews";
import "../agents/agentRegistry.css";

const STATE_COLOR: Record<AgentDisplayState, string> = {
  ACTIVE: "var(--ok)",
  DONE: "var(--cyan)",
  FAILED: "var(--danger)",
  UNATTESTED: "var(--neutral)",
};

const LIGHT_WORD = { GREEN: "Vert", RED: "Rouge", GRAY: "Gris" } as const;

/** Anneau SVG : un segment par état, proportionnel au nombre d'agents. */
export const AgentStateDonut: React.FC<{ counts: Record<AgentDisplayState, number>; size?: number }> = ({
  counts,
  size = 148,
}) => {
  const total = DISPLAY_STATE_ORDER.reduce((n, k) => n + counts[k], 0);
  const r = 15.915; // circonférence 100
  let offset = 25; // départ à midi
  const summary = DISPLAY_STATE_ORDER.filter((k) => counts[k] > 0)
    .map((k) => `${counts[k]} ${DISPLAY_STATE_LABEL[k].toLowerCase()}`)
    .join(", ");
  return (
    <figure className="agent-donut" data-testid="agent-donut">
      <svg
        viewBox="0 0 42 42"
        width={size}
        height={size}
        role="img"
        aria-label={total === 0 ? "Aucun agent" : `${total} agents : ${summary}`}
      >
        <circle cx="21" cy="21" r={r} fill="none" stroke="var(--bg-border)" strokeWidth="5" />
        {total > 0 &&
          DISPLAY_STATE_ORDER.map((k) => {
            if (counts[k] === 0) return null;
            const share = (counts[k] / total) * 100;
            const gap = total > 1 && share < 100 ? 1.2 : 0;
            const seg = (
              <circle
                key={k}
                data-state={k}
                cx="21"
                cy="21"
                r={r}
                fill="none"
                stroke={STATE_COLOR[k]}
                strokeWidth="5"
                strokeDasharray={`${Math.max(share - gap, 0.5)} ${100 - Math.max(share - gap, 0.5)}`}
                strokeDashoffset={offset}
              />
            );
            offset -= share;
            return seg;
          })}
        <text x="21" y="21" textAnchor="middle" dominantBaseline="central" className="agent-donut-total">
          {total}
        </text>
      </svg>
      <figcaption>
        <ul className="agent-donut-legend">
          {DISPLAY_STATE_ORDER.map((k) => (
            <li key={k} data-testid={`agent-donut-${k}`}>
              <span className="agent-donut-swatch" style={{ background: STATE_COLOR[k] }} aria-hidden="true" />
              {DISPLAY_STATE_LABEL[k]}
              <strong>{counts[k]}</strong>
            </li>
          ))}
        </ul>
      </figcaption>
    </figure>
  );
};

const AgentRow: React.FC<{ row: ProductionAgentState }> = ({ row }) => (
  <article className="general-agent" data-testid={`general-agent-${row.agent.identity.id}`} data-state={row.display}>
    <header>
      <span className="general-agent-dot" style={{ background: STATE_COLOR[row.display] }} aria-hidden="true" />
      <h3>{row.agent.title}</h3>
      <span className="general-agent-state">{DISPLAY_STATE_LABEL[row.display]}</span>
    </header>
    <p>{row.agent.role}</p>
    <dl>
      <div>
        <dt>Voyant serveur</dt>
        <dd data-testid="general-agent-verdict">
          {LIGHT_WORD[row.verdict.light]} · {row.verdict.label} · {row.verdict.reason}
        </dd>
      </div>
      <div>
        <dt>Dernière preuve</dt>
        <dd>{row.verdict.last_proof_at_utc ?? "Aucune preuve disponible"}</dd>
      </div>
      <div>
        <dt>Où et quand</dt>
        <dd>
          {row.agent.host} · {row.agent.rhythm}
        </dd>
      </div>
      <div>
        <dt>Runner</dt>
        <dd>{row.agent.identity.runner_id ?? "—"}</dd>
      </div>
    </dl>
    {row.expert ? <ExpertReviewBlock state={row.expert} /> : null}
    {row.history ? (
      <div className="general-agent-console" data-testid="general-agent-console">
        <h4>Rapports live</h4>
        <MiniTermConsole history={row.history} title={row.agent.title} />
      </div>
    ) : null}
  </article>
);

/** Carte de l'Expert Agent : sa propre activité, lue à travers les avis publiés. */
export const ExpertAgentCard: React.FC<{ rows: ProductionAgentState[]; meo?: ExpertState }> = ({ rows, meo }) => {
  const withExpert = rows.filter((r) => r.expert);
  if (withExpert.length === 0 && !meo) return null;
  const latest = [...withExpert.map((r) => r.expert), meo]
    .map((e) => latestReview(e))
    .filter((x): x is NonNullable<typeof x> => x !== null)
    .map((x) => x.published_utc)
    .sort()
    .pop();
  const unreachable = withExpert.filter((r) => r.expert?.status === "UNREACHABLE").length;
  const pending = withExpert.reduce<number | null>((n, r) => {
    const p = r.expert && (r.expert.status === "OK" || r.expert.status === "NONE") ? r.expert.pending : null;
    return n === null || p === null ? null : n + p;
  }, 0);
  return (
    <article className="general-agent expert-agent-card" data-testid="expert-agent-card">
      <header>
        <span className="general-agent-dot" style={{ background: latest ? "var(--cyan)" : "var(--neutral)" }} aria-hidden="true" />
        <h3>Expert Agent</h3>
        <span className="general-agent-state">{latest ? "Avis publiés" : "Non attesté"}</span>
      </header>
      <p>
        Donne un avis déterministe sur chaque cycle des agents ci-dessus et sur chaque tranche MEO publiée, à partir de
        leurs rapports scellés. Il ne lance, n’arrête ni ne règle rien, et ne dit rien du prix.
      </p>
      <dl>
        <div>
          <dt>Dernier avis</dt>
          <dd data-testid="expert-agent-latest">{latest ?? "Aucun avis lisible"}</dd>
        </div>
        <div>
          <dt>Avis par agent</dt>
          <dd>
            {withExpert
              .map((r) => {
                const l = latestReview(r.expert);
                return `${r.agent.title} : ${l ? EXPERT_VERDICT_LABEL[l.verdict] : "—"}`;
              })
              .join(" · ")}
          </dd>
        </div>
        <div>
          <dt>Cycles en attente d’avis</dt>
          <dd data-testid="expert-agent-pending">{pending === null ? "Inconnu" : pending}</dd>
        </div>
        <div>
          <dt>Où et quand</dt>
          <dd>
            VM agents · toutes les 2 min (tranches MEO : 5 min) · sans réseau
            {unreachable ? ` · ${unreachable} lecture(s) en échec` : ""}
          </dd>
        </div>
      </dl>
      {meo ? (
        <ExpertReviewBlock state={meo} title="Avis sur les tranches MEO" rulesLabel="M1–M5" unit="tranche" />
      ) : null}
    </article>
  );
};

export const GeneralAgentsPanel: React.FC<{ rows: ProductionAgentState[]; connected: boolean; meo?: ExpertState }> = ({
  rows,
  connected,
  meo,
}) => {
  const counts = countDisplayStates(rows);
  return (
    <section className="general-agents" data-testid="general-agents" aria-labelledby="general-agents-title">
      <div className="general-agents-head">
        <div>
          <h2 id="general-agents-title">Agents généraux</h2>
          <p>
            Les agents en production qui surveillent le bon fonctionnement de la machine. Ils tournent sur la VM
            agents ; l’opérateur rapatrie leurs rapports en lecture seule.
          </p>
          {!connected && (
            <p className="general-agents-note" data-testid="general-agents-not-connected">
              Lecture des preuves désactivée dans cette version : les voyants restent gris.
            </p>
          )}
        </div>
        <AgentStateDonut counts={counts} />
      </div>
      <div className="general-agent-list">
        {rows.map((row) => (
          <AgentRow key={row.agent.identity.id} row={row} />
        ))}
        <ExpertAgentCard rows={rows} meo={meo} />
      </div>
      <p className="general-agents-foot">
        Le graphique compte les agents par état publié par le serveur. Il ne résume pas la santé de la machine.
        « Fin normale » signifie que la dernière mission s’est terminée sans erreur.
      </p>
    </section>
  );
};

export const GeneralAgentsView: React.FC = () => {
  const rows = useProductionAgents();
  const meo = useExpertReviews(INVOCATION_FLAG_ON, MEO_EXPERT_TARGET);
  return <GeneralAgentsPanel rows={rows} connected={INVOCATION_FLAG_ON} meo={INVOCATION_FLAG_ON ? meo : undefined} />;
};
