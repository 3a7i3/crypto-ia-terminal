import React, { useLayoutEffect, useMemo, useRef, useState } from "react";
import { nativeDecimal } from "../format";
import { footprintPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import { TAPE_INTERVAL_LABEL, type OrdersDoc, type FootBar, type FootDoc, type Landmark } from "./contract";
import { CandleTrades } from "./FlowViews";
import { OrderBook } from "./Orders";
import { ProfilePanel } from "./Profile";
import { Icon } from "../icons";
import { DomTape } from "./Dom";
import { Amount, Block, Gaps, names, num, px, Ready, ScopeBar, Segments, stamp, usd, useScope, useSetting, useWidth, type Scope } from "./ui";

/** Ce que chaque case montre ; au moins un des trois. */
const CONTENTS = [["bidAsk", "Bid × Ask"], ["delta", "Delta"], ["clusters", "Clusters"]] as const;
type Content = (typeof CONTENTS)[number][0];
export type Shown = Record<Content, boolean>;
const ALL_SHOWN: Shown = { bidAsk: true, delta: true, clusters: true };
/** Lignes ajoutées sous le DOM + Tape, dans le même bloc. */
const PANELS = [["murs", "Murs disparus"], ["agent", "Lecture d’un agent"], ["signaux", "Signaux"], ["reperes", "Repères"], ["profil", "Profil détaillé"], ["cumul", "Delta cumulé"], ["carnet", "Carnet d’ordres"]] as const;
type Panel = (typeof PANELS)[number][0];
const NO_PANEL: Record<Panel, boolean> = { murs: false, agent: false, signaux: false, reperes: false, profil: false, cumul: false, carnet: false };
/** Carnet et transactions en direct, juste sous le graphique. */
const LIVE = [["dom", "DOM"], ["tape", "Tape"]] as const;
export type Live = Record<(typeof LIVE)[number][0], boolean>;
const ALL_LIVE: Live = { dom: true, tape: true };
const TOOLS = [
  ["profile", "Profil", "Volume des bougies affichées, derrière les prix, avec les limites de la zone de valeur (VAH, VAL) et le prix le plus échangé (POC)."],
  ["zones", "Zones empilées", "Au moins trois déséquilibres de suite, prolongés tant que le prix ne les traverse pas."],
  ["vwap", "VWAP ±1σ", "Prix moyen pondéré depuis minuit UTC et son écart type."],
  ["unfinished", "Enchères inachevées", "Extrême où acheteurs et vendeurs échangeaient encore, pas dépassé depuis."],
  ["absorption", "Absorption", "Gros volume agressif à un extrême, mais clôture de l’autre côté."],
  ["naked", "POC non revisité", "Prix le plus échangé d’une bougie, pas retouché depuis."],
  ["divergence", "Divergence", "Bougie et delta de sens contraires, delta d’au moins 10 % du volume."],
  ["carnet", "Carnet", "Ordres en attente à chaque prix, à droite du graphique. Un ordre peut être retiré à tout moment."],
] as const;
type Tool = (typeof TOOLS)[number][0];
const START: Record<Tool, boolean> = { profile: true, zones: true, vwap: true, unfinished: false, absorption: true, naked: false, divergence: true, carnet: false };

interface Mark { sell: boolean; buy: boolean; zone?: "buy" | "sell"; zoneEdge?: boolean; absorbed?: boolean; naked?: boolean; open?: "high" | "low" }
/** Repères de chaque case, d'après les lectures du serveur. */
export function marksOf(doc: FootDoc, tools: Record<Tool, boolean>): Map<string, Mark> {
  const out = new Map<string, Mark>();
  const at = (bar: number, level: number) => { const key = `${bar}|${level}`; let mark = out.get(key); if (!mark) out.set(key, mark = { sell: false, buy: false }); return mark; };
  doc.bars.forEach((bar, i) => bar.imbalance.forEach(([y, sell, buy]) => Object.assign(at(i, y), { sell: sell === 1, buy: buy === 1 })));
  if (tools.zones) for (const zone of doc.readings.zones) for (let i = zone.bar; i < (zone.until ?? doc.bars.length); i++) for (let y = zone.low; y <= zone.high; y++) Object.assign(at(i, y), { zone: zone.side, zoneEdge: i === zone.bar });
  if (tools.absorption) for (const item of doc.readings.absorption) at(item.bar, item.level).absorbed = true;
  if (tools.naked) for (const item of doc.readings.naked_poc) at(item.bar, item.level).naked = true;
  if (tools.unfinished) for (const item of doc.readings.unfinished) at(item.bar, item.level).open = item.side;
  return out;
}

const Cell: React.FC<{ doc: FootDoc; bar: FootBar; y: number; mark: Mark | undefined; shown: Shown; millions: boolean; vwap: boolean; onPick: () => void }> = ({ doc, bar, y, mark, shown, millions, vwap, onPick }) => {
  const step = doc.price_step, top = (y + 1) * step;
  const part = (high: number, low: number) => { const h = Math.min(high, top), l = Math.max(low, top - step); return h > l ? { top: `${(top - h) / step * 100}%`, height: `${(h - l) / step * 100}%` } : null; };
  const line = (value: number | null) => value !== null && value <= top && value > top - step ? { top: `${(top - value) / step * 100}%` } : null;
  const level = bar.levels.find(item => item[0] === y);
  const text = (value: number) => (millions ? num(value / 1e6, Math.abs(value) < 1e6 ? 2 : 1) : num(value / 1e3, 0)).replace(/\s/g, ""); // la case est étroite
  const signedText = (value: number) => { const out = text(Math.abs(value)); return /[1-9]/.test(out) ? (value > 0 ? "+" : "\u2212") + out : out; };
  const drawn = bar.o !== null && bar.c !== null && bar.h !== null && bar.l !== null;
  const wick = drawn ? part(bar.h!, bar.l!) : null, body = drawn ? part(Math.max(bar.o!, bar.c!), Math.min(bar.o!, bar.c!)) : null;
  const tone = drawn && bar.c! >= bar.o! ? "up" : "down";
  const lines = vwap ? [[line(bar.vwap), "vwap"], [line(bar.vwap === null ? null : bar.vwap + bar.sigma!), "sigma"], [line(bar.vwap === null ? null : bar.vwap - bar.sigma!), "sigma"]] as const : [];
  const delta = level ? level[2] - level[1] : 0;
  return <td data-side={delta > 0 ? "buy" : delta < 0 ? "sell" : undefined} data-poc={level && bar.poc === y || undefined} data-zone={mark?.zone} data-edge={mark?.zoneEdge || undefined} data-open={mark?.open} onClick={level ? onPick : undefined}>
    {wick && <i className="fp-wick" data-way={tone} style={wick} />}{body && <i className="fp-body" data-way={tone} style={body} />}
    {lines.map(([style, name], i) => style && <i key={i} className={`fp-${name}`} style={style} />)}
    {mark?.absorbed && <em className="fp-a" title="Absorption">A</em>}{mark?.naked && <em className="fp-p" title="POC non revisité">P</em>}
    {level && shown.bidAsk && <div><span className="fp-sell" data-imb={mark?.sell || undefined}>{text(level[1])}</span><span className="fp-buy" data-imb={mark?.buy || undefined}>{text(level[2])}</span></div>}
    {level && (shown.delta || shown.clusters) && <div className="fp-sum" data-imb={!shown.bidAsk && (mark?.sell || mark?.buy) || undefined}>
      {shown.delta && <span className="fp-delta" data-way={delta >= 0 ? "up" : "down"}>{signedText(delta)}</span>}{shown.clusters && <span className="fp-volume">{text(level[1] + level[2])}</span>}</div>}
  </td>;
};

const Detail: React.FC<{ doc: FootDoc; bar: FootBar; y: number; onTrades: () => void; onClose: () => void }> = ({ doc, bar, y, onTrades, onClose }) => {
  const at = (level: number) => bar.levels.find(item => item[0] === level), here = at(y)!, step = doc.price_step;
  const mark = bar.imbalance.find(item => item[0] === y);
  const line = (name: string, value: number, other: string, facing: number | undefined, level: number, hit: boolean) =>
    <p><b>{name}</b> : {usd(value)} $, contre {other} à {px(level * step, step)} : {facing ? `${usd(facing)} $` : "rien en face, rapport non calculé"}{hit && <b className="fp-hit"> · déséquilibre ×{nativeDecimal(String(doc.ratio))}</b>}</p>;
  return <section className="mk-block mk-linked" aria-label="Détail du prix" role="status">
    <header><h3>{px(y * step, step)} – {px((y + 1) * step, step)} $ · {stamp(bar.at, doc.served_ms)} UTC</h3><button type="button" className="mk-tool" onClick={onClose}>Fermer</button></header>
    {line("Ventes", here[1], "achats", at(y + 1)?.[2], y + 1, mark?.[1] === 1)}
    {line("Achats", here[2], "ventes", at(y - 1)?.[1], y - 1, mark?.[2] === 1)}
    <p>Volume {usd(here[1] + here[2])} $ · delta <Amount value={here[2] - here[1]} unit=" $" />{bar.poc === y && " · prix le plus échangé de la bougie"}</p>
    <button type="button" className="mk-link" onClick={onTrades}>Voir les transactions de la bougie →</button></section>;
};

/** Ordres en attente au prix de la ligne ; sans relevé à ce prix, la quantité est inconnue. */
const BookCell: React.FC<{ row: OrdersDoc["rows"][number] | undefined; most: number }> = ({ row, most }) => {
  if (!row) return <td className="fp-book">—</td>;
  const [, buy, sell, lost] = row, side = buy >= sell ? "up" : "down", value = Math.max(buy, sell);
  return <td className="fp-book" title={lost ? "Minimum : des exchanges ne publient pas ce prix" : undefined}>{value > 0 && <><i data-way={side} style={{ width: `${100 * value / most}%` }} /><span data-way={side}>{lost ? "≥" : ""}{value >= 1e6 ? `${num(value / 1e6, 1)}M` : `${num(value / 1e3, 0)}k`}</span></>}</td>;
};

export const FootTable: React.FC<{ doc: FootDoc; shown: Shown; tools: Record<Tool, boolean>; onPick: (bar: FootBar, level: number) => void; onBar: (bar: FootBar) => void; orders?: OrdersDoc | null }> = ({ doc, shown, tools, onPick, onBar, orders = null }) => {
  const { ref, width } = useWidth();
  const box = useRef<HTMLDivElement>(null);
  const seen = useRef<{ from: number | null; level: number | null; key: string }>({ from: null, level: null, key: "" });
  const [zoomed, setZoomed] = useSetting<number | null>("footprint.bougies", null);
  const both = shown.bidAsk || shown.delta && shown.clusters, ROW = shown.bidAsk && (shown.delta || shown.clusters) ? 42 : 26;
  const { bars, price_step: step } = doc;
  const priceWidth = width < 700 ? 58 : 74, bookWidth = tools.carnet ? width < 700 ? 56 : 84 : 0, sides = priceWidth + bookWidth;
  const most = Math.max(1, Math.min(14, Math.floor((width - sides) / (both ? 82 : 54))));
  const columns = Math.min(zoomed ?? most, most), cell = Math.floor((width - sides) / columns);
  const book = new Map(tools.carnet && orders && Math.abs(orders.price_step / step - 1) < 1e-6 ? orders.rows.map(row => [row[0], row]) : []);
  const marks = useMemo(() => marksOf(doc, tools), [doc, tools]);
  const levels = bars.flatMap(bar => bar.levels.map(item => item[0]));
  const high = Math.max(...levels), low = Math.min(...levels);
  const biggest = Math.max(...bars.flatMap(bar => bar.levels.flatMap(item => [item[1], item[2]])));
  const millions = biggest >= 1e7;
  const volumes = new Map(doc.profile), most_volume = Math.max(...volumes.values());
  const lastPriced = [...bars].reverse().find(bar => bar.c !== null);
  const key = `${doc.symbol}|${doc.source}|${doc.interval}`;
  // La vue s'ouvre sur la dernière bougie, à son prix ; ensuite elle garde l'heure et le prix lus.
  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    if (seen.current.key !== key) seen.current = { from: null, level: null, key };
    const found = seen.current.from === null ? -1 : bars.findIndex(bar => bar.at === seen.current.from);
    const index = found < 0 ? bars.length - 1 : found;
    const level = seen.current.level ?? (lastPriced ? Math.floor(lastPriced.c! / step + 1e-9) : high);
    node.scrollLeft = (index + 1) * cell - (node.clientWidth - sides);
    node.scrollTop = (high - level + 0.5) * ROW - (node.clientHeight - 30 - 6 * 22) / 2;
  }, [key, doc.end_ms, cell, high, sides, ROW]); // eslint-disable-line react-hooks/exhaustive-deps
  const onScroll = () => {
    const node = box.current;
    if (!node || seen.current.key !== key) return;
    const index = Math.round((node.scrollLeft + node.clientWidth - sides) / cell) - 1;
    seen.current.from = index >= bars.length - 1 ? null : bars[Math.max(0, index)].at;
    seen.current.level = Math.round(high + 0.5 - (node.scrollTop + (node.clientHeight - 30 - 6 * 22) / 2) / ROW);
  };
  const divergent = new Map(tools.divergence ? doc.readings.divergence.map(item => [item.bar, item.delta]) : []);
  const amount = (value: number | null) => value === null ? "—" : millions ? num(value / 1e6, 1) : num(value / 1e3, 0);
  const signed = (value: number | null) => value === null ? "—" : <span data-way={value > 0 ? "up" : value < 0 ? "down" : undefined}>{amount(value)}</span>;
  const foot: [string, (bar: FootBar) => React.ReactNode][] = [
    ["Delta", bar => signed(bar.delta)], ["Max", bar => amount(bar.max)], ["Min", bar => amount(bar.min)],
    ["CVD", bar => signed(bar.cvd)], ["Volume", bar => amount(bar.buy === null || bar.sell === null ? null : bar.buy + bar.sell)],
    ["ΔOI", bar => signed(bar.oi_delta)]];
  const mostOrders = Math.max(1, ...[...book].filter(([y]) => y >= low && y <= high).map(([, row]) => Math.max(row[1], row[2])));
  const rows = Number.isFinite(high) ? Array.from({ length: high - low + 1 }, (_, i) => high - i) : [];
  return <div ref={ref}>
    <div className="fp-zoom"><button type="button" className="mk-tool" aria-label="Moins de bougies" disabled={columns <= 1} onClick={() => setZoomed(columns - 1)}>−</button>
      <b>{columns} bougie{columns > 1 ? "s" : ""}</b><button type="button" className="mk-tool" aria-label="Plus de bougies" disabled={columns >= most} onClick={() => setZoomed(columns + 1 >= most ? null : columns + 1)}>+</button>
      <small>{millions ? "millions $" : "milliers $"}</small></div>
    {!rows.length ? <p className="mk-state">Aucune transaction lue sur cette période.</p> :
    <div className="fp-box mk-invert" ref={box} onScroll={onScroll} tabIndex={0} role="region" aria-label="Footprint : ventes et achats par prix, bougie par bougie">
      <table data-side-candle={!both || undefined} style={{ width: sides + cell * bars.length, "--row": `${ROW}px` } as React.CSSProperties}>
        <colgroup><col style={{ width: priceWidth }} />{bars.map(bar => <col key={bar.at} style={{ width: cell }} />)}{bookWidth > 0 && <col style={{ width: bookWidth }} />}</colgroup>
        <thead><tr><th scope="col">$</th>{bars.map((bar, i) => <th scope="col" key={bar.at}><button type="button" className="fp-hour" onClick={() => onBar(bar)} aria-label={`Transactions de ${stamp(bar.at, doc.served_ms)} UTC`}>{stamp(bar.at, doc.served_ms)}
          {divergent.has(i) && <em className="fp-d" title="Divergence">D</em>}{bar.gaps.length > 0 && <em className="fp-gap" title={`Lecture incomplète : ${names(bar.gaps)}`}>!</em>}</button></th>)}{bookWidth > 0 && <th scope="col" className="fp-book">Carnet</th>}</tr></thead>
        <tbody>{rows.map(y => { const area = doc.area, tag = tools.profile && area ? y === area.poc ? "poc" : y === area.vah ? "vah" : y === area.val ? "val" : undefined : undefined;
          return <tr key={y}><th scope="row" data-area={tag}>{tools.profile && <i style={{ width: `${88 * (volumes.get(y) ?? 0) / most_volume}%` }} />}<span>{px(y * step, step)}</span></th>
            {bars.map((bar, i) => <Cell key={bar.at} doc={doc} bar={bar} y={y} mark={marks.get(`${i}|${y}`)} shown={shown} millions={millions} vwap={tools.vwap} onPick={() => onPick(bar, y)} />)}{bookWidth > 0 && <BookCell row={book.get(y)} most={mostOrders} />}</tr>; })}</tbody>
        <tfoot>{foot.map(([name, value], i) => <tr key={name} style={{ "--b": foot.length - 1 - i } as React.CSSProperties}><th scope="row">{name}</th>{bars.map(bar => <td key={bar.at}>{value(bar)}</td>)}{bookWidth > 0 && <td className="fp-book" />}</tr>)}</tfoot>
      </table></div>}
  </div>;
};

