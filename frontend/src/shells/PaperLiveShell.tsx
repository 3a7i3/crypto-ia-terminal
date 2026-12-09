import React from "react";
import { Outlet, useLocation } from "react-router-dom";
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
      "Capital et positions PAPER",
    ],
    "order-history": ["Positions", "Archive Advisor · historique des ordres PAPER."],
    lifecycle: [
      "Positions",
      "Comparaison publiée entre simulateur et PPL ; autorités distinctes.",
    ],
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
      {canonical ? <CanonicalOutlet /> : <Outlet />}
    </div>
  );
};
