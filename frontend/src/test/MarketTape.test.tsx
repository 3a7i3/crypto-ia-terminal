// EX-MKT-10 : vues sur transactions. La fixture est une réponse réelle de l'API (LINK, relevé public du 2026-12-25),
// raccourcie ; elle sert de forme et de valeurs connues, jamais de preuve de l'état du serveur.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarketView } from "../views/MarketView";
import { marksOf } from "../market/tape/Footprint";
import type { FootDoc, OrdersDoc } from "../market/tape/contract";
import { usd } from "../market/tape/ui";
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
  it("une bougie jamais lue montre des tirets, pas des zéros", async () => {
    Object.assign(docs.footprint.bars[0], { buy: null, sell: null, delta: null, max: null, min: null, count: null, cvd: null, oi_delta: null, levels: [], gaps: ["OKX"] });
    await open("footprint/LINK_USDT");
    expect([...document.querySelectorAll(".fp-box tfoot tr")].map(row => row.querySelector("td")!.textContent)).toEqual(Array(6).fill("—"));
    clean();
  });
  const menu = () => fireEvent.click(screen.getByRole("button", { name: /^Affichage et outils/ }));
  const press = async (name: string) => { fireEvent.click(screen.getByRole("button", { name })); await act(async () => {}); };
  it("réunit bid × ask, delta et volume dans la même case, au choix, sans jamais la vider", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, i = doc.bars.length - 2, bar = doc.bars[i], [y, sell, buy] = bar.levels[0], cell = () => cellOf(doc, i, y);
    const thousands = (value: number) => String(Math.round(Math.abs(value) / 1e3));
    expect(cell().querySelector(".fp-volume")!.textContent).toBe(thousands(sell + buy));
    expect(cell().querySelector(".fp-delta")!.textContent).toBe(thousands(buy - sell) === "0" ? "0" : (buy > sell ? "+" : "\u2212") + thousands(buy - sell));
    menu(); await press("Bid × Ask"); await press("Clusters");
    expect(cell().querySelector(".fp-sell")).toBeNull();
    expect(cell().querySelector(".fp-volume")).toBeNull();
    await press("Delta");
    expect(cell().querySelector(".fp-delta")).not.toBeNull(); // le dernier contenu reste
    clean();
  });
  it("met le DOM + Tape dans le même bloc que le footprint, même quand le footprint est en panne", async () => {
    status.footprint = [503, "TAPE_EMPTY"]; status.dom = [404, "TAPE_DOM_NOT_READ"];
    await open("footprint/LINK_USDT?vue=dom");
    expect(document.querySelectorAll("[data-testid=footprint-reel] > .fp-one-block")).toHaveLength(1);
    expect(document.querySelectorAll("[data-testid=footprint-reel] > *")).toHaveLength(2); // le choix de la crypto, puis le bloc
    expect(screen.getByRole("region", { name: "Bougies, DOM et Tape" })).toContainElement(screen.getByTestId("dom-tape"));
    expect(text()).toContain("Le DOM en direct est lu pour BTC, ETH et SOL.");
  });
  it("garde les outils, change le seuil et ajoute les blocs choisis", async () => {
    await open("footprint/LINK_USDT"); menu();
    const naked = screen.getByRole("button", { name: "POC non revisité" });
    expect(document.querySelectorAll(".fp-p")).toHaveLength(0);
    fireEvent.click(naked);
    expect(document.querySelectorAll(".fp-p")).toHaveLength(docs.footprint.readings.naked_poc.length);
    expect(JSON.stringify(localStorage)).toContain("naked");
    fireEvent.click(screen.getByRole("button", { name: "×2" }));
    await waitFor(() => expect(last("footprint").get("ratio")).toBe("2"));
    for (const name of ["Signaux", "Repères", "Delta cumulé", "Carnet d’ordres"]) { await press(name); clean(); }
    expect(text()).toContain("observation seulement");
    const agent = JSON.parse(document.querySelector("details pre")!.textContent!);
    expect(agent.activity).toEqual(docs.footprint.activity);
    expect(agent.context.delta).toBe(docs.footprint.bars.at(-1)!.delta);
    expect(JSON.stringify(agent)).not.toMatch(/naked_poc|unfinished|zones|landmarks|wall/);
  });
  it("une zone va de sa bougie à celle qui la traverse, sans la comprendre", () => {
    const doc = structuredClone(raw.footprint) as unknown as FootDoc;
    doc.readings.zones = [{ bar: 2, until: 4, low: 10, high: 12, side: "buy" }] as FootDoc["readings"]["zones"];
    const marks = marksOf(doc, { profile: false, zones: true, vwap: false, unfinished: false, absorption: false, naked: false, divergence: false, carnet: false });
    expect([1, 2, 3, 4].map(bar => marks.get(`${bar}|11`)?.zone)).toEqual([undefined, "buy", "buy", undefined]);
  });
  it("demande chaque type de profil et refuse une plage inversée sans rien envoyer", async () => {
    await open("footprint/LINK_USDT"); menu(); await press("Profil d\u00e9taill\u00e9");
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
  const show = () => fireEvent.click(screen.getByRole("button", { name: /^Affichage/ }));
  it("tient en un bloc, et chaque ajout reste dedans", async () => {
    await open("derives/LINK_USDT?vue=liquidations"); // ancienne adresse
    expect(document.querySelectorAll("[data-testid=derivatives] > *")).toHaveLength(2); // le choix de la crypto, puis le bloc
    expect(screen.queryByRole("navigation", { name: "Vues des dérivés" })).toBeNull();
    expect(text()).toContain("Un dérivé est un pari à crédit"); clean(); show();
    for (const name of ["Comprendre", "Par exchange", "Total des paris", "Carte estimée", "Plus grosses sorties", "Coût passé"]) { await act(async () => { fireEvent.click(screen.getByRole("button", { name })); }); clean(); }
    expect(document.querySelectorAll("[data-testid=derivatives] > *")).toHaveLength(2);
    expect(text()).not.toContain("Un dérivé est un pari à crédit");
    expect(text()).toContain("Estimation, pas une mesure.");
    fireEvent.click(screen.getByRole("button", { name: "×25" }));
    await waitFor(() => expect(last("derivatives").get("leverage")).toBe("25"));
  });
  it("ne conclut rien sans relevé, et n'affiche pas zéro à la place", async () => {
    Object.assign(docs.derivatives, { reading: null }); docs.derivatives.oi.window_pct = null; docs.derivatives.oi.changes_pct["24"] = null; docs.derivatives.oi.usdt = null;
    await open("derives/LINK_USDT");
    expect(text()).toContain("Pas encore assez de relevés pour conclure");
    expect(screen.getByRole("region", { name: "Combien d’argent est en jeu ?" })).toHaveTextContent("Pas encore lu");
    expect(document.querySelector(".mk-deriv-ways")).toBeNull(); clean();
  });
  it.each([[-1, 1, "Des paris se ferment pendant que le prix monte"], [0, 0, "Tout est calme"], [1, -1, "De nouveaux paris arrivent et le prix baisse"]])("dit la lecture du serveur : paris %i, prix %i", async (oi, price, said) => {
    docs.derivatives.reading = { oi, price }; docs.derivatives.oi.window_pct = oi || 0.01; docs.derivatives.price_change_pct = price || 0.01;
    await open("derives/LINK_USDT");
    expect(screen.getByRole("heading", { name: said })).toBeInTheDocument();
  });
  it("traduit le coût en dollars par jour, dans le bon sens", async () => {
    Object.assign(docs.derivatives.funding, { per_day_pct: -0.03, level: "usual" });
    await open("derives/LINK_USDT");
    expect(screen.getByRole("region", { name: "Qui paie pour garder son pari ?" })).toHaveTextContent(/Les shorts paient les longs.*3,00 \$ par jour pour un pari de 10 000 \$ : habituel/);
  });
  it("dit qui ne publie pas ses sorties de force", async () => {
    Object.assign(docs.derivatives.liquidations, { venues: [], long: 0, short: 0, largest: [] });
    await open("derives/LINK_USDT");
    expect(screen.getByRole("region", { name: "Qui a été sorti de force ?" })).toHaveTextContent("Non publié"); clean();
  });
  /** Passé public avant la période lue : `count` bougies, OKX et Gate seulement. */
  const withPast = (count: number) => {
    const step = docs.derivatives.step_ms, from = docs.derivatives.bars[0].at - count * step;
    docs.history = { schema: "market-tape-history/1", symbol: "LINK_USDT", source: "ALL", interval: "5m", step_ms: step, late: false, served_ms: docs.derivatives.served_ms, price_venue: "OKX", past_sources: ["OKX", "GATE"],
      bars: Array.from({ length: count }, (_, i) => [from + i * step, 8, 8.2, 7.9, 8.1, 5e6, i % 2 ? 2e6 : -1e6, 1500, 0, false]) };
    return from;
  };
  const chart = () => screen.getByRole("group", { name: /^Graphique/ });
  const read = () => screen.getByTestId("bougie-derives").textContent!.replace(/\s/g, " ");
  const stampOf = (ms: number) => { const iso = new Date(ms).toISOString(); return `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}`; };
  it("donne la date et l'heure de chaque bougie, et remonte tout l'historique", async () => {
    const from = withPast(300), step = docs.derivatives.step_ms, bars = docs.derivatives.bars, end = bars[bars.length - 1].at;
    await open("derives/LINK_USDT");
    expect(read()).toContain(stampOf(end));
    fireEvent.keyDown(chart(), { key: "ArrowLeft" }); fireEvent.keyDown(chart(), { key: "ArrowLeft" }); // la dernière, puis celle d'avant
    expect(read()).toContain(stampOf(end - step));
    for (let i = 0; i < 12; i++) fireEvent.keyDown(chart(), { key: "-" });
    expect(screen.queryByRole("button", { name: /bougies$/ })).toBeNull();
    fireEvent.keyDown(chart(), { key: "Home" });
    expect(read()).toContain(stampOf(from)); expect(read()).toContain("OKX et Gate");
    expect(read()).toContain("Paris −1 M $ fermés"); expect(read()).toContain("longs 1,5 k $, shorts 0 $");
    clean();
    fireEvent.click(screen.getByRole("button", { name: "Dernières" }));
    expect(read()).toContain(stampOf(end)); expect(screen.getByRole("button", { name: "Dernières" })).toBeDisabled();
  });
  it("suit le doigt vers le passé, et zoome avec Ctrl et la molette", async () => {
    withPast(300);
    await open("derives/LINK_USDT");
    const before = read(), box = chart();
    fireEvent.pointerDown(box, { pointerId: 1, button: 0, clientX: 50, pointerType: "touch" });
    fireEvent.pointerMove(box, { pointerId: 1, clientX: 250, pointerType: "touch" });
    fireEvent.pointerUp(box, { pointerId: 1, clientX: 250, pointerType: "touch" });
    expect(read()).not.toBe(before);
    const wide = box.querySelectorAll("rect").length;
    fireEvent.wheel(box, { ctrlKey: true, deltaY: 60, clientX: 100 });
    expect(box.querySelectorAll("rect").length).toBeGreaterThan(wide);
  });
  it("dézoome le prix quand le doigt descend, le zoome quand il remonte, sans bouger le temps", async () => {
    await open("derives/LINK_USDT");
    const before = read(), box = chart(), height = () => { const line = box.querySelector("svg svg path")!.getAttribute("d")!.match(/ ([\d.]+)V([\d.]+)/)!; return Math.abs(Number(line[2]) - Number(line[1])); };
    const slide = (from: number, to: number) => { fireEvent.pointerDown(box, { pointerId: 1, button: 0, clientX: 150, clientY: from, pointerType: "touch" }); for (const send of [fireEvent.pointerMove, fireEvent.pointerUp]) send(box, { pointerId: 1, clientX: 155, clientY: to, pointerType: "touch" }); };
    const start = height(); slide(60, 160); const small = height();
    expect(small).toBeLessThan(start * 0.6); expect(read()).toBe(before);
    slide(160, 20); expect(height()).toBeGreaterThan(small);
    fireEvent.click(screen.getByRole("button", { name: "Dernières" })); expect(height()).toBeCloseTo(start, 3); expect(screen.getByRole("button", { name: "Dernières" })).toBeDisabled(); clean();
  });
  it("croise le prix pointé et l'heure de la bougie", async () => {
    await open("derives/LINK_USDT");
    const box = chart(), touch = (clientY: number) => { for (const send of [fireEvent.pointerDown, fireEvent.pointerUp]) send(box, { pointerId: 1, button: 0, clientX: 280, clientY, pointerType: "touch" }); };
    const labels = () => [...screen.getByTestId("reticule").querySelectorAll("text")].map(item => item.textContent!);
    touch(60); const high = labels(); touch(120); const low = labels();
    expect(high).toHaveLength(2); expect(Number(high[0].replace(",", "."))).toBeGreaterThan(Number(low[0].replace(",", ".")));
    expect(high[1]).toMatch(/^\d\d\/\d\d \d\d:\d\d$/); expect(read()).toContain(high[1]);
    expect(screen.getByTestId("reticule").querySelectorAll("line")).toHaveLength(2);
    fireEvent.keyDown(box, { key: "Escape" }); expect(screen.queryByTestId("reticule")).toBeNull();
  });
  it("garde le graphique de la période quand l'historique manque", async () => {
    await open("derives/LINK_USDT");
    expect(text()).toContain("L’historique de cette crypto n’est pas encore lu."); expect(chart()).toBeInTheDocument(); clean();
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
    docs.micro.flow[3].gaps = ["MEXC"];
    await open("microstructure/LINK_USDT?vue=cotes"); // ancienne vue séparée : réunie à la vue d'ensemble
    const flows = screen.getByRole("region", { name: "Achats et ventes" });
    expect(within(flows).getAllByRole("listitem", { name: /^Achats et ventes sur/ }).map(item => item.querySelector("b")!.textContent)).toEqual(["1 min", "5 min", "15 min", "1 h"]);
    expect(flows).toHaveTextContent("Flux sur 1 h incomplet : MEXC");
    expect(screen.queryByRole("link", { name: "Achats / ventes" })).toBeNull();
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
});

describe("Carnet d'ordres", () => {
  beforeEach(() => localStorage.setItem("cat.market.footprint.blocs", JSON.stringify({ carnet: true })));
  const block = () => screen.getByRole("region", { name: "Carnet d’ordres" });
  it("montre achats et ventes par prix, tels que lus, et marque les minimums", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.orders as OrdersDoc, rows = within(block()).getByRole("table", { name: "Échelle du carnet" }).querySelectorAll("tbody tr");
    expect(rows).toHaveLength(25);
    const middle = Math.floor(doc.middle! / doc.price_step + 1e-9);
    rows.forEach((line, i) => { const row = doc.rows.find(item => item[0] === middle + 12 - i), cells = line.querySelectorAll("td");
      expect(cells[0].textContent).toBe(!row ? "—" : row[1] ? usd(row[1]) : ""); expect(cells[1].textContent).toBe(!row ? "—" : row[2] ? usd(row[2]) : ""); });
    clean();
  });
  it("dit qu'un prix non publié est inconnu", async () => {
    const doc = docs.orders as OrdersDoc, middle = Math.floor(doc.middle! / doc.price_step + 1e-9);
    doc.rows = doc.rows.filter(row => row[0] < middle + 12);
    await open("footprint/LINK_USDT");
    expect(within(block()).getByRole("table", { name: "Échelle du carnet" }).querySelector("tbody tr")!.textContent).toMatch(/^—.*—$/);
  });
  it("liste les murs avec leur présence, et demande un autre seuil au serveur", async () => {
    docs.orders.walls = [{ venue: "MEXC", side: "buy", level: 1, price: 7.8, usdt: 1_200_000, minutes: 60, distance_pct: -0.4 }, { venue: "OKX", side: "sell", level: 2, price: 7.9, usdt: 300_000, minutes: 0, distance_pct: 0.9 }];
    await open("footprint/LINK_USDT");
    fireEvent.click(within(block()).getByRole("button", { name: "Murs" }));
    const rows = within(within(block()).getByRole("region", { name: "Murs du carnet" })).getAllByRole("row").slice(1).map(row => row.textContent!.replace(/\s/g, " "));
    expect(rows).toEqual(["Achat7,8001,2 M−0,40 %≥ 60 minMEXC", "Vente7,900300 k+0,90 %—OKX"]);
    await act(async () => { fireEvent.click(within(block()).getByRole("button", { name: "×10" })); await new Promise(done => setTimeout(done, 20)); });
    expect(last("orders").get("strength")).toBe("10");
  });
  it("ne montre pas un carnet ancien comme actuel", async () => {
    Object.assign(docs.orders, { middle: null, read: [], rows: [], walls: [] });
    await open("footprint/LINK_USDT");
    expect(block()).toHaveTextContent("Aucun carnet récent"); expect(within(block()).queryByRole("table")).toBeNull();
  });
  it("ajoute la colonne au footprint seulement avec l'outil", async () => {
    await open("footprint/LINK_USDT");
    expect(document.querySelector(".fp-book")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Affichage et outils/ }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Carnet", hidden: true })); await new Promise(done => setTimeout(done, 20)); });
    expect(document.querySelectorAll("th.fp-book")).toHaveLength(1);
    expect(asked.some(url => url.includes("orders?") && url.includes("step=" + docs.footprint.group))).toBe(true);
  });
  it("dessine la carte minute par minute", async () => {
    localStorage.setItem("cat.market.carnet.vue", '"heatmap"');
    await open("footprint/LINK_USDT");
    expect(screen.getByRole("img", { name: "Carnet minute par minute" }).querySelector(".mk-book-price")!.getAttribute("d")).toMatch(/^M/); clean();
  });
});

describe("Traders", () => {
  const at = "traders?paire=LINK_USDT";
  const address = "0x" + "a".repeat(40);
  const wallet = () => ({ schema: "market-tape-portfolio/1", symbol: "LINK_USDT", address, read_ms: Date.now() - 60_000, since_ms: Date.now() - 3_600_000, served_ms: Date.now(), late: false, stale: false, equity: 201_250,
    margin: { free: 42_850, used: 158_400, maintenance: 119_800, cross: 201_250 }, health: 1.68, danger_pct: 59.5, signals: [{ key: "bias", state: "short", tone: null, value: 10, count: 2 }, { key: "margin", state: "watch", tone: "amber", value: 59.5, count: null }, { key: "liquidation", state: "watch", tone: "amber", value: 2.8, count: 1, side: "short", coin: "BTC" }], real_leverage: 4.2, turnover: 3, limits: { distance_pct: [10, 5, 2], health: [2, 1.25] },
    camps: { long: { usd: 1e5, count: 1, largest_usd: 1e5, entry: 8, pnl: -500, winning: 0 }, short: { usd: 9e5, count: 1, largest_usd: 9e5, entry: 9, pnl: 2_500, winning: 1 }, count: 2, lean: -1, long_pct: 10, long_count_pct: 50, largest_pct: 90 },
    positions: [{ coin: "BTC", side: "short", quantity: -18, entry: 50_000, usd: 9e5, pnl: 2_500, leverage: 20, cross: true, liquidation: 50_900, price: 49_500, distance_pct: 2.8, event: null, share_pct: 90 },
      { coin: "kPEPE", side: "long", quantity: 5e6, entry: 0.02, usd: 1e5, pnl: -500, leverage: 5, cross: false, liquidation: null, price: 0.02, distance_pct: null, event: null, share_pct: 10 }],
    closed: [], record: { week: 1_000, month: 18_420, all: -2_000 }, curve: [[1, 0], [2, 5], [3, 3]],
    alerts: [[Date.now() - 1_000, "margin", null, 2, 1.68, 1e6], [Date.now() - 2_000, "liquidation", "BTC", 5, 2.8, 9e5]],
    fills: [[Date.now() - 5_000, "BTC", "Open Short", 2, 49_540, 0, 3, false], [Date.now() - 90_000, "BTC", "Close Long", 1.5, 49_120, 3_150, 1, false]],
    realized: { day: 3_150, week: null, month: null, covered: 3_150, from_ms: Date.now() - 86_400_000, at: Date.now(), bars: [[Date.now() - 86_400_000, 0], [Date.now(), 3_150]] } });
  const lines = (name: string) => within(screen.getByRole("list", { name })).getAllByRole("listitem");
  const later = () => act(async () => { await new Promise(done => setTimeout(done, 20)); });
  it("tient en trois blocs, sans bouton d'affichage : graphique, liste, favoris", async () => {
    await open(at);
    expect([...document.querySelectorAll('[data-testid="traders"] > .mk-block > h3')].map(node => node.textContent)).toEqual(["Ce que font les gros portefeuilles sur LINK", "Portefeuilles sur LINK", "Mes favoris"]);
    expect(screen.queryByRole("button", { name: /^Affichage/ })).toBeNull(); expect(document.querySelector('[data-testid="traders"] details')).toBeNull();
    expect(screen.getByRole("img", { name: "Prix, achats et ventes des adresses lues" })).toBeInTheDocument();
    expect(lines("Liste des portefeuilles")).toHaveLength(Math.min(10, docs.traders.rows.length)); clean();
  });
  it("ouvre la fiche d'un portefeuille : risque, entrées, positions réunies, exécutions", async () => {
    docs.portfolio = wallet(); docs.traders.rows[0].address = address;
    Object.assign(docs.portfolio.positions[0], { coin: "LINK", entry: docs.traders.price, openings: { rows: [[Date.now() - 90_000, docs.traders.price, 4e5]], complete: false } });
    docs.portfolio.waiting = { at: Date.now() - 60_000, count: 3, coins: [{ coin: "LINK", count: 2, buy: 5e4, sell: 0, stops: 1, rows: [["stop", false, docs.traders.price, null, true], ["limit", true, docs.traders.price, 5e4, false]] }, { coin: "SOL", count: 1, buy: 0, sell: 2e4, stops: 0, rows: [["limit", false, 200, 2e4, false]] }] };
    docs.portfolio.third = [{ ...docs.portfolio.positions[1], coin: "GOLD" }];
    const { bars, step_ms, interval, served_ms } = docs.traders;
    docs.history = { schema: "market-tape-history/1", symbol: "LINK_USDT", source: "ALL", interval, step_ms, late: false, served_ms, price_venue: "OKX", past_sources: ["OKX"], bars: bars.map((bar: { at: number; o: number; h: number; l: number; c: number }) => [bar.at, bar.o, bar.h, bar.l, bar.c, 0, 0, 0, 0, false]) };
    await open(at);
    fireEvent.click(within(lines("Liste des portefeuilles")[0]).getByRole("button", { name: /^0x/ })); await later();
    expect(last("portfolio").get("address")).toBe(address);
    const head = screen.getByRole("region", { name: "Portefeuille" });
    for (const value of ["Biais Short", /Marge consommée60 %/, /Marge libre42,9 k \$/, /Levier réel×4,2/, /Réalisé 30 jours—/, "santé du compte à 1,68"]) expect(head).toHaveTextContent(value);
    const chart = screen.getByRole("region", { name: "Où sa position LINK a été ouverte" });
    expect(within(chart).getByRole("img", { name: /prix d’ouverture/ })).toBeInTheDocument(); expect(within(chart).getAllByTestId("ouverture")).toHaveLength(1); expect(chart).toHaveTextContent("les plus anciennes manquent");
    const [first, second] = lines("Positions");
    expect(first).toHaveTextContent(/LINK.*Short.*900 k \$.*Aucun mouvement relevé.*Entrée.*Liquidation 50 900.*à 2,8 %/); expect(first).toHaveAttribute("aria-current"); expect(second).toHaveTextContent(/kPEPE.*Long.*aucune/);
    expect(first).toHaveTextContent(/En attente : achats 50 k \$ Stop à/); expect(within(chart).getAllByTestId("ordre")).toHaveLength(2);
    expect(text()).toContain("3 ordres en attente, lus à"); expect(text()).toContain("Ordres sans position ouverteSOL"); expect(screen.getByRole("listitem", { name: "Position XYZ GOLD" })).toBeInTheDocument();
    expect(screen.getAllByRole("table")).toHaveLength(1); clean();
    fireEvent.click(screen.getByRole("button", { name: "‹ Traders" })); await later();
    expect(screen.getByRole("list", { name: "Liste des portefeuilles" })).toBeInTheDocument();
  });
  it("ouvre le graphique sur la plus grosse position quand la crypto choisie n'y est pas", async () => {
    docs.portfolio = wallet();
    await open(`${at}&portefeuille=${address}`); await later();
    expect(last("portfolio").get("symbol")).toBe("BTC_USDT");
  });
  it("suit un portefeuille sur toutes ses cryptos, avec un nom gardé dans ce navigateur", async () => {
    docs.portfolio = wallet(); localStorage.setItem("cat.market.suivis", JSON.stringify([address])); localStorage.setItem("cat.market.suivis.noms", JSON.stringify({ [address]: "Baleine" }));
    await open(at);
    const card = screen.getByRole("article", { name: "Baleine" });
    for (const value of ["Biais Short", /BTC short 90 %/, /kPEPE long 10 %/, "santé du compte à 1,68", /Liquidation la plus proche, BTCà 2,8 %/]) expect(card).toHaveTextContent(value);
    clean();
  });
  it("dit qu'un portefeuille suivi n'est plus lu", async () => {
    status.portfolio = [404, "TAPE_ADDRESS_NOT_READ"]; localStorage.setItem("cat.market.suivis", JSON.stringify([address]));
    await open(at);
    expect(screen.getByRole("article")).toHaveTextContent("n’est plus dans la liste lue");
  });
  it("ne liste que les positions ouvertes", async () => {
    const [first, ...rest] = docs.traders.rows;
    docs.traders.rows = [...rest, { ...first, side: null, usd: 0, quantity: 0, pnl: null, liquidation: null, distance_pct: null }];
    await open(at + "&vue=adresses");
    expect(screen.queryByRole("listitem", { name: first.address })).toBeNull(); expect(lines("Liste des portefeuilles")).toHaveLength(Math.min(10, rest.length)); clean();
  });
  it("montre les signaux et les mouvements tels que le serveur les donne", async () => {
    docs.traders.signals = [{ key: "bias", state: "short", tone: null, value: 22, count: 9 }, { key: "flow", state: "buy", tone: null, value: 83, count: 4, hours: 1, net_usd: 4e5 }, { key: "winners", state: "unknown", tone: null, value: null, count: 0 }, { key: "exposure", state: "danger", tone: "red", value: 4, count: 2 }];
    docs.traders.near = { pct: 5, long: 1e6, short: 5e5, lean: 1 };
    docs.traders.flows = { since_ms: docs.traders.bars.at(-3).at, step_ms: 300_000, spans: { "1": null, "4": null, "24": null }, bars: [[docs.traders.bars.at(-1).at, 5e5, 1e5, 4, 3e5, 0]] };
    await open(at);
    const line = screen.getByRole("group", { name: "Signaux" });
    for (const value of ["Biais Short 78 %", "Achètent 400 k $ en 1 h", "Gagnantes : pas encore lues", "Liquidations : risque fort : 1,5 M $"]) expect(line).toHaveTextContent(value);
    expect(screen.getAllByTestId("mouvement")).toHaveLength(1); expect(screen.getByTestId("bougie-traders")).toHaveTextContent(/Achats 500 k \$/); clean();
  });
  it("ne prend pas une absence de relevé pour une absence de mouvement", async () => {
    docs.traders.flows = null;
    await open(at);
    expect(text()).toContain("relevé des mouvements pas encore commencé"); expect(screen.getByTestId("bougie-traders")).toHaveTextContent("pas encore relevés"); clean();
  });
  it("suit une adresse dans ce navigateur", async () => {
    docs.portfolio = wallet();
    await open(at);
    expect(asked.some(url => url.includes("follow"))).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: /^Suivre / })[1]); await later();
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(JSON.parse(localStorage.getItem("cat.market.suivis")!)).toEqual([docs.traders.rows[1].address]);
  });
  it("dit une lecture arrêtée", async () => {
    docs.traders.stale = true;
    await open(at);
    expect(text()).toContain("La lecture d’Hyperliquid est arrêtée."); clean();
  });
  it("dit que rien n'est publié plutôt que d'afficher un tableau vide", async () => {
    status.traders = [503, "TAPE_TRADERS_MISSING"];
    await open(at);
    expect(text()).toContain("pas encore publié de positions"); expect(screen.queryByRole("list", { name: "Liste des portefeuilles" })).toBeNull();
  });
});

