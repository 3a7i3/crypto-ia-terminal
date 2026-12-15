"""MDL-1 — figer un dataset réel pour le Market Decision Lab. Autonome : bibliothèque standard seule.

    python3 mdl_collect.py candles --out ~/mdl/datasets            # bougies publiques Kraken BTC/USDT 1h/4h/1d
    python3 mdl_collect.py universe --out ~/mdl/datasets/universe  # toutes les paires USDT comparables MEO
    python3 mdl_collect.py archive-states --src /var/lib/cat-meo-overview/states --dst ~/mdl/archive/meo-states

candles : GET public Kraken /0/public/OHLC (aucune clé, aucune écriture exchange). Seules les bougies closes
au moment de la requête sont gardées. Sortie = decision-lab-candles/1 + empreinte, jamais réécrite.
archive-states : copie write-once des états MEO scellés dont l'empreinte correspond au ledger du producteur
(le producteur les purge à 7 jours) ; ledger d'archive propre. Un état faux n'est jamais copié.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

KRAKEN_OHLC = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={minutes}"
TIMEFRAMES = {"1h": 60, "4h": 240, "1d": 1440}
SCHEMA = "decision-lab-candles/1"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_once(path: Path, data: bytes) -> bool:
    if path.exists():
        return False
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def parse_ohlc(payload: dict, minutes: int, now_s: int) -> list:
    """Kraken OHLC → bougies closes, chronologiques. Ligne = [time, open, high, low, close, vwap, volume, count]."""
    if payload.get("error"):
        raise RuntimeError("Kraken : " + ",".join(payload["error"]))
    result = payload.get("result") or {}
    series = [v for k, v in result.items() if k != "last"]
    if len(series) != 1:
        raise RuntimeError("réponse Kraken inattendue")
    rows = []
    for r in series[0]:
        t = int(r[0])
        if t + minutes * 60 > now_s:
            continue  # bougie encore ouverte : jamais figée
        rows.append(
            {
                "ts_ms": t * 1000,
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[6]),
                "vwap": float(r[5]),
                "trades": int(r[7]),
            }
        )
    rows.sort(key=lambda x: x["ts_ms"])
    return rows


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "cat-mdl-collect/1"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def cmd_candles(out: Path, pair: str, symbol: str, fetch=_get, now_s=None) -> Path:
    now_s = int(now_s if now_s is not None else time.time())
    tfs = {}
    for tf, minutes in TIMEFRAMES.items():
        tfs[tf] = parse_ohlc(
            fetch(KRAKEN_OHLC.format(pair=pair, minutes=minutes)), minutes, now_s
        )
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now_s))
    doc = {
        "schema": SCHEMA,
        "symbol": symbol,
        "source": "KRAKEN_PUBLIC_OHLC",
        "provenance": f"GET /0/public/OHLC pair={pair} at {stamp}, closed candles only",
        "fetched_at_s": now_s,
        "timeframes": tfs,
    }
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"candles-kraken-{pair.lower()}-{stamp}.json"
    if not _write_once(path, data):
        raise RuntimeError(f"existe déjà : {path}")
    (out / (path.name + ".sha256")).write_text(f"{_sha(data)}  {path.name}\n")
    counts = {tf: len(r) for tf, r in tfs.items()}
    print(f"MDL-CANDLES-OK {path} sha256={_sha(data)} {json.dumps(counts)}")
    return path


def universe_pairs(overview: dict, quote: str = "USDT") -> list:
    """Paires comparables MEO (Kraken×MEXC, gap_bp présent) cotées en `quote`, triées."""
    out = []
    for row in overview.get("rows") or []:
        pair = row.get("pair", "")
        if "gap_bp" not in row or "/" not in pair:
            continue
        _base, q = pair.split("/")
        if q == quote:
            out.append(pair)
    return sorted(set(out))


def kraken_pair(pair: str) -> str:
    base, quote = pair.split("/")
    return {"BTC": "XBT", "DOGE": "XDG"}.get(base, base) + quote


def cmd_universe(
    overview_path: Path, out: Path, quote="USDT", fetch=_get, now_s=None, pause_s=1.0
) -> dict:
    """Bougies Kraken 1h/4h/1d pour chaque paire de l'univers comparable MEO + manifeste daté.

    Une paire en échec est notée (raison) et n'arrête pas les autres : UNKNOWN ≠ absent."""
    overview = json.loads(Path(overview_path).read_bytes())
    pairs = universe_pairs(overview, quote)
    now_s = int(now_s if now_s is not None else time.time())
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now_s))
    run = out / stamp
    run.mkdir(parents=True, exist_ok=False)
    files, failed = {}, {}
    for i, pair in enumerate(pairs):
        if i and pause_s:
            time.sleep(pause_s)  # API publique Kraken : on reste sous la limite
        try:
            path = cmd_candles(run, kraken_pair(pair), pair, fetch, now_s)
            files[pair] = path.name
        except Exception as exc:  # noqa: BLE001 — la raison est gardée dans le manifeste
            failed[pair] = str(exc)[:200]
    manifest = {
        "schema": "decision-lab-universe/1",
        "source": "MEO overview comparable Kraken×MEXC, quote " + quote,
        "overview_received_ms": overview.get("received_ms"),
        "fetched_at_s": now_s,
        "pairs": pairs,
        "files": files,
        "failed": failed,
    }
    (run / "universe.json").write_text(json.dumps(manifest, sort_keys=True, indent=1))
    print(
        f"MDL-UNIVERSE-OK {run} pairs={len(pairs)} ok={len(files)} failed={len(failed)}"
    )
    return manifest


