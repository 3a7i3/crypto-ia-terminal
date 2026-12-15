// SYS-04 (2026-12-15) — modèle de santé commun à Accueil et Système.
// Présentation seule : le frontend reclasse des faits publiés par l'API GET ; il ne recalcule ni
// PnL, ni verdict, ni ne lit de journal. Règles : livrables SYS-03 v3 (04_REGLES.md), corrections
// SYS04-A01 (inventaire attendu), A02 (compteurs uniques), A03 (expiration dynamique), A04 (aucune
// affirmation au-delà du contrat).
import { useEffect, useState } from "react";
import { useChainHealth, type ChainHealth, type ChainLink } from "./chainHealth";
import { monotonicNow, usePassiveSnapshot, type PassiveSnapshotState } from "./usePassiveSnapshot";

export type CompState =
  | "OK" | "WAITING" | "LATE" | "DEGRADED" | "FAILED" | "STALE" | "UNAVAILABLE" | "STOPPED" | "INVALID"
  | "DISABLED" | "UNKNOWN" | "UNCOVERED" | "EXPIRED" | "UNRATED";
export type Tone = "ok" | "wait" | "warn" | "bad" | "muted";
export const STATES: Record<CompState, { label: string; icon: string; tone: Tone }> = {
  OK: { label: "Vérifié", icon: "✓", tone: "ok" },
  WAITING: { label: "En attente", icon: "◷", tone: "wait" },
  LATE: { label: "En retard", icon: "!", tone: "warn" },
  DEGRADED: { label: "Dégradé", icon: "▲", tone: "warn" },
  FAILED: { label: "En échec", icon: "✕", tone: "bad" },
  STALE: { label: "Publication périmée", icon: "!", tone: "bad" },
  UNAVAILABLE: { label: "Indisponible", icon: "✕", tone: "bad" },
  STOPPED: { label: "Arrêté", icon: "■", tone: "bad" },
  INVALID: { label: "Donnée invalide", icon: "⊘", tone: "bad" },
  DISABLED: { label: "Désactivé", icon: "Ⅱ", tone: "warn" },
  UNKNOWN: { label: "Inconnu", icon: "?", tone: "muted" },
  UNCOVERED: { label: "Non couvert", icon: "·", tone: "muted" },
  EXPIRED: { label: "Non garanti", icon: "?", tone: "muted" },
  UNRATED: { label: "Non évalué", icon: "–", tone: "muted" },
};
export const FAULT = new Set<CompState>(["FAILED", "STALE", "UNAVAILABLE", "STOPPED", "INVALID", "DISABLED"]);
export const WEAK = new Set<CompState>(["LATE", "DEGRADED"]);
export const BLIND = new Set<CompState>(["UNKNOWN", "UNCOVERED"]);
export const GOOD = new Set<CompState>(["OK", "WAITING"]);
/** Au-delà, sans lecture valide, l'état actuel de la machine n'est plus connu (temps monotone du téléphone). */
export const SUPERVISION_LIMIT_S = 130;

export type Criticality = "critique" | "importante" | "optionnelle" | "indéterminée";
export type Dimension = "op" | "sci";
export type Family = "meo" | "pap" | "api" | "tim";
export interface Expected { id: string; fam: Family; name: string; crit: Criticality; dims: Dimension[]; depends?: string }

/**
 * SYS04-A01 : inventaire ATTENDU, déclaré ici, indépendant de ce que la réponse contient. Un composant
 * absent de la réponse reste visible comme « Non couvert » au lieu de disparaître.
 * « Inventaire du stockage » (tim.storage) n'y figure plus : sa lecture coûtait 9 GET/min pour une
 * mesure optionnelle ; elle reste consultable dans le placard à outils.
 */
