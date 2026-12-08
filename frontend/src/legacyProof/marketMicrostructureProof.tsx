// 2026-12-08 (décision Mathieu): Marché = le Terminal MEO seul ; la vue Microstructure
// (LMI + panneau Footprint) n'est plus routée dans l'application. Cette page CI-only la
// monte inchangée pour que ses preuves visuelles (U3B, Footprint mobile) continuent de
// tourner. Servie seulement par les harnais de capture (serveur Vite de dev, ou le build
// séparé dist-legacy-proof) ; absente du bundle de production, sans service worker.
// Le bandeau dit ce qu'est la page ; il ne certifie aucun runtime.
import React from "react";
import ReactDOM from "react-dom/client";
import "../tokens.css";
import "../operator.css";
import "../clarity.css";
import "../mobile-operator.css";
import "../workspace.css";
import "../radar-polish.css";
import "../moc-controls.css";
import "../market-navigation.css";
import { MarketMicrostructureView } from "../views/MarketMicrostructureView";
import { applyTheme, readTheme } from "../lib/theme";

export const LEGACY_MICROSTRUCTURE_LABEL = "Preuve de compatibilité · Microstructure · vue retirée de l’application (archive)";

export const MarketMicrostructureProof: React.FC = () => (
  <div className="operator-shell" data-testid="legacy-proof">
    <main className="app-content">
      <p role="note" data-testid="legacy-proof-banner" className="home-notice">{LEGACY_MICROSTRUCTURE_LABEL}</p>
      <div className="market-workspace">
        <div id="market-panel" data-testid="market-panel" data-market-view="lmi">
          <MarketMicrostructureView />
        </div>
      </div>
    </main>
  </div>
);

applyTheme(readTheme());
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MarketMicrostructureProof />
  </React.StrictMode>,
);
