import React, { useEffect, useRef, useState } from "react";
import { CandleMark } from "../components/RadarCandles";
import { DEFAULT_BARS, pan, resolve, reveal, zoom, type View } from "./chartView";
import { nativeDecimal, shortAmount } from "./format";
import type { CandleBlock, LargeTrade, PerpCandle, ZoneBlock } from "./microContract";

/** Couleurs du thème choisi dans l'application (market.css). */
const UP = "var(--mk-up)", DOWN = "var(--mk-down)", PANEL = "var(--mk-card)";
const TOP = 5, LEFT = 4;
/** Hauteur du graphique : un peu plus de la moitié de l'écran, sans devenir plus haut que large d'un dixième. */
export function chartHeight(width: number, screen: number): number {
  return Math.round(Math.max(340, Math.min(860, screen * 0.56, width * 1.1)));
}

/** Pas « rond » (1, 2 ou 5 × 10^k) donnant au plus cinq intervalles environ. */
export function niceStep(range: number): number {
  if (!(range > 0) || !Number.isFinite(range)) return NaN;
  const power = 10 ** Math.floor(Math.log10(range / 5));
  return [1, 2, 5, 10].map(k => k * power).find(step => step >= range / 5) ?? 10 * power;
}
/** Repères aux heures UTC rondes, espacés pour ne jamais se chevaucher. */
export function hourTicks(rows: PerpCandle[]): { index: number; label: string }[] {
  if (rows.length < 2) return [];
  const span = rows[rows.length - 1].open_ms - rows[0].open_ms;
  const minute = 60_000;
  const step = [15, 30, 60, 120, 240, 360, 720, 1440, 2880, 5760].map(m => m * minute).find(s => span / s <= 4) ?? span;
  return rows.flatMap((row, index) => row.open_ms % step ? [] : [{
    index, label: step >= 1440 * minute ? new Date(row.open_ms).toISOString().slice(8, 10) + "/" + new Date(row.open_ms).toISOString().slice(5, 7)
      : new Date(row.open_ms).toISOString().slice(11, 16),
  }]);
}
const decimals = (step: number) => Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
/** Hauteur de l'écran dans l'unité de la page : l'application agrandit parfois toute la page (displayLayout). */
const screenHeight = () => window.innerHeight / (Number(document.documentElement.style.getPropertyValue("--cat-display-zoom")) || 1);
const useWidth = () => {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(366);
  const [screen, setScreen] = useState(screenHeight);
  // La barre d'adresse du téléphone change la hauteur en plein défilement : seule une rotation ou une vraie fenêtre redimensionnée compte.
  useEffect(() => {
    let seen = window.innerWidth;
    const resized = () => { if (window.innerWidth !== seen) { seen = window.innerWidth; setScreen(screenHeight()); } };
    window.addEventListener("resize", resized);
    return () => window.removeEventListener("resize", resized);
  }, []);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => { if (node.clientWidth > 0) setWidth(node.clientWidth); });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return { ref, width, screen };
};

const stamp = (ms: number) => { const iso = new Date(ms).toISOString(); return `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)} UTC`; };
const exact = (row: PerpCandle, name: "open" | "high" | "low" | "close") => nativeDecimal(row.text?.[name] ?? String(row[name]));

/** Bougie lue : celle du réticule, sinon la dernière visible. Valeurs publiées, sans arrondi. */
const Readout: React.FC<{ row: PerpCandle | undefined; at: number }> = ({ row, at }) => <div className="mk-readout" data-testid="bougie-lue">
  <p><b>{stamp(at)}</b>{row ? <span>{row.closed ? "close" : "en cours"}</span> : <span>aucune bougie publiée</span>}</p>
  {row && <>
    <dl data-long={exact(row, "high").length > 10 || exact(row, "low").length > 10}>{([["O", "open", "Ouverture"], ["H", "high", "Plus haut"], ["B", "low", "Plus bas"], ["C", "close", "Clôture"]] as const).map(([short, name, long]) =>
      <div key={name}><dt><abbr title={long}>{short}</abbr></dt><dd>{exact(row, name)}</dd></div>)}</dl>
    <p>Volume <b>{row.amount_usdt === null ? "indisponible" : `${nativeDecimal(row.text?.amount ?? String(row.amount_usdt))} USDT`}</b></p>
  </>}
</div>;

const TAP_PX = 6;
interface Gesture { view: View; x: number; distance: number; anchor: number; slot: number; moved: boolean }

