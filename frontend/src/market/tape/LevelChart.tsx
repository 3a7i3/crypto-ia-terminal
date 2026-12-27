import React from "react";
import { useChartView } from "../useChartView";
import { ChartTools, Reticle, Ticks } from "./ChartParts";
import type { Ohlc, PortfolioPosition, WalletChart } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { px, stamp, useWidth } from "./ui";

const blank = (at: number): Ohlc => ({ at, o: null, h: null, l: null, c: null, gaps: [] });
interface Level { name: string; price: number; color: string }
const LABEL = 17;

/** Bougies d’un actif et les seuls niveaux qui comptent pour cette position : entrée, TP, SL et zone de liquidation. */
export const LevelChart: React.FC<{ chart: WalletChart; row: PortfolioPosition; now: number }> = ({ chart: doc, row, now }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 320 : 400, step = doc.step_ms, held = new Map(doc.bars.map(([at, o, h, l, c]) => [at, { at, o, h, l, c, gaps: [] } as Ohlc]));
  // Les heures qui suivent la dernière lecture restent vides : aucune bougie n’est inventée.
  const start = doc.bars.length ? doc.bars[0][0] : now, end = Math.floor(now / step) * step, all = Array.from({ length: Math.max(1, Math.round((end - start) / step) + 1) }, (_, i) => held.get(start + i * step) ?? blank(start + i * step)), first = start / step;
  const chart = useChartView(ref, { first, end: first + all.length }, 96, true), { seen, cursor } = chart;
  const bars = all.slice(seen.start - first, seen.end - first), drawn = bars.filter(bar => bar.h !== null), buy = "var(--mk-up)", sell = "var(--mk-down)";
  const levels: Level[] = [{ name: "Entrée", price: row.entry, color: "var(--mk-accent)" }, ...(row.exits ?? []).map(([kind, price]) => kind === "tp" ? { name: "TP", price, color: buy } : { name: "SL", price, color: sell }),
    ...(row.liquidation === null ? [] : [{ name: "Liquidation", price: row.liquidation, color: "var(--mk-amber)" }])];
  let high = Math.max(...drawn.map(bar => bar.h!)), low = Math.min(...drawn.map(bar => bar.l!)); const reach = high - low || high * 0.01, top = high + reach, floor = low - reach;
  // Un niveau entre dans le cadre tant qu’il n’écrase pas les bougies ; plus loin, son étiquette reste au bord.
  for (const { price } of levels) if (price <= top && price >= floor) { high = Math.max(high, price); low = Math.min(low, price); }
  const room = (high - low || high * 0.001) * 0.08, frame = drawn.length ? frameOf(bars, width, P, 0, { high: high + room, low: low - room }, chart.fit) : null, plot = frame?.plot ?? width - 54, slot = plot / bars.length;
  const { down, move, up } = chart.bind({ left: 0, right: plot, slot, lead: 0.5, top: 0, bottom: P }), height = P + 20;
  let last = -LABEL;
  const marks = frame ? levels.map(level => { const y = frame.y(level.price); return { ...level, y, out: y < 0 ? "↑" : y > P ? "↓" : "" }; }).sort((a, b) => b.price - a.price) : [];
  // Hors du cadre, une échelle d’ordres du même genre tient en une seule étiquette.
  const groups = new Map<string, typeof marks>(); marks.forEach((mark, i) => { const key = mark.out ? mark.name + mark.out : String(i); groups.set(key, [...(groups.get(key) ?? []), mark]); });
  const placed = [...groups.values()].map(group => { const label = Math.max(last + LABEL, Math.min(P - 4, Math.max(13, group[0].y - 5))); last = label; return { ...group[0], label, text: `${group.length > 1 ? `${group.length} ${group[0].name} : ${px(group.at(-1)!.price)} à ` : `${group[0].name} `}${px(group[0].price)} ${group[0].out}` }; });
  // Trop de niveaux en bas : les étiquettes remontent ensemble.
  const lift = Math.max(0, last - (P - 4)), zone = frame && row.liquidation !== null ? Math.min(P, Math.max(0, frame.y(row.liquidation))) : null, above = row.side === "short";
  return <><div ref={ref} className="mk-chart mk-invert" role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Majuscule et flèches haut ou bas pour l’échelle des prix, Début et Fin pour la première et la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={chart.leave} onKeyDown={chart.key}>
      <svg width={width} height={height} role="img" aria-label="Entrée, TP, SL et liquidation de la position">
        <Ticks bars={bars} slot={slot} plot={plot} bottom={P} height={height} />
        {frame ? <>{zone !== null && <rect data-testid="zone-liquidation" x="0" width={plot} y={above ? 0 : zone} height={above ? zone : P - zone} fill="var(--mk-amber)" opacity=".16" />}
          <PriceFrame bars={bars} frame={frame} width={width} height={P} live={chart.following} />
          {placed.map((level, i) => <g key={i} data-testid="niveau">{!level.out && <path d={`M0 ${level.y}H${plot}`} stroke={level.color} strokeWidth="1.5" strokeDasharray={level.name === "Entrée" ? undefined : "6 4"} />}
            <text x="5" y={level.label - lift} className="mk-level" style={{ fill: level.color }}>{level.text}</text></g>)}
          {cursor !== null && <Reticle bar={all[cursor - first]} x={(cursor - seen.start + 0.5) * slot} frame={frame} level={chart.level} width={width} plot={plot} price={P} bottom={P} />}</> : <text x="4" y={P / 2} className="mk-tick">aucun prix lu sur cette période</text>}
      </svg></div>
    <ChartTools chart={chart} />
    <p className="mk-note">{row.exits === null || row.exits === undefined ? "Ses TP et SL ne sont pas encore lus. " : row.exits.length ? "" : "Aucun TP ni SL posé. "}{row.liquidation === null && "Pas de prix de liquidation publié. "}Bougies d’une heure d’Hyperliquid, lues à {stamp(doc.at, now)} UTC.</p></>;
};
