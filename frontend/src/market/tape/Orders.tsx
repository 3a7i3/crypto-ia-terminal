import React from "react";
import { signedPct } from "../format";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { OrdersDoc, Source } from "./contract";
import { Heat } from "./Derivatives";
import { Block, clock, names, num, px, Ready, Segments, Split, stamp, Table, usd, useSetting, useWidth } from "./ui";

const VIEWS: [string, string][] = [["echelle", "Échelle"], ["heatmap", "Heatmap"], ["murs", "Murs"]];
const MINUTE = 60_000, LEFT = 60;
/** Niveaux affichés, du plus haut au plus bas ; un niveau absent de la réponse est inconnu. */
const levelsOf = (doc: OrdersDoc, depth: number) => { const middle = Math.floor(doc.middle! / doc.price_step + 1e-9); return Array.from({ length: 2 * depth + 1 }, (_, i) => middle + depth - i); };

const Ladder: React.FC<{ doc: OrdersDoc; depth: number }> = ({ doc, depth }) => {
  const held = new Map(doc.rows.map(row => [row[0], row])), levels = levelsOf(doc, depth), middle = levels[depth];
  const most = Math.max(1, ...levels.map(y => held.get(y)).flatMap(row => row ? [row[1], row[2]] : []));
  const cell = (value: number, side: string) => <td>{value > 0 && <><i data-side={side} style={{ width: `${100 * value / most}%` }} /><span>{usd(value)}</span></>}</td>;
  return <div className="mk-book mk-invert"><table aria-label="Échelle du carnet"><thead><tr><th scope="col">Achats $</th><th scope="col">Prix $</th><th scope="col">Ventes $</th></tr></thead>
    <tbody>{levels.map(y => { const row = held.get(y); return <tr key={y} data-now={y === middle || undefined}>{row ? cell(row[1], "buy") : <td>—</td>}<th scope="row">{px(y * doc.price_step, doc.price_step)}{row && row[3] > 0 && <small> ≥</small>}</th>{row ? cell(row[2], "sell") : <td>—</td>}</tr>; })}</tbody></table></div>;
};

const History: React.FC<{ doc: OrdersDoc; depth: number }> = ({ doc, depth }) => {
  const { ref, width } = useWidth(), levels = levelsOf(doc, depth), row = Math.max(8, Math.min(16, Math.floor(400 / levels.length))), height = row * levels.length, plot = Math.max(1, width - LEFT);
  if (!doc.minutes.length) return <p className="mk-state">Aucun relevé pour le moment. Il y en a un par minute.</p>;
  const last = doc.minutes[doc.minutes.length - 1][0], count = Math.max(20, Math.min(60, (last - doc.minutes[0][0]) / MINUTE + 1)), first = last - (count - 1) * MINUTE, low = levels[levels.length - 1];
  const columns = Array.from({ length: count }, () => levels.map(() => 0)), slot = plot / count;
  for (const [at, , rows] of doc.minutes) { const column = columns[(at - first) / MINUTE]; if (column) for (const [y, buy, sell] of rows) if (y - low in column) column[y - low] = Math.max(buy, sell); }
  const y = (price: number) => height - (price / doc.price_step - low) * row;
  let pen = -1;
  const path = doc.minutes.map(([at, price]) => { const i = (at - first) / MINUTE; if (price === null || i < 0) return ""; const step = `${pen === i - 1 ? "L" : "M"}${((i + 0.5) * slot).toFixed(1)} ${y(price).toFixed(1)}`; pen = i; return step; }).join("");
  return <><div ref={ref} className="mk-invert mk-plot"><div className="mk-heat" style={{ height }}><Heat map={{ columns }} width={plot} height={height} />
    <svg width={width} height={height} role="img" aria-label="Carnet minute par minute">{levels.map((level, i) => i % Math.ceil(28 / row) === 0 && <text key={level} x={width - 3} y={(i + 0.5) * row + 4} textAnchor="end" className="mk-tick">{px(level * doc.price_step, doc.price_step)}</text>)}
      <path d={path} className="mk-book-price" /></svg></div></div>
    <div className="mk-axis-row" style={{ width: plot }}><small>{stamp(first, doc.served_ms)}</small><small>{stamp(last, doc.served_ms)} UTC</small></div>
    <div className="mk-scale"><small>peu</small><i /><small>beaucoup d’ordres</small></div>
    <p className="mk-note">Un relevé par minute, une heure au plus. Ligne : prix du marché. Sans couleur : aucun ordre, ou prix non publié à cette minute.</p></>;
};

