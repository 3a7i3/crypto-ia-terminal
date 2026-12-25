// EX-MKT-10 : vues sur transactions. La fixture est une réponse réelle de l'API (LINK, relevé public du 2026-12-25),
// raccourcie ; elle sert de forme et de valeurs connues, jamais de preuve de l'état du serveur.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarketView } from "../views/MarketView";
import { marksOf } from "../market/tape/Footprint";
import type { FootDoc } from "../market/tape/contract";
import { bubblesOf } from "../market/Microstructure";
import raw from "./fixtures/marketTape.json";

type Docs = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
let docs: Docs, status: Record<string, [number, string]>, asked: string[];
const BASE = "/api/operator/v1/market/tape/";
beforeEach(() => {
  localStorage.clear();
  docs = structuredClone(raw) as Docs; status = {}; asked = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input); asked.push(url);
    const view = url.startsWith(BASE) ? url.slice(BASE.length).split("?")[0] : "";
    const [code, body] = status[view] ? [status[view][0], { error_code: status[view][1] }] : view in docs ? [200, docs[view]] : [503, { error_code: "TEST" }];
    return new Response(JSON.stringify(body), { status: code as number });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const open = async (path: string) => {
  render(<MemoryRouter initialEntries={["/paper-live/market/" + path]}><Routes><Route path="/paper-live/market/*" element={<MarketView />} /></Routes></MemoryRouter>);
  await act(async () => { await new Promise(done => setTimeout(done, 20)); });
};
const last = (view: string) => new URLSearchParams([...asked].reverse().find(url => url.startsWith(BASE + view + "?"))!.split("?")[1]);
const text = () => document.body.textContent!.replace(/\s/g, " ");
const clean = () => expect(text()).not.toMatch(/undefined|NaN|\bnull\b|Infinity|\[object/);
const tab = (name: string) => fireEvent.click(screen.getByRole("link", { name }));

describe("Footprint", () => {
  const cellOf = (doc: FootDoc, bar: number, level: number) => {
    const box = screen.getByRole("region", { name: /^Footprint/ }), high = Math.max(...doc.bars.flatMap(b => b.levels.map(l => l[0])));
    return box.querySelectorAll("tbody tr")[high - level].querySelectorAll("td")[bar];
  };
  it("montre ventes à gauche et achats à droite, tels que lus, avec les déséquilibres du serveur", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, i = doc.bars.length - 2, bar = doc.bars[i];
    for (const [y, sell, buy] of bar.levels) {
      const cell = cellOf(doc, i, y), mark = bar.imbalance.find(item => item[0] === y);
      expect(cell.querySelector(".fp-sell")!.textContent).toBe(String(Math.round(sell / 1e3)));
      expect(cell.querySelector(".fp-buy")!.textContent).toBe(String(Math.round(buy / 1e3)));
      expect(cell.querySelector(".fp-sell")!.hasAttribute("data-imb")).toBe(mark?.[1] === 1);
      expect(cell.querySelector(".fp-buy")!.hasAttribute("data-imb")).toBe(mark?.[2] === 1);
    }
    expect(cellOf(doc, i, bar.poc!)).toHaveAttribute("data-poc");
    clean();
  });
  it("ouvre le détail d'un prix avec sa diagonale, puis les transactions de cette bougie", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, i = doc.bars.length - 2, bar = doc.bars[i];
    fireEvent.click(cellOf(doc, i, 1602));
    const detail = screen.getByRole("status", { name: "Détail du prix" });
    expect(detail).toHaveTextContent("Ventes : 131 k $, contre achats à 8,015 : 20,7 k $ · déséquilibre ×3");
    expect(detail).toHaveTextContent("Achats : 36,1 k $, contre ventes à 8,005 : 46 k $");
    fireEvent.click(within(detail).getByRole("button", { name: /Voir les transactions/ }));
    await screen.findByRole("region", { name: "Plus grosses transactions de la bougie" });
    expect([last("executions").get("from"), last("executions").get("to")]).toEqual([String(bar.at), String(bar.at + 300_000)]);
  });
  it("signale une bougie incomplète et ne montre pas un zéro à la place d'une valeur inconnue", async () => {
    for (const other of docs.footprint.bars) other.gaps = [];
    const bar = docs.footprint.bars.at(-1); bar.gaps = ["MEXC"]; bar.oi_delta = null;
    await open("footprint/LINK_USDT");
    expect(screen.getByTitle("Lecture incomplète : MEXC")).toBeInTheDocument();
    expect(text()).toContain("MEXC pas lu en entier. Les montants sont des minimums.");
    expect([...document.querySelectorAll(".fp-box tfoot tr")].at(-1)!.lastElementChild!.textContent).toBe("—");
  });
  it("garde les outils, change le seuil et passe par les autres vues", async () => {
    await open("footprint/LINK_USDT");
    const naked = screen.getByRole("button", { name: "POC non revisité" });
    expect(document.querySelectorAll(".fp-p")).toHaveLength(0);
    fireEvent.click(naked);
    expect(document.querySelectorAll(".fp-p")).toHaveLength(docs.footprint.readings.naked_poc.length);
    expect(JSON.stringify(localStorage)).toContain("naked");
    fireEvent.click(screen.getByRole("button", { name: "×2" }));
    await waitFor(() => expect(last("footprint").get("ratio")).toBe("2"));
    for (const name of ["Delta", "Clusters", "Signaux"]) { tab(name); await act(async () => {}); clean(); }
    expect(text()).toContain("observation seulement");
  });
  it("une zone va de sa bougie à celle qui la traverse, sans la comprendre", () => {
    const doc = structuredClone(raw.footprint) as unknown as FootDoc;
    doc.readings.zones = [{ bar: 2, until: 4, low: 10, high: 12, side: "buy" }] as FootDoc["readings"]["zones"];
    const marks = marksOf(doc, { profile: false, zones: true, vwap: false, unfinished: false, absorption: false, naked: false, divergence: false });
    expect([1, 2, 3, 4].map(bar => marks.get(`${bar}|11`)?.zone)).toEqual([undefined, "buy", "buy", undefined]);
  });
  it("demande chaque type de profil et refuse une plage inversée sans rien envoyer", async () => {
    await open("footprint/LINK_USDT");
    fireEvent.click(screen.getByRole("button", { name: "Plage fixe" }));
    await waitFor(() => expect([last("profile").get("range"), last("profile").get("from"), last("profile").get("to")]).toEqual(["fixed", "8", "12"]));
    const count = asked.filter(url => url.includes("/profile")).length;
    fireEvent.change(screen.getByLabelText("De"), { target: { value: "20" } });
    expect(screen.getByText("Choisis une heure de fin après le début.")).toBeInTheDocument();
    expect(asked.filter(url => url.includes("/profile"))).toHaveLength(count);
    fireEvent.click(screen.getByRole("button", { name: "TPO 30 min" }));
    await waitFor(() => expect([last("profile").get("kind"), last("profile").get("range")]).toEqual(["tpo", "sessions"]));
  });
});

