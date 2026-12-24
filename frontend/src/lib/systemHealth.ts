// SYS-04 (2026-12-15) — modèle de santé commun à Accueil et Système.
// Présentation seule : le frontend reclasse des faits publiés par l'API GET ; il ne recalcule ni
// PnL, ni verdict, ni ne lit de journal. Règles : livrables SYS-03 v3 (04_REGLES.md), corrections
// SYS04-A01 (inventaire attendu), A02 (compteurs uniques), A03 (expiration dynamique), A04 (aucune
// affirmation au-delà du contrat).
import { reason as bookReason, type Book } from "../views/useDepth";
import { useHostCapacities, type HostCapacities } from "./hostCapacity";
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
  { id: "meo.live", fam: "meo", name: "MEO BTC · ruban", crit: "optionnelle", dims: ["op"] },
  { id: "meo.overview", fam: "meo", name: "Vue multi-exchange Kraken × MEXC", crit: "importante", dims: ["op"] },
  { id: "meo.states", fam: "meo", name: "Index des états de marché (5 min)", crit: "critique", dims: ["op", "sci"] },
  { id: "meo.depth", fam: "meo", name: "Carnets perpétuels", crit: "importante", dims: ["op"] },
  { id: "meo.ind", fam: "meo", name: "Indicateurs de marché", crit: "optionnelle", dims: ["op"] },
  { id: "pilote.tick", fam: "pap", name: "Pilote · tick horaire", crit: "critique", dims: ["op"] },
  { id: "pilote.state", fam: "pap", name: "Pilote · état PAPER publié", crit: "critique", dims: ["op"], depends: "pilote.tick" },
  { id: "mdl.archive", fam: "pap", name: "Archive des états MEO", crit: "critique", dims: ["sci"] },
  { id: "mdl.factory", fam: "pap", name: "Fabrique de stratégies", crit: "importante", dims: ["sci"] },
  { id: "api.operator", fam: "api", name: "API opérateur (lecture)", crit: "critique", dims: ["op"] },
  { id: "api.disks", fam: "api", name: "Alertes disque au relevé", crit: "importante", dims: ["op"] },
  { id: "api.hosts", fam: "api", name: "Capacité des VM déclarées", crit: "importante", dims: ["op"] },
  { id: "tim.scanner", fam: "tim", name: "Univers scanner", crit: "optionnelle", dims: ["op"] },
  { id: "or.live", fam: "tim", name: "OR Live · 3 services", crit: "indéterminée", dims: [] },
];

/** Validité propre à une mesure horodatée : âge serveur à la réception, seuils inclusifs. */
export interface Timing { age0: number; ok: number; late: number }
export interface Observation {
  id: string;
  s?: string;              // état fixe (ignoré si `t` est fourni)
  t?: Timing;              // état recalculé à chaque instant (A03)
  unverified?: boolean;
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
  if (![t.age0, t.ok, t.late].every(v => Number.isFinite(v) && v >= 0) || t.ok > t.late) return "INVALID";
  if (t.age0 > t.late) return "STALE";
  if (t.age0 > t.ok) return t.age0 + Math.max(0, elapsed) > t.late ? "UNKNOWN" : "LATE";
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
      const temporal = timed(o.t, since);
      // La v1 ne distingue pas SYNTHETIC et LIVE, même pour un ruban récent.
      const s = temporal === "OK" && o.unverified ? "UNKNOWN" : temporal;
      return { ...e, s, t: o.t, since, why: temporal === "UNKNOWN" ? EXPIRED_WHY : o.why ?? "", facts: o.facts ?? [] };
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
export const V1_LIMIT = "API actuelle : chain-health/1, indicateurs, carnets et scanner ; ni état des unités ni redémarrages (SYS-06)";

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
      out.push({ id: "api.disks", s, why: link.detail, facts });
      continue;
    }
    const rule = V1_THRESHOLDS[link.key];
    if (!rule) continue; // maillon inconnu : compté comme inattendu par sa seule absence de l'inventaire
    facts.unshift(["Validité", rule.validity]);
    const live = link.key === "meo_live";
    if (live) facts.push(["Limite", "Le contrat v1 n'expose pas la nature de la preuve : un ruban SYNTHETIC n'est pas distinguable (SYS-05)"]);
    const obsAt = isoSeconds(link.observed_at);
    if (link.status === "OK" || (link.status === "LATE" && !live)) {
      if (obsAt === null || !at || link.age_s === null) {
        out.push({ id: rule.id, s: "UNKNOWN", why: "date ou âge non publié", facts });
        continue;
      }
      const age = at - obsAt;
      // Une borne de tranche future ne date pas la disponibilité de son contenu.
      if (age < 0 && link.key === "meo_states") {
        out.push({ id: rule.id, s: "UNKNOWN", why: "fin de tranche future · publication non datée", facts });
        continue;
      }
      // La v1 tronque les secondes. Refuser les écarts au-delà de cet arrondi.
      if (age < 0 || Math.abs(age - link.age_s) > 1) {
        out.push({ id: rule.id, s: "INVALID", why: age < 0 ? "date postérieure au relevé" : "âge et date incompatibles", facts });
        continue;
      }
      const age0 = Math.max(age, link.age_s);
      if (link.status === "LATE" && age0 <= rule.ok) {
        out.push({ id: rule.id, s: "INVALID", why: "retard incompatible avec l’âge publié", facts });
        continue;
      }
      out.push({ id: rule.id, t: { age0, ok: rule.ok, late: rule.late }, unverified: live,
        why: link.detail + (live ? " · nature LIVE non vérifiable (contrat v1)" : ""), facts });
    } else if (link.status === "LATE") {
      out.push({ id: rule.id, s: "DEGRADED", why: link.detail, facts });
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
  if (age0 < 0) return { id: "meo.ind", s: "UNKNOWN", why: "horodatage postérieur au relevé", facts };
  return { id: "meo.ind", t: { age0: Math.max(0, age0), ...INDICATORS_VALIDITY }, why: "publication servie",
    facts: [["Validité", "≤ 3 min (publication chaque minute)"], ...facts] };
}

