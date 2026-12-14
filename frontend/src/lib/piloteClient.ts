// PILOTE-01 — client GET de l'état PAPER du Pilote (MDL-PAPER-0x) (pilote-state/1).
// Aucune valeur n'est recalculée ici : equity, PnL et frais viennent du ledger PAPER (project()).
// Toute réponse autre qu'un 200 au contrat exact est « indisponible » avec un code, jamais un portefeuille vide.
import { useEffect, useState } from "react";

export const PILOTE_ENDPOINT = "/api/operator/v1/pilote/state";
export const PILOTE_TIMEOUT_MS = 5_000;
export const PILOTE_REFRESH_MS = 60_000;

export type PiloteCandle = { ts_ms: number; open: number; high: number; low: number; close: number };
export type PiloteOrder = {
  order_id: string; trade_id?: string; ts_ms: number; side: "BUY" | "SELL"; intent: string;
  decision_id?: string; paper_epoch_id?: string; principal?: number; stop?: number; target?: number; estimated_loss_usd?: number;
  price: number; fee?: number; position_side: "LONG" | "SHORT" | null; strategy?: string; reason?: string; symbol?: string | null;
};
export type PilotePosition = { exchange?: string;
  trade_id: string; symbol?: string | null; strategy: string; side: "LONG" | "SHORT"; entry: number; stop: number; target: number;
  principal: number; unrealized: number | null; opened_ms: number; expires_ms: number; risk_pct: number;
  group?: string; add_no?: number;
};
export type PiloteStrategy = {
  closed_trades: number; win_rate: number | null; avg_r: number | null; pnl: number; open: number; engaged: number;
  last_decision: { as_of_ms: number; action: string; refused: string | null; entry_sha256: string } | null;
};
export type PiloteTrade = { exchange?: string;
  trade_id: string; symbol?: string | null; strategy: string; side: "LONG" | "SHORT"; opened_ms: number; closed_ms: number;
  entry: number; exit: number; principal?: number; pnl: number; exit_reason: string;
  group?: string; add_no?: number; decision_entry_sha256?: string;
};
export type PilotePending = { exchange?: string;
  order_id: string; symbol?: string | null; strategy: string; side: "LONG" | "SHORT"; limit: number; stop: number; target: number;
  principal: number; placed_ms: number; expires_ms: number; reprices: number; max_reprices: number; add_no: number;
};
export type PiloteCancelled = { exchange?: string;
  order_id: string; symbol?: string | null; strategy: string; side: "LONG" | "SHORT"; placed_ms: number; cancelled_ms: number;
  limit: number; mark: number; reprices: number; reason: string; add_no: number; decision_entry_sha256?: string;
};
export type PiloteState = {
  schema: "pilote-state/1"; paper_epoch_id: string; nature: "PAPER"; execution_authority: false;
  symbol: string; universe?: string[];
  roster?: { roster_sha256: string; benched: [string, string][]; pairs: Record<string, Record<string, string>> } | null;
  guards?: {
    stale_data: { max_age_h: number | null; stale_symbols: Record<string, number | null>; refused: number };
    daily_loss: { limit_pct: number; equity_guard: boolean; day_start_equity: number | null; loss_pct: number | null; blocked: boolean; refused: number };
    risk_budget: { limit_pct: number | null; used_pct: number | null; refused: number };
  }; marks?: Record<string, number> | null; candles_symbol?: string; as_of_ms: number | null; written_ms?: number; mark_price: number | null;
  capital: {
    initial: number; equity: number | null; cash: number; engaged: number; realized_pnl: number; fees_paid: number;
    roi_pct: number | null; drawdown_pct: number | null; max_drawdown_pct: number; reserved_orders?: number;
  };
  risk: { mode: string; floor_pct: number; ceiling_pct: number; last_used_pct: number | null; max_open: number };
  equity_curve: [number, number][];
  positions: PilotePosition[];
  strategies: Record<string, PiloteStrategy>;
  closed_trades: PiloteTrade[];
  refused_entries: Record<string, number>;
  meo_status: string;
  entry_mode?: string;
  pending_orders?: PilotePending[];
  cancelled_orders?: PiloteCancelled[];
  candles_1h?: PiloteCandle[];
  recent_orders?: PiloteOrder[];
};
export type PiloteRead =
  | { kind: "loading" }
  | { kind: "connected"; state: PiloteState }
  | { kind: "unavailable"; code: string };

export function validPiloteState(v: unknown): v is PiloteState {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return false;
  const d = v as Record<string, unknown>;
  const c = d.capital as Record<string, unknown> | undefined;
  return d.schema === "pilote-state/1" && d.nature === "PAPER" && d.execution_authority === false &&
    typeof c === "object" && c !== null && typeof c.initial === "number" &&
    Array.isArray(d.equity_curve) && Array.isArray(d.positions) && Array.isArray(d.closed_trades) &&
    typeof d.strategies === "object" && d.strategies !== null && typeof d.risk === "object" && d.risk !== null;
}

export async function fetchPilote(signal?: AbortSignal): Promise<PiloteRead> {
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort, { once: true });
  const timer = setTimeout(() => controller.abort(), PILOTE_TIMEOUT_MS);
  try {
    let response: Response;
    try {
      response = await fetch(PILOTE_ENDPOINT, { method: "GET", cache: "no-store", signal: controller.signal,
        headers: { Accept: "application/json" } });
    } catch {
      return { kind: "unavailable", code: controller.signal.aborted ? "TIMEOUT" : "NETWORK" };
    }
    let body: unknown;
    try { body = await response.json(); } catch { return { kind: "unavailable", code: "INVALID_JSON" }; }
    if (response.status !== 200) {
      const code = (body as { error_code?: unknown } | null)?.error_code;
      return { kind: "unavailable", code: typeof code === "string" ? code : `HTTP_${response.status}` };
    }
    return validPiloteState(body) ? { kind: "connected", state: body } : { kind: "unavailable", code: "CONTRACT_INVALID" };
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}

export function usePilote(): PiloteRead {
  const [read, setRead] = useState<PiloteRead>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      const next = await fetchPilote(controller.signal);
      if (controller.signal.aborted) return;
      setRead(next);
      timer = setTimeout(load, PILOTE_REFRESH_MS);
    };
    void load();
    return () => { controller.abort(); if (timer) clearTimeout(timer); };
  }, []);
  return read;
}
