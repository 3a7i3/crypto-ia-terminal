"""Q08.2 · lanceur hors ligne. Lecture seule des captures ; écrit seulement sur stdout ou dans un dossier neuf.

Depuis la racine du dépôt (Python 3.10, sans sudo) :

    python3 -B research/quant_lab/q08-2-v1/run.py slice --book DIR|TGZ --trades DIR|TGZ [--rest-pages DIR]
    python3 -B research/quant_lab/q08-2-v1/run.py suite --book DIR|TGZ --trades DIR|TGZ [--per-class 50] [--seed 82]
    python3 -B research/quant_lab/q08-2-v1/run.py archive --copy ~/q08-2-data/copie-… --out NOUVEAU_DOSSIER [--rest-pages DIR]

``--rest-pages`` lit des pages ``/0/public/Trades`` déjà téléchargées (``page-*.json`` de Q08) ; aucun réseau.
Une capture refusée (sceau, empreinte) n'est jamais rejouée : elle est listée avec sa raison.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from observability.market_flow import kraken_trades as kt  # noqa: E402
from observability.radar_composite import kraken_book_replay as kbr  # noqa: E402

q = importlib.import_module("research.quant_lab.q08-2-v1.qualify")
fx = importlib.import_module("research.quant_lab.q08-2-v1.faults")
EVIDENCE = ("manifest.json", "events.jsonl", "frames.bin")


def members(path):
    """Les trois fichiers d'une capture, depuis un dossier ou une archive .tar.gz (lue en mémoire)."""
    p = Path(path)
    if p.is_dir():
        return {n: (p / n).read_bytes() for n in EVIDENCE}
    out = {}
    with tarfile.open(p, "r:gz") as tf:
        for m in tf.getmembers():
            name = m.name.rsplit("/", 1)[-1]
            if m.isfile() and name in EVIDENCE:
                out[name] = tf.extractfile(m).read()
    return out


def load(book, trades):
    b, t = members(book), members(trades)
    bm, bev = kbr.read_capture(b)
    tm = json.loads(t["manifest.json"])
    tev = kt.verify_journal(tm, t["events.jsonl"], t["frames.bin"])
    digests = {f"{k}/{n}": hashlib.sha256(v[n]).hexdigest() for k, v in (("book", b), ("trades", t)) for n in EVIDENCE}
    return bm, bev, tm, tev, digests


def rest_pages(directory):
    rows = {}
    for p in sorted(Path(directory).glob("page-*.json")):
        r, _ = kt.decode_rest_trades(p.read_bytes())
        rows.update(r)
    return rows


def cmd_slice(a):
    bm, bev, tm, tev, digests = load(a.book, a.trades)
    extra = rest_pages(a.rest_pages) if a.rest_pages else None
    rep = q.qualify_slice(bm, bev, tm, tev, extra_rest=extra)
    rep["inputs_sha256"] = digests
    print(q.dumps(rep))


def cmd_suite(a):
    bm, bev, tm, tev, digests = load(a.book, a.trades)
    rep = fx.run_suite(bev, tm, tev, per_class=a.per_class, seed=a.seed)
    rep["inputs_sha256"] = digests
    print(q.dumps(rep))


def cmd_archive(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=False)
    copy = Path(a.copy)
    books = sorted(copy.glob("slices/*-book.tar.gz"))
    extra = rest_pages(a.rest_pages) if a.rest_pages else None
    index = []
    for book in books:
        trades = book.with_name(book.name.replace("-book.tar.gz", ".tar.gz"))
        entry = {"book": book.name, "trades": trades.name}
        try:
            bm, bev, tm, tev, digests = load(book, trades)
            rep = q.qualify_slice(bm, bev, tm, tev, extra_rest=extra)
            rep["inputs_sha256"] = digests
            raw = q.dumps(rep).encode()
            name = book.name.replace("-book.tar.gz", ".q082.json")
            (out / name).write_bytes(raw)
            entry.update(status="QUALIFIED", report=name, sha256=hashlib.sha256(raw).hexdigest())
        except (kbr.JournalRefusal, kt.JournalRefusal, KeyError, ValueError, OSError, tarfile.TarError) as exc:
            entry.update(status="REFUSED", reason=type(exc).__name__ + ":" + str(exc)[:120])
        index.append(entry)
        print(json.dumps(entry), flush=True)
    (out / "index.json").write_text(json.dumps(index, sort_keys=True, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("slice")
    s.add_argument("--book", required=True)
    s.add_argument("--trades", required=True)
    s.add_argument("--rest-pages")
    s.set_defaults(fn=cmd_slice)
    u = sub.add_parser("suite")
    u.add_argument("--book", required=True)
    u.add_argument("--trades", required=True)
    u.add_argument("--per-class", type=int, default=50)
    u.add_argument("--seed", type=int, default=82)
    u.set_defaults(fn=cmd_suite)
    r = sub.add_parser("archive")
    r.add_argument("--copy", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--rest-pages")
    r.set_defaults(fn=cmd_archive)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
