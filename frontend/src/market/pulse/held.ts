import { useRef } from "react";

/** Pendant la lecture d'une autre durée, garde la réponse précédente du même sujet : l'écran ne se vide pas et ne saute pas. */
export function useHeld<T>(value: T | null, subject: string, waiting: boolean): T | null {
  const held = useRef<{ subject: string; value: T } | null>(null);
  if (value !== null) held.current = { subject, value };
  return value ?? (waiting && held.current?.subject === subject ? held.current.value : null);
}
