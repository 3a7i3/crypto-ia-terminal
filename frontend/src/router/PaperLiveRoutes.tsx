import { WalletView } from "../views/WalletView";
import React, { useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import type { PaperLiveOutletContext } from "../shells/PaperLiveShell";
import { DecisionsView } from "../views/DecisionsView";
import { FinancialReconciliationView } from "../views/FinancialReconciliationView";
import { MarketView } from "../views/MarketView";
import { PaperPositionArchive } from "../views/PaperPositionArchive";
import { PaperOrderRegisterView } from "../views/PaperOrderRegisterView";
import { PortfolioView } from "../views/PortfolioView";
import { PiloteView } from "../views/PiloteView";
import { PaperOrdersView } from "../views/PaperOrdersView";
import { PendingPaperOrders } from "../views/PendingPaperOrders";
import { PplComparisonView } from "../views/PplComparisonView";
import { SystemView } from "../views/SystemView";
import { RuntimeServiceView } from "../views/RuntimeServiceView";
import { StorageView } from "../views/StorageView";
import { HostCapacityView } from "../views/HostCapacityCard";
import { ChainHealthView } from "../views/ChainHealthCard";
import { GeneralAgentsView } from "../views/GeneralAgentsView";
import { DataCatalogueView } from "../views/DataCatalogueCard";
import { SnapshotStatusBanner } from "../components/SnapshotStatusBanner";
import { PublicationStamp } from "../components/PublicationStamp";
import { useOperatorSnapshot } from "../lib/snapshotClient";
const CanonicalView: React.FC<{
  fallback?: React.ReactNode;
  children: (
    snapshot: NonNullable<PaperLiveOutletContext["activeSnapshot"]>,
  ) => React.ReactNode;
}> = ({ children, fallback }) => {
  const { snapshotState, activeSnapshot } =
    useOutletContext<PaperLiveOutletContext>();
  if (!activeSnapshot)
    return (
      <div data-testid="no-snapshot">
        {fallback}
        <details><summary>Diagnostic de la source</summary><SnapshotStatusBanner state={snapshotState} /></details>
      </div>
    );
  return (
    <>
      <PublicationStamp
        source="Projection opérateur"
        generatedAt={activeSnapshot.generated_at_utc}
        freshness={activeSnapshot.freshness_classification}
        age={activeSnapshot.snapshot_age_s}
      />
      {(activeSnapshot.runtime_state === "LAST_KNOWN" ||
        activeSnapshot.instance_relation !== "CURRENT_INSTANCE") && (
        <p className="home-notice">
          Capture antérieure ou instance non vérifiée : aucune activité actuelle
          attestée.
        </p>
      )}
      <details className="snapshot-source-details">
        <summary>Source et identité de la capture</summary>
        <dl>
          <dt>Relation d’instance</dt>
          <dd data-testid="instance-relation">
            {activeSnapshot.instance_relation}
          </dd>
          <dt>État de la capture</dt>
          <dd data-testid="runtime-state">{activeSnapshot.runtime_state}</dd>
          <dt>Identifiant</dt>
          <dd>{activeSnapshot.snapshot_id}</dd>
          <dt>Source SHA</dt>
          <dd>{activeSnapshot.source_sha ?? "Inconnu"}</dd>
          <dt>Preuve SHA</dt>
          <dd>{activeSnapshot.runtime_sha_evidence_status}</dd>
          <dt>Motif</dt>
          <dd>{activeSnapshot.stale_reason ?? "Non disponible"}</dd>
        </dl>
      </details>
      {children(activeSnapshot)}
    </>
  );
};
// M1-C1 (EO-022, D-C4): Microstructure is a top-level Market destination
// (/paper-live/market/lmi) instead of a <details> below every Market view.
export const MarketRoute: React.FC = () => <MarketView />;
export const PortfolioRoute: React.FC = () => <PaperOrdersView />;
export const AdvisorPortfolioRoute: React.FC = () => (
  <>
    <CanonicalView fallback={<><PortfolioView /><PendingPaperOrders /></>}>
      {(snapshot) => <><PortfolioView snapshot={snapshot} /><PendingPaperOrders publication={snapshot.portfolio.pending_paper_orders} /></>}
    </CanonicalView>
    {import.meta.env.DEV && <PaperOrderRegisterView />}
    <PaperPositionArchive />
  </>
);
/** PILOTE-01 : domaine Pilote (capital + stratégies), source indépendante de la projection Advisor. */
export const WalletRoute: React.FC = () => <WalletView />;
export const PiloteRoute: React.FC = () => <PiloteView />;
export const DecisionsRoute: React.FC = () => (
  <CanonicalView fallback={<DecisionsView />}>
    {(snapshot) => <DecisionsView snapshot={snapshot} />}
  </CanonicalView>
);
export const PaperOrderHistoryRoute: React.FC = () => (
  <section className="mobile-panel">
    <h2>Historique des ordres PAPER</h2>
    <div className="technical-table" role="region" aria-label="Historique des ordres PAPER" tabIndex={0}>
      <table>
        <thead><tr>{["Date UTC", "Ordre", "Décision", "Position", "Symbole", "Sens", "État"].map(label =>
          <th key={label} scope="col">{label}</th>
        )}</tr></thead>
        <tbody><tr><td colSpan={7}><span role="status">En attente d’une publication des ordres de la session.</span></td></tr></tbody>
      </table>
    </div>
  </section>
);
export const LifecycleRoute: React.FC = () => <PplComparisonView />;
export const FinanceRoute: React.FC = () => <FinancialReconciliationView />;
const AdvisorDiagnostics: React.FC = () => {
  const state = useOperatorSnapshot();
  return state.status === "success" ? (
    <>
      <PublicationStamp
        source="Projection opérateur · diagnostic"
        generatedAt={state.snapshot.generated_at_utc}
        freshness={state.snapshot.freshness_classification}
        age={state.snapshot.snapshot_age_s}
      />
      <SystemView snapshot={state.snapshot} />
    </>
  ) : (
    <SnapshotStatusBanner state={state} />
  );
};
/** Système = une seule page « État de la machine » (décision opérateur 2026-12-08 14:43Z) :
 *  chaîne MEO → Pilote, capacités des VM, agents qui surveillent la machine, services et stockage.
 *  L'ancien onglet MOC Visual (démonstration synthétique) est archivé ; son lien revient ici. */
/** Sections pliables de Système : l'état ouvert/fermé est mémorisé sur cet appareil seulement. */
function foldProps(key: string, defaultOpen: boolean) {
  const storageKey = `cat.system.fold.${key}`;
  let open = defaultOpen;
  try { const saved = window.localStorage.getItem(storageKey); if (saved !== null) open = saved === "1"; } catch { /* stockage indisponible */ }
  return {
    open,
    onToggle: (e: React.SyntheticEvent<HTMLDetailsElement>) => {
      try { window.localStorage.setItem(storageKey, e.currentTarget.open ? "1" : "0"); } catch { /* stockage indisponible */ }
    },
  };
}
export const SystemRoute: React.FC = () => {
  const [diagnostics, setDiagnostics] = useState(false);
  return (
    <>
      <details className="system-fold" data-testid="fold-chain" {...foldProps("chain", true)}>
        <summary><h2 className="system-section-title">Chaîne MEO → Pilote</h2><span>Chaque maillon et la mesure de stabilité</span></summary>
        <ChainHealthView />
      </details>
      <details className="system-fold" data-testid="fold-capacity" {...foldProps("capacity", false)}>
        <summary><h2 className="system-section-title">Capacités des VM</h2><span>Processeurs, mémoire, disques</span></summary>
        <HostCapacityView />
      </details>
      <details className="system-fold" data-testid="fold-agents" {...foldProps("agents", false)}>
        <summary><h2 className="system-section-title">Agents</h2><span>Surveillance de la machine et avis de l’expert</span></summary>
        <GeneralAgentsView />
      </details>
      <details className="system-fold" data-testid="fold-data" {...foldProps("data", false)}>
        <summary><h2 className="system-section-title">Données</h2><span>Catalogue de ce que la machine conserve</span></summary>
        <DataCatalogueView />
      </details>
      {/* 2026-12-09 (simplification) : l'ancien Advisor (service, DecisionPackets, diagnostic) et le détail des
          volumes (déjà résumés dans Capacités des VM) restent consultables, dans un seul pli d'archives. */}
      <details className="system-archives" data-testid="fold-services" {...foldProps("archives", false)}>
        <summary>Archives · ancien Advisor, stockage détaillé, journal des événements</summary>
        <div className="system-source-grid">
          <RuntimeServiceView />
          <StorageView />
        </div>
        <details
          className="module-details"
          onToggle={(e) => setDiagnostics(e.currentTarget.open)}
        >
          <summary>Diagnostic applicatif Advisor</summary>
          {diagnostics && <AdvisorDiagnostics />}
        </details>
        <Link className="module-secondary-link" to="/paper-live/events">
          Consulter le journal des événements →
        </Link>
      </details>
    </>
  );
};
