import type { studyInput } from "../LiveStudies";
export function mountStudies(node: HTMLElement): {
  update(data: ReturnType<typeof studyInput>, props: Parameters<typeof studyInput>[0]): void;
  dispose(): void;
};
