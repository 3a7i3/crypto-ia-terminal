// EX-MKT-10 : vues sur transactions. La fixture est une réponse réelle de l'API (LINK, relevé public du 2026-12-25),
// raccourcie ; elle sert de forme et de valeurs connues, jamais de preuve de l'état du serveur.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarketView } from "../views/MarketView";
import { amountOf, AUTO, holdZoom, lookOf, ROWS, rowOf, rowsOf, startOf } from "../market/tape/Footprint";
import type { FootBar, FootDoc, OrdersDoc } from "../market/tape/contract";
import { px, usd } from "../market/tape/ui";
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
  const table = () => screen.getByRole("region", { name: /^Footprint, en/ });
  const cellOf = (doc: FootDoc, bar: number, level: number) => [...table().querySelectorAll("tbody tr")].find(row => row.querySelector("th")!.textContent === px(level * doc.price_step, doc.price_step))?.querySelectorAll("td")[bar];
  it("montre ventes à gauche et achats à droite, tels que lus, avec les déséquilibres du serveur", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, i = doc.bars.length - 2, bar = doc.bars[i];
    for (const [y, sell, buy] of bar.levels) {
      const cell = cellOf(doc, i, y)!, mark = bar.imbalance.find(item => item[0] === y);
      expect(cell.querySelector(".fp-sell")!.textContent).toBe(String(Math.round(sell / 1e3)));
      expect(cell.querySelector(".fp-buy")!.textContent).toBe(String(Math.round(buy / 1e3)));
      expect(cell.querySelector(".fp-sell")!.hasAttribute("data-imb")).toBe(mark?.[1] === 1);
      expect(cell.querySelector(".fp-buy")!.hasAttribute("data-imb")).toBe(mark?.[2] === 1);
      expect(cell.getAttribute("data-side")).toBe(buy > sell ? "buy" : buy < sell ? "sell" : "even");
    }
    expect(cellOf(doc, i, bar.poc!)).toHaveAttribute("data-poc");
    clean();
  });
  it("demande au serveur des prix groupés pour les bougies affichées, et garde une hauteur fixe", async () => {
    await open("footprint/LINK_USDT");
    expect([last("footprint").get("fit"), last("footprint").get("rows")]).toEqual([String(lookOf(360, startOf(360)).columns), String(ROWS)]);
    expect(table().querySelectorAll("tfoot tr")).toHaveLength(4);
    const bar = (at: number, ...ranks: number[]) => ({ at, levels: ranks.map(rank => [rank, 1, 1]) }) as unknown as FootBar;
    expect(rowsOf([bar(0, 900), bar(1, 10, 11), bar(2, 12)], 1, 2, 1)).toEqual(Array.from({ length: ROWS }, (_, i) => 22 - i)); // la vieille bougie n'étire pas le tableau
    expect(rowsOf([bar(0, 1), bar(1, 30)], 0, 2, 1)).toHaveLength(30); // rien n'est coupé : le tableau défile
    expect(rowsOf([bar(0)], 0, 1, 1)).toEqual([]);
    expect([0, 4_999, 5_000, 994_000, 995_000, 2_548_000, 99_400_000, 145_000_000].map(value => amountOf(value, 1e6))).toEqual(["0", "0", "0,01", "0,99", "1,0", "2,5", "99,4", "145"]);
  });
  it("reste un seul graphique : les indicateurs s'ajoutent dedans, jamais en dessous", async () => {
    await open("footprint/LINK_USDT");
    const root = screen.getByTestId("footprint-reel"), chart = () => screen.getByRole("region", { name: "Footprint" }), fx = () => screen.getByRole("button", { name: /^Indicateurs/ });
    expect(root.children).toHaveLength(3); // le choix de la crypto, le graphique, puis un instrument à la fois
    expect(chart().querySelectorAll("table")).toHaveLength(1);
    expect(fx()).toHaveTextContent("6"); expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(fx());
    for (const box of within(screen.getByRole("group", { name: "Indicateurs" })).getAllByRole("checkbox")) if (!(box as HTMLInputElement).checked) fireEvent.click(box);
    await act(async () => { await new Promise(done => setTimeout(done, 20)); });
    expect(fx()).toHaveTextContent("10"); expect(chart().querySelectorAll("table")).toHaveLength(1);
    expect(screen.getByRole("list", { name: "Dernières transactions" }).children.length).toBeGreaterThan(10);
    for (const name of ["Delta et volume", "Max / min et CVD", "Longs / shorts, CVD, liquidations"]) fireEvent.click(screen.getByRole("checkbox", { name })); fireEvent.click(screen.getByRole("checkbox", { name: "Carnet d’ordres" }));
    expect(table().querySelector("tfoot")).toBeNull(); expect(table().querySelector(".fp-book")).toBeNull();
    clean(); cleanup();
    await open("footprint/LINK_USDT"); expect(fx()).toHaveTextContent("6"); // choix gardé
  });
  it("pose le carnet au prix de sa ligne ; un prix non publié reste inconnu", async () => {
    const doc = docs.footprint as FootDoc, book = docs.orders as OrdersDoc, bar = doc.bars.at(-1)!, y = bar.levels[0][0];
    book.price_step = doc.price_step; book.rows = [[y, 0, 12_000, 1]];
    await open("footprint/LINK_USDT"); await act(async () => { await new Promise(done => setTimeout(done, 20)); });
    expect(asked.filter(url => url.startsWith(BASE + "orders?")).map(url => new URLSearchParams(url.split("?")[1]).get("step"))).toContain(String(doc.group));
    const cells = [...table().querySelectorAll("tbody .fp-book")].map(cell => cell.textContent);
    expect(cells.filter(value => value !== "—")).toEqual(["≥12k"]);
    expect(cellOf(doc, doc.bars.length, y)!.textContent).toBe("≥12k");
  });
  it("zoome et dézoome en redemandant des prix adaptés", async () => {
    await open("footprint/LINK_USDT");
    const before = Number(last("footprint").get("fit"));
    fireEvent.click(screen.getByRole("button", { name: "Dézoomer" })); fireEvent.click(screen.getByRole("button", { name: "Dézoomer" }));
    await waitFor(() => expect(Number(last("footprint").get("fit"))).toBeGreaterThan(before));
    expect(table().querySelector(".fp-sell")).toBeNull(); expect(table().querySelector("td[data-side]")).not.toBeNull(); // trop étroit : la couleur reste
    for (let i = 0; i < 5; i++) fireEvent.click(screen.getByRole("button", { name: "Zoomer" }));
    await waitFor(() => expect(Number(last("footprint").get("fit"))).toBeLessThan(before));
    expect(table().querySelector(".fp-sell")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Auto" }));
    await waitFor(() => expect(Number(last("footprint").get("fit"))).toBe(before)); expect(screen.queryByRole("button", { name: "Auto" })).toBeNull();
  });
  it("garde une taille lisible et bornée pour chaque écran et chaque zoom", () => {
    for (const width of [300, 360, 716, 980]) for (const height of [null, 300, 700, 1800]) for (const x of [0.01, 0.5, 1, 3, 99]) for (const y of [0.01, 1, 3, 99]) {
      const every = Object.fromEntries(Object.keys(startOf(0)).map(key => [key, true])) as unknown as ReturnType<typeof startOf>;
      for (const tools of [startOf(width), every]) {
        const zoom = holdZoom({ x, y }, lookOf(width, tools, AUTO, height)), look = lookOf(width, tools, zoom, height);
        expect(look.columns).toBeGreaterThanOrEqual(1); expect(look.columns).toBeLessThanOrEqual(48); expect(look.rows).toBeGreaterThanOrEqual(6); expect(look.rows).toBeLessThanOrEqual(120);
        expect(look.price + look.profile + look.cell * look.columns + look.book + look.trades).toBe(Math.max(width, look.price + look.profile + look.plot + look.book + look.trades - (look.price - (look.wide ? 74 : 62))));
        if (height) { expect(look.height).toBe(height); expect(look.room).toBeLessThan(height); }
        expect(rowOf(look, zoom, 10)).toBeGreaterThanOrEqual(4); expect(rowOf(look, AUTO, 10) * 10).toBeLessThanOrEqual(look.room);
      }
    }
  });
  it("zoome avec deux doigts : la largeur et la hauteur chacune dans son sens", async () => {
    await open("footprint/LINK_USDT");
    const fit = Number(last("footprint").get("fit")), saved = () => JSON.parse(localStorage.getItem("cat.market.footprint.vue") ?? "null");
    const pinch = async (from: [number, number], to: [number, number]) => {
      const box = table(), touches = ([x, y]: [number, number]) => ({ touches: [{ clientX: 150 - x, clientY: 150 - y }, { clientX: 150 + x, clientY: 150 + y }] });
      expect(fireEvent.touchStart(box, touches(from))).toBe(false); // la page elle-même ne zoome pas
      const count = asked.length; fireEvent.touchMove(box, touches(to)); expect(asked).toHaveLength(count); // rien n'est relu pendant le geste
      fireEvent.touchEnd(box, { touches: [] }); await act(async () => { await new Promise(done => setTimeout(done, 20)); });
    };
    await pinch([80, 2], [40, 2]); expect(saved()).toEqual({ x: 0.5, y: 1 }); expect(Number(last("footprint").get("fit"))).toBe(fit * 2);
    const prices = Number(last("footprint").get("rows"));
    await pinch([2, 30], [2, 60]); expect(saved()).toEqual({ x: 0.5, y: 2 }); expect(last("footprint").get("rows")).toBe(String(2 * prices));
    await pinch([30, 30], [60, 15]); expect(saved()).toEqual({ x: 1, y: 1 });
    fireEvent.touchStart(table(), { touches: [{ clientX: 1, clientY: 1 }] }); fireEvent.touchMove(table(), { touches: [{ clientX: 90, clientY: 90 }] }); expect(saved()).toEqual({ x: 1, y: 1 }); // un doigt défile
  });
  it("condense les prix en tirant leur colonne vers le bas, sans toucher à la largeur", async () => {
    await open("footprint/LINK_USDT");
    const rows = Number(last("footprint").get("rows")), fit = last("footprint").get("fit"), saved = () => JSON.parse(localStorage.getItem("cat.market.footprint.vue") ?? "null");
    const drag = async (target: Element, by: number) => { const count = asked.length, at = (clientY: number) => ({ clientY, isPrimary: true, button: 0 }); fireEvent.pointerDown(target, at(100)); fireEvent.pointerMove(target, at(100 + by)); expect(asked).toHaveLength(count); fireEvent.pointerUp(target, at(100 + by)); await act(async () => { await new Promise(done => setTimeout(done, 20)); }); };
    await drag(table().querySelector("tbody td")!, 111); expect(saved()).toBeNull(); // une case se touche, elle ne se tire pas
    await drag(table().querySelector("tbody th")!, 111); expect(saved().x).toBe(1); expect(saved().y).toBeCloseTo(0.5, 2);
    expect(Number(last("footprint").get("rows"))).toBe(rows / 2); expect(last("footprint").get("fit")).toBe(fit);
  });
  it("montre positions, profil, cumul et filtre sur un écran large, tels que publiés", async () => {
    vi.stubGlobal("ResizeObserver", class { constructor(readonly call: () => void) {} observe(node: Element) { Object.defineProperty(node, "clientWidth", { value: 960, configurable: true }); this.call(); } disconnect() {} });
    const doc = docs.footprint as FootDoc, book = docs.orders as OrdersDoc, bar = doc.bars.at(-1)!, y = bar.levels[0][0];
    Object.assign(bar, { oi_delta: 5_000, oi_kind: "new_shorts", net_longs: -1_000, net_shorts: 7_000 }); Object.assign(doc.bars.at(-2)!, { oi_delta: null, oi_kind: null, net_longs: null, net_shorts: null });
    book.price_step = doc.price_step; book.rows = [[y, 9_000, 0, 0]]; book.depth = [[y, 81_000, 0, 1]]; book.balance = { pct: 0.5, buy_pct: 53.2 }; book.spread = { venue: "OKX", price: 0.001, bps: 2.04 };
    docs.live.recent = [[1, "OKX", 8, 60_000, 1], [2, "OKX", 8, 22, 0]]; docs.live.per_second = 1.5;
    await open("footprint/LINK_USDT"); await act(async () => { await new Promise(done => setTimeout(done, 20)); });
    const cells = [...table().querySelectorAll("tfoot .fp-panel")];
    expect(cells.at(-1)!.querySelector("i")).toHaveAttribute("data-way", "new_shorts"); expect(cells.at(-2)).toHaveTextContent("—"); // inconnu, pas zéro
    fireEvent.click(cells.at(-1)!); expect(screen.getByRole("status", { name: "Détail du petit graphique" }).textContent!.replace(/\s/g, " ")).toContain("Nouveaux shorts +5 000 $Longs nets \u22121 000 $Shorts nets +7 000 $");
    const zones = [...table().querySelectorAll("tbody tr")].map(row => [row.querySelector("th")!.textContent, row.querySelector(".fp-prof")!.textContent]).filter(row => row[1]);
    expect(zones.length).toBeGreaterThan(0); for (const [price, name] of zones) expect(price).toBe(px(doc.area![name!.toLowerCase() as "poc" | "vah" | "val"] * doc.price_step, doc.price_step));
    expect([...table().querySelectorAll("tbody .fp-book")].map(cell => cell.textContent).filter(value => value !== "—")).toEqual(["9k≥81k"]);
    expect(table().querySelector("tfoot")!.textContent!.replace(/\s/g, " ")).toMatch(/Achats 53 %.*Ventes 47 %.*Écart 2,0 pb/);
    const list = () => screen.getByRole("list", { name: "Dernières transactions" }).children;
    expect(list()).toHaveLength(2); fireEvent.click(screen.getByRole("button", { name: /^Montant minimum/ })); expect(list()).toHaveLength(1);
    clean();
  });
  it("passe en plein écran et revient avec le même bouton, ou Échap", async () => {
    await open("footprint/LINK_USDT");
    const chart = screen.getByRole("region", { name: "Footprint" });
    fireEvent.click(screen.getByRole("button", { name: "Plein écran" }));
    expect(chart).toHaveAttribute("data-full"); expect(document.documentElement.style.overflow).toBe("hidden");
    fireEvent.click(screen.getByRole("button", { name: "Réduire" }));
    expect(chart).not.toHaveAttribute("data-full"); expect(document.documentElement.style.overflow).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Plein écran" })); fireEvent.keyDown(document, { key: "Escape" });
    expect(chart).not.toHaveAttribute("data-full");
  });
  it("donne la valeur exacte d'une case, puis se ferme", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, i = doc.bars.length - 2, [y, sell, buy] = doc.bars[i].levels.find(level => level[0] === 1602)!;
    fireEvent.click(cellOf(doc, i, y)!);
    const detail = screen.getByRole("status", { name: "Détail du prix" });
    expect(detail.textContent!.replace(/\D/g, "")).toContain(String(sell)); expect(detail.textContent!.replace(/\D/g, "")).toContain(String(buy));
    fireEvent.click(within(detail).getByRole("button", { name: "Fermer" }));
    expect(screen.queryByRole("status", { name: "Détail du prix" })).toBeNull();
  });
  it("ouvre les plus grosses transactions d'une bougie depuis son heure", async () => {
    await open("footprint/LINK_USDT");
    const bar = (docs.footprint as FootDoc).bars.at(-2)!;
    fireEvent.click([...table().querySelectorAll(".fp-hour")].at(-2)!);
    const found = await screen.findByRole("region", { name: "Plus grosses transactions de la bougie" });
    expect(within(found).getAllByRole("row").length).toBeLessThanOrEqual(6);
    expect([last("executions").get("from"), last("executions").get("to")]).toEqual([String(bar.at), String(bar.at + 300_000)]);
  });
  it("signale une bougie incomplète, et des tirets à la place d'une valeur inconnue", async () => {
    for (const other of docs.footprint.bars) other.gaps = [];
    Object.assign(docs.footprint.bars.at(-1), { buy: null, sell: null, delta: null, levels: [], gaps: ["MEXC"], oi_delta: null, oi_kind: null, net_longs: null, net_shorts: null });
    await open("footprint/LINK_USDT");
    expect(screen.getByTitle("Lecture incomplète : MEXC")).toBeInTheDocument();
    expect(text()).toContain("MEXC incomplet : montants minimums");
    expect([...table().querySelectorAll("tfoot tr:not(.fp-tabs)")].map(row => [...row.querySelectorAll("td:not(.fp-book)")].at(-1)!.textContent)).toEqual(["—", "—", "—"]);
    clean();
  });
});