export const EXPECTED: readonly Expected[] = [
  { id: "meo.btc", fam: "meo", name: "MEO BTC · tranches scellées", crit: "importante", dims: ["op", "sci"] },
  { id: "meo.live", fam: "meo", name: "MEO BTC · ruban en direct", crit: "optionnelle", dims: ["op"] },
  { id: "meo.overview", fam: "meo", name: "Vue multi-exchange Kraken × MEXC", crit: "importante", dims: ["op"] },
  { id: "meo.states", fam: "meo", name: "États de marché scellés (5 min)", crit: "critique", dims: ["op", "sci"] },
  { id: "meo.depth", fam: "meo", name: "Carnets perpétuels", crit: "importante", dims: ["op"] },
  { id: "meo.ind", fam: "meo", name: "Indicateurs de marché", crit: "optionnelle", dims: ["op"] },
  { id: "pilote.tick", fam: "pap", name: "Pilote · tick horaire", crit: "critique", dims: ["op"] },
  { id: "pilote.state", fam: "pap", name: "Pilote · état PAPER publié", crit: "critique", dims: ["op"], depends: "pilote.tick" },
  { id: "mdl.archive", fam: "pap", name: "Archive des états MEO", crit: "critique", dims: ["sci"] },
  { id: "mdl.factory", fam: "pap", name: "Fabrique de stratégies", crit: "importante", dims: ["sci"] },
  { id: "api.operator", fam: "api", name: "API opérateur (lecture)", crit: "critique", dims: ["op"] },
  { id: "api.hosts", fam: "api", name: "Mesure de capacité des VM", crit: "importante", dims: ["op"] },
  { id: "tim.scanner", fam: "tim", name: "Univers scanner", crit: "optionnelle", dims: ["op"] },
  { id: "or.live", fam: "tim", name: "OR Live · 3 services", crit: "indéterminée", dims: [] },
];

/** Validité propre à une mesure horodatée : âge serveur à la réception, seuils inclusifs. */
export interface Timing { age0: number; ok: number; late: number }
export interface Observation {
  id: string;
  s?: string;              // état fixe (ignoré si `t` est fourni)
  t?: Timing;              // état recalculé à chaque instant (A03)
  since?: number;          // secondes depuis la réception de CETTE mesure (défaut : `elapsed`)
  why?: string;            // phrase courte
  facts?: [string, string][];
}
export interface Component extends Expected { s: CompState; why: string; facts: [string, string][]; t?: Timing; since?: number }
export type Synthesis = "NORMAL" | "DEGRADED" | "FAILURE" | "INCOMPLETE" | "LOST";
export type DimState = "NORMAL" | "DEGRADED" | "FAILURE" | "INCOMPLETE" | "UNKNOWN";
export interface Counts { expected: number; verified: number; anomalies: number; roots: number; uncovered: number; unrated: number; unexpected: number }
export interface HealthResult {
  state: Synthesis; lost: boolean; comps: Component[]; counts: Counts;
  head: Component | null; headKind: "anomaly" | "uncovered" | null; operational: DimState; scientific: DimState;
}

export const EXPIRED_WHY = "observation expirée · relecture attendue";

/** A03 : à la réception, l'âge serveur prouve un retard ; ensuite, sans relecture, l'assurance expire (Inconnu). */
export function timed(t: Timing, elapsed: number): CompState {
  if (t.age0 > t.late) return "STALE";
  if (t.age0 > t.ok) return "LATE";
  return t.age0 + Math.max(0, elapsed) <= t.ok ? "OK" : "UNKNOWN";
}

const isState = (s: unknown): s is CompState => typeof s === "string" && Object.hasOwn(STATES, s);
const isAnomaly = (c: Component) => !GOOD.has(c.s) && !BLIND.has(c.s);

/**
 * Synthèse unique (Accueil et Système). `observed` : observations ; `sinceValid` : secondes écoulées
 * depuis la dernière lecture valide de l'API (Infinity si aucune) ; `elapsed` : secondes depuis la
 * réception des observations horodatées.
 */
