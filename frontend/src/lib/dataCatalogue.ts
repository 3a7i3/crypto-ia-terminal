import { usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

/** DATA-03: reviewed catalogue. Its date is a review date, not a live measurement. */
export type Temporal = "HISTORICAL" | "LIVE" | "MIXED" | "UNKNOWN" | "NOT_APPLICABLE";
export type CatalogueStatus = "RECENSEE" | "INACCESSIBLE" | "NON_RECENSEE";
export type OffVps = "NONE_OBSERVED" | "OUTSIDE_VPS" | "UNKNOWN";
export type ProfileP = "INCLUDED" | "PENDING_DECISION" | "EXCLUDED" | "NOT_IN_P";
export interface CatalogueEntry {
  id: string; label: string; temporal_nature: Temporal;
  catalogue_status: CatalogueStatus; status_detail: string | null;
  last_production: string | null; observed_at: string;
  quality: { controls: string | null; result: string | null };
  retention: { category: string; approved: string | null };
  recovery: { criticality: string; restore_level: string; export_required: string; method: string | null };
  off_vps_copy: OffVps;
  profile_p: { status: ProfileP; note: string | null };
  evidence: "V" | "R" | "H" | "U"; evidence_detail: string;
}
export interface DataCatalogue {
  schema_version: "1.0.0"; product: "DataCatalogue"; authority: "DATA_GOVERNANCE_REVIEW"; mode: "READ_ONLY";
  revision: string; source: { name: string; sha256: string };
  catalogue_observed_at_utc: string; decision_status: "PENDING_OPERATOR_ARBITRATION" | "ARBITRATED";
  entries: CatalogueEntry[]; catalogue_age_s: number;
}

const has = (x: unknown, keys: readonly string[]): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x) &&
  Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const text = (x: unknown, nullable = false) => x === null ? nullable :
  typeof x === "string" && x.length > 0 && x.length <= 600 && x === x.trim();
const oneOf = (x: unknown, values: readonly string[]) => typeof x === "string" && values.includes(x);
const stampMs = (x: unknown) => typeof x === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/.test(x)
  ? Date.parse(x) : NaN;
const observedMs = (x: unknown) => typeof x !== "string" ? NaN
  : /^\d{4}-\d{2}-\d{2}$/.test(x) ? Date.parse(`${x}T00:00:00Z`)
  : /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$/.test(x) ? Date.parse(`${x.slice(0, -1)}:00Z`) : NaN;

const entryKeys = ["id", "label", "temporal_nature", "catalogue_status", "status_detail", "last_production",
  "observed_at", "quality", "retention", "recovery", "off_vps_copy", "profile_p", "evidence", "evidence_detail"];
const topKeys = ["schema_version", "product", "authority", "mode", "revision", "source",
  "catalogue_observed_at_utc", "decision_status", "entries", "catalogue_age_s"];

function validEntry(e: unknown, reviewed: number): e is CatalogueEntry {
  if (!has(e, entryKeys) || typeof e.id !== "string" || !/^D\d{2}$/.test(e.id)) return false;
  if (!oneOf(e.temporal_nature, ["HISTORICAL", "LIVE", "MIXED", "UNKNOWN", "NOT_APPLICABLE"]) ||
      !oneOf(e.catalogue_status, ["RECENSEE", "INACCESSIBLE", "NON_RECENSEE"]) ||
      !oneOf(e.off_vps_copy, ["NONE_OBSERVED", "OUTSIDE_VPS", "UNKNOWN"]) ||
      !oneOf(e.evidence, ["V", "R", "H", "U"])) return false;
  if (!text(e.label) || !text(e.evidence_detail) || !text(e.status_detail, true) || !text(e.last_production, true)) return false;
  const observed = observedMs(e.observed_at);
  if (!Number.isFinite(observed) || observed > reviewed) return false;
  const { quality: q, retention: r, recovery: c, profile_p: p } = e;
  return has(q, ["controls", "result"]) && text(q.controls, true) && text(q.result, true) &&
    has(r, ["category", "approved"]) && text(r.category) && text(r.approved, true) &&
    has(c, ["criticality", "restore_level", "export_required", "method"]) && text(c.criticality) &&
    text(c.restore_level) && text(c.export_required) && text(c.method, true) &&
    has(p, ["status", "note"]) && oneOf(p.status, ["INCLUDED", "PENDING_DECISION", "EXCLUDED", "NOT_IN_P"]) && text(p.note, true);
}

export function validateDataCatalogue(x: unknown): x is DataCatalogue {
  if (!has(x, topKeys)) return false;
  if (x.schema_version !== "1.0.0" || x.product !== "DataCatalogue" || x.authority !== "DATA_GOVERNANCE_REVIEW" ||
      x.mode !== "READ_ONLY" || !text(x.revision) || !oneOf(x.decision_status, ["PENDING_OPERATOR_ARBITRATION", "ARBITRATED"])) return false;
  if (!has(x.source, ["name", "sha256"]) || !text(x.source.name) || typeof x.source.sha256 !== "string" ||
      !/^[0-9a-f]{64}$/.test(x.source.sha256)) return false;
  const reviewed = stampMs(x.catalogue_observed_at_utc);
  if (!Number.isFinite(reviewed) || !Number.isSafeInteger(x.catalogue_age_s) || (x.catalogue_age_s as number) < 0) return false;
  const entries = x.entries;
  if (!Array.isArray(entries) || entries.length === 0 || entries.length > 64) return false;
  if (!entries.every(e => validEntry(e, reviewed))) return false;
  return new Set(entries.map(e => e.id)).size === entries.length;
}

const errors = ["DATA_CATALOGUE_MISSING", "DATA_CATALOGUE_INVALID_ARTIFACT", "DATA_CATALOGUE_INVALID_SCHEMA", "DATA_CATALOGUE_FUTURE_TIMESTAMP"];
export type DataCatalogueState = PassiveSnapshotState<DataCatalogue>;
export const useDataCatalogue = (): DataCatalogueState =>
  usePassiveSnapshot("/api/operator/v1/data-catalogue", validateDataCatalogue, errors, "DATA_CATALOGUE", 300_000);