describe("Un exchange à la fois", () => {
  const bars = () => (docs.footprint as FootDoc).bars;
  it("dit qu’un exchange ne publie pas ses liquidations au lieu d’afficher zéro", async () => {
    docs.footprint.liq_sources = []; bars().forEach(bar => Object.assign(bar, { liq_known: false, long_liq: 0, short_liq: 0 }));
    await open("footprint/LINK_USDT"); fireEvent.click(screen.getByRole("button", { name: "Liquidations" }));
    expect(document.querySelector(".fp-tall th")).toHaveTextContent("non publié"); fireEvent.click([...document.querySelectorAll(".fp-panel")].at(-1)!);
    const detail = screen.getByRole("status", { name: "Détail du petit graphique" }); expect(detail).toHaveTextContent("ne publie pas ses liquidations"); expect(detail).not.toHaveTextContent("≥");
  });
  it("garde les milliers jusqu’à quatre chiffres : aucun montant coupé", async () => {
    const last = bars().at(-1)!; last.levels[0] = [last.levels[0][0], 1_040_000, 30_000];
    await open("footprint/LINK_USDT"); expect(document.querySelector(".fp-box thead th")).toHaveTextContent("k $"); expect(document.querySelector(".fp-box tbody")).toHaveTextContent("1040"); cleanup();
    last.levels[0][1] = 12_400_000;
    await open("footprint/LINK_USDT"); expect(document.querySelector(".fp-box thead th")).toHaveTextContent("M $"); cleanup();
    bars().forEach(bar => { bar.levels = bar.levels.map(level => [level[0], 412, 38]); });
    await open("footprint/LINK_USDT"); expect(document.querySelector(".fp-box thead th")!.textContent).toBe("$"); expect(document.querySelector(".fp-box tbody")).toHaveTextContent("412");
  });
});
describe("Instruments du footprint", () => {
  const block = () => screen.getByRole("region", { name: "Instruments" }), wait = () => act(async () => { await new Promise(done => setTimeout(done, 20)); });
  const press = async (name: string) => { fireEvent.click(within(block()).getByRole("button", { name })); await wait(); };
  it("change le petit graphique sans en ajouter un autre", async () => {
    await open("footprint/LINK_USDT");
    const doc = docs.footprint as FootDoc, panel = () => [...document.querySelectorAll(".fp-panel")], ways = () => panel().at(-2)!.querySelectorAll("i");
    expect(panel()).toHaveLength(doc.bars.length);
    fireEvent.click(screen.getByRole("button", { name: "CVD et delta" }));
    expect(panel()).toHaveLength(doc.bars.length); expect(ways()[0]).toHaveAttribute("data-way", doc.bars.at(-2)!.delta! >= 0 ? "up" : "down"); expect(panel().at(-2)!.querySelector("polyline")).toHaveAttribute("data-way", "cvd");
    Object.assign(doc.bars.at(-1)!, { liq_known: false, long_liq: 0, short_liq: 0 }); clean(); cleanup();
    await open("footprint/LINK_USDT"); fireEvent.click(screen.getByRole("button", { name: "Liquidations" }));
    expect(panel().at(-1)).toHaveTextContent("—"); // aucune lecture : inconnu, pas zéro
  });
  it("montre le DOM autour du prix, avec le cumul publié et les murs", async () => {
    const book = docs.orders as OrdersDoc, middle = Math.floor(book.middle! / book.price_step + 1e-9);
    book.walls = [{ venue: "OKX", side: "buy", price: middle * book.price_step, usdt: 9e6, minutes: 3, distance_pct: 0 }]; book.rows = book.rows.filter(row => row[0] !== middle - 1);
    await open("footprint/LINK_USDT");
    const rows = [...within(block()).getByRole("table", { name: "Carnet DOM" }).querySelectorAll("tbody[data-side] tr")]; expect(rows).toHaveLength(14);
    rows.forEach((line, i) => { const y = i < 7 ? middle + 7 - i : middle + 7 - i, sell = i < 7, row = book.rows.find(item => item[0] === y), sum = book.depth.find(item => item[0] === y)!, cells = line.querySelectorAll("td");
      expect(line.querySelector("th")!.textContent).toBe(px(y * book.price_step, book.price_step)); expect(cells[0].textContent).toBe(row ? usd(row[sell ? 2 : 1]) : "—"); expect(cells[1].textContent!.replace("≥ ", "")).toBe(usd(sum[sell ? 2 : 1])); });
    expect(rows.filter(row => row.hasAttribute("data-wall"))).toEqual([rows[7]]);
    await press("Prix plus groupés"); expect(asked.some(url => url.includes("orders?") && url.includes("levels=7"))).toBe(true); expect(last("orders").get("step")).toBe(String([1, 2, 5, 10, 20, 50, 100].find(step => step > Math.round(book.price_step / book.unit)))); clean();
  });
  it("garde les baleines de la dernière heure, sans doublon et de la plus récente à la plus ancienne", async () => {
    docs.live.recent = [[docs.live.written_ms, "OKX", 8, 60_000.4, 1], [docs.live.written_ms - 5, "OKX", 8, 12, 0]];
    docs.executions.latest = [[docs.live.written_ms, "OKX", 8, 60_000, 1], [docs.live.written_ms - 90_000, "GATE", 8, 75_000, 0]];
    await open("footprint/LINK_USDT"); await press("50 k$ +");
    expect(last("executions").get("min_usd")).toBe("50000"); expect(Number(last("executions").get("to")) - Number(last("executions").get("from"))).toBe(3_600_000);
    const rows = within(within(block()).getByRole("region", { name: "Transactions" })).getAllByRole("row");
    expect(rows.map(row => row.textContent)).toEqual([expect.stringContaining("OKX"), expect.stringContaining("Gate")]); expect(rows.every(row => row.hasAttribute("data-whale"))).toBe(true); clean();
  });
  it("affiche ensemble DOM + Tape, puis le profil de volume et le profil TPO dessous", async () => {
    const [column] = docs.profile.columns.filter((item: { area: unknown }) => item.area), asks = () => asked.filter(url => url.includes("/profile?")).map(url => new URLSearchParams(url.split("?")[1])), latest = (tpo: boolean) => asks().filter(ask => (ask.get("kind") === "tpo") === tpo).at(-1)!;
    Object.assign(docs.profile, { kind: "tpo", columns: [{ ...column, name: "", shape: "P", poc_open: true }, { ...column, name: "", shape: "D", poc_open: null }] });
    await open("footprint/LINK_USDT"); await wait();
    const tables = within(block()).getAllByRole("table").map(item => item.getAttribute("aria-label")); expect(tables.filter(name => name !== null)).toEqual(["Carnet DOM", "Profil par prix", "Profil par prix"]);
    expect([latest(false).get("kind"), latest(false).get("range")]).toEqual(["volume", "bars"]); expect([latest(true).get("kind"), latest(true).get("range")]).toEqual(["tpo", "sessions"]);
    await press("Séances"); expect(latest(false).get("range")).toBe("sessions"); await press("Delta"); expect(latest(false).get("kind")).toBe("delta");
    const tpo = within(block()).getByRole("region", { name: "Profil TPO" }); expect(tpo).toHaveTextContent("POC jamais revus1"); expect(tpo).toHaveTextContent("FormeD : équilibre"); clean();
  });
});
describe("Dérivés et exchanges", () => {
  const fact = (name: string) => screen.getByRole("region", { name }).textContent!.replace(/\s/g, " ");
  const press = (name: string) => act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
  it("tient en un graphique, une colonne à côté et une explication repliée", async () => {
    await open("derives/LINK_USDT?vue=liquidations"); // ancienne adresse
    expect(screen.queryByRole("navigation", { name: "Vues des dérivés" })).toBeNull();
    expect(screen.getAllByRole("group", { name: /^Graphique/ })).toHaveLength(1); expect(document.querySelector("details")!.open).toBe(false);
    for (const name of ["Transactions", "Exchanges"]) { await press(name); clean(); }
    expect(screen.queryByRole("region", { name: "Carnet DOM" })).toBeNull(); // un seul panneau à la fois
    const read = screen.getByRole("region", { name: "Exchanges lus" }).textContent!;
    expect(read).toContain("Binance" + "refuse notre serveur (États-Unis)"); expect(read).toContain("MEXC");
  });
  it("pose la bookmap et les leviers sur le graphique, au choix", async () => {
    await open("derives/LINK_USDT");
    const canvas = () => document.querySelectorAll(".mk-chart canvas").length, count = () => screen.getByRole("button", { name: /^Indicateurs/ }).textContent;
    expect([canvas(), count()]).toEqual([1, "fx3"]); expect(screen.queryByTestId("leviers")).toBeNull();
    await press("Bookmap"); expect([canvas(), count()]).toEqual([0, "fx2"]);
    await press("Leviers"); expect(count()).toBe("fx4");
    const levers = screen.getByTestId("leviers"), said = levers.textContent!.replace(/\s/g, " ");
    expect(said).toContain("×50 shorts"); expect(said).toContain("250 k $ de longs, 3 adresses, levier moyen ×18,2");
    expect(said).toContain("↓ ×10"); // trop loin pour l'échelle : nommé, pas dessiné
    expect(levers.querySelectorAll(".mk-dv-zone")).toHaveLength(2); clean();
  });
  it("lit le carnet réuni au prix pointé, et ne donne pas zéro pour un prix que personne ne publie", async () => {
    for (const column of docs.bookmap.columns) if (column) column[4] = column[4].map((held: number, i: number) => (column[1] + i) * docs.bookmap.price_step > 8.03 ? 0 : held);
    await open("derives/LINK_USDT");
    const box = screen.getByRole("group", { name: /^Graphique/ }), at = (clientY: number) => { fireEvent.pointerMove(box, { clientX: 285, clientY, pointerType: "mouse" }); return screen.getByTestId("bougie-derives").textContent!.replace(/\s/g, " "); };
    const found = Array.from({ length: 34 }, (_, i) => at(5 + i * 10));
    expect(found.some(line => /Carnet à [\d,]+ : achats [\d,]+ k? ?\$ \(6 exchanges\)/.test(line))).toBe(true);
    expect(found.some(line => /non publié/.test(line))).toBe(true); clean();
  });
  it("change le petit graphique : paris, coût, CVD, sorties", async () => {
    await open("derives/LINK_USDT");
    const read = () => screen.getByTestId("bougie-derives").textContent!.replace(/\s/g, " ");
    await press("Coût"); expect(read()).toContain("Coût estimé +1,00 $/jour (KuCoin −0,50, Hyperliquid +3,00)");
    await press("CVD"); expect(read()).toMatch(/Delta .*CVD/); await press("Sorties"); expect(read()).toMatch(/Sorties : longs .*, shorts/); clean();
  });
  it("dit que la bookmap manque, sans perdre le graphique", async () => {
    status.bookmap = [503, "TAPE_ORDERS_MISSING"];
    await open("derives/LINK_USDT");
    expect(text()).toContain("Bookmap indisponible"); expect(screen.getByRole("group", { name: /^Graphique/ })).toBeInTheDocument(); clean();
  });
  it("ne conclut rien sans relevé, et n'affiche pas zéro à la place", async () => {
    Object.assign(docs.derivatives, { reading: null, levers: null }); docs.derivatives.oi.window_pct = null; docs.derivatives.oi.changes_pct["24"] = null; docs.derivatives.oi.usdt = null;
    await open("derives/LINK_USDT"); await press("Leviers");
    expect(text()).toContain("Pas encore assez de relevés pour conclure");
    expect(fact("Paris ouverts")).toContain("Pas encore lu"); clean();
  });
  it.each([[-1, 1, "Des paris se ferment pendant que le prix monte"], [0, 0, "Tout est calme"], [1, -1, "De nouveaux paris arrivent et le prix baisse"]])("dit la lecture du serveur : paris %i, prix %i", async (oi, price, said) => {
    docs.derivatives.reading = { oi, price };
    await open("derives/LINK_USDT");
    expect(screen.getByRole("heading", { name: new RegExp(`^${said}`) })).toBeInTheDocument();
  });
  it("traduit le coût en dollars par jour, dans le bon sens", async () => {
    Object.assign(docs.derivatives.funding, { per_day_pct: -0.03, level: "usual" });
    await open("derives/LINK_USDT");
    expect(fact("Coût estimé")).toBe("Coût estimé3,00 $/jourà la charge des shorts, habituel");
  });
  it("montre Binance et Bybit avec leur source, ou dit pourquoi ils manquent", async () => {
    await open("derives/LINK_USDT"); fireEvent.click(screen.getByRole("button", { name: "Exchanges" }));
    const table = () => screen.getByRole("region", { name: "Exchanges lus" }).textContent;
    expect(table()).toContain("Binancerefuse notre serveur"); expect(table()).not.toContain("Coinalyze"); cleanup();
    docs.derivatives.venues.push({ ...docs.derivatives.venues[0], venue: "BINANCE", oi_usdt: 9e9, liquidations: true, rate_kind: "SETTLED" });
    await open("derives/LINK_USDT"); fireEvent.click(screen.getByRole("button", { name: "Exchanges" }));
    expect(table()).toContain("Binancepar Coinalyze"); expect(table()).toContain("Bybitrefuse notre serveur"); expect(table()).toContain("ce n’est pas un montant payé"); expect(table()).toContain("Dernier taux réglé : Binance."); expect(screen.getByRole("link", { name: "Coinalyze" })).toHaveAttribute("href", "https://coinalyze.net");
  });
  it("dit qui ne publie pas ses sorties de force", async () => {
    Object.assign(docs.derivatives.liquidations, { venues: [], long: 0, short: 0, largest: [] });
    await open("derives/LINK_USDT");
    expect(fact("Sorties de force")).toContain("Non publié"); clean();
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
    expect(read()).toContain("Paris −1 M $ fermés"); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Sorties" })); }); expect(read()).toContain("longs 1,5 k $, shorts 0 $");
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
  it("tient en deux blocs, sans graphique ni bouton d'affichage : liste avec signaux, favoris", async () => {
    await open(at);
    expect([...document.querySelectorAll('[data-testid="traders"] > .mk-block > h3')].map(node => node.textContent)).toEqual(["Portefeuilles sur LINK", "Mes favoris"]);
    expect(screen.queryByRole("button", { name: /^Affichage/ })).toBeNull(); expect(document.querySelector('[data-testid="traders"] details')).toBeNull();
    expect(document.querySelector('[data-testid="traders"] .mk-chart')).toBeNull(); expect(screen.getByRole("group", { name: "Signaux" })).toBeInTheDocument();
    expect(lines("Liste des portefeuilles")).toHaveLength(Math.min(10, docs.traders.rows.length)); clean();
  });
  it("ouvre la fiche d'un portefeuille : risque, niveaux de chaque actif, positions réunies, exécutions", async () => {
    docs.portfolio = wallet(); docs.traders.rows[0].address = address;
    Object.assign(docs.portfolio.positions[0], { coin: "LINK", entry: docs.traders.price, liquidation: docs.traders.price * 1.01, exits: [["tp", docs.traders.price * 0.99, null], ["sl", docs.traders.price * 5, 4e5]] });
    docs.portfolio.waiting = { at: Date.now() - 60_000, count: 3, coins: [{ coin: "LINK", count: 2, buy: 5e4, sell: 0, stops: 1, rows: [["stop", false, docs.traders.price, null, true], ["limit", true, docs.traders.price, 5e4, false]] }, { coin: "SOL", count: 1, buy: 0, sell: 2e4, stops: 0, rows: [["limit", false, 200, 2e4, false]] }] };
    docs.portfolio.third = [{ ...docs.portfolio.positions[1], coin: "xyz:GOLD", exits: [] }];
    const hour = 3_600_000, start = Math.floor(Date.now() / hour) * hour - 9 * hour, price = docs.traders.price;
    docs.portfolio.chart = { coin: "LINK", at: Date.now() - 60_000, step_ms: hour, bars: Array.from({ length: 9 }, (_, i) => [start + i * hour, price, price * 1.005, price * 0.995, price]) };
    await open(at);
    fireEvent.click(within(lines("Liste des portefeuilles")[0]).getByRole("button", { name: /^0x/ })); await later();
    expect(last("portfolio").get("address")).toBe(address);
    const head = screen.getByRole("region", { name: "Portefeuille" });
    for (const value of ["Biais Short", /Marge consommée60 %/, /Marge libre42,9 k \$/, /Levier réel×4,2/, /Réalisé 30 jours—/, "santé du compte à 1,68"]) expect(head).toHaveTextContent(value);
    const chart = screen.getByRole("region", { name: /^LINK : short de/ });
    expect(last("portfolio").get("coin")).toBe("LINK"); expect(within(chart).getByTestId("zone-liquidation")).toBeInTheDocument();
    expect(within(chart).getAllByTestId("niveau").map(node => node.textContent!.split(" ")[0]).sort()).toEqual(["Entrée", "Liquidation", "SL", "TP"]); expect(chart).toHaveTextContent(/SL [^A-Z]*↑/);
    const [first, second] = lines("Positions");
    expect(first).toHaveTextContent(/LINK.*Short.*900 k \$.*Entrée.*Liquidation.*à 2,8 %/); expect(first).toHaveAttribute("aria-current"); expect(second).toHaveTextContent(/kPEPE.*Long.*aucune/);
    expect(first).toHaveTextContent(/En attente : achats 50 k \$ Stop à/);
    expect(text()).toContain("3 ordres en attente, lus à"); expect(text()).toContain("Ordres sans position ouverteSOL"); expect(screen.getByRole("listitem", { name: "Position XYZ GOLD" })).toBeInTheDocument();
    expect(screen.getAllByRole("table")).toHaveLength(1); clean();
    docs.portfolio.chart = { ...docs.portfolio.chart, coin: "xyz:GOLD" };
    fireEvent.click(screen.getByRole("button", { name: "GOLD" })); await later();
    expect(last("portfolio").get("coin")).toBe("xyz:GOLD"); expect(screen.getByRole("region", { name: /^GOLD : long de/ })).toHaveTextContent("Aucun TP ni SL posé"); clean();
    fireEvent.click(screen.getByRole("button", { name: "‹ Traders" })); await later();
    expect(screen.getByRole("list", { name: "Liste des portefeuilles" })).toBeInTheDocument();
  });
  it("ouvre le graphique sur la plus grosse position quand la crypto choisie n'y est pas", async () => {
    docs.portfolio = wallet();
    await open(`${at}&portefeuille=${address}`); await later();
    expect(last("portfolio").get("coin")).toBe("BTC");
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
  it("montre les signaux tels que le serveur les donne", async () => {
    docs.traders.signals = [{ key: "bias", state: "short", tone: null, value: 22, count: 9 }, { key: "flow", state: "buy", tone: null, value: 83, count: 4, hours: 1, net_usd: 4e5 }, { key: "winners", state: "unknown", tone: null, value: null, count: 0 }, { key: "exposure", state: "danger", tone: "red", value: 4, count: 2 }];
    docs.traders.near = { pct: 5, long: 1e6, short: 5e5, lean: 1 };
    docs.traders.flows = { since_ms: docs.traders.bars.at(-3).at, step_ms: 300_000, spans: { "1": null, "4": null, "24": null }, bars: [[docs.traders.bars.at(-1).at, 5e5, 1e5, 4, 3e5, 0]] };
    await open(at);
    const line = screen.getByRole("group", { name: "Signaux" });
    for (const value of ["Biais Short 78 %", "Achètent 400 k $ en 1 h", "Gagnantes : pas encore lues", "Liquidations : risque fort : 1,5 M $"]) expect(line).toHaveTextContent(value);
    clean();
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
