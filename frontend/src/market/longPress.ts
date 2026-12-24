import { useEffect, useRef, type PointerEvent, type SyntheticEvent } from "react";

export const LONG_PRESS_MS = 500;
const MOVE_PX = 10;

/** Appui long : agit une fois, puis `consume` écarte le toucher simple que le navigateur envoie au relâchement. */
export function useLongPress(action: () => void) {
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const start = useRef({ x: 0, y: 0 });
  const fired = useRef(false);
  const latest = useRef(action);
  latest.current = action;
  const stop = () => clearTimeout(timer.current);
  useEffect(() => stop, []);
  return {
    consume: () => { const was = fired.current; fired.current = false; return was; },
    handlers: {
      onPointerDown: (event: PointerEvent) => {
        stop();
        fired.current = false;
        if (event.button) return;
        start.current = { x: event.clientX, y: event.clientY };
        timer.current = setTimeout(() => { fired.current = true; latest.current(); }, LONG_PRESS_MS);
      },
      // Le doigt qui défile annule l'appui.
      onPointerMove: (event: PointerEvent) => { if (Math.hypot(event.clientX - start.current.x, event.clientY - start.current.y) > MOVE_PX) stop(); },
      onPointerUp: stop, onPointerCancel: stop, onPointerLeave: stop,
      // Le menu du téléphone s'ouvrirait par-dessus la valeur ; le clic droit de la souris reste libre.
      onContextMenu: (event: SyntheticEvent) => { if (fired.current) event.preventDefault(); },
    },
  };
}
