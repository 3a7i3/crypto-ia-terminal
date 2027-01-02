import { useEffect, useRef } from "react";

/** Glissement net, court et horizontal, commencé loin des bords (Android s'y réserve le geste Retour). */
export const SWIPE = { distance: 60, edge: 28, ms: 700, slope: 2 };
export interface Point { x: number; y: number; at: number }
export function swipeOf(from: Point, to: Point, width: number): "left" | "right" | null {
  const dx = to.x - from.x, dy = to.y - from.y;
  if (from.x < SWIPE.edge || from.x > width - SWIPE.edge || to.at - from.at > SWIPE.ms) return null;
  return Math.abs(dx) < SWIPE.distance || Math.abs(dx) < SWIPE.slope * Math.abs(dy) ? null : dx < 0 ? "left" : "right";
}
/** Le doigt sert déjà à autre chose ici : graphique qui se déplace, tableau plus large que l'écran, curseur, saisie. */
export function ownsHorizontal(target: EventTarget | null): boolean {
  for (let node = target instanceof Element ? target : null; node && node !== document.body; node = node.parentElement) {
    if (node.matches("input, select, textarea, [contenteditable], .mk-chart, .mk-studies")) return true;
    if (node.scrollWidth > node.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(node).overflowX)) return true;
  }
  return false;
}

/** Vers la droite : ouvre la liste des domaines à gauche. Vers la gauche : la referme. */
export function useDomainSwipe(open: boolean, setOpen: (open: boolean) => void) {
  const latest = useRef({ open, setOpen });
  latest.current = { open, setOpen };
  useEffect(() => {
    let from: Point | null = null;
    const start = (event: TouchEvent) => {
      const touch = event.touches[0];
      from = event.touches.length === 1 && (latest.current.open || !ownsHorizontal(event.target)) ? { x: touch.clientX, y: touch.clientY, at: event.timeStamp } : null;
    };
    const end = (event: TouchEvent) => {
      const touch = event.changedTouches[0], way = from && touch && swipeOf(from, { x: touch.clientX, y: touch.clientY, at: event.timeStamp }, window.innerWidth);
      from = null;
      if (way && (way === "right") !== latest.current.open) latest.current.setOpen(way === "right");
    };
    const cancel = () => { from = null; };
    window.addEventListener("touchstart", start, { passive: true });
    window.addEventListener("touchend", end, { passive: true });
    window.addEventListener("touchcancel", cancel, { passive: true });
    return () => { window.removeEventListener("touchstart", start); window.removeEventListener("touchend", end); window.removeEventListener("touchcancel", cancel); };
  }, []);
}