export function synthesize(observed: readonly (Observation | null | undefined)[], sinceValid: number, elapsed = 0): HealthResult {
  const list = observed ?? [];
  const comps: Component[] = EXPECTED.map(e => {
    const hits = list.filter((o): o is Observation => !!o && o.id === e.id);
    if (e.crit === "indéterminée") {
      const o = hits[0];
      return { ...e, s: "UNRATED", why: o?.why ?? "hors synthèse", facts: o?.facts ?? [] };
    }
    if (hits.length === 0) return { ...e, s: "UNCOVERED", why: "absent de la réponse", facts: [] };
    if (hits.length > 1) return { ...e, s: "INVALID", why: "identifiant dupliqué", facts: [] };
    const o = hits[0];
    if (o.t) {
      const since = o.since ?? elapsed;
      const s = timed(o.t, since);
      return { ...e, s, t: o.t, since, why: s === "UNKNOWN" ? EXPIRED_WHY : o.why ?? "", facts: o.facts ?? [] };
    }
    return isState(o.s) && o.s !== "UNRATED" && o.s !== "EXPIRED"
      ? { ...e, s: o.s, why: o.why ?? "", facts: o.facts ?? [] }
      : { ...e, s: "UNKNOWN", why: "état non reconnu", facts: o.facts ?? [] };
  });
  const unexpected = list.filter(o => !o || !EXPECTED.some(e => e.id === o.id)).length;
  const rated = comps.filter(c => c.crit !== "indéterminée");
  const find = (id: string) => comps.find(c => c.id === id);
  const counts: Counts = {
    expected: rated.length,
    verified: rated.filter(c => GOOD.has(c.s)).length,
    anomalies: rated.filter(isAnomaly).length,
    roots: rated.filter(c => isAnomaly(c) && !(c.depends && isAnomaly(find(c.depends)!))).length,
    uncovered: rated.filter(c => BLIND.has(c.s)).length,
    unrated: comps.length - rated.length,
    unexpected,
  };
  const dim = (d: Dimension): DimState => {
    const xs = rated.filter(c => c.dims.includes(d)), cr = xs.filter(c => c.crit === "critique");
    if (cr.some(c => FAULT.has(c.s))) return "FAILURE";
    if (cr.some(c => WEAK.has(c.s))) return "DEGRADED";
    if (cr.some(c => BLIND.has(c.s)) || !xs.some(c => GOOD.has(c.s))) return "INCOMPLETE";
    if (xs.some(isAnomaly)) return "DEGRADED";
    return "NORMAL";
  };
  const crit = rated.filter(c => c.crit === "critique");
  const lost = !(sinceValid + Math.max(0, elapsed) <= SUPERVISION_LIMIT_S);
  let state: Synthesis;
  if (lost) state = "LOST";
  else if (crit.some(c => FAULT.has(c.s))) state = "FAILURE";
  else if (crit.some(c => WEAK.has(c.s))) state = "DEGRADED";
  else if (crit.some(c => BLIND.has(c.s)) || counts.verified === 0) state = "INCOMPLETE"; // A01 : jamais Normal sans preuve
  else if (rated.some(isAnomaly)) state = "DEGRADED";
  else state = "NORMAL";
  const rank: Record<Criticality, number> = { critique: 3, importante: 2, optionnelle: 1, "indéterminée": 0 };
  const sev = (c: Component) => FAULT.has(c.s) ? 3 : WEAK.has(c.s) ? 2 : 1;
  const anomalies = rated.filter(isAnomaly).sort((a, b) => rank[b.crit] - rank[a.crit] || sev(b) - sev(a));
  const blindCrit = crit.filter(c => BLIND.has(c.s));
  const head = anomalies.find(c => c.crit === "critique") ?? blindCrit[0] ?? anomalies[0] ?? null;
  return {
    state, lost, comps, counts, head,
    headKind: head ? (BLIND.has(head.s) ? "uncovered" : "anomaly") : null,
    operational: lost ? "UNKNOWN" : dim("op"), scientific: lost ? "UNKNOWN" : dim("sci"),
  };
}

// ---------------------------------------------------------------------------------------------------
// Correspondance avec l'API actuelle (cat.operator.chain-health/1), sans changement de contrat.
// ---------------------------------------------------------------------------------------------------

/** Seuils v1 du lecteur serveur (chain_health_reader.py), inclusifs, en secondes. */
export const V1_THRESHOLDS: Record<string, { id: string; ok: number; late: number; validity: string }> = {
  meo_btc: { id: "meo.btc", ok: 1200, late: 3600, validity: "≤ 20 min · en retard ≤ 60 min · au-delà publication périmée" },
  meo_live: { id: "meo.live", ok: 10, late: 10, validity: "Propre à la source : 10 s" },
  meo_overview: { id: "meo.overview", ok: 90, late: 600, validity: "≤ 90 s · en retard ≤ 10 min" },
  meo_states: { id: "meo.states", ok: 600, late: 1800, validity: "≤ 10 min · en retard ≤ 30 min" },
  pilote_tick: { id: "pilote.tick", ok: 4500, late: 8100, validity: "≤ 75 min · en retard ≤ 135 min" },
  pilote_state: { id: "pilote.state", ok: 4500, late: 8100, validity: "≤ 75 min · en retard ≤ 135 min" },
};
/** Tolérance d'horloge pour un horodatage postérieur au relevé (même règle que /hosts). */
export const FUTURE_TOLERANCE_S = 60;
export const V1_LIMIT = "API actuelle : chain-health/1 et indicateurs seulement ; ni état des unités ni redémarrages (SYS-06)";

