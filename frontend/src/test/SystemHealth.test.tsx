// SYS-04 — modèle de santé commun (Accueil + Système). LOCAL TEST FIXTURES (synthétiques), jamais une preuve runtime.
// Couvre : table de vérité (35 cas), SYS04-A01 à A04, correspondance chain-health v1, client de lecture
// (500 texte, 503, JSON invalide, coupure, délai), veille de 5 min, réponses hors d'ordre, budget de requêtes.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import React from "react";
import {
  EXPECTED, buildSystemHealth, chainObservations, depthObservation, downState, scannerObservation, synthesize, summaryLine,
  validateDepthHead, validateScannerHead, type Observation,
} from "../lib/systemHealth";
import { activeSnapshotReaders, usePassiveSnapshot, type PassiveSnapshotState } from "../lib/usePassiveSnapshot";
import type { ChainHealth, ChainLink } from "../lib/chainHealth";
import { HomeSystemLine, SystemHealthView } from "../views/SystemHealthView";
import { SystemRoute } from "../router/PaperLiveRoutes";

// ------------------------------------------------------------------------------------------------
// Observations « cible » : tout l'inventaire vérifié (forme SYS-06), pour la table de vérité.
// ------------------------------------------------------------------------------------------------
const nominal = (): Observation[] => [
  { id: "meo.btc", t: { age0: 302, ok: 1200, late: 3600 } },
  { id: "meo.live", t: { age0: 2, ok: 10, late: 10 } },
  { id: "meo.overview", t: { age0: 53, ok: 90, late: 600 } },
  { id: "meo.states", t: { age0: 120, ok: 600, late: 1800 } },
  { id: "meo.depth", t: { age0: 1, ok: 2, late: 2 } },
  { id: "meo.ind", t: { age0: 40, ok: 180, late: 180 } },
  { id: "pilote.tick", t: { age0: 1560, ok: 4500, late: 8100 } },
  { id: "pilote.state", t: { age0: 1560, ok: 4500, late: 8100 } },
  { id: "mdl.archive", s: "WAITING" },
  { id: "mdl.factory", s: "WAITING" },
  { id: "tim.scanner", s: "WAITING" },
  { id: "api.operator", s: "OK" },
  { id: "api.disks", s: "OK" },
  { id: "api.hosts", t: { age0: 120, ok: 900, late: 900 } },
  { id: "or.live", s: "UNRATED" },
];
const set = (xs: Observation[], id: string, patch: Partial<Observation>) => xs.map(x => x.id === id ? { ...x, t: undefined, ...patch } : x);
const drop = (xs: Observation[], id: string) => xs.filter(x => x.id !== id);
const wide = (xs: Observation[]) => xs.map(x => x.t ? { ...x, t: { ...x.t, ok: 1e6, late: 1e6 } } : x);
const liveOnly = () => nominal().map(x => x.id === "meo.live" ? x : x.t ? { ...x, t: { ...x.t, ok: 1e6, late: 1e6 } } : x);

