import React from "react";
import { hourTicks } from "../CandleChart";
import { signedAmount } from "../format";
import { useChartView } from "../useChartView";
import type { TapeState } from "./client";
import type { DerivBar, DerivDoc, HistoryDoc } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { Gaps, names, NBSP, Pct, px, stamp, usd, useWidth } from "./ui";

/** `wide` : tous les exchanges choisis ; sinon seuls ceux qui publient leur passé. */
type ChartBar = Omit<DerivBar, "long_liq" | "short_liq"> & { long_liq: number | null; short_liq: number | null; wide: boolean };
const EMPTY = { o: null, h: null, l: null, c: null, gaps: [], oi_usdt: null, oi_flow: null, long_liq: null, short_liq: null, liq_known: false, wide: true };
const DAY = 86_400_000;

/** Bougies du passé puis de la période lue ; une bougie manquante reste vide, à sa place. */
export function joined(doc: DerivDoc, history: HistoryDoc | null): ChartBar[] {
  const held = new Map<number, ChartBar>();
  for (const [at, o, h, l, c, oi_usdt, oi_flow, long_liq, short_liq, wide] of history?.bars ?? [])
    held.set(at, { at, o, h, l, c, gaps: [], oi_usdt, oi_flow, long_liq, short_liq, liq_known: long_liq !== null, wide });
  for (const bar of doc.bars) if (!held.has(bar.at) || (bar.o !== null && bar.oi_usdt !== null)) held.set(bar.at, { ...bar, wide: true });
  const first = Math.min(...held.keys()), last = doc.bars[doc.bars.length - 1].at;
  return Array.from({ length: (last - first) / doc.step_ms + 1 }, (_, i) => held.get(first + i * doc.step_ms) ?? { at: first + i * doc.step_ms, ...EMPTY });
}

const day = (ms: number) => { const iso = new Date(ms).toISOString(); return `${iso.slice(8, 10)}/${iso.slice(5, 7)}`; };
const time = (ms: number) => new Date(ms).toISOString().slice(11, 16);
const forced = (value: number | null, known: boolean) => value === null || (!known && !value) ? "non lu" : `${known ? "" : "au moins "}${usd(value)}${NBSP}$`;

/** Bougie lue : celle du réticule, sinon la dernière visible. */
const Readout: React.FC<{ bar: ChartBar; step: number; venues: string }> = ({ bar, step, venues }) => <div className="mk-readout mk-deriv-read" data-testid="bougie-derives">
  <p><b>{day(bar.at)} {time(bar.at)} à {time(bar.at + step)} UTC</b>{!bar.wide && <span>{venues}</span>}</p>
  <p><span>Prix <b>{px(bar.c)}</b> {bar.o !== null && bar.c !== null && <Pct value={(bar.c / bar.o - 1) * 100} />}</span><span>Haut <b>{px(bar.h)}</b></span><span>Bas <b>{px(bar.l)}</b></span></p>
  <p><span>Paris <b>{bar.oi_flow === null ? "non lus" : bar.oi_flow === 0 ? "stables" : `${signedAmount(bar.oi_flow)}${NBSP}$ ${bar.oi_flow > 0 ? "ouverts" : "fermés"}`}</b></span></p>
  <p><span>Sorties : longs <b>{forced(bar.long_liq, bar.liq_known)}</b>, shorts <b>{forced(bar.short_liq, bar.liq_known)}</b></span></p>
</div>;

