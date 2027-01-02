// Marché V3 : axes et gestes du graphique commun, sans écran.
import { describe, expect, it } from "vitest";
import { DAY, fullDate, panned, pinchAxis, placeTags, settle, spanText, spreadRatio, squeezed, timeTicks, widened } from "../market/studies/view";

const MIN = 60_000, utc = (...at: [number, number, number, number?, number?]) => Date.UTC(...at);
const ticks = (from: number, bars: number, minutes: number, width = 300) => timeTicks(from, from + bars * minutes * MIN, width / (bars * minutes * MIN), minutes * MIN);

describe("Heure UTC", () => {
  it.each([1, 5, 15, 30, 60])("marque minuit avec sa date, à %i min", minutes => {
    const midnight = utc(2027, 0, 1), found = ticks(midnight - 20 * minutes * MIN, 40, minutes), marks = found.filter(tick => tick.midnight);
    expect(marks.map(tick => tick.at)).toContain(midnight); expect(marks.find(tick => tick.at === midnight)!.label).toBe("01/01");
    expect(marks.every(tick => tick.at % DAY === 0)).toBe(true); expect(found.every(tick => tick.at % (minutes * MIN) === 0)).toBe(true);
  });
  it("change de mois et d'année sans erreur, année entière au réticule", () => {
    expect(spanText(utc(2026, 11, 31, 23, 45), utc(2027, 0, 1))).toBe("31/12 23:45 – 01/01 00:00 UTC");
    expect(spanText(utc(2027, 0, 31, 23, 30), utc(2027, 1, 1, 0, 30))).toBe("31/01 23:30 – 01/02 00:30 UTC");
    expect(spanText(utc(2028, 1, 29, 10), utc(2028, 1, 29, 11))).toBe("29/02 10:00 – 11:00 UTC");
    expect(fullDate(utc(2026, 11, 31, 23, 45))).toBe("31/12/2026 23:45"); expect(fullDate(utc(2027, 0, 1))).toBe("01/01/2027 00:00");
  });
  it("sans minuit visible, met la date au début de la fenêtre", () => {
    const from = utc(2027, 0, 1, 9), found = ticks(from, 60, 1);
    expect(found[0]).toEqual({ at: from, label: "01/01", midnight: false }); expect(found.some(tick => tick.midnight)).toBe(false);
  });
  it("ne superpose aucun repère, même sur plusieurs jours", () => {
    for (const [bars, minutes] of [[60, 1], [288, 5], [600, 15], [600, 60]]) {
      const from = utc(2026, 11, 30, 7), scale = 300 / (bars * minutes * MIN), named = ticks(from, bars, minutes).filter(tick => tick.label);
      named.slice(1).forEach((tick, i) => expect((tick.at - named[i].at) * scale).toBeGreaterThanOrEqual(43.9));
    }
  });
  it("ne dépend pas de l'heure du téléphone", () => {
    const before = process.env.TZ, seen = ["UTC", "America/Mexico_City", "Asia/Tokyo"].map(zone => { process.env.TZ = zone; return [new Date(0).getTimezoneOffset(), JSON.stringify(ticks(utc(2026, 11, 31, 20), 96, 5)) + fullDate(utc(2027, 0, 1)) + spanText(utc(2026, 11, 31, 23), utc(2027, 0, 1))] as const; });
    if (before === undefined) delete process.env.TZ; else process.env.TZ = before;
    expect(new Set(seen.map(item => item[0])).size).toBe(3); // le fuseau a vraiment changé
    expect(new Set(seen.map(item => item[1])).size).toBe(1);
  });
});

describe("Gestes", () => {
  const view = { span: 60, right: 150 }, count = 200, at = (v: { span: number; right: number | null }, ratio: number) => { const seen = settle(v, count); return seen.left + ratio * seen.span; };
  it.each([0.2, 0.5, 0.8])("élargit autour des doigts : la bougie visée ne bouge pas (%f)", ratio => {
    const next = widened(view, 1.7, ratio, 0, count); expect(next.span).toBeCloseTo(60 / 1.7, 9); expect(at(next, ratio)).toBeCloseTo(at(view, ratio), 9);
    const back = widened(next, 1 / 1.7, ratio, 0, count); expect(back.span).toBeCloseTo(60, 9); expect(back.right).toBeCloseTo(150, 9); // pincer inverse
  });
  it("étire les prix autour du prix visé", () => {
    for (const ratio of [0, 0.3, 1]) { const from = { lo: 100, hi: 200 }, next = squeezed(from, 2, ratio), aimed = (r: typeof from) => r.hi - ratio * (r.hi - r.lo); expect(next.hi - next.lo).toBeCloseTo(50, 9); expect(aimed(next)).toBeCloseTo(aimed(from), 9); }
  });
  it("choisit un seul axe quand le geste est presque droit, les deux en diagonale, aucun sans vrai mouvement", () => {
    const from = { dx: 100, dy: 100 };
    expect(pinchAxis(from, { dx: 105, dy: 104 })).toBeNull(); expect(pinchAxis(from, { dx: 150, dy: 105 })).toBe("time"); expect(pinchAxis(from, { dx: 96, dy: 40 })).toBe("price"); expect(pinchAxis(from, { dx: 140, dy: 135 })).toBe("both");
  });
  it("doigts alignés : pas de saut ni de division par zéro", () => { for (const to of [0, 4, 9, 40]) { const ratio = spreadRatio(0, to); expect(ratio).toBeGreaterThan(0.5); expect(ratio).toBeLessThan(2); } expect(spreadRatio(100, 200)).toBe(2); });
  it("s'arrête aux deux bouts, et suit de nouveau le direct à droite", () => {
    expect(settle(panned(view, 9_999, count), count).left).toBe(0); expect(panned(view, -9_999, count).right).toBeNull(); expect(settle({ span: 60, right: null }, 5).right).toBe(5);
  });
  it("espace les noms : aucun n'en touche un autre, les plus forts d'abord", () => {
    const items = Array.from({ length: 24 }, (_, i) => ({ x: 10 + i * 12, top: 100, bottom: 130, up: i % 2 === 0, text: "DOGE", size: i })), placed = placeTags(items, { width: 300, height: 260 });
    expect(placed.length).toBeGreaterThan(1); expect(placed.length).toBeLessThanOrEqual(7); expect(placed[0].index).toBe(23);
    placed.forEach((a, i) => placed.slice(i + 1).forEach(b => expect(a.x + a.w < b.x || b.x + b.w < a.x || a.y + a.h < b.y || b.y + b.h < a.y).toBe(true)));
  });
});