type Case = [string, Observation[] | null, number, number, string, string?, string?];
export const TRUTH: Case[] = [
  ["T1 tout vérifié", nominal(), 20, 0, "NORMAL"],
  ["T2 optionnel désactivé", set(nominal(), "meo.ind", { s: "DISABLED" }), 20, 0, "DEGRADED"],
  ["T3 optionnel non couvert", drop(nominal(), "tim.scanner"), 20, 0, "NORMAL"],
  ["T4 critique non couvert (archive)", drop(nominal(), "mdl.archive"), 20, 0, "INCOMPLETE"],
  ["T5 critique en retard", set(nominal(), "pilote.tick", { s: "LATE" }), 20, 0, "DEGRADED"],
  ["T6 critique publication périmée", set(nominal(), "pilote.tick", { s: "STALE" }), 20, 0, "FAILURE"],
  ["T7 critique donnée invalide", set(nominal(), "pilote.state", { s: "INVALID" }), 20, 0, "FAILURE"],
  ["T8 supervision 131 s", nominal(), 131, 0, "LOST"],
  ["T8b supervision 130 s (frontière)", nominal(), 130, 0, "NORMAL"],
  ["T9 importante indisponible", set(nominal(), "meo.overview", { s: "UNAVAILABLE" }), 20, 0, "DEGRADED"],
  ["A03-1 critique inconnu + optionnel dégradé", set(set(nominal(), "mdl.archive", { s: "UNKNOWN" }), "meo.ind", { s: "DEGRADED" }), 20, 0, "INCOMPLETE"],
  ["A03-2 critique désactivé", set(nominal(), "pilote.tick", { s: "DISABLED" }), 20, 0, "FAILURE"],
  ["A03-3 critique dégradé", set(nominal(), "pilote.tick", { s: "DEGRADED" }), 20, 0, "DEGRADED"],
  ["A03-4 supervision perdue pendant incident", set(nominal(), "pilote.tick", { s: "STALE" }), 300, 0, "LOST"],
  ["A03-5 récupération partielle", set(nominal(), "pilote.state", { s: "LATE" }), 20, 0, "DEGRADED"],
  ["A03-6 ressource CPU inconnue seule", nominal(), 20, 0, "NORMAL"],
  ["T10 OR Live non évalué", nominal(), 20, 0, "NORMAL"],
  ["T11 critique arrêté confirmé", set(nominal(), "pilote.tick", { s: "STOPPED" }), 20, 0, "FAILURE"],
  ["A01-a réponse vide", [], 0, 0, "INCOMPLETE"],
  ["A01-b réponse absente (null)", null, 0, 0, "INCOMPLETE"],
  ["A01-c critique disparu de la réponse (tick)", drop(nominal(), "pilote.tick"), 20, 0, "INCOMPLETE"],
  ["A01-d identifiant critique dupliqué", [...nominal(), { id: "pilote.state", s: "OK" }], 20, 0, "FAILURE"],
  ["A01-e état non reconnu sur un critique", set(nominal(), "meo.states", { s: "GREEN" }), 20, 0, "INCOMPLETE"],
  ["A01-f seulement des optionnels vérifiés", nominal().filter(x => ["meo.live", "tim.scanner"].includes(x.id)), 20, 0, "INCOMPLETE"],
  ["A01-g composant inattendu seul", [{ id: "inconnu.x", s: "OK" }], 20, 0, "INCOMPLETE"],
  ["A03-dyn ruban 2 s + 0 s", liveOnly(), 2, 0, "NORMAL", "meo.live", "OK"],
  ["A03-dyn ruban 2 s + 8 s (âge 10 s, frontière)", liveOnly(), 2, 8, "NORMAL", "meo.live", "OK"],
  ["A03-dyn ruban 2 s + 20 s → observation expirée", liveOnly(), 2, 20, "NORMAL", "meo.live", "UNKNOWN"],
  ["A03-dyn ruban reçu à 11 s → publication périmée", set(liveOnly(), "meo.live", { t: { age0: 11, ok: 10, late: 10 } }), 2, 0, "DEGRADED", "meo.live", "STALE"],
  ["A03-dyn tick reçu à 4500 s (frontière)", set(nominal(), "pilote.tick", { t: { age0: 4500, ok: 4500, late: 8100 } }), 0, 0, "NORMAL", "pilote.tick", "OK"],
  ["A03-dyn tick reçu à 4500 s puis +1 s", set(nominal(), "pilote.tick", { t: { age0: 4500, ok: 4500, late: 8100 } }), 0, 1, "INCOMPLETE", "pilote.tick", "UNKNOWN"],
  ["A03-dyn tick reçu à 4501 s → en retard", set(nominal(), "pilote.tick", { t: { age0: 4501, ok: 4500, late: 8100 } }), 0, 0, "DEGRADED", "pilote.tick", "LATE"],
  ["A03-dyn supervision 20 s + 110 s (frontière)", wide(nominal()), 20, 110, "NORMAL"],
  ["A03-dyn supervision 20 s + 111 s", wide(nominal()), 20, 111, "LOST"],
  ["A03-veille 5 min", nominal(), 20, 300, "LOST"],
];

describe("SYS-04 · table de vérité de la synthèse commune", () => {
  it("contient les 35 cas (18 de la table SYS-03 + A01 + A03)", () => expect(TRUTH).toHaveLength(35));
  it.each(TRUTH)("%s", (_name, obs, sup, el, state, comp, compState) => {
    const r = synthesize(obs as Observation[], sup, el);
    expect(r.state).toBe(state);
    if (comp) expect(r.comps.find(c => c.id === comp)!.s).toBe(compState);
  });
  it("A01 : la réponse vide n'est jamais Normale et l'inventaire reste entier", () => {
    const r = synthesize([], 0);
    expect(r.state).not.toBe("NORMAL");
    expect(r.comps.map(c => c.id)).toEqual(EXPECTED.map(e => e.id));
    expect(r.counts.verified).toBe(0);
    expect(r.counts.uncovered).toBe(EXPECTED.length - 1);
  });
  it("A01 : identifiant inattendu compté, doublon et état inconnu signalés", () => {
    const r = synthesize([...nominal(), { id: "x.y", s: "OK" }, { id: "meo.btc", s: "OK" }, null], 20);
    expect(r.counts.unexpected).toBe(2);
    expect(r.comps.find(c => c.id === "meo.btc")).toMatchObject({ s: "INVALID", why: "identifiant dupliqué" });
    expect(synthesize(set(nominal(), "meo.btc", { s: "green" }), 20).comps.find(c => c.id === "meo.btc")).toMatchObject({ s: "UNKNOWN", why: "état non reconnu" });
  });
  it("A02 : anomalies observées, contrôles impossibles et non évalués sont disjoints", () => {
    for (const [, obs, sup, el] of TRUTH) {
      const r = synthesize(obs as Observation[], sup, el), c = r.counts;
      expect(c.verified + c.anomalies + c.uncovered).toBe(c.expected);
      expect(c.unrated).toBe(1);
      expect(c.roots).toBeLessThanOrEqual(c.anomalies);
    }
  });
  it("A02 : une anomalie du tick rend l'état publié « conséquence possible » (une seule cause racine)", () => {
    const r = synthesize(set(set(nominal(), "pilote.tick", { s: "STALE" }), "pilote.state", { s: "STALE" }), 20);
    expect(r.counts.anomalies).toBe(2);
    expect(r.counts.roots).toBe(1);
  });
  it("deux dimensions : l'archive critique ne touche que l'intégrité scientifique", () => {
    const r = synthesize(set(nominal(), "mdl.archive", { s: "STALE" }), 20);
    expect(r.state).toBe("FAILURE");
    expect(r.operational).toBe("NORMAL");
    expect(r.scientific).toBe("FAILURE");
  });
});

