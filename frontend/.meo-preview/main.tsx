import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "../src/tokens.css";
import "../src/workspace.css";
import "./preview.css";
import { applyTheme, type Theme } from "../src/lib/theme";
import { type MeoCollection } from "../src/lib/meoPublication";
import { MeoTerminalView } from "../src/views/MeoTerminalView";
import { syntheticActivity } from "./activity-fixture";

const demoReport = {
  schema_version: "cat.meo.expert-publication/0.1",
  producer: { kind: "EXPERT_AGENT", id: "MEO_EXPERT_DEMO" },
  market: { venue: "Kraken", market_type: "Spot", instrument_id: "BTC/USDT" },
  nature: "FICTIVE",
};
const demo: MeoCollection = { kind: "demo", originals: [
  JSON.stringify({ ...demoReport, report_id: "DEMO-001",
    content: { media_type: "text/plain", body: "Rapport fictif. Cet exemple illustre un rapport dont l’heure de publication et la période analysée ne sont pas renseignées." },
  }, null, 2) + "\n",
  JSON.stringify({ ...demoReport, report_id: "EXPERT REPORT #003", published_at: "2026-11-29T00:47:56Z",
    analysis_period: { start_at: "2026-11-29T00:33:32Z", end_at: "2026-11-29T00:47:56Z" },
    content: { media_type: "text/plain", body: "Rapport fictif.\nTYPE         RAPPORT CONSOLIDÉ\nRÉFÉRENCE    DEMO-REF-01\nPÉRIODE      00:33–00:47 UTC\n\nExemple de publication Expert Agent." },
    references: ["DEMO-REF-01 · référence fictive"],
    limitations: ["Exemple créé pour tester la consultation. Aucune observation de marché."],
  }, null, 2) + "\n",
  JSON.stringify({ ...demoReport, report_id: "EXPERT REPORT #002", published_at: "2026-11-29T00:22:03Z",
    content: { media_type: "text/plain", body: "Rapport fictif. Exemple de rapport antérieur pour tester le recadrage dans l’historique." },
  }, null, 2) + "\n",
] };

function Preview() {
  const [mode, setMode] = useState<"empty" | "demo">("empty");
  const [theme, setTheme] = useState<Theme>("dark");
  useEffect(() => applyTheme(theme), [theme]);
  return <>
    <header className="preview-header">

      <div className="preview-controls">
        <div role="group" aria-label="Scénario de test">
          <button aria-pressed={mode === "empty"} onClick={() => setMode("empty")}>État vide</button>
          <button aria-pressed={mode === "demo"} onClick={() => setMode("demo")}>Rapports fictifs</button>
        </div>
        <label>Thème <select value={theme} onChange={event => setTheme(event.target.value as Theme)}>
          <option value="light">Clair</option><option value="dark">Sombre</option>
        </select></label>
      </div>
    </header>
    <main className="preview-market">
      <header className="preview-market-header">
        <div>Marché</div>
        <ul aria-label="Vues du marché dans CAT">
          <li>Scanner</li><li>Microstructure</li><li aria-current="page">Terminal MEO</li>
        </ul>
      </header>
      <MeoTerminalView key={mode} collection={mode === "demo" ? demo : undefined} activity={mode === "demo" ? syntheticActivity : undefined} />
    </main>
  </>;
}

createRoot(document.getElementById("root")!).render(<Preview />);