const isoSeconds = (iso: string | null): number | null => {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms / 1000 : null;
};

/** Classement d'un maillon DOWN d'après son détail publié (le contrat v1 ne distingue pas les causes). */
export function downState(link: ChainLink): { s: CompState; why: string } {
  const d = link.detail;
  if (/dernier passage en échec/i.test(d)) return { s: "FAILED", why: `Échec du dernier passage · ${d.replace(/^dernier passage en échec\s*/i, "")}`.trim() };
  if (/illisible|schéma|schema|INVALID|MALFORMED|TOO_LARGE|OVERSIZE/i.test(d)) return { s: "INVALID", why: d };
  if (/aucune publication|aucun état|_MISSING|absent|UNAVAILABLE/i.test(d)) return { s: "UNAVAILABLE", why: d };
  if (/STALE/i.test(d) || link.age_s !== null) return { s: "STALE", why: d };
  return { s: "UNAVAILABLE", why: d };
}

export function chainObservations(chain: ChainHealth): Observation[] {
  const at = isoSeconds(chain.observed_at) ?? 0;
  const out: Observation[] = [];
  for (const link of chain.links) {
    const facts: [string, string][] = [["Source", `chain-health · ${link.key}`], ["Détail publié", link.detail || "—"]];
    if (link.key === "disks") {
      const s: CompState = link.status === "OK" ? "OK" : link.status === "LATE" ? "DEGRADED" : link.status === "DOWN" ? "UNAVAILABLE" : "UNKNOWN";
      out.push({ id: "api.hosts", s, why: link.detail, facts });
      continue;
    }
    const rule = V1_THRESHOLDS[link.key];
    if (!rule) continue; // maillon inconnu : compté comme inattendu par sa seule absence de l'inventaire
    facts.unshift(["Validité", rule.validity]);
    const live = link.key === "meo_live";
    if (live) facts.push(["Limite", "Le contrat v1 n'expose pas la nature de la preuve : un ruban SYNTHETIC n'est pas distinguable (SYS-05)"]);
    const obsAt = isoSeconds(link.observed_at);
    if (obsAt !== null && obsAt > at + FUTURE_TOLERANCE_S) {
      out.push({ id: rule.id, s: "INVALID", why: "horodatage postérieur au relevé (horloge ou donnée fausse)", facts });
      continue;
    }
    if (link.status === "OK" && link.age_s !== null) {
      out.push({ id: rule.id, t: { age0: link.age_s, ok: rule.ok, late: rule.late }, why: link.detail + (live ? " · nature LIVE non vérifiable (contrat v1)" : ""), facts });
    } else if (link.status === "OK") {
      out.push({ id: rule.id, s: "UNKNOWN", why: "âge non publié", facts });
    } else if (link.status === "LATE") {
      out.push({ id: rule.id, s: live ? "DEGRADED" : "LATE", why: link.detail, facts });
    } else if (link.status === "DOWN") {
      out.push({ id: rule.id, ...downState(link), facts });
    } else {
      out.push({ id: rule.id, s: "UNKNOWN", why: link.detail || "non configuré", facts });
    }
  }
  return out;
}

// --- Indicateurs : la synthèse demande la vue BTC 1 h, toutes les 2 minutes. -------------------------
export const INDICATORS_ENDPOINT = "/api/operator/v1/meo/indicators?asset=BTC&timeframe=1h&group=all";
export interface IndicatorsHead { schema: "meo-indicators-view/1"; as_of: string }
export const validateIndicatorsHead = (x: unknown): x is IndicatorsHead =>
  typeof x === "object" && x !== null && !Array.isArray(x) &&
  (x as Record<string, unknown>).schema === "meo-indicators-view/1" && typeof (x as Record<string, unknown>).as_of === "string";
const indicatorErrors: readonly string[] = ["INDICATORS_MISSING", "INDICATORS_INVALID", "INDICATORS_INVALID_SCHEMA", "INDICATORS_OVERSIZE", "INDICATORS_BAD_REQUEST"];
export const INDICATORS_VALIDITY = { ok: 180, late: 180 };

const PILOTE_DEPENDENCY: [string, string] = ["Dépendance Pilote", "Aucune trouvée dans le code du tick (main@823c6a0) · non vérifiée en ligne"];

/**
 * L'âge des indicateurs est mesuré contre l'horloge du serveur (observed_at de chain-health), jamais
 * contre l'heure du téléphone. Sans relevé de chaîne, il reste inconnu.
 */
