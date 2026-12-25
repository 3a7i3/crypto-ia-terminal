import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AssetLogo } from "./AssetLogo";
import { Choice } from "./Choice";
import { Excluded } from "./Excluded";
import { baseOf, multiple, nativeDecimal, pairLabel, plural, shortAmount, signedPct, utcTime } from "./format";
import { Freshness, incomplete, PRICE_FRESH_MS } from "./Freshness";
import { Icon } from "./icons";
import { FAVOURITES, MEO_PATH, microPath, PAIR_PARAM, validPair, VENUE_PARAM, VIEW_PARAM } from "./paths";
import { useLongPress } from "./longPress";
import { session } from "./session";
import { isVenue, reasonLabel, VENUE_LABEL, VENUES, type Observation, type RadarRow, type Venue } from "./radarContract";
import { useMarketSources } from "./sources";
import { Sparkline } from "./Sparkline";
import { useSetting } from "./tape/ui";

const SCROLL_KEY = "cat.market.scanner.scroll";
const LIMIT_KEY = "cat.market.scanner.limit";
/** Cartes montrées d'abord ; la suite, dans le même ordre, s'ouvre à la demande. */
const PAGE = 20;
const ALL = "tous";

function observationText(o: Observation | null): string {
  if (!o) return "—";
  const buy = o.kind !== "price_range" && o.side === "buy";
  switch (o.kind) {
    case "large_trades": return plural(o.count, buy ? "gros achat" : "grosse vente", buy ? "gros achats" : "grosses ventes");
    case "aggressor_share": return `${nativeDecimal(String(o.pct))}\u00a0% ${buy ? "d’achats agressifs" : "de ventes agressives"}`;
    case "price_range": return `Amplitude ${signedPct(o.pct).replace("+", "")}`;
  }
}

/** Montant abrégé ; l'appui long montre la valeur publiée, que les lecteurs d'écran lisent toujours. */
const Volume: React.FC<{ usdt: string; exact: boolean }> = ({ usdt, exact }) => {
  const full = `${nativeDecimal(usdt)}\u00a0USDT`;
  return <span className="mk-volume" title={full}>Volume 15 min <b aria-hidden="true">{exact ? full : `${shortAmount(Number(usdt))}\u00a0USDT`}</b><span className="mk-sr">{full}</span></span>;
};

/** Ligne publiée pour un seul exchange : son rang, son multiple et son volume. Le prix reste celui de l'exchange de référence. */
export function onVenue(rows: RadarRow[], venue: Venue): RadarRow[] {
  return rows.flatMap(row => {
    const part = row.venues.find(item => item.venue === venue);
    return part && part.rank !== null
      ? [{ ...row, rank: part.rank, multiple: part.multiple, volume_usdt: part.volume_usdt, usual_usdt: part.usual_usdt, median_7d_usdt: part.median_7d_usdt }] : [];
  }).sort((a, b) => a.rank! - b.rank!);
}

const share = (pct: number) => pct > 0 && pct < 1 ? "moins de 1\u00a0%" : `${Math.round(pct)}\u00a0%`;
/** Où la crypto s'échange. Le prix et la courbe viennent d'un seul exchange, nommé quand ce n'est pas le premier. */
const Where: React.FC<{ row: RadarRow; venue: Venue | null }> = ({ row, venue }) => {
  if (!row.lead || !row.venues.length) return null;
  const main = row.venues[0], lead = row.lead.venue, own = venue && row.venues.find(item => item.venue === venue);
  const place = own ? `${share(own.share_pct)} du volume des ${row.venues.length > 1 ? `${row.venues.length} exchanges` : "exchanges lus"}`
    : row.venues.length > 1 ? `Surtout ${VENUE_LABEL[main.venue]} ${share(main.share_pct)} · ${row.venues.length} exchanges` : `${VENUE_LABEL[main.venue]} seulement`;
  const detail = row.venues.map(item => `${VENUE_LABEL[item.venue]} ${share(item.share_pct)}`).join(", ");
  return <span className="mk-where" title={detail}>{place}{lead !== (venue ?? main.venue) && ` · prix ${VENUE_LABEL[lead]}`}</span>;
};

