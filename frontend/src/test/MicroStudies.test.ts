import { describe, expect, it, vi } from "vitest";
import { studyInput } from "../market/LiveStudies";
import { mountStudies } from "../market/studies/chart";
import type { MicroTape } from "../market/tape/contract";

const at = Date.UTC(2026, 11, 26, 8);
const input = () => ({
  symbol: "ETH_USDT", venue: "OKX", interval: "1m" as const, source: "ALL" as const,
  interrupted: false, onInterval: vi.fn(), onTrades: vi.fn(), onSource: vi.fn(),
  candles: { aggressorColours: false, step_ms: 60000, rows: [0, 2, 3].map(i => ({
    open_ms: at + i * 60000, open: 101, close: 102, high: 103, low: 100,
    closed: i !== 3, amount_usdt: 100,
  })) },
  flow: {
    symbol: "ETH_USDT", interval: "1m", source: "ALL", reference: "OKX", step_ms: 60000,
    late: false, bars: [0, 2, 3].map(i => ({
      at: at + i * 60000, buy: 70, sell: 30, count: 3, gaps: i === 2 ? ["HTX"] : [],
      o: 101, c: 102, h: 103, l: 100, big: null,
    })),
  } as unknown as MicroTape,
});

describe("Microstructure V3", () => {
  it("conserve les trous, et suspend le delta partiel ou non clos", () => {
    const { bars } = studyInput(input());
    expect(bars.map(b => b.d)).toEqual([40, null, null, null]);
    expect(bars[1].c).toBeNull();
    expect(bars[3].pending).toBe(true);
  });
  it("montre ce qui a été lu d’une bougie trouée, sans l’ajouter aux indicateurs", () => {
    const p = input();
    p.flow.bars[1].gaps = ["HYPERLIQUID", "KRAKEN"];
    p.candles.rows.pop();
    p.flow.bars.pop();
    const data = studyInput(p);
    expect(data.bars.map(b => b.partial)).toEqual([null, null, { a: 70, v: 100, d: 40 }]);
    expect([data.bars[2].v, data.bars[2].d]).toEqual([null, null]);
    const host = document.createElement("div"), graph = mountStudies(host), root = host.shadowRoot!;
    graph.update(data, p);
    const read = (id: string) => root.getElementById(id)!.textContent;
    expect(read("metrics")).toContain("Volume≥ 100");
    expect(read("metrics")).toContain("Delta lu40");
    expect(read("bias")).toContain("Flux incomplet · Hyperliquid, Kraken");
    expect(read("status")).toBe("Flux partiel");
    expect(root.querySelectorAll('#base rect[opacity="0.42"]')).toHaveLength(2);
    expect(root.querySelectorAll('#base rect[opacity="0.82"]')).toHaveLength(2);
    expect([...root.querySelectorAll("#venue option")].map(o => o.textContent)).toEqual(["Tous les exchanges", "MEXC", "OKX", "Bitget", "Gate", "KuCoin", "HTX", "Hyperliquid", "Coinbase", "Kraken"]);
    graph.dispose();
  });
  it("refuse les réponses incompatibles, périmées ou interrompues", () => {
    const p = input();
    for (const extra of [{ symbol: "BTC_USDT" }, { interval: "5m" }, { source: "HTX" }, { late: true }]) {
      const flow = { ...p.flow, ...extra } as MicroTape;
      expect(studyInput({ ...p, flow }).bars[0].d).toBeNull();
    }
    expect(studyInput({ ...p, interrupted: true }).bars[0].v).toBeNull();
    expect(studyInput({ ...p, source: "HTX" }).bars).toHaveLength(0);
  });
  it("distingue un zéro observé d’une absence", () => {
    const p = input();
    Object.assign(p.flow.bars[0], { buy: 0, sell: 0, count: 0 });
    expect(studyInput(p).bars[0].d).toBe(0);
    p.flow.bars[0].buy = null;
    expect(studyInput(p).bars[0].d).toBeNull();
  });
  it("monte le graphique, les modèles et le réticule sans conserver de données de démonstration", () => {
    const host = document.createElement("div"), p = input();
    const graph = mountStudies(host), root = host.shadowRoot!;
    graph.update(studyInput(p), p);
    const chart = root.getElementById("chart")!;
    chart.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft" }));
    expect(root.querySelectorAll("#overlay line")).toHaveLength(2);
    for (const b of root.querySelectorAll<HTMLButtonElement>("[data-preset]")) {
      b.click();
      expect(root.querySelector("#base")!.innerHTML).not.toMatch(/NaN|Infinity|undefined/);
    }
    expect(root.querySelectorAll("[data-preset]")).toHaveLength(11);
    root.querySelector<HTMLButtonElement>("[data-step='5']")!.click();
    expect(p.onInterval).toHaveBeenCalledWith("5m");
    graph.dispose();
    expect(root.childNodes.length).toBe(0);
  });
});
