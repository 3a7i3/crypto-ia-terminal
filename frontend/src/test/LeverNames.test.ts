// Noms des leviers : jamais sur une bougie, une sortie de force ou un autre nom.
import { describe, expect, it } from "vitest";
import { placeName, type Box } from "../market/tape/DerivChart";

const PLOT = 300, HEIGHT = 340, hits = (a: Box, b: Box) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
describe("Place d'un nom de levier", () => {
  it("au-dessus de son trait, contre le bord droit, quand rien ne gêne", () => {
    expect(placeName("×25 longs", 0, PLOT, 100, HEIGHT, [])).toMatchObject({ x: 296, y: 96 });
  });
  it("historique court : douze bougies au bord droit, le nom se pose à côté", () => {
    const candles = Array.from({ length: 12 }, (_, i): Box => [PLOT - 72 + i * 6, 70, PLOT - 66 + i * 6, 130]), found = placeName("×25 longs", 0, PLOT, 100, HEIGHT, candles)!;
    expect(candles.some(box => hits(box, found.box))).toBe(false); expect(found.x).toBeLessThanOrEqual(PLOT - 72);
  });
  it("passe sous le trait si le dessus est pris, et se tait si tout est pris", () => {
    expect(placeName("×25 longs", 0, PLOT, 100, HEIGHT, [[0, 80, PLOT, 99]])!.y).toBe(113);
    expect(placeName("×25 longs", 0, PLOT, 100, HEIGHT, [[0, 60, PLOT, 140]])).toBeNull();
  });
  it("ne sort jamais du graphique, même pour une bande née à la dernière bougie", () => {
    for (const middle of [2, 9, 170, 335, 339]) { const found = placeName("×100 shorts", PLOT - 5, PLOT, middle, HEIGHT, []); if (found) { expect(found.box[0]).toBeGreaterThanOrEqual(0); expect(found.box[1]).toBeGreaterThanOrEqual(0); expect(found.y).toBeLessThanOrEqual(HEIGHT - 2); expect(found.x).toBe(PLOT - 4); } }
  });
});
