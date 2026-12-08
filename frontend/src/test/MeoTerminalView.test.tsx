import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MeoTerminalRoute, MeoTerminalView } from "../views/MeoTerminalView";
import { fetchMeoFeed } from "../lib/meoFeedClient";
import { readMeoCollection, type MeoCollection } from "../lib/meoPublication";

const publication = {
  schema_version: "cat.meo.expert-publication/0.1",
  report_id: "DEMO-002",
  producer: { kind: "EXPERT_AGENT", id: "demo-expert" },
  market: { venue: "Kraken", market_type: "Spot", instrument_id: "BTC/USDT" },
  published_at: "2026-11-28T21:30:00Z",
  content: { media_type: "text/plain", body: "Rapport fictif. Texte <b>inerte</b>." },
  references: ["Référence de recette"],
  nature: "FICTIVE",
  extension: { retained: true },
};
const original = JSON.stringify(publication, null, 2) + "\n";
const second = JSON.stringify({ ...publication, report_id: "DEMO-001", published_at: undefined });
const demo = (...originals: string[]): MeoCollection => ({ kind: "demo", originals });

afterEach(() => vi.unstubAllGlobals());

describe("Terminal MEO", () => {
  it("displays a disconnected and empty terminal by default", () => {
    render(<MeoTerminalView />);
    expect(screen.getByText("OBSERVATEURS MEO · A01 A02 A03 A04 A05 A06")).toBeInTheDocument();
    expect(screen.queryByText("EXPERT AGENT")).toBeNull();
    expect(screen.getByText("NOT_CONNECTED")).toBeInTheDocument();
    expect(screen.getByText("PUBLICATIONS")).toBeInTheDocument();
    expect(screen.getByText("0")).toBeInTheDocument();
    expect(screen.queryByText("FICTIVE")).toBeNull();
  });

  it("sorts, searches and opens a demo report as inert text", () => {
    render(<MeoTerminalView collection={demo(second, original)} />);
    expect(screen.getAllByRole("listitem").map(item => item.querySelector("strong")?.textContent))
      .toEqual(["DEMO-002", "DEMO-001"]);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "DEMO-002" } });
    expect(screen.queryByText("DEMO-001")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /DEMO-002/ }));
    expect(screen.getByRole("heading", { name: "Rapport DEMO-002" })).toHaveFocus();
    expect(within(screen.getByRole("article")).getByText(publication.content.body)).toBeInTheDocument();
    expect(screen.queryByText("inerte")).toBeNull();
    expect(screen.getByText("Référence de recette")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retour au journal" }));
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("preserves the original payload and refuses conflicts, real or invalid demo entries", () => {
    expect(readMeoCollection(demo(original, original))).toEqual({
      reports: [{ publication, original }], errors: 0,
    });
    const result = readMeoCollection(demo(original, second, original.trim(),
      JSON.stringify({ ...publication, nature: "REAL" }),
      JSON.stringify({ ...publication, published_at: "2026-02-30T12:00:00Z" }),
      JSON.stringify({ ...publication, producer: { kind: "MOC", id: "moc" } })));
    expect(result.reports.map(item => item.original)).toEqual([second]);
    expect(result.errors).toBe(4);
  });

  it("copies the exact fictional text and downloads an intact original", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const createObjectURL = vi.fn().mockReturnValue("blob:test");
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe("demo-meo-DEMO-002.json");
    });
    try {
      render(<MeoTerminalView collection={demo(original)} />);
      fireEvent.click(screen.getByRole("button", { name: /DEMO-002/ }));
      fireEvent.click(screen.getByRole("button", { name: "Copier le rapport" }));
      await waitFor(() => expect(screen.getByText("Rapport copié.")).toBeInTheDocument());
      expect(writeText).toHaveBeenCalledWith(publication.content.body);
      fireEvent.click(screen.getByRole("button", { name: "Exporter l’original" }));
      const blob: Blob = createObjectURL.mock.calls[0][0];
      const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result as ArrayBuffer);
        reader.onerror = reject;
        reader.readAsArrayBuffer(blob);
      });
      expect(new TextDecoder().decode(bytes)).toBe(original);
      expect(click).toHaveBeenCalledOnce();
      await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith("blob:test"), { timeout: 1500 });
    } finally {
      click.mockRestore();
    }
  });
});

