import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { LINE, MachineDetail, useMachine } from "../views/HomeView";
import { AssetLogo } from "./AssetLogo";
import { Choice } from "./Choice";
import type { RankEntry } from "./contextClient";
import { Excluded } from "./Excluded";
import { baseOf, multiple, nativeDecimal, plural, shortAmount, signedPct, utcTime } from "./format";
import { Freshness, incomplete, priceFreshness, PRICE_FRESH_MS, rankingFreshness } from "./Freshness";
import { Icon } from "./icons";
import { Measures } from "./Measures";
import { MACHINE_PARAM, microPath, PAIR_PARAM, validPair, VENUE_PARAM } from "./paths";
import { isVenue, VENUE_LABEL, VENUES, type RadarRow, type Venue } from "./radarContract";
import { Excess, MarketState, SignalDetail, SignalLine } from "./RadarSignals";
import { observationText, onVenue, Volume, Where } from "./radarParts";
import { session } from "./session";
import type { Signals } from "./signals";
import { useMarketSources } from "./sources";
import { Sparkline } from "./Sparkline";

export const SCROLL_KEY = "cat.market.scanner.scroll";
const LIMIT_KEY = "cat.market.scanner.limit";
/** Lignes montrées d'abord ; la suite, dans le même ordre, s'ouvre à la demande. */
const PAGE = 20;
const ALL = "tous";
const PAST_PAGE = 10;
const SORT_PARAM = "tri", RATIO = "multiple", EXCESS = "volume", RECENT = "recentes";

/** Machine : une ligne en tête du bloc, le détail se déplie sur place. */
const Machine: React.FC = () => {
  const machine = useMachine();
  const [params] = useSearchParams();
  const [open, setOpen] = useState(params.has(MACHINE_PARAM));
  return <div className="mk-rb-machine">
    <button type="button" className="mk-machine" data-testid="machine-line" data-status={machine.overall} aria-expanded={open} aria-controls="mk-rb-machine" onClick={() => setOpen(!open)}>
      <span role="status">{LINE[machine.overall]}</span><small>{machine.controls}</small><Icon name="down" size={16} /></button>
    {open && <div id="mk-rb-machine"><MachineDetail machine={machine} /></div>}
  </div>;
};

/** Une entrée dans les premiers : quand, à quel rang, et le prix publié ensuite. */
const Passage: React.FC<{ entry: RankEntry }> = ({ entry }) => <>
  <p className="mk-rb-label">Entrée dans les premiers à {utcTime(entry.window_end_ms)} UTC, n°&nbsp;{entry.rank}
    <small>{multiple(entry.multiple)} · prix {nativeDecimal(entry.price)} sur {VENUE_LABEL[entry.venue]}{entry.partial && " · classement partiel"}</small></p>
  <Measures values={entry.after} label="Variation du prix depuis l’entrée" tone />
</>;

const Row: React.FC<{ row: RadarRow; demo: boolean; rank: number | null; signals: Signals | null; byExcess: boolean; venue: Venue | null; entries: RankEntry[]; asOf: number; open: boolean; onToggle: () => void }> = ({ row, demo, rank, signals, byExcess, venue, entries, asOf, open, onToggle }) => {
  const text = row.change_pct === null ? "—" : signedPct(row.change_pct);
  const tone = text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
  const old = row.price && asOf - row.price.observed_ms > PRICE_FRESH_MS;
  const id = `mk-rb-${row.symbol}`, signal = signals?.assets[row.symbol];
  const ratio = row.multiple === null ? "—" : multiple(row.multiple), excess = signal && <Excess usdt={signal.excess_usdt} />;
  return <li className="mk-rb-row" data-open={open || undefined} data-testid={`radar-card-${row.symbol}`}>
    <button type="button" className="mk-rb-main" aria-expanded={open} aria-controls={id} onClick={onToggle}>
      <span className="mk-rb-rank">{rank}</span>
      <AssetLogo base={row.base} logo={demo ? row.base : row.positions && baseOf(row.positions)} />
      <span className="mk-rb-name"><b>{row.base}</b>
        <small>{!signal && entries.length ? `Entrée ${utcTime(entries[0].window_end_ms)}` : row.lead ? VENUE_LABEL[row.venues[0]?.venue ?? row.lead.venue] : row.quote}</small></span>
      <Sparkline open={row.open} closes={row.closes} tone={tone} />
      <span className="mk-rb-price"><b>{row.price ? nativeDecimal(row.price.value) : "—"}</b>
        <span className="mk-change" data-dir={tone}>{text}</span>{old && <small>à {utcTime(row.price!.observed_ms)}</small>}</span>
      <span className="mk-rb-multiple">{byExcess && excess ? excess : ratio}{signal && <small>{byExcess ? ratio : excess}</small>}</span>
      {signal && <SignalLine signal={signal} end={signals!.window_end_ms} />}
    </button>
    {open && <div className="mk-rb-detail" id={id}>
      <p className="mk-rb-facts">{row.volume_usdt !== null && <Volume usdt={row.volume_usdt} />}<span>{observationText(row.observation)}</span><Where row={row} venue={venue} /></p>
      {signal && <SignalDetail signal={signal} signals={signals!} />}
      {entries.map(entry => <Passage key={entry.window_end_ms} entry={entry} />)}
      <Link className="mk-cta" to={microPath(row.symbol)}>Voir {row.base} en microstructure <Icon name="arrow" size={16} stroke={2.4} /></Link>
    </div>}
  </li>;
};

