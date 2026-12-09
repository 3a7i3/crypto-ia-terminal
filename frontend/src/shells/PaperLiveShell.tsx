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
  const positions = useLocation().pathname.endsWith("/advisor-archive");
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
      "Archive Advisor · décisions",
      "Signaux observés, motifs de refus et traces de décision.",
    ],
    portfolio: [
      "Positions",
      "Activité du portefeuille PAPER",
    ],
    "order-history": ["Positions", "Archive Advisor · historique des ordres PAPER."],
    lifecycle: [
      "Positions",
      "Comparaison publiée entre simulateur et PPL ; autorités distinctes.",
    ],
    wallet: ["Wallet", "Évolution du capital PAPER"],
    "advisor-archive": ["Archive Advisor", "Positions et ordres publiés par l’ancien Advisor."],
    finance: [
      "Archive financière FIN",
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
  const canonical = key === "advisor-archive" || key === "decisions";
  return (
    <div data-testid="paper-live-shell">
      <ModuleHeading title={title} description={description} />
      {["portfolio", "wallet", "advisor-archive", "lifecycle", "order-history", "decisions", "finance"].includes(key) && (
        <nav className="module-subnav" aria-label="Vues Positions">
          <NavLink to="/paper-live/portfolio" data-testid="tab-portfolio">Activité</NavLink>
          <NavLink to="/paper-live/wallet">Wallet</NavLink>
        </nav>
      )}
      {canonical ? <CanonicalOutlet /> : <Outlet />}
      {["portfolio", "wallet", "advisor-archive", "lifecycle", "order-history", "decisions", "finance"].includes(key) && (
        <details className="paper-archives" open={!["portfolio", "wallet"].includes(key)} key={key}>
          <summary>Archives Advisor, FIN et PPL</summary>
          <nav className="module-subnav" aria-label="Archives">
            <NavLink to="/paper-live/advisor-archive" data-testid="archive-advisor">Positions Advisor</NavLink>
            <NavLink to="/paper-live/order-history">Historique des ordres</NavLink>
            <NavLink to="/paper-live/decisions" data-testid="tab-decisions">Décisions Advisor</NavLink>
            <NavLink to="/paper-live/finance" data-testid="tab-finance">Rapprochement FIN</NavLink>
            <NavLink to="/paper-live/lifecycle" data-testid="tab-ppl">Comparaison PPL</NavLink>
          </nav>
        </details>
      )}
    </div>
  );
};
