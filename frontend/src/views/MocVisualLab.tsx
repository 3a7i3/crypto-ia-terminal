// ── MocVisualLab — MOC Visual Lab dans le domaine Système ──────────────────
//
// Reprise de la page autonome « MOC Visual Lab » remise par l'opérateur
// (2026-12-06). Les preuves affichées sont SYNTHETIC : copie telle quelle du
// bloc #evidence (commit 8e388c5c, absent de GitHub). Elles ne valent ni
// preuve runtime ni qualification physique. Seule la section « Agents en
// production » lit des verdicts réels, en GET, via l'API opérateur.
// MOC reste un bloc du Système ; il est séparé du Terminal MEO (Marché).

import React, { useState } from "react";
import "./moc-visual.css";
import evidenceJson from "../demo/mocVisualLab-rv05-synthetic.json";
import { DISPLAY_STATE_LABEL, useProductionAgents, type ProductionAgentState } from "../agents/liveAgents";
import { EXPERT_VERDICT_LABEL, latestReview } from "../agents/expertReviews";
import { INVOCATION_FLAG_ON } from "../agents/invocationEvidence";

interface Evidence {
  _provenance: { evidence_kind: string; source_sha256: string; evidence_commit: string };
  commit: string;
  run: string;
  tests: string[];
  probes: string;
  reports: Record<string, unknown>;
  golden: string;
}
const evidence = evidenceJson as unknown as Evidence;

const SPACES = ["Architecture", "Centre MOC", "Observateurs", "Interruptions", "Mémoire MEO", "Expert Agent"] as const;

const PIPELINE: [string, string, string, string][] = [
  ["Acquisition", "Trames et références source", "Événements bruts", "Kraken Spot BTC/USDT constitue le périmètre de départ prévu."],
  ["Market Flow", "Transactions et carnet", "Événements normalisés et contrôles de qualité", "Conserve la provenance et les mesures inconnues."],
  ["MEO", "Événements qualifiés et références", "Événements, états et séquences historiques", "Les entrées restent consultables sous leurs bornes."],
  ["MOC", "Tâche, mandat et preuves bornées", "Rapport scellé et événement opérationnel", "Le coordinateur, le worker et le publieur ont des responsabilités distinctes."],
  ["Observateurs", "Snapshots autorisés et méthode versionnée", "Rapports spécialisés", "État cible pour les six observateurs. A02 et A06 ont des fixtures de référence."],
  ["Expert Agent", "Rapports référencés et historique comparable", "Hypothèses et connaissances dérivées", "Aperçu cible. Publication soumise à une autorité distincte."],
];

const OBSERVERS: [string, string, string, string, number[]][] = [
  ["A01", "Prix et structure", "Prix, structures, variations temporelles", "Hypothèse de rupture de structure", [3, 4, 4, 6, 5, 7]],
  ["A02", "Flux transactionnel", "Transactions, volume, Delta, CVD", "Déséquilibre de flux sous fenêtre bornée", [3, 6, 5, 8, 4, 7]],
  ["A03", "Liquidité", "Spread, profondeur et changements du carnet", "Profondeur insuffisante pour une mesure", [7, 6, 4, 4, 7, 5]],
  ["A04", "Activité", "Fréquence, volume et intensité", "Changement de cadence", [2, 4, 8, 6, 7, 3]],
  ["A05", "Volatilité", "Variations et régimes de variabilité", "Hausse relative sur fenêtre comparable", [2, 5, 3, 7, 6, 8]],
  ["A06", "Qualité des données", "Provenance, couverture et lacunes", "Couverture incomplète, mesure UNKNOWN", [8, 8, 5, 7, 8, 7]],
];

