import type { ChartData, ChartProps } from "../LiveStudies";
export const CATALOGUE: [id: string, title: string, description: string][];
export function mountStudies(node: HTMLElement): {
  update(data: ChartData, props: ChartProps): void;
  dispose(): void;
};
/** Oublie la position gardée d'un graphique, ou de tous. */
export function forgetViews(name?: string): void;