// ------------------------------------------------------------------------------------------------
// Correspondance chain-health v1 (API actuelle, contrat inchangé)
// ------------------------------------------------------------------------------------------------
const OBS = "2026-12-15T18:00:00Z";
const link = (key: string, status: ChainLink["status"], age_s: number | null = 60, detail = "d", observed_at: string | null = age_s === null ? null : new Date(Date.parse(OBS) - age_s * 1000).toISOString()): ChainLink =>
  ({ key, label: key, status, detail, observed_at, age_s });
const chainOf = (over: Partial<Record<string, ChainLink>> = {}): ChainHealth => ({
  schema: "cat.operator.chain-health/1", observed_at: OBS, boot_ms: null,
  links: [link("meo_btc", "OK", 300), link("meo_live", "OK", 2, "réception en cours"), link("meo_overview", "OK", 50),
    link("meo_states", "OK", 120, "288 états sur 24 h"), link("pilote_tick", "OK", 1500, "dernier passage réussi"),
    link("pilote_state", "OK", 1500), link("disks", "OK", null, "1 VM mesurées, aucune alerte", null)].map(l => over[l.key] ?? l),
  stability: { drawdown_pct: 0.4, max_drawdown_pct: 1.1, ticks_24h: { ok: 23, failed: 1 }, ticks_7d: { ok: 160, failed: 1 }, consecutive_failures: 0, last_failure: null },
});

