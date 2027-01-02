import React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "./tokens.css";
import { Accueil } from "./views/Accueil";
import "./operator.css";
import "./clarity.css";
import "./mobile-operator.css";
import "./workspace.css";
import "./radar-polish.css";
import "./moc-controls.css";
import "./simplify.css";
import { AppFrame } from "./shells/AppFrame";
import { DirectionShell } from "./shells/DirectionShell";
import { PaperLiveShell } from "./shells/PaperLiveShell";
import { ResearchShell } from "./shells/ResearchShell";
import {
  DecisionsRoute,
  FinanceRoute,
  LifecycleRoute,
  MarketRoute,
  PortfolioRoute,
  AdvisorPortfolioRoute,
  PaperOrderHistoryRoute,
  PiloteRoute,
  WalletRoute,
  SystemRoute,
} from "./router/PaperLiveRoutes";

import { EventsView } from "./views/EventsView";
import { NotFoundView } from "./views/NotFoundView";
import { ResearchStrategyBoardView } from "./views/ResearchStrategyBoardView";
import { ResearchLabView } from "./views/ResearchLabView";
import { LabExperimentRegistry } from "./views/LabExperimentRegistry";
import { HOME_PATH } from "./lib/moduleNavigation";
import { MACHINE_PATH } from "./market/paths";

// Keep historical market bookmarks, including query-driven views.
const HomeRedirect: React.FC = () => {
  const { pathname, search } = useLocation();
  if (pathname === "/" && !search) return <Navigate to="/accueil" replace />;
  return <Navigate to={{ pathname: HOME_PATH, search }} replace />;
};

const App: React.FC = () => (
  <BrowserRouter>
    <Routes>
      <Route element={<AppFrame />}>
        <Route path="/" element={<HomeRedirect />} />
        <Route path="/accueil" element={<Accueil />} />
        <Route path="/paper-live" element={<PaperLiveShell />}>
          <Route index element={<HomeRedirect />} />
          {/* 2026-12-26 : un ancien favori ouvre la vue Machine du Marché. */}
          <Route path="overview" element={<Navigate to={MACHINE_PATH} replace />} />
          <Route path="market/*" element={<MarketRoute />} />
          <Route path="portfolio" element={<PortfolioRoute />} />
          <Route path="advisor-archive" element={<AdvisorPortfolioRoute />} />
          <Route path="wallet" element={<WalletRoute />} />
          <Route path="order-history" element={<PaperOrderHistoryRoute />} />
          <Route
            path="burn-in"
            element={<Navigate to="/paper-live/portfolio" replace />}
          />
          <Route path="pilote" element={<PiloteRoute />} />
          <Route path="decisions" element={<DecisionsRoute />} />
          <Route path="lifecycle" element={<LifecycleRoute />} />
          <Route path="finance" element={<FinanceRoute />} />
          <Route path="events" element={<EventsView />} />
          <Route path="system" element={<SystemRoute />} />
          <Route path="system/agents" element={<Navigate to="/paper-live/system" replace />} />
          <Route path="system/moc" element={<Navigate to="/paper-live/system" replace />} />
          <Route
            path="scores"
            element={<Navigate to="/paper-live/system" replace />}
          />
        </Route>
        <Route path="/direction" element={<DirectionShell />}>
          <Route index element={<HomeRedirect />} />
          {/* R-NEXT: the "Travaux et roadmap" page is retired (operator
              direction 2026-12-06, PR #633). Old bookmarks land on Système. */}
          <Route
            path="travaux"
            element={<Navigate to="/paper-live/system" replace />}
          />
        </Route>
        <Route path="/research" element={<ResearchShell />}>
          <Route index element={<ResearchLabView />} />
          <Route path="strategies" element={<ResearchStrategyBoardView />} />
          <Route path="experiences" element={<LabExperimentRegistry />} />
        </Route>
        <Route path="*" element={<NotFoundView />} />
      </Route>
    </Routes>
  </BrowserRouter>
);

export default App;
