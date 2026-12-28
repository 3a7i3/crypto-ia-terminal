/** EX-MKT-24 · dérivés de tous les exchanges : un graphique (prix, bookmap, leviers), une lecture, une colonne à côté. */
import React, { useRef, useState } from "react";
import { baseOf, signedPct } from "../format";
import { Icon } from "../icons";
import { derivativesPath } from "../paths";
import { useSteady, useTape } from "./client";
import { TAPE_INTERVAL_LABEL, type DerivDoc, type RateKind } from "./contract";
import { DerivChart, dollars, LAYERS, type ChartControls, type Layers, type Pane } from "./DerivChart";
import { useFull } from "./Footprint";
import { Dom, Tape } from "./Instruments";
import { NBSP, num, Ready, ScopeBar, Segments, usd, useScope, useSetting, useWidth, type Scope } from "./ui";
import { isShared, SHARED, VENUE_LABEL } from "./venues";

const START: Layers = { bookmap: true, levers: false, real: false, exits: true, pane: true };
const SIDE_FROM = 860, SIDE = 316;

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

const RATES: [RateKind, string][] = [["PREDICTED", "Taux prévu, qui bouge jusqu’au paiement"], ["SETTLED", "Dernier taux réglé"], ["OBSERVED", "Taux observé, sans échéance connue"]];
const Venues: React.FC<{ doc: DerivDoc }> = ({ doc }) => <div className="mk-dv-venues" role="region" aria-label="Exchanges lus"><table><thead><tr><th scope="col">Exchange</th><th scope="col">Paris $</th><th scope="col">Coût estimé $/j</th><th scope="col">Sorties</th></tr></thead>
  <tbody>{doc.venues.map(row => <tr key={row.venue}><th scope="row">{VENUE_LABEL[row.venue]}{row.venue === "COINBASE" && <small>chez Deribit</small>}{isShared(row.venue) && <small>par Coinalyze</small>}</th><td>{usd(row.oi_usdt)}</td><td>{row.per_day_pct === null ? "—" : `${row.per_day_pct < 0 ? "\u2212" : ""}${num(Math.abs(dollars(row.per_day_pct)), 2)}`}</td>
    <td>{row.liquidations ? "lues" : row.venue === "HYPERLIQUID" ? "leviers" : "non publiées"}</td></tr>)}
    {doc.source === "ALL" && SHARED.filter(venue => !doc.venues.some(row => row.venue === venue)).map(venue => <tr key={venue} data-off><th scope="row">{VENUE_LABEL[venue]}</th><td colSpan={3}>refuse notre serveur (États-Unis)</td></tr>)}</tbody></table>
  <p className="mk-note">Estimation pour un long de 10 000{NBSP}$, si le taux connu ne changeait pas de la journée : ce n’est pas un montant payé. Négatif : il recevrait.{RATES.map(([kind, text]) => { const found = doc.venues.filter(row => row.rate_kind === kind); return found.length > 0 && <React.Fragment key={kind}> {text} : {found.map(row => VENUE_LABEL[row.venue]).join(", ")}.</React.Fragment>; })}{doc.venues.some(row => isShared(row.venue)) && <> Binance et Bybit, avec quelques minutes de retard : données de <a href="https://coinalyze.net" target="_blank" rel="noopener">Coinalyze</a>.</>}</p></div>;

const Lesson = () => <details className="mk-block mk-dv-lesson"><summary>Comprendre</summary><ol className="mk-deriv-lesson">
  <li><b>Pari ouvert.</b> Un pari à crédit sur le prix. Le long gagne si le prix monte, le short s’il baisse.</li>
  <li><b>Coût</b> (funding). Ce qu’un camp paie à l’autre pour garder son pari. Estimé ici par jour, pour 10 000{NBSP}$, avec le dernier taux connu. Le montant vraiment payé dépend du taux de chaque règlement.</li>
  <li><b>Sortie de force</b> (liquidation). La mise est presque perdue : l’exchange ferme le pari.</li>
  <li><b>Bookmap.</b> Les ordres en attente, à chaque prix, tous exchanges réunis. Plus la couleur tranche avec le fond, plus il y a d’argent. Chaque exchange ne montre qu’une partie de son carnet, près du prix.</li>
  <li><b>Leviers.</b> Bande pointillée : prix où des paris ×10 à ×100 seraient sortis de force. C’est une estimation, pas une mesure. Barre pleine : prix de liquidation réels des adresses lues sur Hyperliquid.</li>
  <li><b>CVD.</b> Achats moins ventes, additionnés au fil des bougies.</li></ol></details>;

