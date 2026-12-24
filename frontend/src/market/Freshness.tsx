import React from "react";
import { plural, utcTime } from "./format";
import type { RadarState } from "./radarContract";

/** Au-delà de cet âge, un prix est ancien : daté sur sa carte, signalé en haut si c'est le plus récent. */
export const PRICE_FRESH_MS = 3 * 60_000;
type Ready = Extract<RadarState, { kind: "ready" }>;

/** Du plus grave au plus léger ; l'âge vient de l'heure du serveur, jamais de celle du téléphone. */
export function freshness({ doc, asOf, late, interrupted }: Ready): { label: string; detail: string; ok: boolean } {
  const read = doc.rows.reduce((last, row) => Math.max(last, row.price?.observed_ms ?? 0), 0);
  const detail = read ? `prix lus à ${utcTime(read)}` : "aucun prix lu";
  if (interrupted) return { label: "Lecture interrompue", detail: interrupted, ok: false };
  if (late) return { label: "Classement en retard", detail, ok: false };
  if (!read) return { label: "Prix indisponibles", detail, ok: false };
  if (asOf - read > PRICE_FRESH_MS) return { label: "Prix anciens", detail, ok: false };
  return { label: "À jour", detail, ok: true };
}

export const Freshness: React.FC<{ state: Ready }> = ({ state }) => {
  const { coverage, window } = state.doc, { label, detail, ok } = freshness(state);
  return <div className="mk-fresh">
    <p><b>{plural(coverage.ranked, "classé", "classés")}</b> · {plural(coverage.read, "analysé", "analysés")}</p>
    <p className="mk-fresh-state" role="status" data-ok={ok || undefined}>{label}</p>
    <p>{utcTime(window.start_ms)}–{utcTime(window.end_ms)} UTC</p>
    <p>{detail}</p>
  </div>;
};
