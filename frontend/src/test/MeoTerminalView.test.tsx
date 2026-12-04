import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MeoTerminalView } from "../views/MeoTerminalView";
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
    expect(screen.getByText("EXPERT AGENT")).toBeInTheDocument();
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
