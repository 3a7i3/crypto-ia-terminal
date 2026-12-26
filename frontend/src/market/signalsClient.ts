import { useEffect, useRef, useState } from "react";
import { isVenue, type RadarState } from "./radarContract";
import type { AssetSignal, Signals } from "./signals";

/** EX-MKT-14 · volume en plus, propagation et cycle de vie, publiés avec chaque classement. L'interface formate. */
export const SIGNALS_URL = "/api/operator/v1/market/signals";
const TIMEOUT_MS = 15_000;
export interface SignalsState { doc: Signals | null; /** Motif d'absence, sinon `null`. */ detail: string | null }
const NONE: SignalsState = { doc: null, detail: null };

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const maybe = (v: unknown) => v === null || finite(v);
const decimal = (v: unknown) => typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v);
const PHASES = ["NEW", "RISING", "STEADY", "FADING"], SPREADS = ["ONE", "SEVERAL", "ALL", "NONE", "UNKNOWN"];
const validAsset = (a: AssetSignal) => !!a && decimal(a.excess_usdt) && finite(a.rank_excess) && maybe(a.rank_recent) && SPREADS.includes(a.spread) && finite(a.episodes_24h)
  && Array.isArray(a.history) && a.history.every(maybe)
  && Array.isArray(a.venues) && a.venues.every(v => isVenue(v.venue) && maybe(v.multiple) && (v.state === "ACTIVE" ? finite(v.since_ms) : v.state === "QUIET" || v.state === "TOO_SMALL"))
  && (a.episode === null || (!!a.episode && PHASES.includes(a.episode.phase) && finite(a.episode.since_ms) && typeof a.episode.since_known === "boolean" && finite(a.episode.quarters)));

export function parseSignals(body: unknown): Signals {
  const doc = body as Signals, m = doc?.market;
  const ok = !!doc && doc.schema === "market-signals/1" && finite(doc.window_end_ms) && finite(doc.unusual) && finite(doc.venue_usual_usdt)
    && !!m && [m.ranked, m.unusual, m.new, m.up, m.down, m.flat, m.unknown].every(finite) && decimal(m.volume_usdt) && decimal(m.usual_usdt) && maybe(m.multiple)
    && !!doc.assets && typeof doc.assets === "object" && Object.values(doc.assets).every(validAsset);
  if (!ok) throw new Error("CONTRACT");
  return doc;
}

const DETAIL: Record<string, string> = {
  SIGNALS_NOT_CONFIGURED: "pas encore installés sur le serveur", SIGNALS_MISSING: "pas encore publiés",
  SIGNALS_TOO_OLD: "le dernier relevé date de plus de deux heures", SIGNALS_INVALID: "la publication ne respecte pas son contrat",
  CONTRACT: "la réponse ne respecte pas son contrat",
};
async function read(signal: AbortSignal): Promise<Signals> {
  const response = await fetch(SIGNALS_URL, { signal, cache: "no-store" });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new Error(String((body as { error_code?: unknown } | null)?.error_code ?? "HTTP"));
  return parseSignals(body);
}

/** Relus quand le classement change ; tant qu'ils manquent, réessayés à chaque nouvelle publication. */
export function useLiveSignals(radar: RadarState): SignalsState {
  const doc = radar.kind === "ready" ? radar.doc : null;
  const wanted = doc && `${doc.window.end_ms}/${doc.coverage.ranked}/${doc.venues.reduce((sum, item) => sum + item.read, 0)}`;
  const [state, setState] = useState(NONE);
  const held = useRef<string | null>(null);
  const attempt = doc?.generated_ms ?? null;
  useEffect(() => {
    if (!wanted || held.current === wanted) return;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), TIMEOUT_MS);
    let live = true;
    read(abort.signal).then(next => {
      if (!live) return;
      if (next.window_end_ms === Number(wanted.split("/")[0])) held.current = wanted;
      setState({ doc: next, detail: null });
    }, (error: Error) => { if (live) setState({ doc: null, detail: DETAIL[error.message] ?? "la lecture a échoué, nouvel essai automatique" }); })
      .finally(() => clearTimeout(timeout));
    return () => { live = false; clearTimeout(timeout); abort.abort(); };
  }, [wanted, attempt]);
  return state;
}
