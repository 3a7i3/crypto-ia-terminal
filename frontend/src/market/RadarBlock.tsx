import React, { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { LINE, MachineDetail, useMachine } from "../views/HomeView";
import { AssetLogo } from "./AssetLogo";
import { Choice } from "./Choice";
import type { RankEntry } from "./contextClient";
import { Excluded } from "./Excluded";
import { baseOf, multiple, nativeDecimal, plural, signedPct, utcTime } from "./format";
import { incomplete, priceFreshness, PRICE_FRESH_MS, rankingFreshness } from "./Freshness";
import { Icon } from "./icons";
import { Measures } from "./Measures";
import { microPath, PAIR_PARAM, validPair, VENUE_PARAM } from "./paths";
import { isVenue, VENUE_LABEL, VENUES, type RadarRow, type Venue } from "./radarContract";
import { observationText, onVenue, PAGE, Volume, Where } from "./ScannerRadar";
import { useMarketSources } from "./sources";
import { Sparkline } from "./Sparkline";

const ALL = "tous";
const PAST_PAGE = 10;

/** Machine : une ligne en tête du bloc, le détail se déplie sur place. */
const Machine: React.FC = () => {
  const machine = useMachine();
  const [open, setOpen] = useState(false);
  return <div className="mk-rb-machine">
    <button type="button" className="mk-machine" data-status={machine.overall} aria-expanded={open} aria-controls="mk-rb-machine" onClick={() => setOpen(!open)}>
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

const Row: React.FC<{ row: RadarRow; venue: Venue | null; entries: RankEntry[]; asOf: number; open: boolean; onToggle: () => void }> = ({ row, venue, entries, asOf, open, onToggle }) => {
  const text = row.change_pct === null ? "—" : signedPct(row.change_pct);
  const tone = text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
  const old = row.price && asOf - row.price.observed_ms > PRICE_FRESH_MS;
  const id = `mk-rb-${row.symbol}`;
  return <li className="mk-rb-row" data-open={open || undefined} data-testid={`radar-row-${row.symbol}`}>
    <button type="button" className="mk-rb-main" aria-expanded={open} aria-controls={id} onClick={onToggle}>
      <span className="mk-rb-rank">{row.rank}</span>
      <AssetLogo base={row.base} logo={row.positions && baseOf(row.positions)} />
      <span className="mk-rb-name"><b>{row.base}</b>
        <small>{entries.length ? `Entrée ${utcTime(entries[0].window_end_ms)}` : VENUE_LABEL[row.venues[0]?.venue ?? row.lead!.venue]}</small></span>
      <Sparkline open={row.open} closes={row.closes} tone={tone} />
      <span className="mk-rb-price"><b>{row.price ? nativeDecimal(row.price.value) : "—"}</b>
        <span className="mk-change" data-dir={tone}>{text}</span>{old && <small>à {utcTime(row.price!.observed_ms)}</small>}</span>
      <span className="mk-rb-multiple">{row.multiple === null ? "—" : multiple(row.multiple)}</span>
    </button>
    {open && <div className="mk-rb-detail" id={id}>
      <p className="mk-rb-facts">{row.volume_usdt !== null && <Volume usdt={row.volume_usdt} exact={false} />}<span>{observationText(row.observation)}</span><Where row={row} venue={venue} /></p>
      {entries.map(entry => <Passage key={entry.window_end_ms} entry={entry} />)}
      <Link className="mk-cta" to={microPath(row.symbol)}>Voir {row.base} en microstructure <Icon name="arrow" size={16} stroke={2.4} /></Link>
    </div>}
  </li>;
};

/** Le Radar en un seul bloc (demande de Mathieu, 2026-12-26) : état de la machine, classement et historique réunis, sans favoris. */
export const RadarBlock: React.FC = () => {
  const sources = useMarketSources();
  const state = sources.useRadar(), context = sources.useMarketContext();
  const [params, setParams] = useSearchParams();
  const [help, setHelp] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [past, setPast] = useState(false);
  const [pastLimit, setPastLimit] = useState(PAST_PAGE);
  const doc = state.kind === "ready" ? state.doc : null;
  const askedVenue = params.get(VENUE_PARAM), venue = isVenue(askedVenue) ? askedVenue : null;
  const asked = params.get(PAIR_PARAM), selected = validPair(asked) ? asked : null;
  const change = (name: string, value: string | null) => setParams(previous => {
    const next = new URLSearchParams(previous); if (value === null) next.delete(name); else next.set(name, value); return next;
  }, { replace: true });

  const history = context.kind === "ready" ? context.doc : null;
  const passages = useMemo(() => {
    const by = new Map<string, RankEntry[]>();
    for (const entry of history?.entries ?? []) by.set(entry.symbol, [...by.get(entry.symbol) ?? [], entry]);
    for (const list of by.values()) list.sort((a, b) => b.window_end_ms - a.window_end_ms);
    return by;
  }, [history]);

  const rows = !doc ? [] : venue ? onVenue(doc.rows, venue) : doc.rows.filter(row => row.status === "RANKED");
  const excluded = doc && !venue ? doc.rows.filter(row => row.status === "EXCLUDED") : [];
  const shown = rows.slice(0, limit), more = rows.length - limit;
  const visible = new Set(shown.map(row => row.symbol));
  const earlier = [...passages].filter(([symbol]) => !visible.has(symbol)).map(([, list]) => list[0]).sort((a, b) => b.window_end_ms - a.window_end_ms);
  const ranking = state.kind === "ready" ? rankingFreshness(state) : null, prices = state.kind === "ready" ? priceFreshness(state) : null;
  const missing = doc ? incomplete(doc) : [];
  const partial = doc && (doc.coverage.read < doc.coverage.contracts || missing.length > 0);

  return <section className="mk-rb" aria-labelledby="mk-rb-title" data-testid="radar-block">
    <Machine />
    <header className="mk-rb-head">
      <div><h2 id="mk-rb-title">Activité inhabituelle</h2>
        <p>{doc ? `${utcTime(doc.window.start_ms)}–${utcTime(doc.window.end_ms)} UTC · ${plural(rows.length, "classé", "classés")}` : "Volume des 15 min / habituel à cette heure"}</p></div>
      <button type="button" className="mk-settings-button" aria-label="Comment lire le radar" aria-expanded={help} aria-controls="mk-rb-help" onClick={() => setHelp(!help)}><Icon name="info" size={22} /></button>
    </header>
    {help && <div className="mk-rb-help" id="mk-rb-help">
      <p>×2 veut dire : deux fois le volume habituel de la crypto à cette heure de la journée, sur les 7 derniers jours et les exchanges lus.</p>
      <p>« Entrée 07:45 » veut dire que la crypto est entrée dans les {history?.top ?? 10} premiers à cette heure UTC. Touche la ligne pour voir le prix 15 min, 1 h, 4 h et 24 h après.</p>
      <p>Observation seulement : une hausse après l’entrée ne prouve pas un signal.</p>
    </div>}
    <div className="mk-rb-tools">
      <Choice name="Marché observé" value={venue ?? ALL} onChange={value => { change(VENUE_PARAM, isVenue(value) ? value : null); setLimit(PAGE); }}
        options={[{ value: ALL, label: "Tous les exchanges" }, ...VENUES.map(item => ({ value: item, label: VENUE_LABEL[item] }))]} />
      {ranking && prices && <span className="mk-rb-state" role="status" data-tone={ranking.tone !== "ok" ? ranking.tone : prices.tone}>{ranking.tone !== "ok" ? ranking.label : prices.old && !prices.missing && prices.recent ? plural(prices.old, "prix ancien", "prix anciens") : prices.label}</span>}
    </div>
    {state.kind === "loading" && <p className="mk-state" role="status">Lecture du classement…</p>}
    {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>{state.title}</strong><p>{state.detail}</p></div>}
    {state.kind === "ready" && state.interrupted && <p className="mk-rb-note" role="alert">Lecture interrompue, {state.interrupted} UTC.</p>}
    {partial && <p className="mk-rb-note" role="alert">{missing.length ? missing.join(", ") : `${doc.coverage.read} cryptos lues sur ${doc.coverage.contracts}`}. Des cryptos plus actives peuvent manquer.</p>}
    {doc && (rows.length ? <ul className="mk-rb-list" aria-label="Cryptos classées par activité inhabituelle">{shown.map(row =>
      <Row key={row.symbol} row={row} venue={venue} asOf={state.kind === "ready" ? state.asOf : 0} entries={passages.get(row.symbol) ?? []}
        open={row.symbol === selected} onToggle={() => change(PAIR_PARAM, row.symbol === selected ? null : row.symbol)} />)}</ul>
      : <p className="mk-state" role="status">{venue ? `Aucune crypto classée sur ${VENUE_LABEL[venue]}.` : "Aucune crypto ne remplit les conditions du classement."}</p>)}
    {more > 0 && <button type="button" className="mk-rb-fold" onClick={() => setLimit(limit + PAGE)}>Afficher la suite ({more})<Icon name="down" size={18} /></button>}
    {context.kind === "unavailable" && <p className="mk-rb-note">Historique indisponible : {context.detail}.</p>}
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
  </section>;
};
