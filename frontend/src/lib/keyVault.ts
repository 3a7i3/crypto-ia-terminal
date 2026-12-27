import { usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

/** État du coffre : présence et dernière lecture. L'application ne reçoit jamais une clé. */
export interface VaultKey {
  id: string; label: string; purpose: string; environment: "data" | "demo" | "real"; rights: "public_data" | "read_account" | "trade";
  service: string; state: "ABSENT" | "PRESENT" | "UNSAFE"; added_s: number | null; read_ms: number | null; error_ms: number | null;
}
export interface KeyVault { schema: "cat.operator.key-vault/1"; status: "FRESH" | "STALE"; age_s: number; keys: VaultKey[] }

const FIELDS = ["id", "label", "purpose", "environment", "rights", "service", "state", "added_s", "read_ms", "error_ms"];
const has = (x: unknown, keys: readonly string[]): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x) && Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const uint = (x: unknown) => Number.isSafeInteger(x) && (x as number) >= 0;
const text = (x: unknown) => typeof x === "string" && x.length > 0 && x.length <= 120;

function validKey(k: unknown): k is VaultKey {
  return has(k, FIELDS) && typeof k.id === "string" && /^[a-z0-9][a-z0-9-]{0,31}$/.test(k.id) && [k.label, k.purpose, k.service].every(text) &&
    ["data", "demo", "real"].includes(k.environment as string) && ["public_data", "read_account", "trade"].includes(k.rights as string) &&
    ["ABSENT", "PRESENT", "UNSAFE"].includes(k.state as string) && [k.added_s, k.read_ms, k.error_ms].every(v => v === null || uint(v)) &&
    (k.state === "ABSENT") === (k.added_s === null);
}

export function validateKeyVault(x: unknown): x is KeyVault {
  return has(x, ["schema", "status", "age_s", "keys"]) && x.schema === "cat.operator.key-vault/1" && ["FRESH", "STALE"].includes(x.status as string) &&
    uint(x.age_s) && Array.isArray(x.keys) && x.keys.length <= 32 && x.keys.every(validKey) && new Set(x.keys.map(k => k.id)).size === x.keys.length;
}

const errors = ["KEY_VAULT_NOT_INSTALLED", "KEY_VAULT_INVALID"];
export const useKeyVault = (): PassiveSnapshotState<KeyVault> =>
  usePassiveSnapshot("/api/operator/v1/keys", validateKeyVault, errors, "KEY_VAULT", 60_000);
