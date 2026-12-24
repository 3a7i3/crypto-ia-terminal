import React, { useState } from "react";
import { Link } from "react-router-dom";
import { pairLabel } from "./format";
import { Icon } from "./icons";
import { microPath } from "./paths";
import { reasonLabel, type RadarRow } from "./radarContract";
import { session } from "./session";

const OPEN_KEY = "cat.market.scanner.excluded-open";
const PAGE = 20;

/** Actifs lus mais non classés : repliés, avec leur motif publié. */
export const Excluded: React.FC<{ rows: RadarRow[] }> = ({ rows }) => {
  const [open, setOpen] = useState(() => session.get(OPEN_KEY) === "1");
  const [query, setQuery] = useState("");
  const [reason, setReason] = useState<string | null>(null);
  const [limit, setLimit] = useState(PAGE);
  const toggle = () => { setOpen(!open); session.set(OPEN_KEY, open ? "0" : "1"); };

  const counts = new Map<string, number>();
  for (const row of rows) counts.set(reasonLabel(row.reason), (counts.get(reasonLabel(row.reason)) ?? 0) + 1);
  // Un motif disparu à la lecture suivante ne filtre plus rien.
  const active = reason !== null && counts.has(reason) ? reason : null;
  const wanted = query.trim().toUpperCase();
  const found = rows.filter(row => (!active || reasonLabel(row.reason) === active) && pairLabel(row.symbol).toUpperCase().includes(wanted));
  const more = found.length - limit;

  return <section className="mk-excluded" aria-labelledby="mk-excluded-title">
    <h2><button type="button" id="mk-excluded-title" className="mk-excluded-head" aria-expanded={open} aria-controls="mk-excluded-body" onClick={toggle}>
      Hors classement ({rows.length})<Icon name="down" size={18} /></button></h2>
    {open && <div className="mk-excluded-body" id="mk-excluded-body">
      <input className="mk-search" type="search" aria-label="Rechercher un actif hors classement" placeholder="Rechercher un actif" autoComplete="off" spellCheck={false}
        value={query} onChange={event => { setQuery(event.target.value); setLimit(PAGE); }} />
      <div className="mk-reasons" role="group" aria-label="Motifs d’exclusion">{[...counts].sort((a, b) => b[1] - a[1]).map(([label, count]) =>
        <button key={label} type="button" aria-pressed={label === active} onClick={() => { setReason(label === active ? null : label); setLimit(PAGE); }}>{label}<b>{count}</b></button>)}</div>
      {found.length
        ? <ul className="mk-out" aria-label="Actifs hors classement">{found.slice(0, limit).map(row =>
          <li key={row.symbol}><Link to={microPath(row.symbol)}>{pairLabel(row.symbol)}<span>{reasonLabel(row.reason)}</span></Link></li>)}</ul>
        : <p className="mk-state" role="status">Aucun actif hors classement ne correspond.</p>}
      {more > 0 && <button type="button" className="mk-more" onClick={() => setLimit(limit + PAGE)}>Afficher la suite ({more})</button>}
    </div>}
  </section>;
};
