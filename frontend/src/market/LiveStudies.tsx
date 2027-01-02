import React, { useLayoutEffect, useMemo, useRef } from "react";
import type { CandleBlock, Interval } from "./microContract";
import type { HistoryDoc, MicroTape, Source } from "./tape/contract";
import { mountStudies } from "./studies/chart";

type Input = {
  symbol: string;
  candles: CandleBlock;
  interval: Interval;
  venue: string;
  source: Source;
  flow?: MicroTape;
  /** Passé public de l'actif : prix et volume de l'exchange des bougies, avant la collecte des transactions. */
  past?: HistoryDoc;
  interrupted: boolean;
  onInterval: (value: string) => void;
  onSource: (value: string) => void;
  onTrades: (at: number, step: number) => void;
};

const stepMinutes = { "1m": 1, "5m": 5, "15m": 15, "1h": 60 };

/** A candle and an execution window must describe the same UTC bucket. Never
 * borrow another venue's OHLC for a single-venue view, even during reload. */
export function studyInput({ interval, candles, flow, past, source, symbol, interrupted, venue }: Input) {
  const step = stepMinutes[interval],
    ms = step * 60000;
  const tape =
    flow?.symbol === symbol &&
    flow.interval === interval &&
    flow.source === source &&
    flow.step_ms === ms &&
    !flow.late &&
    !interrupted
      ? flow
      : undefined;
  const reference = source === "ALL" ? venue : source;
  const native = reference === venue && candles.step_ms === ms;
  const prices = new Map((native ? candles.rows : []).map((c) => [c.open_ms, c]));
  const trades = new Map((tape?.bars ?? []).map((b) => [b.at, b]));
  // Le passé ne vaut que pour le même exchange et la même durée de bougie : jamais le prix d'un autre exchange.
  const older = new Map(
    (past && past.symbol === symbol && past.interval === interval && past.step_ms === ms && past.price_venue === reference ? past.bars : [])
      .filter((row) => row[1] !== null && row[2] !== null && row[3] !== null && row[4] !== null)
      .map((row) => [row[0], row]),
  );
  const stamps = [...new Set([...prices.keys(), ...trades.keys(), ...older.keys()])].sort((a, b) => a - b);
  const end = stamps.at(-1);
  if (end == null) return { bars: [], step, reference, source };
  // Bound the time axis even when a provider has omitted a long interval.
  const start = Math.max(stamps[0], end - 599 * ms);
  const bars = [];
  for (let t = start; t <= end; t += ms) {
    const candle = prices.get(t),
      row = trades.get(t),
      old = older.get(t);
    const aligned = tape?.reference === reference ? row : undefined;
    const gaps = row?.gaps ?? [];
    const pending = candle?.closed === false;
    const valid = !!row && !pending && !gaps.length && row.buy != null && row.sell != null;
    const a = valid ? row.buy : null,
      b = valid ? row.sell : null;
    // Lecture trouée : ce qui a été lu est montré comme tel, sans entrer dans les indicateurs calculés.
    const read = !!row && !pending && gaps.length > 0 && !!row.count && row.buy != null && row.sell != null;
    const big =
      valid && row.big && row.big[0] >= t && row.big[0] < t + ms ? [row.big[1], row.big[2], row.big[3]] : null;
    // Sans transactions lues : le volume de l'exchange des bougies seul, montré à part, jamais compté dans les indicateurs.
    const single = !valid && !read && !pending ? (candle ? candle.amount_usdt : (old?.[10] ?? null)) : null;
    bars.push({
      t,
      o: candle?.open ?? aligned?.o ?? old?.[1] ?? null,
      h: candle?.high ?? aligned?.h ?? old?.[2] ?? null,
      l: candle?.low ?? aligned?.l ?? old?.[3] ?? null,
      c: candle?.close ?? aligned?.c ?? old?.[4] ?? null,
      pv: single != null && Number.isFinite(single) ? single : null,
      a,
      b,
      v: a == null || b == null ? null : a + b,
      d: a == null || b == null ? null : a - b,
      partial: read ? { a: row.buy!, v: row.buy! + row.sell!, d: row.buy! - row.sell! } : null,
      n: valid ? row.count : null,
      big,
      gaps,
      pending,
      approx: !candle && !!tape && gaps.includes(tape.reference),
      archive: !valid && !gaps.length,
      hasTrades: !!row && !pending,
    });
  }
  return { bars, step, reference, source };
}

export const LiveStudies: React.FC<Input> = (props) => {
  const host = useRef<HTMLDivElement>(null);
  const instance = useRef<ReturnType<typeof mountStudies> | null>(null);
  const { candles, interval, flow, past, source, venue, symbol, interrupted } = props;
  const data = useMemo(() => studyInput(props), [candles, interval, flow, past, source, venue, symbol, interrupted]);
  useLayoutEffect(() => {
    const node = host.current!;
    const chart = mountStudies(node);
    instance.current = chart;
    return () => {
      chart.dispose();
      instance.current = null;
    };
  }, []);
  useLayoutEffect(() => {
    instance.current?.update(data, props);
  });
  return (
    <>
      <div ref={host} className="mk-studies" data-testid="micro-v3" style={{ minWidth: 0 }} />
      {interrupted || flow?.late ? (
        <small role="status">Flux en retard ou interrompu · indicateurs de flux suspendus.</small>
      ) : null}
      {!data.bars.some((row) => row.c != null) && <small role="status">Prix indisponibles sur cette source.</small>}
    </>
  );
};
