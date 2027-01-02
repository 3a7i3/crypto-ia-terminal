/** Dérivés : un graphique commun avec Market Pulse (prix, paris, coût, liquidations, bookmap, leviers) et le Footprint comme style. */
import React, { useMemo, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { baseOf, signedPct } from "../format";
import { isStage, stepMinutes, StudyChart, type ChartSettings, type ChartStyle, type ChartView, type Cursor } from "../LiveStudies";
import { derivativesPath, INSTANT_PARAM, instantOf, INTERVAL_PARAM, RETURN_KEY, STYLE_PARAM } from "../paths";
import { session } from "../session";
import { forgetViews } from "../studies/chart";
import { useNewSpot } from "../studies/spot";
import { spanText } from "../studies/view";
import { useSteady, useTape, useTapeAssets, type TapeState } from "./client";
import type { DerivDoc, HistoryDoc, RateKind } from "./contract";
import { BookLayer, derivInput, DerivReadout, dollars, FrontLayer, joined, LAYERS, PANES, type Layers, type Pane } from "./DerivChart";
import { CandleTrades } from "./FlowViews";
import { FootStage, startOf, TOOLS, type Tools } from "./Footprint";
import { Dom, Profile, Tape } from "./Instruments";
import { BackToPulse, PricesOnly } from "./PricesOnly";
import { Gaps, names, NBSP, num, Ready, ScopeBar, Segments, stamp, usd, useScope, useSetting, useWidth, type Scope } from "./ui";
import { isShared, SHARED, VENUE_LABEL } from "./venues";

const START: Layers = { bookmap: true, levers: false, real: false, exits: true, pane: true };

/** Lecture selon les paris (ouverts, calmes, fermés) puis le prix (monte, calme, baisse). */
const READINGS: Record<string, string> = {
  "1|1": "De nouveaux paris arrivent et le prix monte", "1|0": "De nouveaux paris arrivent, le prix bouge peu", "1|-1": "De nouveaux paris arrivent et le prix baisse",
  "0|1": "Le prix monte, sans vague de paris", "0|0": "Tout est calme", "0|-1": "Le prix baisse, sans vague de paris",
  "-1|1": "Des paris se ferment pendant que le prix monte", "-1|0": "Des paris se ferment, le prix bouge peu", "-1|-1": "Des paris se ferment pendant que le prix baisse",
};
const LEVEL = { tiny: "presque rien", usual: "habituel", raised: "plus cher que d’habitude", high: "très cher" } as const;
const lengthOf = (doc: DerivDoc) => { const hours = Math.round((doc.end_ms - doc.bars[0].at) / 3_600_000); return hours % 24 ? `${hours}${NBSP}h` : `${hours / 24}${NBSP}jour${hours > 24 ? "s" : ""}`; };

const Fact: React.FC<{ name: string; value: React.ReactNode; children: React.ReactNode }> = ({ name, value, children }) =>
  <section aria-label={name}><h4>{name}</h4><b>{value}</b><small>{children}</small></section>;
const Summary: React.FC<{ doc: DerivDoc }> = ({ doc }) => {
  const { reading, oi, funding } = doc, { long, short, known, venues } = doc.liquidations, all = long + short, rate = funding.per_day_pct, day = oi.changes_pct["24"], least = known ? "" : "≥ ";
  return <div className="mk-dv-now"><h3>{reading ? READINGS[`${reading.oi}|${reading.price}`] : "Pas encore assez de relevés pour conclure"} <small>sur {lengthOf(doc)}</small></h3>
    <div><Fact name="Paris ouverts" value={oi.usdt === null ? "Pas encore lu" : `${oi.missing.length ? "≥ " : ""}${usd(oi.usdt)}${NBSP}$`}>{day === null ? "24 h : à venir" : `${signedPct(day)} / 24${NBSP}h`}</Fact>
      <Fact name="Coût estimé" value={rate === null ? "Pas encore lu" : `${num(Math.abs(dollars(rate)), 2)}${NBSP}$/jour`}>{rate === null ? "non publié" : <>{rate === 0 ? "personne ne paie" : rate > 0 ? "à la charge des longs" : "à la charge des shorts"}, {LEVEL[funding.level!]}</>}</Fact>
      <Fact name="Sorties de force" value={!venues.length ? "Non publié" : `${least}${usd(all)}${NBSP}$`}>{!venues.length ? "par cet exchange" : all ? `à ${Math.round(100 * Math.max(long, short) / all)}${NBSP}% des ${long >= short ? "longs" : "shorts"}` : "aucune vue"}</Fact></div></div>;
};

const RATES: [RateKind, string][] = [["PREDICTED", "Taux prévu, qui bouge jusqu’au paiement"], ["SETTLED", "Dernier taux réglé"], ["OBSERVED", "Taux observé"]];
const Venues: React.FC<{ doc: DerivDoc }> = ({ doc }) => <div className="mk-dv-venues" role="region" aria-label="Exchanges lus"><table><thead><tr><th scope="col">Exchange</th><th scope="col">Paris $</th><th scope="col">Coût estimé $/j</th><th scope="col">Sorties</th></tr></thead>
  <tbody>{doc.venues.map(row => <tr key={row.venue}><th scope="row">{VENUE_LABEL[row.venue]}{row.venue === "COINBASE" && <small>chez Deribit</small>}{isShared(row.venue) && <small>par Coinalyze</small>}</th><td>{usd(row.oi_usdt)}</td><td>{row.per_day_pct === null ? "—" : `${row.per_day_pct < 0 ? "\u2212" : ""}${num(Math.abs(dollars(row.per_day_pct)), 2)}`}</td>
    <td>{row.liquidations ? "lues" : row.venue === "HYPERLIQUID" ? "leviers" : "non publiées"}</td></tr>)}
    {doc.source === "ALL" && SHARED.filter(venue => !doc.venues.some(row => row.venue === venue)).map(venue => <tr key={venue} data-off><th scope="row">{VENUE_LABEL[venue]}</th><td colSpan={3}>refuse notre serveur (États-Unis)</td></tr>)}</tbody></table>
  <p className="mk-note">Estimation pour un long de 10 000{NBSP}$, si le taux connu ne changeait pas de la journée : ce n’est pas un montant payé. Négatif : il recevrait.{RATES.map(([kind, text]) => { const found = doc.venues.filter(row => row.rate_kind === kind); return found.length > 0 && <React.Fragment key={kind}> {text} : {found.map(row => VENUE_LABEL[row.venue]).join(", ")}.</React.Fragment>; })}{doc.venues.some(row => isShared(row.venue)) && <> Binance et Bybit, avec quelques minutes de retard : données de <a href="https://coinalyze.net" target="_blank" rel="noopener">Coinalyze</a>.</>}</p></div>;

/** D'où vient le passé, et le premier instant où tous les exchanges sont lus. */
const Past: React.FC<{ doc: DerivDoc; history: HistoryDoc | null; loading: boolean; bars: ReturnType<typeof joined> }> = ({ doc, history, loading, bars }) => {
  const last = bars.reduce((found, item, i) => item.wide ? found : i, -1), since = last >= 0 && last + 1 < bars.length ? bars[last + 1].at : null, oldest = bars.find(item => item.o !== null), venues = names(history?.past_sources ?? []).replace(", ", " et ");
  return <><p className="mk-note">{loading ? "Lecture de l’historique…" : !oldest || !history?.bars.length ? "L’historique de cette crypto n’est pas encore lu." : <>Depuis le {stamp(oldest.at, 0)} UTC{since !== null && venues && `, ${venues} seulement avant le ${stamp(since, 0)}`}.</>}</p>
    <Gaps venues={[...new Set(bars.flatMap(item => item.gaps))].filter(venue => venue === doc.reference)} what="Prix" /></>;
};

const Lesson = () => <details className="mk-block mk-dv-lesson"><summary>Comprendre</summary><ol className="mk-deriv-lesson">
  <li><b>Pari ouvert.</b> Un pari à crédit sur le prix. Le long gagne si le prix monte, le short s’il baisse.</li>
  <li><b>Coût</b> (funding). Ce qu’un camp paie à l’autre pour garder son pari. Estimé ici par jour, pour 10 000{NBSP}$, avec le dernier taux connu. Le montant vraiment payé dépend du taux de chaque règlement.</li>
  <li><b>Sortie de force</b> (liquidation). La mise est presque perdue : l’exchange ferme le pari.</li>
  <li><b>Bookmap.</b> Les ordres en attente, à chaque prix, tous exchanges réunis. Plus la couleur tranche avec le fond, plus il y a d’argent. Chaque exchange ne montre qu’une partie de son carnet, près du prix.</li>
  <li><b>Leviers.</b> Bande pointillée : prix où des paris ×10 à ×100 seraient sortis de force. C’est une estimation, pas une mesure. Barre pleine : prix de liquidation réels des adresses lues sur Hyperliquid.</li>
  <li><b>CVD.</b> Achats moins ventes, additionnés au fil des bougies.</li></ol></details>;

/** Ouverts à la demande, sous le graphique : rien n'est lu tant qu'aucun n'est choisi. */
const PANELS: [string, string][] = [["dom", "Carnet"], ["tape", "Transactions"], ["venues", "Exchanges"], ["volume", "Profil volume"], ["tpo", "Profil TPO"]];
const OnDemand: React.FC<{ scope: Scope; doc: DerivDoc | null }> = ({ scope, doc }) => {
  const [view, setView] = useState<string | null>(null), price = doc ? [...doc.bars].reverse().find(bar => bar.c !== null)?.c ?? null : null;
  return <section className="mk-block in-block mk-dv-side" aria-label="À la demande"><div className="mk-seg" role="group" aria-label="À la demande">{PANELS.map(([key, name]) =>
    <button type="button" className="mk-seg-item" key={key} aria-pressed={key === view} onClick={() => setView(key === view ? null : key)}>{name}</button>)}</div>
    {view === "dom" ? <Dom scope={scope} /> : view === "tape" ? <Tape scope={scope} /> : view === "volume" || view === "tpo" ? <section className="in-half" aria-label={view === "tpo" ? "Profil TPO" : "Profil volume"}><Profile scope={scope} tpo={view === "tpo"} price={price} /></section>
      : view === "venues" && (doc ? <Venues doc={doc} /> : <p className="mk-state">Lecture…</p>)}</section>;
};

/** Aucun actif demandé : on demande lequel, au lieu d'en ouvrir un d'office. */
export const ChooseAsset: React.FC = () => {
  const { search } = useLocation(), { symbols } = useTapeAssets();
  return <section className="mk-block" aria-label="Choix de l’actif" data-testid="choix-actif"><h3>Quel actif ouvrir ?</h3><p className="mk-note">Les dérivés et le Footprint se lisent actif par actif.</p>
    <ul className="mk-pl-parts">{symbols.map(symbol => <li key={symbol}><Link to={derivativesPath(symbol) + search}><span>{baseOf(symbol)}</span><i aria-hidden="true">↗</i></Link></li>)}</ul></section>;
};

const STYLES: ChartStyle[] = ["candles", "line", "footprint", "imbalance"];
const INSIDE = "Le Footprint prend la place des bougies. Choisis « Bougies » ou « Ligne » pour cet indicateur.";
/** Indicateurs qui ont besoin des achats et ventes : sans eux, rien n'est demandé au serveur. */
const FLOWS = ["delta", "cvd", "vwap", "vol", "obv", "cmf", "mfi", "vp", "trades", "norm", "speed", "div", "big", "rel", "zones", "impact"];
const ACTIVE = "derives.indicateurs", FIRST = ["vol"];

export const Derivatives: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["ensemble"]), { source, interval } = scope, [params] = useSearchParams(), asked = params.get(STYLE_PARAM) as ChartStyle;
  const style = STYLES.includes(asked) ? asked : "candles", stage = isStage(style), instant = instantOf(params), width = useWidth();
  const [saved, setSaved] = useSetting<Partial<Layers>>("derives.fx", {}), layers = { ...START, ...saved }, flip = (name: keyof Layers) => setSaved({ ...saved, [name]: !layers[name] });
  const leverOn = layers.levers || layers.real, [pane, setPane] = useSetting<Pane>("derives.panneau", "flow"), [active, setActive] = useSetting<string[]>(ACTIVE, FIRST);
  const [chosen, setChosen] = useSetting<Partial<Tools>>("derives.footprint", {}), tools = useMemo(() => ({ ...startOf(width.width), ...chosen }), [chosen, width.width]);
  const [wide, setWide] = useState(false), [opened, setOpened] = useState<{ from: number; step: number } | null>(null);
  const view = useNewSpot<ChartView | null>(null), cursor = useNewSpot<Cursor | null>(null), subject = `${symbol}|${source}`, memory = `derives|${subject}`;
  // Chaque lecture n'est demandée que pour ce qui est montré.
  const ask = { symbol, source, interval }, state = useSteady(useTape("derivatives", ask), subject), absent = state.kind === "unavailable", drawn = stage || absent ? null : ask, past = useSteady(useTape("history", drawn), subject);
  const book = useSteady(useTape("bookmap", drawn && (layers.bookmap || layers.exits || (layers.pane && pane === "funding")) ? ask : null), subject), flow = useSteady(useTape("micro", drawn && active.some(id => FLOWS.includes(id)) ? ask : null), subject);
  const doc = state.kind === "ready" ? state.doc : null, same = <T extends { step_ms: number }>(found: TapeState<T>): T | null => found.kind === "ready" && found.doc.step_ms === doc?.step_ms ? found.doc : null;
  const history = same(past), heat = same(book), trades = same(flow), bars = useMemo(() => doc && joined(doc, history), [doc, history]), data = useMemo(() => doc && bars && derivInput(doc, bars, history, trades), [doc, bars, history, trades]);
  const levels = useMemo(() => doc?.levers ? [...layers.levers ? doc.levers.zones.map(zone => (zone[2] + zone[3]) / 2) : [], ...layers.real ? doc.levers.real.slice(0, 6).map(row => (row[1] + row[2]) / 2) : []] : [], [doc, layers.levers, layers.real]);
  // Le Footprint s'ouvre sur la bougie choisie ; revenir aux bougies garde le même instant.
  const restyle = (next: ChartStyle) => { const at = cursor.get(); if (isStage(next) && !stage && at?.picked) scope.set(INSTANT_PARAM, String(at.at)); scope.set(STYLE_PARAM, next === "candles" ? null : next); };
  const live = () => { forgetViews(memory); scope.set(INSTANT_PARAM, null); }, back = session.get(RETURN_KEY), lost = instant !== null && !stage && !absent && !!data && !data.bars.some(bar => bar.t <= instant && instant < bar.t + doc!.step_ms);
  const settings: ChartSettings = { steps: [1, 5, 15, 30, 60, 240], styles: STYLES, style, onStyle: restyle, memory, at: instant, onActive: setActive, onView: view.set, onCursor: cursor.set, onWide: setWide, pane: layers.pane, levels, sum: false, head: false, venue: false,
    blocked: stage ? () => INSIDE : undefined, why: stage ? "stage" : "", label: doc ? `Prix de ${VENUE_LABEL[doc.reference]}` : "", extrasTitle: stage ? "Dans le Footprint" : "Dérivés, sur le graphique",
    extras: stage ? TOOLS.map(([id, title]) => ({ id, title, on: tools[id] })) : LAYERS.map(([id, title, description]) => ({ id, title, description, on: layers[id] })),
    onExtra: id => stage ? setChosen({ ...chosen, [id]: !tools[id as keyof Tools] }) : flip(id as keyof Layers) };
  return <div data-testid="derivatives"><ScopeBar scope={scope} path={pair => derivativesPath(pair)} interval={false} />
    {instant !== null && <p className="mk-pl-when mk-dv-when" role="status"><span>{lost ? "Cette bougie n’est plus dans l’historique lu : " : "Bougie du "}{spanText(instant, instant + stepMinutes[interval] * 60_000)}</span>
      {(back !== null || absent) && <BackToPulse symbol={symbol} />}<button type="button" className="mk-tool" onClick={live}>Revenir au direct</button></p>}
    {state.kind === "unavailable" ? <>{instant === null && <p className="mk-pl-when mk-dv-when"><BackToPulse symbol={symbol} /></p>}<PricesOnly scope={scope} why={state} memory={memory} at={instant} flows={FLOWS} /></> : <><section className="mk-block fp-one-block" aria-label="Dérivés"><div ref={width.ref}>
      {doc && <Summary doc={doc} />}
      {!stage && <div className="fp-bar"><button type="button" className="mk-dv-switch" aria-pressed={layers.bookmap} onClick={() => flip("bookmap")}>Bookmap</button>
        <button type="button" className="mk-dv-switch" aria-pressed={leverOn} onClick={() => setSaved({ ...saved, levers: !leverOn, real: !leverOn })}>Leviers</button></div>}
      <Ready state={state}>{found => <StudyChart key={instant ?? "live"} data={data!} remember={ACTIVE} start={FIRST} settings={settings} testId="graphique-derives" onInterval={value => scope.set(INTERVAL_PARAM, value)} onTrades={(from, step) => setOpened({ from, step })}>
        {stage ? <div slot="stage"><FootStage scope={scope} only={style === "imbalance"} tools={tools} height={wide ? Math.max(220, window.innerHeight - (window.innerHeight <= 500 ? 88 : 184)) : null} instant={instant} width={width.width} /></div>
          : <><div slot="under">{layers.bookmap && <BookLayer bars={bars!} view={view} book={heat} />}</div><div slot="over"><FrontLayer bars={bars!} view={view} book={heat} doc={found} layers={layers} pane={pane} /></div></>}</StudyChart>}</Ready>
      {doc && bars && !stage && <><DerivReadout doc={doc} history={history} bars={bars} book={heat} layers={layers} pane={pane} cursor={cursor} />
        {layers.pane && <div className="mk-dv-foot"><Segments label="Petit graphique" value={pane} options={PANES.map(([key, name]) => [key, name])} onChange={key => setPane(key as Pane)} /></div>}
        <p className="mk-dv-key">{layers.bookmap && <span className="mk-scale"><i />ordres en attente</span>}{layers.levers && <span><i className="mk-dv-dash" />levier estimé</span>}{layers.real && <span><i className="mk-dv-solid" />levier réel, adresses Hyperliquid</span>}{layers.exits && <span><i className="mk-dv-dots" />sorties de force</span>}</p>
        <Past doc={doc} history={history} loading={past.kind === "loading"} bars={bars} />
        {layers.bookmap && book.kind === "unavailable" && <p className="mk-gap" role="note">Bookmap indisponible : {book.detail}</p>}
        {layers.bookmap && heat && !heat.columns.some(Boolean) && <p className="mk-note">Carnet pas encore lu sur cette période.</p>}</>}
      {opened && <CandleTrades key={opened.from} scope={scope} from={opened.from} to={opened.from + opened.step} onClose={() => setOpened(null)} />}</div></section>
    <OnDemand scope={scope} doc={doc} /></>}
    <Lesson /></div>;
};
