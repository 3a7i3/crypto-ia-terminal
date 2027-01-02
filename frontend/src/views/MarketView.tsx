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
import { MemoryRouter, Navigate, Route, Routes, useInRouterContext, useLocation, useParams, useSearchParams } from "react-router-dom";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { Microstructure } from "../market/Microstructure";
import { AssetPulse } from "../market/pulse/Asset";
import { Pulse } from "../market/pulse/Pulse";
import { booksPath, DEFAULT_PAIR, derivativesPath, exchangesPath, MACHINE_PATH, PULSE_PATH, pulsePath, STYLE_PARAM, validPair } from "../market/paths";
import { useMarketSources } from "../market/sources";
import { RadarBlock } from "../market/RadarBlock";
import { ChooseAsset, Derivatives } from "../market/tape/Derivatives";
import { Exchanges } from "../market/tape/Exchanges";
import { Traders } from "../market/tape/Traders";
import "../market-catalogue.css";
import "../market-venues.css";
import "../market-navigation.css";

// EX-MKT-04 (2026-12-24, décision Mathieu) : Marché s'ouvre sur le Scanner Radar, avec Microstructure en
// second onglet.
// 2027-01-01 (mandat MARCHÉ V3) : cinq onglets. Market Pulse remplace Microstructure, le Footprint est un style de Dérivés.
// Les anciennes adresses y mènent avec leur actif et leurs réglages ; aucun actif demandé n'est remplacé par un autre.
// 2026-12-26 (décision Mathieu) : plus de page MEO séparée. Ses carnets sont une vue d'Exchanges, et l'Accueil
// est devenu la ligne Machine du Radar. Classement, historique et machine tiennent dans un seul bloc, sans favoris. Une seule vue est montée à la fois.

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

const Panel: React.FC<{ view: string; children: React.ReactNode }> = ({ view, children }) =>
  <div id="market-panel" data-testid="market-panel" data-market-view={view}>{children}</div>;

/** Vue d'un actif. Une adresse illisible n'ouvre jamais un autre actif à sa place. */
const Pair: React.FC<{ view: React.FC<{ symbol: string }>; otherwise: React.ReactNode }> = ({ view: View, otherwise }) => {
  const { symbol } = useParams();
  return validPair(symbol) ? <View key={symbol} symbol={symbol} /> : <>{otherwise}</>;
};
/** Ancienne adresse : l'actif, l'exchange, la durée et la vue demandés suivent. */
const Moved: React.FC<{ to: (pair: string | null) => string; set?: Record<string, string> }> = ({ to, set = {} }) => {
  const { symbol } = useParams(), { search } = useLocation(), query = new URLSearchParams(search);
  for (const [name, value] of Object.entries(set)) query.set(name, value);
  return <Navigate to={{ pathname: to(validPair(symbol) ? symbol : null), search: query.toString() }} replace />;
};
const PulseHome: React.FC = () => useMarketSources().demo ? <Navigate to={pulsePath(DEFAULT_PAIR)} replace /> : <Panel view="pulse"><Pulse /></Panel>;
const PulseAsset: React.FC<{ symbol: string }> = ({ symbol }) => useMarketSources().demo ? <Microstructure /> : <AssetPulse symbol={symbol} />;

const MarketWorkspace: React.FC = () => <div className="market-workspace" data-testid="market-workspace">
  <Routes>
    <Route index element={<Panel view="scanner"><RadarBlock /></Panel>} />
    <Route path="pulse" element={<PulseHome />} />
    <Route path="pulse/:symbol" element={<Panel view="pulse"><Pair view={PulseAsset} otherwise={<Navigate to={PULSE_PATH} replace />} /></Panel>} />
    <Route path="derives" element={<Panel view="derives"><ChooseAsset /></Panel>} />
    <Route path="derives/:symbol" element={<Panel view="derives"><Pair view={Derivatives} otherwise={<Navigate to={derivativesPath()} replace />} /></Panel>} />
    <Route path="exchanges/:symbol" element={<Panel view="exchanges"><Pair view={Exchanges} otherwise={<Navigate to={exchangesPath(DEFAULT_PAIR)} replace />} /></Panel>} />
    <Route path="exchanges" element={<Navigate to={exchangesPath(DEFAULT_PAIR)} replace />} />
    {["microstructure", "microstructure/:symbol"].map(path => <Route key={path} path={path} element={<Moved to={pulsePath} />} />)}
    {["footprint", "footprint/:symbol"].map(path => <Route key={path} path={path} element={<Moved to={derivativesPath} set={{ [STYLE_PARAM]: "footprint" }} />} />)}
    <Route path="traders" element={<Panel view="traders"><Traders /></Panel>} />
    <Route path="lmi/*" element={<Navigate to={PULSE_PATH} replace />} />
    <Route path="machine" element={<Navigate to={MACHINE_PATH} replace />} />
    {["meo/*", "venues/*", "flow/*"].map(path => <Route key={path} path={path} element={<Navigate to={booksPath(DEFAULT_PAIR)} replace />} />)}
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
