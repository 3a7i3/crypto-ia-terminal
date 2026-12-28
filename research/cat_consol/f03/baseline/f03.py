"""F03-A. Offline, one manifest per series. No network or live decisions."""

import gzip
import hashlib
import io
import json
import re
import sys
import zlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction as Q
from pathlib import Path
from statistics import median

VERSION = "F03-A/1.0"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fmt(q):
    if q is None:
        return None
    n = round(q * 10000)
    return ("-" if n < 0 else "") + f"{abs(n) // 10000}.{abs(n) % 10000:04d}"


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, default=str)


def load_hour(root, m, hour):
    """Read exactly the bytes hashed. Quarantine the hour on unattributable damage."""
    symbol = m["symbol"]
    key = str(hour * 1000)
    path = root / symbol / (key + ".jsonl.gz")
    if path.resolve().parent != root.resolve() / symbol:
        raise ValueError("archive outside series directory")
    info = dict(file=str(path), errors=[], sha256=None, status=None)
    groups = defaultdict(list)
    try:
        if path.stat().st_size > 128 * 1024**2:
            info.update(status="ARCHIVE_CORRUPT", errors=["compressed size limit"])
            return groups, info
        data = path.read_bytes()
    except FileNotFoundError:
        info["status"] = "ARCHIVE_MISSING"
        return groups, info
    info["sha256"] = digest(data)
    expected = m.get("sha256", {}).get(key)
    try:
        if expected is not None and expected != info["sha256"]:
            raise ValueError("hash mismatch")
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            raw = stream.read(256 * 1024**2 + 1)
        if len(raw) > 256 * 1024**2:
            raise ValueError("expanded size limit")
        lines = raw.splitlines()
        del raw
        head = json.loads(lines[0])
        if not isinstance(head, dict) or (
            head.get("schema"),
            head.get("symbol"),
            head.get("hour_ms"),
        ) != ("market-books/1", symbol, hour * 1000):
            raise ValueError("header")
    except (OSError, EOFError, zlib.error, ValueError, IndexError) as exc:
        info.update(status="ARCHIVE_CORRUPT", errors=[str(exc)])
        return groups, info
    last_marker = -1
    for i, line in enumerate(lines[1:], 2):
        try:
            r = json.loads(line, parse_float=Decimal, parse_constant=Decimal)
            if isinstance(r, dict) and r == head:
                info.setdefault("restart_headers", []).append(i)
                raise ValueError
            if not isinstance(r, list) or not r:
                raise ValueError
            k = r[0]
            if k == "t" and len(r) == 7:
                continue
            if (
                k not in ("b", "x", "o")
                or len(r) != {"b": 13, "o": 4, "x": 5}[k]
                or type(r[1]) is not int
                or not isinstance(r[2], str)
            ):
                raise ValueError
            if not r[2].strip():
                raise ValueError
            if r[2] != m["venue"]:
                continue
            if k != "b":
                if r[3] == "transactions":
                    continue
                if r[3] != "carnet" or r[1] < last_marker:
                    raise ValueError
                last_marker = r[1]
            sec = r[1] // 1000
            if not hour <= sec < hour + 3600:
                raise ValueError
            groups[sec].append((i, r))
        except (ValueError, IndexError, TypeError):
            info["errors"].append(i)
            info["status"] = "ARCHIVE_CORRUPT"
    return groups, info


def prices(b, a, reasons):
    try:
        for x in (b, a):
            if (
                type(x) not in (int, Decimal)
                or not Decimal(x).is_finite()
                or x <= 0
                or abs(Decimal(x).adjusted()) > 100
            ):
                raise ValueError
        b, a = Q(b), Q(a)
    except ValueError:
        reasons.append("BAD_PRICE")
        return None
    if b >= a:
        reasons.append("LOCKED" if b == a else "CROSSED")
        return None
    mid = (b + a) / 2
    return dict(bid=b, ask=a, mid=mid, spread=a - b, spread_bps=10000 * (a - b) / mid)


def minute(rows):
    desc = [r["descriptive"]["spread_bps"] for r in rows if r["descriptive"]]
    ok = [r["eligible"]["spread_bps"] for r in rows if r["eligible"]]
    flags = [r["change"] for r in rows if r["change"] is not None]
    n = len(rows)
    p = sum(r["count"] > 0 for r in rows)
    return dict(
        second=rows[0]["second"],
        expected=n,
        present=p,
        unique=sum(r["count"] == 1 for r in rows),
        valid_prices=len(desc),
        eligible=len(ok),
        presence=Q(p, n),
        coverage=Q(len(ok), n),
        incomplete=len(ok) != n or len(flags) != n,
        excluded=Counter(r["reasons"][0] for r in rows if r["reasons"]),
        possible_pairs=n,
        pairs=len(flags),
        changes=sum(flags),
        change_rate=Q(sum(flags), len(flags)) if flags else None,
        descriptive_bps=fmt(median(desc)) if desc else None,
        eligible_bps=fmt(median(ok)) if ok else None,
    )


