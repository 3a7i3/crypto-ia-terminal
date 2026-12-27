import React, { useEffect, useRef, useState } from "react";
import { signedPct } from "../format";
import { Icon } from "../icons";
import { derivativesPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { DerivBar, DerivDoc } from "./contract";
import { frameOf, PriceFrame } from "./PriceFrame";
import { Axis, Block, Chips, clock, Gaps, names, NBSP, num, Pct, px, Ready, ScopeBar, Segments, stamp, Table, usd, useScope, useSetting, useWidth } from "./ui";

/** Ce que l'on peut ajouter sous le graphique, dans le même bloc. */
const PANELS = [["comprendre", "Comprendre"], ["venues", "Par exchange"], ["total", "Total des paris"], ["carte", "Carte estimée"], ["sorties", "Plus grosses sorties"], ["passe", "Coût passé"]] as const;
type Panel = (typeof PANELS)[number][0];
const START: Record<Panel, boolean> = { comprendre: true, venues: false, total: false, carte: false, sorties: false, passe: false };

type Way = 1 | 0 | -1;
/** Phrase et explication selon les paris (ouverts, calmes, fermés) puis le prix (monte, calme, baisse). */
const READINGS: Record<string, [string, string]> = {
  "1|1": ["De nouveaux paris arrivent et le prix monte", "La hausse attire de l’argent neuf."],
  "1|0": ["De nouveaux paris arrivent, le prix bouge peu", "Acheteurs et vendeurs se chargent. Le sens n’est pas encore choisi."],
  "1|-1": ["De nouveaux paris arrivent et le prix baisse", "La baisse attire de l’argent neuf."],
  "0|1": ["Le prix monte, sans vague de paris", "Le nombre de paris change peu : la hausse ne vient pas d’un afflux de crédit."],
  "0|0": ["Tout est calme", "Ni le prix ni les paris ne bougent plus que d’habitude."],
  "0|-1": ["Le prix baisse, sans vague de paris", "Le nombre de paris change peu : la baisse ne vient pas d’un afflux de crédit."],
  "-1|1": ["Des paris se ferment pendant que le prix monte", "Souvent des vendeurs (shorts) qui abandonnent et rachètent."],
  "-1|0": ["Des paris se ferment, le prix bouge peu", "Des joueurs sortent, sans pousser le prix."],
  "-1|-1": ["Des paris se ferment pendant que le prix baisse", "Souvent des acheteurs (longs) qui abandonnent et revendent."],
};
const WAY: Record<"price" | "oi", Record<Way, string>> = { price: { 1: "monte", 0: "calme", [-1]: "baisse" }, oi: { 1: "s’ouvrent", 0: "calmes", [-1]: "se ferment" } } as Record<"price" | "oi", Record<Way, string>>;
const LEVEL = { tiny: "presque rien", usual: "habituel", raised: "plus cher que d’habitude", high: "très cher" } as const;
/** % par jour → dollars par jour pour 10 000 $ de position. */
const dollars = (rate: number) => rate * 100;
const signed = (value: number, digits: number) => signedPct(value, digits).replace(/\u00a0%$/, "");
const lengthOf = (doc: DerivDoc) => { const hours = Math.round((doc.end_ms - doc.bars[0].at) / 3_600_000); return hours % 24 ? `${hours}${NBSP}h` : `${hours / 24}${NBSP}jour${hours > 24 ? "s" : ""}`; };

const DerivChart: React.FC<{ doc: DerivDoc; total: boolean }> = ({ doc, total }) => {
  const { ref, width } = useWidth(), P = width < 700 ? 200 : 270, F = 84, L = 76, T = total ? 76 : 0, G = 22;
  const { bars } = doc, frame = frameOf(bars, width, P), flowTop = P + G, liqTop = flowTop + F + G, totalTop = liqTop + L + G, height = liqTop + L + (T ? G + T : 0);
  const most = Math.max(1, ...bars.map(bar => Math.abs(bar.oi_flow ?? 0))), forced = Math.max(1, ...bars.flatMap(bar => [bar.long_liq, bar.short_liq]));
  const known = bars.map(bar => bar.oi_usdt).filter((value): value is number => value !== null), low = Math.min(...known), high = Math.max(...known);
  const bar = (x: number, base: number, size: number, up: boolean, fill: string) => <rect x={x} width={frame!.slot * 0.7} y={up ? base - size : base} height={size} fill={fill} />;
  let pen = false;
  const path = frame && T ? bars.map((item, i) => { if (item.oi_usdt === null) { pen = false; return ""; } const step = `${pen ? "L" : "M"}${((i + 0.5) * frame.slot).toFixed(1)} ${(totalTop + T - 6 - (item.oi_usdt - low) / (high - low || 1) * (T - 14)).toFixed(1)}`; pen = true; return step; }).join("") : "";
  const strip = (y: number, name: string) => <><path d={`M0 ${y - G + 5}H${width}`} className="mk-grid" /><text x="4" y={y - 3} className="mk-tick">{name}</text></>;
  const side = (y: number, name: string, fill: string) => <text x={width - 3} y={y} textAnchor="end" className="mk-tick" style={{ fill }}>{name}</text>;
  return <><div ref={ref} className="mk-invert mk-plot">{!frame ? <p className="mk-state">Aucune transaction lue sur cette période.</p> :
    <svg width={width} height={height} role="img" aria-label="Prix, paris ouverts et fermés, sorties de force">
      <PriceFrame bars={bars} frame={frame} width={width} height={P} />
      {strip(flowTop, "Paris ouverts et fermés, à chaque bougie")}<path d={`M0 ${flowTop + F / 2}H${frame.plot}`} className="mk-axis" opacity=".5" />
      {known.length ? bars.map((item: DerivBar, i) => item.oi_flow ? <g key={item.at}>{bar((i + 0.15) * frame.slot, flowTop + F / 2, (F / 2 - 3) * Math.abs(item.oi_flow) / most, item.oi_flow > 0, item.oi_flow > 0 ? "var(--mk-accent)" : "var(--mk-amber)")}</g> : null)
        : <text x="4" y={flowTop + F / 2 - 6} className="mk-tick">aucun relevé sur cette période</text>}
      {side(flowTop + 20, "ouverts", "var(--mk-accent)")}{side(flowTop + F - 10, "fermés", "var(--mk-amber)")}
      {strip(liqTop, "Sorties de force")}<path d={`M0 ${liqTop + L / 2}H${frame.plot}`} className="mk-axis" opacity=".5" />
      {bars.map((item: DerivBar, i) => <g key={item.at}>{bar((i + 0.15) * frame.slot, liqTop + L / 2, (L / 2 - 3) * item.short_liq / forced, true, "var(--mk-up)")}{bar((i + 0.15) * frame.slot, liqTop + L / 2, (L / 2 - 3) * item.long_liq / forced, false, "var(--mk-down)")}</g>)}
      {side(liqTop + 18, "shorts", "var(--mk-up)")}{side(liqTop + L - 8, "longs", "var(--mk-down)")}
      {T > 0 && <>{strip(totalTop, "Total des paris ouverts")}{known.length > 0 && <><path d={path} fill="none" stroke="var(--mk-accent)" strokeWidth="2.2" strokeLinecap="round" /><text x={width - 3} y={totalTop + 14} textAnchor="end" className="mk-tick">{usd(high)}</text>{high > low && <text x={width - 3} y={totalTop + T - 4} textAnchor="end" className="mk-tick">{usd(low)}</text>}</>}</>}
    </svg>}</div>{frame && <Axis width={frame.plot} from={bars[0].at} to={doc.end_ms} now={doc.served_ms} />}
    <Gaps venues={[...new Set(bars.flatMap(item => item.gaps))].filter(venue => venue === doc.reference)} what="Prix" /></>;
};

const Row: React.FC<{ question: string; answer: React.ReactNode; gauge?: React.ReactNode; detail: React.ReactNode }> = ({ question, answer, gauge, detail }) =>
  <section className="mk-deriv-row" aria-label={question}><h4>{question}</h4><b>{answer}</b>{gauge}<p className="mk-note">{detail}</p></section>;

const Summary: React.FC<{ doc: DerivDoc }> = ({ doc }) => {
  const { reading, usual_pct: usual, oi } = doc, rate = doc.funding.per_day_pct, { long, short, known, venues } = doc.liquidations, length = lengthOf(doc), forced = long + short;
  const said = reading && READINGS[`${reading.oi}|${reading.price}`], cost = rate === null ? 0 : dollars(rate), top = dollars(doc.funding.base_pct) * 3;
  const share = forced ? 100 * long / forced : 0;
  return <><div className="mk-deriv-now"><small>Sur {length}</small><h3>{said ? said[0] : "Pas encore assez de relevés pour conclure"}</h3><p>{said ? said[1] : "Ils s’accumulent, un toutes les cinq minutes."}</p>
      {reading && <ul className="mk-deriv-ways"><li data-way={reading.price}>Prix <b>{WAY.price[reading.price]}</b> <Pct value={doc.price_change_pct!} /></li><li data-way={reading.oi} data-oi>Paris <b>{WAY.oi[reading.oi]}</b> <span>{signedPct(oi.window_pct!)}</span></li></ul>}
      {reading && <small>{usual.oi === null || usual.price === null ? "Historique encore trop court pour comparer : « calme » veut dire moins de 0,1 %." : `D’habitude, sur ${length} : prix ${num(usual.price, 2)}${NBSP}%, paris ${num(usual.oi, 2)}${NBSP}%, dans un sens ou dans l’autre.`}</small>}</div>
    <div className="mk-deriv-rows">
      <Row question="Combien d’argent est en jeu ?" answer={oi.usdt === null ? "Pas encore lu" : `${usd(oi.usdt)}${NBSP}$`}
        detail={<>Total des paris encore ouverts. Sur 24 h : {oi.changes_pct["24"] === null ? "à venir" : <b>{signedPct(oi.changes_pct["24"])}</b>}.{oi.missing.length > 0 && ` Sans ${names(oi.missing)}, non lu.`}</>} />
      <Row question="Qui paie pour garder son pari ?" answer={rate === null ? "Pas encore lu" : cost === 0 ? "Personne" : cost > 0 ? "Les longs paient les shorts" : "Les shorts paient les longs"}
        gauge={rate !== null && <div className="mk-deriv-gauge" aria-hidden="true"><i data-side={cost >= 0 ? "long" : "short"} style={{ width: `${50 * Math.min(1, Math.abs(cost) / top)}%` }} /><small>shorts paient</small><small>longs paient</small></div>}
        detail={rate === null ? "Aucun exchange choisi ne publie de coût par jour." : <><b>{num(Math.abs(cost), 2)}{NBSP}$ par jour</b> pour un pari de 10 000{NBSP}$ : {LEVEL[doc.funding.level!]}. Le taux de base est de {num(dollars(doc.funding.base_pct), 0)}{NBSP}$.</>} />
      <Row question="Qui a été sorti de force ?" answer={!venues.length ? "Non publié" : !forced ? "Personne n’a été vu" : share >= 60 ? "Surtout des longs" : share <= 40 ? "Surtout des shorts" : "Des longs et des shorts, presque autant"}
        gauge={forced > 0 && <div className="mk-deriv-split" aria-hidden="true"><i style={{ width: `${share}%` }} /></div>}
        detail={venues.length ? <><b className="mk-change" data-dir="down">{usd(long)}{NBSP}$ de longs</b>, <b className="mk-change" data-dir="up">{usd(short)}{NBSP}$ de shorts</b>. {names(venues)} seulement{known ? "" : ", relevé incomplet"}.</> : "Aucun exchange choisi ne publie ses sorties de force. OKX, Gate et HTX les publient."} />
    </div></>;
};

const Lesson = () => <Block title="Comprendre en une minute"><ol className="mk-deriv-lesson">
  <li><b>Un dérivé est un pari à crédit sur le prix.</b> Avec 1 000{NBSP}$ et un levier ×10, tu paries 10 000{NBSP}$. Personne n’achète la crypto elle-même.</li>
  <li><b>Long ou short.</b> Le long gagne si le prix monte, le short s’il baisse. Avec ce pari, 1{NBSP}% de mouvement fait gagner ou perdre 100{NBSP}$.</li>
  <li><b>Paris ouverts</b> (open interest). Chaque pari a un long et un short en face. Le total dit combien d’argent est engagé, pas qui a raison.</li>
  <li><b>Le coût</b> (funding). Quand les longs dominent, ils paient en général les shorts, et inversement. Le paiement tombe le plus souvent toutes les huit heures.</li>
  <li><b>La sortie de force</b> (liquidation). Avec un levier ×10, un mouvement contraire d’un peu moins de 10{NBSP}% efface presque toute la mise : l’exchange ferme le pari. Beaucoup de sorties d’un coup accélèrent le mouvement.</li></ol></Block>;

const Venues: React.FC<{ doc: DerivDoc }> = ({ doc }) => <Block title="Par exchange" note="Le coût est celui d’un long, par jour, pour 10 000 $. Un montant négatif : le long est payé. HTX ne publie pas la durée de sa période.">
  <Table label="Par exchange" head={["Exchange", "Paris $", "Part", "24 h", "Coût $/jour", "Prochain paiement UTC"]} rows={doc.venues.map(row => [VENUE_LABEL[row.venue], usd(row.oi_usdt), row.oi_usdt === null || !doc.oi.usdt || doc.oi.missing.length ? "—" : `${num(100 * row.oi_usdt / doc.oi.usdt)}${NBSP}%`,
    row.oi_day_pct === null ? "à venir" : signedPct(row.oi_day_pct), row.per_day_pct === null ? "—" : signed(dollars(row.per_day_pct), 2), row.next_ms === null ? "—" : stamp(row.next_ms, doc.served_ms)])} /></Block>;
const Past: React.FC<{ doc: DerivDoc }> = ({ doc }) => <Block title="Coût passé" note="Taux publiés, un relevé toutes les huit heures. Positif : les longs paient.">
  <Table label="Historique du coût" head={["UTC", ...doc.sources.map(venue => VENUE_LABEL[venue])]} empty="Aucun relevé pour le moment." rows={doc.funding.history.map(([at, rates]) => [stamp(at, doc.served_ms), ...doc.sources.map(venue => { const value = rates[venue]; return value === undefined || value === null ? "—" : signedPct(value, 4); })])} /></Block>;
const Largest: React.FC<{ doc: DerivDoc }> = ({ doc }) => <Block title="Plus grosses sorties de force" note={`Sur ${lengthOf(doc)}. OKX donne le prix de faillite, pas celui de l’exécution.`}>
  <Table label="Plus grosses sorties de force" head={["UTC", "Exchange", "Côté", "Montant $", "Prix $"]} empty="Aucune sortie de force lue sur cette période." rows={doc.liquidations.largest.map(row => [clock(row[0]), VENUE_LABEL[row[1]], <b className="mk-change" data-dir={row[2] ? "down" : "up"}>{row[2] ? "Long" : "Short"}</b>, usd(row[4]), px(row[3])])} /></Block>;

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
const Estimate: React.FC<{ doc: DerivDoc; lever: string; setLever: (value: string) => void }> = ({ doc, lever, setLever }) => {
  const { ref, width } = useWidth(), height = width < 700 ? 340 : 420, { map } = doc, frame = map && frameOf(doc.bars, width, height, 0, map);
  return <Block title="Où des paris pourraient être sortis de force" note="Au-dessus du prix : des shorts. En dessous : des longs. L’échelle des couleurs est sous la carte.">
    <Segments label="Levier supposé" value={lever} options={[["0", "Tous"], ["10", "×10"], ["25", "×25"], ["50", "×50"], ["100", "×100"]]} onChange={setLever} />
    <div ref={ref} className="mk-invert mk-plot">{map && frame ? <div className="mk-heat" style={{ height }}><Heat map={map} width={frame.plot} height={height} /><svg width={width} height={height} role="img" aria-label="Carte estimée des sorties de force"><PriceFrame bars={doc.bars} frame={frame} width={width} height={height} /></svg></div> : <p className="mk-state">Aucune transaction lue sur cette période.</p>}</div>
    {frame && <Axis width={frame.plot} from={doc.bars[0].at} to={doc.end_ms} now={doc.served_ms} />}<div className="mk-scale"><small>peu</small><i /><small>beaucoup</small></div>
    <p className="mk-gap">Estimation, pas une mesure. On suppose que chaque bougie ouvre des paris à son prix moyen, à parts fixes de leviers ×10, ×25, ×50 et ×100. Les exchanges ne publient pas les positions de chaque compte.</p></Block>;
};

export const Derivatives: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, ["ensemble"]);
  const [lever, setLever] = useSetting("levier", "0"), [open, setOpen] = useState(false), [saved, setSaved] = useSetting<Partial<Record<Panel, boolean>>>("derives.blocs", {});
  const on = { ...START, ...saved };
  const state = useSteady(useTape("derivatives", { symbol, source: scope.source, interval: scope.interval, ...(on.carte && lever !== "0" ? { leverage: lever } : {}) }), `${symbol}|${scope.source}|${scope.interval}`);
  return <div data-testid="derivatives"><ScopeBar scope={scope} path={derivativesPath} />
    <section className="mk-block fp-one-block" aria-label="Dérivés">
      <button type="button" className="fp-menu" aria-expanded={open} onClick={() => setOpen(!open)}><span><b>Affichage</b><small>{["Résumé", "Graphique", ...PANELS.filter(([key]) => on[key]).map(([, name]) => name)].join(" + ")}</small></span><Icon name="down" size={16} stroke={2.4} /></button>
      {open && <div className="fp-choices"><Chips title="Ajouter ou retirer" items={PANELS} on={on} toggle={key => setSaved({ ...on, [key]: !on[key as Panel] })} /></div>}
      <Ready state={state}>{doc => <><Summary doc={doc} /><DerivChart doc={doc} total={on.total} />
        {on.comprendre && <Lesson />}{on.venues && <Venues doc={doc} />}{on.carte && <Estimate doc={doc} lever={lever} setLever={setLever} />}{on.sorties && <Largest doc={doc} />}{on.passe && <Past doc={doc} />}</>}</Ready>
    </section></div>;
};
