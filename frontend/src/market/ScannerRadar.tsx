import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AssetLogo } from "./AssetLogo";
import { Choice } from "./Choice";
import { baseOf, multiple, nativeDecimal, pairLabel, plural, signedPct, utcTime } from "./format";
import { Icon } from "./icons";
import { MEO_PATH, microPath, PAIR_PARAM, validPair } from "./paths";
import { reasonLabel, type Observation, type RadarRow } from "./radarContract";
import { useMarketSources } from "./sources";
import { Sparkline } from "./Sparkline";

const SCROLL_KEY = "cat.market.scanner.scroll";
const LIMIT_KEY = "cat.market.scanner.limit";
/** Cartes montrées d'abord ; la suite, dans le même ordre, s'ouvre à la demande. */
const PAGE = 20;
const HIDE_KEY = "cat.market.scanner.hide-excluded";
const session = {
  get(key: string) { try { return sessionStorage.getItem(key); } catch { return null; } },
  set(key: string, value: string) { try { sessionStorage.setItem(key, value); } catch { /* stockage indisponible */ } },
};

function observationText(o: Observation | null): string {
  if (!o) return "—";
  const buy = o.kind !== "price_range" && o.side === "buy";
  switch (o.kind) {
    case "large_trades": return plural(o.count, buy ? "gros achat" : "grosse vente", buy ? "gros achats" : "grosses ventes");
    case "aggressor_share": return `${nativeDecimal(String(o.pct))}\u00a0% ${buy ? "d’achats agressifs" : "de ventes agressives"}`;
    case "price_range": return `Amplitude ${signedPct(o.pct).replace("+", "")}`;
  }
}

/** Au-delà de cet âge, le prix d'une carte est montré avec son heure. */
export const PRICE_FRESH_MS = 3 * 60_000;

const Card: React.FC<{ row: RadarRow; selected: boolean; onSelect: () => void; asOf: number }> = ({ row, selected, onSelect, asOf }) => {
  const change = row.change_pct;
  // Le signe affiché décide de la couleur : « 0,00 % » reste neutre.
  const text = change === null ? "—" : signedPct(change);
  const tone = text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
  const old = row.price && asOf - row.price.observed_ms > PRICE_FRESH_MS;
  return <li className="mk-card" data-selected={selected || undefined} data-testid={`radar-card-${row.symbol}`}>
    <button type="button" className="mk-card-main" aria-pressed={selected} onClick={onSelect}>
      <AssetLogo base={row.base} />
      <span className="mk-pair" data-long={row.base.length > 9 || undefined}><b>{row.base}/<wbr />{row.quote}</b><small>{row.quote}</small></span>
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
        </span>}
    </button>
    <Link className="mk-card-open" to={microPath(row.symbol)} onClick={onSelect} aria-label={`Ouvrir ${row.base}/${row.quote} en microstructure`}>
      <Icon name="right" size={16} stroke={3} /></Link>
  </li>;
};

