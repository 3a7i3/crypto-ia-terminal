import React, { useState } from "react";
import { baseOf, nativeDecimal } from "../format";
import { VENUE_LABEL } from "../radarContract";
import { useTape, type TapeState } from "./client";
import type { Execution, FlowWindow, MicroTape } from "./contract";
import { Amount, Block, clock, Gaps, Pct, px, Ready, Segments, Split, stamp, Table, usd, useSetting, type Scope } from "./ui";

const exact = (value: number) => nativeDecimal(value.toFixed(0));
const Money: React.FC<{ row: Execution }> = ({ row }) => <b className="mk-change" data-dir={row[4] ? "up" : "down"}><span aria-hidden="true">{row[4] ? "↑" : "↓"}</span><span className="mk-sr">{row[4] ? "Achat" : "Vente"}</span> {exact(row[3])}</b>;
const LENGTH: Record<number, string> = { 1: "1 min", 5: "5 min", 15: "15 min", 60: "1 h" };

const Window: React.FC<{ item: FlowWindow }> = ({ item }) => <>
  <Split buy={item.buy} sell={item.sell} />
  <dl><div><dt>Volume</dt><dd>{usd(item.buy + item.sell)} $</dd></div>
    <div><dt>Delta</dt><dd><Amount value={item.buy - item.sell} unit=" $" /></dd></div>
    <div><dt>Prix</dt><dd><Pct value={item.price_pct} /></dd></div>
    {item.minutes < 60 && <div><dt>Rythme / dernière heure</dt><dd>{item.rate === null ? "heure incomplète" : <b>×{nativeDecimal(item.rate.toFixed(2))}</b>}</dd></div>}</dl>
  <Gaps venues={item.gaps} what="Flux" /></>;

export const FlowPanel: React.FC<{ doc: MicroTape }> = ({ doc }) => {
  const [length, setLength] = useSetting("flux", 15);
  const item = doc.flow.find(entry => entry.minutes === length) ?? doc.flow[0];
  return <Block title="Flux exécuté" note={`Minutes closes jusqu’à ${stamp(doc.until_ms, doc.served_ms)} UTC`}>
    <Segments label="Durée du flux" value={String(item.minutes)} options={doc.flow.map(entry => [String(entry.minutes), LENGTH[entry.minutes]])} onChange={value => setLength(Number(value))} />
    <Window item={item} /></Block>;
};
export const ZonesPanel: React.FC<{ doc: MicroTape }> = ({ doc }) => {
  const { step, rows, gaps } = doc.zones;
  return <Block title="Zones de fort volume · 1 h">
    {rows.length ? <ul className="mk-zones">{rows.map(zone => <li key={zone.level}>
      <span>{px(zone.level * step, step)} – {px((zone.level + 1) * step, step)}<small>{Math.round(zone.share_pct)} % du volume · {zone.buy >= zone.sell ? "achats dominants" : "ventes dominantes"}</small></span>
      <b className="mk-change" data-dir={zone.buy >= zone.sell ? "up" : "down"}>{usd(zone.buy + zone.sell)} $</b></li>)}</ul> : <p className="mk-state">Aucune transaction lue depuis une heure.</p>}
    <Gaps venues={gaps} what="Volume" /></Block>;
};
export const RecentTrades: React.FC<{ scope: Scope }> = ({ scope }) => {
  const state = useTape("live", { symbol: scope.symbol, source: scope.source });
  return <Block title="Transactions en direct">{state.kind === "ready"
    ? <Table label="Dernières exécutions" head={["UTC", "Exchange", "Montant $", "Prix $"]} empty="Aucune transaction récente." rows={state.doc.recent.slice(0, 10).map(row => [clock(row[0]), VENUE_LABEL[row[1]], <Money row={row} />, px(row[2])])} />
    : <p className="mk-state">{state.kind === "loading" ? "Lecture…" : state.detail}</p>}</Block>;
};

const rowsOf = (list: Execution[], base: number) => list.map(row => [clock(row[0]), VENUE_LABEL[row[1]], <Money row={row} />, px(row[2]), nativeDecimal((row[3] / row[2]).toFixed(base))]);
const SIDES: [string, string][] = [["tous", "Tous"], ["achats", "Achats"], ["ventes", "Ventes"]];
const PAGE = 40;

