import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarketClocks } from "../components/MarketClocks";
import {
  devicePlace, duration, EXCHANGES, instant, PLACE_KEY, readPlace, sessionsOn, sessionState, utcOffset, wallClock, type ExchangeId,
} from "../lib/marketClocks";

const state = (id: ExchangeId, utc: string) => {
  const s = sessionState(EXCHANGES[id], Date.parse(utc));
  return [s.state, new Date(s.next).toISOString().slice(0, 16), s.note];
};

describe("Séances des bourses", () => {
  it("ouvre et ferme New York à la minute exacte, hiver comme été", () => {
    expect(state("new-york", "2027-01-05T14:29:59Z")).toEqual(["closed", "2027-01-05T14:30", null]);
    expect(state("new-york", "2027-01-05T14:30:00Z")).toEqual(["open", "2027-01-05T21:00", null]);
    expect(state("new-york", "2027-01-05T21:00:00Z")).toEqual(["closed", "2027-01-06T14:30", null]);
    expect(state("new-york", "2027-07-06T13:30:00Z")).toEqual(["open", "2027-07-06T20:00", null]);
  });
  it("suit les changements d'heure, décalés entre New York et Londres", () => {
    // Vendredi avant, lundi après le passage américain (14 mars 2027) ; Londres change le 28 mars.
    expect(state("new-york", "2027-03-12T22:00:00Z")[1]).toBe("2027-03-15T13:30");
    expect(state("londres", "2027-03-12T22:00:00Z")[1]).toBe("2027-03-15T08:00");
    expect(state("londres", "2027-03-30T06:00:00Z")[1]).toBe("2027-03-30T07:00");
  });
  it("suit New York pour les horaires de la Bourse mexicaine, sans heure d'été à Mexico", () => {
    expect(state("mexico", "2027-01-05T14:30:00Z")).toEqual(["open", "2027-01-05T21:00", null]);
    expect(state("mexico", "2027-07-06T13:30:00Z")).toEqual(["open", "2027-07-06T20:00", null]);
    const local = (day: string) => sessionsOn(EXCHANGES.mexico, day)[0].map((ms) => wallClock(ms, "America/Mexico_City").time);
    expect([local("2027-01-05"), local("2027-07-06")]).toEqual([["08:30", "15:00"], ["07:30", "14:00"]]);
    expect(state("mexico", "2026-12-25T20:00:00Z")).toEqual(["closed", "2026-12-28T14:30", "holiday"]);
    expect(devicePlace("America/Mexico_City")).toMatchObject({ city: "Mexico", exchange: "mexico" });
  });
  it("affiche la pause de midi en Chine", () => {
    expect(state("chine", "2027-01-05T03:29:00Z")).toEqual(["open", "2027-01-05T03:30", null]);
    expect(state("chine", "2027-01-05T03:30:00Z")).toEqual(["pause", "2027-01-05T05:00", null]);
    expect(state("chine", "2027-01-05T07:00:00Z")).toEqual(["closed", "2027-01-06T01:30", null]);
  });
  it("reste fermée les jours fériés, les week-ends et les longs congés", () => {
    expect(state("new-york", "2026-12-25T15:00:00Z")).toEqual(["closed", "2026-12-28T14:30", "holiday"]);
    expect(state("londres", "2026-12-26T10:00:00Z")).toEqual(["closed", "2026-12-29T08:00", "weekend"]);
    expect(state("chine", "2027-02-04T07:00:00Z")).toEqual(["closed", "2027-02-15T01:30", null]);
  });
  it("applique les fermetures anticipées", () => {
    expect(state("londres", "2026-12-31T12:00:00Z")).toEqual(["open", "2026-12-31T12:30", "early"]);
    expect(state("hong-kong", "2026-12-31T04:00:00Z")).toEqual(["closed", "2027-01-04T01:30", "early"]);
  });
  it("signale un calendrier dépassé au lieu de le supposer complet", () => {
    const at = (utc: string) => sessionState(EXCHANGES.chine, Date.parse(utc)).calendarKnown;
    expect(at("2027-12-30T02:00:00Z")).toBe(true);
    expect(at("2027-12-31T08:00:00Z")).toBe(false);
  });
  it("ne liste que des jours de semaine et des dates couvertes", () => {
    for (const x of Object.values(EXCHANGES)) {
      for (const date of [...x.closed, ...Object.keys(x.early)]) {
        expect([0, 6], `${x.id} ${date}`).not.toContain(new Date(`${date}T00:00:00Z`).getUTCDay());
        expect(date <= x.through, `${x.id} ${date}`).toBe(true);
      }
      expect(Object.keys(x.early).filter((d) => x.closed.includes(d))).toEqual([]);
      expect(sessionsOn(x, "2027-01-05")).toHaveLength(x.hours.length);
    }
  });
  it("convertit une heure murale en instant et inversement", () => {
    for (const { zone } of Object.values(EXCHANGES)) for (const day of ["2027-01-15", "2027-03-15", "2027-07-15", "2027-11-08"])
      expect(wallClock(instant(day, "09:30", zone), zone)).toEqual({ date: day, time: "09:30" });
    expect([duration(30_000), duration(3 * 3_600_000 + 5 * 60_000), duration(52 * 3_600_000)]).toEqual(["1 min", "3 h 05", "2 j 4 h"]);
  });
  it("donne l'écart avec UTC, heure d'été et demi-heures comprises", () => {
    const at = Date.parse("2027-01-05T14:29:30Z");
    expect([utcOffset(at, "America/Mexico_City"), utcOffset(at, "Asia/Kolkata"), utcOffset(at, "UTC")]).toEqual(["\u22126 h", "+5 h 30", "même heure"]);
    expect(utcOffset(Date.parse("2027-07-05T14:29:30Z"), "America/New_York")).toBe("\u22124 h");
  });
  it("rattache l'appareil à la bourse de son pays, sans en inventer une", () => {
    expect(devicePlace("America/Vancouver")).toMatchObject({ city: "Vancouver", exchange: "toronto" });
    expect(devicePlace("Europe/Paris").exchange).toBe("paris");
    expect(devicePlace("America/Argentina/Buenos_Aires")).toMatchObject({ city: "Buenos Aires", exchange: null });
  });
});

