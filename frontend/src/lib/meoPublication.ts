const VERSION_01 = "cat.meo.expert-publication/0.1";
const VERSION_02 = "cat.meo.expert-publication/0.2";
const MAX_BYTES = 256 * 1024;
const MAX_REPORTS = 500;

/** 0.1: one report per slice, producer labelled EXPERT_AGENT (the label was wrong for real slices:
 * no Expert Agent exists). 0.2: one report per MEO observer (A01 Structure, A02 Flux, A04 Activité,
 * A05 Volatilité, A06 Qualité), producer kind OBSERVER, formatted by the deterministic reporter. Optional
 * ``facts`` (coverage and unknowns, no market value) is for machine readers and is not shown here. */
export type MeoProducer =
  | { kind: "EXPERT_AGENT"; id: string }
  | { kind: "OBSERVER"; id: string; method: string; family: string; reporter: string };

export type MeoPublication = {
  schema_version: typeof VERSION_01 | typeof VERSION_02;
  report_id: string;
  producer: MeoProducer;
  slice_id?: string;
  market: { venue: string; market_type: string; instrument_id: string };
  published_at?: string;
  analysis_period?: { start_at: string; end_at: string };
  content: { media_type: "text/plain"; body: string };
  references?: string[];
  limitations?: string[];
  nature: "REAL" | "FICTIVE";
};

export type MeoReport = { publication: MeoPublication; original: string };

export type MeoCollection =
  | { kind: "disconnected" }
  | { kind: "loading" }
  | { kind: "unavailable"; code: string }
  | { kind: "demo"; originals: readonly string[] }
  | {
      kind: "connected";
      originals: readonly string[];
      /** HISTORICAL = sealed real slices (nature REAL); SYNTHETIC = preprod venue (nature FICTIVE). */
      evidenceKind: "HISTORICAL" | "SYNTHETIC";
      generatedAt: string;
    };

export const DISCONNECTED: MeoCollection = { kind: "disconnected" };

const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const label = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;
const strings = (value: unknown) =>
  value === undefined || (Array.isArray(value) && value.every(item => typeof item === "string"));

function timestamp(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const match = /^(\d{4})-(\d{2})-(\d{2})T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,3})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(value);
  if (!match || !Number.isFinite(Date.parse(value))) return false;
  const calendarDate = value.slice(0, 10);
  return Number.isFinite(Date.parse(calendarDate)) &&
    new Date(calendarDate).toISOString().slice(0, 10) === calendarDate;
}

function valid(value: unknown): value is MeoPublication {
  if (!record(value)) return false;
  const { producer, market, content, published_at, analysis_period } = value;
  const producerOk = record(producer) && label(producer.id) && (
    value.schema_version === VERSION_01 ? producer.kind === "EXPERT_AGENT"
      : value.schema_version === VERSION_02 && producer.kind === "OBSERVER" &&
        label(producer.method) && label(producer.family) && label(producer.reporter));
  return producerOk && label(value.report_id) &&
    (value.slice_id === undefined || label(value.slice_id)) &&
    record(market) && label(market.venue) && label(market.market_type) && label(market.instrument_id) &&
    record(content) && content.media_type === "text/plain" && typeof content.body === "string" &&
    (published_at === undefined || timestamp(published_at)) &&
    (analysis_period === undefined || (record(analysis_period) &&
      timestamp(analysis_period.start_at) && timestamp(analysis_period.end_at) &&
      Date.parse(analysis_period.start_at) < Date.parse(analysis_period.end_at))) &&
    strings(value.references) && strings(value.limitations) &&
    (value.nature === "REAL" || value.nature === "FICTIVE");
}

function order(a: MeoReport, b: MeoReport): number {
  const left = a.publication.published_at;
  const right = b.publication.published_at;
  if (left && right) {
    const difference = Date.parse(right) - Date.parse(left);
    if (difference) return difference;
  }
  if (left && !right) return -1;
  if (right && !left) return 1;
  const aId = a.publication.report_id;
  const bId = b.publication.report_id;
  return aId < bId ? -1 : aId > bId ? 1 : 0;
}

export function readMeoCollection(collection: MeoCollection): { reports: MeoReport[]; errors: number } {
  if (collection.kind !== "demo" && collection.kind !== "connected") return { reports: [], errors: 0 };
  const expected = collection.kind === "connected" && collection.evidenceKind === "HISTORICAL" ? "REAL" : "FICTIVE";
  if (collection.originals.length > MAX_REPORTS) return { reports: [], errors: collection.originals.length };
  const reports = new Map<string, MeoReport>();
  const conflicts = new Set<string>();
  let errors = 0;
  const encoder = new TextEncoder();
  for (const original of collection.originals) {
    try {
      if (original.length > MAX_BYTES || encoder.encode(original).length > MAX_BYTES) throw new Error();
      const publication: unknown = JSON.parse(original);
      if (!valid(publication) || publication.nature !== expected ||
        (expected === "FICTIVE" && !publication.content.body.startsWith("Rapport fictif."))) throw new Error();

      const id = publication.report_id;
      const previous = reports.get(id);
      if (previous && previous.original !== original) conflicts.add(id);
      if (!previous) reports.set(id, { publication, original });
    } catch {
      errors += 1;
    }
  }
  for (const id of conflicts) reports.delete(id);
  return { reports: [...reports.values()].sort(order), errors: errors + conflicts.size };
}

/** Who produced a report, as shown to the operator. A real 0.1 report was made by the deterministic
 * reporter, never by an Expert Agent: its old label is named as such, not repeated. */
export function producerLabel(p: MeoPublication): string {
  if (p.producer.kind === "OBSERVER") return `Observateur ${p.producer.id} · ${p.producer.method}`;
  return p.nature === "REAL" ? `${p.producer.id} · ancienne étiquette « Expert Agent » (rapporteur, pas un agent)`
    : `Expert Agent (démo) · ${p.producer.id}`;
}

export function reportFilename(report: MeoReport): string {
  const safeId = report.publication.report_id.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 80);
  return `${report.publication.nature === "REAL" ? "meo" : "demo-meo"}-${safeId}.json`;
}
