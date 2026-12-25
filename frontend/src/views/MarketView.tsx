import { SpotRadarMap } from "./SpotRadarMap";
import { SymbolScanner } from "./SymbolScanner";
import { SignalsRadar, type SignalsDoc } from "./SignalsRadar";
// Démo uniquement : sortie de référence SYNTHÉTIQUE du contrat cat.signals.indicators.v1
// (tests/signals_indicators/fixtures/btc_reference_expected.json @30965e8e, copiée telle quelle).
// Aucune requête vers un service de signaux ; aucune ligne n'entre dans le Scanner strict.
import signalsDemo from "../demo/signalsIndicators-v1-btc-reference.json";
import { ScannerUniverse, useScannerUniverse } from "./ScannerUniverse";
import { admittedMexcSpot, admittedKeys, mexcSpotAssets } from "../lib/scannerUniverseClient";
import { normalizeQuery, parseCoverage, withAssetSearch } from "../lib/scannerAssetSearch";
import React, { useEffect, useState } from "react";
import { Link, MemoryRouter, Navigate, Route, Routes, useInRouterContext, useParams, useSearchParams } from "react-router-dom";
import { MeoTerminalRoute } from "./MeoTerminalView";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { Microstructure } from "../market/Microstructure";
import { DEFAULT_PAIR, derivativesPath, exchangesPath, footprintPath, MEO_PATH, microPath, validPair } from "../market/paths";
import { RankHistory } from "../market/RankHistory";
import { ScannerRadar } from "../market/ScannerRadar";
import { Derivatives } from "../market/tape/Derivatives";
import { Exchanges } from "../market/tape/Exchanges";
import { Traders } from "../market/tape/Traders";
import { Footprint } from "../market/tape/Footprint";
import "../market-catalogue.css";
import "../market-venues.css";
import "../market-navigation.css";

// EX-MKT-04 (2026-12-24, décision Mathieu) : Marché s'ouvre sur le Scanner Radar, avec Microstructure en
// second onglet. Remplace le choix du 2026-12-08 (Terminal MEO seul) : MEO reste joignable à /meo, en diagnostic.
// Une seule vue est montée à la fois : la collecte MEO ne tourne que lorsque son diagnostic est ouvert.

export type MarketProduct = "spot" | "spot-radar" | "signals-demo";
// Scanner refonte (2026-11-23): Bulles Intraday is retired. An old bookmark
// (`intraday=1`, `product=intraday`) opens the Classement du jour and its obsolete
// parameter is dropped with replace, like `radar=0` since M1-C3 (EO-024).
export function marketProduct(params: URLSearchParams): MarketProduct {
  if (params.get("product") === "spot-radar") return "spot-radar";
  if (params.get("product") === "signals-demo") return "signals-demo";
  return "spot";
}
// Terminal live was merged into the Moniteur de marché (2026-11-23): `product=live` is obsolete too.
const OBSOLETE = (params: URLSearchParams) => params.has("radar") || params.has("intraday") || params.get("product") === "intraday" || params.get("product") === "live";

/** Scanner (Moniteur de marché, Radar Spot, Radar de signaux). Retiré de la navigation le
 * 2026-12-08 (décision Mathieu : le domaine Marché = un seul bloc, le Terminal MEO) ; gardé dans
 * le code (ARCHIVE) tant que son retrait n'est pas classé (CLAUDE.md §5). */