describe("SYS-04 · correspondance avec chain-health v1", () => {
  const ok = <T,>(snapshot: T, receivedAt = 0): PassiveSnapshotState<T> => ({ status: "success", snapshot, receivedAt });
  const indMissing: PassiveSnapshotState<{ schema: "meo-indicators-view/1"; as_of: string }> = { status: "error", code: "INDICATORS_MISSING", kind: "SOURCE", httpStatus: 503, lastValidAt: null };

  it("API actuelle saine : Incomplet (archive critique non publiée, D2), jamais Normal", () => {
    const h = buildSystemHealth(ok(chainOf()), indMissing, 0);
    expect(h.result.state).toBe("INCOMPLETE");
    expect(h.result.head?.id).toBe("mdl.archive");
    expect(h.result.headKind).toBe("uncovered");
    expect(h.result.comps.find(c => c.id === "meo.ind")!.s).toBe("UNAVAILABLE");
    expect(h.result.comps.find(c => c.id === "api.disks")!.s).toBe("OK");
    expect(h.result.comps.find(c => c.id === "api.hosts")!.s).toBe("UNKNOWN");
    expect(h.result.operational).toBe("DEGRADED"); // indicateurs indisponibles (optionnels)
    expect(h.result.scientific).toBe("INCOMPLETE");
  });
  it("horodatage futur au-delà de 60 s → Donnée invalide (le serveur le classait OK, R2)", () => {
    const obs = chainObservations(chainOf({ pilote_state: link("pilote_state", "OK", 0, "d", "2026-12-15T18:05:00Z") }));
    expect(obs.find(o => o.id === "pilote.state")).toMatchObject({ s: "INVALID" });
    const r = synthesize(obs, 0);
    expect(r.state).toBe("FAILURE");
  });
  it.each([
    ["meo_states", "meo.states", 53, "UNKNOWN"],
    ["meo_live", "meo.live", 30, "INVALID"],
    ["pilote_state", "pilote.state", 1, "INVALID"],
    ["pilote_tick", "pilote.tick", -8100, "INVALID"],
    ["meo_overview", "meo.overview", null, "UNKNOWN"],
  ] as const)("R1 · %s : date ambiguë, future ou contradictoire", (key, id, delta, expected) => {
    const at = delta === null ? null : new Date(Date.parse(OBS) + delta * 1000).toISOString();
    const h = buildSystemHealth(ok(chainOf({ [key]: link(key, "OK", 0, "d", at) })), indMissing, 0);
    expect(h.result.comps.find(c => c.id === id)?.s).toBe(expected);
  });
  it("R1 · un retard constaté ne reste pas courant au-delà de 135 min", () => {
    const ch = ok(chainOf({ pilote_tick: link("pilote_tick", "LATE", 8099) }));
    const read = (ms: number) => buildSystemHealth(ch, indMissing, ms).result.comps.find(c => c.id === "pilote.tick");
    expect(read(1000)?.s).toBe("LATE");
    expect(read(2000)).toMatchObject({ s: "UNKNOWN", why: "observation expirée · relecture attendue" });
  });
  it("R1 · le transport consomme la validité mais la supervision date de la réponse", () => {
    const ch = { status: "success" as const, snapshot: chainOf({ meo_overview: link("meo_overview", "OK", 89) }),
      requestedAt: 0, receivedAt: 3000 };
    const h = buildSystemHealth(ch, indMissing, 3000);
    expect(h.sinceValid).toBe(0);
    expect(h.result.comps.find(c => c.id === "meo.overview")?.s).toBe("UNKNOWN");
  });
  it("classement des maillons DOWN d'après le détail publié", () => {
    expect(downState(link("pilote_tick", "DOWN", 60, "dernier passage en échec à l'étape collect (code 2)")).s).toBe("FAILED");
    expect(downState(link("meo_overview", "DOWN", null, "aucune publication")).s).toBe("UNAVAILABLE");
    expect(downState(link("meo_states", "DOWN", null, "index illisible")).s).toBe("INVALID");
    expect(downState(link("meo_live", "DOWN", null, "MEO_LIVE_STALE")).s).toBe("STALE");
    expect(downState(link("pilote_state", "DOWN", null, "PILOTE_STATE_MISSING")).s).toBe("UNAVAILABLE");
    expect(downState(link("meo_btc", "DOWN", 4000, "1 publications")).s).toBe("STALE");
  });
  it("A04 : le ruban v1 n'est jamais présenté comme LIVE prouvé", () => {
    const obs = chainObservations(chainOf());
    const live = obs.find(o => o.id === "meo.live")!;
    expect(live.why).toContain("nature LIVE non vérifiable (contrat v1)");
    expect(live.facts!.map(f => f[1]).join(" ")).toContain("SYNTHETIC");
  });
  it("une erreur HTTP de chain-health rend l'API indisponible (critique) avant la perte de supervision", () => {
    const h = buildSystemHealth({ status: "error", code: "CHAIN_HEALTH_SOURCE_ERROR", kind: "HTTP", httpStatus: 500, lastValidAt: 0 }, indMissing, 30_000);
    expect(h.result.state).toBe("FAILURE");
    expect(h.result.comps.find(c => c.id === "api.operator")).toMatchObject({ s: "UNAVAILABLE" });
    expect(h.result.comps.find(c => c.id === "api.operator")!.why).toContain("HTTP 500");
    const later = buildSystemHealth({ status: "error", code: "CHAIN_HEALTH_SOURCE_ERROR", kind: "HTTP", httpStatus: 500, lastValidAt: 0 }, indMissing, 131_000);
    expect(later.result.state).toBe("LOST");
  });
  it("aucune lecture valide : supervision perdue (jamais Normal)", () => {
    expect(buildSystemHealth({ status: "error", code: "X", kind: "TRANSPORT", lastValidAt: null }, indMissing, 0).result.state).toBe("LOST");
  });
  it("A03 : le ruban reçu à 2 s n'est plus garanti 20 s plus tard sans relecture", () => {
    const at = (ms: number) => buildSystemHealth(ok(chainOf(), 0), indMissing, ms).result.comps.find(c => c.id === "meo.live")!;
    expect(at(8_000)).toMatchObject({ s: "UNKNOWN", why: expect.stringContaining("nature LIVE non vérifiable") });
    expect(at(20_000)).toMatchObject({ s: "UNKNOWN", why: "observation expirée · relecture attendue" });
  });
  it("indicateurs : âge mesuré contre l'horloge du serveur, expiration depuis leur propre réception", () => {
    const ind = ok({ schema: "meo-indicators-view/1" as const, as_of: "2026-12-15T17:59:20Z" }, 0); // 40 s à la réception
    expect(buildSystemHealth(ok(chainOf(), 0), ind, 1_000).result.comps.find(c => c.id === "meo.ind")!.s).toBe("OK");
    // Chaîne relue 130 s plus tard (horloge serveur cohérente), indicateurs non relus : 40 s + 141 s > 180 s → expirés.
    const later = ok({ ...chainOf(), observed_at: "2026-12-15T18:02:10Z" }, 130_000);
    expect(buildSystemHealth(later, ind, 140_000).result.comps.find(c => c.id === "meo.ind")!.s).toBe("OK");
    expect(buildSystemHealth(later, ind, 141_000).result.comps.find(c => c.id === "meo.ind")!).toMatchObject({ s: "UNKNOWN", why: "observation expirée · relecture attendue" });
    const old = ok({ schema: "meo-indicators-view/1" as const, as_of: "2026-12-15T17:50:00Z" }, 0);
    expect(buildSystemHealth(ok(chainOf(), 0), old, 0).result.comps.find(c => c.id === "meo.ind")!.s).toBe("STALE");
  });
});