describe("Terminal MEO connected to the MEO-BTC-01 feed", () => {
  const real = JSON.stringify({
    ...publication, report_id: "MEO-BTC-20261206T103000Z", nature: "REAL", extension: undefined,
    content: { media_type: "text/plain", body: "Tranche BTC/USDT Kraken Spot. 10:30–10:35 : 42 trades." },
  });
  const connected = (...originals: string[]) => ({ kind: "connected" as const, originals,
    evidenceKind: "HISTORICAL" as "HISTORICAL" | "SYNTHETIC", generatedAt: "2026-12-06T10:45:00Z" });

  it("shows real sealed-slice reports as HISTORICAL, never as fictive", () => {
    render(<MeoTerminalView collection={connected(real)} />);
    expect(screen.getByText("CONNECTÉ · HISTORICAL")).toBeInTheDocument();
    expect(screen.getByText("~15 min (HISTORICAL, jamais LIVE)")).toBeInTheDocument();
    expect(screen.getByText("RÉEL · HISTORICAL")).toBeInTheDocument();
    expect(screen.queryByText("FICTIVE")).toBeNull();
    expect(screen.queryByText(/Démonstration/)).toBeNull();
  });

  it("refuses fictive publications in a real feed and real ones in a synthetic feed", () => {
    expect(readMeoCollection(connected(real, original)).errors).toBe(1);
    expect(readMeoCollection({ ...connected(real, original), evidenceKind: "SYNTHETIC" }).reports
      .map(r => r.publication.report_id)).toEqual(["DEMO-002"]);
  });

  it("names each MEO observer as producer and never calls the real 0.1 report an Expert Agent", () => {
    const observer = JSON.stringify({
      ...publication, schema_version: "cat.meo.expert-publication/0.2", report_id: "MEO-BTC-20261206T124741Z-A01",
      slice_id: "20261206T124741Z", nature: "REAL", extension: undefined,
      producer: { kind: "OBSERVER", id: "A01 Prix et structure", method: "STRUCT-OHLC-1 v1", family: "STRUCTURE",
        reporter: "meo-btc-rapporteur-deterministe/2" },
      content: { media_type: "text/plain", body: "Prix et structure · tranche 20261206T124741Z." },
    });
    render(<MeoTerminalView collection={connected(real, observer)} />);
    expect(screen.getByText("Observateur A01 Prix et structure · STRUCT-OHLC-1 v1")).toBeInTheDocument();
    expect(screen.getByText(/ancienne étiquette « Expert Agent » \(rapporteur, pas un agent\)/)).toBeInTheDocument();
    expect(screen.queryByText("EXPERT AGENT")).toBeNull();
    // A 0.2 publication cannot claim the Expert Agent, and a 0.1 one cannot claim an observer.
    expect(readMeoCollection(connected(
      JSON.stringify({ ...JSON.parse(observer), producer: { kind: "EXPERT_AGENT", id: "x" } }),
      JSON.stringify({ ...JSON.parse(real), producer: JSON.parse(observer).producer }))).errors).toBe(2);
  });

  it("shows the observer mini table and one separator per slice in the journal", () => {
    const pub = (sid: string, code: string, name: string, published: string) => JSON.stringify({
      ...publication, schema_version: "cat.meo.expert-publication/0.2", report_id: `MEO-BTC-${sid}-${code}`,
      slice_id: sid, nature: "REAL", extension: undefined, published_at: published,
      producer: { kind: "OBSERVER", id: `${code} ${name}`, method: "M-1 v1", family: "X",
        reporter: "meo-btc-rapporteur-deterministe/2" },
      content: { media_type: "text/plain", body: `${name} · tranche ${sid}.` },
    });
    render(<MeoTerminalView collection={connected(
      pub("20261206T130000Z", "A01", "Prix et structure", "2026-12-06T13:16:00Z"),
      pub("20261206T130000Z", "A06", "Qualité", "2026-12-06T13:16:00Z"),
      pub("20261206T124741Z", "A01", "Prix et structure", "2026-12-06T13:02:00Z"),
      pub("20261206T124741Z", "A04", "Activité", "2026-12-06T13:02:00Z"),
      pub("20261206T130000Z", "A05", "Volatilité", "2026-12-06T13:16:00Z"),
      JSON.stringify({ ...JSON.parse(real), report_id: "MEO-BTC-20261206T121500Z" }),
    )} />);
    const board = screen.getByRole("region", { name: "Observateurs" });
    const row = (label: RegExp) => within(board).getByRole("row", { name: label });
    expect(row(/A01 Structure/)).toHaveTextContent("13:00 UTC");
    expect(row(/A04 Activité/)).toHaveTextContent("12:47 UTC");
    expect(row(/A03 Liquidité/)).toHaveTextContent("Aucun rapport publié");
    expect(row(/A03 Liquidité/)).toHaveAttribute("data-state", "NONE");
    expect(row(/A05 Volatilité/)).toHaveTextContent("13:00 UTC");
    expect(row(/A05 Volatilité/)).toHaveAttribute("data-state", "PUBLISHED");
    expect(row(/A02 Flux/)).toHaveTextContent("Aucun rapport publié");
    expect(row(/A02 Flux/)).toHaveAttribute("data-state", "NONE");
    // The synthetic activity histogram is gone outside the demo.
    expect(screen.queryByRole("region", { name: "Historique d’activité" })).toBeNull();
    expect(screen.getByText("Tranche 13:00 UTC")).toBeInTheDocument();
    expect(screen.getByText("Tranche 12:47 UTC")).toBeInTheDocument();
    // A 0.1 report has no slice_id: its slice is read from its id, never invented.
    expect(screen.getByText("Tranche 12:15 UTC")).toBeInTheDocument();
    fireEvent.click(within(row(/A04 Activité/)).getByRole("button", { name: "Ouvrir" }));
    expect(screen.getByRole("article")).toHaveTextContent("Activité · tranche 20261206T124741Z.");
  });

  it("keeps its own button style: no MEO button falls under the app-wide rule for unclassed buttons", () => {
    const { container } = render(<MeoTerminalView collection={connected(real)} />);
    fireEvent.click(screen.getByRole("button", { name: /MEO-BTC-20261206T103000Z/ }));
    const buttons = [...container.querySelectorAll(".meo-terminal button")];
    expect(buttons.length).toBeGreaterThan(2);
    expect(buttons.filter(b => !b.hasAttribute("class"))).toEqual([]);
  });

  it("shows the expert review of the MEO slices with its own rules, never a market opinion", () => {
    const expert = {
      status: "OK" as const, total: 3, pending: 0,
      items: [{ verdict: "VALID", reason: null, summary: {
        published_utc: "2026-12-06T22:20:50Z", verdict: "A_SURVEILLER" as const,
        lecture: ["MEO BTC/USDT · tranche 20261206T220000Z · avis À surveiller.", "60 min sans tranche avant celle-ci : collecte interrompue ou relancée."],
        rules: [{ rule: "M3", outcome: "WARN", text: "Écart de 3600 s avec la tranche précédente (attendu ≤ 1200 s)." }],
        reviewed: { file: "20261206T220000Z", started_utc: "2026-12-06T22:00:00Z", result_status: "READ" },
        findings: { new: 0, known: 0, resolved: 0 }, unknowns: { new: 0, known: 0, resolved: 0 }, metrics_changed: [],
      } }],
    };
    render(<MeoTerminalView collection={connected(real)} expert={expert} />);
    const block = screen.getByRole("region", { name: "Avis de l’expert sur les tranches MEO" });
    expect(block).toHaveTextContent("À surveiller");
    expect(block).toHaveTextContent("Règles appliquées (M1–M5)");
    expect(block).toHaveTextContent("Tranche revue");
    expect(block).toHaveTextContent("Il ne dit rien du prix");
    expect(block.querySelectorAll("button")).toHaveLength(0);
  });

  it("shows no expert block outside a connected feed", () => {
    render(<MeoTerminalView expert={{ status: "LOADING" }} />);
    expect(screen.queryByRole("region", { name: "Avis de l’expert sur les tranches MEO" })).toBeNull();
  });

  it("keeps a feed failure visible instead of an empty journal", () => {
    render(<MeoTerminalView collection={{ kind: "unavailable", code: "MEO_PUBLICATIONS_MISSING" }} />);
    expect(screen.getByText("INDISPONIBLE")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("MEO_PUBLICATIONS_MISSING");
    expect(screen.getByRole("heading", { name: "Publications indisponibles" })).toBeInTheDocument();
  });

  it("reads the GET feed through the route component", async () => {
    const load = vi.fn(async () => connected(real));
    render(<MeoTerminalRoute load={load} refreshMs={60_000} />);
    expect(await screen.findByText("RÉEL · HISTORICAL")).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(1);
  });
});

describe("fetchMeoFeed", () => {
  const body = { schema: "cat.meo.publication-feed/0.1", generated_at: "2026-12-06T10:45:00Z",
    evidence_kind: "HISTORICAL", retention_days: 7, originals: ["{}"] };
  const respond = (status: number, value: unknown) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(value), { status })));

  it("maps 200 to connected and keeps the server code of a 503", async () => {
    respond(200, body);
    expect(await fetchMeoFeed()).toEqual({ kind: "connected", originals: ["{}"], evidenceKind: "HISTORICAL",
      generatedAt: "2026-12-06T10:45:00Z" });
    respond(503, { error_code: "MEO_PUBLICATIONS_NOT_CONFIGURED" });
    expect(await fetchMeoFeed()).toEqual({ kind: "unavailable", code: "MEO_PUBLICATIONS_NOT_CONFIGURED" });
    respond(200, { ...body, extra: 1 });
    expect(await fetchMeoFeed()).toEqual({ kind: "unavailable", code: "CONTRACT_INVALID" });
  });
});
