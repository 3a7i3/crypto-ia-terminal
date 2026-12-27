import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { isTape, TAPE_ASSETS, TAPE_URL, type Followed, type TapeDocs, type TapeView } from "./contract";

const TIMEOUT_MS = 20_000;
/** Sans réponse depuis ce délai, les valeurs gardées à l'écran sont retirées. */
const REFUSE_AFTER_MS = 10 * 60_000;
export const REFRESH_MS: Record<TapeView, number> = { assets: 30_000, live: 3_000, dom: 2_000, orders: 5_000, traders: 15_000, portfolio: 15_000, micro: 15_000, footprint: 15_000, profile: 30_000, derivatives: 30_000, history: 5 * 60_000, venues: 30_000, executions: 0 };

export type TapeState<T> =
  | { kind: "loading" }
  | { kind: "unavailable"; code: string; detail: string }
  /** `interrupted` : dernière réponse gardée pendant une coupure. */
  | { kind: "ready"; doc: T; interrupted: boolean };

const DETAIL: Record<string, string> = {
  TAPE_NOT_CONFIGURED: "La lecture des transactions n’est pas encore installée sur le serveur.",
  TAPE_ASSET_NOT_COLLECTED: "Les transactions de cette crypto ne sont pas lues en ce moment.",
  TAPE_VENUE_WITHOUT_ASSET: "Cet exchange n’a pas de contrat lu pour cette crypto.",
  TAPE_TRADERS_NOT_READ: "Les adresses ne sont lues que pour les cryptos fixes.",
  TAPE_ORDERS_MISSING: "Le serveur n’a pas encore publié de carnet d’ordres.",
  TAPE_ADDRESS_NOT_READ: "Cette adresse n’est plus dans la liste lue par le serveur : ses positions sont devenues trop petites, ou fermées.",
  TAPE_TRADERS_MISSING: "Le serveur n’a pas encore publié de positions d’adresses.",
  TAPE_DOM_NOT_INSTALLED: "La lecture en continu des carnets n’est pas encore installée sur le serveur.",
  TAPE_DOM_NOT_READ: "Le DOM en direct est lu pour BTC, ETH et SOL. Pour cette crypto, ajoute « Carnet d’ordres » avec le bouton Affichage et outils.",
  TAPE_DOM_EMPTY: "La lecture en continu des carnets n’a encore rien écrit.",
  TAPE_MISSING: "Le serveur n’a encore rien publié.",
  TAPE_EMPTY: "Aucune transaction lue sur cette période.",
  TAPE_INVALID: "Les données publiées ne respectent pas leur contrat.",
  CONTRACT: "Les données reçues ne respectent pas leur contrat.",
};
class TapeError extends Error { constructor(readonly code: string) { super(code); } }
export type TapeParams = Record<string, string | number | undefined>;

export function tapeQuery(params: TapeParams): string {
  const query = new URLSearchParams();
  for (const name of Object.keys(params).sort()) if (params[name] !== undefined) query.set(name, String(params[name]));
  return query.toString();
}

export function createTapeStore<V extends TapeView>(view: V, query: string) {
  type T = TapeDocs[V];
  const symbol = new URLSearchParams(query).get("symbol") ?? "";
  let state: TapeState<T> = { kind: "loading" };
  let held: { doc: T; at: number } | null = null;
  let sent = 0, answered = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const publish = (next: TapeState<T>) => { state = next; listeners.forEach(listener => listener()); };
  const refresh = async () => {
    const id = ++sent;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    try {
      const response = await fetch(`${TAPE_URL}${view}${query && `?${query}`}`, { signal: abort.signal, cache: "no-store" });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new TapeError(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
      if (!isTape(body, view, symbol)) throw new TapeError("CONTRACT");
      if (id < answered) return;
      answered = id;
      held = { doc: body, at: Date.now() };
      publish({ kind: "ready", doc: body, interrupted: false });
    } catch (error) {
      if (id < answered) return;
      answered = id;
      const code = error instanceof TapeError ? error.code : "NETWORK";
      if (held && Date.now() - held.at < REFUSE_AFTER_MS) publish({ kind: "ready", doc: held.doc, interrupted: true });
      else { held = null; publish({ kind: "unavailable", code, detail: DETAIL[code] ?? "La lecture a échoué. Nouvel essai automatique." }); }
    } finally { clearTimeout(timeout); }
  };
  const visible = () => { if (document.visibilityState === "visible") void refresh(); };
  return {
    refresh, get: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      if (listeners.size === 1) {
        void refresh();
        if (REFRESH_MS[view]) timer = setInterval(visible, REFRESH_MS[view]);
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
const IDLE = { subscribe: () => () => undefined, get: (): TapeState<never> => ({ kind: "loading" }) };
const IDLE_STATE = IDLE.get();

/** `params` nul : rien n'est demandé. */
export function useTape<V extends TapeView>(view: V, params: TapeParams | null): TapeState<TapeDocs[V]> {
  const query = params && tapeQuery(params);
  const store = useMemo(() => query === null ? null : createTapeStore(view, query), [view, query]);
  return useSyncExternalStore(store ? store.subscribe : IDLE.subscribe, store ? store.get : () => IDLE_STATE);
}

const NONE: Followed[] = [];
/** Cryptos lues en ce moment. Sans réponse, les fixes seules ; `known` dit si la liste vient du serveur. */
export function useTapeAssets(active = true): { symbols: string[]; followed: Followed[]; known: boolean; loading: boolean } {
  const state = useTape("assets", active ? {} : null);
  const doc = state.kind === "ready" ? state.doc : null;
  return useMemo(() => ({ symbols: doc ? [...doc.fixed, ...doc.followed.map(item => item.symbol)] : TAPE_ASSETS,
    followed: doc?.followed ?? NONE, known: !!doc, loading: state.kind === "loading" }), [doc, state.kind]);
}

/** Pendant qu'un simple réglage est relu, garde la réponse précédente du même sujet (actif, source, période). */
export function useSteady<T>(state: TapeState<T>, subject: string): TapeState<T> {
  const held = useRef<{ subject: string; state: TapeState<T> } | null>(null);
  useEffect(() => { if (state.kind !== "loading") held.current = { subject, state }; }, [state, subject]);
  return state.kind === "loading" && held.current?.subject === subject ? held.current.state : state;
}
