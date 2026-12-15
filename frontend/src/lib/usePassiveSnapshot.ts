import { useEffect, useState } from "react";

/** Nature de l'échec d'une lecture (SYS-04) : une panne réseau n'est pas une donnée invalide. */
export type SnapshotErrorKind = "TRANSPORT" | "TIMEOUT" | "HTTP" | "SOURCE" | "CONTRACT";

/**
 * `receivedAt` / `lastValidAt` sont des instants monotones du navigateur (performance.now()), jamais
 * une heure murale : ils servent à faire expirer une assurance côté téléphone (SYS04-A03).
 */
export type PassiveSnapshotState<T> =
  | { status: "loading" }
  | { status: "success"; snapshot: T; receivedAt?: number; requestedAt?: number; suspended?: boolean }
  | { status: "error"; code: string; kind?: SnapshotErrorKind; httpStatus?: number; lastValidAt?: number | null };

const READ_TIMEOUT_MS = 10_000;
export const monotonicNow = (): number =>
  typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();

type Listener = () => void;
interface Entry<T> {
  state: PassiveSnapshotState<T>;
  listeners: Set<Listener>;
  lastValidAt: number | null;
  timer?: ReturnType<typeof setTimeout>;
  controller?: AbortController;
  generation: number;
  paused: boolean;
  stop: () => void;
}

/**
 * Un seul lecteur par (endpoint, cadence, préfixe), partagé par tous les composants montés : deux vues
 * qui lisent la même source ne doublent plus les requêtes. Le lecteur s'arrête et s'efface quand le
 * dernier abonné se démonte. Les lectures restent sérialisées (une requête en vol au plus).
 */
const registry = new Map<string, Entry<unknown>>();

/** Pour les tests : nombre de lecteurs actifs. */
export const activeSnapshotReaders = (): number => registry.size;

function hidden(): boolean {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

function createEntry<T>(key: string, endpoint: string, validate: (x: unknown) => x is T, known: readonly string[], prefix: string, intervalMs: number): Entry<T> {
  const entry: Entry<T> = { state: { status: "loading" }, listeners: new Set(), lastValidAt: null, generation: 0, paused: false, stop: () => {} };
  const publish = (next: PassiveSnapshotState<T>) => { entry.state = next; entry.listeners.forEach(l => l()); };
  const fail = (code: string, kind: SnapshotErrorKind, httpStatus?: number) =>
    ({ status: "error", code, kind, httpStatus, lastValidAt: entry.lastValidAt }) as PassiveSnapshotState<T>;

  async function load() {
    clearTimeout(entry.timer);
    entry.timer = undefined;
    entry.controller?.abort();
    if (entry.paused) return;
    const generation = ++entry.generation;
    const controller = new AbortController();
    entry.controller = controller;
    let timedOut = false;
    const requestTimer = setTimeout(() => { timedOut = true; controller.abort(); }, READ_TIMEOUT_MS);
    let next: PassiveSnapshotState<T>;
    try {
      const read = async (): Promise<PassiveSnapshotState<T>> => {
        const requestedAt = monotonicNow();
        const response = await fetch(endpoint, { method: "GET", signal: controller.signal });
        if (!response.ok) {
          // Un corps d'erreur peut ne pas être du JSON (500 text/plain) : c'est une réponse du serveur, pas une coupure.
          let body: unknown = null;
          try { body = await response.json(); } catch { body = null; }
          const code = typeof body === "object" && body !== null && "error_code" in body && typeof body.error_code === "string" &&
            known.includes(body.error_code) ? body.error_code : `${prefix}_SOURCE_ERROR`;
          return fail(code, code === `${prefix}_SOURCE_ERROR` ? "HTTP" : "SOURCE", response.status);
        }
        let body: unknown;
        try { body = await response.json(); } catch (error) {
          if (controller.signal.aborted) throw error;
          return fail(`${prefix}_CONTRACT_ERROR`, "CONTRACT", response.status);
        }
        if (!validate(body)) return fail(`${prefix}_CONTRACT_ERROR`, "CONTRACT", response.status);
        return { status: "success", snapshot: body, requestedAt, receivedAt: monotonicNow() };
      };
      const abort = new Promise<never>((_, reject) => {
        controller.signal.addEventListener("abort", () => reject(new Error("ABORTED")), { once: true });
      });
      next = await Promise.race([read(), abort]);
    } catch {
      next = fail(`${prefix}_TRANSPORT_ERROR`, timedOut ? "TIMEOUT" : "TRANSPORT");
    } finally {
      clearTimeout(requestTimer);
    }
    // Réponse hors d'ordre ou lecteur arrêté/suspendu : on l'ignore.
    if (generation !== entry.generation || !registry.has(key) || entry.paused) return;
    if (next.status === "success") entry.lastValidAt = next.receivedAt ?? monotonicNow();
    publish(next);
    entry.timer = setTimeout(load, intervalMs);
  }

  const onVisibility = () => {
    if (hidden()) {
      // Veille / arrière-plan : aucune lecture ; l'expiration des assurances est calculée au retour.
      entry.paused = true;
      // Le temps monotone peut se figer pendant la veille. Une nouvelle réponse lèvera le doute.
      if (entry.state.status === "success") publish({ ...entry.state, suspended: true });
      entry.generation++;
      entry.controller?.abort();
      clearTimeout(entry.timer);
      entry.timer = undefined;
    } else if (entry.paused) {
      entry.paused = false;
      void load(); // nouvelle mesure demandée immédiatement au retour
    }
  };
  const onOnline = () => { if (!entry.paused) void load(); };
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
  if (typeof window !== "undefined") window.addEventListener("online", onOnline);
  entry.stop = () => {
    entry.generation++;
    entry.controller?.abort();
    clearTimeout(entry.timer);
    if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
    if (typeof window !== "undefined") window.removeEventListener("online", onOnline);
  };
  entry.paused = hidden();
  if (!entry.paused) void load();
  return entry;
}

/** GET passif, sérialisé, borné à 10 s ; une erreur remplace la vérité précédente (sans l'effacer de lastValidAt). */
export function usePassiveSnapshot<T>(endpoint: string, validate: (x: unknown) => x is T, known: readonly string[], prefix: string, intervalMs = 20_000): PassiveSnapshotState<T> {
  const key = `${endpoint}\u0000${intervalMs}\u0000${prefix}`;
  const [state, setState] = useState<PassiveSnapshotState<T>>(() => (registry.get(key)?.state as PassiveSnapshotState<T>) ?? { status: "loading" });
  useEffect(() => {
    let entry = registry.get(key) as Entry<T> | undefined;
    if (!entry) {
      registry.set(key, {} as Entry<unknown>); // réservé avant la première lecture (vérifiée par load)
      entry = createEntry(key, endpoint, validate, known, prefix, intervalMs);
      registry.set(key, entry as Entry<unknown>);
    }
    const current = entry;
    const listener = () => setState(current.state);
    current.listeners.add(listener);
    setState(current.state);
    return () => {
      current.listeners.delete(listener);
      if (current.listeners.size === 0) { registry.delete(key); current.stop(); }
    };
  }, [key, endpoint, validate, known, prefix, intervalMs]);
  return state;
}
