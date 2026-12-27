/** EX-MKT-18, EX-MKT-23 · carnet et transactions côte à côte. Tout est calculé par le serveur ; l'écran met en forme. */
import React, { useEffect, useState } from "react";
import { VENUE_LABEL, type Venue } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { DomDoc, LiveDoc, OrdersDoc, Source } from "./contract";
import { clock, names, NBSP, px, Ready, usd, useWidth } from "./ui";

const SIDE = 5, STEP = 2;
/** `usdt` nul : non lu, pas zéro. */
interface Line { rank: number; price: string; usdt: number | null; least: boolean; wall: boolean }
interface Book { asks: Line[]; bids: Line[]; buy: number | null }
interface Trade { at: number; venue: Venue; price: number; usdt: number; buy: boolean }

/** Carnet lu en continu (BTC, ETH, SOL) : prix, ou distance au milieu quand les exchanges sont réunis. */
const continuous = (doc: DomDoc): Book => {
  const line = (row: DomDoc["asks"][number]): Line => ({ rank: row.rank, usdt: row.usdt, least: row.partial, wall: row.wall,
    price: doc.aligned ? (row.price > 0 ? "+" : "\u2212") + px(Math.abs(row.price), doc.price_step) : px(row.price, doc.price_step) });
  return { asks: doc.asks.slice(0, SIDE).map(line), bids: doc.bids.slice(0, SIDE).map(line), buy: doc.balance.buy_pct };
};
/** Autres cryptos : carnet relevé toutes les 15 secondes environ. */
export const sampled = (doc: OrdersDoc): Book => {
  if (doc.middle === null) return { asks: [], bids: [], buy: null };
  const held = new Map(doc.rows.map(row => [row[0], row])), middle = Math.floor(doc.middle / doc.price_step + 1e-9);
  const line = (rank: number, side: 1 | 2): Line => { const row = held.get(rank); return { rank, price: px(rank * doc.price_step, doc.price_step), usdt: row ? row[side] : null, least: !!row && row[3] > 0, wall: false }; };
  const ranks = Array.from({ length: SIDE }, (_, i) => i);
  return { asks: ranks.map(i => line(middle + i, 2)), bids: ranks.map(i => line(middle - i, 1)), buy: doc.bands.find(band => band.pct === 0.1)?.buy_pct ?? null };
};

const Ladder: React.FC<{ book: Book }> = ({ book }) => {
  const most = Math.max(1, ...[...book.asks, ...book.bids].map(row => row.usdt ?? 0));
  const side = (rows: Line[], name: "buy" | "sell") => <tbody data-side={name}>{rows.map(row => <tr key={row.rank} data-wall={row.wall || undefined}><th scope="row">{row.price}</th>
    <td>{row.usdt === null ? <small>non lu</small> : <><i style={{ width: `${100 * row.usdt / most}%` }} /><span>{row.least ? `≥${NBSP}` : ""}{usd(row.usdt)}</span></>}</td></tr>)}</tbody>;
  if (!book.asks.length) return <p className="mk-state">Aucun carnet récent.</p>;
  return <><table aria-label="Ordres en attente">{side([...book.asks].reverse(), "sell")}{side(book.bids, "buy")}</table>
    {book.buy !== null && <div className="mk-flow" role="img" aria-label={`Carnet : ${Math.round(book.buy)} % d’achats`}><span data-side="buy" style={{ width: `${book.buy}%` }}>{book.buy >= 20 && `${Math.round(book.buy)}${NBSP}%`}</span><span data-side="sell" style={{ width: `${100 - book.buy}%` }}>{book.buy <= 80 && `${100 - Math.round(book.buy)}${NBSP}%`}</span></div>}</>;
};
const Tape: React.FC<{ rows: Trade[]; wide: boolean }> = ({ rows, wide }) => rows.length ? <table aria-label="Dernières transactions"><tbody>{rows.slice(0, 2 * SIDE + 1).map((row, i) =>
  <tr key={`${row.at}|${row.venue}|${i}`}><th scope="row">{clock(row.at)}</th>{wide && <><td>{VENUE_LABEL[row.venue]}</td><td>{px(row.price)}</td></>}
    <td title={`${VENUE_LABEL[row.venue]} · ${px(row.price)} $`}><b data-way={row.buy ? "up" : "down"}>{row.buy ? "+" : "\u2212"}{usd(row.usdt)}</b></td></tr>)}</tbody></table> : <p className="mk-state">Aucune transaction récente.</p>;

const Pair: React.FC<{ book: React.ReactNode; tape: React.ReactNode }> = ({ book, tape }) => <div className="fp-pair">
  <section className="mk-dom mk-invert" aria-label="Carnet"><h3>Carnet</h3>{book}</section><section className="mk-dom mk-invert" aria-label="Transactions"><h3>Transactions</h3>{tape}</section></div>;
const Missing: React.FC<{ venues: Venue[] }> = ({ venues }) => venues.length ? <p className="fp-partial" role="note"><em>!</em> Carnet non lu : {names(venues)}</p> : null;

const tradesOf = (doc: LiveDoc): Trade[] => doc.recent.map(([at, venue, price, usdt, buy]) => ({ at, venue, price, usdt, buy: buy === 1 }));
const Sampled: React.FC<{ symbol: string; source: Source; wide: boolean }> = ({ symbol, source, wide }) => {
  const orders = useTape("orders", { symbol, source, step: STEP }), live = useTape("live", { symbol, source });
  return <><Pair book={<Ready state={orders}>{doc => <Ladder book={sampled(doc)} />}</Ready>} tape={<Ready state={live}>{doc => <Tape rows={tradesOf(doc)} wide={wide} />}</Ready>} />
    {orders.kind === "ready" && orders.doc.middle !== null && <Missing venues={orders.doc.missing} />}</>;
};

/** Carnet en continu quand le serveur le lit, sinon le relevé ordinaire : jamais un message à la place du carnet. */
const NO_STREAM = ["TAPE_DOM_NOT_READ", "TAPE_DOM_NOT_INSTALLED", "TAPE_DOM_EMPTY"];
export const DomTape: React.FC<{ symbol: string; source: Source }> = ({ symbol, source }) => {
  const { ref, width } = useWidth(), wide = width >= 700, [plain, setPlain] = useState(false);
  const state = useSteady(useTape("dom", plain ? null : { symbol, source, step: STEP, size: "all" }), `${symbol}|${source}`);
  const absent = state.kind === "unavailable" && NO_STREAM.includes(state.code);
  useEffect(() => { if (absent) setPlain(true); }, [absent]);
  return <div ref={ref} data-testid="dom-tape">{plain || absent ? <Sampled symbol={symbol} source={source} wide={wide} /> : <Ready state={state}>{doc => <>
    <Pair book={<Ladder book={continuous(doc)} />} tape={<Tape rows={doc.orders} wide={wide} />} /><Missing venues={doc.missing} />
    {doc.trades_partial.length > 0 && <p className="fp-partial" role="note"><em>!</em> {names(doc.trades_partial)} : transactions incomplètes</p>}</>}</Ready>}</div>;
};
