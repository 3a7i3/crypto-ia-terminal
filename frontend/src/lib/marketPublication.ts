import { usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

/** DATA-05: declared historical qualification of the served MARKET artifact. */
export interface MarketPublicationDeclaration {
  catalogue_id: string; data_generated_at_utc: string; intended_use: "HISTORICAL_FROZEN";
  note: string; published_at_utc: string; reference: string;
}
export interface MarketPublication {
  schema_version: "1.0.0"; product: "MarketPublicationQualification"; authority: "DATA_GOVERNANCE_REVIEW"; mode: "READ_ONLY";
  publication_class: "HISTORICAL_FROZEN" | "UNDECLARED"; artifact_sha256: string;
  declaration: MarketPublicationDeclaration | null; checked_at_utc: string;
}
const exact = (x: unknown, keys: readonly string[]): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x) && Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const utc = (x: unknown): x is string => typeof x === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(x) && Number.isFinite(Date.parse(x));
const text = (x: unknown, max = 400): x is string => typeof x === "string" && x.length > 0 && x.length <= max;

export function validateMarketPublication(x: unknown): x is MarketPublication {
  if (!exact(x, ["schema_version", "product", "authority", "mode", "publication_class", "artifact_sha256", "declaration", "checked_at_utc"])) return false;
  if (x.schema_version !== "1.0.0" || x.product !== "MarketPublicationQualification" || x.authority !== "DATA_GOVERNANCE_REVIEW" || x.mode !== "READ_ONLY") return false;
  if (typeof x.artifact_sha256 !== "string" || !/^[0-9a-f]{64}$/.test(x.artifact_sha256) || !utc(x.checked_at_utc)) return false;
  if (x.publication_class === "UNDECLARED") return x.declaration === null;
  if (x.publication_class !== "HISTORICAL_FROZEN") return false;
  const d = x.declaration;
  return exact(d, ["catalogue_id", "data_generated_at_utc", "intended_use", "note", "published_at_utc", "reference"]) &&
    typeof d.catalogue_id === "string" && /^D\d{2}$/.test(d.catalogue_id) && d.intended_use === "HISTORICAL_FROZEN" &&
    utc(d.data_generated_at_utc) && utc(d.published_at_utc) && Date.parse(d.data_generated_at_utc) <= Date.parse(d.published_at_utc) &&
    text(d.note) && text(d.reference, 64);
}

const errors = ["MARKET_PUBLICATION_REGISTRY_INVALID", "MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE"];
export type MarketPublicationState = PassiveSnapshotState<MarketPublication>;
export const useMarketPublication = (): MarketPublicationState =>
  usePassiveSnapshot("/api/operator/v1/market-publication", validateMarketPublication, errors, "MARKET_PUBLICATION", 300_000);