export const ScannerRadar: React.FC = () => {
  const { demo, initialPair, useRadar } = useMarketSources();
  const state = useRadar();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [settings, setSettings] = useState(false);
  const [hideExcluded, setHideExcluded] = useState(() => session.get(HIDE_KEY) === "1");
  const doc = state.kind === "ready" ? state.doc : null;

  const asked = params.get(PAIR_PARAM);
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

  const rows = doc ? doc.rows.filter(row => !hideExcluded || row.status === "RANKED") : [];
  const hidden = doc ? doc.rows.length - rows.length : 0;
  const asOf = state.kind === "ready" ? state.asOf : 0;
  const [limit, setLimit] = useState(() => Math.max(PAGE, Number(session.get(LIMIT_KEY)) || 0));
  const more = rows.length - limit;
  const showMore = () => { setLimit(limit + PAGE); session.set(LIMIT_KEY, String(limit + PAGE)); };

  return <div className="mk-scanner" data-testid="scanner-radar">
    <div className="mk-toolbar">
      <Choice name="Marché observé" value="mexc-perp" className="mk-product" onChange={() => undefined} options={[
        { value: "mexc-perp", label: "MEXC · Perpétuels" },
        { value: "mexc-spot", label: "MEXC · Spot", unavailable: "Pas de volume sur 7 jours validé" },
      ]} />
      <Choice name="Durée de la fenêtre" value="15" className="mk-duration" onChange={() => undefined} options={[
        { value: "15", label: "15 min" },
        { value: "5", label: "5 min", unavailable: "Médiane non calculée" },
        { value: "60", label: "1 h", unavailable: "Médiane non calculée" },
      ]} />
    </div>
    <section className="mk-panel" aria-labelledby="mk-unusual">
      <div><h2 id="mk-unusual">Activité inhabituelle</h2><p>Volume des 15 min / médiane sur 7 jours</p></div>
      <button type="button" className="mk-settings-button" aria-label="Réglages du scanner" aria-expanded={settings} aria-controls="mk-settings"
        onClick={() => setSettings(!settings)}><Icon name="sliders" size={30} /></button>
      {settings && <div className="mk-settings" id="mk-settings">
        <label><input type="checkbox" checked={!hideExcluded} onChange={event => {
          setHideExcluded(!event.target.checked); session.set(HIDE_KEY, event.target.checked ? "0" : "1");
        }} /> Afficher les actifs hors classement</label>
        <p>×2 veut dire : deux fois le volume habituel d’un quart d’heure. Le dernier quart d’heure terminé est comparé à la médiane des 672 précédents.</p>
        <Link to={MEO_PATH}>Diagnostic du carnet (MEO)</Link>
      </div>}
    </section>
    {state.kind === "loading" && <p className="mk-state" role="status">Lecture du classement…</p>}
    {state.kind === "unavailable" && <div className="mk-state" role="status"><strong>{state.title}</strong><p>{state.detail}</p></div>}
    {state.kind === "ready" && state.interrupted && <p className="mk-interrupted" role="status"><Icon name="warning" size={18} />{state.interrupted}</p>}
    {doc && !demo && <p className="mk-period">Quart d’heure observé : <b>{utcTime(doc.window.start_ms)}–{utcTime(doc.window.end_ms)} UTC</b></p>}
    {doc && !demo && doc.coverage.read < doc.coverage.contracts && <div className="mk-partial" role="alert">
      <Icon name="warning" size={20} /><p><strong>Classement partiel</strong> {doc.coverage.read} contrats lus sur {doc.coverage.contracts}. Des actifs plus actifs peuvent manquer.</p></div>}
    {doc && (rows.length
      ? <><ul className="mk-cards" aria-label="Actifs classés par activité inhabituelle">{rows.slice(0, limit).map(row =>
        <Card key={row.symbol} row={row} asOf={asOf} selected={row.symbol === selected} onSelect={() => select(row.symbol)} />)}</ul>
        {more > 0 && <button type="button" className="mk-more" onClick={showMore}>Afficher la suite ({more})</button>}</>
      : <p className="mk-state" role="status">Aucun actif à afficher{hidden ? ` · ${hidden} hors classement masqué${hidden > 1 ? "s" : ""}` : ""}</p>)}
    {doc && <div className="mk-notes">
      {doc.rows.some(row => row.observation?.kind === "large_trades") && <p>Grosse exécution : top 1 % de l’actif sur 7 j</p>}
      {!demo && <p>{plural(doc.coverage.ranked, "actif classé", "actifs classés")} sur {doc.coverage.contracts} contrats crypto en USDT</p>}
      {demo && <p className="mk-info"><Icon name="info" size={16} />Données simulées · {utcTime(doc.window.end_ms)} UTC</p>}
    </div>}
    {doc && selected && <button type="button" className="mk-cta" onClick={() => { select(selected); navigate(microPath(selected)); }}>
      Voir {baseOf(selected)} en microstructure <Icon name="arrow" size={16} stroke={2.4} /><span className="mk-sr"> ({pairLabel(selected)})</span></button>}
  </div>;
};
