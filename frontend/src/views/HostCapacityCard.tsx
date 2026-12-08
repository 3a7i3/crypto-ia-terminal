import React from "react";
import { useHostCapacities, type HostCapacitiesState, type HostRow } from "../lib/hostCapacity";

const roleLabel = { operator: "Opérateur · collecteurs, marché, PAPER", agents: "Agents · observation", laboratory: "Laboratoire" } as const;
const statusLabel = { FRESH: "Mesure récente", STALE: "Mesure périmée", MISSING: "Aucune mesure reçue", INVALID: "Mesure invalide", FUTURE_TIMESTAMP: "Horodatage dans le futur" } as const;
/** Decimal gigabytes, as the cloud console shows them; the exact bytes stay in the title. */
const go = (bytes: number) => `${(bytes / 1e9).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Go`;
const age = (s: number) => s < 60 ? "il y a moins d’une minute" : s < 3600 ? `il y a ${Math.floor(s / 60)} min` : `il y a ${Math.floor(s / 3600)} h`;

const Host: React.FC<{ row: HostRow; ratio: number }> = ({ row, ratio }) => {
  const s = row.snapshot;
  if (!s) return <section className="host-capacity" data-testid={`host-${row.host}`}>
    <h4>{row.host}</h4><strong>{statusLabel[row.status]}</strong>
    <p>Processeurs, mémoire et disques inconnus.</p>
  </section>;
  return <section className="host-capacity" data-testid={`host-${row.host}`}>
    <h4>{row.host} <small>· {roleLabel[s.role]}</small></h4>
    <p><strong>{statusLabel[row.status]}</strong> · {age(row.age_s ?? 0)}</p>
    {row.status === "STALE" && <p className="direction-warning">Dernière mesure connue : l’état actuel de cette VM est inconnu.</p>}
    <dl className="direction-fact-grid">
      <div><dt>Processeurs</dt><dd>{s.cpu_count} vCPU</dd></div>
      <div><dt>Mémoire disponible</dt><dd title={`${s.memory.available_bytes} / ${s.memory.total_bytes} octets`}>
        {go(s.memory.available_bytes)} sur {go(s.memory.total_bytes)}</dd></div>
    </dl>
    {s.filesystems.map(f => {
      const used = f.total_bytes ? f.used_bytes / f.total_bytes : 0;
      return <div key={f.mount} className="host-fs" data-testid={`fs-${row.host}-${f.mount}`}>
        <span>{f.mount} · {f.fstype}</span>
        <span title={`${f.available_bytes} octets libres sur ${f.total_bytes}`}>{go(f.available_bytes)} libres sur {go(f.total_bytes)}</span>
        <div className="host-fs-bar" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used * 100)}
          aria-label={`Occupation de ${f.mount}`}><span style={{ width: `${Math.min(100, used * 100)}%` }} data-alert={f.usage_alert} /></div>
        {f.usage_alert && <p className="direction-warning">Occupé à {Math.round(used * 100)} % (seuil {Math.round(ratio * 100)} %).</p>}
      </div>;
    })}
    <ul className="host-disks">{s.disks.map(d => <li key={d.name}>{d.name} · {go(d.size_bytes)} · {d.mounted ? "monté" : "attaché, non monté"}</li>)}</ul>
  </section>;
};

export const HostCapacityCard: React.FC<{ state: HostCapacitiesState }> = ({ state }) => {
  if (state.status !== "success") return <article className="direction-card direction-card-governed" data-testid="host-capacity">
    <h3>Capacités par VM</h3>
    <strong>{state.status === "loading" ? "Chargement des capacités…" : "Capacités indisponibles"}</strong>
    <p>Processeurs, mémoire et disques des VM inconnus.</p>
    {state.status === "error" && <details><summary>Détail de lecture</summary><code>{state.code}</code></details>}
  </article>;
  const c = state.snapshot;
  return <article className="direction-card direction-card-governed" data-testid="host-capacity">
    <div className="direction-card-heading"><h3>Capacités par VM</h3><span className="direction-card-badge">{c.hosts.length} VM</span></div>
    <p>Chaque VM mesure elle-même ses ressources toutes les 5 minutes ; une VM sans mesure reste affichée.</p>
    {c.hosts.map(row => <Host key={row.host} row={row} ratio={c.disk_alert_ratio} />)}
    <details className="direction-provenance"><summary>Provenance des capacités</summary>
      <p>Lecture de /proc et /sys sur chaque VM, sans ouvrir aucun fichier de données. Mesure périmée après {Math.round(c.stale_after_s / 60)} min. Endpoint /api/operator/v1/hosts.</p>
    </details>
  </article>;
};

export const HostCapacityView: React.FC = () => <HostCapacityCard state={useHostCapacities()} />;
