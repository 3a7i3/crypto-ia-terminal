// Bandeau fixe tout en haut du domaine Marché : les gros mouvements de prix du dernier quart d'heure, tous exchanges lus
// par le Scanner Radar réunis (une ligne par crypto). Mêmes valeurs et même collecte que le Scanner : rien n'est recalculé.
// Le bandeau ne défile que sur une lecture récente ; sinon il s'arrête et dit pourquoi, sans aucune valeur.
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { signedPct } from "../market/format";
import { incomplete } from "../market/Freshness";
import { SCANNER_PATH } from "../market/paths";
import { VENUE_LABEL, type RadarRow, type RadarState } from "../market/radarContract";
import { useMarketSources } from "../market/sources";
import "./market-moves.css";

/** Gros mouvement : prix en hausse ou en baisse d'au moins 1 % sur la fenêtre. Choix d'affichage, pas un signal. */
export const BIG_MOVE_PCT = 1;
export const MOVES_SHOWN = 20;
/** Trois lectures manquées : la réponse gardée en mémoire (téléphone en veille, réseau coupé) n'est plus montrée. */
export const SILENT_AFTER_MS = 90_000;
const CHECK_MS = 5_000;

/** Actifs classés (volume habituel suffisant) dont le prix a beaucoup bougé, de la plus forte variation à la plus faible. */
export function biggestMoves(rows: RadarRow[], size = MOVES_SHOWN): RadarRow[] {
  return rows.filter(row => row.status === "RANKED" && row.change_pct !== null && Math.abs(row.change_pct) >= BIG_MOVE_PCT)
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
  return moves.length ? { moves, ago: since, partial: incomplete(state.doc) } : { message: `Aucun mouvement de ${BIG_MOVE_PCT} % ou plus. Relevé il y a ${since}.` };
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

const Chip: React.FC<{ row: RadarRow }> = ({ row }) =>
  <span className="moves-chip" data-tone={row.change_pct! > 0 ? "up" : "down"}>
    <strong>{row.base}</strong>
    <b>{signedPct(row.change_pct!)}</b>
    {row.lead && <small>{VENUE_LABEL[row.lead.venue]}</small>}
  </span>;

export const MarketMovesBar: React.FC = () => {
  const state = useMarketSources().useRadar();
  const view = movesView(state, useHeldMs(state));
  return <div className="moves-bar" data-testid="moves-bar" role="region" aria-label="Gros mouvements du marché sur 15 minutes">
    <Link className="moves-label" to={SCANNER_PATH}>15 MIN</Link>
    <div className="moves-window">
      {"message" in view ? <span className="moves-chip is-muted is-message" role="status">{view.message}</span>
        : <div className="moves-track" style={{ "--ticker-s": `${Math.max(25, view.moves.length * 4)}s` } as React.CSSProperties}>
          {[false, true].map(copy => <div className="moves-group" key={String(copy)} aria-hidden={copy || undefined}>
            <span className="moves-chip is-muted">
              Relevé il y a {view.ago}{view.partial.length > 0 && ` · partiel : ${view.partial.join(", ")}`}
            </span>
            {view.moves.map(row => <Chip key={row.symbol} row={row} />)}
          </div>)}
        </div>}
    </div>
  </div>;
};
