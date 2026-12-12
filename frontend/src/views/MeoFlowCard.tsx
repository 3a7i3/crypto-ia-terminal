import { useEffect, useState } from "react";
import { fetchMeoFeed } from "../lib/meoFeedClient";
import type { MeoCollection } from "../lib/meoPublication";
import { fetchSealedStates, utcTime, type SealedStates } from "../lib/meoSpot";
import { FLOW_METRICS, latestBtcFlow, latestSpotFlow, nsToMs, pct, unusual, UNUSUAL_HIGH, UNUSUAL_LOW,
  type BtcFlow, type SpotFlow } from "../lib/meoFlow";

const REFRESH_MS = 60_000;
type View<T> = { kind: "loading" } | { kind: "ready"; value: T | null } | { kind: "unavailable" };
const fr = (n: number) => String(n).replace(".", ",");

/** F3 · Flux inhabituel. Rangs des producteurs (A07 pour BTC, états scellés pour les 32 paires), mis en avant
 * quand ils sortent de 10–90 %. Descriptif : aucun seuil de décision, aucun ordre. */
export function MeoFlowCard({ loadFeed = fetchMeoFeed, loadSealed = fetchSealedStates, refreshMs = REFRESH_MS }: {
  loadFeed?: (signal?: AbortSignal) => Promise<MeoCollection>;
  loadSealed?: (signal?: AbortSignal) => Promise<SealedStates>;
  refreshMs?: number;
}) {
  const [btc, setBtc] = useState<View<BtcFlow>>({ kind: "loading" });
  const [spot, setSpot] = useState<View<SpotFlow>>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      const [feed, sealed] = await Promise.allSettled([loadFeed(controller.signal), loadSealed(controller.signal)]);
      if (controller.signal.aborted) return;
      setBtc(feed.status === "fulfilled" && (feed.value.kind === "connected" || feed.value.kind === "demo")
        ? { kind: "ready", value: latestBtcFlow(feed.value) } : { kind: "unavailable" });
      setSpot(sealed.status === "fulfilled" ? { kind: "ready", value: latestSpotFlow(sealed.value) } : { kind: "unavailable" });
      timer = window.setTimeout(() => void tick(), refreshMs);
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [loadFeed, loadSealed, refreshMs]);

  return <section className="meo-mx-section meo-flow" aria-labelledby="meo-flow-title" data-testid="meo-flow">
    <h3 id="meo-flow-title">Flux inhabituel <small>rang de la dernière fenêtre parmi les précédentes · mis en avant sous {UNUSUAL_LOW} % ou au-dessus de {UNUSUAL_HIGH} %</small></h3>
    <div className="meo-flow-grid">
      <BtcPanel view={btc} />
      <SpotPanel view={spot} />
    </div>
  </section>;
}

function Bar({ value }: { value: number | null }) {
  return <span className="meo-flow-bar" data-unusual={unusual(value) || undefined} aria-hidden="true">
    {value !== null && <i style={{ insetInlineStart: `${Math.min(100, Math.max(0, value))}%` }} />}
  </span>;
}

function BtcPanel({ view }: { view: View<BtcFlow> }) {
  return <div className="meo-flow-panel">
    <h4>BTC/USDT · Kraken <small>trades réels</small></h4>
    {view.kind === "loading" ? <p className="meo-secondary">Lecture…</p>
      : view.kind === "unavailable" ? <p role="alert" className="meo-mx-alert">Publications indisponibles. Ce n’est pas un flux calme.</p>
      : !view.value ? <p className="meo-secondary">Aucune publication A07 pour l’instant.</p>
      : <>
        <p className="meo-flow-when">Fenêtre {utcTime(nsToMs(view.value.startNs)).slice(0, 5)}–{utcTime(nsToMs(view.value.endNs)).slice(0, 5)} UTC</p>
        {view.value.reason && <p className="meo-secondary">Pas encore de rang ({view.value.reason === "HISTORY_TOO_SHORT" ? "historique trop court" : view.value.reason}).</p>}
        <ul className="meo-flow-list">{FLOW_METRICS.map(([key, label]) => {
          const r = view.value!.ranks[key];
          const p = pct(r?.["24h"]);
          return <li key={key} data-unusual={unusual(p) || undefined}>
            <span>{label}</span><Bar value={p} />
            <b>{p === null ? "—" : `${fr(p)} %`}</b>
          </li>;
        })}</ul>
      </>}
  </div>;
}

function SpotPanel({ view }: { view: View<SpotFlow> }) {
  return <div className="meo-flow-panel">
    <h4>32 paires · Kraken et MEXC <small>variation du volume 24 h glissant</small></h4>
    {view.kind === "loading" ? <p className="meo-secondary">Lecture…</p>
      : view.kind === "unavailable" ? <p role="alert" className="meo-mx-alert">États scellés indisponibles. Ce n’est pas un flux calme.</p>
      : !view.value ? <p className="meo-secondary">Aucun état scellé avec rangs pour l’instant.</p>
      : !view.value.top.length ? <p className="meo-secondary">{view.value.sentence}</p>
      : <>
        <p className="meo-flow-when">État scellé {utcTime(view.value.bucketMs)} · {view.value.ranked} couples classés</p>
        <ul className="meo-flow-list">{view.value.top.map(t => {
          const p = Number.isFinite(t.rank) ? t.rank : null;
          return <li key={`${t.pair}-${t.venue}`} data-unusual={unusual(p) || undefined}>
            <span>{t.pair} <small>{t.venue}</small></span><Bar value={p} />
            <b>{p === null ? "—" : `${fr(p)} %`}</b>
          </li>;
        })}</ul>
      </>}
  </div>;
}
