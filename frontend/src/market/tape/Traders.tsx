import React, { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { baseOf, signedPct } from "../format";
import { Icon } from "../icons";
import { DEFAULT_PAIR, PAIR_PARAM, TRADERS_PATH, validPair } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import { TAPE_ASSETS, type TraderBand, type TraderCamp, type TraderCamps, type TraderEvent, type TraderRow, type TradersDoc, type Lean } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { FollowedBlock, FragileBlock, lever, Portfolio, PORTFOLIO_PARAM, short, Side, Star, useFollowed, type Followed } from "./Portfolios";
import { Drawer, signalOf, SplitGauge, Tile } from "./Signals";
import { TraderChart } from "./TraderChart";
import { Amount, Axis, Block, Chips, NBSP, num, px, Ready, ScopeBar, Segments, span, stamp, Table, usd, useScope, useSetting, useWidth } from "./ui";

/** Ce que l'on peut montrer, dans le même bloc. */
const PANELS = [["resume", "Signaux"], ["suivis", "Portefeuilles suivis"], ["bord", "Proches de la liquidation"], ["adresses", "Adresses"], ["graphique", "Graphique"], ["liquidations", "Liquidations"], ["entrees", "Prix d’entrée"]] as const;
type Panel = (typeof PANELS)[number][0];
const START: Record<Panel, boolean> = { suivis: true, bord: true, resume: true, graphique: false, adresses: true, liquidations: false, entrees: false };
const EVENTS: Record<TraderEvent, string> = { open: "Ouverture", increase: "Augmentation", reduce: "Réduction", flip: "Inversion", close: "Fermeture" };
const WHO: Record<string, string> = { all: "Toutes", winners: "Gagnantes sur 30 jours", losers: "Perdantes sur 30 jours", slow: "Rythme calme", fast: "Rythme rapide" };
const EMPTY = { address: "", side: "all", who: "all", event: "all", min_usd: "", min_quantity: "", min_leverage: "", max_distance: "", min_pnl: "", max_pnl: "" };
type Filters = typeof EMPTY;
const NUMBERS: [keyof Filters, string][] = [["min_usd", "Position min. $"], ["min_quantity", "Quantité min."], ["min_leverage", "Levier réglé min."], ["max_distance", "Liquidation à % max."], ["min_pnl", "En cours min. $"], ["max_pnl", "En cours max. $"]];
const people = (count: number) => `${count} adresse${count > 1 ? "s" : ""}`;
const Away: React.FC<{ row: TraderRow }> = ({ row }) => row.distance_pct === null ? <span>—</span> : Math.abs(row.distance_pct) >= 1000 ? <span>très loin</span> : <span data-near={Math.abs(row.distance_pct) <= 5 || undefined}>{signedPct(row.distance_pct, 1)}</span>;
const liquidation = (row: TraderRow) => row.side === null ? "—" : row.liquidation === null ? "aucune" : px(row.liquidation);
const Move: React.FC<{ row: TraderRow; now: number }> = ({ row, now }) => row.event ? <>{EVENTS[row.event[0]]}{row.event[2] !== null && <> <Amount value={row.event[2]} /></>} · {stamp(row.event[1], now)}</> : <span>—</span>;

const FiltersBar: React.FC<{ value: Filters; onChange: (value: Filters) => void }> = ({ value, onChange }) => {
  const set = (name: keyof Filters, next: string) => onChange({ ...value, [name]: next }), used = Object.keys(EMPTY).filter(name => value[name as keyof Filters] !== EMPTY[name as keyof Filters]).length;
  const choice = (name: keyof Filters, label: string, options: Record<string, string>) => <label>{label}<select value={value[name]} onChange={event => set(name, event.target.value)}>{Object.entries(options).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>;
  return <details className="mk-tools"><summary>Filtres{used > 0 && ` (${used})`}</summary><div className="mk-filters">
    <label>Adresse<input type="search" maxLength={42} defaultValue={value.address} key={`a${used}`} placeholder="0x…" onBlur={event => /^[0-9a-fx]*$/i.test(event.target.value.trim()) ? set("address", event.target.value.trim()) : event.target.value = value.address} /></label>
    {choice("side", "Sens", { all: "Tous", long: "Long", short: "Short" })}{choice("who", "Groupe", WHO)}{choice("event", "Dernier mouvement", { all: "Tous", ...EVENTS })}
    {NUMBERS.map(([name, label]) => <label key={name}>{label}<input type="number" inputMode="decimal" defaultValue={value[name]} key={`${name}${used}`} onBlur={event => { if (event.target.value !== value[name]) set(name, event.target.value !== "" && (name.endsWith("pnl") || Number(event.target.value) >= 0) ? event.target.value : ""); }} /></label>)}
    {used > 0 && <button type="button" className="mk-link" onClick={() => onChange(EMPTY)}>Tout effacer</button>}</div></details>;
};

const Row: React.FC<{ question: string; answer: React.ReactNode; gauge?: React.ReactNode; detail: React.ReactNode }> = ({ question, answer, gauge, detail }) =>
  <section className="mk-deriv-row" aria-label={question}><h4>{question}</h4><b>{answer}</b>{gauge}<p className="mk-note">{detail}</p></section>;
const Share: React.FC<{ pct: number }> = ({ pct }) => <div className="mk-deriv-split mk-trader-split" aria-hidden="true"><i style={{ width: `${pct}%` }} /></div>;
const Money: React.FC<{ value: number; up: boolean; children: React.ReactNode }> = ({ value, up, children }) => <b className="mk-change" data-dir={up ? "up" : "down"}>{usd(value)}{NBSP}$ {children}</b>;
const sideOf = (lean: Lean) => lean === null ? "Personne" : lean > 0 ? "Surtout long" : lean < 0 ? "Surtout short" : "Partagées";
const HOURS = [["1", "1 h"], ["4", "4 h"], ["24", "24 h"]] as const;

const Summary: React.FC<{ doc: TradersDoc }> = ({ doc }) => {
  const { camps, groups, near, read_pct: read } = doc, spans = doc.flows?.spans, longest = [...HOURS].reverse().find(([key]) => key !== "24" && spans?.[key]), flow = longest ? spans![longest[0]]! : null, pushed = flow && flow.lean;
  const { count, long_pct: pct, long_count_pct: long, largest_pct: big } = camps;
  const said = camps.lean === null ? "Aucune position lue sur cette crypto" : camps.lean > 0 ? "Ces adresses sont surtout long : elles gagnent si le prix monte" : camps.lean < 0 ? "Ces adresses sont surtout short : elles gagnent si le prix baisse" : "Ces adresses sont partagées entre hausse et baisse";
  const doing = !flow ? "Le relevé de leurs mouvements commence : il faut une heure pour lire une tendance." : pushed === null ? `Elles n’ont pas bougé depuis ${longest![1]}.` : pushed > 0 ? `Depuis ${longest![1]}, elles achètent plus qu’elles ne vendent.` : pushed < 0 ? `Depuis ${longest![1]}, elles vendent plus qu’elles n’achètent.` : `Depuis ${longest![1]}, elles achètent et vendent presque autant.`;
  const camp = (name: string, row: TraderCamp) => row.count > 0 && <span className="mk-trader-line">{name} : entrée moyenne <b>{px(row.entry)}</b>, <Amount value={row.pnl} unit={`${NBSP}$`} />, {row.winning} sur {row.count} en gain</span>;
  const group = (name: string, row: TraderCamps) => <span className="mk-trader-line">{name} : <b>{sideOf(row.lean).toLowerCase()}</b>{row.long_pct !== null && ` (${Math.round(row.long_pct)}${NBSP}% long, ${people(row.count)})`}</span>;
  return <><div className="mk-deriv-now"><small>{people(count)} lue{count > 1 ? "s" : ""} sur Hyperliquid</small><h3>{said}</h3><p>{doing}</p></div>
    {pct !== null && <div className="mk-deriv-rows">
      <Row question="De quel côté sont-elles ?" answer={<>{Math.round(pct)}{NBSP}% long, {100 - Math.round(pct)}{NBSP}% short</>} gauge={<Share pct={pct} />}
        detail={<><Money value={camps.long.usd} up>de longs</Money>, <Money value={camps.short.usd} up={false}>de shorts</Money>. En nombre : {Math.round(long!)}{NBSP}% sont long.{big! > 25 && <> Une seule adresse pèse {Math.round(big!)}{NBSP}% du total.</>}</>} />
      <Row question="Que font-elles en ce moment ?" answer={!flow ? "Pas encore assez de relevés" : pushed === null ? "Rien" : pushed > 0 ? "Elles achètent" : pushed < 0 ? "Elles vendent" : "Autant d’achats que de ventes"}
        detail={HOURS.map(([key, name]) => { const value = spans?.[key]; return <span className="mk-trader-line" key={key}>{name} : {value ? <><Amount value={value.net} unit={`${NBSP}$`} /> net{value.moves > 0 && <>, dont <Amount value={value.slow_net} unit={`${NBSP}$`} /> sans les plus rapides</>}</> : "à venir"}</span>; })} />
      <Row question="Qui gagne en ce moment ?" answer={camps.long.pnl > 0 === camps.short.pnl > 0 ? camps.long.pnl > 0 ? "Les deux camps" : "Aucun des deux camps" : camps.long.pnl > 0 ? "Les longs" : "Les shorts"} detail={<>{camp("Longs", camps.long)}{camp("Shorts", camps.short)}</>} />
      <Row question="Que font les gagnantes du mois ?" answer={groups.winners.long_pct === null ? "Pas encore lu" : sideOf(groups.winners.lean)}
        detail={<>{group("Gagnantes sur 30 jours", groups.winners)}{group("Perdantes sur 30 jours", groups.losers)}{groups.unknown > 0 && <span className="mk-trader-line">{people(groups.unknown)} au résultat pas encore lu.</span>}</>} />
      <Row question={`Que se passe-t-il si le prix bouge de ${near.pct} % ?`} answer={near.lean === null ? "Aucune liquidation" : near.lean > 0 ? "Surtout des longs touchés, à la baisse" : near.lean < 0 ? "Surtout des shorts touchés, à la hausse" : "Autant des deux côtés"}
        detail={<>S’il baisse, <Money value={near.long} up={false}>de longs</Money> liquidés. S’il monte, <Money value={near.short} up>de shorts</Money>. Parmi ces adresses seulement.</>} />
      <Row question="Est-ce une bonne vue du marché ?" answer={read.long === null || read.short === null ? "Part inconnue" : `${num(read.long, 0)}${NBSP}% des longs, ${num(read.short, 0)}${NBSP}% des shorts`}
        detail={<>Part de tous les paris ouverts sur Hyperliquid{doc.open_interest_usd !== null && ` (${usd(doc.open_interest_usd)}${NBSP}$)`}. Le reste n’est pas lu : pour chaque long, il y a un short en face.</>} />
    </div>}</>;
};

/** L’écran principal : quatre constats, chacun un badge, une jauge et un chiffre. */
const Glance: React.FC<{ doc: TradersDoc }> = ({ doc }) => {
  const { signals, near, read_pct: read } = doc, [bias, flow, winners, risk] = (["bias", "flow", "winners", "exposure"] as const).map(key => signalOf(signals, key));
  const share = (value: number | null) => value === null ? "—" : `${Math.round(value)}${NBSP}% long, ${100 - Math.round(value)}${NBSP}% short`, touched = near.long + near.short;
  return <Block title={`Signaux ${baseOf(doc.symbol)}`}><div className="mk-tiles">
    {bias && <Tile title="Positions" signal={bias} gauge={<SplitGauge pct={bias.value} label="Longs contre shorts" />}>{share(bias.value)}</Tile>}
    {flow && <Tile title={flow.hours ? `Mouvements, ${flow.hours} h` : "Mouvements"} signal={flow} gauge={<SplitGauge pct={flow.value} label="Achats contre ventes" />}>{flow.state === "unknown" ? "Il faut une heure de relevés" : <><Amount value={flow.net_usd ?? null} unit={`${NBSP}$`} /> net</>}</Tile>}
    {winners && <Tile title="Gagnantes du mois" signal={winners} gauge={<SplitGauge pct={winners.value} label="Longs contre shorts chez les gagnantes" />}>{winners.count ? people(winners.count) : "—"}</Tile>}
    {risk && <Tile title="Liquidations" signal={risk} gauge={<SplitGauge pct={touched ? 100 * near.long / touched : null} label={`Longs contre shorts à moins de ${near.pct} %`} />}>{touched ? <>{usd(touched)}{NBSP}$ à moins de {near.pct}{NBSP}%</> : "Aucune à moins de 5 %"}</Tile>}
  </div>
    {read.long !== null && read.short !== null && <p className="mk-note">Vue partielle : {num(read.long, 0)}{NBSP}% des longs et {num(read.short, 0)}{NBSP}% des shorts d’Hyperliquid.</p>}
    <Drawer title="Analyse détaillée"><Summary doc={doc} /><h4>Comprendre ces signaux</h4><Lesson doc={doc} /></Drawer></Block>;
};

const Entries: React.FC<{ doc: TradersDoc }> = ({ doc }) => {
  const { ref, width } = useWidth(), height = width < 700 ? 340 : 420, histogram = width < 700 ? 64 : 130, map = doc.entries, frame = map && frameOf(doc.bars, width - histogram, height, 0, map);
  const most = map ? Math.max(1, ...map.long.map((value, q) => value + map.short[q])) : 1, size = map ? height / map.long.length : 0;
  const zones = (side: "long" | "short") => { const top = Math.max(1, ...doc.zones[side].map(row => row[1])); return <><h4>{side === "long" ? "Longs" : "Shorts"}</h4>{doc.zones[side].length ? doc.zones[side].map(([price, amount, count]) => <div className="mk-ladder" key={price}><span>{px(price)}</span><i data-side={side === "long" ? "buy" : "sell"} style={{ width: `${100 * amount / top}%` }} /><b>{usd(amount)} $<small> {count} adr.</small></b></div>) : <p className="mk-note">Aucune position.</p>}</>; };
  return <Block title="Où les positions ont été ouvertes" note="Bandes : prix d’entrée moyen des adresses lues. Plus c’est marqué, plus le montant est gros. Vert : longs dominants. Rouge : shorts.">
    <div ref={ref} className="mk-invert mk-plot">{map && frame ? <svg width={width} height={height} role="img" aria-label="Bougies et prix d’entrée des positions">
      {map.long.map((long, q) => { const all = long + map.short[q]; if (!all) return null; const top = height - (q + 1) * size, wide = (histogram - 8) * all / most, part = long / all;
        return <g key={q}><rect x={0} y={top} width={frame.plot} height={size} fill={part >= 0.5 ? "var(--mk-up)" : "var(--mk-down)"} opacity={0.08 + 0.3 * all / most} /><rect x={width - histogram + 6} y={top + 1} width={wide * part} height={size - 2} fill="var(--mk-up)" /><rect x={width - histogram + 6 + wide * part} y={top + 1} width={wide * (1 - part)} height={size - 2} fill="var(--mk-down)" /></g>; })}
      <PriceFrame bars={doc.bars} frame={frame} width={width - histogram} height={height} /></svg> : <p className="mk-state">Aucune transaction lue sur cette période.</p>}</div>
    {frame && <Axis width={frame.plot} from={doc.bars[0].at} to={doc.end_ms} now={doc.served_ms} />}
    {map && map.outside > 0 && <p className="mk-note">{map.outside} position{map.outside > 1 ? "s" : ""} hors de ces prix : {usd(map.above)} $ ouverts plus haut, {usd(map.below)} $ plus bas.</p>}
    <p className="mk-note">Bougies de {VENUE_LABEL[doc.reference]}, entrées d’Hyperliquid : les deux prix peuvent différer un peu.</p>
    <h4>Plus grosses zones d’entrée, par tranches de 0,5 % du prix</h4>{zones("long")}{zones("short")}</Block>;
};

const Bands: React.FC<{ doc: TradersDoc }> = ({ doc }) => {
  const most = Math.max(1, ...doc.bands.map(band => band.usd));
  const line = (band: TraderBand) => <div className="mk-ladder mk-liquid" key={`${band.side}${band.from_pct}`}><span>{band.from_pct ? `${band.side > 0 ? "+" : "−"}${band.from_pct}${band.to_pct === null ? " % et plus" : ` à ${band.to_pct} %`}` : `moins de ${band.to_pct} %`}<small>{band.far === null ? `${band.side > 0 ? "dès" : "sous"} ${px(band.near)}` : `${px(band.near)} – ${px(band.far)}`}</small></span><i data-side={band.side > 0 ? "buy" : "sell"} style={{ width: `${100 * band.usd / most}%` }} /><b>{usd(band.usd)} $<small> {band.count} adr.</small></b></div>;
  return <Block title="Où elles seraient liquidées" note="Au-dessus du prix : des shorts, si le prix monte. En dessous : des longs, s’il baisse. Une tranche absente ne contient aucune adresse lue.">
    {doc.bands.filter(band => band.side > 0).map(line)}<p className="mk-now">Prix actuel {px(doc.price)} $</p>{doc.bands.filter(band => band.side < 0).map(line)}
    {doc.unliquidated > 0 && <p className="mk-note">{doc.unliquidated} position{doc.unliquidated > 1 ? "s" : ""} sans prix de liquidation : le compte les couvre largement.</p>}
    <p className="mk-note">Prix publiés par Hyperliquid. La marge à garder est d’au moins {num(doc.maintenance_pct, 2)} % sur cette crypto, davantage pour les très grosses positions.</p></Block>;
};

type ListProps = { label: string; rows: TraderRow[]; doc: TradersDoc; followed: Followed; open: (address: string) => void; empty: string };
const Positions: React.FC<ListProps> = ({ label, rows, doc, followed, open, empty }) =>
  <Table label={label} head={["Adresse", "Sens", "Position $", "En cours $", "30 jours $", "Dernier mouvement UTC", "Entrée $", "Liquidation $", "Distance", "Levier réel"]} empty={empty}
    rows={rows.map(item => [<span className="mk-pair"><Star address={item.address} followed={followed} /><button type="button" className="mk-link" onClick={() => open(item.address)}>{followed.nameOf(item.address)}</button></span>,
      <Side side={item.side} />, item.side ? usd(item.usd) : "—", <Amount value={item.pnl} />, <Amount value={item.record?.month ?? null} />, <Move row={item} now={doc.served_ms} />, px(item.entry), liquidation(item), <Away row={item} />, lever(item.real_leverage)])} />;

const SORTS: [string, string][] = [["usd", "Taille"], ["event", "Mouvement"], ["near", "Liquidation"]];
/** Lignes montrées avant d’ouvrir la liste. */
const FEW = 10, LAST = Number.MAX_VALUE;
const rankOf: Record<string, (row: TraderRow) => number> = { usd: row => -row.usd, event: row => row.event ? -row.event[1] : LAST, near: row => row.distance_pct === null ? LAST : Math.abs(row.distance_pct) };
const Addresses: React.FC<Omit<ListProps, "label" | "rows" | "empty"> & { filters: Filters; setFilters: (value: Filters) => void; own: boolean; setOwn: (value: boolean) => void }> = ({ doc, followed, open, filters, setFilters, own, setOwn }) => {
  const { watched } = followed;
  const [sort, setSort] = useState("usd"), [all, setAll] = useState(false), mine = (own ? doc.rows.filter(row => watched.includes(row.address)) : [...doc.rows]).sort((a, b) => rankOf[sort](a) - rankOf[sort](b));
  const rows = mine.filter(row => row.side !== null), closed = mine.filter(row => row.side === null), lost = own ? watched.filter(address => !doc.rows.some(item => item.address === address)) : [], shared = { doc, followed, open };
  return <Block title="Adresses">
    <Segments label="Liste" value={own ? "own" : "all"} options={[["all", "Toutes"], ["own", "Suivies"]]} onChange={value => setOwn(value === "own")} />
    <Segments label="Ordre" value={sort} options={SORTS} onChange={setSort} />
    {!own && <FiltersBar value={filters} onChange={setFilters} />}
    {(rows.length > 0 || !closed.length) && <Positions label="Positions par adresse" rows={rows.slice(0, all ? 100 : FEW)} {...shared} empty={own ? "Aucune adresse suivie n’a de position sur cette crypto." : "Aucune position avec ces filtres."} />}
    {rows.length > FEW && <button type="button" className="mk-link" onClick={() => setAll(!all)}>{all ? `Voir seulement les ${FEW} premières` : rows.length > 100 ? `Voir les 100 premières sur ${rows.length}` : `Voir les ${rows.length} adresses`}</button>}
    {closed.length > 0 && <details className="mk-tools" open={!rows.length || undefined}><summary>Fermées depuis moins d’un jour ({closed.length})</summary><Positions label="Positions fermées" rows={closed.slice(0, 100)} {...shared} empty="" />
      <p className="mk-note">Une adresse qui a tout fermé quitte la liste quand elle est pleine.</p></details>}
    {lost.length > 0 && <p className="mk-note">Sans position lue sur {baseOf(doc.symbol)} : {lost.map(short).join(", ")}.</p>}</Block>;
};

const Lesson: React.FC<{ doc: TradersDoc }> = ({ doc }) => <><ol className="mk-deriv-lesson">
  <li><b>D’où viennent ces adresses ?</b> Hyperliquid est un exchange où chaque compte est public. Le serveur repère les adresses qui échangent une des dix cryptos et garde les 400 plus grosses. Ici, il faut au moins {usd(doc.smallest_usd)}{NBSP}$ de position pour entrer dans la liste.</li>
  <li><b>Une adresse n’est pas forcément un pari.</b> Un compte short ici peut posséder la même crypto ailleurs. Il se protège, il ne mise pas sur la baisse.</li>
  <li><b>Les plus rapides.</b> Elles échangent en un mois au moins {num(doc.fast_from, 0)} fois la valeur de leurs positions, soit une fois par jour. Leurs achats et ventes durent peu. C’est pourquoi le total est aussi donné sans elles.</li>
  <li><b>Levier réel.</b> Toutes les positions du compte, divisées par son argent. Le levier réglé n’est qu’un plafond, souvent bien plus haut.</li>
  <li><b>Ce que cela ne dit pas.</b> Rien ne prouve encore que ces adresses annoncent le prix. Les mouvements sont gardés 60 jours, justement pour le mesurer.</li></ol>
  <p className="mk-note">Un camp est donné à partir de 60 % d’un côté, « Partagé » sinon. Liquidations : « À surveiller » quand 1 % des montants lus est à 5 % ou moins de sa liquidation, « Risque fort » quand il est à 2 % ou moins.</p></>;

export const Traders: React.FC = () => {
  const [params, setParams] = useSearchParams(), asked = params.get(PAIR_PARAM), symbol = validPair(asked) ? asked : DEFAULT_PAIR, scope = useScope(symbol, ["ensemble"]);
  const wallet = params.get(PORTFOLIO_PARAM), address = wallet && /^0x[0-9a-f]{40}$/.test(wallet) ? wallet : null, followed = useFollowed();
  const [filters, setFilters] = useState<Filters>(EMPTY), [own, setOwn] = useState(false), [menu, setMenu] = useState(false), [saved, setSaved] = useSetting<Partial<Record<Panel, boolean>>>("traders.blocs", {}), on = { ...START, ...saved };
  const query = own ? {} : Object.fromEntries(Object.entries(filters).filter(([name, value]) => value !== EMPTY[name as keyof Filters]));
  const state = useSteady(useTape("traders", address ? null : { symbol, interval: scope.interval, ...query }), `${symbol}|${scope.interval}`), past = useTape("history", !address && on.graphique ? { symbol, source: "ALL", interval: scope.interval } : null);
  // Une vraie étape de navigation : le bouton Retour ramène à la liste.
  const open = (next: string | null) => { setParams(previous => { const query = new URLSearchParams(previous); if (next) query.set(PORTFOLIO_PARAM, next); else query.delete(PORTFOLIO_PARAM); return query; }); window.scrollTo?.(0, 0); };
  return <div data-testid="traders"><ScopeBar scope={scope} path={() => TRADERS_PATH} assets={TAPE_ASSETS} venues={false} interval={!address} pick={next => setParams(previous => { const query = new URLSearchParams(previous); query.set(PAIR_PARAM, next); return query; }, { replace: true })} />
    {address ? <Portfolio {...{ address, symbol, followed, open }} /> : <section className="mk-block fp-one-block" aria-label="Traders">
      <button type="button" className="fp-menu" aria-expanded={menu} onClick={() => setMenu(!menu)}><span><b>Affichage</b><small>{PANELS.filter(([key]) => on[key]).map(([, name]) => name).join(" + ") || "Rien"}</small></span><Icon name="down" size={16} stroke={2.4} /></button>
      {menu && <div className="fp-choices"><Chips title="Ajouter ou retirer" items={PANELS} on={on} toggle={key => setSaved({ ...on, [key]: !on[key as Panel] })} /></div>}
      {on.resume && state.kind === "ready" && <Glance doc={state.doc} />}
      {on.suivis && <FollowedBlock {...{ symbol, followed, open }} />}
      <Ready state={state}>{doc => <>{doc.stale && <p className="mk-gap" role="status">La lecture d’Hyperliquid est arrêtée. Dernière lecture : {stamp(doc.read_ms, doc.served_ms)} UTC.</p>}
        {on.bord && <FragileBlock {...{ doc, followed, open }} />}
        {on.adresses && <Addresses {...{ doc, followed, open, filters, setFilters, own, setOwn }} />}
        {on.graphique && <TraderChart key={`${doc.symbol}|${doc.interval}`} doc={doc} past={past} />}
        {on.liquidations && <Bands doc={doc} />}{on.entrees && <Entries doc={doc} />}
        <p className="mk-note mk-pad">Source : Hyperliquid, données publiques, contrats perpétuels. {people(doc.read_accounts)} suivies sur les dix cryptos{doc.oldest_ms !== null && `, relues au plus tard il y a ${span(Math.max(60_000, doc.served_ms - doc.oldest_ms))}`}.</p></>}</Ready>
    </section>}</div>;
};