describe("SYS-04 · carnets et scanner (sources existantes)", () => {
  const ok = <T,>(snapshot: T, receivedAt = 0): PassiveSnapshotState<T> => ({ status: "success", snapshot, receivedAt });
  const book = (freshness: string, remaining_ms: number) => ({ freshness, remaining_ms, status: "ok", time_basis: "exchange", book_ref: "test", received_ms: 900, bid: 2, ask: 3 });
  const depth = (rows: { freshness: string; remaining_ms: number }[]) => ({ schema: "perp-depth/3" as const, published_ms: 1_000, served_ms: 1_500,
    assets: { BTC: Object.fromEntries(rows.map((r, i) => [`v${i}`, r])) } });
  it("carnets : fraîcheur publiée par chaque carnet, jamais recopiée ; expiration à la plus longue validité restante", () => {
    const o = depthObservation(ok(depth([book("FRESH", 1500), book("STALE", 0), book("FRESH", 800)])));
    expect(depthObservation(ok(depth([{ freshness: "FRESH", remaining_ms: 100 }]))).s).toBe("INVALID");
    expect(o.t).toEqual({ age0: 0, ok: 1.5, late: 1.5 });
    expect(o.why).toContain("2/3 carnets frais au relevé");
    expect(synthesize([...nominal().filter(x => x.id !== "meo.depth"), { ...o, since: 1 }], 20).comps.find(c => c.id === "meo.depth")!.s).toBe("OK");
    expect(synthesize([...nominal().filter(x => x.id !== "meo.depth"), { ...o, since: 2 }], 20).comps.find(c => c.id === "meo.depth")!.s).toBe("UNKNOWN");
    expect(depthObservation(ok(depth([book("STALE", 0)]))).s).toBe("DEGRADED");
    expect(depthObservation({ status: "error", code: "DEPTH_UNAVAILABLE", kind: "SOURCE", httpStatus: 503, lastValidAt: null }).s).toBe("UNAVAILABLE");
    expect(depthObservation({ status: "error", code: "X_CONTRACT_ERROR", kind: "CONTRACT", httpStatus: 200, lastValidAt: null }).s).toBe("UNCOVERED");
  });
  it("scanner : borne de fraîcheur publiée par le producteur ; non configuré = non couvert, pas une panne", () => {
    const doc = (ages: (number | null)[], status = "VERIFIED") => ({ product: "ScannerCommonUniverse" as const, status, computed_ms: 10_000_000, served_ms: 10_000_000,
      freshness_max_age_ms: 3_600_000, sources: ages.map((a, i) => ({ market: `m${i}`, collected_ms: a === null ? null : 10_000_000 - a * 1000, current: true })) });
    expect(scannerObservation(ok(doc([100, 600]))).t).toEqual({ age0: 600, ok: 3600, late: 3600 });
    expect(scannerObservation(ok(doc([4000]))).t!.age0).toBe(4000); // > borne → périmée (preuve serveur)
    expect(synthesize([...nominal().filter(x => x.id !== "tim.scanner"), scannerObservation(ok(doc([4000])))], 20).comps.find(c => c.id === "tim.scanner")!.s).toBe("STALE");
    expect(scannerObservation(ok(doc([100, null]))).s).toBe("UNKNOWN");
    expect(scannerObservation(ok(doc([100], "UNVERIFIABLE"))).s).toBe("DEGRADED");
    expect(scannerObservation({ status: "error", code: "NOT_CONFIGURED", kind: "SOURCE", httpStatus: 503, lastValidAt: null }).s).toBe("UNCOVERED");
    expect(scannerObservation(ok(doc([1], "OTHER"))).s).toBe("INVALID");
    expect(scannerObservation(ok(doc([-1]))).s).toBe("INVALID");
    expect(validateScannerHead(doc([1]))).toBe(true);
    expect(validateDepthHead({ ...depth([]), published_ms: 2_000 })).toBe(false); // publiée après le service
  });
});

// ------------------------------------------------------------------------------------------------
// Vues montées : Accueil et Système lisent la même synthèse (A02), aucune affirmation non prouvée (A04)
// ------------------------------------------------------------------------------------------------
const hosts = {
  schema: "cat.operator.host-capacities/1", stale_after_s: 900, disk_alert_ratio: 0.8,
  hosts: [{ host: "cat-operators", status: "FRESH", age_s: 120, snapshot: {
    schema: "cat.host-capacity/1", host: "cat-operators", role: "operator", observed_at: "2026-12-15T17:58:00Z", cpu_count: 4,
    memory: { total_bytes: 16_000_000_000, available_bytes: 4_000_000_000 }, disks: [],
    filesystems: [{ mount: "/", fstype: "ext4", total_bytes: 100_000_000_000, used_bytes: 69_000_000_000, available_bytes: 31_000_000_000, usage_alert: false }] } }],
};
type Route = [number, unknown] | "network" | "hang" | "text500";
function serve(routes: Record<string, Route>) {
  const fetchMock = vi.fn((url: RequestInfo | URL, init?: RequestInit) => {
    expect((init?.method ?? "GET").toUpperCase()).toBe("GET");
    const r = routes[String(url)] ?? [404, { error_code: "UNEXPECTED" }];
    if (r === "network") return Promise.reject(new TypeError("Failed to fetch"));
    if (r === "hang") return new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))));
    if (r === "text500") return Promise.resolve(new Response("Internal Server Error", { status: 500, headers: { "content-type": "text/plain" } }));
    return Promise.resolve(new Response(JSON.stringify(r[1]), { status: r[0] }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
const CH = "/api/operator/v1/chain-health", IND = "/api/operator/v1/meo/indicators?asset=BTC&timeframe=1h&group=all", HO = "/api/operator/v1/hosts";
const DE = "/api/operator/v1/meo/perp-depth?contract=3", SC = "/api/operator/v1/scanner-universe";
const SCENARIOS: Record<string, Record<string, Route>> = {
  "API actuelle saine": { [CH]: [200, chainOf()], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] },
  "tick en échec": { [CH]: [200, chainOf({ pilote_tick: link("pilote_tick", "DOWN", 60, "dernier passage en échec à l'étape collect (code 2)") })], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] },
  "vue spot en retard": { [CH]: [200, chainOf({ meo_overview: link("meo_overview", "LATE", 200) })], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] },
  "chain-health 500 texte": { [CH]: "text500", [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] },
  "chain-health 503": { [CH]: [503, { error_code: "CHAIN_HEALTH_UNAVAILABLE" }], [IND]: "network", [HO]: [503, { error_code: "HOST_CAPACITY_NOT_CONFIGURED" }] },
  "JSON non conforme": { [CH]: [200, { schema: "autre" }], [IND]: [200, { schema: "x" }], [HO]: [200, hosts] },
  "réseau coupé": { [CH]: "network", [IND]: "network", [HO]: "network" },
};
const num = (el: Element | null) => Number((el?.textContent ?? "").match(/\d+/)?.[0] ?? 0);

