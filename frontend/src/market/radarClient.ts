import { useSyncExternalStore } from "react";
import { isVenue, VENUES, type RadarDoc, type RadarRow, type RadarState, type VenuePart } from "./radarContract";
import { utcTime } from "./format";

/** Lecture unique du classement publié : tous les écrans du Marché partagent cette collecte. */
export const RADAR_URL = "/api/operator/v1/market/scanner-radar";
export const RADAR_REFRESH_MS = 30_000;
const TIMEOUT_MS = 15_000;
/** Même limite que l'API : au-delà, un classement gardé en mémoire n'est plus montré. */
const REFUSE_AFTER_MS = 2 * 3_600_000;

type Served = RadarDoc & { served_ms: number; late: boolean };
class RadarError extends Error { constructor(readonly code: string) { super(code); } }

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const nullable = (v: unknown) => v === null || finite(v);
const text = (v: unknown): v is string => typeof v === "string" && v !== "";

const validPart = (part: VenuePart) => !!part && isVenue(part.venue) && text(part.volume_usdt) && text(part.usual_usdt) && finite(part.share_pct)
  && nullable(part.rank) && nullable(part.multiple) && (part.rank === null) === (part.multiple === null);

function validRow(row: RadarRow, index: number): boolean {
  if (!row || typeof row !== "object" || ![row.symbol, row.base, row.quote].every(text)) return false;
  if (!nullable(row.change_pct) || !Array.isArray(row.closes) || !row.closes.every(nullable)) return false;
  if (row.price !== null && !(text(row.price?.value) && finite(row.price.observed_ms))) return false;
  // Seule l'amplitude est qualifiée en réel : toute autre observation est refusée.
  if (row.observation !== null && !(row.observation?.kind === "price_range" && finite(row.observation.pct))) return false;
  if (!Array.isArray(row.venues) || !row.venues.every(validPart) || !Array.isArray(row.left_out)) return false;
  return row.status === "RANKED"
    ? isVenue(row.lead?.venue) && row.venues.length > 0 && row.rank === index + 1 && finite(row.multiple) && finite(row.open) && text(row.volume_usdt) && text(row.usual_usdt) && text(row.median_7d_usdt) && row.reason === null
    : row.status === "EXCLUDED" && row.rank === null && row.multiple === null && text(row.reason);
}

export function parseRadar(body: unknown): Served {
  const doc = body as Served;
  const ok = !!doc && doc.schema === "market-radar/4" && doc.product === "PERP"
    && doc.reference_windows === 672 && doc.same_hour_windows === 63 && doc.window?.minutes === 15 && finite(doc.window.start_ms) && finite(doc.window.end_ms)
    && finite(doc.generated_ms) && finite(doc.served_ms) && typeof doc.late === "boolean"
    && finite(doc.coverage?.contracts) && finite(doc.coverage.read) && finite(doc.coverage.ranked)
    && Array.isArray(doc.venues) && doc.venues.length === VENUES.length && doc.venues.every((item, i) => item?.venue === VENUES[i] && finite(item.read) && finite(item.contracts))
    && Array.isArray(doc.rows) && doc.rows.length > 0 && doc.rows.every(validRow)
    && new Set(doc.rows.map(row => row.symbol)).size === doc.rows.length;
  if (!ok) throw new RadarError("CONTRACT");
  return doc;
}

async function read(signal: AbortSignal): Promise<Served> {
  const response = await fetch(RADAR_URL, { signal, cache: "no-store" });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new RadarError(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
  return parseRadar(body);
}

const DETAIL: Record<string, string> = {
  RADAR_NOT_CONFIGURED: "La lecture des volumes n’est pas encore installée sur le serveur.",
  RADAR_MISSING: "La lecture des volumes n’a encore rien publié.",
  RADAR_TOO_OLD: "Le dernier classement date de plus de deux heures ; il n’est plus affiché.",
  RADAR_INVALID: "Le classement publié ne respecte pas son contrat ; il n’est pas affiché.",
  CONTRACT: "Le classement reçu ne respecte pas son contrat ; il n’est pas affiché.",
};
const unavailable = (code: string): RadarState =>
  ({ kind: "unavailable", title: "Classement indisponible", detail: DETAIL[code] ?? "La lecture a échoué. Nouvel essai automatique." });

/** Une collecte : heure du serveur, dernière réponse admise, réponses anciennes ignorées. */
export function createRadarStore() {
  let state: RadarState = { kind: "loading" };
  let held: { doc: Served; receivedAt: number } | null = null;
  let sent = 0, answered = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const publish = (next: RadarState) => { state = next; listeners.forEach(listener => listener()); };

  const refresh = async () => {
    const id = ++sent;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    try {
      const doc = await read(abort.signal);
      // Réponse partie avant une réponse déjà admise, ou publication plus ancienne : ignorée.
      if (id < answered || (held && doc.generated_ms < held.doc.generated_ms)) return;
      answered = id;
      held = { doc, receivedAt: Date.now() };
      publish({ kind: "ready", doc, asOf: doc.served_ms, late: doc.late });
    } catch (error) {
      if (id < answered) return;
      answered = id;
      const code = error instanceof RadarError ? error.code : "NETWORK";
      const asOf = held ? held.doc.served_ms + Date.now() - held.receivedAt : 0;
      if (!held || code === "RADAR_TOO_OLD" || asOf - held.doc.window.end_ms > REFUSE_AFTER_MS) { held = null; publish(unavailable(code)); }
      else publish({ kind: "ready", doc: held.doc, asOf, late: held.doc.late, interrupted: `dernière à ${utcTime(held.doc.served_ms)}` });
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
        timer = setInterval(visible, RADAR_REFRESH_MS);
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

const store = createRadarStore();
export const useLiveRadar = () => useSyncExternalStore(store.subscribe, store.get);
