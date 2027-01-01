// Le graphique commun vit dans son propre arbre (shadow DOM) : ces aides le lisent et le touchent comme un doigt.
import { act, fireEvent } from "@testing-library/react";

export const host = (testId: string) => { const node = document.querySelector<HTMLElement>(`[data-testid="${testId}"]`); if (!node?.shadowRoot) throw new Error(`graphique absent : ${testId}`); return node; };
export const inside = (testId: string) => { const root = host(testId).shadowRoot!; return { root, chart: root.getElementById("chart")!, read: (id: string) => root.getElementById(id)!.textContent!.replace(/\s/g, " "), all: (query: string) => [...root.querySelectorAll<HTMLElement>(query)] }; };
/** Rectangles dessinés : ceux d'une même couleur partagent un tracé. */
export const solidsOf = (root: ParentNode, query = "") => [...root.querySelectorAll(`#base path[data-bars]${query}`)].reduce((sum, path) => sum + path.getAttribute("d")!.split("M").length - 1, 0);
type Kind = "pointerdown" | "pointermove" | "pointerup" | "pointercancel";
export const finger = (node: Element, type: Kind, id: number, x: number, y = 100, pointerType = "touch") =>
  node.dispatchEvent(Object.assign(new Event(type, { bubbles: true }), { pointerId: id, clientX: x, clientY: y, pointerType, button: 0 }));
export const frame = () => act(async () => { await new Promise(done => setTimeout(done, 40)); });
/** Appui court ; deux appuis proches recentrent. */
export const tap = async (node: Element, x: number, y = 100) => { finger(node, "pointerdown", 1, x, y); finger(node, "pointerup", 1, x, y); await frame(); };
/** Glissé d'un doigt. */
export const slide = async (node: Element, from: [number, number], to: [number, number]) => { finger(node, "pointerdown", 1, ...from); finger(node, "pointermove", 1, ...to); await frame(); finger(node, "pointerup", 1, ...to); await frame(); };
export const click = async (node: Element) => { await act(async () => { fireEvent.click(node); }); };
