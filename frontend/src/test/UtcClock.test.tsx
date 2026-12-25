import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UtcClock } from "../components/UtcClock";

describe("Horloge UTC", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); });

  it("affiche l'heure UTC sur 24 heures et change à la minute, minuit compris", () => {
    vi.setSystemTime("2026-12-25T23:58:30Z");
    render(<UtcClock />);
    expect(screen.getByRole("img", { name: "23:58 UTC" })).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(31_000); });
    expect(screen.getByRole("img", { name: "23:59 UTC" })).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(screen.getByRole("img", { name: "00:00 UTC" })).toBeInTheDocument();
  });
  it("se remet à l'heure au retour sur l'application", () => {
    vi.setSystemTime("2026-12-25T08:00:00Z");
    render(<UtcClock />);
    vi.setSystemTime("2026-12-25T12:34:00Z");
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(screen.getByRole("img", { name: "12:34 UTC" })).toBeInTheDocument();
  });
  it("dessine chaque chiffre avec le bon nombre de segments", () => {
    const count = [6, 2, 5, 5, 4, 5, 6, 3, 7, 6];
    for (let h = 0; h < 24; h++) {
      const time = `${String(h).padStart(2, "0")}:${h % 6}${h % 10}`;
      vi.setSystemTime(`2026-12-25T${time}:00Z`);
      const { container, unmount } = render(<UtcClock />);
      expect([...container.querySelectorAll("g")].map((g) => g.children.length))
        .toEqual([...time.replace(":", "")].map((c) => count[Number(c)]));
      unmount();
    }
  });
});
