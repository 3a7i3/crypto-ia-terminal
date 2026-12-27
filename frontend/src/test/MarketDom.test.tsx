// EX-MKT-18 : DOM + Tape. La fixture vient du relevé public réel du 2026-12-26 (BTC, six exchanges), passé dans le lecteur du serveur ;
// elle sert de forme et de valeurs connues, jamais de preuve de l'état du serveur.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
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
    localStorage.setItem("cat.market.footprint.blocs", '{"murs":true,"agent":true}');
    await open();
    expect(book().getByText("Distance $")).toBeInTheDocument();
    expect(book().getByRole("rowheader", { name: "+1" })).toBeInTheDocument();
    expect(text()).toContain("Choisis un seul exchange pour suivre ses murs.");
    cleanup();
    await open("&exchange=OKX");
    expect(book().getByText("Prix $")).toBeInTheDocument();
    expect(document.querySelector(".mk-scroll[aria-label=\"Murs disparus\"]")!.querySelectorAll("tbody tr")).toHaveLength(docs.okx.walls_gone.length);
  });
  it("écrit « non lu » pour une tranche inconnue et « ≥ » pour un minimum", async () => {
    Object.assign(docs.all.asks[2], { usdt: null, partial: true });
    Object.assign(docs.all.asks[3], { usdt: 12_000, partial: true, total_partial: true, wall: false });
    await open();
    const row = (name: string) => book().getByRole("rowheader", { name }).closest("tr")!;
    expect(row("+3")).toHaveTextContent("non lu");
    expect(row("+4").textContent).toMatch(/≥\s12\sk≥/);
  });
  it("dit les carnets absents et les transactions coupées", async () => {
    docs.all.missing = ["HTX"]; docs.all.trades_partial = ["GATE"];
    await open();
    expect(text()).toContain("Pas de carnet actuel : HTX.");
    expect(text()).toContain("Transactions incomplètes depuis une minute : Gate.");
  });
  it("ne montre aucun carnet comme actuel quand rien n'est lu", async () => {
    Object.assign(docs.all, { asks: [], bids: [], late: true, balance: { buy_pct: null, reach: null } });
    Object.assign(docs.all.measures, { spread_bp: null, micro_bp: null, pressure_10s: null });
    await open();
    expect(text()).toContain("Aucun carnet lu en ce moment.");
    expect(text()).toContain("La lecture du marché est arrêtée sur le serveur");
  });
  it("demande le pas et la taille choisis", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: /^5\s\$$/ })); await wait();
    expect(asked.filter(url => url.includes("/dom?")).at(-1)).toContain("step=5");
    fireEvent.click(within(screen.getByRole("group", { name: "Taille minimale" })).getAllByRole("button")[2]); await wait();
    expect(asked.filter(url => url.includes("/dom?")).at(-1)).toContain("size=huge");
    fireEvent.click(screen.getByRole("button", { name: /^Affichage et outils/ }));
    fireEvent.click(screen.getByRole("button", { name: "DOM" }));
    expect(screen.queryByRole("table", { name: "Ordres en attente" })).toBeNull();
  });
  it("explique une crypto qui n'est pas lue en continu", async () => {
    refusal = [404, "TAPE_DOM_NOT_READ"];
    await open();
    expect(text()).toContain("Le DOM en direct est lu pour BTC, ETH et SOL.");
  });
});