const Card: React.FC<{ row: RadarRow; venue: Venue | null; demo: boolean; selected: boolean; onSelect: () => void; asOf: number; starred: boolean; onStar?: () => void }> = ({ row, venue, demo, selected, onSelect, asOf, starred, onStar }) => {
  const change = row.change_pct;
  // Le signe affiché décide de la couleur : « 0,00 % » reste neutre.
  const text = change === null ? "—" : signedPct(change);
  const tone = text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
  const [exact, setExact] = useState(false);
  const press = useLongPress(() => setExact(!exact));
  const old = row.price && asOf - row.price.observed_ms > PRICE_FRESH_MS;
  return <li className="mk-card" data-selected={selected || undefined} data-testid={`radar-card-${row.symbol}`}>
    <button type="button" className="mk-card-main" aria-pressed={selected} onClick={() => { if (!press.consume()) onSelect(); }}
      {...(row.volume_usdt !== null ? press.handlers : {})}>
      {/* Les logos ont été vérifiés sur les contrats MEXC : sans contrat MEXC du même prix, la pastille. */}
      <AssetLogo base={row.base} logo={demo ? row.base : row.positions && baseOf(row.positions)} />
      <span className="mk-pair" data-long={row.base.length > 6 || undefined}><b>{row.base}/<wbr />{row.quote}</b><small>{row.quote}</small></span>
      <span className="mk-price">{row.price ? nativeDecimal(row.price.value) : "—"}{old && <small>à {utcTime(row.price!.observed_ms)}</small>}</span>
      {row.multiple === null || row.rank === null
        ? <span className="mk-multiple" data-none aria-label="Hors classement">—</span>
        : <span className="mk-multiple">{multiple(row.multiple)}</span>}
      {row.status === "EXCLUDED"
        ? <span className="mk-reason"><Icon name="warning" size={18} />{reasonLabel(row.reason)} · hors classement</span>
        : <span className="mk-facts">
          <Sparkline open={row.open} closes={row.closes} tone={tone} />
          <span className="mk-change" data-dir={tone}>{text}</span>
          <span className="mk-observation">{observationText(row.observation)}</span>
          {row.volume_usdt !== null && <Volume usdt={row.volume_usdt} exact={exact} />}
          <Where row={row} venue={venue} />
        </span>}
    </button>
    <Link className="mk-card-open" to={microPath(row.symbol)} onClick={onSelect} aria-label={`Ouvrir ${row.base}/${row.quote} en microstructure`}>
      <Icon name="right" size={16} stroke={3} /></Link>
    {onStar && <button type="button" className="mk-star" aria-pressed={starred} aria-label={`${row.base} en favori`} onClick={onStar}><Icon name="star" size={18} stroke={1.8} /></button>}
  </li>;
};

