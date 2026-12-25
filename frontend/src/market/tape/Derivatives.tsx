import React, { useEffect, useRef } from "react";
import { signedPct } from "../format";
import { derivativesPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { DerivBar, DerivDoc } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { Axis, Block, clock, Gaps, names, num, Pct, px, Ready, ScopeBar, Segments, span, stamp, SubTabs, Table, usd, useScope, useSetting, useWidth } from "./ui";

const VIEWS: [string, string][] = [["ensemble", "Vue d’ensemble"], ["positions", "Positions ouvertes"], ["financement", "Financement"], ["liquidations", "Liquidations"]];
const CASES = [
  [1, 1, "Hausse soutenue", "De nouvelles positions s’ouvrent pendant que le prix monte."], [1, -1, "Baisse soutenue", "De nouvelles positions s’ouvrent pendant que le prix baisse."],
  [-1, 1, "Hausse par fermetures", "Des positions se ferment pendant que le prix monte. Souvent des shorts qui sortent."], [-1, -1, "Baisse par fermetures", "Des positions se ferment pendant que le prix baisse. Souvent des longs qui sortent."],
] as const;
const caseOf = (doc: DerivDoc) => doc.oi.window_pct === null || doc.price_change_pct === null ? null : CASES.find(item => item[0] === (doc.oi.window_pct! >= 0 ? 1 : -1) && item[1] === (doc.price_change_pct! >= 0 ? 1 : -1))!;
const payer = (rate: number) => rate > 0 ? "Les longs paient les shorts" : rate < 0 ? "Les shorts paient les longs" : "Personne ne paie";
/** % par jour → dollars par jour pour 10 000 $ de position. */
const dollars = (rate: number) => rate * 100;
const signed = (value: number, digits: number) => signedPct(value, digits).replace(/\u00a0%$/, "");
const lengthOf = (doc: DerivDoc) => span(doc.end_ms - doc.bars[0].at);
const Waiting = () => <p className="mk-note">Pas encore assez de relevés pour comparer. Ils s’accumulent depuis l’installation, un toutes les cinq minutes.</p>;

const DerivChart: React.FC<{ doc: DerivDoc; liquidations?: boolean }> = ({ doc, liquidations = false }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 190 : 250, O = 76, L = liquidations ? 72 : 0, height = P + 20 + O + (L ? 20 + L : 0);
  const { bars } = doc, frame = frameOf(bars, width, P);
  const held = bars.map(bar => bar.oi_usdt), known = held.filter((value): value is number => value !== null), low = Math.min(...known), high = Math.max(...known);
  const oiY = (value: number) => P + 20 + O - 5 - (value - low) / (high - low || 1) * (O - 12);
  const base = P + 20 + O + 20 + L / 2, biggest = Math.max(1, ...bars.flatMap(bar => [bar.long_liq, bar.short_liq]));
  let pen = false;
  const path = frame ? held.map((value, i) => { if (value === null) { pen = false; return ""; } const step = `${pen ? "L" : "M"}${((i + 0.5) * frame.slot).toFixed(1)} ${oiY(value).toFixed(1)}`; pen = true; return step; }).join("") : "";
  return <><div ref={ref} className="mk-invert mk-plot">{!frame ? <p className="mk-state">Aucune transaction lue sur cette période.</p> :
    <svg width={width} height={height} role="img" aria-label={`Prix, positions ouvertes${liquidations ? " et liquidations" : ""}`}>
      <PriceFrame bars={bars} frame={frame} width={width} height={P} />
      <path d={`M0 ${P + 5}H${width}`} className="mk-grid" /><text x="4" y={P + 19} className="mk-tick">Positions ouvertes</text>
      {known.length ? <><path d={path} fill="none" stroke="var(--mk-accent)" strokeWidth="2.2" strokeLinecap="round" /><text x={width - 3} y={oiY(high) + 9} textAnchor="end" className="mk-tick">{usd(high)}</text>{high > low && <text x={width - 3} y={oiY(low)} textAnchor="end" className="mk-tick">{usd(low)}</text>}</>
        : <text x="4" y={P + 50} className="mk-tick">aucun relevé sur cette période</text>}
      {liquidations && <><path d={`M0 ${P + 20 + O + 5}H${width}`} className="mk-grid" /><text x="4" y={P + 20 + O + 19} className="mk-tick">Liquidations</text><path d={`M0 ${base}H${frame.plot}`} className="mk-axis" opacity=".5" />
        {bars.map((bar: DerivBar, i) => <g key={bar.at}><rect x={(i + 0.15) * frame.slot} width={frame.slot * 0.7} y={base - (L / 2 - 4) * bar.short_liq / biggest} height={(L / 2 - 4) * bar.short_liq / biggest} fill="var(--mk-up)" />
          <rect x={(i + 0.15) * frame.slot} width={frame.slot * 0.7} y={base} height={(L / 2 - 4) * bar.long_liq / biggest} fill="var(--mk-down)" /></g>)}
        <text x={width - 3} y={base - 10} textAnchor="end" className="mk-tick">shorts</text><text x={width - 3} y={base + 19} textAnchor="end" className="mk-tick">longs</text></>}
    </svg>}</div>{frame && <Axis width={frame.plot} from={bars[0].at} to={doc.end_ms} now={doc.served_ms} />}
    <Gaps venues={[...new Set(bars.flatMap(bar => bar.gaps))].filter(venue => venue === doc.reference)} what="Prix" /></>;
};

type Go = (view: string) => void;
const Home: React.FC<{ doc: DerivDoc; go: Go }> = ({ doc, go }) => {
  const reading = caseOf(doc), rate = doc.funding.per_day_pct, { long, short, known, venues } = doc.liquidations, length = lengthOf(doc);
  const box = (question: string, answer: React.ReactNode, detail: React.ReactNode, why: string, view: string) => <Block title={question}><b className="mk-big">{answer}</b><p>{detail}</p><p className="mk-note">{why}</p><button type="button" className="mk-link" onClick={() => go(view)}>Voir le détail →</button></Block>;
  return <><Block title={`En clair, sur ${length}`} note="Dérivés : les paris à crédit. Un long gagne si le prix monte, un short s’il baisse.">
    <p className="mk-lead">{reading ? `${reading[3]} ` : ""}{rate !== null && `${payer(rate)}. `}{known && long !== short && `Il y a eu plus de ${long > short ? "longs" : "shorts"} liquidés que de ${long > short ? "shorts" : "longs"}${venues.length ? ` sur ${names(venues)}` : ""}.`}</p>
    {!reading && <Waiting />}<DerivChart doc={doc} liquidations /></Block>
    <div className="mk-panels">
      {box("Combien d’argent est engagé ?", doc.oi.usdt === null ? "Pas encore lu" : `${usd(doc.oi.usdt)} $`, doc.oi.window_pct === null ? "Variation pas encore connue" : <><Pct value={doc.oi.window_pct} /> sur {length}, en quantité</>, "C’est l’Open Interest : la valeur des positions encore ouvertes. Chaque long a un short en face.", "positions")}
      {box("Qui paie qui ?", rate === null ? "Pas encore lu" : payer(rate), rate === null ? "" : <>Environ <b>{num(Math.abs(dollars(rate)), 2)} $ par jour</b> pour une position de 10 000 $</>, "C’est le financement, ou funding. Quand un côté paie beaucoup, il est souvent trop chargé.", "financement")}
      {box("Qui s’est fait sortir de force ?", <><span className="mk-change" data-dir="down">{usd(long)} $</span> de longs<br /><span className="mk-change" data-dir="up">{usd(short)} $</span> de shorts</>, <>Sur {length}{!known && ", relevé incomplet"} · {names(venues) || "aucun exchange choisi ne publie ses liquidations"}</>, "Une liquidation ferme la position quand sa marge ne suffit plus. MEXC, Bitget et KuCoin n’en publient pas.", "liquidations")}
    </div></>;
};
const Positions: React.FC<{ doc: DerivDoc }> = ({ doc }) => {
  const reading = caseOf(doc), { oi } = doc;
  return <><Block title="Positions ouvertes" note={`Variations en quantité de crypto : un simple mouvement de prix ne compte pas.${oi.missing.length ? ` Sans ${names(oi.missing)}, non lu.` : ""}`}>
    <dl className="mk-measures"><div><dt>Total</dt><dd data-state="READ">{oi.usdt === null ? "—" : `${usd(oi.usdt)} $`}</dd></div>{(["1", "4", "24"] as const).map(hours => <div key={hours}><dt>{hours} h</dt><dd data-state="READ">{oi.changes_pct[hours] === null ? "à venir" : <Pct value={oi.changes_pct[hours]} />}</dd></div>)}</dl></Block>
    <Block title="Prix et positions ouvertes" note="La courbe monte quand de nouvelles positions s’ouvrent, et baisse quand elles se ferment. Elle suit aussi la valeur du prix."><DerivChart doc={doc} /></Block>
    <Block title="Comment lire" note={reading ? `Le cas actuel est entouré, sur ${lengthOf(doc)}. C’est une lecture, pas une prévision.` : undefined}>{!reading && <Waiting />}
      <div className="mk-cases">{CASES.map(item => <div key={item[2]} data-on={item === reading || undefined}><small>Positions {item[0] > 0 ? "↑" : "↓"} · Prix {item[1] > 0 ? "↑" : "↓"}</small><b>{item[2]}</b><small>{item[3]}</small></div>)}</div></Block>
    <Block title="Par exchange"><Table label="Positions par exchange" head={["Exchange", "Positions $", "Part", "24 h"]} rows={doc.venues.map(row => [VENUE_LABEL[row.venue], usd(row.oi_usdt), row.oi_usdt === null || !oi.usdt || oi.missing.length ? "—" : `${num(100 * row.oi_usdt / oi.usdt)} %`, row.oi_day_pct === null ? "à venir" : <Pct value={row.oi_day_pct} />])} /></Block></>;
};
const Funding: React.FC<{ doc: DerivDoc }> = ({ doc }) => {
  const rate = doc.funding.per_day_pct, rows = doc.venues.filter(row => row.per_day_pct !== null), widest = Math.max(1e-9, ...rows.map(row => Math.abs(row.per_day_pct!)));
  const order = [...rows].sort((a, b) => a.per_day_pct! - b.per_day_pct!);
  return <><Block title={rate === null ? "Financement pas encore lu" : payer(rate)} note="Coût pour un long, en dollars par jour pour 10 000 $ de position, au taux actuel.">
    {rate !== null && <p className="mk-lead">Avec une position de 10 000 $, un long {rate >= 0 ? "paie" : "reçoit"} environ <b>{num(Math.abs(dollars(rate)), 2)} $ par jour</b>, et un short {rate >= 0 ? "reçoit" : "paie"} la même somme.</p>}
    <div className="mk-fund">{rows.map(row => <React.Fragment key={row.venue}><span>{VENUE_LABEL[row.venue]}</span><div><i data-side={row.per_day_pct! >= 0 ? "long" : "short"} style={{ width: `${48 * Math.abs(row.per_day_pct!) / widest}%` }} /></div><b>{signed(dollars(row.per_day_pct!), 2)} $</b></React.Fragment>)}</div>
    {rows.length > 0 && <div className="mk-axis-row"><small>← les shorts paient</small><small>les longs paient →</small></div>}
    {order.length > 1 && <p className="mk-note">Le moins cher pour un long : {VENUE_LABEL[order[0].venue]}. Le plus cher : {VENUE_LABEL[order[order.length - 1].venue]}.</p>}</Block>
    <Block title="Taux par exchange" note="Un taux positif : les longs paient. Les périodes varient, d’où la comparaison par jour ci-dessus. HTX ne publie pas la durée de sa période.">
      <Table label="Taux par exchange" head={["Exchange", "Taux", "Tous les", "Prochain UTC"]} rows={doc.venues.map(row => [VENUE_LABEL[row.venue], row.rate_pct === null ? "—" : signedPct(row.rate_pct, 4), row.hours === null ? "non publié" : `${row.hours} h`, row.next_ms === null ? "—" : <>{stamp(row.next_ms, doc.served_ms)}{row.next_ms > doc.served_ms && <small> dans {span(row.next_ms - doc.served_ms)}</small>}</>])} /></Block>
    <Block title="Historique" note="Taux lus par le serveur, un relevé toutes les huit heures.">
      <Table label="Historique du financement" head={["UTC", ...doc.sources.map(venue => VENUE_LABEL[venue])]} empty="Aucun relevé pour le moment." rows={doc.funding.history.map(([at, rates]) => [stamp(at, doc.served_ms), ...doc.sources.map(venue => { const value = rates[venue]; return value === undefined || value === null ? "—" : signedPct(value, 4); })])} /></Block></>;
};

const SCALE = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
/** `columns` : une colonne par instant, du prix le plus bas au plus haut. */
export const Heat: React.FC<{ map: { columns: number[][] }; width: number; height: number }> = ({ map, width, height }) => {
  const canvas = useRef<HTMLCanvasElement>(null), rows = map.columns[0]?.length ?? 1, biggest = Math.max(1, ...map.columns.flat());
  useEffect(() => {
    const context = canvas.current?.getContext?.("2d");
    if (!context) return;
    const paint = () => {
      const dark = document.documentElement.dataset.theme !== "dark", image = context.createImageData(map.columns.length, rows); // le graphique est à l'inverse de la page
      map.columns.forEach((column, x) => column.forEach((value, q) => {
        if (!value) return;
        const raw = Math.sqrt(value / biggest), at = (dark ? raw : 1 - raw) * 4, i = Math.min(3, Math.floor(at)), z = ((rows - 1 - q) * map.columns.length + x) * 4;
        for (let k = 0; k < 3; k++) image.data[z + k] = SCALE[i][k] + (SCALE[i + 1][k] - SCALE[i][k]) * (at - i);
        image.data[z + 3] = dark ? 255 : 60 + 195 * raw;
      }));
      context.putImageData(image, 0, 0);
    };
    paint();
    const observer = new MutationObserver(paint);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, [map, rows, biggest]);
  return <canvas ref={canvas} width={map.columns.length} height={rows} style={{ width, height }} aria-hidden="true" />;
};
const Liquidations: React.FC<{ doc: DerivDoc; lever: string; setLever: (value: string) => void }> = ({ doc, lever, setLever }) => {
  const { ref, width } = useWidth(), height = width < 700 ? 340 : 420, { map, liquidations: real } = doc, frame = map && frameOf(doc.bars, width, height, 0, map);
  const last = [...doc.bars].reverse().find(bar => bar.c !== null)?.c ?? null;
  const above = map ? map.shorts.reduce((a, b) => a + b, 0) : 0, under = map ? map.longs.reduce((a, b) => a + b, 0) : 0, biggest = map ? Math.max(1, ...map.shorts, ...map.longs) : 1;
  const best = (values: number[], side: string) => { const rows = values.map((value, q) => ({ value, price: map!.low + (q + 0.5) * (map!.high - map!.low) / values.length })).filter(row => row.value > 0).sort((a, b) => b.value - a.value).slice(0, 3);
    return rows.length ? rows.map(row => <div className="mk-ladder" key={row.price}><span>{px(row.price)}</span><i data-side={side} style={{ width: `${100 * row.value / biggest}%` }} /><b>{last ? signedPct((row.price / last - 1) * 100) : ""}</b></div>) : <p className="mk-note">Aucun niveau dans cette plage.</p>; };
  return <><Block title="Où des positions pourraient être liquidées" note="Au-dessus du prix : des shorts. En dessous : des longs. Une bande s’arrête quand le prix la touche.">
    <Segments label="Levier supposé" value={lever} options={[["0", "Tous"], ["10", "×10"], ["25", "×25"], ["50", "×50"], ["100", "×100"]]} onChange={setLever} />
    <div ref={ref} className="mk-invert mk-plot">{map && frame ? <div className="mk-heat" style={{ height }}><Heat map={map} width={frame.plot} height={height} /><svg width={width} height={height} role="img" aria-label="Carte estimée des liquidations"><PriceFrame bars={doc.bars} frame={frame} width={width} height={height} /></svg></div> : <p className="mk-state">Aucune transaction lue sur cette période.</p>}</div>
    {frame && <Axis width={frame.plot} from={doc.bars[0].at} to={doc.end_ms} now={doc.served_ms} />}<div className="mk-scale"><small>peu</small><i /><small>beaucoup</small></div>
    <p className="mk-gap">Estimation. On suppose que chaque bougie ouvre des positions à son prix moyen, à parts fixes de leviers ×10, ×25, ×50 et ×100, avec {num(doc.hypotheses.maintenance * 100)} % de marge de maintien. Les exchanges ne publient pas les positions de chaque compte. Ce n’est pas une prévision.</p></Block>
    <div className="mk-panels"><Block title="Plus gros niveaux estimés">{map && above + under > 0 && <p>Au-dessus <b className="mk-change" data-dir="up">{Math.round(100 * above / (above + under))} %</b> · En dessous <b className="mk-change" data-dir="down">{Math.round(100 * under / (above + under))} %</b></p>}
      {map && <><h4>Shorts, si le prix monte</h4>{best(map.shorts, "buy")}<h4>Longs, si le prix baisse</h4>{best(map.longs, "sell")}</>}</Block>
      <Block title="Liquidations réelles" note={real.venues.length ? `Publiées par ${names(real.venues)}, sur ${lengthOf(doc)}${real.known ? "" : ". Relevé incomplet : il commence après le début de la période"}. OKX donne le prix de faillite.` : "Aucun exchange choisi ne publie ses liquidations. OKX, Gate et HTX les publient."}>
        <p><b className="mk-change" data-dir="down">Longs {usd(real.long)} $</b> · <b className="mk-change" data-dir="up">Shorts {usd(real.short)} $</b></p>
        <Table label="Plus grosses liquidations" head={["UTC", "Exchange", "Côté", "Montant $", "Prix $"]} empty="Aucune liquidation lue sur cette période." rows={real.largest.map(row => [clock(row[0]), VENUE_LABEL[row[1]], <b className="mk-change" data-dir={row[2] ? "down" : "up"}>{row[2] ? "Long" : "Short"}</b>, usd(row[4]), px(row[3])])} /></Block></div></>;
};

export const Derivatives: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, VIEWS.map(([key]) => key));
  const [lever, setLever] = useSetting("levier", "0");
  const state = useSteady(useTape("derivatives", { symbol, source: scope.source, interval: scope.interval, ...(scope.view === "liquidations" && lever !== "0" ? { leverage: lever } : {}) }), `${symbol}|${scope.source}|${scope.interval}`);
  return <div data-testid="derivatives"><ScopeBar scope={scope} path={derivativesPath} /><SubTabs label="Vues des dérivés" views={VIEWS} current={scope.view} />
    <Ready state={state}>{doc => scope.view === "positions" ? <Positions doc={doc} /> : scope.view === "financement" ? <Funding doc={doc} />
      : scope.view === "liquidations" ? <Liquidations doc={doc} lever={lever} setLever={setLever} /> : <Home doc={doc} go={view => { scope.set("vue", view); window.scrollTo(0, 0); }} />}</Ready></div>;
};
