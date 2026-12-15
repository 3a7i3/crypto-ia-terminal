// Use clock differences only. A suspended monotonic clock cannot extend a quote.
export const MAX_AGE_MS = 2000;

export type Served = { perf: number; wall: number };

export function requestStart(): Served {
  return { perf: performance.now(), wall: Date.now() };
}

export function elapsedSince(s: Served, perf = performance.now(), wall = Date.now()): number {
  return Math.max(0, perf - s.perf, wall - s.wall);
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
  const label = Object.hasOwn(REASONS,s) ? REASONS[s] : "Indisponible";
  return row.exhausted === true && typeof row.attempt === "number" ? `${label} (${row.attempt}/3 essais)` : label;
}

export const utcTime = (t: number) => new Date(t).toISOString().slice(11, 19);

/** « depuis HH:MM:SS UTC » à partir d'un horodatage serveur, sinon chaîne vide. */
export function sinceLabel(since: unknown): string {
  return typeof since === "number" && Number.isSafeInteger(since) && since > 0 ? ` · depuis ${utcTime(since)} UTC` : "";
}
