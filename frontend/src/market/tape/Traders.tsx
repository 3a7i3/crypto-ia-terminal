import React, { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { baseOf, nativeDecimal, signedPct } from "../format";
import { DEFAULT_PAIR, PAIR_PARAM, TRADERS_PATH, validPair } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import { TAPE_ASSETS, type TraderBand, type TraderEvent, type TraderRow, type TradersDoc } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { Amount, Axis, Block, clock, num, px, Ready, ScopeBar, Split, stamp, SubTabs, Table, usd, useScope, useSetting, useWidth } from "./ui";

const VIEWS: [string, string][] = [["positions", "Positions"], ["entrees", "Prix d’entrée"], ["liquidations", "Liquidations"], ["suivi", "Suivi"]];
const EVENTS: Record<TraderEvent, string> = { open: "Ouverture", increase: "Augmentation", reduce: "Réduction", flip: "Inversion", close: "Fermeture" };
const EMPTY = { address: "", side: "all", event: "all", min_usd: "", min_quantity: "", min_leverage: "", max_distance: "", min_pnl: "", max_pnl: "" };
type Filters = typeof EMPTY;
const NUMBERS: [keyof Filters, string][] = [["min_usd", "Position min. $"], ["min_quantity", "Quantité min."], ["min_leverage", "Levier min."], ["max_distance", "Liquidation à % max."], ["min_pnl", "PnL min. $"], ["max_pnl", "PnL max. $"]];
const short = (address: string) => `${address.slice(0, 6)}…${address.slice(-4)}`;
const Side: React.FC<{ side: TraderRow["side"] }> = ({ side }) => side === null ? <span>Fermée</span> : <b className="mk-change" data-dir={side === "long" ? "up" : "down"}>{side === "long" ? "Long" : "Short"}</b>;
const Away: React.FC<{ row: TraderRow }> = ({ row }) => row.distance_pct === null ? <span>—</span> : <span data-near={Math.abs(row.distance_pct) <= 5 || undefined}>{signedPct(row.distance_pct, 1)}</span>;
const liquidation = (row: TraderRow) => row.side === null ? "—" : row.liquidation === null ? "aucune" : px(row.liquidation);
const amountOf = (value: number) => nativeDecimal(String(Number(Math.abs(value).toPrecision(5))));
const eventOf = (row: TraderRow, now: number) => row.event ? `${EVENTS[row.event[0]]} · ${stamp(row.event[1], now)}` : "—";

const FiltersBar: React.FC<{ value: Filters; onChange: (value: Filters) => void }> = ({ value, onChange }) => {
  const set = (name: keyof Filters, next: string) => onChange({ ...value, [name]: next }), used = Object.keys(EMPTY).filter(name => value[name as keyof Filters] !== EMPTY[name as keyof Filters]).length;
  return <details className="mk-tools"><summary>Filtres{used > 0 && ` (${used})`}</summary><div className="mk-filters">
    <label>Adresse<input type="search" maxLength={42} defaultValue={value.address} key={`a${used}`} placeholder="0x…" onBlur={event => /^[0-9a-fx]*$/i.test(event.target.value.trim()) ? set("address", event.target.value.trim()) : event.target.value = value.address} /></label>
    <label>Sens<select value={value.side} onChange={event => set("side", event.target.value)}><option value="all">Tous</option><option value="long">Long</option><option value="short">Short</option></select></label>
    <label>Évolution<select value={value.event} onChange={event => set("event", event.target.value)}><option value="all">Toutes</option>{Object.entries(EVENTS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
    {NUMBERS.map(([name, label]) => <label key={name}>{label}<input type="number" inputMode="decimal" defaultValue={value[name]} key={`${name}${used}`} onBlur={event => { if (event.target.value !== value[name]) set(name, event.target.value !== "" && (name.endsWith("pnl") || Number(event.target.value) >= 0) ? event.target.value : ""); }} /></label>)}
    {used > 0 && <button type="button" className="mk-link" onClick={() => onChange(EMPTY)}>Tout effacer</button>}</div></details>;
};

const Wallet: React.FC<{ row: TraderRow; doc: TradersDoc; followed: boolean; onFollow: () => void; onClose: () => void }> = ({ row, doc, followed, onFollow, onClose }) => {
  const box = useRef<HTMLElement>(null);
  useEffect(() => { box.current?.scrollIntoView?.({ block: "nearest" }); }, [row.address]);
  const facts: [string, React.ReactNode][] = [["Position", row.side ? `${usd(row.usd)} $` : "fermée"], ["Quantité", row.side ? `${amountOf(row.quantity)} ${baseOf(doc.symbol)}` : "—"], ["Entrée", `${px(row.entry)} $`], ["Prix actuel", `${px(doc.price)} $`],
    ["PnL latent", row.pnl === null ? "—" : <Amount value={row.pnl} unit=" $" />], ["Levier", `×${row.leverage} ${row.cross ? "croisé" : "isolé"}`], ["Liquidation", row.liquidation === null ? liquidation(row) : `${px(row.liquidation)} $`], ["Distance", <Away row={row} />]];
  return <section className="mk-block mk-linked" aria-label="Fiche de l’adresse" ref={box}><header><h3>{baseOf(doc.symbol)} · <Side side={row.side} /></h3><button type="button" className="mk-tool" onClick={onClose}>Fermer</button></header>
    <p className="mk-address">{row.address}</p>
    <dl className="mk-measures">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd data-state="READ">{value}</dd></div>)}</dl>
    {row.side && (row.cross ? <p>Marge <b>croisée</b> : tout le compte{row.equity !== null && `, soit ${usd(row.equity)} $,`} garantit la position. L’entrée, la quantité et le levier ne suffisent donc pas pour trouver ce prix.</p>
      : <p>Marge <b>isolée</b> : seule la marge de cette position{row.margin !== null && `, soit ${usd(row.margin)} $,`} la garantit.</p>)}
    {row.side && row.liquidation === null && <p>Hyperliquid ne donne pas de prix de liquidation : le compte couvre la position à tout prix atteignable.</p>}
    <p className="mk-note">Prix de liquidation publié par Hyperliquid, avec {num(doc.maintenance_pct, 2)} % de marge de maintien pour cette crypto. Il bouge avec le financement et les autres positions du compte. Dernière évolution : {eventOf(row, doc.served_ms)}. Adresse relue à {clock(row.read_ms)} UTC, suivie par le serveur depuis {stamp(row.since_ms, doc.served_ms)}.</p>
    <button type="button" className="mk-cta" aria-pressed={followed} onClick={onFollow}>{followed ? "★ Ne plus suivre" : "☆ Suivre cette adresse"}</button></section>;
};

const Entries: React.FC<{ doc: TradersDoc }> = ({ doc }) => {
  const { ref, width } = useWidth(), height = width < 700 ? 340 : 420, histogram = width < 700 ? 64 : 130, map = doc.entries, frame = map && frameOf(doc.bars, width - histogram, height, 0, map);
  const most = map ? Math.max(1, ...map.long.map((value, q) => value + map.short[q])) : 1, size = map ? height / map.long.length : 0;
  const zones = (side: "long" | "short") => { const top = Math.max(1, ...doc.zones[side].map(row => row[1])); return <><h4>{side === "long" ? "Longs" : "Shorts"}</h4>{doc.zones[side].length ? doc.zones[side].map(([price, amount, count]) => <div className="mk-ladder" key={price}><span>{px(price)}</span><i data-side={side === "long" ? "buy" : "sell"} style={{ width: `${100 * amount / top}%` }} /><b>{usd(amount)} $<small> {count} adr.</small></b></div>) : <p className="mk-note">Aucune position.</p>}</>; };
  return <><Block title="Où les positions ont été ouvertes" note="Bandes : prix d’entrée moyen des adresses lues. Plus c’est marqué, plus le montant est gros. Vert : longs dominants. Rouge : shorts.">
    <div ref={ref} className="mk-invert mk-plot">{map && frame ? <svg width={width} height={height} role="img" aria-label="Bougies et prix d’entrée des positions">
      {map.long.map((long, q) => { const all = long + map.short[q]; if (!all) return null; const top = height - (q + 1) * size, wide = (histogram - 8) * all / most, part = long / all;
        return <g key={q}><rect x={0} y={top} width={frame.plot} height={size} fill={part >= 0.5 ? "var(--mk-up)" : "var(--mk-down)"} opacity={0.08 + 0.3 * all / most} /><rect x={width - histogram + 6} y={top + 1} width={wide * part} height={size - 2} fill="var(--mk-up)" /><rect x={width - histogram + 6 + wide * part} y={top + 1} width={wide * (1 - part)} height={size - 2} fill="var(--mk-down)" /></g>; })}
      <PriceFrame bars={doc.bars} frame={frame} width={width - histogram} height={height} /></svg> : <p className="mk-state">Aucune transaction lue sur cette période.</p>}</div>
    {frame && <Axis width={frame.plot} from={doc.bars[0].at} to={doc.end_ms} now={doc.served_ms} />}
    {map && map.outside > 0 && <p className="mk-note">{map.outside} position{map.outside > 1 ? "s" : ""} hors de ces prix : {usd(map.above)} $ ouverts plus haut, {usd(map.below)} $ plus bas.</p>}
    <p className="mk-note">Bougies de {VENUE_LABEL[doc.reference]}, entrées d’Hyperliquid : les deux prix peuvent différer un peu.</p></Block>
    <Block title="Plus grosses zones d’entrée" note="Tranches de 0,5 % du prix.">{zones("long")}{zones("short")}</Block></>;
};

const Bands: React.FC<{ doc: TradersDoc; pick: (row: TraderRow) => void }> = ({ doc, pick }) => {
  const most = Math.max(1, ...doc.bands.map(band => band.usd));
  const line = (band: TraderBand) => <div className="mk-ladder mk-liquid" key={`${band.side}${band.from_pct}`}><span>{band.from_pct ? `${band.side > 0 ? "+" : "−"}${band.from_pct}${band.open ? " % et plus" : ` à ${band.from_pct + 5} %`}` : "moins de 5 %"}<small>{band.open ? `${band.side > 0 ? "dès" : "sous"} ${px(band.near)}` : `${px(band.near)} – ${px(band.far)}`}</small></span><i data-side={band.side > 0 ? "buy" : "sell"} style={{ width: `${100 * band.usd / most}%` }} /><b>{usd(band.usd)} $<small> {band.count} adr.</small></b></div>;
  const rows = doc.rows.filter(row => row.distance_pct !== null).sort((a, b) => Math.abs(a.distance_pct!) - Math.abs(b.distance_pct!));
  return <><Block title="Où se trouvent les liquidations" note="Au-dessus du prix : shorts liquidés s’il monte. En dessous : longs liquidés s’il baisse. Une tranche absente ne contient aucune adresse lue.">
    {doc.bands.filter(band => band.side > 0).map(line)}<p className="mk-now">Prix actuel {px(doc.price)} $</p>{doc.bands.filter(band => band.side < 0).map(line)}
    {doc.unliquidated > 0 && <p className="mk-note">{doc.unliquidated} position{doc.unliquidated > 1 ? "s" : ""} sans prix de liquidation.</p>}</Block>
    <Block title="De la plus proche à la plus lointaine" note="En orange : à 5 % du prix ou moins."><Table label="Liquidations par distance" head={["Adresse", "Sens", "Liquidation $", "Distance", "Position $", "Marge"]} empty="Aucune position avec un prix de liquidation." rows={rows.slice(0, 60).map(row => [
      <button type="button" className="mk-link" onClick={() => pick(row)}>{short(row.address)}</button>, <Side side={row.side} />, liquidation(row), <Away row={row} />, usd(row.usd), row.cross ? "croisée" : "isolée"])} /></Block></>;
};

const Positions: React.FC<{ label: string; rows: TraderRow[]; doc: TradersDoc; watched: string[]; follow: (address: string) => void; pick: (row: TraderRow) => void; empty: string }> = ({ label, rows, doc, watched, follow, pick, empty }) =>
  <Table label={label} head={["Adresse", "Sens", "Position $", "PnL latent $", "Entrée $", "Liquidation $", "Distance", "Levier", "Évolution UTC"]} empty={empty}
    rows={rows.map(item => [<span className="mk-pair"><button type="button" className="mk-follow" aria-pressed={watched.includes(item.address)} aria-label={`Suivre ${short(item.address)}`} onClick={() => follow(item.address)}>{watched.includes(item.address) ? "★" : "☆"}</button><button type="button" className="mk-link" onClick={() => pick(item)}>{short(item.address)}</button></span>,
      <Side side={item.side} />, item.side ? usd(item.usd) : "—", item.pnl === null ? "—" : <Amount value={item.pnl} />, px(item.entry), liquidation(item), <Away row={item} />, `×${item.leverage} ${item.cross ? "croisé" : "isolé"}`, eventOf(item, doc.served_ms)])} />;

export const Traders: React.FC = () => {
  const [params, setParams] = useSearchParams(), asked = params.get(PAIR_PARAM), symbol = validPair(asked) ? asked : DEFAULT_PAIR;
  const scope = useScope(symbol, VIEWS.map(([key]) => key));
  const [filters, setFilters] = useState<Filters>(EMPTY), [watched, setWatched] = useSetting<string[]>("suivis", []), [picked, setPicked] = useState<string | null>(null);
  const own = scope.view === "suivi", query = own ? {} : Object.fromEntries(Object.entries(filters).filter(([name, value]) => value !== EMPTY[name as keyof Filters]));
  const state = useSteady(useTape("traders", { symbol, interval: scope.interval, ...query }), `${symbol}|${scope.interval}|${own}`);
  const follow = (address: string) => setWatched(watched.includes(address) ? watched.filter(item => item !== address) : [...watched, address]);
  return <div data-testid="traders"><ScopeBar scope={scope} path={() => TRADERS_PATH} assets={TAPE_ASSETS} venues={false} interval={scope.view === "entrees"} pick={next => { setPicked(null); setParams(previous => { const query = new URLSearchParams(previous); query.set(PAIR_PARAM, next); return query; }, { replace: true }); }} />
    <SubTabs label="Vues des traders" views={VIEWS} current={scope.view} />
    {!own && <FiltersBar value={filters} onChange={setFilters} />}
    <Ready state={state}>{doc => {
      const mine = own ? doc.rows.filter(row => watched.includes(row.address)) : doc.rows, rows = mine.filter(row => row.side !== null), closed = mine.filter(row => row.side === null), row = doc.rows.find(item => item.address === picked);
      const lost = own ? watched.filter(address => !doc.rows.some(item => item.address === address)) : [], pick = (item: TraderRow) => setPicked(item.address);
      return <>
        {doc.stale && <p className="mk-gap" role="status">La lecture d’Hyperliquid est arrêtée. Dernière lecture : {stamp(doc.read_ms, doc.served_ms)} UTC.</p>}
        {row && <Wallet row={row} doc={doc} followed={watched.includes(row.address)} onFollow={() => follow(row.address)} onClose={() => setPicked(null)} />}
        {scope.view === "entrees" ? <Entries doc={doc} /> : scope.view === "liquidations" ? <Bands doc={doc} pick={pick} /> :
          <Block title={own ? "Adresses suivies" : "Positions ouvertes"} note={own ? "Ta liste est gardée dans ce navigateur." : "Touche une adresse pour sa fiche, ☆ pour la suivre."}>
            {(rows.length > 0 || !closed.length) && <Positions label="Positions par adresse" rows={rows.slice(0, 150)} {...{ doc, watched, follow, pick }} empty={own ? "Aucune adresse suivie n’a de position sur cette crypto." : "Aucune position avec ces filtres."} />}
            {rows.length > 150 && <p className="mk-note">150 plus grosses sur {rows.length}.</p>}
            {closed.length > 0 && <details className="mk-tools" open={!rows.length || undefined}><summary>Fermées depuis moins d’un jour ({closed.length})</summary>
              <Positions label="Positions fermées" rows={closed.slice(0, 150)} {...{ doc, watched, follow, pick }} empty="" /></details>}
            {lost.length > 0 && <p className="mk-note">Sans position lue sur {baseOf(symbol)} : {lost.map(short).join(", ")}.</p>}</Block>}
        {!own && doc.held > 0 && <Block title="Répartition"><Split buy={doc.long_usd} sell={doc.short_usd} left="Longs" right="Shorts" /><p className="mk-note">{doc.held} position{doc.held > 1 ? "s" : ""}{doc.accounts > doc.held ? ` sur ${doc.accounts} adresses` : ""}. Dans tout le marché, chaque long a un short en face : ce partage décrit seulement les adresses lues.</p></Block>}
        <p className="mk-note mk-pad">Source : Hyperliquid, données publiques. Le serveur découvre une adresse quand elle échange une des dix cryptos, et la garde à partir de {usd(doc.smallest_usd)} $ de position, 400 au plus. {doc.checked} adresses examinées{doc.collected_since_ms !== null && ` depuis ${stamp(doc.collected_since_ms, doc.served_ms)} UTC`}. Une grosse adresse qui n’échange pas reste invisible.</p></>; }}</Ready></div>;
};
