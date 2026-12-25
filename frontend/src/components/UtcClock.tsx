import React, { useEffect, useState } from "react";
import "./utc-clock.css";

// Horloge UTC de l'en-tête, dessinée en chiffres à sept segments. Heure de l'appareil convertie en UTC, sans réseau.
// Segments d'un chiffre de 20 × 36, dans l'ordre : haut, haut droit, bas droit, bas, bas gauche, haut gauche, milieu.
const SEGMENTS = [
  "3,1 17,1 13,5 7,5", "19,3 19,17 17,17.5 15,15 15,7", "19,33 19,19 17,18.5 15,21 15,29", "3,35 17,35 13,31 7,31",
  "1,33 1,19 3,18.5 5,21 5,29", "1,3 1,17 3,17.5 5,15 5,7", "4,18 7,16 13,16 16,18 13,20 7,20",
];
const LIT = ["012345", "12", "01346", "01236", "1256", "02356", "023456", "012", "0123456", "012356"];
const COLUMNS = [0, 25, 61, 86];

const Digit: React.FC<{ value: number; x: number }> = ({ value, x }) => (
  <g transform={`translate(${x} 0)`}>
    {[...LIT[value]].map((i) => <polygon key={i} points={SEGMENTS[Number(i)]} />)}
  </g>
);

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

export const UtcClock: React.FC = () => {
  const time = new Date(useMinute()).toISOString().slice(11, 16);
  return (
    <div className="utc-clock" role="img" aria-label={`${time} UTC`}>
      <span className="utc-clock-buttons"><i /><i /><i /></span>
      <span className="utc-clock-screen">
        <svg viewBox="0 0 106 36" aria-hidden="true">
          {[...time.replace(":", "")].map((c, i) => <Digit key={i} value={Number(c)} x={COLUMNS[i]} />)}
          <rect x="51" y="9" width="5" height="5" /><rect x="51" y="22" width="5" height="5" />
        </svg>
        <small>UTC</small>
      </span>
    </div>
  );
};