const Ribbon: React.FC<{ scope: Scope }> = ({ scope }) => {
  const state = useTape("live", { symbol: scope.symbol, source: scope.source });
  const [side, setSide] = useSetting("ruban.sens", "tous");
  const [min, setMin] = useSetting("ruban.min", 0);
  const [frozen, setFrozen] = useState<Execution[] | null>(null);
  return <Ready state={state}>{doc => {
    const list = (frozen ?? doc.recent).filter(row => row[3] >= min && (side === "tous" || (row[4] === 1) === (side === "achats")));
    return <Block title="Ruban des exécutions" note="Les 300 dernières, tous exchanges confondus. ↑ achat agressif, ↓ vente agressive.">
      <div className="mk-filters"><Segments label="Sens" value={side} options={SIDES} onChange={setSide} />
        <label>Montant min. $<input type="number" inputMode="numeric" min={0} value={min || ""} placeholder="0" onChange={event => setMin(Math.max(0, Number(event.target.value) || 0))} /></label>
        <button type="button" className="mk-tool" aria-pressed={frozen !== null} onClick={() => setFrozen(frozen ? null : doc.recent)}>{frozen ? "Reprendre" : "Figer"}</button></div>
      <Table label="Exécutions" head={["UTC", "Exchange", "Montant $", "Prix $", `Quantité ${baseOf(doc.symbol)}`]} rows={rowsOf(list.slice(0, 120), 4)} empty="Aucune exécution avec ces filtres." /></Block>;
  }}</Ready>;
};
const Largest: React.FC<{ doc: MicroTape }> = ({ doc }) => {
  const [limit, setLimit] = useState(PAGE);
  return <Block title="Plus grosses transactions · 1 h" note="Une exécution réunit les transactions du même exchange, du même sens et de la même milliseconde.">
    <Table label="Plus grosses transactions" head={["UTC", "Exchange", "Montant $", "Prix $", `Quantité ${baseOf(doc.symbol)}`]} rows={rowsOf(doc.largest.slice(0, limit), 4)} empty="Aucune transaction lue depuis une heure." />
    {doc.largest.length > limit && <button type="button" className="mk-more" onClick={() => setLimit(limit + PAGE)}>Afficher la suite</button>}
    <Gaps venues={doc.zones.gaps} what="Relevé" /></Block>;
};

/** Ruban, achats et ventes, grosses transactions : mêmes lectures que la vue d'ensemble. */
export const FlowViews: React.FC<{ scope: Scope; tape: TapeState<MicroTape> }> = ({ scope, tape }) => {
  if (scope.view === "ruban") return <Ribbon scope={scope} />;
  return <Ready state={tape}>{doc => scope.view === "grosses" ? <Largest doc={doc} />
    : <div className="mk-panels">{doc.flow.map(item => <Block key={item.minutes} title={`Achats et ventes · ${LENGTH[item.minutes]}`}><Window item={item} /></Block>)}</div>}</Ready>;
};

/** Plus grosses exécutions d'une bougie close, ouvertes depuis une bulle ou une colonne. */
export const CandleTrades: React.FC<{ scope: Scope; from: number; to: number; onClose: () => void }> = ({ scope, from, to, onClose }) => {
  const state = useTape("executions", { symbol: scope.symbol, source: scope.source, from, to });
  return <section className="mk-block mk-linked" aria-label="Transactions de la bougie">
    <header><h3>Bougie {stamp(from, Date.now())} – {stamp(to, from)} UTC</h3><button type="button" className="mk-tool" onClick={onClose}>Fermer</button></header>
    <Ready state={state}>{doc => <><Split buy={doc.buy} sell={doc.sell} />
      <p className="mk-note">{nativeDecimal(String(doc.count))} transactions. Voici les plus grosses ; les autres ne sont pas gardées une par une.</p>
      <Table label="Plus grosses transactions de la bougie" head={["UTC", "Exchange", "Montant $", "Prix $"]} rows={doc.largest.slice(0, 20).map(row => [clock(row[0]), VENUE_LABEL[row[1]], <Money row={row} />, px(row[2])])} />
      <Gaps venues={doc.gaps} what="Relevé" /></>}</Ready></section>;
};