const Walls: React.FC<{ doc: OrdersDoc; strength: string; setStrength: (value: string) => void }> = ({ doc, strength, setStrength }) => <>
  <Segments label="Taille minimale d’un mur" value={strength} options={[["3", "×3"], ["5", "×5"], ["10", "×10"]]} onChange={setStrength} />
  <Table label="Murs du carnet" head={["Côté", "Prix $", "Taille $", "Distance", "Présence", "Exchange"]} empty="Aucun mur avec ce seuil." rows={doc.walls.slice(0, 12).map(wall => [
    <b className="mk-change" data-dir={wall.side === "buy" ? "up" : "down"}>{wall.side === "buy" ? "Achat" : "Vente"}</b>, px(wall.price, doc.unit), usd(wall.usdt), signedPct(wall.distance_pct),
    wall.minutes ? `${wall.minutes >= 60 ? "≥ " : ""}${wall.minutes} min` : "—", VENUE_LABEL[wall.venue]])} />
  <p className="mk-note">Un mur : une tranche au moins {num(doc.strength, 0)} fois plus grosse que la tranche médiane du même exchange, du même côté. Présence : relevés de suite au-dessus de ce seuil, « — » s’il n’y en a pas encore ou si le prix est trop loin. Un mur peut être retiré à tout moment.</p></>;

export const OrderBook: React.FC<{ symbol: string; source: Source }> = ({ symbol, source }) => {
  const [view, setView] = useSetting("carnet.vue", "echelle"), [depth, setDepth] = useSetting("carnet.profondeur", "12");
  const [group, setGroup] = useSetting("carnet.pas", "1"), [strength, setStrength] = useSetting("carnet.mur", "5");
  const state = useSteady(useTape("orders", { symbol, source, step: group, strength }), `${symbol}|${source}`);
  return <Block title="Carnet d’ordres" note="Ordres en attente publiés par les exchanges, relevés toutes les 15 secondes environ." id="carnet">
    <Segments label="Vue du carnet" value={view} options={VIEWS} onChange={setView} />
    <Ready state={state}>{doc => { const near = doc.bands.find(band => band.pct === 0.1)!, oldest = Math.min(...doc.read.map(item => item.at_ms));
      if (doc.middle === null) return <p className="mk-missing">Aucun carnet récent. Le dernier relevé a plus d’une minute : il n’est pas montré comme actuel.</p>;
      return <>
        {near.venues.length > 0 && <><p className="mk-note">À 0,1 % du prix</p><Split buy={near.buy} sell={near.sell} /></>}
        {view === "heatmap" ? <History doc={doc} depth={Number(depth)} /> : view === "murs" ? <Walls doc={doc} strength={strength} setStrength={setStrength} /> : <Ladder doc={doc} depth={Number(depth)} />}
        {view !== "murs" && <div className="mk-row"><Segments label="Prix affichés" value={depth} options={[["8", "8 prix"], ["12", "12"], ["20", "20"]]} onChange={setDepth} />
          <Segments label="Regroupement" value={group} options={["1", "2", "5", "10"].map(value => [value, `${px(doc.unit * Number(value), doc.unit)} $`])} onChange={setGroup} /></div>}
        {view === "echelle" && <><p className="mk-note">« ≥ » : au moins un exchange ne publie pas son carnet à ce prix, le montant est un minimum. « — » : aucun ne le publie.</p>
          <Table label="Ordres selon la distance" head={["Distance", "Achats $", "Ventes $", "Achats", "Exchanges"]} rows={doc.bands.map(band => [`± ${num(band.pct, band.pct < 0.1 ? 2 : 1)} %`, band.venues.length ? usd(band.buy) : "—", band.venues.length ? usd(band.sell) : "—", band.buy_pct === null ? "—" : `${num(band.buy_pct, 0)} %`, `${band.venues.length}/${doc.sources.length}`])} />
          <p className="mk-note">Seuls les exchanges dont le carnet publié va jusqu’à cette distance sont comptés.</p></>}
        {doc.missing.length > 0 && <p className="mk-gap" role="note">Pas de carnet récent : {names(doc.missing)}.</p>}
        <p className="mk-note">Relevé le plus ancien : {clock(oldest)} UTC.</p></>; }}</Ready></Block>;
};