describe("Cryptos suivies par le Radar", () => {
  const at = Date.now() - 20 * 60_000;
  const assets = (...names: string[]) => ({ schema: "market-tape-assets/1", fixed: ["BTC_USDT", "LINK_USDT"], top: 10, multiple: 2, stay_ms: 3_600_000, radar_read: true, late: false, served_ms: Date.now(),
    followed: names.map((name, i) => ({ symbol: `${name}_USDT`, since_ms: at, seen_ms: at, rank: i + 1 })) });
  const rename = (name: string) => { for (const doc of Object.values(docs)) if (doc.symbol) doc.symbol = `${name}_USDT`; };
  it("lit les transactions d'une crypto que le serveur a fait entrer, et dit pourquoi", async () => {
    rename("FOGO"); docs.assets = assets("AT", "FOGO");
    await open("microstructure/FOGO_USDT");
    expect(last("micro").get("symbol")).toBe("FOGO_USDT");
    expect(text()).toMatch(/Suivie grâce au Radar depuis \d\d:\d\d UTC · n° 2 à /);
    expect(screen.getByRole("region", { name: "Achats et ventes" })).toBeInTheDocument();
    clean();
  });
  it("ne demande rien pour une crypto non lue et explique la règle", async () => {
    docs.assets = assets("AT");
    await open("microstructure/FOGO_USDT");
    expect(asked.some(url => url.includes("/tape/micro"))).toBe(false);
    expect(text()).toContain("pas lus en ce moment. Une crypto est lue dès qu’elle entre dans les dix premières du Radar");
  });
  it("propose les cryptos fixes puis celles du Radar, et garde les fixes sans la liste", async () => {
    docs.assets = assets("AT");
    await open("footprint/LINK_USDT");
    fireEvent.click(screen.getByRole("button", { name: "Crypto : LINK" }));
    expect(within(screen.getByRole("list", { name: "Crypto" })).getAllByRole("button").map(item => item.textContent)).toEqual(["BTC", "LINK", "ATRadar n° 1"]);
    cleanup(); delete docs.assets;
    await open("footprint/LINK_USDT");
    fireEvent.click(screen.getByRole("button", { name: "Crypto : LINK" }));
    expect(within(screen.getByRole("list", { name: "Crypto" })).getAllByRole("button")).toHaveLength(10);
  });
  it("les adresses restent limitées aux cryptos fixes", async () => {
    docs.assets = assets("AT");
    await open("traders?paire=LINK_USDT");
    expect(asked.some(url => url.endsWith("/tape/assets"))).toBe(false);
  });
});
