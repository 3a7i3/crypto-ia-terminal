"""MEO observers A01, A04, A05, A06 (B02 §4.4 Structure, Activité, Volatilité, Qualité) — MEO-OBS-01 O2, É5 V1.

Pure, deterministic readings of one verified slice. Inputs are the canonical replay report rebuilt by
the MEO-04 memory bridge (``verify_capture`` → ``report_bytes``) and the MEO-03 reading stored with it.
Nothing is fetched, nothing is LIVE, no threshold, detector, score or signal is produced. Every number
is an exact decimal text taken from the replay report, or an exact sum/difference of such texts; a
value that is not proven stays ``None`` with a reason (UNKNOWN is never 0).

Methods (PROBATION, operator GO 2026-12-06 13:30Z on plan MEO-OBS-01 v0.1):
- A01 STRUCT-OHLC-1: per covered 5-minute window, open/high/low/close of the observed 1-minute bars,
  range = high − low, change = close − open, and close-to-close change from the previous covered
  window of the same slice. No break, trend or pattern detector (B02 §4.4: they await calibration).
- A04 ACT-GRID-1M-1: per covered window, trades and volume, trades per 1-minute bar on the fixed
  grid of the source engine, minutes without trade, busiest minute, mean trades per minute (exact /5).
- A05 VOL-RV-1M-1 (operator GO 2026-12-06 22:01Z, plan É5 v0.1 D1): close of each OBSERVED 1-minute bar
  of the covered windows; simple return r = (p1 − p0) / p0 only between two adjacent OBSERVED minutes
  (no fill, an empty or missing minute breaks the series); realized variance = Σ r² per window and over
  the contiguous covered windows of the slice. Returns are exact fractions; every published quotient is
  rounded once to 12 decimals, ROUND_HALF_EVEN (B02 §4.4 publication rounding). No log, no square root,
  no annualisation, no threshold: B02 keeps log-return volatility UNKNOWN until its series is qualified.
- A06 QUAL-SLICE-1: capture status, transport and trade-id coverage, window statuses and exclusions,
  side coverage, time basis and admission, as recorded by the capture and the replay.
"""

from __future__ import annotations

from fractions import Fraction
from decimal import (
    Clamped,
    Context,
    Decimal,
    DivisionByZero,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
    Subnormal,
    Underflow,
    localcontext,
)

_EXACT = Context(prec=1000, Emax=999999, Emin=-999999, rounding="ROUND_HALF_EVEN", capitals=1, clamp=0, flags=[],
                 traps=[Inexact, Rounded, InvalidOperation, DivisionByZero, Overflow, Underflow, Subnormal, Clamped])

METHODS = {
    "A01": {"id": "STRUCT-OHLC-1", "version": "1", "family": "STRUCTURE", "name": "Prix et structure"},
    "A02": {"id": "DESALIGN-1", "version": "1", "family": "FLOW", "name": "Flux transactionnel"},
    "A04": {"id": "ACT-GRID-1M-1", "version": "1", "family": "ACTIVITY", "name": "Activité"},
    "A05": {"id": "VOL-RV-1M-1", "version": "1", "family": "VOLATILITY", "name": "Volatilité"},
    "A06": {"id": "QUAL-SLICE-1", "version": "1", "family": "QUALITY", "name": "Qualité des données"},
}
WINDOW_MINUTES = 5


def _text(value: Decimal) -> str:
    """Exact decimal text, as the source engine writes it (``format(value, "f")``)."""
    out = format(value, "f")
    return "0" if out.lstrip("-").strip("0.") == "" else out


def _dec(text) -> Decimal:
    if not isinstance(text, str):
        raise TypeError("DECIMAL_TEXT_REQUIRED")
    return Decimal(text)


def live_windows(report: dict, reading: dict) -> list[tuple[dict, dict]]:
    """(source window, read window) pairs kept by the reporter: after the subscription, in order."""
    by_start = {w["start_ns"]: w for w in report.get("windows") or []}
    out = []
    for r in reading.get("windows") or []:
        if r.get("exclusion_reason") in (None, "TRANSPORT_NOT_CONTINUOUS", "NOT_COVERED"):
            src = by_start.get(r["start_ns"])
            if src is not None:
                out.append((src, r))
    return out


