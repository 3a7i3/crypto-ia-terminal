import React from "react";
import { useMarketPublication, type MarketPublicationState } from "../lib/marketPublication";

const utcLabel = (value: string) => new Date(value).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC";

/**
 * DATA-05: says that the served market catalogue is a frozen historical
 * publication. It never changes the STALE classification, and it shows nothing
 * unless the declaration matches the very publication on screen.
 */
export const MarketPublicationNoticeCard: React.FC<{ state: MarketPublicationState; generatedAt: string }> = ({ state, generatedAt }) => {
  if (state.status !== "success" || state.snapshot.publication_class !== "HISTORICAL_FROZEN") return null;
  const d = state.snapshot.declaration;
  if (!d || d.data_generated_at_utc !== generatedAt) return null;
  return <div className="direction-warning" role="note" data-testid="market-historical-publication">
    <strong>Publication historique gelée ({d.reference})</strong> : observations jusqu’au {utcLabel(d.data_generated_at_utc)},
    publiées le {utcLabel(d.published_at_utc)}. Ce n’est pas le marché courant ; « périmé » reste exact pour un usage courant.
    <details><summary>Qualification</summary><p>{d.note}</p>
      <p>Empreinte servie : <code>{state.snapshot.artifact_sha256}</code> · ensemble {d.catalogue_id} du catalogue des données.</p></details>
  </div>;
};

export const MarketPublicationNotice: React.FC<{ generatedAt: string }> = ({ generatedAt }) =>
  <MarketPublicationNoticeCard state={useMarketPublication()} generatedAt={generatedAt} />;
