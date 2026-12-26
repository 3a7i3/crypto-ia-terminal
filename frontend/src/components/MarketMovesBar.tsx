// Bande fixe en bas de l'app : les plus fortes variations de prix du dernier quart d'heure, tous exchanges lus par le
// Scanner Radar réunis (une ligne par crypto). Mêmes valeurs et même collecte que le Scanner : rien n'est recalculé.
// La bande ne défile que sur une lecture récente ; sinon elle s'arrête et dit pourquoi, sans aucune valeur.
import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { signedPct } from "../market/format";
import { incomplete } from "../market/Freshness";
import { SCANNER_PATH } from "../market/paths";
import { VENUE_LABEL, type RadarRow, type RadarState } from "../market/radarContract";
import { useMarketSources } from "../market/sources";

export const MOVES_SHOWN = 20;
/** Trois lectures manquées : la réponse gardée en mémoire (téléphone en veille, réseau coupé) n'est plus montrée. */
export const SILENT_AFTER_MS = 90_000;
const CHECK_MS = 5_000;

/** Actifs classés (volume habituel suffisant) dont le prix a bougé, de la plus forte variation à la plus faible. */
export function biggestMoves(rows: RadarRow[], size = MOVES_SHOWN): RadarRow[] {
  return rows.filter(row => row.status === "RANKED" && row.change_pct !== null && row.change_pct !== 0)
    .sort((a, b) => Math.abs(b.change_pct!) - Math.abs(a.change_pct!) || a.symbol.localeCompare(b.symbol))
    .slice(0, size);
}

function age(ms: number): string {
  const minutes = Math.max(0, Math.floor(ms / 60_000));
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

type View = { message: string } | { moves: RadarRow[]; ago: string; partial: string[] };
/** `heldMs` : temps écoulé sur cet appareil depuis la dernière réponse reçue. */
export function movesView(state: RadarState, heldMs: number): View {
  if (state.kind === "loading") return { message: "Lecture des mouvements…" };
  if (state.kind === "unavailable") return { message: state.detail };
  const since = age(state.asOf + Math.max(0, heldMs) - state.doc.window.end_ms);
  if (state.interrupted || heldMs > SILENT_AFTER_MS) return { message: `Lecture interrompue. Dernier relevé il y a ${since}.` };
  if (state.late) return { message: `Aucun mouvement récent. Dernier relevé il y a ${since}.` };
  const moves = biggestMoves(state.doc.rows);
  return moves.length ? { moves, ago: since, partial: incomplete(state.doc) } : { message: "Aucun prix n’a bougé sur le dernier quart d’heure." };
}

function useHeldMs(state: RadarState): number {
  const [held, setHeld] = useState({ state, at: Date.now() });
  const [now, setNow] = useState(Date.now);
  if (held.state !== state) setHeld({ state, at: Date.now() });
  useEffect(() => {
    const check = () => setNow(Date.now());
    const timer = window.setInterval(check, CHECK_MS);
    document.addEventListener("visibilitychange", check);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", check); };
  }, []);
  return held.state === state ? Math.max(0, now - held.at) : 0;
}

const Chip: React.FC<{ row: RadarRow; copy?: boolean }> = ({ row, copy }) =>
  <span className="gap-bar-chip" aria-hidden={copy || undefined} data-tone={row.change_pct! > 0 ? "up" : "down"}>
    <strong>{row.base}</strong>
    <b>{signedPct(row.change_pct!)}</b>
    {row.lead && <small>{VENUE_LABEL[row.lead.venue]}</small>}
  </span>;

export const MarketMovesBar: React.FC = () => {
  const state = useMarketSources().useRadar();
  const view = movesView(state, useHeldMs(state));
  return createPortal(<div className="gap-bar" data-testid="moves-bar" role="region" aria-label="Plus fortes variations du marché sur 15 minutes">
    <Link className="gap-bar-label" to={SCANNER_PATH}>MARCHÉ · 15 MIN</Link>
    <div className="gap-bar-window">
      {"message" in view ? <span className="gap-bar-chip is-muted is-message" role="status">{view.message}</span>
        : <div className="gap-bar-track" style={{ "--ticker-s": `${Math.max(25, view.moves.length * 4)}s` } as React.CSSProperties}>
          {[false, true].map(copy => <React.Fragment key={String(copy)}>
            <span className="gap-bar-chip is-muted" aria-hidden={copy || undefined}>
              Relevé il y a {view.ago}{view.partial.length > 0 && ` · partiel : ${view.partial.join(", ")}`}
            </span>
            {view.moves.map(row => <Chip key={row.symbol} row={row} copy={copy} />)}
          </React.Fragment>)}
        </div>}
    </div>
  </div>, document.body);
};
