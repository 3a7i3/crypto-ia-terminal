import React from "react";
import btc from "./assets/btc.svg";
import doge from "./assets/doge.svg";
import eth from "./assets/eth.svg";
import sol from "./assets/sol.svg";
import sui from "./assets/sui.svg";

const LOGOS: Record<string, string> = { BTC: btc, DOGE: doge, ETH: eth, SOL: sol, SUI: sui };
/** Logo local, ou initiales sur disque neutre : jamais d'image tierce ni de logo approchant. */
export const AssetLogo: React.FC<{ base: string }> = ({ base }) => LOGOS[base]
  ? <img className="mk-logo" src={LOGOS[base]} alt="" />
  : <span className="mk-logo mk-logo-text" aria-hidden="true">{base.slice(0, 3)}</span>;