MEXC_KLINES = "https://api.mexc.com/api/v3/klines?symbol={symbol}&interval={interval}&startTime={start}&endTime={end}&limit=500"
MEXC_INTERVALS = {"1h": ("60m", 60), "4h": ("4h", 240), "1d": ("1d", 1440)}


def parse_mexc(rows: list, minutes: int, now_s: int) -> list:
    """MEXC klines → bougies closes. Ligne = [openTime, open, high, low, close, volume, closeTime, quoteVolume]."""
    out = []
    for r in rows:
        t = int(r[0]) // 1000
        if t + minutes * 60 > now_s:
            continue
        out.append(
            {
                "ts_ms": t * 1000,
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[5]),
            }
        )
    return out


def mexc_history(pair: str, days: int, fetch=_get, now_s=None, pause_s=0.2) -> dict:
    """Historique long d'une paire (MEXC public, sans clé), tranches de 500 bougies dans le temps."""
    now_s = int(now_s if now_s is not None else time.time())
    symbol = pair.replace("/", "")
    since_ms = (now_s - days * 86_400) * 1000
    tfs = {}
    for tf, (interval, minutes) in MEXC_INTERVALS.items():
        # MEXC plafonne une page à 500 bougies et ignore endTime seul : on avance par tranches [start, end].
        rows, start, step = {}, since_ms, minutes * 60_000
        while start < now_s * 1000:
            end = min(start + 500 * step - 1, now_s * 1000)
            page = fetch(
                MEXC_KLINES.format(
                    symbol=symbol, interval=interval, start=start, end=end
                )
            )
            if isinstance(page, list):
                for c in parse_mexc(page, minutes, now_s):
                    if c["ts_ms"] >= since_ms:
                        rows[c["ts_ms"]] = c
            start = end + 1
            if pause_s:
                time.sleep(pause_s)
        tfs[tf] = [rows[k] for k in sorted(rows)]
    return tfs


