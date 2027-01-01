import { useState, useSyncExternalStore } from "react";

/** Valeur qui change à chaque geste : seuls les dessins qui la lisent se refont, pas la page. */
export interface Spot<T> { get: () => T; set: (next: T) => void; subscribe: (listener: () => void) => () => void }
const same = (a: unknown, b: unknown): boolean => Object.is(a, b) || (typeof a === "object" && typeof b === "object" && a !== null && b !== null
  && Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([key, value]) => same(value, (b as Record<string, unknown>)[key])));
export function createSpot<T>(start: T): Spot<T> {
  let value = start;
  const listeners = new Set<() => void>();
  return { get: () => value, set: next => { if (same(value, next)) return; value = next; listeners.forEach(listener => listener()); },
    subscribe: listener => { listeners.add(listener); return () => { listeners.delete(listener); }; } };
}
export const useNewSpot = <T,>(start: T): Spot<T> => useState(() => createSpot(start))[0];
export const useSpot = <T,>(spot: Spot<T>): T => useSyncExternalStore(spot.subscribe, spot.get);