const SCENARIOS: [string, string, string[], string][] = [
  ["Parcours normal", "test_reconciliation_projects_validated_receipt_with_one_event_and_seal", ["Mandat SYNTHETIC consommé", "Réservation et exécution", "Résultat scellé", "Reçu durable", "ACK et événement projetés", "Clôture, READY, consultation"], "1 ACK · 1 événement · 1 sceau"],
  ["Expiration après reçu", "test_expiry_after_receipt_leaves_uncertain_to_independent_reader", ["Sceau existant", "Reçu durable", "Échéance atteinte", "PUBLICATION_UNCERTAIN"], "0 événement ACK · 1 sceau"],
  ["COMMIT terminé tard", "test_projecting_commit_engaged_on_time_can_finish_late", ["Reçu durable", "COMMIT engagé avant échéance", "Retour tardif", "ACK et événement visibles · RECOVERY_WALL"], "1 ACK · 1 événement · 1 sceau"],
  ["Mort après clôture", "test_closure_persisted_then_process_dies_does_not_publish_ready", ["Réservation", "Clôture CLOSING persistée", "Mort du coordinateur", "Réouverture sans mandat refusée"], "Aucun nouveau crédit"],
  ["Timeout IPC", "test_ipc_timeout_with_live_peer_immobilizes_reservation", ["Réservation", "Appel IPC", "Timeout, pair survivant", "Coût UNKNOWN · RESERVED"], "La réservation reste immobilisée"],
  ["Restauration du volume", "test_restored_predecessor_cannot_issue_second_successor", ["Clôture précédente", "Mandat successeur consommé", "Restauration des anciens octets", "Successeur refusé"], "La consommation externe survit à la restauration"],
  ["Mort autour du reçu", "test_real_death_on_each_side_of_receipt_commit_keeps_no_ack", ["Sceau confirmé", "Coupure avant ou après reçu durable", "Réouverture refusée", "PUBLICATION_UNCERTAIN"], "0 ACK dans les deux variantes"],
];

const MEMORY: [string, string, string][] = [
  ["Événement", "Événement source", "Provenance et borne source"],
  ["État", "État observé à un instant", "Événements entrants et certificat applicable"],
  ["Séquence", "Fenêtre ordonnée", "États, bornes et lacunes"],
  ["Rapport", "Rapport scientifique scellé", "Tâche, fenêtre, sceau et identifiants A02/A06"],
];

const EXPERT: [string, string][] = [
  ["Entrées", "A06 signale une couverture incomplète. A02 décrit un déséquilibre sur une fenêtre bornée."],
  ["Interprétation", "Hypothèse illustrative · le déséquilibre mérite comparaison avec des fenêtres de couverture similaire."],
  ["Publication proposée", "Une autorité indépendante vérifie les références, les limites et la révision avant toute écriture dérivée."],
];

const Choices: React.FC<{ items: string[]; active: number; onPick: (i: number) => void; label: string; testId?: string }> = ({
  items,
  active,
  onPick,
  label,
  testId,
}) => (
  <div className="moc-controls" role="group" aria-label={label} data-testid={testId}>
    {items.map((item, i) => (
      <button key={item} type="button" aria-pressed={active === i} onClick={() => onPick(i)}>
        {item}
      </button>
    ))}
  </div>
);

const Card: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <section className="moc-card">
    <h3>{title}</h3>
    {children}
  </section>
);

const Proof: React.FC<{ title: string; text: string }> = ({ title, text }) => (
  <details className="moc-proof">
    <summary>{title}</summary>
    <pre>{text}</pre>
  </details>
);
const reportText = (key: string) => JSON.stringify(evidence.reports[key], null, 2);

const Timeline: React.FC<{ scene: number; step: number; setStep: (n: number) => void }> = ({ scene, step, setStep }) => {
  const [name, test, steps, outcome] = SCENARIOS[scene];
  const last = step === steps.length - 1;
  return (
    <>
      <p className="moc-tag">Lecture illustrée d’un résultat archivé</p>
      <h3>{name}</h3>
      <ol className="moc-steps">
        {steps.map((value, i) => (
          <li key={value} className={i === step ? "current" : undefined} aria-current={i === step ? "step" : undefined}>
            {value}
          </li>
        ))}
      </ol>
      <p role="status">{last ? outcome : `Étape ${step + 1} / ${steps.length}`}</p>
      <div className="moc-controls">
        <button type="button" onClick={() => setStep(0)}>
          Recommencer
        </button>
        <button type="button" disabled={last} onClick={() => setStep(Math.min(step + 1, steps.length - 1))}>
          Étape suivante
        </button>
      </div>
      <pre className="moc-test-name">{test}</pre>
      <Proof title="Voir l’extrait du test archivé" text={evidence.tests.find((l) => l.includes(test)) ?? "Test absent de cette archive"} />
    </>
  );
};