/** Composants que l'API actuelle ne publie pas : visibles, jamais présumés sains. */
export const V1_UNCOVERED: Observation[] = [
  { id: "mdl.archive", s: "UNCOVERED", why: "aucune publication de santé (SYS-06)", facts: [["Criticité", "Entrée --meo-states du tick : intégrité scientifique"], ["Cible", "relevé passif des unités (SYS-06)"]] },
  { id: "mdl.factory", s: "UNCOVERED", why: "aucune publication de santé (SYS-06)", facts: [["Limite", "Journal privé non lisible par l'écran (et ne doit pas l'être)"]] },
  { id: "or.live", why: "inventorié, hors synthèse (D4) · criticité à déterminer", facts: [["Classement", "Hors synthèse (D4)"]] },
];

// --- Carnets perpétuels : publication perp-depth/3, lue toutes les 2 min (en-tête seulement). ---------
// Aucune règle n'est recopiée : chaque carnet publie sa propre fraîcheur (freshness, remaining_ms).
export const DEPTH_ENDPOINT = "/api/operator/v1/meo/perp-depth?contract=3";
export interface DepthHead { schema: "perp-depth/3"; published_ms: number; served_ms: number; assets: Record<string, Record<string, { freshness?: unknown; remaining_ms?: unknown }>> }
export const validateDepthHead = (x: unknown): x is DepthHead => {
  if (typeof x !== "object" || x === null || Array.isArray(x)) return false;
  const d = x as Record<string, unknown>;
  return d.schema === "perp-depth/3" && Number.isSafeInteger(d.published_ms) && Number.isSafeInteger(d.served_ms) &&
    (d.published_ms as number) > 0 && (d.published_ms as number) <= (d.served_ms as number) &&
    typeof d.assets === "object" && d.assets !== null && !Array.isArray(d.assets) &&
    Object.values(d.assets).every(g => typeof g === "object" && g !== null && !Array.isArray(g));
};
const depthErrors: readonly string[] = ["DEPTH_UNAVAILABLE"];
export function depthObservation(st: PassiveSnapshotState<DepthHead>): Observation {
  const facts: [string, string][] = [["Source", "GET /meo/perp-depth?contract=3"], ["Validité", "Propre à chaque carnet (fraîcheur publiée par la source, non recopiée)"]];
  if (st.status === "loading") return { id: "meo.depth", s: "UNKNOWN", why: "lecture en cours", facts };
  if (st.status === "error") {
    if (st.kind === "CONTRACT") return { id: "meo.depth", s: "UNCOVERED", why: "contrat perp-depth/3 non servi par l'API déployée", facts };
    // 503 DEPTH_UNAVAILABLE : absente, illisible, future ou périmée selon le lecteur strict (cause non relayée ici).
    if (st.kind === "SOURCE" || st.kind === "HTTP") return { id: "meo.depth", s: "UNAVAILABLE", why: `Aucune publication fraîche (${st.code})`, facts };
    return { id: "meo.depth", s: "UNKNOWN", why: `Lecture impossible (${st.code})`, facts };
  }
  const rows = Object.values(st.snapshot.assets).flatMap(g => Object.values(g));
  if (rows.some(r => r?.freshness === "FRESH" && (bookReason(r as Book, 0) !== "" || (r as Book).received_ms > st.snapshot.served_ms)))
    return { id: "meo.depth", s: "INVALID", why: "carnet déclaré frais sans preuve valide", facts };
  const fresh = rows.filter(r => r && r.freshness === "FRESH" && typeof r.remaining_ms === "number" && r.remaining_ms > 0);
  const why = `${fresh.length}/${rows.length} carnets frais au relevé`;
  facts.push(["Au relevé", why], ["Publication", `${Math.round((st.snapshot.served_ms - st.snapshot.published_ms) / 1000)} s avant le service`]);
  if (!rows.length || !fresh.length) return { id: "meo.depth", s: "DEGRADED", why: rows.length ? "aucun carnet frais au relevé" : "publication vide", facts };
  const remaining = Math.max(...fresh.map(r => r.remaining_ms as number)) / 1000;
  return { id: "meo.depth", t: { age0: 0, ok: remaining, late: remaining }, why: fresh.length < rows.length ? why + " · couverture partielle" : why, facts };
}

