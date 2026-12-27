import type React from "react";
import { useEffect, useRef, useState } from "react";
import { AUTO, fitted, pan, resolve, reveal, stretch, zoom, type Extent, type Tall, type View } from "./chartView";

const TAP_PX = 6;
/** Hauteur de doigt, en pixels, qui double presque l'échelle des prix. */
const STRETCH_PX = 130;
interface Gesture { view: View; tall: Tall; x: number; y: number; axis: "time" | "price" | null; distance: number; /** Écart vertical des deux doigts. */ rise: number; anchor: number; slot: number; moved: boolean }
/** Place des bougies : bords du tracé, largeur d'une bougie, centre de la première en bougies. */
export interface Geometry { left: number; right: number; slot: number; lead: number; /** Zone des prix. */ top: number; bottom: number }

/** Fenêtre visible et bougie lue d'un graphique. `aim` : la hauteur touchée compte, un appui ailleurs sur la même bougie déplace le réticule. Un doigt glisse de côté dans le temps, de haut en bas dans l'échelle des prix, deux doigts zooment, un appui lit une bougie. */
export function useChartView(ref: React.RefObject<HTMLDivElement>, extent: Extent, count: number, aim = false) {
  const [view, setView] = useState<View>({ count, end: null });
  const [tall, setTall] = useState<Tall>(AUTO);
  const [picked, setPicked] = useState<number | null>(null);
  /** Hauteur pointée dans le graphique ; nulle quand la bougie est choisie au clavier. */
  const [level, setLevel] = useState<number | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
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
  const bind = ({ left, right, slot, lead, top, bottom }: Geometry) => {
    const localX = (clientX: number) => clientX - (ref.current?.getBoundingClientRect().left ?? 0);
    const point = (event: React.PointerEvent, at: number | null) => { setPicked(at); setLevel(event.clientY - (ref.current?.getBoundingClientRect().top ?? 0)); };
    const anchorAt = (clientX: number) => (localX(clientX) - left) / (right - left);
    const slotAt = (clientX: number) => Math.min(seen.end - 1, Math.max(seen.start, Math.round((localX(clientX) - left) / slot - lead) + seen.start));
    wheel.current = event => setView(zoom(view, Math.exp(Math.max(-60, Math.min(60, event.deltaY)) / 100), anchorAt(event.clientX), extent));
    const begin = (moved: boolean) => {
      const held = [...pointers.current.values()], xs = held.map(item => item.x);
      const middle = xs.reduce((sum, value) => sum + value, 0) / (xs.length || 1);
      gesture.current = xs.length ? { view, tall, y: held[0].y, axis: null, x: middle, distance: Math.abs(xs[0] - (xs[1] ?? xs[0])), rise: Math.abs(held[0].y - (held[1] ?? held[0]).y), slot, moved, anchor: anchorAt(middle) } : null;
    };
    const down = (event: React.PointerEvent) => {
      if (event.button || pointers.current.size > 1) return;
      pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY ?? 0 });
      begin(pointers.current.size > 1);
    };
    const move = (event: React.PointerEvent) => {
      const from = gesture.current;
      if (!pointers.current.has(event.pointerId) || !from) {
        if (event.pointerType === "mouse") point(event, slotAt(event.clientX));
        return;
      }
      pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY ?? 0 });
      const held = [...pointers.current.values()], xs = held.map(item => item.x), by = held[0].y - from.y;
      // Deux doigts l’un au-dessus de l’autre : le prix ; côte à côte : le temps.
      if (xs.length > 1 && from.rise > from.distance) setTall(stretch(from.tall, Math.max(from.rise, 20) / Math.max(Math.abs(held[0].y - held[1].y), 20), 0));
      else if (xs.length > 1) setView(zoom(from.view, Math.max(from.distance, 20) / Math.max(Math.abs(xs[0] - xs[1]), 20), from.anchor, extent));
      else if (from.axis || Math.max(Math.abs(xs[0] - from.x), Math.abs(by)) > TAP_PX) {
        if (!from.moved) event.currentTarget.setPointerCapture?.(event.pointerId);
        from.moved = true;
        // Le premier mouvement choisit le sens : le geste ne mélange pas le temps et le prix.
        from.axis ??= Math.abs(by) > Math.abs(xs[0] - from.x) ? "price" : "time";
        if (from.axis === "price") { const at = from.y - (ref.current?.getBoundingClientRect().top ?? 0); setTall(stretch(from.tall, Math.exp(by / STRETCH_PX), 1 - 2 * (at - top) / (bottom - top))); return; }
        setView(pan(from.view, Math.round((from.x - xs[0]) / from.slot), extent));
      }
    };
    const up = (event: React.PointerEvent) => {
      if (!pointers.current.delete(event.pointerId)) return;
      const tap = event.type === "pointerup" && gesture.current?.moved === false;
      if (tap && event.pointerType !== "mouse") { const at = slotAt(event.clientX);
        const near = !aim || Math.abs(event.clientY - (ref.current?.getBoundingClientRect().top ?? 0) - (level ?? 0)) <= 2 * TAP_PX;
        point(event, at === picked && near ? null : at);
      }
      begin(true);
    };
    return { down, move, up };
  };
  const leave = (event: React.PointerEvent) => { if (event.pointerType === "mouse" && !gesture.current) setPicked(null); };
  const cursor = picked !== null && picked >= seen.start && picked < seen.end ? picked : null;
  const go = (next: View, at: number | null = picked) => { setView(next); setPicked(at); setLevel(null); };
  const latest = () => { setTall(AUTO); go({ ...view, end: null }, null); };
  /** `factor` > 1 montre plus de bougies ; le bord droit ne bouge pas. */
  const scale = (factor: number) => go(zoom(view, factor, 1, extent));
  const key = (event: React.KeyboardEvent) => {
    if (event.shiftKey && (event.key === "ArrowUp" || event.key === "ArrowDown")) { event.preventDefault(); return setTall(stretch(tall, event.key === "ArrowUp" ? 0.8 : 1.25, 0)); }
    const by = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (by) { const at = Math.min(extent.end - 1, Math.max(extent.first, (cursor ?? seen.end) + by)); go(reveal(view, at, extent), at); }
    else if (event.key === "+" || event.key === "-") scale(event.key === "+" ? 0.7 : 1.4);
    else if (event.key === "Home") go(reveal(view, extent.first, extent), extent.first);
    else if (event.key === "End") latest();
    else if (event.key === "Escape" && picked !== null) setPicked(null);
    else return;
    event.preventDefault();
  };
  return { seen, cursor, level, bind, leave, key, scale, latest, following: seen.end === extent.end,
    /** Échelle des prix choisie au doigt, appliquée à l'échelle automatique. */ fit: (range: { high: number; low: number }) => fitted(range, tall), auto: tall === AUTO || tall.tall === 1 };
}