export const ScannerRadar: React.FC = () => {
  const { demo, initialPair, useRadar } = useMarketSources();
  const state = useRadar();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [settings, setSettings] = useState(false);
  const [favourites, setFavourites] = useSetting<string[]>("favoris", []);
  const [limit, setLimit] = useState(() => Math.max(PAGE, Number(session.get(LIMIT_KEY)) || 0));
  const doc = state.kind === "ready" ? state.doc : null;

  const asked = params.get(PAIR_PARAM);
  const askedVenue = params.get(VENUE_PARAM);
  const venue = !demo && isVenue(askedVenue) ? askedVenue : null;
  const choose = (value: string) => {
    setParams(previous => { const next = new URLSearchParams(previous); if (isVenue(value)) next.set(VENUE_PARAM, value); else next.delete(VENUE_PARAM); return next; }, { replace: true });
    setLimit(PAGE); session.set(LIMIT_KEY, String(PAGE));
  };
  // Sans choix explicite, la paire proposée est figée à la première lecture : un reclassement ne la change pas.
  const [suggested, setSuggested] = useState<string | null>(initialPair);
  const first = doc?.rows.find(row => row.rank !== null)?.symbol ?? null;
  useEffect(() => { if (!suggested && first) setSuggested(first); }, [suggested, first]);
  const selected = validPair(asked) ? asked : suggested;
  const select = (symbol: string) => setParams(previous => { const next = new URLSearchParams(previous); next.set(PAIR_PARAM, symbol); return next; }, { replace: true });

  // Retour Android ou onglet : la liste revient à la même hauteur, une fois les cartes présentes.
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

  // La démo garde sa carte hors classement, comme la maquette ; en réel, ces actifs ont leur section.
  const ranked = !doc ? [] : venue ? onVenue(doc.rows, venue) : doc.rows.filter(row => demo || row.status === "RANKED");
  const onlyStars = !demo && params.get(VIEW_PARAM) === FAVOURITES;
  const rows = onlyStars ? ranked.filter(row => favourites.includes(row.symbol)) : ranked;
  const excluded = doc && !demo && !venue && !onlyStars ? doc.rows.filter(row => row.status === "EXCLUDED") : [];
  const asOf = state.kind === "ready" ? state.asOf : 0;
  const more = rows.length - limit;
  const missing = doc && !demo ? incomplete(doc) : [];
  const showMore = () => { setLimit(limit + PAGE); session.set(LIMIT_KEY, String(limit + PAGE)); };

  return <div className="mk-scanner" data-testid="scanner-radar">
    <div className="mk-toolbar">
      <Choice name="Marché observé" value={venue ?? ALL} className="mk-product" onChange={choose} options={demo ? [{ value: ALL, label: "Perpétuels · démo" }] : [
        { value: ALL, label: "Tous les exchanges" },
        ...VENUES.map(item => ({ value: item, label: VENUE_LABEL[item] })),
        { value: "BINANCE", label: "Binance", unavailable: "N’envoie rien à notre serveur" },
        { value: "BYBIT", label: "Bybit", unavailable: "Refuse les serveurs aux États-Unis" },
      ]} />
      <Choice name="Durée de la fenêtre" value="15" className="mk-duration" onChange={() => undefined} options={[
        { value: "15", label: "15 min" },
        { value: "5", label: "5 min", unavailable: "Médiane non calculée" },
        { value: "60", label: "1 h", unavailable: "Médiane non calculée" },
      ]} />
    </div>
    <section className="mk-panel" aria-labelledby="mk-unusual">
      <div><h2 id="mk-unusual">Activité inhabituelle</h2><p>Volume des 15 min / habituel à cette heure</p></div>
      <button type="button" className="mk-settings-button" aria-label="Réglages du scanner" aria-expanded={settings} aria-controls="mk-settings"
        onClick={() => setSettings(!settings)}><Icon name="sliders" size={30} /></button>
      {settings && <div className="mk-settings" id="mk-settings">
        <p>×2 veut dire : deux fois le volume habituel de l’actif à cette heure de la journée. L’habitude est la médiane des 7 derniers jours, à la même heure, une heure avant et après comprises. Elle reste entre la moitié et le double de la médiane de toute la semaine.</p>
        <p>Univers : contrats perpétuels crypto en USDT. Les volumes de MEXC, OKX, Bitget, Gate, KuCoin et HTX sont additionnés. Binance et Bybit n’y sont pas : le serveur, aux États-Unis, ne reçoit pas leurs données.</p>
        <p>Le prix, la courbe et les bougies viennent de l’exchange où la crypto s’échange le plus d’habitude. Un exchange dont le prix s’en écarte de plus de 20&nbsp;% n’est pas compté.</p>
        <p>Un actif reste hors classement si son volume médian sur 7 jours est sous 10 000 USDT par quart d’heure.</p>
        <Link to={MEO_PATH}>Diagnostic du carnet (MEO)</Link>
      </div>}
    </section>
    {state.kind === "loading" && <p className="mk-state" role="status">Lecture du classement…</p>}
    {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>{state.title}</strong><p>{state.detail}</p></div>}
    {demo && state.kind === "ready" && state.interrupted && <p className="mk-interrupted" role="status"><Icon name="warning" size={18} />{state.interrupted}</p>}
    {state.kind === "ready" && !demo && <Freshness state={state} venue={venue} />}
    {doc && !demo && (doc.coverage.read < doc.coverage.contracts || missing.length > 0) && <div className="mk-partial" role="alert">
      <Icon name="warning" size={20} /><p><strong>Classement partiel</strong> {missing.length > 0 ? missing.join(", ") : `${doc.coverage.read} cryptos lues sur ${doc.coverage.contracts}`}. Des actifs plus actifs peuvent manquer.</p></div>}
    {doc && (rows.length
      ? <><ul className="mk-cards" aria-label="Actifs classés par activité inhabituelle">{rows.slice(0, limit).map(row =>
        <Card key={row.symbol} row={row} venue={venue} demo={demo} asOf={asOf} starred={favourites.includes(row.symbol)} onStar={demo ? undefined : () => setFavourites(favourites.includes(row.symbol) ? favourites.filter(item => item !== row.symbol) : [...favourites, row.symbol])} selected={row.symbol === selected} onSelect={() => select(row.symbol)} />)}</ul>
        {more > 0 && <button type="button" className="mk-more" onClick={showMore}>Afficher la suite des classés ({more})</button>}</>
      : <p className="mk-state" role="status">{onlyStars ? "Aucun favori dans ce classement. Touche l’étoile d’une crypto pour l’ajouter." : venue ? `Aucun actif classé sur ${VENUE_LABEL[venue]}.` : "Aucun actif ne remplit les conditions du classement."}</p>)}
    {excluded.length > 0 && <Excluded rows={excluded} />}
    {doc && demo && <div className="mk-notes">
      {doc.rows.some(row => row.observation?.kind === "large_trades") && <p>Grosse exécution : top 1 % de l’actif sur 7 j</p>}
      <p className="mk-info"><Icon name="info" size={16} />Données simulées · {utcTime(doc.window.end_ms)} UTC</p>
    </div>}
    {doc && selected && <button type="button" className="mk-cta" onClick={() => { select(selected); navigate(microPath(selected)); }}>
      Voir {baseOf(selected)} en microstructure <Icon name="arrow" size={16} stroke={2.4} /><span className="mk-sr"> ({pairLabel(selected)})</span></button>}
  </div>;
};
