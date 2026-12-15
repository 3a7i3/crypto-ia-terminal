import { usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

/** DATA-04: capacity of each VM as published on that VM (never inferred here). */
export type HostRole = "operator" | "agents" | "laboratory";
export type HostStatus = "FRESH" | "STALE" | "MISSING" | "INVALID" | "FUTURE_TIMESTAMP";
export interface HostDisk { name: string; size_bytes: number; mounted: boolean }
export interface HostFilesystem {
  mount: string; fstype: string; total_bytes: number; used_bytes: number; available_bytes: number; usage_alert: boolean;
}
export interface HostSnapshot {
  schema: "cat.host-capacity/1"; host: string; role: HostRole; observed_at: string; cpu_count: number;
  memory: { total_bytes: number; available_bytes: number }; disks: HostDisk[]; filesystems: HostFilesystem[];
}
export interface HostRow { host: string; status: HostStatus; age_s: number | null; snapshot: HostSnapshot | null }
export interface HostCapacities {
  schema: "cat.operator.host-capacities/1"; stale_after_s: number; disk_alert_ratio: number; hosts: HostRow[];
}

const has = (x: unknown, keys: readonly string[]): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x) &&
  Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const uint = (x: unknown) => Number.isSafeInteger(x) && (x as number) >= 0;
const hostId = (x: unknown) => typeof x === "string" && /^[a-z0-9][a-z0-9-]{0,62}$/.test(x);

function validSnapshot(s: unknown, host: string): s is HostSnapshot {
  if (!has(s, ["schema", "host", "role", "observed_at", "cpu_count", "memory", "disks", "filesystems"])) return false;
  if (s.schema !== "cat.host-capacity/1" || s.host !== host || !["operator", "agents", "laboratory"].includes(s.role as string)) return false;
  if (typeof s.observed_at !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(s.observed_at)) return false;
  if (!uint(s.cpu_count) || (s.cpu_count as number) === 0) return false;
  const m = s.memory;
  if (!has(m, ["total_bytes", "available_bytes"]) || !uint(m.total_bytes) || !uint(m.available_bytes) ||
      (m.available_bytes as number) > (m.total_bytes as number)) return false;
  if (!Array.isArray(s.disks) || !Array.isArray(s.filesystems) || s.disks.length > 32 || s.filesystems.length > 32) return false;
  if (!s.disks.every(d => has(d, ["name", "size_bytes", "mounted"]) && typeof d.name === "string" &&
      uint(d.size_bytes) && typeof d.mounted === "boolean")) return false;
  return s.filesystems.every(f => has(f, ["mount", "fstype", "total_bytes", "used_bytes", "available_bytes", "usage_alert"]) &&
    typeof f.mount === "string" && f.mount.startsWith("/") && typeof f.fstype === "string" &&
    uint(f.total_bytes) && uint(f.used_bytes) && uint(f.available_bytes) && typeof f.usage_alert === "boolean" &&
    (f.used_bytes as number) + (f.available_bytes as number) <= (f.total_bytes as number));
}

function validRow(r: unknown): r is HostRow {
  if (!has(r, ["host", "status", "age_s", "snapshot"]) || !hostId(r.host)) return false;
  if (r.status === "FRESH" || r.status === "STALE") return uint(r.age_s) && validSnapshot(r.snapshot, r.host as string);
  return ["MISSING", "INVALID", "FUTURE_TIMESTAMP"].includes(r.status as string) && r.age_s === null && r.snapshot === null;
}

export function validateHostCapacities(x: unknown): x is HostCapacities {
  if (!has(x, ["schema", "stale_after_s", "disk_alert_ratio", "hosts"])) return false;
  if (x.schema !== "cat.operator.host-capacities/1" || !uint(x.stale_after_s) || typeof x.disk_alert_ratio !== "number" ||
      !(x.disk_alert_ratio > 0 && x.disk_alert_ratio < 1)) return false;
  if (!Array.isArray(x.hosts) || x.hosts.length === 0 || x.hosts.length > 8 || !x.hosts.every(validRow)) return false;
  return new Set(x.hosts.map(h => h.host)).size === x.hosts.length;
}

const errors = ["HOST_CAPACITY_NOT_CONFIGURED"];
export type HostCapacitiesState = PassiveSnapshotState<HostCapacities>;
export const useHostCapacities = (intervalMs = 60_000): HostCapacitiesState =>
  usePassiveSnapshot("/api/operator/v1/hosts", validateHostCapacities, errors, "HOST_CAPACITY", intervalMs);
