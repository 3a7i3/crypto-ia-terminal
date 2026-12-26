import React from "react";
import { nativeDecimal, plural, signedPct } from "./format";
import { VENUE_LABEL, type Observation, type RadarRow, type Venue } from "./radarContract";

export function observationText(o: Observation | null): string {
  if (!o) return "—";
  const buy = o.kind !== "price_range" && o.side === "buy";
  switch (o.kind) {
    case "large_trades": return plural(o.count, buy ? "gros achat" : "grosse vente", buy ? "gros achats" : "grosses ventes");
    case "aggressor_share": return `${nativeDecimal(String(o.pct))}\u00a0% ${buy ? "d’achats agressifs" : "de ventes agressives"}`;
    case "price_range": return `Amplitude ${signedPct(o.pct).replace("+", "")}`;
  }
}

/** Valeur publiée entière : la ligne repliée n'en montre que l'abrégé. */
export const Volume: React.FC<{ usdt: string }> = ({ usdt }) => <span className="mk-volume">Volume 15 min <b>{nativeDecimal(usdt)}{"\u00a0"}USDT</b></span>;

/** Ligne publiée pour un seul exchange : son rang, son multiple et son volume. Le prix reste celui de l'exchange de référence. */
export function onVenue(rows: RadarRow[], venue: Venue): RadarRow[] {
  return rows.flatMap(row => {
    const part = row.venues.find(item => item.venue === venue);
    return part && part.rank !== null
      ? [{ ...row, rank: part.rank, multiple: part.multiple, volume_usdt: part.volume_usdt, usual_usdt: part.usual_usdt, median_7d_usdt: part.median_7d_usdt }] : [];
  }).sort((a, b) => a.rank! - b.rank!);
}

const share = (pct: number) => pct > 0 && pct < 1 ? "moins de 1\u00a0%" : `${Math.round(pct)}\u00a0%`;
/** Où la crypto s'échange. Le prix et la courbe viennent d'un seul exchange, nommé quand ce n'est pas le premier. */
export const Where: React.FC<{ row: RadarRow; venue: Venue | null }> = ({ row, venue }) => {
  if (!row.lead || !row.venues.length) return null;
  const main = row.venues[0], lead = row.lead.venue, own = venue && row.venues.find(item => item.venue === venue);
  const place = own ? `${share(own.share_pct)} du volume des ${row.venues.length > 1 ? `${row.venues.length} exchanges` : "exchanges lus"}`
    : row.venues.length > 1 ? `Surtout ${VENUE_LABEL[main.venue]} ${share(main.share_pct)} · ${row.venues.length} exchanges` : `${VENUE_LABEL[main.venue]} seulement`;
  const detail = row.venues.map(item => `${VENUE_LABEL[item.venue]} ${share(item.share_pct)}`).join(", ");
  return <span className="mk-where" title={detail}>{place}{lead !== (venue ?? main.venue) && ` · prix ${VENUE_LABEL[lead]}`}</span>;
};