def structure(report: dict, reading: dict) -> dict:
    """A01 STRUCT-OHLC-1."""
    rows, prev_close = [], None
    with localcontext(_EXACT):
        for src, _r in live_windows(report, reading):
            row = {"start_ns": src["start_ns"], "end_ns": src["end_ns"], "status": src["status"]}
            bars = [b for b in src.get("bars") or [] if b.get("status") == "OBSERVED"]
            if src["status"] != "COVERED" or not bars:
                row.update(open=None, high=None, low=None, close=None, range=None, change=None,
                           change_from_previous_close=None,
                           reason="WINDOW_NOT_COVERED" if src["status"] != "COVERED" else "NO_TRADE_IN_WINDOW")
                rows.append(row)
                prev_close = None  # never compare across a hole
                continue
            # High and low keep the source text of the bar that holds them (no re-formatting).
            hi_text = max((b["high"] for b in bars), key=_dec)
            lo_text = min((b["low"] for b in bars), key=_dec)
            o, c, hi, lo = _dec(bars[0]["open"]), _dec(bars[-1]["close"]), _dec(hi_text), _dec(lo_text)
            row.update(open=bars[0]["open"], high=hi_text, low=lo_text, close=bars[-1]["close"],
                       range=_text(hi - lo), change=_text(c - o),
                       change_from_previous_close=None if prev_close is None else _text(c - prev_close),
                       reason=None if prev_close is not None else "NO_PREVIOUS_COVERED_WINDOW")
            rows.append(row)
            prev_close = c
    return {"method": METHODS["A01"], "windows": rows}


def activity(report: dict, reading: dict) -> dict:
    """A04 ACT-GRID-1M-1."""
    rows = []
    with localcontext(_EXACT):
        for src, _r in live_windows(report, reading):
            row = {"start_ns": src["start_ns"], "end_ns": src["end_ns"], "status": src["status"]}
            if src["status"] != "COVERED" or not src.get("totals"):
                row.update(trade_count=None, volume_base=None, trades_per_minute=None, minutes_without_trade=None,
                           busiest_minute_trades=None, mean_trades_per_minute=None, reason="WINDOW_NOT_COVERED")
                rows.append(row)
                continue
            per_minute = [b.get("trade_count") for b in src.get("bars") or []]
            if len(per_minute) != WINDOW_MINUTES or any(type(n) is not int for n in per_minute):
                row.update(trade_count=src["totals"]["trade_count"], volume_base=src["totals"]["volume_base"],
                           trades_per_minute=None, minutes_without_trade=None, busiest_minute_trades=None,
                           mean_trades_per_minute=None, reason="MINUTE_GRID_INCOMPLETE")
                rows.append(row)
                continue
            total = src["totals"]["trade_count"]
            row.update(trade_count=total, volume_base=src["totals"]["volume_base"], trades_per_minute=per_minute,
                       minutes_without_trade=sum(1 for n in per_minute if n == 0),
                       busiest_minute_trades=max(per_minute),
                       mean_trades_per_minute=_text(Decimal(total) / Decimal(WINDOW_MINUTES)), reason=None)
            rows.append(row)
    return {"method": METHODS["A04"], "windows": rows}


PUBLICATION_DECIMALS = 12


def _rounded(q: Fraction) -> str:
    """One publication rounding of an exact quotient: 12 decimals, ties to even (Python ``round``)."""
    n = round(q * 10 ** PUBLICATION_DECIMALS)
    with localcontext(_EXACT):
        return _text(Decimal(n).scaleb(-PUBLICATION_DECIMALS).normalize())


def _returns(bars: list) -> tuple[list[Fraction], int]:
    """Simple returns between adjacent OBSERVED minutes of ``bars`` (in order), and the count of
    adjacent minute pairs where a return could not be formed (one side empty, missing or not adjacent)."""
    out, broken = [], 0
    for prev, cur in zip(bars, bars[1:]):
        adjacent = str(prev.get("end_ns")) == str(cur.get("start_ns"))
        ok = adjacent and prev.get("status") == "OBSERVED" and cur.get("status") == "OBSERVED" \
            and isinstance(prev.get("close"), str) and isinstance(cur.get("close"), str)
        if not ok:
            broken += 1
            continue
        p0, p1 = Fraction(_dec(prev["close"])), Fraction(_dec(cur["close"]))
        if p0 <= 0:
            broken += 1
            continue
        out.append((p1 - p0) / p0)
    return out, broken