export const CandleChart: React.FC<{
  block: CandleBlock; price: string | null; zones?: ZoneBlock; trades?: LargeTrade[]; label: string; footer?: React.ReactNode;
  /** Ouvre les transactions de la bougie d'une bulle. */
  onTrade?: (index: number) => void;
}> = ({ block, price, zones, trades = [], label, footer, onTrade }) => {
  const { ref, width, screen } = useWidth();
  const HEIGHT = chartHeight(width, screen), BASE = HEIGHT - 19, VOLUME = Math.round(HEIGHT * 0.13), PRICE_BOTTOM = BASE - VOLUME - 4;
  const [view, setView] = useState<View>({ count: DEFAULT_BARS, end: null });
  const [picked, setPicked] = useState<number | null>(null);
  const pointers = useRef(new Map<number, number>());
  const gesture = useRef<Gesture | null>(null);
  const { rows, step_ms: stepMs } = block;
  const live = stepMs !== undefined;
  /** Numéro absolu d'une bougie : son heure si le pas est connu, sinon son rang. */
  const slotOf = (index: number) => stepMs ? rows[index].open_ms / stepMs : index;
  const extent = rows.length ? { first: slotOf(0), end: slotOf(rows.length - 1) + 1 } : { first: 0, end: 0 };
  const seen = resolve(view, extent);
  const visible = rows.map((row, index) => ({ row, index, slot: slotOf(index) })).filter(item => item.slot >= seen.start && item.slot < seen.end);
  // Vue déplacée dans le passé : le dernier prix n'étire plus l'échelle.
  const following = seen.end === extent.end;
  const last = price === null ? null : Number(price);
  const all = [...visible.flatMap(({ row }) => [row.low, row.high]), ...(last === null || !following ? [] : [last])];
  const low = Math.min(...all), high = Math.max(...all);
  const step = niceStep(high - low || Math.abs(high) * 0.001);
  // Ctrl + molette, ou pincement du pavé tactile : le même zoom que deux doigts. La molette seule fait défiler la page.
  const wheel = useRef<(event: WheelEvent) => void>(() => {});
  useEffect(() => {
    const node = ref.current;
    const listen = (event: WheelEvent) => { if (event.ctrlKey) { event.preventDefault(); wheel.current(event); } };
    node?.addEventListener("wheel", listen, { passive: false });
    return () => node?.removeEventListener("wheel", listen);
  }, [ref, rows.length > 0]);
  if (!rows.length) return <div ref={ref}><p className="mk-state">Aucune bougie à afficher.</p></div>;
  const drawable = Number.isFinite(step);
  const min = Math.floor(low / step + 1e-9) * step, max = Math.ceil(high / step - 1e-9) * step;
  const y = (v: number) => TOP + (max - v) / (max - min) * (PRICE_BOTTOM - TOP);
  const text = (v: number) => nativeDecimal(v.toFixed(decimals(step)));
  const tagText = last === null ? "" : nativeDecimal(live ? price! : String(last));
  // La marge des prix suit la longueur des libellés : un actif à cinq décimales reste lisible.
  const axis = drawable ? Math.max(45, Math.max(...[text(min), text(max), tagText].map(t => t.length)) * 7.6 + 8) : 45;
  const right = width - axis, slot = (right - LEFT) / (seen.count + 3.5);
  const x = (n: number) => LEFT + (n - seen.start + 0.75) * slot;
  const maxVolume = Math.max(...visible.map(({ row }) => row.amount_usdt ?? 0));
  const grid = drawable ? Array.from({ length: Math.round((max - min) / step) + 1 }, (_, i) => max - i * step) : [];
  const tag = last === null || !drawable || last < min || last > max ? null : y(last);
  const ticks = block.ticks ? block.ticks.map(t => ({ at: extent.first + t.index, label: t.label })).filter(t => t.at >= seen.start && t.at < seen.end)
    : hourTicks(visible.map(({ row }) => row)).map(t => ({ at: visible[t.index].slot, label: t.label }));

  const cursor = picked !== null && picked >= seen.start && picked < seen.end ? picked : null;
  const shown = cursor ?? seen.end - 1;
  const rowAt = (n: number) => rows.find((_, index) => slotOf(index) === n);
  const pickedRow = cursor === null ? undefined : rowAt(cursor);

  const localX = (clientX: number) => clientX - (ref.current?.getBoundingClientRect().left ?? 0);
  const slotAt = (clientX: number) => Math.min(seen.end - 1, Math.max(seen.start, Math.round((localX(clientX) - LEFT) / slot - 0.75) + seen.start));
  wheel.current = event => setView(zoom(view, Math.exp(Math.max(-60, Math.min(60, event.deltaY)) / 100), (localX(event.clientX) - LEFT) / (right - LEFT), extent));
  const begin = (moved: boolean) => {
    const xs = [...pointers.current.values()];
    const middle = xs.reduce((sum, value) => sum + value, 0) / (xs.length || 1);
    gesture.current = xs.length ? { view, x: middle, distance: Math.abs(xs[0] - (xs[1] ?? xs[0])), slot, moved,
      anchor: (localX(middle) - LEFT) / (right - LEFT) } : null;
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
  const go = (next: View, at: number | null = picked) => { setView(next); setPicked(at); };
  const key = (event: React.KeyboardEvent) => {
    const by = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (by) { const at = Math.min(extent.end - 1, Math.max(extent.first, (cursor ?? seen.end) + by)); go(reveal(view, at, extent), at); }
    else if (event.key === "+" || event.key === "-") go(zoom(view, event.key === "+" ? 0.7 : 1.4, 1, extent));
    else if (event.key === "End") go({ ...view, end: null }, null);
    else if (event.key === "Escape" && picked !== null) setPicked(null);
    else return;
    event.preventDefault();
  };

  return <>
    {(live || cursor !== null) && <Readout row={rowAt(shown)} at={stepMs ? shown * stepMs : rows[shown].open_ms} />}
    <div className="mk-chart mk-invert" ref={ref} role="group" tabIndex={0} aria-label="Graphique : flèches pour lire une bougie, plus et moins pour zoomer, Fin pour revenir à la dernière"
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={event => { if (event.pointerType === "mouse" && !gesture.current) setPicked(null); }} onKeyDown={key}>
    {!drawable ? <p className="mk-state">Aucune bougie publiée sur cette période.</p> : <svg width={width} height={HEIGHT} viewBox={`0 0 ${width} ${HEIGHT}`} role="img" aria-label={label}>
      {grid.map(v => <line key={v} x1={LEFT} x2={right} y1={y(v)} y2={y(v)} className="mk-grid" />)}
      {ticks.map(t => <line key={t.at} x1={x(t.at)} x2={x(t.at)} y1={TOP - 5} y2={BASE + 4} className="mk-grid" />)}
      {zones?.rows.map(z => { const from = Math.max(LEFT, z.from_index === undefined ? LEFT : x(extent.first + z.from_index));
        return from < right && <rect key={`${z.low}-${z.high}`} x={from} width={right - from}
          y={y(z.high)} height={Math.max(2, y(z.low) - y(z.high))} fill={z.side === "buy" ? UP : DOWN} fillOpacity=".34" stroke={z.side === "buy" ? UP : DOWN} strokeOpacity=".4" strokeWidth=".6" />; })}
      {visible.map(({ row: r, slot: at }) => {
        const color = r.close >= r.open ? UP : DOWN;
        return <CandleMark key={r.open_ms} x={x(at)} body={Math.max(1, slot * 0.68)} open={y(r.open)} close={y(r.close)} high={y(r.high)} low={y(r.low)}
          color={color} closed={r.closed} hollow={PANEL} minBody={1} wick="1"
          title={`${new Date(r.open_ms).toISOString().slice(5, 16).replace("T", " ")} UTC · O ${r.open} · H ${r.high} · B ${r.low} · C ${r.close} · ${r.amount_usdt === null ? "volume indisponible" : `${r.amount_usdt} USDT`}${r.closed ? "" : " · en cours"}`}
          volume={r.amount_usdt === null || !maxVolume ? undefined : { y: BASE - r.amount_usdt / maxVolume * VOLUME, height: r.amount_usdt / maxVolume * VOLUME }} />;
      })}
      {tag !== null && <line x1={LEFT} x2={right} y1={tag} y2={tag} className="mk-last" />}
      {trades.filter(t => rows[t.index] && slotOf(t.index) >= seen.start && slotOf(t.index) < seen.end).map(t => {
        const row = rows[t.index], cx = x(slotOf(t.index)), cy = t.side === "sell" ? y(row.high) - 9 : y(row.low) + 7;
        return <g key={`${t.index}-${t.side}`} className="mk-bubble" data-side={t.side} {...(onTrade && { role: "button", tabIndex: 0, "aria-label": `${t.side === "buy" ? "Achat" : "Vente"} de ${shortAmount(t.volume_usdt)} USDT : voir la bougie`, onPointerDown: event => event.stopPropagation(), onClick: () => onTrade(t.index), onKeyDown: event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); event.stopPropagation(); onTrade(t.index); } } })}><circle cx={cx} cy={cy} r="17.5" />
          <text x={cx} y={cy + 4} textAnchor="middle">{shortAmount(t.volume_usdt)}</text></g>;
      })}
      {cursor !== null && <g className="mk-cursor" data-testid="reticule"><line x1={x(cursor)} x2={x(cursor)} y1={TOP - 5} y2={BASE} />
        {pickedRow && <line x1={LEFT} x2={right} y1={y(pickedRow.close)} y2={y(pickedRow.close)} />}</g>}
      <path d={`M${right} ${TOP - 5}V${BASE}H${LEFT}`} className="mk-axis" />
      {grid.filter(v => tag === null || Math.abs(y(v) - tag) > 19).map(v => <g key={v}><line x1={right} x2={right + 4} y1={y(v)} y2={y(v)} className="mk-axis" />
        <text x={right + 7} y={y(v) + 4} className="mk-tick">{text(v)}</text></g>)}
      {tag !== null && <g className="mk-tag"><rect x={right + 1.5} y={tag - 8} width={axis - 2} height="16" rx="3" />
        <text x={right + 0.5 + axis / 2} y={tag + 4} textAnchor="middle">{tagText}</text></g>}
      {ticks.map(t => <text key={t.at} x={x(t.at)} y={HEIGHT - 5} textAnchor="middle" className="mk-tick">{t.label}</text>)}
    </svg>}
    </div>
    {live && <div className="mk-chart-tools">{footer}
      {!following && <button type="button" className="mk-tool" onClick={() => go({ ...view, end: null }, null)}>Dernières</button>}</div>}
  </>;
};
