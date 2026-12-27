/** EX-MKT-18 · DOM + Tape en direct. Tout est calculé par le serveur ; l'écran met en forme. */
import React from "react";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { DomDoc, DomRow, DomSize, Source } from "./contract";
import { Amount, Block, clock, NBSP, names, num, px, Ready, Segments, Table, toneOf, usd, useSetting, useWidth } from "./ui";

const VIEWS: [string, string][] = [["both", "DOM + Tape"], ["dom", "DOM"], ["tape", "Tape"]];
const FATE = { executed: "exécuté", withdrawn: "retiré", mixed: "mêlé" } as const;
const WIDE = 760;
const lasted = (ms: number) => ms < 60_000 ? `${Math.round(ms / 1000)}${NBSP}s` : `${Math.floor(ms / 60_000)}${NBSP}min${NBSP}${String(Math.floor(ms % 60_000 / 1000)).padStart(2, "0")}`;
const signed = (value: number, digits: number) => Math.abs(value) < 0.5 / 10 ** digits ? num(0, digits) : `${value > 0 ? "+" : value < 0 ? "\u2212" : ""}${num(Math.abs(value), digits)}`;
const least = (yes: boolean | undefined) => yes ? `≥${NBSP}` : "";

const Side: React.FC<{ doc: DomDoc; rows: DomRow[]; sell: boolean }> = ({ doc, rows, sell }) => {
  const most = Math.max(1, ...rows.map(row => row.usdt ?? 0)), shown = sell ? [...rows].reverse() : rows;
  return <tbody data-side={sell ? "sell" : "buy"}>{shown.map(row => { const done = row.bought + row.sold; return <tr key={row.rank} data-wall={row.wall || undefined}>
    <th scope="row">{doc.aligned ? (row.price > 0 ? "+" : "\u2212") + px(Math.abs(row.price), doc.price_step) : px(row.price, doc.price_step)}</th>
    <td>{row.usdt === null ? <small>non lu</small> : <><i style={{ width: `${100 * row.usdt / most}%` }} /><span>{least(row.partial)}{usd(row.usdt)}</span></>}</td>
    <td>{row.wall ? <b>mur{row.wall_ms ? ` ${least(row.wall_least)}${lasted(row.wall_ms)}` : ""}</b> : row.usdt === null ? "" : `${least(row.total_partial)}${usd(row.total)}`}</td>
    <td>{done > 0 ? <span className="mk-change" data-dir={row.bought >= row.sold ? "up" : "down"}>{usd(done)}</span> : "·"}</td></tr>; })}</tbody>;
};

const Ladder: React.FC<{ doc: DomDoc; count: number; group: string; setGroup: (value: string) => void }> = ({ doc, count, group, setGroup }) => {
  const buy = doc.balance.buy_pct, spread = doc.measures.spread_bp;
  return <section className="mk-dom mk-invert" aria-label="Carnet">
    <header><h3>Carnet</h3><Segments label="Pas entre deux lignes, en dollars" value={group} options={["1", "2", "5"].map(value => [value, `${px(doc.unit * Number(value), doc.unit)}${NBSP}$`])} onChange={setGroup} /></header>
    {!doc.asks.length ? <p className="mk-state">Aucun carnet lu en ce moment. Rien n’est montré comme actuel.</p> : <>
      {buy === null ? <p className="mk-note">Balance non lue.</p> : <div className="mk-dom-balance"><p><b className="mk-change" data-dir="up">Achats {num(buy, 0)}{NBSP}%</b><b className="mk-change" data-dir="down">{num(100 - buy, 0)}{NBSP}% Ventes</b></p>
        <div aria-hidden="true"><span style={{ width: `${buy}%` }} /></div><small>Jusqu’à {px(doc.balance.reach, doc.unit)}{NBSP}$ de chaque côté</small></div>}
      <table aria-label="Ordres en attente"><thead><tr><th scope="col">{doc.aligned ? "Distance $" : "Prix $"}</th><th scope="col">En attente</th><th scope="col">Cumul</th><th scope="col">Exéc. 60 s</th></tr></thead>
        <Side doc={doc} rows={doc.asks.slice(0, count)} sell />
        <tbody><tr className="mk-dom-gap"><th scope="row">Écart</th><td colSpan={3}>{spread === null ? "non lu" : `${num(spread, 2)} pb${doc.aligned ? ", médiane" : ""}`}</td></tr></tbody>
        <Side doc={doc} rows={doc.bids.slice(0, count)} sell={false} /></table></>}
  </section>;
};