def cmd_history(
    overview_path: Path,
    out: Path,
    days=365,
    quote="USDT",
    fetch=_get,
    now_s=None,
    pause_s=0.2,
):
    """Chantier 5 : historique long (MEXC public) de chaque paire de l'univers comparable MEO."""
    overview = json.loads(Path(overview_path).read_bytes())
    pairs = universe_pairs(overview, quote)
    now_s = int(now_s if now_s is not None else time.time())
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now_s))
    run = out / f"history-{stamp}"
    run.mkdir(parents=True, exist_ok=False)
    files, failed = {}, {}
    for pair in pairs:
        try:
            tfs = mexc_history(pair, days, fetch, now_s, pause_s)
            if not tfs.get("1h"):
                raise RuntimeError("aucune bougie 1h")
            doc = {
                "schema": SCHEMA,
                "symbol": pair,
                "source": "MEXC_PUBLIC_KLINES",
                "provenance": f"GET /api/v3/klines symbol={pair.replace('/', '')} {days} d at {stamp}, closed candles only",
                "fetched_at_s": now_s,
                "timeframes": tfs,
            }
            data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
            name = f"candles-mexc-{pair.replace('/', '').lower()}-{stamp}.json"
            _write_once(run / name, data)
            (run / (name + ".sha256")).write_text(f"{_sha(data)}  {name}\n")
            files[pair] = {"file": name, "sha256": _sha(data), "n_1h": len(tfs["1h"])}
        except Exception as exc:  # noqa: BLE001 — raison gardée dans le manifeste
            failed[pair] = str(exc)[:200]
    manifest = {
        "schema": "decision-lab-history/1",
        "source": "MEXC_PUBLIC_KLINES",
        "days": days,
        "fetched_at_s": now_s,
        "pairs": pairs,
        "files": files,
        "failed": failed,
    }
    (run / "history.json").write_text(json.dumps(manifest, sort_keys=True, indent=1))
    print(
        f"MDL-HISTORY-OK {run} pairs={len(pairs)} ok={len(files)} failed={len(failed)}"
    )
    return manifest


# Statuts d'actualisation de l'archive (MKT-01B-A2-R1 A01). « OK »/« UP_TO_DATE » gardent la ligne historique
# MDL-ARCHIVE-OK ; tout autre statut l'écrit MDL-ARCHIVE-DEGRADED. Le statut décrit la copie, jamais la validité
# du contexte utilisé par une décision (celle-ci est jugée par inputs._meo_at et journalisée dans la décision).
ARCHIVE_PUBLISH_MARGIN_MS = 1_000  # archived_ms = heure de fin des copies + marge, vérifiée après publication
ARCHIVE_EXIT = {"OK": 0, "UP_TO_DATE": 0, "SOURCE_ABSENT": 3, "INTEGRITY_ERROR": 4, "PARTIAL": 5, "LOCKED": 6}


def _valid_entry(e) -> bool:
    """Même contrôle que inputs._entry_problem (ce script reste autonome, sans import du dépôt)."""
    if not isinstance(e, dict):
        return False
    b, f, h = e.get("bucket_start_ms"), e.get("file"), e.get("sha256")
    if not isinstance(b, int) or isinstance(b, bool) or b < 0:
        return False
    if not isinstance(h, str) or len(h) != 64 or not set(h) <= set("0123456789abcdef"):
        return False
    if not isinstance(f, str) or not f or "\\" in f or "\x00" in f or not f.endswith(".json"):
        return False
    return not Path(f).is_absolute() and all(x not in ("..", ".", "") for x in f.split("/"))


def _read_ledger(path: Path):
    """Lignes valides et nombre de lignes refusées (tronquée par une interruption, mal typée, chemin hors racine)."""
    good, bad = [], 0
    if not path.exists():
        return good, bad
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            e = None
        if _valid_entry(e):
            good.append(e)
        else:
            bad += 1
    return good, bad


def _archive_status(st: dict, source_present: bool) -> str:
    if not source_present:
        return "SOURCE_ABSENT"
    if st["sha_mismatch"] or st["repaired"] or st["archive_missing"] or st["archive_corrupt"]:
        return "INTEGRITY_ERROR"
    if st["missing"] or st["ledger_invalid_lines"] or st["source_invalid_lines"]:
        return "PARTIAL"
    return "OK" if st["copied"] else "UP_TO_DATE"


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _quarantine(dst: Path, d: Path, stamp: int) -> str:
    q = dst / ".quarantine"
    q.mkdir(exist_ok=True)
    target = q / f"{d.name}.{stamp}"
    os.replace(d, target)
    return str(target.relative_to(dst))


