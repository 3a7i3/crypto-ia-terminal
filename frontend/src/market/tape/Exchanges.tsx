import React, { useState } from "react";
import { AssetMarket, BOOK_ASSETS } from "../../views/AssetMarket";
import { MeoTerminalRoute } from "../../views/MeoTerminalView";
import { BOOKS, exchangesPath } from "../paths";
import { VENUE_LABEL } from "../radarContract";
import { useSteady, useTape } from "./client";
import type { VenuesDoc } from "./contract";
import { Amount, Block, names, num, px, Ready, ScopeBar, stamp, SubTabs, Table, usd, useScope, useSetting } from "./ui";
import { baseOf, signedPct } from "../format";

const VIEWS: [string, string][] = [["comparaison", "Comparaison"], [BOOKS, "Carnets en direct"], ["ecarts", "Écarts"], ["arbitrage", "Arbitrage"], ["instruments", "Instruments"]];
const COSTS = { capital: 10_000, fee: 4, slip: 2, days: 7 };
type Costs = typeof COSTS;
const FIELDS: [keyof Costs, string, number, number][] = [["capital", "Montant par jambe $", 1, 1e9], ["fee", "Frais (pb)", 0, 1000], ["slip", "Glissement (pb)", 0, 1000], ["days", "Jours", 1, 365]];
const signed = (value: number | null, unit: string) => value === null ? "—" : signedPct(value, 1).replace("%", unit);

const Carry: React.FC<{ doc: VenuesDoc; costs: Costs; setCosts: (costs: Costs) => void }> = ({ doc, costs, setCosts }) => {
  const best = doc.carry.pairs[0], unknown = doc.rows.filter(row => row.per_day_pct === null).map(row => row.venue);
  return <Block title="Écart de financement entre deux exchanges" note="Long là où le financement coûte le moins, short là où il rapporte le plus. Taux supposés constants, quatre exécutions, hors risque de base, marge et liquidation. Calcul indicatif : aucun ordre n’est possible ici.">
    <div className="mk-filters">{FIELDS.map(([key, name, low, high]) => <label key={key}>{name}<input type="number" inputMode="decimal" min={low} max={high} defaultValue={costs[key]} onBlur={event => {
      const value = Number(event.target.value); if (event.target.value !== "" && value >= low && value <= high) setCosts({ ...costs, [key]: value }); else event.target.value = String(costs[key]); }} /></label>)}</div>
    {best && <dl className="mk-measures"><div><dt>Écart brut</dt><dd data-state="READ"><Amount value={best.gross} unit=" $" /></dd></div><div><dt>Coûts</dt><dd data-state="READ">{num(doc.carry.cost, 2)} $</dd></div><div><dt>Net</dt><dd data-state="READ"><Amount value={best.net} unit=" $" /></dd></div><div><dt>Durée</dt><dd data-state="READ">{doc.carry.days} j</dd></div></dl>}
    <Table label="Paires d’exchanges" head={["Long", "Short", "Écart / jour", "Net $"]} empty="Il faut au moins deux taux connus." rows={doc.carry.pairs.map(pair => [VENUE_LABEL[pair.long], VENUE_LABEL[pair.short], `${num(pair.per_day_bp, 2)} pb`, <Amount value={pair.net} />])} />
    {unknown.length > 0 && <p className="mk-note">Sans {names(unknown)} : taux ou période de financement non publié.</p>}</Block>;
};

/** Carnets des huit exchanges, lus à la seconde (ancien Terminal MEO). L'univers spot et les rapports ne sont lus qu'une fois ouverts. */
const Books: React.FC<{ symbol: string }> = ({ symbol }) => {
  const [open, setOpen] = useState(false), base = baseOf(symbol);
  return <>{BOOK_ASSETS.includes(base) ? <AssetMarket locked={base} />
    : <Block title="Carnets en direct"><p className="mk-missing">Lus à la seconde pour {BOOK_ASSETS.join(", ")} seulement.</p></Block>}
    <details className="mk-block mk-tools" onToggle={event => setOpen(event.currentTarget.open)}><summary>Univers spot et rapports BTC</summary>{open && <MeoTerminalRoute embedded />}</details></>;
};

export const Exchanges: React.FC<{ symbol: string }> = ({ symbol }) => {
  const scope = useScope(symbol, VIEWS.map(([key]) => key));
  const [costs, setCosts] = useSetting<Costs>("arbitrage", COSTS);
  const state = useSteady(useTape("venues", scope.view === BOOKS ? null : { symbol, ...(scope.view === "arbitrage" ? costs : {}) }), symbol);
  return <div data-testid="exchanges"><ScopeBar scope={scope} path={exchangesPath} interval={false} venues={false} /><SubTabs label="Vues des exchanges" views={VIEWS} current={scope.view} />
    {scope.view === BOOKS ? <Books symbol={symbol} /> : <Ready state={state}>{doc => {
      const minute = `Minute close à ${stamp(doc.until_ms, doc.served_ms)} UTC`, late = doc.rows.filter(row => !row.complete).map(row => row.venue);
      if (scope.view === "arbitrage") return <Carry doc={doc} costs={costs} setCosts={setCosts} />;
      if (scope.view === "ecarts") return <Block title="Écarts de prix" note={`${minute}. 1 pb = 0,01 %. Derniers prix échangés avant la même minute, pas des prix d’achat immédiat.`}>
        <Table label="Écarts de prix" head={["Exchange", "Prix $", "Contre le plus bas", "Contre le prix médian"]} rows={doc.rows.map(row => [VENUE_LABEL[row.venue], px(row.price), signed(row.from_low_bp, "pb"), signed(row.from_middle_bp, "pb")])} /></Block>;
      if (scope.view === "instruments") return <Block title="Contrats lus" note="Perpétuels en USDT, lus par les adresses publiques de chaque exchange.">
        <Table label="Contrats lus" head={["Exchange", "Contrat", "Produit", "Financement"]} rows={doc.rows.map(row => [VENUE_LABEL[row.venue], row.contract ?? "—", "Perpétuel USDT", row.hours === null ? "période non publiée" : `toutes les ${row.hours} h`])} /></Block>;
      return <Block title="Comparaison" note={minute}>
        <Table label="Comparaison des exchanges" head={["Exchange", "Prix $", "Volume 1 h $", "Part", "Positions $", "Financement / j"]} rows={doc.rows.map(row => [VENUE_LABEL[row.venue], px(row.price), row.volume === null ? "—" : `${row.complete ? "" : "≥ "}${usd(row.volume)}`,
          row.share_pct === null ? "—" : `${num(row.share_pct)} %`, usd(row.oi_usdt), row.per_day_pct === null ? "—" : signedPct(row.per_day_pct, 4)])} />
        {late.length > 0 && <p className="mk-gap" role="note">Dernière heure incomplète pour {names(late)} : volume minimum, exclu des parts.</p>}</Block>;
    }}</Ready>}</div>;
};