const WHY: Record<string, string> = { wall: "mur du carnet", liquidation: "liquidations d’adresses", unfinished: "enchère inachevée", naked_poc: "POC non revisité", zone: "zone empilée" };
const Near: React.FC<{ item: Landmark | null; step: number; arrow: string }> = ({ item, step, arrow }) =>
  <p>{arrow} {item ? <><b>{px(item.level * step, step)}</b> ({item.distance_pct > 0 ? "+" : ""}{num(item.distance_pct, 2)} %)<small>{item.why.map(name => WHY[name]).join(" + ")}</small></> : <small>aucun repère</small>}</p>;

const Strip: React.FC<{ doc: FootDoc }> = ({ doc }) => {
  const { area, price_step: step, readings } = doc, last = [...doc.bars].reverse().find(bar => bar.c !== null)?.c ?? null;
  const known = doc.bars.filter(bar => bar.oi_delta !== null).slice(-12), oi = known.reduce((sum, bar) => sum + bar.oi_delta!, 0);
  const where = !area || last === null ? "—" : last >= (area.vah + 1) * step ? "Au-dessus de la zone" : last < area.val * step ? "Sous la zone" : "Dans la zone";
  return <div className="mk-strip">
    <Block title="Zone de valeur"><b>{where}</b>{area && <p>{px(area.val * step, step)} – {px((area.vah + 1) * step, step)}<small>70 % du volume · POC {px(area.poc * step, step)}</small></p>}</Block>
    <Block title="Positions ouvertes">{known.length ? <><b><Amount value={oi} unit=" $" /></b><p><small>{known.length > 1 ? `${known.length} dernières bougies` : "dernière bougie"} · {names(doc.oi_sources)}</small></p></> : <p><small>{doc.step_ms < 300_000 ? "Un relevé toutes les 5 min : choisis 5 min ou plus." : "Pas encore assez de relevés."}</small></p>}</Block>
    <Block title="Repères proches"><Near item={doc.landmarks.above} step={step} arrow="↑" /><Near item={doc.landmarks.below} step={step} arrow="↓" /></Block>
    <Block title="Lectures"><p>Zones <b>{readings.zones.length}</b> · Absorptions <b>{readings.absorption.length}</b></p><p>Enchères <b>{readings.unfinished.length}</b> · Divergences <b>{readings.divergence.length}</b></p></Block>
  </div>;
};