describe("SYS-04 · vues montées (Accueil = Système)", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
  it.each(Object.entries(SCENARIOS))("%s : mêmes état et compteurs partout, aucune contradiction", async (_name, routes) => {
    serve(routes);
    render(<MemoryRouter><HomeSystemLine /><SystemHealthView /></MemoryRouter>);
    await screen.findByTestId("sys-health", {}, { timeout: 3000 });
    await act(async () => { await new Promise(r => setTimeout(r, 30)); });
    const home = screen.getByTestId("home-system"), header = screen.getByTestId("sys-header");
    expect(home.dataset.synth).toBe(header.dataset.synth);
    expect(home.dataset.counts).toBe(header.dataset.counts);
    const c = JSON.parse(header.dataset.counts!);
    if (header.dataset.synth !== "LOST") {
      const counters = header.querySelector('[data-role="counters"]')!;
      expect(counters).toHaveTextContent(`${c.v} vérifiés`);
      // familles = compteurs
      const famText = screen.getByTestId("sys-modules").querySelectorAll(".sh-fam > summary .sh-badge");
      const famA = [...famText].reduce((s, b) => s + Number(b.textContent!.match(/(\d+) anomalie/)?.[1] ?? 0), 0);
      const famU = [...famText].reduce((s, b) => s + Number(b.textContent!.match(/(\d+) non couvert/)?.[1] ?? 0), 0);
      expect([famA, famU]).toEqual([c.a, c.u]);
      // incidents = compteurs
      expect(num(document.querySelector('[data-role="inc-a"]'))).toBe(c.a);
      expect(num(document.querySelector('[data-role="inc-u"]'))).toBe(c.u);
      // ancre Incidents
      expect(document.querySelector('[data-role="anchor-inc"] small')!.textContent).toBe(c.a ? `${c.a} anomalie${c.a > 1 ? "s" : ""}` : "aucune anomalie");
      expect(header.dataset.synth).not.toBe("NORMAL"); // A01 : l'API actuelle ne peut pas prouver l'archive
    }
    // A04 : aucune affirmation que le contrat ne peut pas établir
    const text = document.body.textContent!;
    for (const forbidden of ["Minuterie désactivée", "non concerné", "Pilote épargné", "service arrêté", "LIVE vérifié"]) expect(text).not.toContain(forbidden);
    expect(within(header).queryByText(/^Arrêté$/)).toBeNull();
  });

  it("A04 : la preuve affiche sa limite de vérification et la dépendance Pilote non vérifiée", async () => {
    serve({ [CH]: [200, chainOf({ meo_overview: link("meo_overview", "DOWN", null, "aucune publication") })], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] });
    render(<MemoryRouter><SystemHealthView /></MemoryRouter>);
    const head = await screen.findByTestId("sys-head");
    expect(head).toHaveTextContent("Limite de vérification");
    fireEvent.click(within(screen.getByTestId("comp-meo.ind")).getByText("Indicateurs de marché"));
    expect(screen.getByTestId("comp-meo.ind")).toHaveTextContent("Aucune trouvée dans le code du tick (main@823c6a0) · non vérifiée en ligne");
    expect(screen.getByTestId("comp-meo.live")).toHaveTextContent("nature LIVE non vérifiable (contrat v1)");
  });

  it("chain-health 500 texte : erreur serveur, pas une coupure réseau ni un état vide", async () => {
    serve(SCENARIOS["chain-health 500 texte"]);
    render(<MemoryRouter><SystemHealthView /></MemoryRouter>);
    await screen.findByTestId("sys-lost");
    expect(screen.getByTestId("sys-lost")).toHaveTextContent("CHAIN_HEALTH_SOURCE_ERROR");
    expect(screen.getByTestId("sys-chip")).toHaveTextContent("Supervision perdue");
  });
});

// ------------------------------------------------------------------------------------------------
// Client de lecture : erreurs typées, partage, veille, ordre, budget
// ------------------------------------------------------------------------------------------------
const valid = (x: unknown): x is { v: number } => typeof x === "object" && x !== null && typeof (x as { v?: unknown }).v === "number";
const known = ["KNOWN_X"];
function Probe({ url, testId = "probe", interval = 60_000 }: { url: string; testId?: string; interval?: number }) {
  const s = usePassiveSnapshot(url, valid, known, "P", interval);
  return <p data-testid={testId}>{s.status === "success" ? `ok ${s.snapshot.v}` : s.status === "error" ? `${s.code} ${s.kind} ${s.httpStatus ?? ""} ${s.lastValidAt === null ? "never" : "had"}` : "loading"}</p>;
}
let visibility: DocumentVisibilityState = "visible";
const setVisibility = (v: DocumentVisibilityState) => { visibility = v; document.dispatchEvent(new Event("visibilitychange")); };

