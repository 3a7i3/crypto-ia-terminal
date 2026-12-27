// EX-MKT-18 : DOM + Tape. La fixture vient du relevé public réel du 2026-12-26 (BTC, six exchanges), passé dans le lecteur du serveur ;
// elle sert de forme et de valeurs connues, jamais de preuve de l'état du serveur.
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarketView } from "../views/MarketView";
import type { DomDoc } from "../market/tape/contract";
import raw from "./fixtures/marketDom.json";

let docs: { all: DomDoc; okx: DomDoc }, refusal: [number, string] | null, asked: string[];
const wait = () => act(async () => { await new Promise(done => setTimeout(done, 20)); });
beforeEach(() => {
  localStorage.clear();
  docs = structuredClone(raw) as unknown as typeof docs; refusal = null; asked = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input); asked.push(url);
    if (!url.includes("/market/tape/dom?")) return new Response(JSON.stringify({ error_code: "TEST" }), { status: 503 });
    if (refusal) return new Response(JSON.stringify({ error_code: refusal[1] }), { status: refusal[0] });
    return new Response(JSON.stringify(url.includes("source=OKX") ? docs.okx : docs.all));
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const open = async (query = "") => {
  render(<MemoryRouter initialEntries={["/paper-live/market/footprint/BTC_USDT?" + query]}><Routes><Route path="/paper-live/market/*" element={<MarketView />} /></Routes></MemoryRouter>);
  await wait();
};
const text = () => document.body.textContent!.replace(/\s/g, " ");
const book = () => within(screen.getByRole("table", { name: "Ordres en attente" }));

describe("DOM + Tape", () => {
  it("vit dans le Footprint, sous les bougies, sans onglet à part", async () => {
    await open();
    expect(screen.queryByRole("navigation", { name: "Vues du footprint" })).toBeNull();
    expect(asked.some(url => url.includes("/market/tape/dom?"))).toBe(true);
    expect(asked.some(url => url.includes("/market/tape/footprint?"))).toBe(true);
    expect(text()).not.toMatch(/undefined|NaN|\bnull\b|Infinity|\[object/);
  });
  it("range les six exchanges par distance, et un seul exchange par vrai prix", async () => {
    await open();
    expect(book().getAllByRole("rowheader").map(row => row.textContent![0])).toEqual([..."+++++", ..."−−−−−"]);
    cleanup();
    await open("&exchange=OKX");
    expect(book().getAllByRole("rowheader").at(-1)!.textContent!.replace(/\s/g, "")).toBe(String(docs.okx.bids[4].price));
  });
  it("écrit « non lu » pour une tranche inconnue et « ≥ » pour un minimum", async () => {
    Object.assign(docs.all.asks[2], { usdt: null, partial: true });
    Object.assign(docs.all.asks[3], { usdt: 12_000, partial: true, total_partial: true, wall: false });
    await open();
    const row = (name: string) => book().getByRole("rowheader", { name }).closest("tr")!;
    expect(row("+3")).toHaveTextContent("non lu");
    expect(row("+4").textContent).toMatch(/≥\s12\sk$/);
  });
  it("dit les carnets absents et les transactions coupées", async () => {
    docs.all.missing = ["HTX"]; docs.all.trades_partial = ["GATE"];
    await open();
    expect(text()).toContain("Carnet non lu : HTX");
    expect(text()).toContain("Gate : transactions incomplètes");
  });
  it("ne montre aucun carnet comme actuel quand rien n'est lu", async () => {
    Object.assign(docs.all, { asks: [], bids: [], late: true, balance: { buy_pct: null, reach: null } });
    Object.assign(docs.all.measures, { spread_bp: null, micro_bp: null, pressure_10s: null });
    await open();
    expect(text()).toContain("Aucun carnet récent.");
    expect(text()).toContain("La lecture du marché est arrêtée sur le serveur");
  });
  it("passe au relevé ordinaire quand la crypto n'est pas lue en continu, sans redemander le DOM", async () => {
    refusal = [404, "TAPE_DOM_NOT_READ"];
    await open(); await wait();
    expect(asked.some(url => url.includes("/tape/orders?"))).toBe(true);
    expect(text()).not.toContain("Le DOM en direct est lu");
  });
});
