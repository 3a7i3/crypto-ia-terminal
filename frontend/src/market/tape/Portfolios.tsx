import React, { useEffect, useRef, useState } from "react";
import { baseOf } from "../format";
import { useSteady, useTape } from "./client";
import type { Fill, PortfolioDoc, PortfolioPosition, TraderAlert, TraderEvent, TraderRow, WaitingCoin } from "./contract";
import { LevelChart } from "./LevelChart";
import { away, Badge, closeness, RiskGauge, SignalBadge, signalOf } from "./Signals";
import { Amount, Block, NBSP, num, px, Ready, stamp, Table, usd, useSetting } from "./ui";

export const PORTFOLIO_PARAM = "portefeuille";
export const short = (address: string) => `${address.slice(0, 6)}…${address.slice(-4)}`;
export const lever = (value: number | null) => value === null ? "—" : `×${num(value, value < 10 ? 1 : 0)}`;
export const Side: React.FC<{ side: TraderRow["side"] }> = ({ side }) => side === null ? <span>Fermée</span> : <Badge tone={side === "long" ? "up" : "down"}>{side === "long" ? "Long" : "Short"}</Badge>;
const plural = (count: number, word: string) => `${count} ${word}${count > 1 ? "s" : ""}`;
const DAY = 86_400_000;
const EVENTS: Record<TraderEvent, string> = { open: "Ouvre", increase: "Augmente", reduce: "Réduit", flip: "Inverse", close: "Ferme" };

/** Adresses suivies et noms choisis : gardés dans ce navigateur, jamais envoyés en liste au serveur. */
export function useFollowed() {
  const [watched, setWatched] = useSetting<string[]>("suivis", []), [names, setNames] = useSetting<Record<string, string>>("suivis.noms", {});
  return { watched, nameOf: (address: string) => names[address] || short(address), named: (address: string) => names[address] ?? "", rename: (address: string, name: string) => setNames({ ...names, [address]: name.trim().slice(0, 30) }),
    follow: (address: string) => setWatched(watched.includes(address) ? watched.filter(item => item !== address) : [...watched, address]) };
}
export type Followed = ReturnType<typeof useFollowed>;

export const Star: React.FC<{ address: string; followed: Followed }> = ({ address, followed }) => { const on = followed.watched.includes(address);
  return <button type="button" className="mk-follow" aria-pressed={on} aria-label={`Suivre ${short(address)}`} onClick={() => followed.follow(address)}>{on ? "★" : "☆"}</button>; };

const alertText = ([, kind, coin, limit, value, amount]: TraderAlert): string => {
  const size = amount === null ? "" : `, ${usd(amount)}${NBSP}$`;
  if (kind === "liquidation") return `${coin} à moins de ${num(limit!, 0)}${NBSP}% de sa liquidation (${num(value!, 1)}${NBSP}%${size})`;
  if (kind === "margin") return `Marge sous le seuil : santé du compte à ${num(value!, 2)}, liquidation à 1`;
  return `${kind === "open" ? "Ouvre" : kind === "close" ? "Ferme" : "Inverse"} une position ${coin}${size}`;
};
const toneOf = ([, kind, , limit]: TraderAlert) => kind === "liquidation" ? limit! <= 2 ? "red" : "amber" : kind === "margin" ? limit! <= 1.25 ? "red" : "amber" : undefined;
const Alerts: React.FC<{ rows: TraderAlert[]; now: number }> = ({ rows, now }) => <ul className="mk-alerts" aria-live="polite">{rows.map(row => <li key={`${row[0]}${row[1]}${row[2]}`} data-tone={toneOf(row)}><span>{alertText(row)}</span><small>{stamp(row[0], now)} UTC</small></li>)}</ul>;