const Cumulative: React.FC<{ doc: FootDoc }> = ({ doc }) => {
  const { ref, width } = useWidth(), H = 120, values = doc.bars.map(bar => bar.cvd), known = values.filter((value): value is number => value !== null), low = Math.min(0, ...known), high = Math.max(0, ...known);
  const x = (i: number) => (i + 0.5) * width / values.length, y = (value: number) => 6 + (high - value) / (high - low || 1) * (H - 12);
  const day = (i: number) => Math.floor(doc.bars[i].at / 86_400_000);
  const path = values.map((value, i) => value === null ? "" : `${i && values[i - 1] !== null && day(i) === day(i - 1) ? "L" : "M"}${x(i).toFixed(1)} ${y(value).toFixed(1)}`).join("");
  return <Block title="Delta cumulé" note="Achats moins ventes, remis à zéro à minuit UTC.">
    <div ref={ref} className="mk-invert mk-plot"><svg width={width} height={H} role="img" aria-label="Delta cumulé"><path d={`M0 ${y(0)}H${width}`} className="mk-grid" /><path d={path} fill="none" stroke="var(--mk-accent)" strokeWidth="2.2" strokeLinejoin="round" /></svg></div>
    <div className="mk-axis-row"><small>{stamp(doc.bars[0].at, doc.served_ms)}</small>{known.length ? <Amount value={known[known.length - 1]} unit=" $" /> : <b>—</b>}<small>{stamp(doc.end_ms, doc.served_ms)} UTC</small></div>
    {doc.day.gaps.length > 0 && <p className="mk-gap" role="note">Depuis minuit, lecture incomplète : {names(doc.day.gaps)}. Le cumul part des transactions lues.</p>}</Block>;
};

