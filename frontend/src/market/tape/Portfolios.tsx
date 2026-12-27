import React, { useState } from "react";
import { Choice } from "../Choice";
import { nativeDecimal } from "../format";
import { useTape } from "./client";
import type { Fill, PortfolioDoc, PortfolioPosition, TraderAlert, TraderRow, TradersDoc } from "./contract";
import { away, Badge, closeness, Drawer, RiskGauge, SignalBadge, signalOf } from "./Signals";
import { Amount, Block, NBSP, num, px, Ready, stamp, Table, usd, useSetting } from "./ui";

export const PORTFOLIO_PARAM = "portefeuille";
export const short = (address: string) => `${address.slice(0, 6)}…${address.slice(-4)}`;
export const amountOf = (value: number) => nativeDecimal(String(Number(Math.abs(value).toPrecision(5))));
export const lever = (value: number | null) => value === null ? "—" : `×${num(value, value < 10 ? 1 : 0)}`;
export const Side: React.FC<{ side: TraderRow["side"] }> = ({ side }) => side === null ? <span>Fermée</span> : <Badge tone={side === "long" ? "up" : "down"}>{side === "long" ? "Long" : "Short"}</Badge>;
const plural = (count: number, word: string) => `${count} ${word}${count > 1 ? "s" : ""}`;
const DAY = 86_400_000;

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
const Chips: React.FC<{ rows: PortfolioPosition[] }> = ({ rows }) => <ul className="mk-holdings">{rows.slice(0, 4).map(row => <li key={row.coin} data-side={row.side}>{row.coin} <b>{row.side}</b> {num(row.share_pct ?? 0, 0)}{NBSP}%</li>)}{rows.length > 4 && <li>+{rows.length - 4}</li>}</ul>;

const nearest = (doc: PortfolioDoc) => signalOf(doc.signals, "liquidation");
/** Camp, marge et liquidation, dans cet ordre, en trois badges. */
const Badges: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => <div className="mk-badges">{doc.signals.filter(row => row.key === "bias" || row.state !== "none").map(row => <SignalBadge key={row.key} signal={row} />)}</div>;
/** Chemin parcouru vers la liquidation : par la marge du compte, et par la position la plus proche. */
const Danger: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const margin = signalOf(doc.signals, "margin"), near = nearest(doc);
  return <div className="mk-meters">{margin && margin.value !== null && <div><p><span>Marge consommée</span><b>{num(margin.value, 0)}{NBSP}%</b></p><RiskGauge pct={margin.value} tone={margin.tone} label={`${num(margin.value, 0)} % du chemin vers la liquidation du compte`} /></div>}
    {near && near.value !== null && <div><p><span>Liquidation {near.coin}</span><b>{away(near.value)}</b></p><RiskGauge pct={closeness(near.value)} tone={near.tone} label={`Liquidation ${near.coin} ${away(near.value)}`} /></div>}</div>; };

const Card: React.FC<{ address: string; symbol: string; followed: Followed; open: (address: string) => void }> = ({ address, symbol, followed, open }) => {
  const state = useTape("portfolio", { symbol, address }), doc = state.kind === "ready" ? state.doc : null, recent = doc?.alerts.filter(row => row[0] > doc.served_ms - DAY).slice(0, 2) ?? [];
  return <article className="mk-wallet" aria-label={followed.nameOf(address)}><header><button type="button" onClick={() => open(address)}><b>{followed.nameOf(address)}</b>{followed.named(address) && <small>{short(address)}</small>}</button><Star address={address} followed={followed} /></header>
    {!doc ? <p className="mk-note">{state.kind === "unavailable" ? state.detail : "Lecture…"}</p> : <><Badges doc={doc} />
      <div className="mk-wallet-sum"><div><strong>{doc.equity === null ? "—" : `${usd(doc.equity)}${NBSP}$`}</strong><small>En cours <Amount value={doc.camps.long.pnl + doc.camps.short.pnl} unit={`${NBSP}$`} /></small></div><Spark curve={doc.curve} /></div>
      <Danger doc={doc} />
      <Chips rows={doc.positions} />{recent.length > 0 && <Alerts rows={recent} now={doc.served_ms} />}</>}</article>;
};

export const FollowedBlock: React.FC<{ symbol: string; followed: Followed; open: (address: string) => void }> = ({ symbol, followed, open }) =>
  <Block title="Portefeuilles suivis">
    {followed.watched.length ? <div className="mk-wallets">{followed.watched.map(address => <Card key={address} {...{ address, symbol, followed, open }} />)}</div>
      : <p className="mk-note">Touche ☆ à côté d’une adresse pour la suivre ici.</p>}</Block>;

