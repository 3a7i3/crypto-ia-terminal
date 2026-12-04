import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { DataCatalogueCard, DataCatalogueView } from "../views/DataCatalogueCard";
import { validateDataCatalogue } from "../lib/dataCatalogue";

// The versioned catalogue itself, as the API serves it (plus the review age).
const file = path.resolve(__dirname, "../../../docs/catalogue/CAT_DATA_CATALOGUE.json");
const fixture = () => ({ ...JSON.parse(fs.readFileSync(file, "utf8")), catalogue_age_s: 90_000 });
const response = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
afterEach(() => { vi.unstubAllGlobals(); });

describe("DATA-03 catalogue in Stockage", () => {
  it("accepts the versioned catalogue and shows the review date apart from live measures", async () => {
    const body = fixture();
    expect(validateDataCatalogue(body)).toBe(true);
    const fetchMock = vi.fn().mockResolvedValue(response(body));
    vi.stubGlobal("fetch", fetchMock);
    render(<DataCatalogueView />);
    const card = await screen.findByTestId("data-catalogue");
    await waitFor(() => expect(card).toHaveTextContent("25 ensembles"));
    expect(card).toHaveTextContent("il y a 1 j");
    expect(card).toHaveTextContent("pas une mesure continue");
    expect(card).toHaveTextContent("aucune durée n’est approuvée");
    expect(card).toHaveTextContent("Sans copie hors VPS observée7");
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/data-catalogue", { method: "GET", signal: expect.any(AbortSignal) });
  });

  it("keeps availability, freshness, quality and recovery separate and unknowns visible", () => {
    render(<DataCatalogueCard state={{ status: "success", snapshot: fixture() }} />);
    const d10 = screen.getByTestId("catalogue-D10");
    expect(d10).toHaveTextContent("Inaccessible au relevé");
    expect(d10).toHaveTextContent("Aucune copie hors VPS observée");
    expect(d10).toHaveTextContent("P : décision attendue");
    const d04 = screen.getByTestId("catalogue-D04");
    expect(d04).toHaveTextContent("Historique figé");
    expect(d04).toHaveTextContent("STALE pour un usage courant");
    expect(screen.getByTestId("catalogue-D20")).toHaveTextContent("Dernière production : Inconnu");
    expect(screen.getByTestId("catalogue-D01")).toHaveTextContent("Aucune durée approuvée");
  });

  it("removes every value when the source fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ error_code: "DATA_CATALOGUE_MISSING" }, false)));
    render(<DataCatalogueView />);
    const card = await screen.findByTestId("data-catalogue");
    await waitFor(() => expect(card).toHaveTextContent("Catalogue indisponible"));
    expect(card).toHaveTextContent("DATA_CATALOGUE_MISSING");
    expect(card).not.toHaveTextContent("ensembles");
  });

  it.each([
    (x: any) => { x.extra = 1; },
    (x: any) => { x.mode = "READ_WRITE"; },
    (x: any) => { x.catalogue_age_s = -1; },
    (x: any) => { x.catalogue_age_s = 1.5; },
    (x: any) => { x.entries = []; },
    (x: any) => { x.entries.push({ ...x.entries[0] }); },
    (x: any) => { x.entries[0].catalogue_status = "ABSENT"; },
    (x: any) => { x.entries[0].off_vps_copy = "BACKED_UP"; },
    (x: any) => { x.entries[0].observed_at = "2026-12-04T00:00Z"; },
    (x: any) => { x.entries[0].retention = { category: "x" }; },
    (x: any) => { x.entries[0].label = ""; },
    (x: any) => { x.source.sha256 = "abc"; },
  ])("refuses an invalid document (%#)", mutate => {
    const body = fixture();
    mutate(body);
    expect(validateDataCatalogue(body)).toBe(false);
  });
});