export function indicatorsObservation(ind: PassiveSnapshotState<IndicatorsHead>, chain: PassiveSnapshotState<ChainHealth>): Observation {
  const facts: [string, string][] = [["Sortie", "GET /meo/indicators (BTC · 1 h)"], ["Planification", "Non mesurable avec l'API actuelle (SYS-06)"], PILOTE_DEPENDENCY];
  if (ind.status === "loading") return { id: "meo.ind", s: "UNKNOWN", why: "lecture en cours", facts };
  if (ind.status === "error") {
    if (ind.code === "INDICATORS_MISSING") return { id: "meo.ind", s: "UNAVAILABLE", why: "Aucune publication (INDICATORS_MISSING)", facts };
    if (ind.kind === "SOURCE" || ind.kind === "CONTRACT") return { id: "meo.ind", s: "INVALID", why: `Publication refusée (${ind.code})`, facts };
    return { id: "meo.ind", s: "UNKNOWN", why: `Lecture impossible (${ind.code})`, facts };
  }
  const asOf = isoSeconds(ind.snapshot.as_of);
  if (asOf === null) return { id: "meo.ind", s: "INVALID", why: "date de publication illisible", facts };
  if (chain.status !== "success" || chain.receivedAt === undefined || ind.receivedAt === undefined)
    return { id: "meo.ind", s: "UNKNOWN", why: "âge non mesurable sans relevé de la chaîne", facts };
  const serverAtReceipt = (isoSeconds(chain.snapshot.observed_at) ?? 0) + (ind.receivedAt - chain.receivedAt) / 1000;
  const age0 = serverAtReceipt - asOf;
  if (age0 < -FUTURE_TOLERANCE_S) return { id: "meo.ind", s: "INVALID", why: "horodatage postérieur au relevé", facts };
  return { id: "meo.ind", t: { age0: Math.max(0, age0), ...INDICATORS_VALIDITY }, why: "publication servie",
    facts: [["Validité", "≤ 3 min (publication chaque minute)"], ...facts] };
}

/** Composants que l'API actuelle ne publie pas : visibles, jamais présumés sains. */
export const V1_UNCOVERED: Observation[] = [
  { id: "meo.depth", s: "UNCOVERED", why: "hors chain-health v1 · règle du contrat perp-depth non recopiée", facts: [["Couverture", "Accueil › Couverture du marché"], ["Cible", "system-health/2 (SYS-06)"]] },
  { id: "mdl.archive", s: "UNCOVERED", why: "aucune publication de santé (SYS-06)", facts: [["Criticité", "Entrée --meo-states du tick : intégrité scientifique"], ["Cible", "relevé passif des unités (SYS-06)"]] },
  { id: "mdl.factory", s: "UNCOVERED", why: "aucune publication de santé (SYS-06)", facts: [["Limite", "Journal privé non lisible par l'écran (et ne doit pas l'être)"]] },
  { id: "tim.scanner", s: "UNCOVERED", why: "aucune publication de santé (SYS-06)", facts: [] },
  { id: "or.live", why: "inventorié, hors synthèse (D4) · criticité à déterminer", facts: [["Classement", "Hors synthèse (D4)"]] },
];

/** Supervision : l'API a-t-elle répondu valablement, et quand. */
export function apiObservation(chain: PassiveSnapshotState<ChainHealth>): Observation {
  const facts: [string, string][] = [["Validité", `Supervision perdue au-delà de ${SUPERVISION_LIMIT_S} s sans lecture valide`], ["Mesure", "Temps monotone du téléphone"]];
  if (chain.status === "success") return { id: "api.operator", s: "OK", why: "Dernière réponse valide de l'API", facts };
  if (chain.status === "loading") return { id: "api.operator", s: "UNKNOWN", why: "lecture en cours", facts };
  const why = chain.kind === "TIMEOUT" ? "Aucune réponse en 10 s"
    : chain.kind === "TRANSPORT" ? "API injoignable (réseau)"
    : chain.kind === "CONTRACT" ? `Réponse non conforme au contrat (${chain.code})`
    : `Erreur du serveur${chain.httpStatus ? ` HTTP ${chain.httpStatus}` : ""} (${chain.code})`;
  return { id: "api.operator", s: chain.kind === "CONTRACT" ? "INVALID" : "UNAVAILABLE", why, facts };
}

export interface SystemHealth {
  ready: boolean;
  result: HealthResult;
  /** secondes depuis la dernière lecture valide de la chaîne (Infinity si aucune) */
  sinceValid: number;
  chain: PassiveSnapshotState<ChainHealth>;
}

