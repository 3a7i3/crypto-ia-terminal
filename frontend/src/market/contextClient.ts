import { useSyncExternalStore } from "react";
import { isVenue, type Venue } from "./radarContract";

/** EX-MKT-06 · positions ouvertes, financement, écart à l'indice et historique du classement.
 *  Le producteur mesure et date ; l'interface formate. `PENDING` : heure à venir. `ABSENT` : relevé manquant. */
export const CONTEXT_URL = "/api/operator/v1/market/context";
export const CONTEXT_REFRESH_MS = 60_000;
export const STEPS = ["15m", "1h", "4h", "24h"] as const;
export type Step = (typeof STEPS)[number];
export const STEP_LABEL: Record<Step, string> = { "15m": "15 min", "1h": "1 h", "4h": "4 h", "24h": "24 h" };
const TIMEOUT_MS = 15_000, LATE_AFTER_MS = 180_000, REFUSE_AFTER_MS = 2 * 3_600_000;

export type Measure = { state: "READ"; pct: number } | { state: "PENDING" } | { state: "ABSENT" };
export type Measures = Record<Step, Measure>;
export interface AssetContext {
  observed_ms: number | null;
  held_contracts: string | null;
  held_usdt: string | null;
  held_changes: Measures;
  funding_pct: number | null;
  index_price: string | null;
  fair_price: string | null;
  gap_pct: number | null;
}
export interface RankEntry {
  symbol: string;
  window_end_ms: number;
  rank: number;
  multiple: number;
  partial: boolean;
  /** Exchange où le prix est relevé, à l'entrée comme ensuite. */
  venue: Venue;
  price: string;
  observed_ms: number;
  after: Measures;
}
export interface ContextDoc {
  schema: "market-context/2";
  venue: "MEXC";
  product: "PERP";
  generated_ms: number;
  window_end_ms: number;
  top: number;
  history: { since_ms: number | null; last_ms: number | null; day_read: number; day_expected: number; unverified: number };
  assets: Record<string, AssetContext>;
  entries: RankEntry[];
}
export type ContextState =
  | { kind: "loading" }
  | { kind: "unavailable"; detail: string }
  /** `late` : la lecture chaque minute a pris du retard, sur le serveur ou jusqu'à l'écran. */
  | { kind: "ready"; doc: ContextDoc; late: boolean };

type Served = ContextDoc & { served_ms: number; late: boolean };
class ContextError extends Error { constructor(readonly code: string) { super(code); } }

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const nullable = (v: unknown) => v === null || finite(v);
const decimal = (v: unknown) => typeof v === "string" && /^\d+(\.\d+)?$/.test(v);
const maybeDecimal = (v: unknown) => v === null || decimal(v);
const measures = (v: Measures | undefined) => !!v && STEPS.every(step => {
  const item = v[step];
  return item?.state === "READ" ? finite(item.pct) : item?.state === "PENDING" || item?.state === "ABSENT";
});
const validAsset = (a: AssetContext) => !!a && nullable(a.observed_ms) && maybeDecimal(a.held_contracts) && maybeDecimal(a.held_usdt)
  && nullable(a.funding_pct) && maybeDecimal(a.index_price) && maybeDecimal(a.fair_price) && nullable(a.gap_pct) && measures(a.held_changes);
const validEntry = (e: RankEntry) => !!e && typeof e.symbol === "string" && finite(e.window_end_ms) && finite(e.rank) && finite(e.multiple)
  && typeof e.partial === "boolean" && isVenue(e.venue) && decimal(e.price) && finite(e.observed_ms) && measures(e.after);

export function parseContext(body: unknown): Served {
  const doc = body as Served;
  const h = doc?.history;
  const ok = !!doc && doc.schema === "market-context/2" && doc.venue === "MEXC" && doc.product === "PERP" && finite(doc.generated_ms)
    && finite(doc.window_end_ms) && finite(doc.top) && finite(doc.served_ms) && typeof doc.late === "boolean"
    && !!h && nullable(h.since_ms) && nullable(h.last_ms) && finite(h.day_read) && finite(h.day_expected) && finite(h.unverified)
    && !!doc.assets && typeof doc.assets === "object" && Object.values(doc.assets).every(validAsset)
    && Array.isArray(doc.entries) && doc.entries.every(validEntry);
  if (!ok) throw new ContextError("CONTRACT");
  return doc;
}

async function read(signal: AbortSignal): Promise<Served> {
  const response = await fetch(CONTEXT_URL, { signal, cache: "no-store" });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ContextError(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
  return parseContext(body);
}

const DETAIL: Record<string, string> = {
  CONTEXT_NOT_CONFIGURED: "relevés pas encore installés sur le serveur",
  CONTEXT_MISSING: "aucun relevé publié pour le moment",
  CONTEXT_TOO_OLD: "le dernier relevé date de plus de deux heures",
  CONTEXT_INVALID: "les relevés publiés ne respectent pas leur contrat",
  CONTRACT: "les relevés reçus ne respectent pas leur contrat",
};

/** Une collecte partagée ; une réponse plus ancienne que celle affichée est ignorée. */
export function createContextStore() {
  let state: ContextState = { kind: "loading" };
  let held: { doc: Served; receivedAt: number } | null = null;
  let sent = 0, answered = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const publish = (next: ContextState) => { state = next; listeners.forEach(listener => listener()); };

  const refresh = async () => {
    const id = ++sent;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    try {
      const doc = await read(abort.signal);
      if (id < answered || (held && doc.generated_ms < held.doc.generated_ms)) return;
      answered = id;
      held = { doc, receivedAt: Date.now() };
      publish({ kind: "ready", doc, late: doc.late });
    } catch (error) {
      if (id < answered) return;
      answered = id;
      const code = error instanceof ContextError ? error.code : "NETWORK";
      // Pendant une coupure, l'âge continue de courir depuis la dernière heure du serveur.
      const age = held ? held.doc.served_ms + Date.now() - held.receivedAt - held.doc.generated_ms : Infinity;
      if (!held || code === "CONTEXT_TOO_OLD" || age > REFUSE_AFTER_MS) {
        held = null;
        publish({ kind: "unavailable", detail: DETAIL[code] ?? "la lecture a échoué, nouvel essai automatique" });
      } else publish({ kind: "ready", doc: held.doc, late: age > LATE_AFTER_MS });
    } finally { clearTimeout(timeout); }
  };
  const visible = () => { if (document.visibilityState === "visible") void refresh(); };
  return {
    refresh,
    get: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      if (listeners.size === 1) {
        void refresh();
        timer = setInterval(visible, CONTEXT_REFRESH_MS);
        document.addEventListener("visibilitychange", visible);
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size) return;
        clearInterval(timer);
        document.removeEventListener("visibilitychange", visible);
      };
    },
  };
}

const store = createContextStore();
export const useLiveContext = () => useSyncExternalStore(store.subscribe, store.get);