export const FragileBlock: React.FC<{ doc: TradersDoc; followed: Followed; open: (address: string) => void }> = ({ doc, followed, open }) =>
  <Block title="Proches de la liquidation">
    {doc.fragile.length ? <ul className="mk-alerts">{doc.fragile.map(row => { const tone = Math.abs(row.distance_pct!) <= 2 ? "red" : "amber"; return <li key={row.address} data-tone={tone}><span><Side side={row.side} /> <button type="button" className="mk-link" onClick={() => open(row.address)}>{followed.nameOf(row.address)}</button></span><b>{away(row.distance_pct)}</b>
      <RiskGauge pct={closeness(row.distance_pct)} tone={tone} label={`Liquidation ${away(row.distance_pct)}`} /><small>{usd(row.usd)}{NBSP}$ liquidés à {px(row.liquidation)}{NBSP}$</small></li>; })}</ul>
      : <p className="mk-badges"><Badge tone="green">Aucune à moins de 5{NBSP}%</Badge></p>}</Block>;

const Facts: React.FC<{ rows: [string, React.ReactNode, React.ReactNode?][] }> = ({ rows }) => <dl className="mk-facts">{rows.map(([name, value, note]) => <div key={name}><dt>{name}</dt><dd>{value}{note && <small>{note}</small>}</dd></div>)}</dl>;
const dollars = (value: number | null | undefined) => value === null || value === undefined ? "—" : `${usd(value)}${NBSP}$`;

const Risk: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const { margin, health } = doc;
  return <Block title="Risque et marge"><Danger doc={doc} />
    <Facts rows={[["Marge libre", dollars(margin?.free)], ["Marge utilisée", dollars(margin?.used)], ["Levier réel", lever(doc.real_leverage)], ["Santé", health === null ? "—" : num(health, 2)]]} />
    <Drawer title="Lire ces chiffres"><p>Marge libre : retirable tout de suite. Marge utilisée : bloquée par les positions. Levier réel : toutes les positions divisées par la valeur du compte.</p>
      <p>Santé : valeur du compte divisée par la marge minimale exigée. À 1, la marge est consommée à 100 % et le compte est liquidé.{health === null && " Ce compte n’a pas de position croisée, la santé ne se calcule pas."}</p>
      <p>La jauge d’une position se remplit à partir de 20 % de distance. Alertes : liquidation à {doc.limits.distance_pct.map(value => num(value, 0)).join(", ")} %, santé à {doc.limits.health.map(value => num(value, 2)).join(" et ")}, gardées 7 jours.</p></Drawer></Block>; };

const Bars: React.FC<{ bars: [number, number][] }> = ({ bars }) => { const most = Math.max(1, ...bars.map(row => Math.abs(row[1]))), wide = 300 / bars.length;
  return <svg className="mk-daily" viewBox="0 0 300 70" preserveAspectRatio="none" role="img" aria-label="PnL réalisé par jour"><path d="M0 35H300" stroke="var(--mk-line)" />{bars.map(([at, value], i) => { const size = 33 * Math.abs(value) / most; return value ? <rect key={at} x={i * wide + wide * 0.12} width={wide * 0.76} y={value > 0 ? 35 - size : 35} height={Math.max(0.6, size)} fill={value > 0 ? "var(--mk-up)" : "var(--mk-down)"} /> : null; })}</svg>; };
const Result: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const { realized: done, record, camps } = doc, money = (value: number | null | undefined) => <Amount value={value ?? null} unit={`${NBSP}$`} />;
  return <Block title="Résultat"><Facts rows={[["PnL latent", money(camps.long.pnl + camps.short.pnl)], ["Réalisé aujourd’hui", money(done?.day)], ["Réalisé sur 7 jours", money(done?.week)], ["Réalisé sur 30 jours", money(done?.month)], ["Total sur 30 jours", money(record?.month)], ["Total depuis le début", money(record?.all)]]} />
    {done ? <><h4>PnL réalisé par jour</h4><Bars bars={done.bars} /><p className="mk-danger-ends"><small>{stamp(done.bars[0][0], doc.served_ms + 2 * DAY).slice(0, 5)}</small><small>aujourd’hui</small></p>
      <Drawer title="Lire ces chiffres"><p>PnL latent : positions encore ouvertes. Réalisé : avant frais, en jours UTC. Total : réalisé et latent réunis.</p><p>{done.from_ms ? `Ses exécutions sont lues depuis le ${stamp(done.from_ms, 0)} UTC : « — » veut dire que la durée n’est pas couverte.` : "Tout l’historique public est lu."} Dernière lecture à {stamp(done.at, doc.served_ms)} UTC.</p></Drawer></>
      : <p className="mk-note">Ses exécutions n’ont pas encore été lues. Elles arrivent une adresse à la fois.</p>}</Block>; };