describe("SYS-04 · client de lecture partagé", () => {
  beforeEach(() => {
    visibility = "visible";
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date", "performance"] });
  });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); expect(activeSnapshotReaders()).toBe(0); });
  const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });

  it.each([
    ["500 texte", "text500", "P_SOURCE_ERROR HTTP 500"],
    ["503 connu", [503, { error_code: "KNOWN_X" }], "KNOWN_X SOURCE 503"],
    ["503 inconnu (texte privé masqué)", [503, { error_code: "SECRET_PATH" }], "P_SOURCE_ERROR HTTP 503"],
    ["JSON invalide", [200, "not-json"], "P_CONTRACT_ERROR CONTRACT 200"],
    ["coupure réseau", "network", "P_TRANSPORT_ERROR TRANSPORT"],
  ] as [string, Route, string][])("%s", async (_n, route, expected) => {
    if (_n === "JSON invalide") vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{not json", { status: 200 }))));
    else serve({ "/x": route });
    render(<Probe url="/x" />);
    await flush();
    expect(screen.getByTestId("probe")).toHaveTextContent(expected);
    expect(screen.getByTestId("probe")).not.toHaveTextContent("SECRET");
  });

  it("délai de 10 s : TIMEOUT, la requête est annulée et la dernière réception valide est conservée", async () => {
    let n = 0;
    const fetchMock = vi.fn((_u: RequestInfo | URL, init?: RequestInit) => ++n === 1
      ? Promise.resolve(new Response(JSON.stringify({ v: 1 }), { status: 200 }))
      : new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted")))));
    vi.stubGlobal("fetch", fetchMock);
    render(<Probe url="/x" />);
    await flush();
    expect(screen.getByTestId("probe")).toHaveTextContent("ok 1");
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000 + 10_000); });
    expect(screen.getByTestId("probe")).toHaveTextContent("P_TRANSPORT_ERROR TIMEOUT had");
    expect(fetchMock.mock.calls[1][1]!.signal!.aborted).toBe(true);
  });

  it("deux vues sur la même source : une seule lecture, arrêtée au démontage", async () => {
    const fetchMock = serve({ "/x": [200, { v: 3 }] });
    const view = render(<><Probe url="/x" testId="a" /><Probe url="/x" testId="b" /></>);
    await flush();
    expect(screen.getByTestId("a")).toHaveTextContent("ok 3");
    expect(screen.getByTestId("b")).toHaveTextContent("ok 3");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    view.unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(600_000); });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("veille de 5 min : aucune lecture pendant la veille, nouvelle mesure immédiate au retour", async () => {
    const fetchMock = serve({ "/x": [200, { v: 1 }] });
    render(<Probe url="/x" />);
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    setVisibility("hidden");
    await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    setVisibility("visible");
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("réponse hors d'ordre : une réponse lente d'avant la veille n'écrase pas la mesure du retour", async () => {
    let resolveOld: (r: Response) => void = () => {};
    let n = 0;
    vi.stubGlobal("fetch", vi.fn(() => ++n === 1
      ? new Promise<Response>(r => { resolveOld = r; })
      : Promise.resolve(new Response(JSON.stringify({ v: 2 }), { status: 200 }))));
    render(<Probe url="/x" />);
    await flush();
    setVisibility("hidden");
    setVisibility("visible");
    await flush();
    expect(screen.getByTestId("probe")).toHaveTextContent("ok 2");
    resolveOld(new Response(JSON.stringify({ v: 1 }), { status: 200 }));
    await flush();
    expect(screen.getByTestId("probe")).toHaveTextContent("ok 2");
  });

  it("relecture pendant une requête en vol : la réponse annulée ne publie rien et ne double pas la cadence", async () => {
    let n = 0;
    const seen: string[] = [];
    const fetchMock = vi.fn((_u: RequestInfo | URL, init?: RequestInit) => ++n === 1
      ? new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))))
      : new Promise<Response>(r => setTimeout(() => r(new Response(JSON.stringify({ v: n }), { status: 200 })), 1_000)));
    vi.stubGlobal("fetch", fetchMock);
    function Spy() { const s = usePassiveSnapshot("/x", valid, known, "P", 60_000); seen.push(s.status === "error" ? s.code : s.status); return null; }
    render(<Spy />);
    await flush();
    window.dispatchEvent(new Event("online")); // nouvelle mesure demandée alors que la première est en vol
    await flush();
    expect(seen).not.toContain("P_TRANSPORT_ERROR"); // la requête annulée ne publie pas d'erreur
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(seen.at(-1)).toBe("success");
    await act(async () => { await vi.advanceTimersByTimeAsync(61_000); });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(seen).not.toContain("P_TRANSPORT_ERROR");
  });

  it("Système après 5 min de veille : supervision perdue au retour, assurances suspendues jusqu'à la nouvelle mesure", async () => {
    let gate = true;
    const responses: Record<string, Route> = { [CH]: [200, chainOf()], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts] };
    vi.stubGlobal("fetch", vi.fn((url: RequestInfo | URL) => {
      const r = responses[String(url)] as [number, unknown];
      if (!gate && String(url) === CH) return new Promise<Response>(() => {});
      return Promise.resolve(new Response(JSON.stringify(r[1]), { status: r[0] }));
    }));
    render(<MemoryRouter><SystemHealthView /></MemoryRouter>);
    await flush();
    expect(screen.getByTestId("sys-header").dataset.synth).toBe("INCOMPLETE");
    setVisibility("hidden");
    await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
    gate = false; // la nouvelle mesure n'est pas encore arrivée
    setVisibility("visible");
    await flush();
    expect(screen.getByTestId("sys-header").dataset.synth).toBe("LOST");
    expect(screen.getByTestId("sys-lost")).toHaveTextContent("Les assurances sont suspendues : nouvelle mesure demandée.");
    expect(screen.getByTestId("comp-meo.states")).toHaveTextContent("Non garanti");
  });

  it("R1 · retour immédiat sans progression de l’horloge : aucune assurance avant relecture", async () => {
    let paused = false;
    vi.stubGlobal("fetch", vi.fn(() => paused ? new Promise<Response>(() => {}) :
      Promise.resolve(new Response(JSON.stringify(chainOf())))));
    render(<MemoryRouter><HomeSystemLine /><SystemHealthView /></MemoryRouter>);
    await flush();
    expect(screen.getByTestId("sys-header").dataset.synth).toBe("INCOMPLETE");
    paused = true;
    setVisibility("hidden");
    setVisibility("visible");
    await flush();
    expect(screen.getByTestId("home-system").dataset.synth).toBe("LOADING");
    expect(screen.getByTestId("sys-header").dataset.synth).toBe("LOADING");
    expect(screen.queryByTestId("comp-pilote.tick")).toBeNull();
  });

  it("R1 · expiration de la VM sur les deux vues, indépendante du disque", async () => {
    serve({ [CH]: [200, chainOf()], [IND]: [503, { error_code: "INDICATORS_MISSING" }],
      [HO]: [200, { ...hosts, hosts: [{ ...hosts.hosts[0], age_s: 899 }] }] });
    render(<MemoryRouter><HomeSystemLine /><SystemHealthView /></MemoryRouter>);
    await flush();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByTestId("comp-api.hosts")).toHaveTextContent("Vérifié");
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByTestId("comp-api.hosts")).toHaveTextContent("Observation expirée");
    expect(screen.getByTestId("comp-api.disks")).toHaveTextContent("Vérifié");
    expect(screen.getByText(/cat-operators · observation expirée/)).toBeInTheDocument();
    expect(screen.getByTestId("home-system").dataset.counts).toEqual(screen.getByTestId("sys-header").dataset.counts);
  });

  it("budget : page Système placard fermé ≤ 3,5 GET/min (avant SYS-04 : 17,1), aucune lecture du placard", async () => {
    const fetchMock = serve({ [CH]: [200, chainOf()], [IND]: [503, { error_code: "INDICATORS_MISSING" }], [HO]: [200, hosts], [DE]: [503, { error_code: "DEPTH_UNAVAILABLE" }], [SC]: [503, { error_code: "NOT_CONFIGURED" }] });
    render(<MemoryRouter><SystemRoute /></MemoryRouter>);
    await act(async () => { await vi.advanceTimersByTimeAsync(600_000); });
    const urls = fetchMock.mock.calls.map(c => String(c[0]));
    const by = (u: string) => urls.filter(x => x === u).length;
    expect(new Set(urls)).toEqual(new Set([CH, IND, HO, DE, SC]));
    expect(by(CH)).toBeLessThanOrEqual(11);
    expect(by(HO)).toBeLessThanOrEqual(9);
    expect(by(IND)).toBeLessThanOrEqual(6);
    expect(by(DE)).toBeLessThanOrEqual(6);
    expect(by(SC)).toBeLessThanOrEqual(3);
    expect(urls.length / 10).toBeLessThanOrEqual(3.5);
    for (const placard of ["/api/operator/v1/storage-inventory", "/api/operator/v1/runtime-service", "/api/operator/v1/storage", "/api/operator/v1/data-catalogue"])
      expect(urls).not.toContain(placard);
  });
});

describe("SYS-04 · libellé d'Accueil", () => {
  it("dit les compteurs de la synthèse, ou l'inconnu en supervision perdue", () => {
    expect(summaryLine(synthesize(nominal(), 20))).toBe("14 contrôles vérifiés");
    expect(summaryLine(synthesize(drop(set(nominal(), "meo.ind", { s: "DISABLED" }), "mdl.archive"), 20))).toBe("1 anomalie · 1 contrôle impossible");
    expect(summaryLine(synthesize(nominal(), 200))).toBe("état actuel inconnu");
  });
});
// Rend React disponible pour le JSX des sondes (jsx: react-jsx n'en a pas besoin, gardé explicite).
void React;
