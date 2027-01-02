import { useMemo, useSyncExternalStore } from "react";
import { utcTime } from "./format";
import { isVenue, type Venue } from "./radarContract";
import { INTERVALS, type Interval, type MicroDoc, type MicroFreshness, type MicroState, type PerpCandle } from "./microContract";

/** Bougies d'un actif classé, recopiées par l'API depuis la publication du collecteur. */
export const CANDLES_URL = "/api/operator/v1/market/candles";
export const CANDLES_REFRESH_MS = 30_000;
const MINUTE_MS = 60_000, TIMEOUT_MS = 15_000, LATE_AFTER_MS = 180_000, REFUSE_AFTER_MS = 2 * 3_600_000;
const STEP_MS: Record<Interval, number> = { "1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000 };

interface Served { doc: MicroDoc; read_ms: number; served_ms: number; late: boolean; price_minute_ms: number; price_until_ms: number; price_late: boolean }
class CandlesError extends Error { constructor(readonly code: string) { super(code); } }

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const decimal = (v: unknown): v is string => typeof v === "string" && /^\d+(\.\d+)?$/.test(v);

function candle(row: unknown, step: number): PerpCandle {
  if (!Array.isArray(row) || row.length !== 7 || !finite(row[0]) || row[0] % step || !row.slice(1, 6).every(decimal) || typeof row[6] !== "boolean")
    throw new CandlesError("CONTRACT");
  const [open_ms, o, h, l, c, amount, closed] = row as [number, string, string, string, string, string, boolean];
  const bar = { open_ms, open: Number(o), high: Number(h), low: Number(l), close: Number(c), amount_usdt: Number(amount), closed,
    text: { open: o, high: h, low: l, close: c, amount } };
  if (!(bar.low > 0 && bar.low <= Math.min(bar.open, bar.close) && bar.high >= Math.max(bar.open, bar.close))) throw new CandlesError("CONTRACT");
  return bar;
}

const NO_TRADES = "les transactions ne sont pas encore collectées";
export function parseCandles(body: unknown, symbol: string, interval: Interval): Served {
  const raw = body as Record<string, unknown>;
  const step = STEP_MS[interval];
  const ok = !!raw && raw.schema === "market-candles/2" && isVenue(raw.venue) && raw.product === "PERP" && raw.symbol === symbol
    && raw.interval === interval && INTERVALS.includes(interval) && raw.step_ms === step && finite(raw.read_ms) && finite(raw.served_ms)
    && typeof raw.late === "boolean" && decimal(raw.price) && (raw.change_24h_pct === null || finite(raw.change_24h_pct)) && Array.isArray(raw.rows)
    && typeof raw.price_late === "boolean" && finite(raw.price_minute_ms) && raw.price_minute_ms % MINUTE_MS === 0
    && raw.price_until_ms === Math.min(raw.price_minute_ms + MINUTE_MS, raw.read_ms) && raw.price_until_ms >= raw.price_minute_ms;
  if (!ok) throw new CandlesError("CONTRACT");
  const rows = (raw.rows as unknown[]).map(row => candle(row, step));
  if (rows.some((row, i) => i > 0 && row.open_ms <= rows[i - 1].open_ms)) throw new CandlesError("CONTRACT");
  const read_ms = raw.read_ms as number, price_minute_ms = raw.price_minute_ms as number, change = raw.change_24h_pct as number | null;
  return {
    read_ms, served_ms: raw.served_ms as number, late: raw.late as boolean,
    price_minute_ms, price_until_ms: raw.price_until_ms as number, price_late: raw.price_late as boolean,
    doc: {
      symbol, venue: raw.venue as Venue, price: { value: raw.price as string, minute_ms: price_minute_ms },
      change_24h_pct: change === null ? { ok: false, reason: "minute de la veille absente" } : { ok: true, value: change },
      candles: rows.length ? { ok: true, value: { rows, step_ms: step, aggressorColours: false } } : { ok: false, reason: "aucune bougie complète publiée" },
      flow: { ok: false, reason: NO_TRADES }, zones: { ok: false, reason: NO_TRADES }, largeTrades: { ok: false, reason: NO_TRADES },
    },
  };
}

const DETAIL: Record<string, string> = {
  CANDLES_NOT_CONFIGURED: "La lecture des bougies n’est pas encore installée sur le serveur.",
  CANDLES_MISSING: "Seuls les actifs du classement ont des bougies. Celui-ci n’en a pas en ce moment.",
  CANDLES_TOO_OLD: "Les dernières bougies datent de plus de deux heures ; elles ne sont plus affichées.",
  CANDLES_INVALID: "Les bougies publiées ne respectent pas leur contrat ; elles ne sont pas affichées.",
  CONTRACT: "Les bougies reçues ne respectent pas leur contrat ; elles ne sont pas affichées.",
};

async function read(symbol: string, interval: Interval, signal: AbortSignal): Promise<Served> {
  const response = await fetch(`${CANDLES_URL}?symbol=${encodeURIComponent(symbol)}&interval=${interval}`, { signal, cache: "no-store" });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new CandlesError(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
  return parseCandles(body, symbol, interval);
}

/** Lecture d'un contrat et d'une unité de temps ; une réponse plus ancienne que celle affichée est ignorée. */
export function createCandlesStore(symbol: string, interval: Interval) {
  let state: MicroState = { kind: "loading" };
  let held: (Served & { receivedAt: number }) | null = null;
  let sent = 0, answered = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const publish = (next: MicroState) => { state = next; listeners.forEach(listener => listener()); };

  const refresh = async () => {
    const id = ++sent;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    try {
      const served = await read(symbol, interval, abort.signal);
      if (id < answered || (held && served.read_ms < held.read_ms)) return;
      answered = id;
      held = { ...served, receivedAt: Date.now() };
      publish({ kind: "ready", doc: served.doc, freshness: { read_ms: served.read_ms, late: served.late, interrupted: false, price_minute_ms: served.price_minute_ms, price_late: served.price_late } });
    } catch (error) {
      if (id < answered) return;
      answered = id;
      const code = error instanceof CandlesError ? error.code : "NETWORK";
      // Pendant une coupure, l'âge continue de courir depuis la dernière heure du serveur.
      const now = held ? held.served_ms + Date.now() - held.receivedAt : 0;
      const age = held ? now - held.read_ms : Infinity;
      if (!held || code === "CANDLES_TOO_OLD" || age > REFUSE_AFTER_MS) {
        held = null;
        publish({ kind: "unavailable", title: "Bougies indisponibles", detail: DETAIL[code] ?? "La lecture a échoué. Nouvel essai automatique." });
      } else publish({ kind: "ready", doc: held.doc, freshness: { read_ms: held.read_ms, late: age > LATE_AFTER_MS, interrupted: true,
        price_minute_ms: held.price_minute_ms, price_late: now - held.price_until_ms > LATE_AFTER_MS } });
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
        timer = setInterval(visible, CANDLES_REFRESH_MS);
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

export function useLiveMicro(symbol: string, interval: Interval): MicroState {
  const store = useMemo(() => createCandlesStore(symbol, interval), [symbol, interval]);
  return useSyncExternalStore(store.subscribe, store.get);
}
/** Texte et ton de la ligne de fraîcheur sous le graphique. */
export function candlesFreshness({ read_ms, late, interrupted, price_minute_ms, price_late }: MicroFreshness): { text: string; warn: boolean } {
  const at = `${utcTime(read_ms)} UTC`;
  if (interrupted) return { text: `Lecture interrompue · bougies de ${at}`, warn: true };
  if (price_late && !late) return { text: `Lues à ${at} · prix de ${utcTime(price_minute_ms)}`, warn: true };
  return late ? { text: `En retard · lues à ${at}`, warn: true } : { text: `Lues à ${at}`, warn: false };
}