/** Courbe du résultat des 30 derniers jours. */
const Spark: React.FC<{ curve: [number, number][] }> = ({ curve }) => {
  if (curve.length < 2) return null;
  const values = curve.map(row => row[1]), low = Math.min(...values), high = Math.max(...values), from = curve[0][0], span = curve[curve.length - 1][0] - from || 1;
  return <svg className="mk-spark" viewBox="0 0 120 40" role="img" aria-label="Résultat des 30 derniers jours"><path d={curve.map(([at, value], i) => `${i ? "L" : "M"}${(2 + 116 * (at - from) / span).toFixed(1)} ${(37 - 34 * (value - low) / (high - low || 1)).toFixed(1)}`).join("")} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" /></svg>;
};
const Holdings: React.FC<{ rows: PortfolioPosition[] }> = ({ rows }) => <ul className="mk-holdings">{rows.slice(0, 4).map(row => <li key={row.coin} data-side={row.side}>{row.coin} <b>{row.side}</b> {num(row.share_pct ?? 0, 0)}{NBSP}%</li>)}{rows.length > 4 && <li>+{rows.length - 4}</li>}</ul>;

const KIND = { limit: "Ordre", stop: "Stop", take: "Objectif" };
/** Ordres en attente d’une crypto : total de chaque côté, puis les seuils de sortie. */
const Waiting: React.FC<{ row: WaitingCoin }> = ({ row }) => <small>En attente :{row.buy > 0 && <> achats <b className="mk-change" data-dir="up">{usd(row.buy)}{NBSP}$</b></>}{row.sell > 0 && <> ventes <b className="mk-change" data-dir="down">{usd(row.sell)}{NBSP}$</b></>}
  {row.rows.filter(item => item[0] !== "limit").slice(0, 2).map(([kind, , price], i) => <React.Fragment key={i}> {KIND[kind]} à <b>{px(price)}</b></React.Fragment>)}</small>;
/** Une position sur une ligne : sens, taille, résultat, dernier mouvement et liquidation. Commune à la liste et à la fiche. */
export const PositionLine: React.FC<{ label: string; name: React.ReactNode; lead?: React.ReactNode; row: TraderRow | PortfolioPosition; now?: number; current?: boolean; waiting?: WaitingCoin; /** Sans la liquidation, sauf si elle est proche. */ brief?: boolean }> = ({ label, name, lead, row, now, current, waiting, brief }) =>
  <li aria-label={label} aria-current={current || undefined}>{lead}<div className="mk-line-name">{name}<Side side={row.side} /></div>
    <div className="mk-line-size"><b>{usd(row.usd)}{NBSP}$</b><Amount value={row.pnl} unit={`${NBSP}$`} /></div>
    {now !== undefined && <div className="mk-line-move"><small>{row.event ? <>{EVENTS[row.event[0]]}{row.event[2] !== null && <> <Amount value={row.event[2]} unit={`${NBSP}$`} /></>} · {stamp(row.event[1], now)}</> : ""}</small><small>Entrée {px(row.entry)}</small></div>}
    {waiting && <div className="mk-line-wait"><Waiting row={waiting} /></div>}
    {(!brief || row.tone === "amber" || row.tone === "red") && <div className="mk-line-risk" data-tone={row.tone ?? undefined}><small><span>Liquidation{now !== undefined && row.liquidation !== null && ` ${px(row.liquidation)}`}</span><b>{away(row.distance_pct)}</b></small>{row.distance_pct !== null && <RiskGauge pct={closeness(row.distance_pct)} tone={row.tone} label={`Liquidation ${away(row.distance_pct)}`} />}</div>}</li>;

/** Chemin parcouru vers la liquidation : par la marge du compte, puis par la position la plus proche. */
const Danger: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const margin = signalOf(doc.signals, "margin"), near = signalOf(doc.signals, "liquidation");
  return <div className="mk-meters">{margin && margin.value !== null && <div><p><span>Marge consommée</span><b>{num(margin.value, 0)}{NBSP}%</b></p><RiskGauge pct={margin.value} tone={margin.tone} label={`${num(margin.value, 0)} % du chemin vers la liquidation du compte`} /></div>}
    {near && near.value !== null && <div><p><span>Liquidation la plus proche, {near.coin}</span><b>{away(near.value)}</b></p><RiskGauge pct={closeness(near.value)} tone={near.tone} label={`Liquidation ${near.coin} ${away(near.value)}`} /></div>}</div>; };
const Bias: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const bias = signalOf(doc.signals, "bias"); return bias ? <SignalBadge signal={bias} /> : null; };
const dollars = (value: number | null | undefined) => value === null || value === undefined ? "—" : `${usd(value)}${NBSP}$`;

