/** F3 (2026-12-12) : « flux inhabituel ». Lit les rangs déjà calculés par les producteurs (A07 FLOW-RANK-1 pour
 * Kraken BTC/USDT, SPOT-FLOW-RANK-1 dans les états scellés). Aucun rang n'est recalculé ici : le front choisit
 * seulement quoi mettre en avant (rang ≥ UNUSUAL_HIGH ou ≤ UNUSUAL_LOW), un filtre d'affichage, pas un signal. */
import type { MeoCollection } from "./meoPublication";
import type { SealedStates } from "./meoSpot";

export const UNUSUAL_HIGH = 90;
export const UNUSUAL_LOW = 10;
export const FLOW_METRICS = [
  ["volume_base", "Volume"], ["trade_count", "Trades"], ["mean_trade_size", "Taille moyenne"],
  ["delta", "Delta acheteurs − vendeurs"], ["close_depth_imbalance", "Déséquilibre carnet"], ["spread_bps_median", "Spread médian"],
] as const;

export type Rank = { rank_pct: number | string | null; population: number | null; reason: string | null };
export type BtcFlow = { sliceId: string; startNs: string; endNs: string; reason: string | null;
  ranks: Record<string, { "24h": Rank; "7d": Rank }> };
export type PairFlow = { pair: string; venue: string; rank: number };
export type SpotFlow = { bucketMs: number; ranked: number; top: PairFlow[]; sentence: string };

export const pct = (r: Rank | undefined): number | null =>
  r == null || r.rank_pct == null || !Number.isFinite(Number(r.rank_pct)) ? null : Number(r.rank_pct);
export const unusual = (p: number | null) => p !== null && (p >= UNUSUAL_HIGH || p <= UNUSUAL_LOW);

/** Dernière publication A07 réelle ou fictive du flux, avec ses rangs (facts.latest). null : aucune. */
export function latestBtcFlow(feed: MeoCollection): BtcFlow | null {
  if (feed.kind !== "connected" && feed.kind !== "demo") return null;
  let best: BtcFlow | null = null;
  for (const raw of feed.originals) {
    if (!raw.includes("-A07\"")) continue;
    let pub: any;
    try { pub = JSON.parse(raw); } catch { continue; }
    const latest = pub?.facts?.latest;
    if (typeof pub?.report_id !== "string" || !pub.report_id.endsWith("-A07") || !latest?.ranks) continue;
    const sliceId = String(pub.slice_id ?? "");
    if (!best || sliceId > best.sliceId)
      best = { sliceId, startNs: String(latest.start_ns), endNs: String(latest.end_ns), reason: latest.reason ?? null, ranks: latest.ranks };
  }
  return best;
}

/** Résumé de flux du dernier état scellé vérifié (le producteur a déjà trié et coupé à 5). */
export function latestSpotFlow(sealed: SealedStates): SpotFlow | null {
  const s = sealed.states.find(x => x.verified && x.flow_summary);
  const f = s?.flow_summary;
  if (!s || !f) return null;
  return { bucketMs: s.bucket_start_ms, ranked: f.pair_venues_ranked, sentence: f.sentence,
    top: f.highest_volume_change_rank.map(t => ({ pair: t.pair, venue: t.venue, rank: Number(t.volume_change_rank_24h) })) };
}

export const nsToMs = (ns: string) => Number(BigInt(ns) / 1_000_000n);
