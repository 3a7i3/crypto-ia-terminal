// MEO-BTC-01 — GET client of the publication feed. A pure function: no hook, no timer, no cache.
// Only HTTP 200 with a strict-JSON body and the exact feed envelope is "connected"; every other
// outcome is "unavailable" with a code, never an empty journal.

import { readStrictJson } from "./marketFlowJson";
import type { MeoCollection } from "./meoPublication";

export const MEO_FEED_ENDPOINT = "/api/operator/v1/meo/publications";
export const MEO_FEED_TIMEOUT_MS = 5_000;
export const MEO_FEED_MAX_BYTES = 4_001_024;
const FEED_SCHEMA = "cat.meo.publication-feed/0.1";
const KEYS = ["evidence_kind", "generated_at", "originals", "retention_days", "schema"];

const unavailable = (code: string): MeoCollection => ({ kind: "unavailable", code });

function errorCode(bytes: Uint8Array): string | null {
  const parsed = readStrictJson(bytes, 65_536);
  if (!parsed.ok || typeof parsed.value !== "object" || parsed.value === null || Array.isArray(parsed.value)) return null;
  const v = parsed.value as Record<string, unknown>;
  const code = v.error_code;
  return Object.keys(v).length === 1 && typeof code === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(code) ? code : null;
}

export async function fetchMeoFeed(signal?: AbortSignal): Promise<MeoCollection> {
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort, { once: true });
  const timer = setTimeout(() => controller.abort(), MEO_FEED_TIMEOUT_MS);
  try {
    let response: Response;
    try {
      response = await fetch(MEO_FEED_ENDPOINT, {
        method: "GET", cache: "no-store", redirect: "error", signal: controller.signal,
        headers: { Accept: "application/json" },
      });
    } catch {
      return unavailable(controller.signal.aborted ? "TIMEOUT" : "NETWORK");
    }
    let bytes: Uint8Array;
    try {
      bytes = new Uint8Array(await response.arrayBuffer());
    } catch {
      return unavailable("NETWORK");
    }
    if (response.status !== 200) return unavailable(errorCode(bytes) ?? `HTTP_${response.status}`);
    if (bytes.length > MEO_FEED_MAX_BYTES) return unavailable("BODY_TOO_LARGE");
    const parsed = readStrictJson(bytes, MEO_FEED_MAX_BYTES);
    if (!parsed.ok) return unavailable("INVALID_JSON");
    const doc = parsed.value as Record<string, unknown>;
    if (typeof doc !== "object" || doc === null || Array.isArray(doc) ||
      Object.keys(doc).sort().join() !== KEYS.join() || doc.schema !== FEED_SCHEMA ||
      (doc.evidence_kind !== "HISTORICAL" && doc.evidence_kind !== "SYNTHETIC") ||
      typeof doc.generated_at !== "string" || !Array.isArray(doc.originals) ||
      !doc.originals.every(item => typeof item === "string")) return unavailable("CONTRACT_INVALID");
    return {
      kind: "connected", originals: doc.originals as string[],
      evidenceKind: doc.evidence_kind, generatedAt: doc.generated_at,
    };
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}