const Side: React.FC<{ scope: Scope; doc: DerivDoc | null }> = ({ scope, doc }) => {
  const [view, setView] = useSetting("derives.cote", "dom");
  return <section className="mk-block in-block mk-dv-side" aria-label="À côté du graphique"><Segments label="À côté" value={view} options={[["dom", "Carnet"], ["tape", "Transactions"], ["venues", "Exchanges"]]} onChange={setView} />
    {view === "dom" ? <Dom scope={scope} /> : view === "tape" ? <Tape scope={scope} /> : doc ? <Venues doc={doc} /> : <p className="mk-state">Lecture…</p>}</section>;
};

export const Derivatives: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["ensemble"]), { full, height, toggle, root } = useFull(), page = useWidth(), inside = useWidth(), chart = useRef<ChartControls | null>(null);
  const [saved, setSaved] = useSetting<Partial<Layers>>("derives.fx", {}), layers = { ...START, ...saved }, flip = (name: keyof Layers) => setSaved({ ...saved, [name]: !layers[name] });
  const leverOn = layers.levers || layers.real, [pane, setPane] = useSetting<Pane>("derives.panneau", "flow"), [menu, setMenu] = useState(false);
  const ask = { symbol, source: scope.source, interval: scope.interval }, key = `${symbol}|${scope.source}|${scope.interval}`;
  const state = useSteady(useTape("derivatives", ask), key), past = useTape("history", ask), book = useSteady(useTape("bookmap", ask), key), doc = state.kind === "ready" ? state.doc : null;
  const wide = page.width >= SIDE_FROM;
  return <div data-testid="derivatives" ref={page.ref}><ScopeBar scope={scope} path={derivativesPath} />
    <div className="mk-dv-page" style={wide ? { gridTemplateColumns: `minmax(0, 1fr) ${SIDE}px` } : undefined}>
      <section className="mk-block fp-one-block" aria-label="Dérivés" ref={root} data-full={full || undefined}>
        {!full && doc && <Summary doc={doc} />}
        <div className="fp-bar"><button type="button" className="fp-fx" aria-expanded={menu} aria-label={`Indicateurs : ${LAYERS.filter(([name]) => layers[name]).length} affichés`} onClick={() => setMenu(!menu)}><i>fx</i><b>{LAYERS.filter(([name]) => layers[name]).length}</b></button>
          <button type="button" className="mk-dv-switch" aria-pressed={layers.bookmap} onClick={() => flip("bookmap")}>Bookmap</button>
          <button type="button" className="mk-dv-switch" aria-pressed={leverOn} onClick={() => setSaved({ ...saved, levers: !leverOn, real: !leverOn })}>Leviers</button>
          {full && inside.width >= 600 && <strong>{baseOf(symbol)} · {TAPE_INTERVAL_LABEL[scope.interval]}</strong>}
          <span><button type="button" className="fp-key" aria-label="Dézoomer" onClick={() => chart.current?.scale(1.4)}><Icon name="minus" /></button><button type="button" className="fp-key" aria-label="Zoomer" onClick={() => chart.current?.scale(0.7)}><Icon name="plus" /></button>
            <button type="button" className="fp-key" aria-label={full ? "Réduire" : "Plein écran"} aria-pressed={full} onClick={toggle}><Icon name={full ? "shrink" : "expand"} /></button></span></div>
        {menu && <><div className="fp-veil" onClick={() => setMenu(false)} /><div className="fp-tools mk-dv-tools" role="group" aria-label="Indicateurs">{LAYERS.map(([name, label]) => <label key={name}><input type="checkbox" checked={layers[name]} onChange={() => flip(name)} />{label}</label>)}</div></>}
        <div ref={inside.ref}><Ready state={state}>{found => <DerivChart key={key} doc={found} past={past} book={book.kind === "ready" ? book.doc : null} layers={layers} pane={pane} onPane={setPane} width={inside.width} height={full ? height - 48 : null} chart={chart} />}</Ready></div>
        {book.kind === "unavailable" && layers.bookmap && <p className="mk-gap" role="note">Bookmap indisponible : {book.detail}</p>}</section>
      <Side scope={scope} doc={doc} /></div>
    <Lesson /></div>;
};
