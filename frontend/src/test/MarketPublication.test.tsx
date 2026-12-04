import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MarketPublicationNotice, MarketPublicationNoticeCard } from "../components/MarketPublicationNotice";
import { validateMarketPublication, type MarketPublication } from "../lib/marketPublication";

const GENERATED = "2026-10-29T05:32:36Z";
const qualified = (): MarketPublication => ({
  schema_version: "1.0.0", product: "MarketPublicationQualification", authority: "DATA_GOVERNANCE_REVIEW", mode: "READ_ONLY",
  publication_class: "HISTORICAL_FROZEN",
  artifact_sha256: "aed28d3835188b4722ac0abb697ad62d2ba75519f043f5553518953398117501",
  declaration: { catalogue_id: "D04", data_generated_at_utc: GENERATED, intended_use: "HISTORICAL_FROZEN",
    note: "Catalogue marché figé.", published_at_utc: "2026-10-31T08:05:27Z", reference: "#535" },
  checked_at_utc: "2026-12-04T02:00:00Z",
});
afterEach(() => vi.unstubAllGlobals());

describe("DATA-05 historical market publication", () => {
  it("labels the frozen #535 catalogue as historical without hiding STALE", () => {
    render(<MarketPublicationNoticeCard state={{ status: "success", snapshot: qualified() }} generatedAt={GENERATED} />);
    const note = screen.getByTestId("market-historical-publication");
    expect(note).toHaveTextContent("Publication historique gelée (#535)");
    expect(note).toHaveTextContent("Ce n’est pas le marché courant");
    expect(note).toHaveTextContent("« périmé » reste exact");
  });

  it("shows nothing for another publication, an undeclared artifact or a read failure", () => {
    const { container, rerender } = render(<MarketPublicationNoticeCard state={{ status: "success", snapshot: qualified() }} generatedAt="2026-12-04T00:00:00Z" />);
    expect(container).toBeEmptyDOMElement();
    const undeclared = { ...qualified(), publication_class: "UNDECLARED" as const, declaration: null };
    rerender(<MarketPublicationNoticeCard state={{ status: "success", snapshot: undeclared }} generatedAt={GENERATED} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<MarketPublicationNoticeCard state={{ status: "error", code: "MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE" }} generatedAt={GENERATED} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("reads its own GET route", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => qualified() } as Response);
    vi.stubGlobal("fetch", fetchMock);
    render(<MarketPublicationNotice generatedAt={GENERATED} />);
    expect(await screen.findByTestId("market-historical-publication")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/market-publication", { method: "GET", signal: expect.any(AbortSignal) });
  });

  it.each([
    (x: any) => { x.extra = 1; },
    (x: any) => { x.publication_class = "CURRENT"; },
    (x: any) => { x.declaration = null; },
    (x: any) => { x.publication_class = "UNDECLARED"; },
    (x: any) => { x.declaration.intended_use = "LIVE"; },
    (x: any) => { x.declaration.published_at_utc = "2026-10-28T00:00:00Z"; },
    (x: any) => { x.artifact_sha256 = "aed28d38"; },
  ])("refuses an invalid qualification (%#)", mutate => {
    const doc = qualified() as any;
    mutate(doc);
    expect(validateMarketPublication(doc)).toBe(false);
  });
});
