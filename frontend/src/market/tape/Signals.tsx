import React from "react";
import type { Signal } from "./contract";
import { NBSP, num } from "./ui";

type Tone = "up" | "down" | "green" | "amber" | "red" | "flat";
const MARK: Record<Tone, string> = { up: "▲", down: "▼", green: "●", amber: "▲", red: "▲", flat: "" };
/** Un mot et une couleur. Le signe évite de dépendre de la seule couleur. */
export const Badge: React.FC<{ tone: Tone; children: React.ReactNode }> = ({ tone, children }) => <span className="mk-badge" data-tone={tone}>{MARK[tone] && <i aria-hidden="true">{tone === "amber" || tone === "red" ? "!" : MARK[tone]}</i>}{children}</span>;

const WORD: Record<Signal["key"], Partial<Record<Signal["state"], string>>> = {
  bias: { long: "Biais Long", short: "Biais Short", split: "Partagé", none: "Aucune position" },
  winners: { long: "Biais Long", short: "Biais Short", split: "Partagé", none: "Aucune" },
  flow: { buy: "Achètent", sell: "Vendent", split: "Équilibre", none: "Aucun mouvement" },
  margin: { ok: "Marge à l’aise", watch: "Marge à surveiller", danger: "Marge en danger", none: "Marge non mesurée" },
  exposure: { ok: "Calme", watch: "À surveiller", danger: "Risque fort", none: "Aucune" },
  liquidation: { ok: "Liquidation loin", watch: "Liquidation proche", danger: "Liquidation imminente", none: "Pas de liquidation" },
};
export const wordOf = (signal: Signal) => WORD[signal.key][signal.state] ?? "Pas encore lu";
const toneOf = ({ state, tone }: Signal): Tone => tone ?? (state === "long" || state === "buy" ? "up" : state === "short" || state === "sell" ? "down" : "flat");
export const SignalBadge: React.FC<{ signal: Signal }> = ({ signal }) => <Badge tone={toneOf(signal)}>{wordOf(signal)}</Badge>;
export const signalOf = (rows: Signal[], key: Signal["key"]) => rows.find(row => row.key === key);

/** Jauge à deux côtés : vert à gauche, rouge à droite. Vide quand rien n’est mesuré. */
export const SplitGauge: React.FC<{ pct: number | null; label: string }> = ({ pct, label }) => <div className="mk-gauge" data-split={pct !== null || undefined} role="img" aria-label={pct === null ? `${label} : pas de mesure` : `${label} : ${Math.round(pct)} % contre ${100 - Math.round(pct)} %`}>{pct !== null && <i style={{ width: `${pct}%` }} />}</div>;
/** Jauge de danger : pleine à la liquidation. */
export const RiskGauge: React.FC<{ pct: number | null; tone: Signal["tone"]; label: string }> = ({ pct, tone, label }) => <div className="mk-gauge" role="img" aria-label={label}>{pct !== null && <i data-tone={tone ?? undefined} style={{ width: `${Math.max(3, Math.min(100, pct))}%` }} />}</div>;
/** Échelle de la jauge d’une distance : vide à 20 % ou plus, pleine à 0. */
export const closeness = (distance: number | null) => distance === null ? null : Math.max(0, 100 - 5 * Math.abs(distance));
export const away = (distance: number | null) => distance === null ? "—" : Math.abs(distance) >= 1000 ? "très loin" : `à ${num(Math.abs(distance), 1)}${NBSP}%`;

export const Tile: React.FC<{ title: string; signal: Signal; gauge: React.ReactNode; children: React.ReactNode }> = ({ title, signal, gauge, children }) =>
  <section className="mk-tile" aria-label={title} data-tone={signal.tone === "amber" || signal.tone === "red" ? signal.tone : undefined}><h4>{title}</h4><SignalBadge signal={signal} />{gauge}<p>{children}</p></section>;
/** L’analyse et les explications, fermées tant qu’on ne les demande pas. */
export const Drawer: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => <details className="mk-tools mk-drawer"><summary>{title}</summary><div>{children}</div></details>;