def cmd_archive(src: Path, dst: Path, *, now_ms=None, lock_timeout_s: float = 120.0, clock=_now_ms) -> dict:
    """Copie write-once des états dont le sha correspond au ledger source ; ledger d'archive en ajout seul.

    Sérialisée par un verrou (dst/.archive.lock) : le tick (A2) et la minuterie historique de HH:07 peuvent
    s'exécuter en même temps sans écrire deux fois une ligne. Copie atomique (temporaire, fsync, rename).

    Intégrité de l'existant (R-A2-01) : chaque état déjà inscrit est relu. Absent ou faux, il rend le statut
    INTEGRITY_ERROR (jamais UP_TO_DATE) ; s'il est encore disponible et juste à la source, il est restauré, la
    version fausse est gardée en quarantaine et chaque réparation est écrite dans dst/repairs.jsonl.

    Disponibilité (R-A2-02) : archived_ms est pris APRÈS la copie et le fsync de tous les fichiers, puis le
    registre est réécrit atomiquement ; si l'horloge a dépassé archived_ms avant la fin de l'écriture, la valeur
    est relevée et le registre réécrit. archived_ms n'est donc jamais antérieur à la visibilité de la ligne."""
    import fcntl

    dst.mkdir(parents=True, exist_ok=True)
    st = {"copied": 0, "already": 0, "missing": 0, "sha_mismatch": 0, "repaired": 0,
          "archive_missing": 0, "archive_corrupt": 0, "restored": 0,
          "ledger_invalid_lines": 0, "source_invalid_lines": 0}
    with (dst / ".archive.lock").open("a") as lk:
        deadline = time.monotonic() + lock_timeout_s
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    st["status"] = "LOCKED"
                    print(f"MDL-ARCHIVE-DEGRADED status=LOCKED {json.dumps(st, sort_keys=True)}")
                    return st
                time.sleep(0.2)
        ledger = src / "ledger.jsonl"
        source_present = ledger.exists()
        entries, st["source_invalid_lines"] = _read_ledger(ledger)
        src_by_file = {e["file"]: e for e in entries}
        out_ledger = dst / "ledger.jsonl"
        known_entries, st["ledger_invalid_lines"] = _read_ledger(out_ledger)
        known = {e["file"] for e in known_entries}
        stamp = _now_ms() if now_ms is None else now_ms  # nommage des quarantaines seulement
        repairs = []

        def put(d: Path, data: bytes):
            d.parent.mkdir(parents=True, exist_ok=True)
            tmp = d.with_name(d.name + ".tmp")
            with tmp.open("wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, d)

        # 1. Intégrité de ce qui est déjà inscrit (R-A2-01).
        for e in known_entries:
            d = dst / e["file"]
            try:
                ok = d.is_file() and _sha(d.read_bytes()) == e["sha256"]
            except OSError:
                ok = False
            if ok:
                continue
            kind = "archive_corrupt" if d.exists() else "archive_missing"
            st[kind] += 1
            rec = {"file": e["file"], "bucket_start_ms": e["bucket_start_ms"], "found": kind.upper(),
                   "expected_sha256": e["sha256"]}
            if d.exists():
                rec["quarantine"] = _quarantine(dst, d, stamp)
            se = src_by_file.get(e["file"])
            s = src / e["file"]
            if se is not None and se["sha256"] == e["sha256"] and s.is_file() and _sha(s.read_bytes()) == e["sha256"]:
                put(d, s.read_bytes())
                st["restored"] += 1
                rec["action"] = "RESTORED_FROM_SOURCE"
            else:
                rec["action"] = "UNRECOVERABLE"  # la ligne de registre reste : la perte est visible, jamais effacée
            repairs.append(rec)

        # 2. Nouveaux états.
        new_entries = []
        for e in sorted(entries, key=lambda x: x["bucket_start_ms"]):
            if e["file"] in known:
                st["already"] += 1
                continue
            s = src / e["file"]
            if not s.is_file():
                st["missing"] += 1
                continue
            data = s.read_bytes()
            if _sha(data) != e["sha256"]:
                st["sha_mismatch"] += 1
                continue
            d = dst / e["file"]
            if d.exists() and (not d.is_file() or _sha(d.read_bytes()) != e["sha256"]):
                repairs.append({"file": e["file"], "bucket_start_ms": e["bucket_start_ms"],
                                "found": "UNLISTED_COPY_CORRUPT", "expected_sha256": e["sha256"],
                                "quarantine": _quarantine(dst, d, stamp), "action": "RECOPIED"})
                st["repaired"] += 1
            if not d.exists():
                put(d, data)
            if _sha(d.read_bytes()) != e["sha256"]:
                raise RuntimeError(f"copie altérée : {d}")
            new_entries.append(e)
            known.add(e["file"])
            st["copied"] += 1
        _fsync_dir(dst)

        # 3. Registre : archived_ms pris après les copies, jamais antérieur à la visibilité de la ligne (R-A2-02).
        if new_entries:
            old = out_ledger.read_bytes() if out_ledger.exists() else b""
            if old and not old.endswith(b"\n"):
                old += b"\n"  # ligne tronquée : elle reste illisible, jamais recollée
            margin = ARCHIVE_PUBLISH_MARGIN_MS
            archived = clock() + margin
            raised = 0
            while True:
                body = "".join(json.dumps({"archived_ms": archived, "bucket_start_ms": e["bucket_start_ms"],
                                           "file": e["file"], "sha256": e["sha256"]}, sort_keys=True) + "\n"
                               for e in new_entries)
                tmp = out_ledger.with_name("ledger.jsonl.tmp")
                with tmp.open("wb") as fh:
                    fh.write(old + body.encode())
                    fh.flush()
                    os.fsync(fh.fileno())
                if clock() >= archived:  # écriture plus lente que la marge : relever avant publication
                    margin *= 2
                    archived = clock() + margin
                    raised += 1
                    continue
                os.replace(tmp, out_ledger)
                _fsync_dir(dst)
                if clock() >= archived:  # publiée trop tard pour la valeur écrite : relever et republier
                    margin *= 2
                    archived = clock() + margin
                    raised += 1
                    continue
                break
            st["archived_ms_raised"] = raised
            # Le calcul qui suit (tick A2) ne commence qu'après archived_ms : decided_ms ≥ archived_ms toujours.
            while clock is _now_ms and _now_ms() < archived:
                time.sleep(min(0.05, (archived - _now_ms()) / 1000))
            st["archived_ms"] = archived
        if repairs:
            with (dst / "repairs.jsonl").open("a") as fh:
                for r in repairs:
                    fh.write(json.dumps(dict(r, at_ms=_now_ms()), sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        st["status"] = _archive_status(st, source_present)
        st["latest_bucket_start_ms"] = max(
            [e["bucket_start_ms"] for e in known_entries] + [e["bucket_start_ms"] for e in new_entries], default=None)
        st["total"] = len(known)
    tag = "MDL-ARCHIVE-OK" if st["status"] in ("OK", "UP_TO_DATE") else "MDL-ARCHIVE-DEGRADED"
    print(f"{tag} status={st['status']} {json.dumps(st, sort_keys=True)} total={st['total']}")
    return st


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mdl_collect")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candles")
    c.add_argument("--out", required=True)
    c.add_argument("--pair", default="XBTUSDT")
    c.add_argument("--symbol", default="BTC/USDT")
    u = sub.add_parser("universe")
    u.add_argument("--overview", default="/var/lib/cat-meo-overview/overview.json")
    u.add_argument("--out", required=True)
    u.add_argument("--quote", default="USDT")
    hst = sub.add_parser("history")
    hst.add_argument("--overview", default="/var/lib/cat-meo-overview/overview.json")
    hst.add_argument("--out", required=True)
    hst.add_argument("--days", type=int, default=365)
    a = sub.add_parser("archive-states")
    a.add_argument("--src", default="/var/lib/cat-meo-overview/states")
    a.add_argument("--dst", required=True)
    a.add_argument("--strict", action="store_true",
                   help="code de sortie ≠ 0 si le statut n'est ni OK ni UP_TO_DATE (utilisé par le tick)")
    args = p.parse_args(argv)
    if args.cmd == "candles":
        cmd_candles(Path(args.out).expanduser(), args.pair, args.symbol)
    elif args.cmd == "history":
        cmd_history(Path(args.overview), Path(args.out).expanduser(), args.days)
    elif args.cmd == "universe":
        cmd_universe(Path(args.overview), Path(args.out).expanduser(), args.quote)
    else:
        st = cmd_archive(Path(args.src), Path(args.dst).expanduser())
        if args.strict:
            return ARCHIVE_EXIT[st["status"]]
    return 0


if __name__ == "__main__":
    sys.exit(main())
