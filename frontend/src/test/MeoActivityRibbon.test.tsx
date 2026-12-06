import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MeoActivityRibbon } from "../views/MeoActivityRibbon";
import type { SyntheticActivity } from "../lib/meoActivity";
import { MeoTerminalView } from "../views/MeoTerminalView";
import type { MeoCollection } from "../lib/meoPublication";

const now = Date.parse("2026-11-29T00:48:32Z");
const activity: SyntheticActivity = {
  kind: "SYNTHETIC", instrumentId: "BTC/USDT", start: now - 1_800_000, end: now,
  segments: [{ role: "expert", state: "RUNNING", start: now - 60_000, end: now - 40_000 }],
};

describe("MEO activity ribbon", () => {
  it("keeps production disconnected even when supplied with demo segments", () => {
    render(<MeoTerminalView activity={activity} />);
    expect(screen.getByText("NOT_CONNECTED")).toBeInTheDocument();
    expect(screen.queryByText("DEMO")).toBeNull();
    // Hors démo, l'histogramme synthétique n'est plus affiché du tout (O4).
    expect(screen.queryByRole("region", { name: "Historique d’activité" })).toBeNull();
    expect(screen.queryByLabelText("Expert · Démo")).toBeNull();
  });

  it("uses the selected report timestamp even when no Expert execution overlaps it", () => {
    const collection: MeoCollection = { kind: "demo", originals: [JSON.stringify({
      schema_version: "cat.meo.expert-publication/0.1",
      report_id: "Report 003",
      producer: { kind: "EXPERT_AGENT", id: "demo" },
      market: { venue: "Kraken", market_type: "Spot", instrument_id: "BTC/USDT" },
      nature: "FICTIVE",
      published_at: "2026-11-29T00:47:56Z",
      content: { media_type: "text/plain", body: "Rapport fictif. Test de la publication." },
    })] };
    render(<MeoTerminalView collection={collection} activity={activity} />);
    fireEvent.click(screen.getByRole("button", { name: /Report 003/ }));
    const ribbon = screen.getByRole("region", { name: "Historique d’activité" });
    expect(within(ribbon).getByRole("status")).toHaveTextContent("Publication à 00:47:56 UTC");
    expect(screen.getByRole("article")).toBeInTheDocument();
  });

  it("reframes covered history and returns to the current window", () => {
    render(<MeoActivityRibbon now={now} activity={activity} reportId="002" publication="2026-11-29T00:22:03Z" />);
    expect(screen.getByRole("status")).toHaveTextContent("Historique · Publication à 00:22:03 UTC");
    fireEvent.click(screen.getByRole("button", { name: "Revenir au présent" }));
    expect(screen.queryByRole("status")).toBeNull();
  });
});
