import React from "react";
import type { Signal } from "./contract";
import { NBSP, num } from "./ui";

type Tone = "up" | "down" | "green" | "amber" | "red" | "flat";
const MARK: Record<Tone, string> = { up: "▲", down: "▼", green: "●", amber: "!", red: "!", flat: "" };
/** Un mot et une couleur. Le signe évite de dépendre de la seule couleur. */
export const Badge: React.FC<{ tone: Tone; children: React.ReactNode }> = ({ tone, children }) => <span className="mk-badge" data-tone={tone}>{MARK[tone] && <i aria-hidden="true">{MARK[tone]}</i>}{children}</span>;

const CAMP = { long: "Biais Long", short: "Biais Short", split: "Partagé", none: "Aucune position" };
const WORD: Partial<Record<Signal["key"], Partial<Record<Signal["state"], string>>>> = {
  bias: CAMP, winners: { long: "Gagnantes : Long", short: "Gagnantes : Short", split: "Gagnantes : partagées", none: "Aucune gagnante", unknown: "Gagnantes : pas encore lues" },
  flow: { buy: "Achètent", sell: "Vendent", split: "Achats et ventes proches", none: "Aucun mouvement", unknown: "Mouvements : pas encore lus" },
  exposure: { ok: "Liquidations : calme", watch: "Liquidations à surveiller", danger: "Liquidations : risque fort" },
};
export const SignalBadge: React.FC<{ signal: Signal; children?: React.ReactNode }> = ({ signal: { key, state, tone }, children }) => { const word = WORD[key]?.[state];
  return word ? <Badge tone={tone ?? (state === "long" || state === "buy" ? "up" : state === "short" || state === "sell" ? "down" : "flat")}>{word}{children}</Badge> : null; };
export const signalOf = (rows: Signal[], key: Signal["key"]) => rows.find(row => row.key === key);

/** Pleine à la liquidation. */
export const RiskGauge: React.FC<{ pct: number | null; tone: Signal["tone"] | undefined; label: string }> = ({ pct, tone, label }) => <span className="mk-gauge" role="img" aria-label={label}>{pct !== null && <i data-tone={tone ?? undefined} style={{ width: `${Math.max(3, Math.min(100, pct))}%` }} />}</span>;
/** Échelle de la jauge d’une distance : vide à 20 % ou plus, pleine à 0. */
export const closeness = (distance: number | null) => distance === null ? null : Math.max(0, 100 - 5 * Math.abs(distance));
export const away = (distance: number | null) => distance === null ? "aucune" : Math.abs(distance) >= 1000 ? "très loin" : `à ${num(Math.abs(distance), 1)}${NBSP}%`;