export const RadarPanel: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const product = marketProduct(params);
  const [selection, setSelection] = useState<string[]>([]);
  // Scanner V1: every sub-view below shows only rows admitted by the current
  // common universe (four market proofs). No universe => no current row.
  const universe = useScannerUniverse();
  const byAsset = universe.state !== "LOADING" && universe.doc?.schema_version === "scanner-universe/1.1.0";
  const gate = { admitted: admittedMexcSpot(universe), keys: admittedKeys(universe), state: universe.state, byAsset, ...(() => { const a = mexcSpotAssets(universe); return { markets: new Map([...a].map(([k, v]) => [k, v.count])), classes: new Map([...a].map(([k, v]) => [k, v.cls])) }; })() };
  const toggleSelection = (id: string) => setSelection(previous =>
    previous.includes(id) ? previous.filter(item => item !== id) : [...previous, id]);
  const legacy = OBSOLETE(params);
  useEffect(() => {
    if (!legacy) return;
    const query = new URLSearchParams(params);
    query.delete("radar"); query.delete("intraday");
    if (query.get("product") === "intraday" || query.get("product") === "live") query.delete("product");
    setParams(query, { replace: true });
  }, [legacy, params, setParams]);
  // Product choice is a sub-view of Radar: written to the URL with replace so it
  // survives a reload without adding history entries (same as the former local state).
  const select = (next: MarketProduct) => {
    const query = new URLSearchParams(params);
    query.delete("radar"); query.delete("intraday"); query.delete("product");
    if (next !== "spot") query.set("product", next);
    setParams(query, { replace: true });
  };
  // Scanner S3: search (q) and coverage filter (cov) live in the URL, written with
  // replace; every other parameter (product…) is kept. Values read from the URL
  // are bounded here; an out-of-bounds value is rewritten, never trusted.
  const assetQuery = normalizeQuery(params.get("q"));
  const assetCov = parseCoverage(params.get("cov"));
  useEffect(() => {
    const clean = withAssetSearch(params, assetQuery, assetCov);
    if (clean.toString() !== params.toString()) setParams(clean, { replace: true });
  }, [params, assetQuery, assetCov, setParams]);
  const assetSearch = { q: assetQuery, cov: assetCov, set: (q: string, cov: typeof assetCov) => setParams(withAssetSearch(params, q, cov), { replace: true }) };
  return <>
    <ScannerUniverse view={universe} search={assetSearch} />
    <div className="market-display-choice" role="group" aria-label="Produit du scanner">
      <button type="button" aria-pressed={product === "spot"} onClick={() => select("spot")}>Moniteur de marché</button>
      <button type="button" aria-pressed={product === "spot-radar"} onClick={() => select("spot-radar")}>Radar Spot</button>
      <button type="button" aria-pressed={product === "signals-demo"} onClick={() => select("signals-demo")}>Radar de signaux · Démo</button>
    </div>
    {legacy ? null : product === "signals-demo" ? <SignalsRadar doc={signalsDemo as unknown as SignalsDoc} demo />
      : product === "spot-radar" ? <SpotRadarMap gate={gate} />
      : <SymbolScanner selection={selection} onSelect={toggleSelection} gate={gate} />}
  </>;
};

const MeoDiagnostic: React.FC = () => <>
  <Link className="module-secondary-link" to={MARKET_BASE}>← Scanner Radar</Link>
  <MeoTerminalRoute />
</>;

const Panel: React.FC<{ view: string; children: React.ReactNode }> = ({ view, children }) =>
  <div id="market-panel" data-testid="market-panel" data-market-view={view}>{children}</div>;

/** Vue d'un actif : une adresse illisible revient à l'actif proposé. */
const Pair: React.FC<{ view: React.FC<{ symbol: string }>; path: (pair: string) => string }> = ({ view: View, path }) => {
  const { symbol } = useParams();
  return validPair(symbol) ? <View key={symbol} symbol={symbol} /> : <Navigate to={path(DEFAULT_PAIR)} replace />;
};

const MarketWorkspace: React.FC = () => <div className="market-workspace" data-testid="market-workspace">
  <Routes>
    <Route index element={<Panel view="scanner"><ScannerRadar /></Panel>} />
    <Route path="microstructure/:symbol" element={<Panel view="microstructure"><Microstructure /></Panel>} />
    <Route path="microstructure" element={<Navigate to={microPath(DEFAULT_PAIR)} replace />} />
    {([["footprint", Footprint, footprintPath], ["derives", Derivatives, derivativesPath], ["exchanges", Exchanges, exchangesPath]] as const).flatMap(([name, view, path]) => [
      <Route key={name} path={`${name}/:symbol`} element={<Panel view={name}><Pair view={view} path={path} /></Panel>} />,
      <Route key={`${name}/`} path={name} element={<Navigate to={path(DEFAULT_PAIR)} replace />} />])}
    <Route path="traders" element={<Panel view="traders"><Traders /></Panel>} />
    <Route path="historique" element={<Panel view="historique"><RankHistory /></Panel>} />
    <Route path="lmi/*" element={<Navigate to={microPath(DEFAULT_PAIR)} replace />} />
    <Route path="meo" element={<Panel view="meo"><MeoDiagnostic /></Panel>} />
    {["meo/*", "venues/*", "flow/*"].map(path => <Route key={path} path={path} element={<Navigate to={MEO_PATH} replace />} />)}
    <Route path="*" element={<Navigate to={MARKET_BASE} replace />} />
  </Routes>
</div>;

// Inside the application the workspace uses the app router. Rendered alone
// (component tests), it gets its own in-memory router seeded from the current address.
export const MarketView: React.FC = () => {
  const routed = useInRouterContext();
  if (routed) return <MarketWorkspace />;
  const { pathname, search } = window.location;
  const start = (pathname === MARKET_BASE || pathname.startsWith(MARKET_BASE + "/") ? pathname : MARKET_BASE) + search;
  return <MemoryRouter initialEntries={[start]}>
    <Routes><Route path={MARKET_BASE + "/*"} element={<MarketWorkspace />} /></Routes>
  </MemoryRouter>;
};