def _variance_row(rets: list[Fraction], broken: int) -> dict:
    if not rets:
        return {"returns": [], "return_count": 0, "broken_pairs": broken, "realized_variance": None,
                "max_abs_return": None, "reason": "NO_ADJACENT_OBSERVED_MINUTES"}
    return {"returns": [_rounded(r) for r in rets], "return_count": len(rets), "broken_pairs": broken,
            "realized_variance": _rounded(sum((r * r for r in rets), Fraction(0))),
            "max_abs_return": _rounded(max(abs(r) for r in rets)), "reason": None}


def volatility(report: dict, reading: dict) -> dict:
    """A05 VOL-RV-1M-1: per covered window, then over each run of contiguous covered windows."""
    rows, runs, run_bars, run_windows = [], [], [], []

    def close_run():
        if run_bars:
            rets, broken = _returns(run_bars)
            runs.append({"start_ns": run_windows[0]["start_ns"], "end_ns": run_windows[-1]["end_ns"],
                         "windows": len(run_windows)} | _variance_row(rets, broken))
        run_bars.clear()
        run_windows.clear()

    for src, _r in live_windows(report, reading):
        row = {"start_ns": src["start_ns"], "end_ns": src["end_ns"], "status": src["status"]}
        bars = list(src.get("bars") or [])
        if src["status"] != "COVERED" or len(bars) != WINDOW_MINUTES:
            row.update(returns=[], return_count=None, broken_pairs=None, realized_variance=None, max_abs_return=None,
                       reason="WINDOW_NOT_COVERED" if src["status"] != "COVERED" else "MINUTE_GRID_INCOMPLETE")
            rows.append(row)
            close_run()  # never chain returns across a hole
            continue
        rets, broken = _returns(bars)
        row.update(_variance_row(rets, broken))
        rows.append(row)
        if run_windows and str(run_windows[-1]["end_ns"]) != str(src["start_ns"]):
            close_run()
        run_windows.append(src)
        run_bars.extend(bars)
    close_run()
    return {"method": METHODS["A05"], "windows": rows, "runs": runs}


def quality(report: dict | None, reading: dict | None, capture: dict, failure: str | None) -> dict:
    """A06 QUAL-SLICE-1. Also produced when nothing could be read (then it says why)."""
    out = {"method": METHODS["A06"],
           "capture": {k: capture.get(k) for k in ("status", "stop_code", "frames", "exit_code")},
           "failure": failure}
    if report is None or reading is None:
        out.update(state="NOT_AVAILABLE", reason_codes=[failure or "READING_ABSENT"])
        return out
    cov = report.get("trade_coverage") or {}
    transport = report.get("transport_continuity") or {}
    statuses, exclusions, side = {}, {}, []
    for r in reading.get("windows") or []:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
        key = r.get("exclusion_reason") or "KEPT"
        exclusions[key] = exclusions.get(key, 0) + 1
    for src, _r in live_windows(report, reading):
        sc = src.get("side_coverage")
        side.append({"start_ns": src["start_ns"],
                     "known_count": sc["known_count"] if sc else None, "total_count": sc["total_count"] if sc else None})
    q = reading.get("quality") or {}
    out.update(
        state=q.get("state"), reason_codes=list(q.get("reason_codes") or []),
        time_basis=reading.get("time_basis"), admission=(reading.get("admission") or {}).get("instrument_admission"),
        transport_spans=len(transport.get("spans_ns") or []), transport_ended_by=transport.get("ended_by"),
        trade_coverage={k: cov.get(k) for k in ("state", "runs", "id_gaps_count", "missing_ids_total",
                                                "time_inversions")}
        | {"ambiguous_spans": len(cov.get("ambiguous_spans_ns") or [])},
        ledger={k: (report.get("ledger") or {}).get(k) for k in ("accepted", "duplicates", "conflicts_count",
                                                                   "counted_in_bars")},
        window_statuses=dict(sorted(statuses.items())), window_exclusions=dict(sorted(exclusions.items())),
        side_coverage=side,
    )
    return out