const Tape: React.FC<{ doc: DomDoc; count: number; size: DomSize; setSize: (value: string) => void }> = ({ doc, count, size, setSize }) =>
  <section className="mk-dom mk-invert" aria-label="Transactions">
    <header><h3>Transactions</h3><small>{num(doc.measures.orders_per_s, 1)} par seconde</small></header>
    <Segments label="Taille minimale" value={size} options={[["all", "Tout"], ["big", `≥ ${usd(doc.cuts.big)}${NBSP}$`], ["huge", `≥ ${usd(doc.cuts.huge)}${NBSP}$`]]} onChange={setSize} />
    {doc.orders.length ? <table aria-label="Dernières transactions"><thead><tr><th scope="col">Heure UTC</th><th scope="col">Exchange</th><th scope="col">Prix $</th><th scope="col">Montant $</th></tr></thead>
      <tbody>{doc.orders.slice(0, count).map(row => <tr key={`${row.at}${row.venue}${row.buy}`} data-big={row.usdt >= doc.cuts.huge && doc.cuts.huge > 0 || undefined}><th scope="row">{clock(row.at)}</th><td>{VENUE_LABEL[row.venue]}</td>
        <td>{px(row.price)}</td><td><span className="mk-change" data-dir={row.buy ? "up" : "down"}>{row.buy ? "+" : "\u2212"}{usd(row.usdt)}</span></td></tr>)}</tbody></table>
      : <p className="mk-state">Aucune transaction de cette taille sur {num(doc.window_ms / 60_000, 0)} minutes.</p>}
  </section>;

const Facts: React.FC<{ doc: DomDoc }> = ({ doc }) => {
  const { measures: m } = doc, delta = m.bought_60s - m.sold_60s, total = m.bought_60s + m.sold_60s;
  const row = ({ rank: _, ...rest }: DomRow) => rest;
  const facts: [string, React.ReactNode, string][] = [
    ["Pression au meilleur prix", m.pressure_10s === null ? "non lue" : <><Amount value={m.pressure_10s} />{NBSP}$</>, "sur 10 s"],
    ["Prix pondéré", m.micro_bp === null ? "non lu" : <b className="mk-change" data-dir={toneOf(Math.abs(m.micro_bp) < 0.005 ? 0 : m.micro_bp)}>{signed(m.micro_bp, 2)} pb</b>, "écart au milieu"],
    ["Écart achat-vente", m.spread_bp === null ? "non lu" : `${num(m.spread_bp, 2)} pb`, doc.aligned ? "médiane des exchanges" : "sur cet exchange"],
    ["Delta", <><Amount value={delta} />{NBSP}$</>, total ? `sur 60 s, ${num(100 * m.bought_60s / total, 0)} % d’achats` : "sur 60 s, aucune transaction"]];
  return <Block title="Ce que lit un agent" note="Des faits et leur fraîcheur. Aucun signal d’achat ou de vente.">
    <dl className="mk-dom-facts">{facts.map(([name, value, note]) => <div key={name}><dt>{name}</dt><dd>{value}<small>{note}</small></dd></div>)}</dl>
    <Table label="Âge des carnets" head={["Exchange", "Âge du carnet", "Milieu $"]} rows={doc.venues.map(item => [VENUE_LABEL[item.venue], item.book_ms === null ? "non lu" : lasted(Math.max(0, item.book_ms)), px(item.middle)])} />
    <details><summary>Voir les données brutes</summary><pre>{JSON.stringify({ schema: "market-tape-dom/1", mode: "OBSERVATION_ONLY", symbol: doc.symbol, source: doc.source, aligned_on_middle: doc.aligned, at_ms: doc.at_ms, price_step: doc.price_step,
      missing: doc.missing, trades_partial: doc.trades_partial, balance: doc.balance, measures: m, asks: doc.asks.slice(0, 5).map(row), bids: doc.bids.slice(0, 5).map(row) }, null, 1)}</pre></details></Block>;
};

