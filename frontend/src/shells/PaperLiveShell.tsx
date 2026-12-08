import React from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useOperatorSnapshot, type SnapshotState } from "../lib/snapshotClient";
import type { OperatorSnapshot } from "../types";
import { ModuleHeading } from "../components/ModuleHeading";
import { ModeBadge } from "../components/ModeBadge";
export interface PaperLiveOutletContext {
  snapshotState: SnapshotState;
  activeSnapshot: OperatorSnapshot | null;
}
// Only dependent routes mount this reader. Independent modules never fetch Advisor.
const CanonicalOutlet: React.FC = () => {
  const snapshotState = useOperatorSnapshot();
  const positions = useLocation().pathname.endsWith("/portfolio");
  return (
    <>
      {!positions && (
        <span className="module-mode">
          <ModeBadge
            mode={
              snapshotState.status === "success"
                ? snapshotState.snapshot.portfolio.mode
                : undefined
            }
          />
        </span>
      )}
      <Outlet
        context={
          {
            snapshotState,
            activeSnapshot:
              snapshotState.status === "success"
                ? snapshotState.snapshot
                : null,
          } satisfies PaperLiveOutletContext
        }
      />
    </>
  );
};
export const PaperLiveShell: React.FC = () => {
  const { pathname } = useLocation();
  // Old venues/flow bookmarks redirect to radar.
  const key =
    pathname === "/paper-live/market" || pathname.startsWith("/paper-live/market/")
      ? "market"
      : pathname.startsWith("/paper-live/system/")
        ? "system"
        : (pathname.split("/").at(-1) ?? "");
  const headings: Record<string, [string, string]> = {
    market: ["Marché", "Terminal MEO · BTC/USDT Kraken Spot"],
    pilote: [
      "Pilote",
      "Capital et stratégies · le système choisit ses stratégies et gère son risque, sur tout l'univers comparable MEO (PAPER).",
    ],
    decisions: [
      "Décisions",
      "Signaux observés, motifs de refus et traces de décision.",
    ],
    portfolio: [
      "Positions",
      "Ordres PAPER du Pilote : en cours et passés. Ancien Advisor archivé plus bas.",
    ],
    "order-history": ["Positions", "Historique des ordres PAPER de la session."],
    lifecycle: [
      "Positions",
      "Comparaison publiée entre simulateur et PPL ; autorités distinctes.",
    ],
    finance: [
      "Wallet",
      "Montants FIN, frais et rapprochements. Historique PPL séparé.",
    ],
    events: [
      "Événements",
      "Journal publié des événements, dans son périmètre de couverture.",
    ],
    system: [
      "Système",
      "État de la machine : capacités des VM, agents, services et stockage ; aucune santé globale déduite.",
    ],
  };
  const [title, description] = headings[key] ?? [
    "Module",
    "Source de présentation en lecture seule.",
  ];
  const canonical = key === "portfolio" || key === "decisions";
  return (
    <div data-testid="paper-live-shell">
      <ModuleHeading title={title} description={description} />
      {(key === "portfolio" || key === "lifecycle" || key === "order-history" ||
        key === "decisions" || key === "finance") && (
        <nav className="module-subnav" aria-label="Vues Positions">
          <NavLink to="/paper-live/portfolio" data-testid="tab-portfolio">
            Positions observées
          </NavLink>
          <NavLink to="/paper-live/order-history">Historique des ordres</NavLink>
          <NavLink to="/paper-live/lifecycle" data-testid="tab-ppl">
            Comparaison PPL
          </NavLink>
          {/* 2026-12-08 : Décisions et Wallet de l'ancien Advisor sont archivés ici ; le Pilote les remplace. */}
          <NavLink to="/paper-live/decisions" data-testid="tab-decisions">
            Décisions Advisor
          </NavLink>
          <NavLink to="/paper-live/finance" data-testid="tab-finance">
            Wallet
          </NavLink>
        </nav>
      )}
      {canonical ? <CanonicalOutlet /> : <Outlet />}
    </div>
  );
};
