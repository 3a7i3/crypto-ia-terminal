// MEO-LIVE-01 — GET client of the raw live tape. Display only: "LIVE · brut, non analysé".
// Only HTTP 200 with a strict-JSON body and the exact envelope is "live"; every other outcome is
// "unavailable" with the server code (MEO_LIVE_STALE, …), never an empty tape. Prices and quantities
// stay the exact Kraken text; nothing here computes a value.

import { readStrictJson } from "./marketFlowJson";

export const MEO_LIVE_ENDPOINT = "/api/operator/v1/meo/live";
export const MEO_LIVE_REFRESH_MS = 2_000;   // decision D2 (GO 2026-12-06 19:59Z)
export const MEO_LIVE_TIMEOUT_MS = 4_000;
export const MEO_LIVE_MAX_BYTES = 1_000_000;
const SCHEMA_01 = "cat.meo.live-trades/0.1";
const SCHEMA = "cat.meo.live-trades/0.2";
export const MEO_OBSERVER_IDS = ["A01", "A02", "A03", "A04", "A05", "A06"] as const;
const KEYS = ["counts", "evidence_kind", "generated_at", "instrument_id", "label", "last_frame_at", "market_type",
  "minutes", "nature", "schema", "slice_id", "state", "state_reason", "state_since", "trades", "venue"];
const TRADE_KEYS = ["price", "qty", "received_at", "side", "snapshot", "time", "trade_id"];
const MINUTE_KEYS = ["buy_qty", "close", "high", "low", "minute", "open", "partial", "sell_qty", "trades", "unknown_side_qty"];
const DEC = /^(0|[1-9][0-9]{0,15})(\.[0-9]{1,18})?$/;
const ISO_MS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;

export type MeoLiveTrade = { trade_id: string; side: "buy" | "sell" | "UNKNOWN"; price: string; qty: string;
  time: string; received_at: string; snapshot: boolean };
export type MeoLiveMinute = { minute: string; trades: number; buy_qty: string; sell_qty: string;
  unknown_side_qty: string; open: string; high: string; low: string; close: string; partial: boolean };
export type MeoLiveTape = {
  label: string; evidence_kind: "LIVE" | "SYNTHETIC"; generated_at: string;
  state: "RECEIVING" | "INTERRUPTED"; state_reason: string | null; state_since: string | null;
  slice_id: string | null; last_frame_at: string | null; trades: MeoLiveTrade[]; minutes: MeoLiveMinute[];
  observers?: MeoLiveObservers;
};
/** Direct values of one observer (schema 0.2): exact texts, counts, states; ``reason`` says why a value is null. */
export type MeoLiveObserverValues = Record<string, string | number | boolean | null | string[]> & { reason: string | null };
export type MeoLiveObservers = { minute: string | null } & Record<(typeof MEO_OBSERVER_IDS)[number], MeoLiveObserverValues>;
export type MeoLive = { kind: "loading" } | { kind: "live"; tape: MeoLiveTape } | { kind: "unavailable"; code: string };

const keysAre = (v: unknown, keys: string[]) => typeof v === "object" && v !== null && !Array.isArray(v) &&
  Object.keys(v).sort().join() === keys.join();
const iso = (v: unknown) => v === null || (typeof v === "string" && ISO_MS.test(v));
const dec = (v: unknown) => typeof v === "string" && DEC.test(v);

const scalar = (v: unknown) => v === null || typeof v === "string" || typeof v === "boolean" ||
  Number.isInteger(v) || (Array.isArray(v) && v.length <= 30 && v.every(x => x === null || typeof x === "string"));

/** Shape check of the observers block (display only, B02): six entries, each with a ``reason``. */
export function readMeoLiveObservers(v: unknown): MeoLiveObservers | null {
  if (!keysAre(v, ["minute", ...MEO_OBSERVER_IDS].sort())) return null;
  const o = v as Record<string, unknown>;
  if (o.minute !== null && typeof o.minute !== "string") return null;
  const ok = MEO_OBSERVER_IDS.every(id => {
    const e = o[id];
    if (typeof e !== "object" || e === null || Array.isArray(e)) return false;
    const r = e as Record<string, unknown>;
    return "reason" in r && (r.reason === null || typeof r.reason === "string") && Object.keys(r).length <= 24 &&
      Object.values(r).every(scalar);
  });
  return ok ? o as unknown as MeoLiveObservers : null;
}