/** Lecture en liste, et ce qu'un futur agent en lira. Observation seulement. */
const Signals: React.FC<{ doc: FootDoc }> = ({ doc }) => {
  const [copied, setCopied] = useState("Copier la lecture");
  const { bars, readings: read, price_step: step, area } = doc, last = bars[bars.length - 1];
  const at = (bar: number) => stamp(bars[bar].at, doc.served_ms), price = (level: number) => px(level * step, step), recent = <T,>(list: T[], text: (item: T) => string) => list.length ? list.slice(-3).map(text).join(", ") : "Aucune";
  const lines: [string, string, React.ReactNode][] = [
    ["Volume relatif", `contre la médiane des ${doc.activity?.bars ?? 20} bougies d’avant ; dit l’agitation, pas le sens`, doc.activity ? `×${num(doc.activity.relative_volume, 2)}` : "—"],
    ["Delta de la bougie", "achats agressifs moins ventes agressives", last.delta === null ? "—" : <Amount value={last.delta} unit=" $" />],
    ["Delta cumulé", "somme des deltas depuis minuit UTC", last.cvd === null ? "—" : <Amount value={last.cvd} unit=" $" />],
    ["VWAP de séance", "prix moyen pondéré depuis minuit UTC", last.vwap === null ? "—" : `${px(last.vwap, step)} ± ${px(last.sigma, step)}`],
    ["Zone de valeur", `70 % du volume des ${bars.length} bougies`, area ? `${price(area.val)} – ${price(area.vah + 1)}` : "—"],
    ["Zones empilées", `au moins 3 déséquilibres ×${nativeDecimal(String(doc.ratio))} de suite`, recent(read.zones, z => `${z.side === "buy" ? "achats" : "ventes"} ${price(z.low)} – ${price(z.high + 1)}`)],
    ["Absorption", "gros volume agressif à un extrême, clôture de l’autre côté", recent(read.absorption, a => `${a.side === "buyers" ? "acheteurs" : "vendeurs"} à ${price(a.level)} (${at(a.bar)})`)],
    ["Enchères inachevées", "extrême pas dépassé depuis", recent(read.unfinished, u => `${u.side === "high" ? "haut" : "bas"} ${price(u.level)}`)],
    ["POC non revisités", "prix le plus échangé, pas retouché", recent(read.naked_poc, p => price(p.level))],
    ["Divergences", "bougie et delta opposés", recent(read.divergence, d => at(d.bar))],
  ];
  // POC non revisités, enchères inachevées, zones empilées et repères restent à l'écran : ils n'annoncent presque rien.
  const json = JSON.stringify({ schema: "market-tape-footprint/2", usage: "observation seulement, aucune autorité de décision", symbol: doc.symbol, source: doc.source, sources: doc.sources, interval: doc.interval,
    bar_start: new Date(last.at).toISOString(), incomplete: last.gaps, buy: last.buy, sell: last.sell, activity: doc.activity,
    context: { note: "décrit la bougie écoulée, n'annonce pas la suivante", delta: last.delta, cvd: last.cvd, vwap: last.vwap, sigma: last.sigma, area } }, null, 1);
  const copy = async () => { try { await navigator.clipboard.writeText(json); setCopied("Copié"); } catch { setCopied("Copie refusée : ouvre le format"); } };
  return <><Block title="Lecture du marché" note={`Bougie de ${stamp(last.at, doc.served_ms)} UTC · ${TAPE_INTERVAL_LABEL[doc.interval]} · ${doc.sources.length} exchange${doc.sources.length > 1 ? "s" : ""}`}>
    <ul className="mk-signals">{lines.map(([name, rule, value]) => <li key={name}><span><b>{name}</b><small>{rule}</small></span><span>{value}</span></li>)}</ul>
    <Gaps venues={last.gaps} what="Relevé de la dernière bougie" /></Block>
    <Block title="Pour un futur agent" note="Transactions, volume relatif, et delta comme contexte, avec les manques. Il observe, il ne décide pas.">
      <button type="button" className="mk-cta" onClick={() => void copy()}>{copied}</button><details><summary>Voir le format</summary><pre>{json}</pre></details></Block></>;
};

