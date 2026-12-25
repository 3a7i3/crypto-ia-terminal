import React from "react";
import { nativeDecimal, shortAmount, signedPct, utcTime } from "./format";
import { Measures } from "./Measures";
import { useMarketSources } from "./sources";

const TITLE = "Positions et financement";
const Absent: React.FC<{ reason: string }> = ({ reason }) =>
  <section className="mk-block" aria-label={TITLE}><h3>{TITLE}</h3><p className="mk-missing">Indisponible · {reason}</p></section>;

/** Positif : les acheteurs versent le financement aux vendeurs. Négatif : l'inverse. */
const payer = (pct: number) => pct > 0 ? "acheteurs payeurs" : pct < 0 ? "vendeurs payeurs" : "aucun versement";

export const PositionsBlock: React.FC<{ symbol: string }> = ({ symbol }) => {
  const state = useMarketSources().useMarketContext();
  if (state.kind === "loading") return <section className="mk-block" aria-label={TITLE}><h3>{TITLE}</h3><p className="mk-state" role="status">Lecture des relevés…</p></section>;
  if (state.kind === "unavailable") return <Absent reason={state.detail} />;
  const asset = state.doc.assets[symbol];
  if (!asset) return <Absent reason="relevé seulement pour les actifs classés présents sur MEXC" />;
  if (asset.observed_ms === null) return <Absent reason="MEXC n’a pas donné de relevé pour cet actif" />;
  const last = state.doc.history.last_ms;
  return <section className="mk-block" aria-label={TITLE}>
    <header><h3>Positions ouvertes · MEXC</h3>
      <b title={asset.held_usdt === null ? undefined : `${nativeDecimal(asset.held_usdt)}\u00a0USDT`}>{asset.held_usdt === null ? "Indisponible" : `${shortAmount(Number(asset.held_usdt))}\u00a0USDT`}</b></header>
    <Measures values={asset.held_changes} label="Variation du nombre de contrats ouverts" />
    <dl>
      <div><dt>Financement</dt><dd>{asset.funding_pct === null ? "Indisponible" : <><b>{signedPct(asset.funding_pct, 4)}</b> · {payer(asset.funding_pct)}</>}</dd></div>
      <div><dt>Écart à l’indice</dt><dd>{asset.gap_pct === null ? "Indisponible" : <b>{signedPct(asset.gap_pct)}</b>}</dd></div>
    </dl>
    <p className="mk-source" data-warn={state.late || undefined}>{state.late ? "En retard · lu" : "Lu"} à {utcTime(asset.observed_ms)} UTC{last !== null && ` · variations au relevé de ${utcTime(last)}`}</p>
  </section>;
};