const LIGHT_WORD = { GREEN: "Vert", RED: "Rouge", GRAY: "Gris" } as const;

const ProductionAgents: React.FC<{ rows: ProductionAgentState[]; connected: boolean }> = ({ rows, connected }) => (
  <section className="moc-card moc-live" data-testid="moc-production-agents">
    <h3>Agents en production · données réelles</h3>
    <p>
      Ces agents tournent sur la VM agents. Leur voyant vient de l’API opérateur (lecture seule), pas de
      l’archive SYNTHETIC.
      {!connected && " Lecture des preuves désactivée dans cette version : les voyants restent gris."}
    </p>
    <ul className="moc-live-list">
      {rows.map((r) => (
        <li key={r.agent.identity.id} data-state={r.display} data-testid={`moc-live-${r.agent.identity.id}`}>
          <strong>{r.agent.title}</strong>
          <span>{DISPLAY_STATE_LABEL[r.display]}</span>
          <small>
            {LIGHT_WORD[r.verdict.light]} · {r.verdict.label} · dernière preuve {r.verdict.last_proof_at_utc ?? "aucune"}
          </small>
        </li>
      ))}
    </ul>
  </section>
);

/** Avis réels publiés par l'Expert Agent (production), séparés de la démo synthétique. */
const ExpertLiveList: React.FC<{ rows: ProductionAgentState[] }> = ({ rows }) => (
  <section className="moc-live" data-testid="moc-expert-live" aria-label="Avis réels de l’Expert Agent">
    <h3>Avis réels (production)</h3>
    <ul className="moc-live-list">
      {rows.map((r) => {
        const l = latestReview(r.expert);
        return (
          <li key={r.agent.identity.id} data-verdict={l?.verdict ?? "UNATTESTED"} data-testid={`moc-expert-${r.agent.identity.id}`}>
            <strong>{r.agent.title}</strong>
            <span>{l ? EXPERT_VERDICT_LABEL[l.verdict] : "Non attesté"}</span>
            <small>{l ? l.lecture.slice(1, 3).join(" ") || l.lecture[0] : "Aucun avis lisible."}</small>
          </li>
        );
      })}
    </ul>
  </section>
);