const Chips: React.FC<{ title: string; items: readonly (readonly [string, string, ...string[]])[]; on: Record<string, boolean>; toggle: (key: string) => void }> = ({ title, items, on, toggle }) =>
  <div role="group" aria-label={title}><p className="mk-note">{title}</p><div className="mk-chips">{items.map(([key, name]) => <button type="button" className="mk-chip" key={key} aria-pressed={on[key]} onClick={() => toggle(key)}>{name}</button>)}</div></div>;

const LEGEND: Record<Content, string> = { bidAsk: "ventes à gauche, achats à droite", delta: "delta en couleur", clusters: "volume total en gris" };
const Main: React.FC<{ doc: FootDoc; scope: Scope; tools: Record<Tool, boolean>; shown: Shown }> = ({ doc, scope, tools, shown }) => {
  const [picked, setPicked] = useState<{ at: number; level: number } | null>(null);
  const [trades, setTrades] = useState<number | null>(null);
  const bar = picked && doc.bars.find(item => item.at === picked.at && item.levels.some(level => level[0] === picked.level));
  const orders = useTape("orders", tools.carnet ? { symbol: scope.symbol, source: scope.source, step: doc.group } : null);
  const partial = [...new Set(doc.bars.slice(-12).flatMap(item => item.gaps))];
  return <>
    <FootTable doc={doc} orders={orders.kind === "ready" ? orders.doc : null} shown={shown} tools={tools} onPick={(item, level) => { setTrades(null); setPicked({ at: item.at, level }); }} onBar={item => { setPicked(null); setTrades(item.at); }} />
    {bar && picked && <Detail doc={doc} bar={bar} y={picked.level} onClose={() => setPicked(null)} onTrades={() => { setTrades(bar.at); setPicked(null); }} />}
    {trades !== null && <CandleTrades scope={scope} from={trades} to={trades + doc.step_ms} onClose={() => setTrades(null)} />}
    <p className="mk-note mk-pad">Dans chaque case : {CONTENTS.filter(([key]) => shown[key]).map(([key]) => LEGEND[key]).join(", ")}. Cadre : déséquilibre. Trait bleu : prix le plus échangé. Bougie de {VENUE_LABEL[doc.reference]}, volumes de {doc.sources.length > 1 ? `${doc.sources.length} exchanges` : names(doc.sources)}. Touche une case ou une heure pour le détail.</p>
    <Gaps venues={partial} what="« ! » :" />
  </>;
};

