import React from "react";
import { STEP_LABEL, STEPS, type Measures as Values } from "./contextClient";
import { signedPct } from "./format";

/** Quatre durées, toujours dans le même ordre. Une mesure manquante garde sa place et son motif.
 *  `tone` colore une variation de prix ; le nombre de positions ouvertes reste neutre. */
export const Measures: React.FC<{ values: Values; label: string; tone?: boolean }> = ({ values, label, tone }) =>
  <dl className="mk-measures" aria-label={label}>{STEPS.map(step => {
    const item = values[step];
    const text = item.state === "READ" ? signedPct(item.pct) : item.state === "PENDING" ? "à venir" : "manquant";
    const dir = text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat";
    return <div key={step}><dt>{STEP_LABEL[step]}</dt>
      <dd data-state={item.state} className={tone && item.state === "READ" ? "mk-change" : undefined} data-dir={dir}>{text}</dd></div>;
  })}</dl>;