const Positions: React.FC<{ doc: PortfolioDoc }> = ({ doc }) => { const [all, setAll] = useState(false), FEW = 6, count = doc.positions.length;
  return <Block title="Positions sur toutes les cryptos" note={doc.positions.length ? `${plural(doc.camps.long.count, "long")} (${dollars(doc.camps.long.usd)}), ${plural(doc.camps.short.count, "short")} (${dollars(doc.camps.short.usd)}).` : undefined}>
  {!doc.positions.length && <p className="mk-state">Aucune position ouverte.</p>}
  <ul className="mk-positions">{doc.positions.slice(0, all ? count : FEW).map(row => { const tone = row.distance_pct === null ? null : Math.abs(row.distance_pct) <= doc.limits.distance_pct[2] ? "red" : Math.abs(row.distance_pct) <= doc.limits.distance_pct[1] ? "amber" : "green";
    return <li key={row.coin} aria-label={`Position ${row.coin}`}><p><span><b>{row.coin}</b> <Side side={row.side} /></span><b>{usd(row.usd)}{NBSP}$</b></p>
    <p><Amount value={row.pnl} unit={`${NBSP}$`} /><small>{row.liquidation === null ? "Liquidation : aucune" : <>Liquidation {away(row.distance_pct)}</>}</small></p><RiskGauge pct={closeness(row.distance_pct)} tone={tone} label={`Liquidation ${row.coin} ${away(row.distance_pct)}`} />
    <Drawer title="Détail"><Facts rows={[["Entrée", px(row.entry)], ["Prix", px(row.price)], ["Liquidation", row.liquidation === null ? "aucune" : px(row.liquidation)], ["Levier réglé", `×${row.leverage} ${row.cross ? "croisé" : "isolé"}`]]} /></Drawer></li>; })}</ul>
  {count > FEW && <button type="button" className="mk-link" onClick={() => setAll(!all)}>{all ? `Voir les ${FEW} plus grosses` : `Voir les ${count} positions`}</button>}</Block>; };

const WAYS: Record<string, string> = { "Open Long": "Ouvre long", "Close Long": "Ferme long", "Open Short": "Ouvre short", "Close Short": "Ferme short", "Long > Short": "Passe short", "Short > Long": "Passe long" };
const Executions: React.FC<{ rows: Fill[]; now: number }> = ({ rows, now }) => { const [all, setAll] = useState(false), FEW = 8;
  return <Block title="Historique d’exécution"><Table label="Historique d’exécution" head={["UTC", "Action", "PnL $", "Taille", "Prix $"]} empty="Aucune exécution lue pour le moment."
    rows={rows.slice(0, all ? rows.length : FEW).map(([at, coin, way, size, price, pnl, , forced]) => [stamp(at, now), forced ? <b className="mk-change" data-dir="down">Liquidé {coin}</b> : `${WAYS[way] ?? way} ${coin}`, pnl ? <Amount value={pnl} /> : "—", amountOf(size), px(price)])} />
    {rows.length > FEW && <button type="button" className="mk-link" onClick={() => setAll(!all)}>{all ? "Voir moins" : `Voir les ${rows.length} dernières`}</button>}</Block>; };

const Name: React.FC<{ address: string; followed: Followed }> = ({ address, followed }) => <label className="mk-wallet-name">Nom, visible par toi seul<input key={address} maxLength={30} defaultValue={followed.named(address)} placeholder="Baleine BTC" onBlur={event => followed.rename(address, event.target.value)} /></label>;

export const Portfolio: React.FC<{ address: string; symbol: string; followed: Followed; open: (address: string | null) => void }> = ({ address, symbol, followed, open }) => {
  const state = useTape("portfolio", { symbol, address }), choices = [address, ...followed.watched.filter(item => item !== address)], on = followed.watched.includes(address);
  return <section className="mk-block fp-one-block" aria-label="Portefeuille">
    <nav className="mk-crumbs" aria-label="Fil d’Ariane"><button type="button" className="mk-link" onClick={() => open(null)}>Traders</button><span aria-hidden="true">›</span><b>Portefeuille</b>
      <Choice name="Portefeuille" value={address} options={choices.map(item => ({ value: item, label: followed.nameOf(item) }))} onChange={open} /></nav>
    <Ready state={state}>{doc => <>
      {doc.stale && <p className="mk-gap" role="status">La lecture d’Hyperliquid est arrêtée. Valeurs de {stamp(doc.read_ms, doc.served_ms)} UTC.</p>}
      <div className="mk-deriv-now"><small className="mk-address">{address}</small><h3>{dollars(doc.equity)} <small>{plural(doc.positions.length, "position")}, relu à {stamp(doc.read_ms, doc.served_ms)} UTC</small></h3><Badges doc={doc} /><Chips rows={doc.positions} />
        <button type="button" className="mk-cta" aria-pressed={on} onClick={() => followed.follow(address)}>{on ? "★ Ne plus suivre" : "☆ Suivre ce portefeuille"}</button>{on && <Name address={address} followed={followed} />}</div>
      <Risk doc={doc} /><Block title="Alertes">{doc.alerts.length ? <Alerts rows={doc.alerts.slice(0, 10)} now={doc.served_ms} /> : <p className="mk-badges"><Badge tone="green">Aucun seuil franchi</Badge><small>depuis {stamp(doc.since_ms, doc.served_ms)} UTC</small></p>}</Block>
      <Positions doc={doc} /><Result doc={doc} /><Executions rows={doc.fills} now={doc.served_ms} />
      <p className="mk-note mk-pad">Source : Hyperliquid, données publiques, contrats perpétuels. Ce compte peut avoir d’autres positions ailleurs. Il est relu toutes les 3 à 4 minutes, plus souvent s’il approche d’une liquidation.</p></>}</Ready></section>;
};
