import React, { useEffect, useRef, useState } from "react";
import {
  DEVICE, devicePlace, deviceZone, duration, EXCHANGES, FIXED, PLACES, readPlace, savePlace, sessionsOn, sessionState, wallClock,
  type Exchange, type SessionState,
} from "../lib/marketClocks";
import "./market-clocks.css";

/** Heure courante, rafraîchie à chaque changement de minute et au retour sur l'application. */
function useMinute(): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      clearTimeout(timer);
      setNow(Date.now());
      timer = setTimeout(tick, 60_000 - (Date.now() % 60_000) + 20);
    };
    const resume = () => { if (document.visibilityState === "visible") tick(); };
    tick();
    document.addEventListener("visibilitychange", resume);
    return () => { clearTimeout(timer); document.removeEventListener("visibilitychange", resume); };
  }, []);
  return now;
}

const STATE = { open: "Ouverte", pause: "Pause", closed: "Fermée" } as const;
const NOTE = { holiday: "Jour férié", weekend: "Week-end", early: "Séance écourtée" } as const;
const dayName = (ms: number, zone: string) =>
  new Intl.DateTimeFormat("fr-FR", { timeZone: zone, weekday: "long", day: "numeric", month: "long" }).format(ms);

type Clock = { key: string; label: string; city: string; zone: string; exchange: Exchange | null; status: SessionState | null };

function verb(c: Clock, s: SessionState): string {
  if (s.state !== "open") return "ouvre";
  return c.exchange && sessionsOn(c.exchange, wallClock(s.next, c.zone).date).some(([open]) => open > s.next) ? "pause" : "ferme";
}

const Detail: React.FC<{ clock: Clock; now: number; here: string }> = ({ clock, now, here }) => {
  const { exchange: x, status: s } = clock;
  if (!x || !s) return <p>Pas de bourse suivie pour ce lieu : l’heure seulement.</p>;
  const at = (zone: string) => wallClock(s.next, zone);
  const sameDay = at(here).date === wallClock(now, here).date;
  const hours = sessionsOn(x, wallClock(s.next, x.zone).date).map((pair) => pair.map((ms) => wallClock(ms, x.zone).time).join(" à "));
  const action = { ouvre: "Ouvre", ferme: "Ferme", pause: "Pause de midi" }[verb(clock, s)];
  return <>
    <p><b data-state={s.state}>{STATE[s.state]}</b>{s.note && ` · ${NOTE[s.note]}`}</p>
    <p>{action} dans {duration(s.next - now)}, {sameDay ? "" : `${dayName(s.next, here)} `}à {at(here).time} pour toi.</p>
    <p className="clock-hours">{x.venue} : {hours.join(", puis ")}, heure de {x.city}.</p>
    {!s.calendarKnown && <p>Jours fériés non connus après le {x.through.split("-").reverse().join("/")}.</p>}
  </>;
};

export const MarketClocks: React.FC = () => {
  const now = useMinute();
  const [choice, setChoice] = useState(readPlace);
  const [saved, setSaved] = useState(true);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);

  // Relu à chaque minute : le fuseau du téléphone change tout seul en voyage.
  const here = deviceZone();
  const mine = PLACES.find((p) => p.id === choice) ?? devicePlace(here);
  const clocks: Clock[] = [
    ...FIXED.map((id) => ({ key: id, label: id === "chine" ? "Chine" : EXCHANGES[id].city, city: EXCHANGES[id].city, zone: EXCHANGES[id].zone,
      exchange: EXCHANGES[id] })),
    { key: "mine", label: mine.id === DEVICE ? "Live sync" : mine.city, city: mine.city, zone: mine.zone, exchange: mine.exchange && EXCHANGES[mine.exchange] },
  ].map((c) => ({ ...c, status: c.exchange && sessionState(c.exchange, now) }));

  return <div className="market-clocks" ref={root}>
    <button type="button" className="clock-strip" ref={trigger} aria-expanded={open} aria-controls="clock-panel"
      aria-label="Horloges des marchés" onClick={() => setOpen(!open)}>
      {clocks.map((c) => <span className="clock" key={c.key} data-testid={`clock-${c.key}`} data-state={c.status?.state ?? "none"}>
        <span className="clock-city">{c.label}</span>
        <span className="clock-time">{wallClock(now, c.zone).time}</span>
        <span className="clock-state">{c.status ? STATE[c.status.state] : c.city}</span>
        {c.status && <span className="clock-next">{verb(c, c.status)} {duration(c.status.next - now)}</span>}
      </span>)}
    </button>
    {open && <section className="clock-panel" id="clock-panel" aria-label="Détail des horloges">
      <ul>{clocks.map((c) => <li key={c.key}>
        <h2>{c.label}{c.label !== c.city && ` · ${c.city}`}<span>{wallClock(now, c.zone).time}</span></h2>
        <Detail clock={c} now={now} here={here} />
      </li>)}</ul>
      <label className="clock-choice">Quatrième horloge
        <select value={choice} onChange={(e) => { setChoice(e.target.value); setSaved(savePlace(e.target.value)); }}>
          <option value={DEVICE}>Live sync : là où je suis ({devicePlace(here).city})</option>
          {PLACES.map((p) => <option key={p.id} value={p.id}>{p.city}{p.exchange ? ` · ${EXCHANGES[p.exchange].venue}` : ""}</option>)}
        </select>
      </label>
      <p className="clock-note">{saved ? "Live sync suit le fuseau horaire de ton appareil, sans GPS." : "Stockage indisponible : choix gardé pour cette session."} Horaires prévus par les bourses ; une interruption imprévue n’apparaît pas ici.</p>
    </section>}
  </div>;
};
