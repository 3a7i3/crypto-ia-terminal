import React, { useEffect, useMemo, useRef } from "react";
import type { BookColumn } from "./contract";
import type { Frame } from "./PriceFrame";

/** Couleurs, de peu à beaucoup d'ordres ; le graphique est à l'inverse de la page. */
const RAMP = { dark: [[8, 11, 18], [19, 48, 98], [43, 108, 196], [118, 190, 246], [255, 240, 176]], light: [[255, 255, 255], [205, 224, 250], [120, 168, 238], [42, 88, 200], [16, 24, 92]] };
const colorOf = (ramp: number[][], share: number) => {
  const at = Math.min(1, share) * 4, i = Math.min(3, Math.floor(at));
  return `rgb(${ramp[i].map((value, k) => Math.round(value + (ramp[i + 1][k] - value) * (at - i))).join(" ")})`;
};
/** Montant qui prend la couleur la plus forte : dépassé par un niveau sur cent, pour qu'un seul mur n'éteigne pas les autres. */
export function brightest(columns: BookColumn[]): number {
  const held = columns.flatMap(([, , buy, sell]) => buy.map((value, i) => value + sell[i])).filter(value => value > 0).sort((a, b) => a - b);
  return held[Math.floor(held.length * 0.99)] ?? 1;
}

/** Fond du graphique : ordres en attente par bougie et par prix. Un prix que personne ne publie reste vide. */
export const BookHeat: React.FC<{ columns: { x: number; book: BookColumn }[]; step: number; frame: Frame; height: number }> = ({ columns, step, frame, height }) => {
  const canvas = useRef<HTMLCanvasElement>(null), { plot, slot, high, low } = frame, most = useMemo(() => brightest(columns.map(item => item.book)), [columns]);
  useEffect(() => {
    const node = canvas.current, context = node?.getContext?.("2d");
    if (!node || !context) return;
    const y = (price: number) => height * (high - price) / (high - low);
    const paint = () => {
      const scale = window.devicePixelRatio || 1, ramp = RAMP[document.documentElement.dataset.theme === "dark" ? "light" : "dark"];
      node.width = Math.round(plot * scale); node.height = Math.round(height * scale);
      for (const { x, book: [, first, buy, sell, exchanges] } of columns) {
        const left = Math.round(x * scale), wide = Math.round((x + slot) * scale) - left;
        for (let i = 0; i < buy.length; i++) {
          const top = Math.round(y((first + i + 1) * step) * scale), bottom = Math.round(y((first + i) * step) * scale);
          if (!exchanges[i] || bottom < 0 || top > node.height) continue;
          context.fillStyle = colorOf(ramp, (buy[i] + sell[i]) / most);
          context.fillRect(left, top, wide, Math.max(1, bottom - top));
        }
      }
    };
    paint();
    const observer = new MutationObserver(paint);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, [columns, step, plot, slot, high, low, height, most]);
  return <canvas ref={canvas} style={{ width: plot, height }} aria-hidden="true" />;
};