def replay(root, m):
    start, end = m["start"], m["end"]
    first = m.get("context_start", start)
    if (
        not all(type(x) is int for x in (first, start, end))
        or not 0 <= first <= start < end
    ):
        raise ValueError("interval")
    if not re.fullmatch("[A-Z0-9]+_USDT", m["symbol"]) or not m["venue"]:
        raise ValueError("series")
    limit = m.get("limit_ms")
    if limit is not None and (
        type(limit) is not int or limit < 0 or not m.get("policy_ref")
    ):
        raise ValueError("undocumented policy")
    known = all(
        isinstance(m.get(k), str) and m[k].strip()
        for k in ("contract", "market", "identity_ref")
    )
    if m.get("initial_proof") is not None and (
        not isinstance(m["initial_proof"], str) or not m["initial_proof"].strip()
    ):
        raise ValueError("initial proof reference")
    if m.get("revision", 1) != 1 and not m.get("parent_id"):
        raise ValueError("missing parent revision")
    epoch = m.get("initial_proof") or None
    state = "OPEN" if epoch else "UNKNOWN_SESSION"
    high = prev = run = None
    rows, files, runs = [], {}, []
    for t in range(first, end):
        hour = t // 3600 * 3600
        if t == first or t == hour:
            groups, info = load_hour(root, m, hour)
            files[hour] = info
            if info["status"]:
                state, epoch, high = "UNKNOWN_SESSION", None, None
        events = groups[t]
        books = [r for _, r in events if r[0] == "b"]
        marks = [(i, r) for i, r in events if r[0] != "b"]
        why = [info["status"]] if info["status"] else []
        if not known or not m["valid_from"] <= t < m["valid_until"]:
            why.append("UNKNOWN_CONTRACT")
            state, epoch, high = "UNKNOWN_SESSION", None, None
        if not why:
            for i, r in marks:
                state = "OPEN" if r[0] == "o" else "CLOSED"
                epoch = f"{hour}/{i}" if state == "OPEN" else None
                high = None
        price = cycle = src = age = None
        if len(books) != 1:
            why.append("DUPLICATE" if books else "MISSING")
        else:
            b = books[0]
            cycle, src = b[1], b[3]
            price = prices(b[4], b[6], why)
        if marks:
            why.append("GAP")
        if state != "OPEN":
            why.append(state)
        if cycle is not None:
            if type(src) is not int or src <= 0:
                why.append("NO_SOURCE_TIME")
                src = None
            else:
                age = cycle - src
                if age < 0:
                    why.append("SOURCE_AHEAD")
                if high is not None and src < high:
                    why.append("SOURCE_REGRESSION")
                if not marks and epoch and age >= 0:
                    high = max(high or 0, src)
            if limit is None:
                why.append("POLICY_UNSET")
            elif age is not None and age > limit:
                why.append("STALE")
        ok = price if not why else None
        row = dict(
            second=t,
            hour=hour,
            lines=[i for i, _ in events],
            count=len(books),
            cycle_ms=cycle,
            source_ms=src,
            age_ms=age,
            available_ms=None,
            epoch=epoch,
            reasons=why,
            descriptive=price,
            eligible=ok,
            change=None,
            delta=None,
            delta_bps=None,
            elapsed_ms=None,
            samples=None,
            span_s=None,
        )
        if ok and prev and prev["epoch"] == epoch:
            old = prev["eligible"]
            diff = ok["mid"] - old["mid"]
            row.update(
                change=int(ok != old),
                delta=diff,
                delta_bps=10000 * diff / old["mid"],
                elapsed_ms=cycle - prev["cycle_ms"],
            )
        if run and row["change"] != 0:
            run.update(right_censored=not bool(ok), end=t)
            if t > start:
                runs.append(run)
            run = None
        if ok:
            if not run:
                run = dict(start=t, left_censored=row["change"] is None)
            row.update(samples=t - run["start"] + 1, span_s=t - run["start"])
        prev = row if ok else None
        if t >= start:
            rows.append(row)
    if run:
        runs.append(dict(run, end=end, right_censored=True))
    minutes = [
        minute(rows[t - start : t - start + 60])
        for t in range((start + 59) // 60 * 60, end - 59, 60)
    ]
    meta = dict(
        version=VERSION,
        manifest=m,
        files=files,
        verdict="INDETERMINATE",
        engine=digest(Path(__file__).read_bytes()),
    )
    meta["id"] = digest(encode(meta).encode())
    for r in rows:
        for key in ("eligible", "descriptive"):
            if r[key]:
                r[key] = dict(r[key], spread_bps=fmt(r[key]["spread_bps"]))
        r["delta_bps"] = fmt(r["delta_bps"])
    return dict(meta=meta, seconds=rows, minutes=minutes, runs=runs)


if __name__ == "__main__":
    _, root, manifest, output = sys.argv
    result = replay(Path(root), json.loads(Path(manifest).read_text()))
    result["meta"]["computed_at"] = datetime.now(timezone.utc).isoformat()
    with open(output, "x") as out:
        print(encode(result), file=out)
