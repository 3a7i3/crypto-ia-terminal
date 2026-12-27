import React from "react";
import { useChartView } from "../useChartView";
import { ChartTools, Reticle, Ticks } from "./ChartParts";
import type { TapeState } from "./client";
import type { Fill, HistoryDoc, Ohlc, PortfolioPosition, WaitingCoin } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { NBSP, px, stamp, usd, useWidth } from "./ui";

const BANDS = 32;
/** Bougies d’une crypto et prix où ce portefeuille a ouvert : bandes, montants à droite, entrée moyenne, liquidation, et ses exécutions. */
export const EntryChart: React.FC<{ past: TapeState<HistoryDoc>; row: PortfolioPosition | null; fills: Fill[]; coin: string; waiting: WaitingCoin | null }> = ({ past, row, fills, coin, waiting }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 300 : 380, H = width < 700 ? 56 : 110;
  const doc = past.kind === "ready" ? past.doc : null, all: Ohlc[] = (doc?.bars ?? []).map(([at, o, h, l, c]) => ({ at, o, h, l, c, gaps: [] })), step = doc?.step_ms ?? 60_000, first = all.length ? all[0].at / step : 0;
  const chart = useChartView(ref, { first, end: first + all.length }, 96, true), { seen, cursor } = chart;
  if (!doc || !all.length) return <p className="mk-state">{past.kind === "loading" ? "Lecture…" : "Bougies pas encore lues pour cette crypto."}</p>;
  const bars = all.slice(seen.start - first, seen.end - first), drawn = bars.filter(bar => bar.h !== null), opened = row?.openings?.rows ?? [];
  // L’entrée moyenne reste visible tant qu’elle n’écrase pas les bougies.
  let high = Math.max(...drawn.map(bar => bar.h!)), low = Math.min(...drawn.map(bar => bar.l!)); const reach = 1.5 * (high - low || high * 0.001);
  if (row && row.entry < high + reach && row.entry > low - reach) { high = Math.max(high, row.entry); low = Math.min(low, row.entry); }
  const room = (high - low || high * 0.001) * 0.08, frame = drawn.length ? frameOf(bars, width - H, P, 0, { high: high + room, low: low - room }, chart.fit) : null, plot = frame?.plot ?? width - H - 54, slot = plot / bars.length;
  const { down, move, up } = chart.bind({ left: 0, right: plot, slot, lead: 0.5, top: 0, bottom: P }), from = bars[0].at, tone = row?.side === "short" ? "var(--mk-down)" : "var(--mk-up)", height = P + 20;
  const bands = Array<number>(BANDS).fill(0), size = P / BANDS; let above = 0, below = 0;
  if (frame) for (const [, price, dollars] of opened) { const at = Math.floor((price - frame.low) / (frame.high - frame.low) * BANDS); if (at >= BANDS) above += dollars; else if (at < 0) below += dollars; else bands[at] += dollars; }
  // Un triangle par bougie et par sens, au prix moyen pesé par la quantité.
  const marks = new Map<string, { at: number; buy: boolean; size: number; paid: number }>();
  for (const [at, traded, way, amount, price] of fills) if (traded === coin && at >= from && at < from + bars.length * step) { const buy = way === "Open Long" || way === "Close Short" || way === "Short > Long", bar = Math.floor((at - from) / step), key = `${bar}${buy}`, held = marks.get(key) ?? { at: bar, buy, size: 0, paid: 0 }; marks.set(key, { ...held, size: held.size + amount, paid: held.paid + amount * price }); }
  const most = Math.max(1, ...bands);
  const level = (price: number, name: string, color: string) => { const y = frame!.y(price); return y >= 0 && y <= P && <g><path d={`M0 ${y}H${plot}`} stroke={color} strokeWidth="1.5" strokeDasharray="6 4" /><text x="4" y={y < 16 ? y + 14 : y - 5} className="mk-tick" style={{ fill: color, fontWeight: 700 }}>{name} {px(price)}</text></g>; };
  return <><div ref={ref} className="mk-chart mk-invert" role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Majuscule et flèches haut ou bas pour l’échelle des prix, Début et Fin pour la première et la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={chart.leave} onKeyDown={chart.key}>
      <svg width={width} height={height} role="img" aria-label={`Bougies ${coin} et prix d’ouverture de la position`}>
        <Ticks bars={bars} slot={slot} plot={plot} bottom={P} height={height} />
        {frame ? <>{bands.map((value, i) => value > 0 && <g key={i} data-testid="ouverture"><rect x="0" y={P - (i + 1) * size} width={plot} height={size} fill={tone} opacity={0.08 + 0.3 * value / most} /><rect x={width - H + 4} y={P - (i + 1) * size + 1} width={(H - 8) * value / most} height={size - 2} fill={tone} /></g>)}
          <PriceFrame bars={bars} frame={frame} width={width - H} height={P} live={chart.following} />
          {row && level(row.entry, "Entrée", "var(--mk-accent)")}{row && row.liquidation !== null && level(row.liquidation, "Liquidation", "var(--mk-amber)")}
          {waiting?.rows.map(([kind, buy, price], i) => { const y = frame.y(price); return y > 0 && y < P && <path key={`o${i}`} data-testid="ordre" d={`M${plot * 0.6} ${y}H${plot}`} stroke={kind === "limit" ? buy ? "var(--mk-up)" : "var(--mk-down)" : "var(--mk-amber)"} strokeWidth="1.5" strokeDasharray="2 3" />; })}
          {[...marks].map(([key, { at, buy, size: amount, paid }]) => { const x = (at + 0.5) * slot, y = frame.y(paid / amount); return amount > 0 && y > 0 && y < P && <path key={key} data-testid="execution" d={buy ? `M${x} ${y + 3}l5 9h-10z` : `M${x} ${y - 3}l5 -9h-10z`} fill={buy ? "var(--mk-up)" : "var(--mk-down)"} stroke="var(--mk-text)" strokeWidth=".8" />; })}
          {cursor !== null && <Reticle bar={all[cursor - first]} x={(cursor - seen.start + 0.5) * slot} frame={frame} level={chart.level} width={width - H} plot={plot} price={P} bottom={P} />}</> : <text x="4" y={P / 2} className="mk-tick">aucun prix lu sur cette période</text>}
      </svg></div>
    <ChartTools chart={chart} />
    <p className="mk-note">{!row ? `Pas de position ouverte sur ${coin}.` : !row.openings ? "Ses exécutions ne sont pas encore lues : seule l’entrée moyenne est connue."
      : <>Bandes : prix où il a ouvert. Triangles : ses achats et ses ventes.{waiting && " Pointillés à droite : ses ordres en attente."}{!row.openings.complete && (opened.length ? ` Ouvertures lues depuis le ${stamp(opened[opened.length - 1][0], 0)} UTC, les plus anciennes manquent.` : " Position ouverte avant les exécutions lues.")}{above + below > 0 && ` Hors du cadre : ${usd(above + below)}${NBSP}$.`}</>}</p></>;
};
