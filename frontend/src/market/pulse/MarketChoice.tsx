import React from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Choice } from "../Choice";
import { baseOf } from "../format";
import { carried, pulsePath, WEIGHTS_PARAM, INSTANT_PARAM } from "../paths";

/** Les huit actifs du panier, dans son ordre : ils viennent de la réponse du serveur quand elle est là. */
export const BASKET = ["BTC", "ETH", "SOL", "DOGE", "LINK", "XRP", "ADA", "AVAX"];
const GLOBAL = "";
/** Tout le marché, ou un seul actif. Le même choix dans les deux écrans : on revient au global d'un geste. */
export const MarketChoice: React.FC<{ symbol: string | null; basket?: string[]; others?: string[] }> = ({ symbol, basket = BASKET, others = [] }) => {
  const navigate = useNavigate(), { search } = useLocation(), query = new URLSearchParams(search);
  const symbols = [...new Set([...symbol ? [symbol] : [], ...basket.map(asset => `${asset}_USDT`), ...others])];
  return <Choice name="Marché" value={symbol ?? GLOBAL} className="mk-pair-choice" options={[{ value: GLOBAL, label: "Tout le marché", note: `${basket.length} actifs` }, ...symbols.map(pair => ({ value: pair, label: baseOf(pair) }))]}
    onChange={pair => navigate(pulsePath(pair || null) + carried(search, { [WEIGHTS_PARAM]: query.get(WEIGHTS_PARAM), [INSTANT_PARAM]: null }))} />;
};