/** Le Radar en un seul bloc (demande de Mathieu, 2026-12-26) : état de la machine, classement et historique réunis, sans favoris. */
export const RadarBlock: React.FC = () => {
  const { demo, useRadar, useMarketContext, useSignals } = useMarketSources();
  const state = useRadar(), context = useMarketContext(), { doc: published, detail } = useSignals(state);
  const [params, setParams] = useSearchParams();
  const [help, setHelp] = useState(false);
  const [limit, keepLimit] = useState(() => Math.max(PAGE, Number(session.get(LIMIT_KEY)) || 0));
  const setLimit = (value: number) => { keepLimit(value); session.set(LIMIT_KEY, String(value)); };
  const [past, setPast] = useState(false);
  const [pastLimit, setPastLimit] = useState(PAST_PAGE);
  const doc = state.kind === "ready" ? state.doc : null;
  const askedVenue = params.get(VENUE_PARAM), venue = !demo && isVenue(askedVenue) ? askedVenue : null;
  const asked = params.get(PAIR_PARAM), selected = validPair(asked) ? asked : null;
  const change = (name: string, value: string | null) => setParams(previous => {
    const next = new URLSearchParams(previous); if (value === null) next.delete(name); else next.set(name, value); return next;
  }, { replace: true });

  // Retour Android ou onglet : la liste revient à la même hauteur, une fois les lignes présentes.
  const restored = useRef(false);
  useLayoutEffect(() => {
    if (!doc || restored.current) return;
    restored.current = true;
    const y = Number(session.get(SCROLL_KEY));
    if (y > 0) window.scrollTo(0, y);
  }, [doc]);
  useEffect(() => {
    const track = () => { if (restored.current) session.set(SCROLL_KEY, String(Math.round(window.scrollY))); };
    window.addEventListener("scroll", track, { passive: true });
    return () => window.removeEventListener("scroll", track);
  }, []);

  const history = context.kind === "ready" ? context.doc : null;
  const passages = useMemo(() => {
    const by = new Map<string, RankEntry[]>();
    for (const entry of history?.entries ?? []) by.set(entry.symbol, [...by.get(entry.symbol) ?? [], entry]);
    for (const list of by.values()) list.sort((a, b) => b.window_end_ms - a.window_end_ms);
    return by;
  }, [history]);

  const rows = !doc ? [] : venue ? onVenue(doc.rows, venue) : doc.rows.filter(row => row.status === "RANKED");
  // Les signaux décrivent tous les exchanges réunis, pour le même quart d'heure ; l'ordre vient des rangs publiés.
  const signals = published && !venue && published.window_end_ms === doc?.window.end_ms ? published : null;
  const sort = signals ? params.get(SORT_PARAM) ?? RATIO : RATIO;
  const rankOf = (row: RadarRow) => { const signal = signals?.assets[row.symbol]; return sort === EXCESS ? signal?.rank_excess ?? null : sort === RECENT ? signal?.rank_recent ?? null : row.rank; };
  const listed = sort === RATIO ? rows : rows.filter(row => rankOf(row) !== null).sort((a, b) => rankOf(a)! - rankOf(b)!);
  const excluded = doc && !venue ? doc.rows.filter(row => row.status === "EXCLUDED") : [];
  const shown = listed.slice(0, limit), more = listed.length - limit;
  const visible = new Set(shown.map(row => row.symbol));
  const earlier = [...passages].filter(([symbol]) => !visible.has(symbol)).map(([, list]) => list[0]).sort((a, b) => b.window_end_ms - a.window_end_ms);
  const ranking = state.kind === "ready" ? rankingFreshness(state) : null, prices = state.kind === "ready" ? priceFreshness(state) : null;
  const missing = doc && !demo ? incomplete(doc) : [];
  const partial = doc && !demo && (doc.coverage.read < doc.coverage.contracts || missing.length > 0);

  return <section className="mk-rb" aria-labelledby="mk-rb-title" data-testid="scanner-radar">
    {!demo && <Machine />}
    <header className="mk-rb-head">
      <div><h2 id="mk-rb-title">Activité inhabituelle</h2>
        <p>{doc ? `${utcTime(doc.window.start_ms)}–${utcTime(doc.window.end_ms)} UTC · ${plural(rows.length, "classé", "classés")}` : "Volume des 15 min / habituel à cette heure"}</p></div>
      <button type="button" className="mk-settings-button" aria-label="Comment lire le radar" aria-expanded={help} aria-controls="mk-rb-help" onClick={() => setHelp(!help)}><Icon name="info" size={22} /></button>
    </header>
    {help && <div className="mk-rb-help" id="mk-rb-help">
      <p>×2 veut dire : deux fois le volume habituel de la crypto à cette heure de la journée. L’habitude est la médiane des 7 derniers jours, à la même heure, une heure avant et après comprises. Elle reste entre la moitié et le double de la médiane de toute la semaine.</p>
      {signals && <><p>Le montant sous le multiple est le volume en plus, en USDT : volume du quart d’heure moins volume habituel.</p>
        <p>Une activité est inhabituelle à partir de ×{signals.unusual}. « Accélère » : au moins un quart de plus qu’au relevé précédent. « S’essouffle » : tombée à la moitié de son plus haut, ou moins.</p>
        <p>« 3 exchanges sur 4 » : parmi les exchanges où la crypto a un volume habituel d’au moins {shortAmount(signals.venue_usual_usdt)} USDT par quart d’heure.</p></>}
      <p>{signals ? "« Entrée dans les premiers à 07:45 »" : "« Entrée 07:45 »"} veut dire que la crypto est entrée dans les {history?.top ?? 10} premiers à cette heure UTC. Touche la ligne pour voir le prix 15 min, 1 h, 4 h et 24 h après.</p>
      <p>Univers : contrats perpétuels crypto en USDT. Les volumes de MEXC, OKX, Bitget, Gate, KuCoin et HTX sont additionnés. Une crypto reste hors classement si son volume médian sur 7 jours est sous 10 000 USDT par quart d’heure.</p>
      <p>Le prix, la courbe et les bougies viennent de l’exchange où la crypto s’échange le plus d’habitude. Un exchange dont le prix s’en écarte de plus de 20&nbsp;% n’est pas compté.</p>
      <p>Observation seulement : une hausse après l’entrée ne prouve pas un signal.</p>
      {state.kind === "ready" && !demo && <Freshness state={state} venue={venue} />}
    </div>}
    {signals && <MarketState signals={signals} />}
    <div className="mk-rb-tools">
      <Choice name="Marché observé" value={venue ?? ALL} onChange={value => { change(VENUE_PARAM, isVenue(value) ? value : null); setLimit(PAGE); }}
        options={demo ? [{ value: ALL, label: "Perpétuels · démo" }] : [{ value: ALL, label: "Tous les exchanges" }, ...VENUES.map(item => ({ value: item, label: VENUE_LABEL[item] })),
          { value: "BINANCE", label: "Binance", unavailable: "N’envoie rien à notre serveur" }, { value: "BYBIT", label: "Bybit", unavailable: "Refuse les serveurs aux États-Unis" }]} />
      {!demo && ranking && prices && <span className="mk-rb-state" role="status" data-tone={ranking.tone !== "ok" ? ranking.tone : prices.tone}>{ranking.tone !== "ok" ? ranking.label : prices.old && !prices.missing && prices.recent ? plural(prices.old, "prix ancien", "prix anciens") : prices.label}</span>}
    </div>
    {signals && <div className="mk-rb-sort" role="group" aria-label="Trier par">{[[RATIO, "Multiple"], [EXCESS, "Volume en plus"], [RECENT, "Récentes"]].map(([value, label]) =>
      <button key={value} type="button" aria-pressed={sort === value} onClick={() => { change(SORT_PARAM, value === RATIO ? null : value); setLimit(PAGE); }}>{label}</button>)}</div>}
    {state.kind === "loading" && <p className="mk-state" role="status">Lecture du classement…</p>}
    {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>{state.title}</strong><p>{state.detail}</p></div>}
    {state.kind === "ready" && state.interrupted && <p className="mk-rb-note" role="alert">Lecture interrompue, {state.interrupted} UTC.</p>}
    {partial && <p className="mk-rb-note" role="alert">{missing.length ? missing.join(", ") : `${doc.coverage.read} cryptos lues sur ${doc.coverage.contracts}`}. Des cryptos plus actives peuvent manquer.</p>}
    {doc && (rows.length ? <ul className="mk-rb-list" aria-label="Cryptos classées par activité inhabituelle">{shown.map(row =>
      <Row key={row.symbol} row={row} demo={demo} rank={rankOf(row)} signals={signals} byExcess={sort === EXCESS} venue={venue} asOf={state.kind === "ready" ? state.asOf : 0} entries={passages.get(row.symbol) ?? []}
        open={row.symbol === selected} onToggle={() => change(PAIR_PARAM, row.symbol === selected ? null : row.symbol)} />)}</ul>
      : <p className="mk-state" role="status">{venue ? `Aucune crypto classée sur ${VENUE_LABEL[venue]}.` : "Aucune crypto ne remplit les conditions du classement."}</p>)}
    {more > 0 && <button type="button" className="mk-rb-fold" onClick={() => setLimit(limit + PAGE)}>Afficher la suite ({more})<Icon name="down" size={18} /></button>}
    {detail && !venue && state.kind === "ready" && <p className="mk-rb-note" role="status">Volume en plus et propagation indisponibles : {detail}.</p>}
    {context.kind === "unavailable" && !demo && <p className="mk-rb-note">Historique indisponible : {context.detail}.</p>}
    {history && <div className="mk-rb-past">
      <button type="button" className="mk-rb-fold" aria-expanded={past} aria-controls="mk-rb-past" onClick={() => setPast(!past)}>Passées dans le top {history.top} plus tôt ({earlier.length})<Icon name="down" size={18} /></button>
      {past && <div id="mk-rb-past">
        <p className="mk-rb-note">{plural(history.history.day_read, "quart d’heure relevé", "quarts d’heure relevés")} sur {history.history.day_expected} en 24 h{context.kind === "ready" && context.late && " · relevé en retard"}</p>
        <ul>{earlier.slice(0, pastLimit).map(entry => <li key={entry.symbol}>
          <Link to={microPath(entry.symbol)}><AssetLogo base={baseOf(entry.symbol)} /><b>{baseOf(entry.symbol)}</b>
            <small>{utcTime(entry.window_end_ms)} UTC · n°&nbsp;{entry.rank} · {multiple(entry.multiple)}{entry.partial && " · partiel"}</small></Link>
          <Measures values={entry.after} label="Variation du prix depuis l’entrée" tone /></li>)}</ul>
        {earlier.length > pastLimit && <button type="button" className="mk-rb-fold" onClick={() => setPastLimit(pastLimit + PAST_PAGE)}>Afficher la suite ({earlier.length - pastLimit})<Icon name="down" size={18} /></button>}</div>}
    </div>}
    {excluded.length > 0 && <Excluded rows={excluded} />}
    {doc && demo && <p className="mk-rb-note">Données simulées · {utcTime(doc.window.end_ms)} UTC</p>}
  </section>;
};