/** Strict check of the tape; ``null`` when anything differs from the contract. */
export function readMeoLiveTape(doc: unknown): MeoLiveTape | null {
  const d0 = doc as Record<string, unknown> | null;
  const v02 = typeof d0 === "object" && d0 !== null && d0.schema === SCHEMA;
  if (!keysAre(doc, v02 ? [...KEYS, "observers"].sort() : KEYS)) return null;
  const d = doc as Record<string, unknown>;
  if (v02 && !readMeoLiveObservers(d.observers)) return null;
  if ((d.schema !== SCHEMA && d.schema !== SCHEMA_01) || d.nature !== "LIVE_RAW" || (d.evidence_kind !== "LIVE" && d.evidence_kind !== "SYNTHETIC") ||
    typeof d.label !== "string" || !iso(d.generated_at) || d.generated_at === null ||
    (d.state !== "RECEIVING" && d.state !== "INTERRUPTED") || (d.state === "RECEIVING") !== (d.state_reason === null) ||
    (d.state_reason !== null && typeof d.state_reason !== "string") || !iso(d.state_since) || !iso(d.last_frame_at) ||
    (d.slice_id !== null && typeof d.slice_id !== "string") ||
    !Array.isArray(d.trades) || d.trades.length > 500 || !Array.isArray(d.minutes) || d.minutes.length > 30) return null;
  const tradesOk = d.trades.every(t => {
    if (!keysAre(t, TRADE_KEYS)) return false;
    const r = t as Record<string, unknown>;
    return typeof r.trade_id === "string" && ["buy", "sell", "UNKNOWN"].includes(r.side as string) && dec(r.price) &&
      dec(r.qty) && typeof r.time === "string" && iso(r.received_at) && typeof r.snapshot === "boolean";
  });
  const minutesOk = d.minutes.every(m => {
    if (!keysAre(m, MINUTE_KEYS)) return false;
    const r = m as Record<string, unknown>;
    return typeof r.minute === "string" && Number.isInteger(r.trades) && typeof r.partial === "boolean" &&
      ["buy_qty", "sell_qty", "unknown_side_qty", "open", "high", "low", "close"].every(k => dec(r[k]));
  });
  return tradesOk && minutesOk ? d as unknown as MeoLiveTape : null;
}

function errorCode(bytes: Uint8Array): string | null {
  const parsed = readStrictJson(bytes, 65_536);
  if (!parsed.ok || typeof parsed.value !== "object" || parsed.value === null || Array.isArray(parsed.value)) return null;
  const v = parsed.value as Record<string, unknown>;
  return Object.keys(v).length === 1 && typeof v.error_code === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(v.error_code)
    ? v.error_code : null;
}

export async function fetchMeoLive(signal?: AbortSignal): Promise<MeoLive> {
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort, { once: true });
  const timer = setTimeout(() => controller.abort(), MEO_LIVE_TIMEOUT_MS);
  try {
    let response: Response;
    let bytes: Uint8Array;
    try {
      response = await fetch(MEO_LIVE_ENDPOINT, { method: "GET", cache: "no-store", redirect: "error",
        signal: controller.signal, headers: { Accept: "application/json" } });
      bytes = new Uint8Array(await response.arrayBuffer());
    } catch {
      return { kind: "unavailable", code: controller.signal.aborted ? "TIMEOUT" : "NETWORK" };
    }
    if (response.status !== 200) return { kind: "unavailable", code: errorCode(bytes) ?? `HTTP_${response.status}` };
    const parsed = readStrictJson(bytes, MEO_LIVE_MAX_BYTES);
    if (!parsed.ok) return { kind: "unavailable", code: "INVALID_JSON" };
    const tape = readMeoLiveTape(parsed.value);
    return tape ? { kind: "live", tape } : { kind: "unavailable", code: "CONTRACT_INVALID" };
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}
