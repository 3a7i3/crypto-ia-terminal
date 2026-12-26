import { act, cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { biggestMoves, MarketMovesBar, SILENT_AFTER_MS } from "../components/MarketMovesBar";
import { RADAR_DEMO } from "../demo/marketDemo";
import type { RadarDoc, RadarRow, RadarState } from "../market/radarContract";
import { LIVE_SOURCES, MarketSourcesContext } from "../market/sources";

const S = "\u00a0", M = "\u2212";
const base = RADAR_DEMO.rows.find(row => row.status === "RANKED")!;
const row = (name: string, change_pct: number | null, extra: Partial<RadarRow> = {}): RadarRow => ({ ...base, symbol: `${name}_USDT`, base: name, change_pct, ...extra });
const doc: RadarDoc = { ...RADAR_DEMO, venues: RADAR_DEMO.venues.map(item => ({ ...item, listed: true, contracts: 2, read: 2 })), rows: [
  row("AAA", 1, { lead: { venue: "OKX", contract: "AAA", per: 1 } }), row("BBB", -7.25, { lead: { venue: "GATE", contract: "BBB", per: 1 } }), row("CCC", 3), row("DDD", -0.99),
  row("EEE", 50, { status: "EXCLUDED", reason: "BELOW_FLOOR", rank: null, lead: null })] };
const ready = (extra: object = {}): RadarState => ({ kind: "ready", doc, asOf: doc.window.end_ms + 8 * 60_000, late: false, ...extra });
const tree = (state: RadarState) => <MemoryRouter><MarketSourcesContext.Provider value={{ ...LIVE_SOURCES, useRadar: () => state }}><MarketMovesBar /></MarketSourcesContext.Provider></MemoryRouter>;
const bar = () => screen.getByTestId("moves-bar");
const moving = () => bar().querySelector(".moves-track") !== null;
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("MarketMovesBar", () => {
  it("classe les variations publiées par ampleur, dès 1 % en hausse ou en baisse, sans les actifs hors classement", () => {
    expect(biggestMoves(doc.rows).map(item => item.base)).toEqual(["BBB", "CCC", "AAA"]);
    expect(biggestMoves(doc.rows, 1)).toHaveLength(1);
  });

  it("montre la variation, l'exchange du prix et l'âge du relevé", () => {
    render(tree(ready()));
    const text = bar().textContent!;
    expect(text).toContain(`BBB${M}7,25${S}%Gate`);
    expect(text).toContain(`AAA+1,00${S}%OKX`);
    expect(text).toContain("Relevé il y a 8 min");
    expect(text).not.toMatch(/partiel|DDD|EEE|pb|plus cher/);
    expect(moving()).toBe(true);
  });

  it("nomme les exchanges non lus", () => {
    const venues: RadarDoc["venues"] = [{ venue: "HTX", listed: true, contracts: 2, read: 0, ranked: 0, unclassified: 0 }];
    render(tree(ready({ doc: { ...doc, venues } })));
    expect(bar().textContent).toContain("partiel : HTX non lu");
  });

  it.each<[string, RadarState, string]>([
    ["lecture coupée", ready({ interrupted: "dernière à 05:45" }), "Lecture interrompue. Dernier relevé il y a 8 min."],
    ["relevé en retard", ready({ late: true, asOf: doc.window.end_ms + 111 * 60_000 }), "Dernier relevé il y a 1 h 51 min."],
    ["source absente", { kind: "unavailable", title: "", detail: "La lecture a échoué." }, "La lecture a échoué."],
    ["première lecture", { kind: "loading" }, "Lecture des mouvements…"],
  ])("s'arrête et n'affiche aucune valeur : %s", (_, state, message) => {
    render(tree(state));
    expect(bar().textContent).toContain(message);
    expect(bar().textContent).not.toContain("%");
    expect(moving()).toBe(false);
  });

  it("dit qu'il n'y a pas de gros mouvement, avec l'âge du relevé", () => {
    render(tree(ready({ doc: { ...doc, rows: [row("DDD", -0.99)] } })));
    expect(bar().textContent).toContain("Aucun mouvement de 1 % ou plus. Relevé il y a 8 min.");
    expect(moving()).toBe(false);
  });

  it("s'arrête quand plus aucune réponse n'arrive, puis repart à la suivante", () => {
    vi.useFakeTimers();
    const first = ready();
    const { rerender } = render(tree(first));
    act(() => { vi.advanceTimersByTime(SILENT_AFTER_MS - 5_000); });
    expect(moving()).toBe(true);
    act(() => { vi.advanceTimersByTime(10_000); });
    expect(bar().textContent).toContain("Lecture interrompue. Dernier relevé il y a 9 min.");
    expect(moving()).toBe(false);
    rerender(tree(ready()));
    expect(moving()).toBe(true);
  });
});
