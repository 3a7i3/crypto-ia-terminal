import type React from "react";
import { useEffect, useRef, useState } from "react";
import { pan, resolve, reveal, zoom, type Extent, type View } from "./chartView";

const TAP_PX = 6;
interface Gesture { view: View; x: number; distance: number; anchor: number; slot: number; moved: boolean }
/** Place des bougies : bords du tracé, largeur d'une bougie, centre de la première en bougies. */
export interface Geometry { left: number; right: number; slot: number; lead: number }

/** Fenêtre visible et bougie lue d'un graphique. Un doigt déplace, deux doigts zooment, un appui lit une bougie. */
export function useChartView(ref: React.RefObject<HTMLDivElement>, extent: Extent, count: number) {
  const [view, setView] = useState<View>({ count, end: null });
  const [picked, setPicked] = useState<number | null>(null);
  const pointers = useRef(new Map<number, number>());
  const gesture = useRef<Gesture | null>(null);
  const seen = resolve(view, extent);
  // Ctrl + molette, ou pincement du pavé tactile : le même zoom que deux doigts. La molette seule fait défiler la page.
  const wheel = useRef<(event: WheelEvent) => void>(() => {});
  const filled = extent.end > extent.first;
  useEffect(() => {
    const node = ref.current;
    const listen = (event: WheelEvent) => { if (event.ctrlKey) { event.preventDefault(); wheel.current(event); } };
    node?.addEventListener("wheel", listen, { passive: false });
    return () => node?.removeEventListener("wheel", listen);
  }, [ref, filled]);
  const bind = ({ left, right, slot, lead }: Geometry) => {
    const localX = (clientX: number) => clientX - (ref.current?.getBoundingClientRect().left ?? 0);
    const anchorAt = (clientX: number) => (localX(clientX) - left) / (right - left);
    const slotAt = (clientX: number) => Math.min(seen.end - 1, Math.max(seen.start, Math.round((localX(clientX) - left) / slot - lead) + seen.start));
    wheel.current = event => setView(zoom(view, Math.exp(Math.max(-60, Math.min(60, event.deltaY)) / 100), anchorAt(event.clientX), extent));
    const begin = (moved: boolean) => {
      const xs = [...pointers.current.values()];
      const middle = xs.reduce((sum, value) => sum + value, 0) / (xs.length || 1);
      gesture.current = xs.length ? { view, x: middle, distance: Math.abs(xs[0] - (xs[1] ?? xs[0])), slot, moved, anchor: anchorAt(middle) } : null;
    };
    const down = (event: React.PointerEvent) => {
      if (event.button || pointers.current.size > 1) return;
      pointers.current.set(event.pointerId, event.clientX);
      begin(pointers.current.size > 1);
    };
    const move = (event: React.PointerEvent) => {
      const from = gesture.current;
      if (!pointers.current.has(event.pointerId) || !from) {
        if (event.pointerType === "mouse") setPicked(slotAt(event.clientX));
        return;
      }
      pointers.current.set(event.pointerId, event.clientX);
      const xs = [...pointers.current.values()];
      if (xs.length > 1) setView(zoom(from.view, Math.max(from.distance, 20) / Math.max(Math.abs(xs[0] - xs[1]), 20), from.anchor, extent));
      else if (from.moved || Math.abs(xs[0] - from.x) > TAP_PX) {
        if (!from.moved) event.currentTarget.setPointerCapture?.(event.pointerId);
        from.moved = true;
        setView(pan(from.view, Math.round((from.x - xs[0]) / from.slot), extent));
      }
    };
    const up = (event: React.PointerEvent) => {
      if (!pointers.current.delete(event.pointerId)) return;
      const tap = event.type === "pointerup" && gesture.current?.moved === false;
      if (tap && event.pointerType !== "mouse") { const at = slotAt(event.clientX); setPicked(at === picked ? null : at); }
      begin(true);
    };
    return { down, move, up };
  };
  const leave = (event: React.PointerEvent) => { if (event.pointerType === "mouse" && !gesture.current) setPicked(null); };
  const cursor = picked !== null && picked >= seen.start && picked < seen.end ? picked : null;
  const go = (next: View, at: number | null = picked) => { setView(next); setPicked(at); };
  const latest = () => go({ ...view, end: null }, null);
  /** `factor` > 1 montre plus de bougies ; le bord droit ne bouge pas. */
  const scale = (factor: number) => go(zoom(view, factor, 1, extent));
  const key = (event: React.KeyboardEvent) => {
    const by = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (by) { const at = Math.min(extent.end - 1, Math.max(extent.first, (cursor ?? seen.end) + by)); go(reveal(view, at, extent), at); }
    else if (event.key === "+" || event.key === "-") scale(event.key === "+" ? 0.7 : 1.4);
    else if (event.key === "Home") go(reveal(view, extent.first, extent), extent.first);
    else if (event.key === "End") latest();
    else if (event.key === "Escape" && picked !== null) setPicked(null);
    else return;
    event.preventDefault();
  };
  return { seen, cursor, bind, leave, key, scale, latest, following: seen.end === extent.end };
}
