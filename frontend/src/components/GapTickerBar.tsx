// 2026-12-09 (lot 4c) — bande fixe en bas de l'app : écarts de prix Kraken / MEXC, façon notifications d'exchange.
// GET seul (meo/spot-overview). Valeurs du producteur (mid_diff_bp) ; la variation affichée est la différence
// entre deux relevés publiés successifs, pour signaler un mouvement, jamais une décision.
import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { fetchSpotOverview, formatSignedBp, type SpotRow } from "../lib/meoSpot";
import { MARKET_HOME_PATH } from "../lib/moduleNavigation";
import { tickerRows } from "../views/MeoSpotOverview";

export const TICKER_REFRESH_MS = 15_000;
type Item = { row: SpotRow; move?: number };

export function GapTickerBar({ load = fetchSpotOverview, refreshMs = TICKER_REFRESH_MS }: {
  load?: typeof fetchSpotOverview; refreshMs?: number;
}) {
  const [items, setItems] = useState<Item[] | null>(null);
  const prev = useRef(new Map<string, number>());
  const lastReceived = useRef<number>();
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      try {
        const data = await load(controller.signal);
        if (controller.signal.aborted) return;
        if (data.received_ms !== lastReceived.current) {
          const before = prev.current;
          const next = new Map<string, number>();
          for (const r of data.rows) if (typeof r.mid_diff_bp === "number") next.set(r.pair, r.mid_diff_bp);
          const moved = data.rows.filter(r => typeof r.mid_diff_bp === "number" && before.has(r.pair)
            && Math.abs((r.mid_diff_bp as number) - (before.get(r.pair) as number)) >= 1);
          const pool = [...new Map([...moved, ...tickerRows(data.rows)].map(r => [r.pair, r])).values()].slice(0, 20);
          setItems(pool.map(row => ({ row, move: before.has(row.pair) && typeof row.mid_diff_bp === "number"
            ? (row.mid_diff_bp as number) - (before.get(row.pair) as number) : undefined })));
          prev.current = next;
          lastReceived.current = data.received_ms;
        }
      } catch { if (!controller.signal.aborted) setItems(null); }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void tick(), refreshMs);
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [load, refreshMs]);

  const chip = (it: Item, k: string, hidden?: boolean) => {
    const d = it.row.mid_diff_bp;
    return <span key={k} className="gap-bar-chip" aria-hidden={hidden || undefined}
      data-tone={d === undefined ? "flat" : d >= 0 ? "up" : "down"}>
      <strong>{it.row.pair}</strong>
      <b>{d === undefined ? "—" : `${formatSignedBp(d)} pb`}</b>
      {it.move !== undefined && Math.abs(it.move) >= 0.05 && <em>{it.move > 0 ? "▲" : "▼"} {formatSignedBp(it.move)}</em>}
      <small>{d === undefined ? "" : d >= 0 ? "MEXC plus cher" : "Kraken plus cher"}</small>
    </span>;
  };
  return createPortal(<div className="gap-bar" data-testid="gap-bar" role="region" aria-label="Écarts de prix Kraken / MEXC">
    <Link className="gap-bar-label" to={MARKET_HOME_PATH}>KRAKEN · MEXC</Link>
    <div className="gap-bar-window">
      {items === null ? <span className="gap-bar-chip is-muted">Écarts indisponibles pour l’instant</span>
        : !items.length ? <span className="gap-bar-chip is-muted">Prix alignés entre Kraken et MEXC</span>
        : <div className="gap-bar-track" style={{ "--ticker-s": `${Math.max(25, items.length * 5)}s` } as React.CSSProperties}>
          {items.map(it => chip(it, it.row.pair))}{items.map(it => chip(it, `d-${it.row.pair}`, true))}
        </div>}
    </div>
  </div>, document.body);
}