describe("Bandeau des horloges", () => {
  let zone: string;
  beforeEach(() => {
    localStorage.clear();
    zone = "America/Toronto";
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] }); // Intl reste réel : le fuseau est simulé ci-dessous.
    vi.setSystemTime("2027-01-05T14:29:30Z");
    const real = Intl.DateTimeFormat.prototype.resolvedOptions;
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function (this: Intl.DateTimeFormat) {
      return { ...real.call(this), timeZone: zone };
    });
  });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });
  const clock = (key: string) => screen.getByTestId(`clock-${key}`);

  it("montre cinq horloges et passe à l'ouverture tout seul", () => {
    render(<MarketClocks />);
    expect(clock("utc")).toHaveTextContent("UTC14:29live \u22125 hMachine");
    expect(clock("new-york")).toHaveTextContent("New York09:29UTC \u22125 hFerméeouvre 1 min");
    expect(clock("londres")).toHaveTextContent("Londres14:29= UTCOuverteferme 2 h 01");
    expect(clock("chine")).toHaveTextContent("Chine22:29UTC +8 hFermée");
    expect(clock("mine")).toHaveTextContent("Live sync09:29UTC \u22125 hFermée");
    act(() => { vi.advanceTimersByTime(31_000); });
    expect(clock("new-york")).toHaveTextContent("09:30UTC \u22125 hOuverteferme 6 h 30");
  });
  it("suit l'appareil quand son fuseau change en voyage", () => {
    render(<MarketClocks />);
    zone = "Asia/Dubai";
    act(() => { vi.advanceTimersByTime(31_000); });
    expect(clock("mine")).toHaveTextContent("Live sync18:30UTC +4 hDubaï");
  });
  it("mémorise la ville choisie, puis revient en automatique", () => {
    render(<MarketClocks />);
    fireEvent.click(screen.getByRole("button", { name: "Horloges des marchés" }));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "tokyo" } });
    expect(clock("mine")).toHaveTextContent("Tokyo23:29UTC +9 hFermée");
    expect(readPlace()).toBe("tokyo");
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "device" } });
    expect(clock("mine")).toHaveTextContent("Live sync09:29");
    localStorage.setItem(PLACE_KEY, "atlantide");
    expect(readPlace()).toBe("device");
  });
  it("donne les heures de l'appareil dans le détail et se ferme avec Échap", () => {
    render(<MarketClocks />);
    const button = screen.getByRole("button", { name: "Horloges des marchés" });
    fireEvent.click(button);
    const panel = screen.getByRole("region", { name: "Détail des horloges" });
    expect(within(panel).getByText(/Ferme dans 2 h 01, à 11:30 pour toi/)).toBeInTheDocument();
    expect(within(panel).getByText("08:00 UTC = 03:00 chez toi, 16:00 à Shanghai, 08:00 à Londres, 03:00 à New York.")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("region", { name: "Détail des horloges" })).toBeNull();
    expect(button).toHaveFocus();
  });
});
