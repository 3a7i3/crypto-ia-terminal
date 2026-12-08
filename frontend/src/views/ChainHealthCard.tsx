import React from "react";
import { useChainHealth, type ChainHealthState, type ChainLink, type ChainStability } from "../lib/chainHealth";

const statusLabel = { OK: "À l’heure", LATE: "En retard", DOWN: "Arrêté", UNKNOWN: "Inconnu" } as const;
const age = (s: number | null) => s === null ? "" : s < 60 ? "il y a moins d’une minute" : s < 3600 ? `il y a ${Math.floor(s / 60)} min` : s < 172_800 ? `il y a ${Math.floor(s / 3600)} h` : `il y a ${Math.floor(s / 86_400)} j`;
const pct = (v: number | null) => v === null ? "inconnu" : `${v.toLocaleString("fr-FR", { maximumFractionDigits: 2 })} %`;
const ticks = (t: ChainStability["ticks_24h"]) => t === null ? "inconnu" : `${t.ok} réussis · ${t.failed} en échec`;

const Link: React.FC<{ link: ChainLink }> = ({ link }) =>
  <li className="chain-link" data-status={link.status} data-testid={`chain-${link.key}`}>
    <span className="chain-dot" aria-hidden="true" />
    <div>
      <strong>{link.label}</strong>
      <span title={link.observed_at ?? undefined}>{statusLabel[link.status]}{link.age_s !== null && ` · ${age(link.age_s)}`}</span>
      <small>{link.detail}</small>
    </div>
  </li>;

export const ChainHealthCard: React.FC<{ state: ChainHealthState }> = ({ state }) => {
  if (state.status !== "success") return <article className="direction-card direction-card-governed" data-testid="chain-health">
    <h3>Chaîne MEO → Pilote</h3>
    <strong>{state.status === "loading" ? "Lecture de la chaîne…" : "État de la chaîne indisponible"}</strong>
    <p>L’état de chaque maillon est inconnu.</p>
    {state.status === "error" && <details><summary>Détail de lecture</summary><code>{state.code}</code></details>}
  </article>;
  const c = state.snapshot;
  const s = c.stability;
  return <article className="direction-card direction-card-governed" data-testid="chain-health">
    <div className="direction-card-heading"><h3>Chaîne MEO → Pilote</h3><span className="direction-card-badge">{c.links.length} maillons</span></div>
    <ol className="chain-links">{c.links.map(l => <Link key={l.key} link={l} />)}</ol>
    <h4>Mesure de stabilité</h4>
    <dl className="direction-fact-grid" data-testid="chain-stability">
      <div><dt>Ticks sur 24 h</dt><dd>{ticks(s.ticks_24h)}</dd></div>
      <div><dt>Ticks sur 7 jours</dt><dd>{ticks(s.ticks_7d)}</dd></div>
      <div><dt>Échecs consécutifs</dt><dd>{s.consecutive_failures ?? "inconnu"}</dd></div>
      <div><dt>Drawdown actuel</dt><dd>{pct(s.drawdown_pct)}</dd></div>
      <div><dt>Drawdown maximal</dt><dd>{pct(s.max_drawdown_pct)}</dd></div>
      <div><dt>Dernier échec</dt><dd>{s.last_failure ? `${s.last_failure.at.replace("T", " ").replace("Z", " UTC")} · étape ${s.last_failure.step} · code ${s.last_failure.exit_code}` : s.ticks_7d === null ? "inconnu" : "aucun sur 7 jours"}</dd></div>
    </dl>
    <details className="direction-provenance"><summary>Provenance</summary>
      <p>Chaque maillon est lu dans ce que son producteur publie déjà ; aucune santé globale n’est déduite. Ticks : constat écrit par chaque passage du tick horaire. Drawdown : capital PAPER publié par le Pilote. Mesuré à {c.observed_at.replace("T", " ").replace("Z", " UTC")}. Endpoint /api/operator/v1/chain-health.</p>
    </details>
  </article>;
};

export const ChainHealthView: React.FC = () => <ChainHealthCard state={useChainHealth()} />;