// --- Univers scanner : le producteur publie sa propre borne de fraîcheur (freshness_max_age_ms). ------
export const SCANNER_ENDPOINT = "/api/operator/v1/scanner-universe";
export interface ScannerHead { product: "ScannerCommonUniverse"; status: string; computed_ms: number; served_ms?: number; freshness_max_age_ms: number;
  sources: { market: string; collected_ms: number | null; current: boolean }[] }
export const validateScannerHead = (x: unknown): x is ScannerHead => {
  if (typeof x !== "object" || x === null || Array.isArray(x)) return false;
  const d = x as Record<string, unknown>;
  return d.product === "ScannerCommonUniverse" && typeof d.status === "string" && Number.isSafeInteger(d.computed_ms) &&
    Number.isSafeInteger(d.freshness_max_age_ms) && (d.freshness_max_age_ms as number) > 0 &&
    (d.served_ms === undefined || Number.isSafeInteger(d.served_ms)) && Array.isArray(d.sources) &&
    d.sources.every(s => typeof s === "object" && s !== null && typeof (s as Record<string, unknown>).market === "string" &&
      ((s as Record<string, unknown>).collected_ms === null || Number.isSafeInteger((s as Record<string, unknown>).collected_ms)));
};
const scannerErrors: readonly string[] = ["NOT_CONFIGURED", "MISSING", "INVALID_PATH", "INVALID_SCHEMA", "MALFORMED_JSON", "TOO_LARGE", "UNREADABLE", "CHANGED_DURING_READ"];
export function scannerObservation(st: PassiveSnapshotState<ScannerHead>): Observation {
  const facts: [string, string][] = [["Source", "GET /scanner-universe"]];
  if (st.status === "loading") return { id: "tim.scanner", s: "UNKNOWN", why: "lecture en cours", facts };
  if (st.status === "error") {
    if (st.code === "NOT_CONFIGURED") return { id: "tim.scanner", s: "UNCOVERED", why: "publication non configurée sur l'API", facts };
    if (st.kind === "CONTRACT" || ["INVALID_SCHEMA", "MALFORMED_JSON", "TOO_LARGE"].includes(st.code)) return { id: "tim.scanner", s: "INVALID", why: `Publication refusée (${st.code})`, facts };
    if (st.kind === "SOURCE" || st.kind === "HTTP") return { id: "tim.scanner", s: "UNAVAILABLE", why: `Aucune publication (${st.code})`, facts };
    return { id: "tim.scanner", s: "UNKNOWN", why: `Lecture impossible (${st.code})`, facts };
  }
  const d = st.snapshot, serverNow = d.served_ms ?? d.computed_ms, bound = d.freshness_max_age_ms / 1000;
  facts.push(["Validité", `Borne publiée par le producteur : ${fmtAge(bound)}`], ["Statut publié", d.status]);
  const ages = d.sources.map(s => s.collected_ms === null ? null : (serverNow - s.collected_ms) / 1000);
  if (!ages.length || ages.some(a => a === null)) return { id: "tim.scanner", s: "UNKNOWN", why: "catalogue sans date de collecte", facts };
  if ((ages as number[]).some(a => a < 0)) return { id: "tim.scanner", s: "INVALID", why: "date de collecte postérieure au service", facts };
  if (!["VERIFIED", "VERIFIED_EMPTY", "UNVERIFIABLE"].includes(d.status))
    return { id: "tim.scanner", s: "INVALID", why: "statut scanner inconnu", facts };
  if (d.status === "UNVERIFIABLE" || d.sources.some(s => s.current !== true)) return { id: "tim.scanner", s: "DEGRADED", why: "univers non vérifiable (source bloquante)", facts };
  const oldest = Math.max(0, ...(ages as number[]));
  return { id: "tim.scanner", t: { age0: oldest, ok: bound, late: bound }, why: `${d.sources.length} catalogues · plus ancien collecté`, facts };
}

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

