import { usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

/** STAB-1 : santé de la chaîne MEO → Pilote, maillon par maillon (aucune santé globale). */
export type LinkStatus = "OK" | "LATE" | "DOWN" | "UNKNOWN";
export interface ChainLink {
  key: string; label: string; status: LinkStatus; detail: string; observed_at: string | null; age_s: number | null;
}
export interface TickCount { ok: number; failed: number }
export interface ChainStability {
  drawdown_pct: number | null; max_drawdown_pct: number | null;
  ticks_24h: TickCount | null; ticks_7d: TickCount | null; consecutive_failures: number | null;
  last_failure: { at: string; step: string; exit_code: number } | null;
}
export interface ChainHealth { boot_ms?: number | null; schema: "cat.operator.chain-health/1"; observed_at: string; links: ChainLink[]; stability: ChainStability }

const has = (x: unknown, keys: readonly string[]): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x) &&
  Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const uint = (x: unknown) => Number.isSafeInteger(x) && (x as number) >= 0;
const iso = (x: unknown) => typeof x === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$/.test(x);
const numOrNull = (x: unknown) => x === null || (typeof x === "number" && Number.isFinite(x));
const count = (x: unknown) => x === null || (has(x, ["ok", "failed"]) && uint(x.ok) && uint(x.failed));

function validLink(l: unknown): l is ChainLink {
  return has(l, ["key", "label", "status", "detail", "observed_at", "age_s"]) &&
    typeof l.key === "string" && /^[a-z_]{1,32}$/.test(l.key) && typeof l.label === "string" && typeof l.detail === "string" &&
    ["OK", "LATE", "DOWN", "UNKNOWN"].includes(l.status as string) &&
    (l.observed_at === null || iso(l.observed_at)) && (l.age_s === null || uint(l.age_s));
}

function validStability(s: unknown): s is ChainStability {
  if (!has(s, ["drawdown_pct", "max_drawdown_pct", "ticks_24h", "ticks_7d", "consecutive_failures", "last_failure"])) return false;
  if (!numOrNull(s.drawdown_pct) || !numOrNull(s.max_drawdown_pct) || !count(s.ticks_24h) || !count(s.ticks_7d)) return false;
  if (!(s.consecutive_failures === null || uint(s.consecutive_failures))) return false;
  const f = s.last_failure;
  return f === null || (has(f, ["at", "step", "exit_code"]) && iso(f.at) && typeof f.step === "string" && Number.isSafeInteger(f.exit_code));
}

export function validateChainHealth(x: unknown): x is ChainHealth {
  const keys = ["schema", "observed_at", "links", "stability"];
  if (!has(x, keys) && !has(x, [...keys, "boot_ms"])) return false;
  if ("boot_ms" in x && x.boot_ms !== null && !Number.isSafeInteger(x.boot_ms)) return false;
  if (x.schema !== "cat.operator.chain-health/1" || !iso(x.observed_at)) return false;
  if (!Array.isArray(x.links) || x.links.length === 0 || x.links.length > 16 || !x.links.every(validLink)) return false;
  return new Set(x.links.map(l => l.key)).size === x.links.length && validStability(x.stability);
}

/** Constante de module : un tableau littéral recréé à chaque rendu relancerait la lecture en boucle. */
const knownErrors: readonly string[] = [];
export type ChainHealthState = PassiveSnapshotState<ChainHealth>;
export const useChainHealth = (): ChainHealthState =>
  usePassiveSnapshot("/api/operator/v1/chain-health", validateChainHealth, knownErrors, "CHAIN_HEALTH", 60_000);