/** Assemble la synthèse à l'instant `now` (monotone, ms). Pure : testable sans React. */
export function buildSystemHealth(chain: PassiveSnapshotState<ChainHealth>, ind: PassiveSnapshotState<IndicatorsHead>, now: number): SystemHealth {
  const lastValid = chain.status === "success" ? chain.receivedAt ?? now : chain.status === "error" ? chain.lastValidAt ?? null : null;
  const sinceValid = lastValid === null ? Infinity : Math.max(0, (now - lastValid) / 1000);
  const observed: Observation[] = [apiObservation(chain), ...V1_UNCOVERED, indicatorsObservation(ind, chain)];
  let elapsed = 0;
  if (chain.status === "success") {
    observed.push(...chainObservations(chain.snapshot));
    elapsed = sinceValid;
  }
  // Les indicateurs expirent depuis leur propre réception, pas depuis celle de la chaîne.
  const indObs = observed.find(o => o.id === "meo.ind");
  if (indObs?.t && ind.status === "success" && ind.receivedAt !== undefined) indObs.since = Math.max(0, (now - ind.receivedAt) / 1000);
  // La perte de supervision se juge sur la seule lecture de l'API ; l'expiration des autres mesures sur `elapsed`.
  const result = synthesize(observed, sinceValid - elapsed, elapsed);
  return { ready: chain.status !== "loading", result, sinceValid, chain };
}

/** Horloge monotone rafraîchie chaque seconde (A03 : l'âge affiché et l'expiration avancent seuls). */
export function useMonotonicNow(stepMs = 1000): number {
  const [now, setNow] = useState(monotonicNow);
  useEffect(() => {
    const id = setInterval(() => setNow(monotonicNow()), stepMs);
    const wake = () => setNow(monotonicNow());
    if (typeof document !== "undefined") document.addEventListener("visibilitychange", wake);
    return () => { clearInterval(id); if (typeof document !== "undefined") document.removeEventListener("visibilitychange", wake); };
  }, [stepMs]);
  return now;
}

export const useIndicatorsHead = () => usePassiveSnapshot(INDICATORS_ENDPOINT, validateIndicatorsHead, indicatorErrors, "INDICATORS", 120_000);

/** Point d'entrée unique d'Accueil et de Système : mêmes lectures, même synthèse. */
export function useSystemHealth(): SystemHealth {
  const chain = useChainHealth();
  const ind = useIndicatorsHead();
  const now = useMonotonicNow();
  return buildSystemHealth(chain, ind, now);
}

// --- Libellés partagés (A02 : compteurs, ancres, familles, incidents et Accueil lisent la même chose). ---
export const GLOBAL: Record<Synthesis, { chip: string; icon: string; label: string }> = {
  NORMAL: { chip: "OK", icon: "✓", label: "Normal" },
  DEGRADED: { chip: "DEGRADED", icon: "▲", label: "Dégradé" },
  FAILURE: { chip: "DOWN", icon: "✕", label: "Défaillance" },
  INCOMPLETE: { chip: "UNKNOWN", icon: "?", label: "Incomplet" },
  LOST: { chip: "LOST", icon: "⚠", label: "Supervision perdue" },
};
export const DIMTXT: Record<DimState, string> = { NORMAL: "Normal", DEGRADED: "Dégradé", FAILURE: "Défaillance", INCOMPLETE: "Incomplète", UNKNOWN: "Inconnu" };
export const plural = (k: number, one: string, many: string) => `${k} ${k > 1 ? many : one}`;
export const LABEL = {
  anomalies: (c: Counts) => plural(c.anomalies, "anomalie", "anomalies"),
  uncovered: (c: Counts) => plural(c.uncovered, "contrôle impossible", "contrôles impossibles"),
  unrated: (c: Counts) => plural(c.unrated, "non évalué", "non évalués"),
};
export const fmtAge = (s: number): string => !Number.isFinite(s) ? "inconnue"
  : s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
/** Résumé une ligne, identique sur Accueil et dans les compteurs de Système. */
export function summaryLine(r: HealthResult): string {
  if (r.lost) return "état actuel inconnu";
  const c = r.counts;
  return [c.anomalies ? LABEL.anomalies(c) : "", c.uncovered ? LABEL.uncovered(c) : ""].filter(Boolean).join(" · ") || `${c.verified} contrôles vérifiés`;
}
