import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { baseOf } from "../format";
import { DEFAULT_PAIR, PAIR_PARAM, TRADERS_PATH, validPair } from "../paths";
import { useSteady, useTape } from "./client";
import { TAPE_ASSETS, type TradersDoc } from "./contract";
import { FollowedCard, Portfolio, PORTFOLIO_PARAM, PositionLine, Star, useFollowed, type Followed } from "./Portfolios";
import { SignalBadge } from "./Signals";
import { TraderChart } from "./TraderChart";
import { Block, NBSP, num, Ready, ScopeBar, stamp, usd, useScope } from "./ui";

/** Les constats du serveur sur une ligne, chacun avec son chiffre. */
const Signals: React.FC<{ doc: TradersDoc }> = ({ doc }) => <div className="mk-badges" role="group" aria-label="Signaux">{doc.signals.map(row => <SignalBadge key={row.key} signal={row}>
  {row.key === "flow" ? row.net_usd != null && (row.state === "buy" || row.state === "sell") && ` ${usd(Math.abs(row.net_usd))}${NBSP}$ en ${row.hours} h` : row.key === "exposure" ? row.state !== "ok" && ` : ${usd(doc.near.long + doc.near.short)}${NBSP}$` : row.value !== null && ` ${num(Math.max(row.value, 100 - row.value), 0)}${NBSP}%`}</SignalBadge>)}</div>;

/** Lignes montrées avant d’ouvrir la liste. */
const FEW = 10;
const List: React.FC<{ doc: TradersDoc; followed: Followed; open: (address: string) => void }> = ({ doc, followed, open }) => {
  const [all, setAll] = useState(false), rows = doc.rows.filter(row => row.side !== null);
  return <Block title={`Portefeuilles sur ${baseOf(doc.symbol)}`}>
    {!rows.length && <p className="mk-state">Aucune position lue sur cette crypto.</p>}
    <ul className="mk-lines" aria-label="Liste des portefeuilles">{rows.slice(0, all ? rows.length : FEW).map(row => <PositionLine key={row.address} label={row.address} row={row} lead={<Star address={row.address} followed={followed} />} name={<button type="button" className="mk-link" onClick={() => open(row.address)}>{followed.nameOf(row.address)}</button>} />)}</ul>
    {rows.length > FEW && <button type="button" className="mk-link" onClick={() => setAll(!all)}>{all ? `Voir les ${FEW} plus gros` : `Voir les ${rows.length} portefeuilles`}</button>}</Block>;
};

export const Traders: React.FC = () => {
  const [params, setParams] = useSearchParams(), asked = params.get(PAIR_PARAM), symbol = validPair(asked) ? asked : DEFAULT_PAIR, scope = useScope(symbol, ["ensemble"]);
  const wallet = params.get(PORTFOLIO_PARAM), address = wallet && /^0x[0-9a-f]{40}$/.test(wallet) ? wallet : null, followed = useFollowed();
  const state = useSteady(useTape("traders", address ? null : { symbol, interval: scope.interval }), `${symbol}|${scope.interval}`), past = useTape("history", { symbol, source: "ALL", interval: scope.interval });
  // Une vraie étape de navigation : le bouton Retour ramène à la liste.
  const open = (next: string | null) => setParams(previous => { const query = new URLSearchParams(previous); if (next) query.set(PORTFOLIO_PARAM, next); else query.delete(PORTFOLIO_PARAM); return query; });
  const pick = (next: string) => setParams(previous => { const query = new URLSearchParams(previous); query.set(PAIR_PARAM, next); return query; }, { replace: true });
  useEffect(() => { if (address) window.scrollTo?.(0, 0); }, [address]);
  return <div data-testid="traders"><ScopeBar scope={scope} path={() => TRADERS_PATH} assets={TAPE_ASSETS} venues={false} pick={pick} />
    {address ? <Portfolio key={address} {...{ address, symbol, followed, open, pick, past }} /> : <>
      <Ready state={state}>{doc => <>
        <Block title={`Ce que font les gros portefeuilles sur ${baseOf(doc.symbol)}`}>
          {doc.stale && <p className="mk-gap" role="status">La lecture d’Hyperliquid est arrêtée. Dernière lecture : {stamp(doc.read_ms, doc.served_ms)} UTC.</p>}
          <Signals doc={doc} /><TraderChart key={`${doc.symbol}|${doc.interval}`} doc={doc} past={past} />
          <p className="mk-note">Portefeuilles publics d’Hyperliquid{doc.read_pct.long !== null && doc.read_pct.short !== null && `, soit ${num(doc.read_pct.long, 0)}${NBSP}% des longs et ${num(doc.read_pct.short, 0)}${NBSP}% des shorts de cet exchange`}.</p></Block>
        <List {...{ doc, followed, open }} /></>}</Ready>
      <Block title="Mes favoris">{followed.watched.length ? <div className="mk-wallets">{followed.watched.map(item => <FollowedCard key={item} {...{ address: item, symbol, followed, open }} />)}</div>
        : <p className="mk-note">Touche ☆ à côté d’un portefeuille pour le suivre ici.</p>}</Block></>}</div>;
};
