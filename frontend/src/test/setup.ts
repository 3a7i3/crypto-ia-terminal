import "@testing-library/jest-dom/vitest";
import { beforeEach } from "vitest";

// jsdom does not implement scrolling.
window.scrollTo = (() => undefined) as typeof window.scrollTo;

beforeEach(() => {
  window.history.replaceState({}, "", "/");
});
