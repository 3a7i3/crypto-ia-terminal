import { useMemo, useSyncExternalStore } from "react";
import type { Interval } from "../microContract";
import { parsePulse, PULSE_URL, type PulseDoc, type Weights } from "./contract";

/** Une seule lecture, déjà calculée : ni bougies des huit actifs, ni appel à un exchange depuis l'appareil. */
export const PULSE_REFRESH_MS = 30_000;
const TIMEOUT_MS = 15_000, LATE_AFTER_MS = 240_000, REFUSE_AFTER_MS = 2 * 3_600_000;
export type PulseState =
  | { kind: "loading" }
  | { kind: "unavailable"; code: string; detail: string }
  /** `late` : calculé avec l'heure du serveur ; continue de vieillir pendant une coupure. */
  | { kind: "ready"; doc: PulseDoc; late: boolean; interrupted: boolean };

const DETAIL: Record<string, string> = {
  PULSE_NOT_CONFIGURED: "Le calcul du marché global n’est pas encore installé sur le serveur.",
  PULSE_MISSING: "Aucune bougie des huit actifs n’a pu être lue.",
  PULSE_TOO_OLD: "Les dernières bougies datent de plus de deux heures ; elles ne sont plus affichées.",
  CONTRACT: "Les données reçues ne respectent pas leur contrat ; elles ne sont pas affichées.",
};
class PulseError extends Error { constructor(readonly code: string) { super(code); } }

export function createPulseStore(interval: Interval, weights: Weights) {
  let state: PulseState = { kind: "loading" }, held: { doc: PulseDoc; at: number } | null = null, sent = 0, answered = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const publish = (next: PulseState) => { state = next; listeners.forEach(listener => listener()); };
  const refresh = async () => {
    const id = ++sent, abort = new AbortController(), timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    try {
      const response = await fetch(`${PULSE_URL}?interval=${interval}&weights=${weights}`, { signal: abort.signal, cache: "no-store" });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new PulseError(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
      const doc = parsePulse(body, interval, weights);
      if (!doc) throw new PulseError("CONTRACT");
      // Une réponse plus ancienne, arrivée après une plus récente, ne fait jamais reculer l'écran.
      if (id < answered || (held && doc.end_ms < held.doc.end_ms)) return;
      answered = id;
      held = { doc, at: Date.now() };
      publish({ kind: "ready", doc, late: doc.late, interrupted: false });
    } catch (error) {
      if (id < answered) return;
      answered = id;
      const code = error instanceof PulseError ? error.code : "NETWORK", age = held ? held.doc.served_ms - held.doc.end_ms + Date.now() - held.at : Infinity;
      if (held && code !== "PULSE_TOO_OLD" && age < REFUSE_AFTER_MS) publish({ kind: "ready", doc: held.doc, late: held.doc.late || age > held.doc.step_ms + LATE_AFTER_MS, interrupted: true });
      else { held = null; publish({ kind: "unavailable", code, detail: DETAIL[code] ?? "La lecture a échoué. Nouvel essai automatique." }); }
    } finally { clearTimeout(timeout); }
  };
  const visible = () => { if (document.visibilityState === "visible") void refresh(); };
  return {
    refresh, get: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      if (listeners.size === 1) { void refresh(); timer = setInterval(visible, PULSE_REFRESH_MS); document.addEventListener("visibilitychange", visible); }
      return () => {
        listeners.delete(listener);
        if (listeners.size) return;
        clearInterval(timer);
        document.removeEventListener("visibilitychange", visible);
      };
    },
  };
}
export function usePulse(interval: Interval, weights: Weights): PulseState {
  const store = useMemo(() => createPulseStore(interval, weights), [interval, weights]);
  return useSyncExternalStore(store.subscribe, store.get);
}
