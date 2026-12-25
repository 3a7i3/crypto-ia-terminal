import React, { useState } from "react";
import { Link } from "react-router-dom";
import { AssetLogo } from "./AssetLogo";
import type { RankEntry } from "./contextClient";
import { baseOf, multiple, nativeDecimal, pairLabel, plural, utcTime } from "./format";
import { Icon } from "./icons";
import { Measures } from "./Measures";
import { microPath } from "./paths";
import { VENUE_LABEL } from "./radarContract";
import { useMarketSources } from "./sources";

const PAGE = 20;

const Entry: React.FC<{ entry: RankEntry }> = ({ entry }) =>
  <li className="mk-card mk-entry"><Link to={microPath(entry.symbol)}>
    <AssetLogo base={baseOf(entry.symbol)} />
    <span className="mk-entry-name"><b>{pairLabel(entry.symbol)}</b>
      <small>{utcTime(entry.window_end_ms)} UTC · n°&nbsp;{entry.rank}{entry.partial && " · classement partiel"}</small></span>
    <span className="mk-entry-price"><b>{nativeDecimal(entry.price)}</b><small>{VENUE_LABEL[entry.venue]} à {utcTime(entry.observed_ms)}</small></span>
    <span className="mk-multiple">{multiple(entry.multiple)}</span>
    <Measures values={entry.after} label="Variation du prix depuis l’entrée" tone />
  </Link></li>;

/** Entrées parmi les premiers du classement et prix relevé ensuite. Une observation : ni signal, ni résultat. */
export const RankHistory: React.FC = () => {
  const state = useMarketSources().useMarketContext();
  const [limit, setLimit] = useState(PAGE);
  const doc = state.kind === "ready" ? state.doc : null;
  const more = doc ? doc.entries.length - limit : 0;
  return <div className="mk-history" data-testid="rank-history">
    <section className="mk-panel" aria-labelledby="mk-history-title">
      <div><h2 id="mk-history-title">Entrées dans les {doc?.top ?? 10} premiers</h2><p>Dernières 24 h · prix relevé 15 min, 1 h, 4 h et 24 h après</p></div>
    </section>
    {state.kind === "loading" && <p className="mk-state" role="status">Lecture de l’historique…</p>}
    {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>Historique indisponible</strong><p>{state.detail}</p></div>}
    {doc && <>
      <p className="mk-source mk-history-source" data-warn={(state.kind === "ready" && state.late) || undefined}>
        {plural(doc.history.day_read, "quart d’heure relevé", "quarts d’heure relevés")} sur {doc.history.day_expected}
        {doc.history.last_ms !== null && ` · dernier ${utcTime(doc.history.last_ms)} UTC`}
        {doc.history.unverified > 0 && ` · ${plural(doc.history.unverified, "présence non vérifiable", "présences non vérifiables")}, faute du relevé précédent`}</p>
      {doc.entries.length
        ? <ul className="mk-cards" aria-label="Entrées dans le classement">{doc.entries.slice(0, limit).map(entry =>
          <Entry key={`${entry.symbol}-${entry.window_end_ms}`} entry={entry} />)}</ul>
        : <p className="mk-state" role="status">Aucune entrée relevée. Il faut deux quarts d’heure qui se suivent.</p>}
      {more > 0 && <button type="button" className="mk-more" onClick={() => setLimit(limit + PAGE)}>Afficher la suite ({more})</button>}
      <p className="mk-info"><Icon name="info" size={16} />Observation seulement : une hausse après l’entrée ne prouve pas un signal.</p>
    </>}
  </div>;
};