describe("Dérivés et exchanges", () => {
  it("passe par les quatre vues sans inventer de variation", async () => {
    docs.derivatives.oi.window_pct = null; docs.derivatives.oi.changes_pct = { "1": null, "4": null, "24": null };
    await open("derives/LINK_USDT");
    expect(text()).toContain("Variation pas encore connue");
    clean(); tab("Positions ouvertes");
    expect(screen.getAllByText("à venir").length).toBeGreaterThanOrEqual(3);
    expect(document.querySelector(".mk-cases [data-on]")).toBeNull();
    clean(); tab("Financement"); clean();
    tab("Liquidations"); await act(async () => {}); clean();
    expect(text()).toContain("Ce n’est pas une prévision.");
    fireEvent.click(screen.getByRole("button", { name: "×25" }));
    await waitFor(() => expect(last("derivatives").get("leverage")).toBe("25"));
  });
  it("entoure le cas du moment d'après le prix et les positions", async () => {
    docs.derivatives.oi.window_pct = -0.4; docs.derivatives.price_change_pct = 0.9;
    await open("derives/LINK_USDT?vue=positions");
    expect(document.querySelector(".mk-cases [data-on] b")!.textContent).toBe("Hausse par fermetures");
  });
  it("traduit le financement en dollars par jour, dans le bon sens", async () => {
    docs.derivatives.funding.per_day_pct = -0.03;
    await open("derives/LINK_USDT?vue=financement");
    expect(text()).toContain(`un long reçoit environ 3,00 $ par jour, et un short paie la même somme`);
  });
  it("dit qu'un volume incomplet est un minimum, et recalcule l'arbitrage côté serveur", async () => {
    docs.venues.rows[0].complete = false; docs.venues.rows[0].share_pct = null;
    await open("exchanges/LINK_USDT");
    const cells = within(screen.getByRole("region", { name: "Comparaison des exchanges" })).getAllByRole("row")[1].querySelectorAll("td, th");
    expect(cells[2].textContent).toMatch(/^≥ /); expect(cells[3].textContent).toBe("—");
    for (const name of ["Écarts", "Instruments", "Arbitrage"]) { tab(name); await act(async () => {}); clean(); }
    const days = screen.getByLabelText("Jours");
    fireEvent.change(days, { target: { value: "30" } }); fireEvent.blur(days);
    await waitFor(() => expect(last("venues").get("days")).toBe("30"));
    fireEvent.change(days, { target: { value: "0" } }); fireEvent.blur(days);
    expect(days).toHaveValue(30);
  });
});

