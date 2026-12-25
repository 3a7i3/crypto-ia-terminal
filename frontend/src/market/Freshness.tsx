import React from "react";
import { plural, utcTime } from "./format";
import { VENUE_LABEL, type RadarDoc, type RadarState, type Venue } from "./radarContract";

/** Au-delà de cet âge, un prix est ancien : daté sur sa carte et compté en haut. Seuil d'observation, pas d'exécution. */
export const PRICE_FRESH_MS = 3 * 60_000;
type Ready = Extract<RadarState, { kind: "ready" }>;
type Tone = "ok" | "warn" | "bad" | "none";

/** Exchanges dont une partie des contrats n'a pas été lue pour ce quart d'heure. */
export const incomplete = ({ venues }: RadarDoc): string[] => venues.filter(item => !item.listed || item.read < item.contracts)
  .map(item => item.read === 0 ? `${VENUE_LABEL[item.venue]} non lu` : item.read < item.contracts
    ? `${VENUE_LABEL[item.venue]} ${item.read} contrats sur ${item.contracts}` : `${VENUE_LABEL[item.venue]} sans liste à jour`);

/** Le classement : du plus grave au plus léger. */
export function rankingFreshness({ doc, late, interrupted }: Ready): { label: string; detail: string; tone: Tone } {
  const detail = `publié à ${utcTime(doc.generated_ms)}`;
  if (interrupted) return { label: "Lecture interrompue", detail: interrupted, tone: "bad" };
  if (late) return { label: "Classement en retard", detail, tone: "warn" };
  if (doc.coverage.read < doc.coverage.contracts || incomplete(doc).length) return { label: "Classement partiel", detail, tone: "warn" };
  return { label: "Classement complet", detail, tone: "ok" };
}

/** Les prix des seuls actifs classés (RADAR-02) : un prix récent hors classement ne rassure sur rien.
 *  L'âge vient de l'heure du serveur, jamais de celle du téléphone. */
export function priceFreshness({ doc, asOf }: Ready): { label: string; tone: Tone; recent: number; old: number; missing: number } {
  const ranked = doc.rows.filter(row => row.status === "RANKED");
  const missing = ranked.filter(row => row.price === null).length;
  const recent = ranked.filter(row => row.price !== null && asOf - row.price.observed_ms <= PRICE_FRESH_MS).length;
  const counts = { recent, old: ranked.length - missing - recent, missing };
  const behind = ranked.length - recent;
  if (!ranked.length) return { label: "Aucun actif classé", tone: "none", ...counts };
  if (!recent) return { label: "Aucun prix récent", tone: "bad", ...counts };
  if (behind) return { label: plural(behind, "prix ancien ou absent", "prix anciens ou absents"), tone: "warn", ...counts };
  return { label: "Prix à jour", tone: "ok", ...counts };
}

export const Freshness: React.FC<{ state: Ready; venue?: Venue | null }> = ({ state, venue }) => {
  const { coverage, window } = state.doc, ranking = rankingFreshness(state), prices = priceFreshness(state);
  const classed = state.doc.venues.find(item => item.venue === venue)?.ranked ?? coverage.ranked;
  const total = prices.recent + prices.old + prices.missing;
  return <div className="mk-fresh">
    <p><b>{plural(classed, "classé", "classés")}</b> · {plural(coverage.read, "lu", "lus")}</p>
    <p className="mk-fresh-state" role="status" data-tone={ranking.tone}>{ranking.label}</p>
    <p>{utcTime(window.start_ms)}–{utcTime(window.end_ms)} UTC</p>
    <p>{ranking.detail}</p>
    <p className="mk-fresh-state" role="status" data-tone={prices.tone}>{prices.label}</p>
    <p>{total > 0 && `${prices.recent}/${total} récents`}</p>
    {prices.old + prices.missing > 0 && <p className="mk-fresh-counts">{plural(prices.old, "ancien", "anciens")} (plus de 3 min) · {plural(prices.missing, "absent", "absents")}</p>}
  </div>;
};
