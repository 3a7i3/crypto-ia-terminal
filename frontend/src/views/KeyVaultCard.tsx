import type { KeyVault, VaultKey } from "../lib/keyVault";
import type { PassiveSnapshotState } from "../lib/usePassiveSnapshot";

const KIND = { data: "Données", demo: "Démo", real: "Compte réel" } as const;
const RIGHTS = { public_data: "aucun accès à un compte", read_account: "lit le compte, sans ordre", trade: "peut passer des ordres" } as const;
const ago = (ms: number, now: number) => {
  const s = Math.max(0, (now - ms) / 1000);
  return s < 60 ? "moins d'une minute" : s < 3600 ? `${Math.floor(s / 60)} min` : s < 172_800 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86_400)} j`;
};
const LATE_MS = 30 * 60_000;

function reading(k: VaultKey, now: number): { status: "OK" | "LATE" | "DOWN" | "NONE"; label: string } {
  if (k.state === "ABSENT") return { status: "NONE", label: "Aucune clé" };
  if (k.state === "UNSAFE") return { status: "DOWN", label: "Mal protégée : à retirer et à remplacer" };
  if (k.read_ms === null) return { status: "LATE", label: k.error_ms === null ? "Rangée, pas encore utilisée" : "Rangée, mais la lecture échoue" };
  return { status: now - k.read_ms > LATE_MS ? "LATE" : "OK", label: `Lue il y a ${ago(k.read_ms, now)}` };
}

function Row({ k, now }: { k: VaultKey; now: number }) {
  const r = reading(k, now);
  const verb = k.state === "ABSENT" ? "ajouter" : "retirer";
  return <li data-testid={`key-${k.id}`} data-status={r.status}>
    <p className="sys-key-head"><i aria-hidden="true"/><strong>{k.label}</strong><small>{KIND[k.environment]}</small></p>
    <p className="sys-key-state">{r.label}</p>
    <small>{k.purpose} · {RIGHTS[k.rights]}{k.added_s === null ? "" : ` · rangée le ${new Date(k.added_s * 1000).toLocaleDateString("fr-FR", { timeZone: "UTC" })}`}</small>
    <details><summary>{verb === "ajouter" ? "Ajouter la clé" : "Retirer la clé"}</summary>
      <p>Dans la fenêtre SSH de la machine :</p><code>sudo cat-cles {verb} {k.id}</code>
      <p>{verb === "ajouter" ? "La machine demande la clé, puis l'essaie. Ne la colle jamais ici ni dans un chat." : `Supprime-la aussi sur le site de ${k.label}.`}</p>
    </details>
  </li>;
}

export function KeyVaultCard({ state, now = Date.now() }: { state: PassiveSnapshotState<KeyVault>; now?: number }) {
  return <section className="pilote-card sys-block" data-testid="sys-keys" aria-label="Clés">
    <header><h3>Clés</h3><small>jamais affichées</small></header>
    {state.status === "loading" ? <p className="pilote-muted">Lecture du coffre…</p>
      : state.status === "error" ? <p className="pilote-warn" role="status">{state.code === "KEY_VAULT_NOT_INSTALLED" ? "Coffre pas encore installé sur la machine." : `Coffre indisponible (${state.code}) : on ne sait pas quelles clés sont rangées.`}</p>
        : <>
          {state.snapshot.status === "STALE" && <p className="pilote-warn" role="status">État relevé il y a {ago(now - state.snapshot.age_s * 1000, now)} : il a pu changer depuis.</p>}
          <ul className="sys-keys">{state.snapshot.keys.map(k => <Row key={k.id} k={k} now={now}/>)}</ul>
        </>}
  </section>;
}
