/** Dérivés d'un actif que le serveur ne lit pas : la raison, et les prix que le Radar publie déjà. Aucune collecte n'est demandée. */
import React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { candlesFreshness } from "../candlesClient";
import { baseOf } from "../format";
import { LiveStudies, type ChartStyle } from "../LiveStudies";
import { isInterval } from "../microContract";
import { carried, INTERVAL_PARAM, PULSE_PATH, pulsePath, RETURN_KEY } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { session } from "../session";
import { useMarketSources } from "../sources";
import { NOT_READ, type useScope } from "./ui";

/** Retour à Market Pulse, comme on l'a quitté ; sinon sur cet actif. Le graphique y garde sa place et son zoom. */
export const BackToPulse: React.FC<{ symbol: string }> = ({ symbol }) => {
  const back = session.get(RETURN_KEY), [params] = useSearchParams();
  return <Link className="mk-tool" to={back !== null ? PULSE_PATH + back : pulsePath(symbol) + carried(params.toString())}>← Market Pulse</Link>;
};

const NO_FLOW = "Achats et ventes pas lus pour cet actif.";
export const PricesOnly: React.FC<{ scope: ReturnType<typeof useScope>; why: { code: string; detail: string }; memory: string; at: number | null; flows: string[] }> = ({ scope, why, memory, at, flows }) => {
  const { useMicro } = useMarketSources(), { symbol, source } = scope, asked = scope.interval, interval = isInterval(asked) ? asked : "1h";
  const state = useMicro(symbol, interval), [style, setStyle] = React.useState<ChartStyle>("candles");
  const doc = state.kind === "ready" ? state.doc : null, candles = doc?.candles.ok ? doc.candles.value : null, line = state.kind === "ready" && state.freshness ? candlesFreshness(state.freshness) : null;
  return <section className="mk-block fp-one-block" aria-label="Prix seuls" data-testid="prix-seuls">
    <div role="status"><h3>Dérivés indisponibles pour {baseOf(symbol)}</h3><p className="mk-missing">{why.detail}</p>
      {why.code === "TAPE_ASSET_NOT_COLLECTED" && <p className="mk-note">{NOT_READ}</p>}</div>
    {candles && doc?.venue ? <><p className="mk-note">Prix de {VENUE_LABEL[doc.venue]} seulement : ni paris, ni coût, ni sorties de force, ni Footprint.{interval !== asked && " Bougies de 1 h : celles de 4 h ne sont pas publiées."}</p>
      <LiveStudies symbol={symbol} interval={interval} candles={candles} source={source} venue={doc.venue} interrupted={false} onInterval={next => scope.set(INTERVAL_PARAM, next)} onSource={() => undefined} onTrades={() => undefined}
        settings={{ steps: [1, 5, 15, 30, 60], styles: ["candles", "line"], style, onStyle: setStyle, memory, at, blocked: id => flows.includes(id) && id !== "vol" ? NO_FLOW : null, why: "prix", sum: false, head: false, venue: false, label: `Prix de ${VENUE_LABEL[doc.venue]}` }} />
      {line && <p className="mk-note" data-warn={line.warn} role="status">{line.text}</p>}</>
      : state.kind === "loading" ? <p className="mk-state" role="status">Lecture des prix…</p>
      : <p className="mk-missing">{state.kind === "unavailable" ? `Prix indisponibles aussi : ${state.detail}` : "Prix indisponibles aussi."}</p>}</section>;
};