export const FollowedCard: React.FC<{ address: string; symbol: string; followed: Followed; open: (address: string) => void }> = ({ address, symbol, followed, open }) => {
  const state = useTape("portfolio", { symbol, address }), doc = state.kind === "ready" ? state.doc : null, recent = doc?.alerts.filter(row => row[0] > doc.served_ms - DAY).slice(0, 1) ?? [];
  return <article className="mk-wallet" aria-label={followed.nameOf(address)}><header><button type="button" onClick={() => open(address)}><b>{followed.nameOf(address)}</b></button>{doc && <Bias doc={doc} />}<Star address={address} followed={followed} /></header>
    {!doc ? <p className="mk-note">{state.kind === "unavailable" ? state.detail : "Lecture…"}</p> : <>
      <div className="mk-wallet-sum"><div><strong>{dollars(doc.equity)}</strong><small>En cours <Amount value={doc.camps.long.pnl + doc.camps.short.pnl} unit={`${NBSP}$`} /></small></div><Spark curve={doc.curve} /></div>
      <Holdings rows={doc.positions} /><Danger doc={doc} />{recent.length > 0 && <Alerts rows={recent} now={doc.served_ms} />}</>}</article>;
};

const WAYS: Record<string, string> = { "Open Long": "Ouvre long", "Close Long": "Ferme long", "Open Short": "Ouvre short", "Close Short": "Ferme short", "Long > Short": "Passe short", "Short > Long": "Passe long" };
const money = (value: number | null | undefined) => <Amount value={value ?? null} unit={`${NBSP}$`} />;
const Head: React.FC<{ doc: PortfolioDoc; followed: Followed; open: (address: string | null) => void }> = ({ doc, followed, open }) => { const { address } = doc, on = followed.watched.includes(address);
  const facts: [string, React.ReactNode][] = [["Longs", <b className="mk-change" data-dir="up">{dollars(doc.camps.long.usd)}</b>], ["Shorts", <b className="mk-change" data-dir="down">{dollars(doc.camps.short.usd)}</b>], ["Marge libre", dollars(doc.margin?.free)], ["Levier réel", lever(doc.real_leverage)], ["PnL latent", money(doc.camps.long.pnl + doc.camps.short.pnl)], ["Réalisé 30 jours", money(doc.realized?.month)]];
  return <Block title="Portefeuille"><button type="button" className="mk-link" onClick={() => open(null)}>‹ Traders</button>
    {doc.stale && <p className="mk-gap" role="status">La lecture d’Hyperliquid est arrêtée. Valeurs de {stamp(doc.read_ms, doc.served_ms)} UTC.</p>}
    <div className="mk-wallet-head"><Star address={address} followed={followed} />{on ? <input key={address} maxLength={30} aria-label="Nom, visible par toi seul" defaultValue={followed.named(address)} placeholder={short(address)} onBlur={event => followed.rename(address, event.target.value)} /> : <b>{short(address)}</b>}<Bias doc={doc} /></div>
    <div className="mk-wallet-sum"><div><strong>{dollars(doc.equity)}</strong><small>{plural(doc.positions.length, "position")} crypto{!!doc.third?.length && `, ${doc.third.length} sur XYZ`}, relu à {stamp(doc.read_ms, doc.served_ms)} UTC</small></div><Spark curve={doc.curve} /></div>
    <Danger doc={doc} /><dl className="mk-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    {doc.alerts.length > 0 && <Alerts rows={doc.alerts.slice(0, 3)} now={doc.served_ms} />}</Block>; };

const Executions: React.FC<{ rows: Fill[]; now: number }> = ({ rows, now }) => <Block title="Dernières exécutions"><Table label="Dernières exécutions" head={["UTC", "Action", "PnL $", "Prix $"]} empty="Aucune exécution lue pour le moment."
  rows={rows.slice(0, 6).map(([at, coin, way, , price, pnl, , forced]) => [stamp(at, now), forced ? <b className="mk-change" data-dir="down">Liquidé {coin}</b> : `${WAYS[way] ?? way} ${coin}`, pnl ? <Amount value={pnl} /> : "—", px(price)])} /></Block>;

/** Une longue liste montre d’abord les plus grosses lignes. */
function Few<T>({ rows, first, label, children }: { rows: T[]; first: number; label: string; children: (row: T) => React.ReactNode }) {
  const [all, setAll] = useState(false);
  return <><ul className="mk-lines mk-lines-full" aria-label={label}>{(all ? rows : rows.slice(0, first)).map(children)}</ul>
    {rows.length > first && <button type="button" className="mk-link" onClick={() => setAll(!all)}>{all ? `Voir les ${first} plus grosses` : `Voir les ${rows.length}`}</button>}</>;
}
const nameOfCoin = (coin: string) => coin.split(":").pop()!;
export const Portfolio: React.FC<{ address: string; symbol: string; followed: Followed; open: (address: string | null) => void }> = ({ address, symbol, followed, open }) => {
  // Sans choix, le graphique montre la crypto d’où l’on vient si ce compte en a, sinon sa plus grosse position.
  const [picked, pick] = useState<string | null>(null), asset = baseOf(symbol), [coin, setCoin] = useState(asset), top = useRef<HTMLDivElement>(null);
  const state = useSteady(useTape("portfolio", { symbol, address, coin }), address), doc = state.kind === "ready" ? state.doc : null;
  const every = doc ? [...doc.positions, ...(doc.third ?? [])] : [], row = every.find(item => item.coin === picked) ?? every.find(item => item.coin === asset) ?? every[0] ?? null, wanted = row?.coin;
  useEffect(() => { if (wanted) setCoin(wanted); }, [wanted]);
  const show = (next: string) => { pick(next); top.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); };
  const line = (item: PortfolioPosition) => <button type="button" className="mk-link" onClick={() => show(item.coin)}>{nameOfCoin(item.coin)}</button>;
  return <Ready state={state}>{doc => { const waitingOf = (name: string) => doc.waiting?.coins.find(item => item.coin === name), others = doc.waiting?.coins.filter(item => !every.some(held => held.coin === item.coin)) ?? [];
    return <><Head {...{ doc, followed, open }} />
      {row && <div ref={top} className="mk-anchor"><Block title={`${nameOfCoin(row.coin)} : ${row.side === "short" ? "short" : "long"} de ${usd(row.usd)}${NBSP}$`}>
        {doc.chart && doc.chart.coin === row.coin && doc.chart.bars.length ? <LevelChart key={row.coin} chart={doc.chart} row={row} now={doc.served_ms} /> : <p className="mk-state">{coin !== row.coin || doc.chart && doc.chart.coin !== row.coin ? "Lecture…" : "Les bougies de cet actif ne sont pas encore lues."}</p>}</Block></div>}
      <Block title={`Ses ${plural(doc.positions.length, "position")} : taille, mouvement, liquidation`}>{!doc.positions.length && <p className="mk-state">Aucune position ouverte.</p>}
        <Few rows={doc.positions} first={20} label="Positions">{item => <PositionLine key={item.coin} label={`Position ${item.coin}`} row={item} now={doc.served_ms} current={item === row} waiting={waitingOf(item.coin)} name={line(item)} />}</Few>
        <p className="mk-note">Touche le nom d’un actif pour voir son graphique. {doc.waiting ? `${plural(doc.waiting.count, "ordre")} en attente, lus à ${stamp(doc.waiting.at, doc.served_ms)} UTC.` : "Ses ordres en attente ne sont pas encore lus."}</p>
        {others.length > 0 && <><h4>Ordres sans position ouverte</h4><Few rows={others} first={5} label="Ordres sans position">{item => <li key={item.coin}><b>{nameOfCoin(item.coin)}</b><Waiting row={item} /></li>}</Few></>}
        {doc.third && doc.third.length > 0 && <><h4>Actions et matières premières, marché XYZ</h4><Few rows={doc.third} first={8} label="Positions XYZ">{item => <PositionLine key={item.coin} label={`Position XYZ ${nameOfCoin(item.coin)}`} row={item} brief current={item === row} waiting={waitingOf(item.coin)} name={line(item)} />}</Few></>}</Block>
      <Executions rows={doc.fills} now={doc.served_ms} /></>; }}</Ready>;
};
