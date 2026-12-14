// V04-FINAL : âge d'un carnet sans comparer l'horloge du téléphone à celle du serveur.
// Contrat perp-depth/2 : le serveur publie age_ms au moment où il répond. Le client y ajoute le temps
// écoulé depuis le DÉBUT de la requête (borne prudente : tout le transport est compté), mesuré par
// l'horloge monotone et par l'horloge murale locale, en gardant la plus grande (une veille mobile peut
// suspendre performance.now selon la plateforme). Ancien contrat (sans age_ms) : comportement historique.

export const MAX_AGE_MS = 2000;

export type Served = { perf: number; wall: number };

export function requestStart(): Served {
  return { perf: performance.now(), wall: Date.now() };
}

export function elapsedSince(s: Served, perf = performance.now(), wall = Date.now()): number {
  return Math.max(0, perf - s.perf, wall - s.wall);
}

type AgedRow = { age_ms?: unknown; received_ms?: unknown };

/** Âge courant prudent d'une ligne OK, ou null si aucune base n'est exploitable. */
export function currentAge(row: AgedRow, served: Served | undefined, now = Date.now()): number | null {
  if (served && typeof row.age_ms === "number" && Number.isFinite(row.age_ms) && row.age_ms >= 0)
    return row.age_ms + elapsedSince(served, undefined, now);
  if (typeof row.received_ms === "number" && Number.isFinite(row.received_ms)) return now - row.received_ms;
  return null;
}

const REASONS: Record<string, string> = {
  pending: "En attente", absent: "Marché absent", stale: "Périmé", future: "Horloge", invalid: "Invalide",
  unverified: "Non vérifié", missing: "Non publié", InvalidBook: "Carnet rejeté",
  ExchangeNotAvailable: "Plateforme indisponible", OnMaintenance: "Maintenance", NetworkError: "Réseau",
  ConnectionError: "Réseau", TimeoutError: "Délai dépassé", RequestTimeout: "Délai dépassé",
  RateLimitExceeded: "Limite de débit", DDoSProtection: "Limite de débit", BadSymbol: "Marché inconnu",
  ChecksumError: "Carnet incohérent", InvalidNonce: "Carnet incohérent",
};

/** Motif court affiché pour une ligne non OK. Motif inconnu : « Indisponible », jamais le texte brut. */
export function reasonLabel(row: { status?: unknown; attempt?: unknown; exhausted?: unknown } | undefined): string {
  if (!row) return "Non publié";
  const s = typeof row.status === "string" ? row.status : "";
  const label = REASONS[s] ?? "Indisponible";
  return row.exhausted === true && typeof row.attempt === "number" ? `${label} (${row.attempt}/3 essais)` : label;
}

export const utcTime = (t: number) => new Date(t).toISOString().slice(11, 19);

/** « depuis HH:MM:SS UTC » à partir d'un horodatage serveur, sinon chaîne vide. */
export function sinceLabel(since: unknown): string {
  return typeof since === "number" && Number.isSafeInteger(since) && since > 0 ? ` · depuis ${utcTime(since)} UTC` : "";
}