export const MocVisualLabPanel: React.FC<{ rows: ProductionAgentState[]; connected: boolean }> = ({ rows, connected }) => {
  const [tab, setTab] = useState(0);
  const [component, setComponent] = useState(0);
  const [observer, setObserver] = useState(1);
  const [scene, setScene] = useState(0);
  const [step, setStep] = useState(0);
  const [mem, setMem] = useState(0);
  const [expert, setExpert] = useState(0);

  let body: React.ReactNode;
  if (tab === 0) {
    const [name, input, output, note] = PIPELINE[component];
    body = (
      <>
        <h2>Chaîne scientifique</h2>
        <Choices items={PIPELINE.map((r) => r[0])} active={component} onPick={setComponent} label="Composants" />
        <Card title={name}>
          <dl className="moc-dl">
            <dt>Entrées</dt>
            <dd>{input}</dd>
            <dt>Sorties</dt>
            <dd>{output}</dd>
          </dl>
          <p>{note}</p>
        </Card>
      </>
    );
  } else if (tab === 1) {
    body = (
      <>
        <h2>Centre MOC</h2>
        <div className="moc-grid">
          {[
            ["Coordinateur", "Mandat, tâche, réservation, reçu et ACK"],
            ["Worker", "Entrées bornées et résultat spécialisé"],
            ["Publieur", "Vérification, sceau et rapport"],
          ].map(([a, b]) => (
            <Card key={a} title={a}>
              <p>{b}</p>
            </Card>
          ))}
        </div>
        <div className="moc-grid">
          <Card title="Budget de récupération">
            <p>30 s murales · 10 s CPU · 64 Mio de lectures</p>
          </Card>
          <Card title="Suite intégrée">
            <span className="moc-metric">{evidence.run}</span>
            <p>11 coupures historiques par référence</p>
          </Card>
        </div>
        <Timeline scene={scene} step={step} setStep={setStep} />
        <Proof title="Six oracles RV04 archivés" text={evidence.probes} />
      </>
    );
  } else if (tab === 2) {
    const [id, title, inputs, report, values] = OBSERVERS[observer];
    body = (
      <>
        <h2>Communauté d’observateurs</h2>
        <ProductionAgents rows={rows} connected={connected} />
        <h3 className="moc-subtitle">Observateurs cibles du MOC · aperçu SYNTHETIC</h3>
        <Choices items={OBSERVERS.map((a) => a[0])} active={observer} onPick={setObserver} label="Observateurs" />
        <Card title={`${id} · ${title}`}>
          <p className="moc-warning">Aperçu cible · observateur non réceptionné</p>
          <p>{inputs}</p>
          <p>Exemple illustratif de rapport · {report}</p>
          <p>Profil illustratif sur six fenêtres, échelle relative</p>
          {values.map((v, i) => (
            <div
              key={i}
              className="moc-bar"
              role="img"
              aria-label={`Fenêtre ${i + 1}, intensité illustrative ${v}`}
              style={{ "--width": `${v * 10}%` } as React.CSSProperties}
            />
          ))}
          {(id === "A02" || id === "A06") && (
            <>
              <Proof title="Ouvrir le rapport SYNTHETIC validé" text={reportText(id)} />
              <Proof title="Empreintes et révisions" text={evidence.golden} />
            </>
          )}
        </Card>
      </>
    );
  } else if (tab === 3) {
    body = (
      <>
        <h2>Laboratoire des interruptions</h2>
        <Choices
          items={SCENARIOS.map((a) => a[0])}
          active={scene}
          onPick={(i) => {
            setScene(i);
            setStep(0);
          }}
          label="Scénarios"
        />
        <Card title="Transitions">
          <Timeline scene={scene} step={step} setStep={setStep} />
        </Card>
      </>
    );
  } else if (tab === 4) {
    const [a, b, c] = MEMORY[mem];
    body = (
      <>
        <h2>Mémoire MEO</h2>
        <Choices items={MEMORY.map((r) => r[0])} active={mem} onPick={setMem} label="Objets mémoire" />
        <Card title={a}>
          <dl className="moc-dl">
            <dt>Objet</dt>
            <dd>{b}</dd>
            <dt>Liens vers les preuves</dt>
            <dd>{c}</dd>
          </dl>
        </Card>
        <Proof title="Identités scientifiques archivées" text={evidence.golden} />
        {mem === 3 && (
          <>
            <Proof title="Rapport A02" text={reportText("A02")} />
            <Proof title="Rapport A06" text={reportText("A06")} />
          </>
        )}
      </>
    );
  } else {
    body = (
      <>
        <h2>Expert Agent</h2>
        <ExpertLiveList rows={rows} />
        <p className="moc-warning">Aperçu cible ci-dessous · démonstration SYNTHETIC</p>
        <Choices items={EXPERT.map((r) => r[0])} active={expert} onPick={setExpert} label="Étapes Expert Agent" />
        <Card title={EXPERT[expert][0]}>
          <p>{EXPERT[expert][1]}</p>
        </Card>
      </>
    );
  }

  return (
    <section className="moc-lab" data-testid="moc-visual-lab" aria-labelledby="moc-lab-title">
      <header className="moc-lab-head">
        <p className="moc-tag" data-testid="moc-synthetic-banner">
          MOC / RV05 · SYNTHETIC
        </p>
        <h2 id="moc-lab-title">MOC Visual Lab</h2>
        <p>Explorer les rôles, la mémoire et les preuves de récupération. Démonstration : aucune donnée de production sauf la section « Agents en production ».</p>
        <Choices
          items={[...SPACES]}
          active={tab}
          onPick={(i) => {
            setTab(i);
            setScene(0);
            setStep(0);
          }}
          label="Espaces MOC"
          testId="moc-spaces"
        />
      </header>
      <div className="moc-space">{body}</div>
      <footer className="moc-foot" data-testid="moc-reference">
        Référence des preuves archivées · {evidence.commit} · qualification physique BLOCKED · source SHA-256{" "}
        {evidence._provenance.source_sha256.slice(0, 12)}…
      </footer>
    </section>
  );
};

export const MocVisualLab: React.FC = () => {
  const rows = useProductionAgents();
  return <MocVisualLabPanel rows={rows} connected={INVOCATION_FLAG_ON} />;
};
