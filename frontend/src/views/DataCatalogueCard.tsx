import React from "react";
import { useDataCatalogue, type CatalogueEntry, type DataCatalogueState } from "../lib/dataCatalogue";

const statusLabel = { RECENSEE: "Recensé", INACCESSIBLE: "Inaccessible au relevé", NON_RECENSEE: "Non recensé" } as const;
const temporalLabel = { HISTORICAL: "Historique figé", LIVE: "Alimenté en continu", MIXED: "Mixte", UNKNOWN: "Inconnue", NOT_APPLICABLE: "Sans objet" } as const;
const copyLabel = { NONE_OBSERVED: "Aucune copie hors VPS observée", OUTSIDE_VPS: "Copie hors VPS", UNKNOWN: "Copie hors VPS inconnue" } as const;
const profileLabel = { INCLUDED: "Inclus dans P", PENDING_DECISION: "P : décision attendue", EXCLUDED: "Hors P", NOT_IN_P: "Non requis dans P" } as const;
const evidenceLabel = { V: "Vérifié", R: "Rapporté", H: "Hypothèse", U: "Inconnu" } as const;

const unknown = (value: string | null) => value ?? "Inconnu";
const localDate = (value: string) => new Date(value).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
function reviewAge(seconds: number) {
  const days = Math.floor(seconds / 86_400), hours = Math.floor(seconds / 3_600);
  return days >= 1 ? `il y a ${days} j` : hours >= 1 ? `il y a ${hours} h` : "il y a moins d’une heure";
}

const Entry: React.FC<{ entry: CatalogueEntry }> = ({ entry: e }) => <details data-testid={`catalogue-${e.id}`}>
  <summary><strong>{e.id}</strong> · {e.label}
    <br /><small>{statusLabel[e.catalogue_status]} · {copyLabel[e.off_vps_copy]} · {profileLabel[e.profile_p.status]}</small>
  </summary>
  <dl className="direction-fact-grid">
    <div><dt>Disponibilité</dt><dd>{statusLabel[e.catalogue_status]}</dd>{e.status_detail && <dd>{e.status_detail}</dd>}</div>
    <div><dt>Fraîcheur</dt><dd>{temporalLabel[e.temporal_nature]}</dd>
      <dd>Dernière production : {unknown(e.last_production)}</dd><dd>Relevé : {e.observed_at}</dd></div>
    <div><dt>Qualité</dt><dd>Contrôles : {unknown(e.quality.controls)}</dd><dd>Résultat : {unknown(e.quality.result)}</dd>
      <dd>Preuve : {evidenceLabel[e.evidence]} ({e.evidence_detail})</dd></div>
    <div><dt>Reprise</dt><dd>{e.recovery.criticality}</dd><dd>Niveau : {e.recovery.restore_level}</dd>
      <dd>Export : {e.recovery.export_required}</dd>{e.recovery.method && <dd>Méthode : {e.recovery.method}</dd>}
      <dd>{copyLabel[e.off_vps_copy]}</dd>
      <dd>{profileLabel[e.profile_p.status]}{e.profile_p.note && ` · ${e.profile_p.note}`}</dd></div>
    <div><dt>Conservation</dt><dd>{e.retention.category}</dd>
      <dd>{e.retention.approved ?? "Aucune durée approuvée"}</dd></div>
  </dl>
</details>;

export const DataCatalogueCard: React.FC<{ state: DataCatalogueState }> = ({ state }) => {
  if (state.status !== "success") return <article className="direction-card direction-card-governed" data-testid="data-catalogue">
    <h3>Catalogue des données</h3>
    <strong>{state.status === "loading" ? "Chargement du catalogue…" : "Catalogue indisponible"}</strong>
    <p>Ensembles, reprise et copies hors VPS inconnus.</p>
    {state.status === "error" && <details><summary>Détail de lecture</summary><code>{state.code}</code></details>}
  </article>;
  const c = state.snapshot, entries = c.entries;
  const noCopy = entries.filter(e => e.off_vps_copy === "NONE_OBSERVED").length;
  const inaccessible = entries.filter(e => e.catalogue_status !== "RECENSEE").length;
  const pending = entries.filter(e => e.profile_p.status === "PENDING_DECISION").length;
  return <article className="direction-card direction-card-governed" data-testid="data-catalogue">
    <div className="direction-card-heading"><h3>Catalogue des données</h3><span className="direction-card-badge">Revue manuelle</span></div>
    <p><strong>{entries.length} ensembles</strong> · revue {c.revision} du{" "}
      <time dateTime={c.catalogue_observed_at_utc}>{localDate(c.catalogue_observed_at_utc)}</time> ({reviewAge(c.catalogue_age_s)})</p>
    <p>Date de revue, pas une mesure continue : les volumes mesurés en direct sont dans la carte Stockage CAT. Chaque ensemble garde sa propre date de relevé et de dernière production.</p>
    {c.decision_status === "PENDING_OPERATOR_ARBITRATION" && <p className="direction-warning">
      Propositions de conservation et de sauvegarde non arbitrées : aucune durée n’est approuvée et aucun export n’a eu lieu.</p>}
    <dl className="direction-fact-grid">
      <div><dt>Sans copie hors VPS observée</dt><dd>{noCopy}</dd></div>
      <div><dt>Inaccessibles ou non recensés</dt><dd>{inaccessible}</dd></div>
      <div><dt>Profil P : décision attendue</dt><dd>{pending}</dd></div>
    </dl>
    <p>« Aucune copie observée » ne prouve pas l’absence de copie ailleurs. Une empreinte vérifiée prouve des octets, pas une reprise opérationnelle.</p>
    <section aria-label="Ensembles du catalogue">{entries.map(e => <Entry key={e.id} entry={e} />)}</section>
    <details className="direction-provenance"><summary>Provenance du catalogue</summary><dl className="direction-fact-grid">
      <div><dt>Source</dt><dd>{c.source.name}</dd></div><div><dt>Empreinte de la source</dt><dd>{c.source.sha256}</dd></div>
      <div><dt>Autorité</dt><dd>{c.authority}</dd></div><div><dt>Endpoint</dt><dd>/api/operator/v1/data-catalogue</dd></div>
    </dl><p>Document revu et versionné. Il n’ouvre aucun fichier de données et ne décide d’aucune purge.</p></details>
  </article>;
};

export const DataCatalogueView: React.FC = () => <DataCatalogueCard state={useDataCatalogue()} />;