export const DerivChart: React.FC<{ doc: DerivDoc; past: TapeState<HistoryDoc>; total: boolean }> = ({ doc, past, total }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 220 : 290, F = 84, L = 76, T = total ? 76 : 0, G = 22, FOOT = 20;
  const history = past.kind === "ready" ? past.doc : null, all = joined(doc, history), step = doc.step_ms, first = all[0].at / step;
  const chart = useChartView(ref, { first, end: first + all.length }, doc.bars.length, true), { seen, cursor, following } = chart;
  const bars = all.slice(seen.start - first, seen.end - first), frame = frameOf(bars, width, P);
  const flowTop = P + G, liqTop = flowTop + F + G, totalTop = liqTop + L + G, bottom = liqTop + L + (T ? G + T : 0), height = bottom + FOOT;
  const plot = frame?.plot ?? width - 54, slot = plot / bars.length, x = (n: number) => (n - seen.start + 0.5) * slot;
  const { down, move, up } = chart.bind({ left: 0, right: plot, slot, lead: 0.5 });
  const most = Math.max(1, ...bars.map(bar => Math.abs(bar.oi_flow ?? 0))), pushed = Math.max(1, ...bars.flatMap(bar => [bar.long_liq ?? 0, bar.short_liq ?? 0]));
  const known = bars.map(bar => bar.oi_usdt).filter((value): value is number => value !== null), low = Math.min(...known), high = Math.max(...known);
  const stick = (i: number, base: number, size: number, above: boolean, fill: string) => <rect x={(i + 0.15) * slot} width={slot * 0.7} y={above ? base - size : base} height={size} fill={fill} />;
  // Le total change de niveau quand le nombre d'exchanges change : la courbe s'interrompt au lieu de relier les deux.
  let pen: boolean | null = null;
  const path = T ? bars.map((item, i) => { if (item.oi_usdt === null) { pen = null; return ""; } const mark = `${pen === item.wide ? "L" : "M"}${((i + 0.5) * slot).toFixed(1)} ${(totalTop + T - 6 - (item.oi_usdt - low) / (high - low || 1) * (T - 14)).toFixed(1)}`; pen = item.wide; return mark; }).join("") : "";
  const strip = (y: number, name: string) => <><path d={`M0 ${y - G + 5}H${width}`} className="mk-grid" /><text x="4" y={y - 3} className="mk-tick">{name}</text></>;
  const side = (y: number, name: string, fill: string) => <text x={width - 3} y={y} textAnchor="end" className="mk-tick" style={{ fill }}>{name}</text>;
  const ticks = hourTicks(bars.map(bar => ({ open_ms: bar.at }))).map(tick => ({ x: (tick.index + 0.5) * slot, label: tick.label === "00:00" ? day(bars[tick.index].at) : tick.label })).filter(tick => tick.x > 18 && tick.x < plot - 14);
  const narrow = all.reduce((found, bar, i) => bar.wide ? found : i, -1), since = narrow >= 0 && narrow + 1 < all.length ? all[narrow + 1].at : null, edge = since === null ? null : since / step;
  const oldest = all.find(bar => bar.o !== null), venues = names(history?.past_sources ?? []).replace(", ", " et ");
  // Barre horizontale : à la hauteur pointée dans la zone des prix, sinon à la clôture de la bougie.
  const read = cursor === null ? null : all[cursor - first], aimed = chart.level !== null && chart.level >= 0 && chart.level <= P;
  const price = !frame || !read ? null : aimed ? frame.high - chart.level! / P * (frame.high - frame.low) : read.c, line = price === null ? null : frame!.y(price);
  const LABEL = 92, foot = cursor === null ? 0 : Math.min(width - LABEL / 2 - 1, Math.max(LABEL / 2 + 1, x(cursor)));
  return <><Readout bar={all[(cursor ?? seen.end - 1) - first]} step={step} venues={venues} />
    <div ref={ref} className="mk-chart mk-invert" role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Début et Fin pour la première et la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={chart.leave} onKeyDown={chart.key}>
      <svg width={width} height={height} role="img" aria-label="Prix, paris ouverts et fermés, sorties de force">
        {ticks.map(tick => <g key={tick.x}><path d={`M${tick.x} 0V${bottom + 4}`} className="mk-grid" /><text x={tick.x} y={height - 5} textAnchor="middle" className="mk-tick">{tick.label}</text></g>)}
        {frame ? <PriceFrame bars={bars} frame={frame} width={width} height={P} live={following} /> : <text x="4" y={P / 2} className="mk-tick">aucun prix lu sur cette période</text>}
        {strip(flowTop, "Paris ouverts et fermés, à chaque bougie")}<path d={`M0 ${flowTop + F / 2}H${plot}`} className="mk-axis" opacity=".5" />
        {known.length ? bars.map((item, i) => item.oi_flow ? <g key={item.at}>{stick(i, flowTop + F / 2, (F / 2 - 3) * Math.abs(item.oi_flow) / most, item.oi_flow > 0, item.oi_flow > 0 ? "var(--mk-accent)" : "var(--mk-amber)")}</g> : null)
          : <text x="4" y={flowTop + F / 2 - 6} className="mk-tick">aucun relevé sur cette période</text>}
        {side(flowTop + 20, "ouverts", "var(--mk-accent)")}{side(flowTop + F - 10, "fermés", "var(--mk-amber)")}
        {strip(liqTop, "Sorties de force")}<path d={`M0 ${liqTop + L / 2}H${plot}`} className="mk-axis" opacity=".5" />
        {bars.map((item, i) => (item.short_liq || item.long_liq) && <g key={item.at}>{stick(i, liqTop + L / 2, (L / 2 - 3) * (item.short_liq ?? 0) / pushed, true, "var(--mk-up)")}{stick(i, liqTop + L / 2, (L / 2 - 3) * (item.long_liq ?? 0) / pushed, false, "var(--mk-down)")}</g>)}
        {side(liqTop + 18, "shorts", "var(--mk-up)")}{side(liqTop + L - 8, "longs", "var(--mk-down)")}
        {T > 0 && <>{strip(totalTop, "Total des paris ouverts")}{known.length > 0 && <><path d={path} fill="none" stroke="var(--mk-accent)" strokeWidth="2.2" strokeLinecap="round" /><text x={width - 3} y={totalTop + 14} textAnchor="end" className="mk-tick">{usd(high)}</text>{high > low && <text x={width - 3} y={totalTop + T - 4} textAnchor="end" className="mk-tick">{usd(low)}</text>}</>}</>}
        {edge !== null && edge > seen.start && edge < seen.end && <path d={`M${(edge - seen.start) * slot} 0V${bottom}`} className="mk-deriv-edge" data-testid="debut-large" />}
        {cursor !== null && <g className="mk-cursor" data-testid="reticule"><line x1={x(cursor)} x2={x(cursor)} y1="0" y2={bottom} />
          {line !== null && <><line x1="0" x2={plot} y1={line} y2={line} /><rect x={plot + 1} y={Math.min(P - 19, Math.max(1, line - 9))} width={width - plot - 2} height="18" rx="3" /><text x={width - 4} y={Math.min(P - 19, Math.max(1, line - 9)) + 13} textAnchor="end">{px(price)}</text></>}
          <rect x={foot - LABEL / 2} y={bottom + 1} width={LABEL} height="18" rx="3" /><text x={foot} y={bottom + 14} textAnchor="middle">{day(read!.at)} {time(read!.at)}</text></g>}
      </svg></div>
    <div className="mk-chart-tools"><button type="button" className="mk-tool" aria-label="Voir plus de bougies" disabled={seen.count >= Math.min(240, all.length)} onClick={() => chart.scale(1.5)}>−</button>
      <button type="button" className="mk-tool" aria-label="Agrandir les bougies" disabled={seen.count <= 15} onClick={() => chart.scale(1 / 1.5)}>+</button>
      <button type="button" className="mk-tool" disabled={following} onClick={chart.latest}>Dernières</button></div>
    <p className="mk-note">Glisse pour remonter le temps, écarte deux doigts pour zoomer, touche une bougie pour la lire. {past.kind === "loading" ? "Lecture de l’historique…" : !oldest || !history?.bars.length ? "L’historique de cette crypto n’est pas encore lu." : <>Historique depuis le <b>{stamp(oldest.at, oldest.at + 2 * DAY)} UTC</b>{doc.interval === "1m" ? ". Pour remonter plus loin, choisis 5 min ou plus." : "."}{since !== null && venues && <> Avant le {stamp(since, since + 2 * DAY)}, au trait pointillé : {venues} seulement{history.past_sources.includes("GATE") ? ", et les sorties de force de Gate." : "."}</>}</>}</p>
    <Gaps venues={[...new Set(bars.flatMap(item => item.gaps))].filter(venue => venue === doc.reference)} what="Prix" /></>;
};