export const Footprint: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["footprint"]);
  const [ratio, setRatio] = useSetting("footprint.ratio", 3), [open, setOpen] = useState(false), [help, setHelp] = useState(false);
  const [savedTools, setTools] = useSetting<Partial<Record<Tool, boolean>>>("footprint.outils", {});
  const [savedShown, setShown] = useSetting<Partial<Shown>>("footprint.cases", {});
  const [savedPanels, setPanels] = useSetting<Partial<Record<Panel, boolean>>>("footprint.blocs", {});
  const [savedLive, setLive] = useSetting<Partial<Live>>("footprint.direct", {});
  const tools = useMemo(() => ({ ...START, ...savedTools }), [savedTools]);
  const shown = { ...ALL_SHOWN, ...savedShown }, panels = { ...NO_PANEL, ...savedPanels }, live = { ...ALL_LIVE, ...savedLive };
  const state = useSteady(useTape("footprint", { symbol, source: scope.source, interval: scope.interval, ratio }), `${symbol}|${scope.source}|${scope.interval}`);
  const pickContent = (key: string) => { const next = { ...shown, [key]: !shown[key as Content] }; if (next.bidAsk || next.delta || next.clusters) setShown(next); };
  const doc = state.kind === "ready" ? state.doc : null;
  return <div data-testid="footprint-reel"><ScopeBar scope={scope} path={footprintPath} />
    <section className="mk-block fp-one-block" aria-label="Bougies, DOM et Tape">
      <button type="button" className="fp-menu" aria-expanded={open} onClick={() => setOpen(!open)}><span><b>Affichage et outils</b><small>{[...CONTENTS.filter(([key]) => shown[key]), ...LIVE.filter(([key]) => live[key])].map(([, name]) => name).join(" + ")}</small></span><Icon name="down" size={16} stroke={2.4} /></button>
      {open && <div className="fp-choices">
        <Chips title="Dans chaque case" items={CONTENTS} on={shown} toggle={pickContent} />
        <Chips title="Sur le graphique" items={TOOLS} on={tools} toggle={key => setTools({ ...tools, [key]: !tools[key as Tool] })} />
        <Chips title="Sous le graphique, en direct" items={LIVE} on={live} toggle={key => setLive({ ...live, [key]: !live[key as keyof Live] })} />
        <Chips title="Ajouter en dessous" items={PANELS} on={panels} toggle={key => setPanels({ ...panels, [key]: !panels[key as Panel] })} />
        <Segments label="Déséquilibre minimal" value={String(ratio)} options={[["1.5", "×1,5"], ["2", "×2"], ["3", "×3"], ["4", "×4"]]} onChange={value => setRatio(Number(value))} />
        <button type="button" className="mk-link" aria-expanded={help} onClick={() => setHelp(!help)}>Règles des outils</button>
        {help && <ul className="mk-rules">{TOOLS.map(([key, name, rule]) => <li key={key}><b>{name}</b> : {rule}</li>)}<li>Ces lectures décrivent le passé. Aucune ne prédit le prix.</li></ul>}</div>}
      <Ready state={state}>{found => <Main key={symbol} doc={found} scope={scope} tools={tools} shown={shown} />}</Ready>
      {(live.dom || live.tape || panels.murs || panels.agent) && <DomTape symbol={symbol} source={scope.source} show={{ ...live, walls: panels.murs, agent: panels.agent }} />}
      {doc && panels.signaux && <Signals doc={doc} />}
      {doc && panels.reperes && <Strip doc={doc} />}
      {panels.profil && <ProfilePanel scope={scope} />}
      {doc && panels.cumul && <Cumulative doc={doc} />}
      {panels.carnet && <OrderBook symbol={symbol} source={scope.source} />}</section></div>;
};