// Borne prudente incluant le transit HTTP. Le délai de supervision reste calculé à réception.
export function elapsedRead(st: PassiveSnapshotState<unknown>, now: number): number {
  if (st.status !== "success" || st.suspended) return Infinity;
  return Math.max(0, (now - (st.requestedAt ?? st.receivedAt ?? -Infinity)) / 1000);
}

export function capacityObservation(hosts: PassiveSnapshotState<HostCapacities>, now: number): Observation {
  const id = "api.hosts";
  if (hosts.status !== "success") return { id, s: hosts.status === "error" ? "UNAVAILABLE" : "UNKNOWN", why: "capacité non obtenue" };
  const rows = hosts.snapshot.hosts;
  if (rows.some(r => r.status === "INVALID" || r.status === "FUTURE_TIMESTAMP"))
    return { id, s: "INVALID", why: "mesure VM invalide" };
  if (!rows.some(r => r.snapshot?.role === "operator") || rows.some(r => r.status !== "FRESH" || r.age_s === null))
    return { id, s: "DEGRADED", why: "opérateur absent ou mesure non fraîche" };
  const bound = hosts.snapshot.stale_after_s;
  return { id, t: { age0: Math.max(...rows.map(r => r.age_s!)), ok: bound, late: bound },
    since: elapsedRead(hosts, now), why: "plus ancienne mesure des VM déclarées" };
}

/** Assemble la synthèse à l'instant `now` (monotone, ms). Pure : testable sans React. */
export function buildSystemHealth(chain: PassiveSnapshotState<ChainHealth>, ind: PassiveSnapshotState<IndicatorsHead>, now: number,
  depth: PassiveSnapshotState<DepthHead> = { status: "loading" }, scanner: PassiveSnapshotState<ScannerHead> = { status: "loading" },
  hosts: PassiveSnapshotState<HostCapacities> = { status: "loading" }): SystemHealth {
  const lastValid = chain.status === "success" ? chain.receivedAt ?? null : chain.status === "error" ? chain.lastValidAt ?? null : null;
  const sinceValid = lastValid === null ? Infinity : Math.max(0, (now - lastValid) / 1000);
  const observed: Observation[] = [apiObservation(chain), ...V1_UNCOVERED, indicatorsObservation(ind, chain), depthObservation(depth), scannerObservation(scanner)];
  observed.push(capacityObservation(hosts, now));
  if (chain.status === "success") {
    const since = elapsedRead(chain, now);
    for (const o of chainObservations(chain.snapshot)) observed.push({ ...o, since });
  }
  for (const [id, st] of [["meo.ind", ind], ["meo.depth", depth], ["tim.scanner", scanner]] as const) {
    const o = observed.find(x => x.id === id);
    if (o?.t) o.since = elapsedRead(st, now);
  }
  const result = synthesize(observed, sinceValid);
  const rechecking = chain.status === "success" && chain.suspended && !result.lost;
  return { ready: chain.status !== "loading" && !rechecking, result, sinceValid, chain };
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

// 9 lectures au plus sur les 10 premières minutes, contre 11 à 60 s.
export const SYSTEM_HOST_INTERVAL = 75_000;
export const useDepthHead = () => usePassiveSnapshot(DEPTH_ENDPOINT, validateDepthHead, depthErrors, "PERP_DEPTH", 120_000);
export const useScannerHead = () => usePassiveSnapshot(SCANNER_ENDPOINT, validateScannerHead, scannerErrors, "SCANNER_UNIVERSE", 300_000);
export const useIndicatorsHead = () => usePassiveSnapshot(INDICATORS_ENDPOINT, validateIndicatorsHead, indicatorErrors, "INDICATORS", 120_000);

/** Point d'entrée unique d'Accueil et de Système : mêmes lectures, même synthèse. */
export function useSystemHealth(): SystemHealth {
  const hosts = useHostCapacities(SYSTEM_HOST_INTERVAL);
  const chain = useChainHealth();
  const ind = useIndicatorsHead();
  const depth = useDepthHead();
  const scanner = useScannerHead();
  const now = useMonotonicNow();
  return buildSystemHealth(chain, ind, now, depth, scanner, hosts);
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