describe("Microstructure", () => {
  it("filtre et fige le ruban", async () => {
    await open("microstructure/LINK_USDT?vue=ruban");
    const rows = () => within(screen.getByRole("region", { name: "Exécutions" })).getAllByRole("row").length - 1;
    expect(rows()).toBe(40);
    fireEvent.click(screen.getByRole("button", { name: "Ventes" }));
    expect(rows()).toBe(docs.live.recent.filter((row: number[]) => row[4] === 0).length);
    fireEvent.click(screen.getByRole("button", { name: "Figer" }));
    expect(screen.getByRole("button", { name: "Reprendre" })).toHaveAttribute("aria-pressed", "true");
    clean();
  });
  it("montre achats, ventes et grosses transactions", async () => {
    await open("microstructure/LINK_USDT?vue=cotes");
    expect(screen.getAllByRole("heading", { name: /^Achats et ventes/ })).toHaveLength(4);
    tab("Grosses transactions");
    expect(within(screen.getByRole("region", { name: "Plus grosses transactions" })).getAllByRole("row")).toHaveLength(41);
    fireEvent.click(screen.getByRole("button", { name: "Afficher la suite" }));
    expect(within(screen.getByRole("region", { name: "Plus grosses transactions" })).getAllByRole("row")).toHaveLength(46);
    clean();
  });
  it("pose chaque bulle sur la bougie de son heure, cinq au plus", () => {
    const tape = structuredClone(raw.micro) as never as Parameters<typeof bubblesOf>[1] & object;
    const rows = tape.bars.map(bar => ({ open_ms: bar.at }));
    const found = bubblesOf({ rows } as never, tape);
    expect(found.length).toBeGreaterThan(0); expect(found.length).toBeLessThanOrEqual(5);
    for (const item of found) expect(tape.bars[item.index].big![2]).toBe(item.volume_usdt);
    expect(bubblesOf({ rows: rows.map(row => ({ open_ms: row.open_ms + 1 })) } as never, tape)).toEqual([]);
  });
});

describe("Pannes", () => {
  it.each(["footprint", "derives", "exchanges"])("%s : une panne reste une panne", async path => {
    for (const view of Object.keys(docs)) status[view] = [503, "TAPE_NOT_CONFIGURED"];
    await open(path + "/LINK_USDT");
    expect(text()).toContain("pas encore installée sur le serveur");
    expect(document.querySelector("table")).toBeNull();
  });
  it("refuse une réponse d'un autre actif", async () => {
    docs.footprint.symbol = "BTC_USDT";
    await open("footprint/LINK_USDT");
    expect(text()).toContain("ne respectent pas leur contrat");
  });
  it("n'affiche aucune valeur dans Traders", async () => {
    await open("traders");
    expect(text()).toContain("Pas encore branché."); expect(asked).toEqual([]);
  });
});