export const DomTape: React.FC<{ symbol: string; source: Source }> = ({ symbol, source }) => {
  const [view, setView] = useSetting("dom.vue", "both"), [group, setGroup] = useSetting("dom.pas", "1"), [size, setSize] = useSetting<DomSize>("dom.taille", "all");
  const { ref, width } = useWidth(), wide = width >= WIDE;
  const state = useSteady(useTape("dom", { symbol, source, step: group, size }), `${symbol}|${source}`);
  return <section ref={ref} className="mk-dom-block" data-testid="dom-tape" aria-label="DOM + Tape"><Segments label="Vue" value={view} options={VIEWS} onChange={setView} />
    <Ready state={state}>{doc => <>
      <div className="mk-dom-columns" data-wide={wide && view === "both" || undefined}>
        {view !== "tape" && <Ladder doc={doc} count={view === "dom" ? 14 : wide ? 12 : 8} group={group} setGroup={setGroup} />}
        {view !== "dom" && <Tape doc={doc} count={view === "tape" ? 40 : wide ? 26 : 12} size={size} setSize={value => setSize(value as DomSize)} />}</div>
      {doc.missing.length > 0 && <p className="mk-gap" role="note">Pas de carnet actuel : {names(doc.missing)}.</p>}
      {doc.trades_partial.length > 0 && <p className="mk-gap" role="note">Transactions incomplètes depuis une minute : {names(doc.trades_partial)}. Les montants exécutés sont des minimums.</p>}
      <div className="mk-panels">
        <Block title="Murs disparus" note={doc.aligned ? "Choisis un seul exchange pour suivre ses murs." : `Sur les ${num(doc.window_ms / 60_000, 0)} dernières minutes. « Exécuté » ou « retiré » est une estimation, faite sur un relevé par seconde.`}>
          {!doc.aligned && <Table label="Murs disparus" head={["Prix $", "Taille $", "Sort", "Durée"]} empty="Aucun mur disparu." rows={doc.walls_gone.map(wall => [<b className="mk-change" data-dir={wall.side === "buy" ? "up" : "down"}>{px(wall.price, doc.price_step)}</b>, usd(wall.usdt),
            wall.fate === "mixed" ? `mêlé, ${num(wall.executed_pct, 0)} % exécuté` : FATE[wall.fate], `${least(wall.least)}${lasted(wall.lasted_ms)}`])} />}</Block>
        <Facts doc={doc} /></div>
      <details className="mk-tools"><summary>Comment lire</summary><ul className="mk-rules">
        <li><b>Tous les exchanges</b> : les ordres sont rangés selon leur distance au milieu de chaque carnet. KuCoin peut coter plus haut que les autres, et additionner les prix bruts mélangerait achats et ventes.</li>
        <li><b>Mur</b> : une ligne au moins {doc.wall_times} fois plus grosse que la ligne médiane de son côté. Aucun montant fixe.</li>
        <li><b>« non lu »</b> : aucun relevé aussi loin du prix. Ce n’est pas zéro. « ≥ » marque un minimum.</li>
        <li><b>Transactions</b> : les exécutions du même exchange, à la même milliseconde et dans le même sens, forment une ligne.</li></ul></details></>}</Ready></section>;
};
