"""MEM-0 scientific vault: immutable originals, chained accessions, knowledge time, revisions (M2).

Layout of a vault root (created by ``init``, never a default path, never inside the repository):
    vault.json                 partition (OBSERVATION or SYNTHETIC), schema; written once
    objects/<hh>/<sha256>      exact bytes of every original (archive, bundle manifest, each file), mode 0400
    accessions/<seq>.json      one immutable record per accepted bundle, chained by ``predecessor_sha256``
    writer.lock                exclusive flock of the single writer
    tmp/                       same-filesystem temporaries; a leftover is an orphan, never an object nor an accession

An accession is the only authority. Its ``t_known_ms`` (vault host wall clock at acceptance) is the knowledge
time used by every as-of recompute: it is later than the real availability, never earlier. A bundle is accepted
whole or refused whole (typed refusal, nothing written). ``t_known_ms`` is strictly increasing
along the chain (``T_KNOWN_COLLISION`` refuses an equal one), so an as-of cut is a fixed prefix of the chain. Identical content is a NO_OP. A different content for
the same logical object is a CONFLICT unless it extends it (open I1 day growing, open day then sealed, I1 ledger
appended) or the operator declares a CORRECTION with a reason: the correction is a new revision, the earlier
revision stays readable and every earlier as-of result stays reproducible.
"""
from __future__ import annotations

import calendar
import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import tarfile
import time
import uuid
from pathlib import Path

VAULT_SCHEMA = "cat-mem0-vault/1"
ACCESSION_SCHEMA = "cat-mem0-accession/1"
BUNDLE_SCHEMA = "cat-mem0-bundle/1"
I1_MINUTE_SCHEMA = "meo-observatory-minute/1"
NATURES = ("OBSERVATION", "SYNTHETIC")
SOURCES = ("I1", "I1_EXTRACT_CSV", "KRAKEN_WITNESS", "WITNESS_COMMITMENT")
T_KNOWN_BASIS = "VAULT_HOST_WALL_CLOCK"
CSV_HEADER = ("minute_utc,venue,asset,policy,format,max_age_ms,attempted,fresh,silent,lagged_source,other,"
              "observable")
KRAKEN_FILES = ("manifest.json", "events.jsonl", "frames.bin")

MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_MANIFEST_BYTES = 4 * 1024 * 1024

_DAY = r"(20[0-9]{6})"
_SLICE = r"([0-9]{8}T[0-9]{6}Z)"
ROLES = {
    "I1_SEALED_DAY": re.compile(rf"minutes/{_DAY}\.jsonl\.gz", re.ASCII),
    "I1_OPEN_DAY": re.compile(rf"minutes/{_DAY}\.jsonl", re.ASCII),
    "I1_LEDGER": re.compile(r"ledger\.jsonl", re.ASCII),
    "I1_REPORT": re.compile(rf"reports/({_DAY[1:-1]}\.(?:json|md))", re.ASCII),
    "I1_EXTRACT_CSV": re.compile(r"([A-Za-z0-9_.-]{1,120}\.csv)", re.ASCII),
    "KRAKEN_CAPTURE": re.compile(rf"{_SLICE}(-book)?/(manifest\.json|events\.jsonl|frames\.bin)", re.ASCII),
    "KRAKEN_LISTING": re.compile(rf"listing-{_DAY}\.json", re.ASCII),
    "WITNESS_COMMITMENT": re.compile(rf"commitment-{_DAY}\.json", re.ASCII),
}
ROLE_SOURCES = {"I1": {"I1_SEALED_DAY", "I1_OPEN_DAY", "I1_LEDGER", "I1_REPORT"},
                "I1_EXTRACT_CSV": {"I1_EXTRACT_CSV"},
                "KRAKEN_WITNESS": {"KRAKEN_CAPTURE", "KRAKEN_LISTING"},
                "WITNESS_COMMITMENT": {"WITNESS_COMMITMENT"}}

# Typed refusal categories (stable; a caller can tell them apart).
INPUT_REFUSED = "INPUT_REFUSED"
BUNDLE_CORRUPT = "BUNDLE_CORRUPT"
NATURE_MISMATCH = "NATURE_MISMATCH"
UNKNOWN_SCHEMA_VERSION = "UNKNOWN_SCHEMA_VERSION"
DUPLICATE = "DUPLICATE"
CONFLICT = "CONFLICT"
SEALED_HASH_MISMATCH = "SEALED_HASH_MISMATCH"
CLOCK_REGRESSION = "CLOCK_REGRESSION"
T_KNOWN_COLLISION = "T_KNOWN_COLLISION"
WRITER_BUSY = "WRITER_BUSY"
NOT_A_VAULT = "NOT_A_VAULT"
CHAIN_BROKEN = "CHAIN_BROKEN"
OBJECT_MISSING = "OBJECT_MISSING"
OBJECT_CORRUPT = "OBJECT_CORRUPT"


class Refusal(Exception):
    def __init__(self, category, detail=""):
        super().__init__(f"{category}:{detail}" if detail else category)
        self.category, self.detail = category, detail


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise Refusal(INPUT_REFUSED, "JSON_DUPLICATE_KEY")
        out[k] = v
    return out


def _const(text):
    raise Refusal(INPUT_REFUSED, "JSON_CONSTANT_FORBIDDEN")


def strict_json(raw: bytes, category=INPUT_REFUSED):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_const)
    except Refusal:
        raise
    except (UnicodeDecodeError, ValueError):
        raise Refusal(category, "JSON_UNREADABLE") from None


def day_start_ms(day: str) -> int:
    return calendar.timegm(time.strptime(day, "%Y%m%d")) * 1000


# ---- content validation ----------------------------------------------------------------------------

def i1_lines(raw: bytes, day: str, nature: str):
    """Validate the raw bytes of one I1 day (open or sealed). Returns a summary; refuses, never repairs."""
    if raw and not raw.endswith(b"\n"):
        raise Refusal(INPUT_REFUSED, f"I1_PARTIAL_LAST_LINE:{day}")
    start = day_start_ms(day)
    first, last, n, policies, formats = None, None, 0, set(), set()
    for line in raw.splitlines():
        rec = strict_json(line)
        if not isinstance(rec, dict) or rec.get("schema") != I1_MINUTE_SCHEMA:
            raise Refusal(UNKNOWN_SCHEMA_VERSION, f"{day}:{rec.get('schema') if isinstance(rec, dict) else None}")
        if canonical(rec) != line:
            raise Refusal(INPUT_REFUSED, f"I1_NON_CANONICAL_LINE:{day}")
        m = rec.get("minute_start_ms")
        if type(m) is not int or not start <= m < start + 86_400_000 or m % 60_000:
            raise Refusal(INPUT_REFUSED, f"I1_MINUTE_OUTSIDE_DAY:{day}")
        if last is not None and m <= last:
            raise Refusal(DUPLICATE, f"I1_DUPLICATE_OR_UNORDERED_MINUTE:{day}:{m}")
        if rec.get("nature") != nature:
            raise Refusal(NATURE_MISMATCH, f"{day}:{rec.get('nature')}")
        if rec.get("decision_use") is not False:
            raise Refusal(INPUT_REFUSED, f"I1_DECISION_USE_NOT_FALSE:{day}")
        policies.add(canonical(rec.get("policy")).decode())
        formats.add(str(rec.get("input_format")))
        first = m if first is None else first
        last, n = m, n + 1
    return {"day": day, "minutes": n, "first_minute_ms": first, "last_minute_ms": last,
            "policies": sorted(policies), "input_formats": sorted(formats)}


def csv_rows(raw: bytes):
    """Validate an I1 CSV extract (GPT, derived). Returns (rows, summary)."""
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise Refusal(INPUT_REFUSED, "CSV_NOT_ASCII") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != CSV_HEADER:
        raise Refusal(UNKNOWN_SCHEMA_VERSION, "CSV_HEADER")
    cols = CSV_HEADER.split(",")
    rows, keys = [], set()
    for ln in lines[1:]:
        cells = ln.rstrip("\r").split(",")
        if len(cells) != len(cols):
            raise Refusal(INPUT_REFUSED, "CSV_ROW_WIDTH")
        r = dict(zip(cols, cells))
        for c in cols[5:]:
            if not re.fullmatch(r"0|[1-9][0-9]{0,9}", r[c]):
                raise Refusal(INPUT_REFUSED, f"CSV_NOT_A_COUNT:{c}")
            r[c] = int(r[c])
        if not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00\.000Z", r["minute_utc"]):
            raise Refusal(INPUT_REFUSED, "CSV_MINUTE")
        k = (r["minute_utc"], r["venue"], r["asset"])
        if k in keys:
            raise Refusal(DUPLICATE, "CSV_DUPLICATE_KEY:" + "|".join(k))
        keys.add(k)
        if r["fresh"] + r["silent"] + r["lagged_source"] + r["other"] != r["attempted"] \
                or r["observable"] > r["attempted"]:
            raise Refusal(INPUT_REFUSED, "CSV_PARTITION_BROKEN:" + "|".join(k))
        rows.append(r)
    if not rows:
        raise Refusal(INPUT_REFUSED, "CSV_EMPTY")
    mins = sorted({r["minute_utc"] for r in rows})
    return rows, {"rows": len(rows), "first_minute": mins[0], "last_minute": mins[-1],
                  "policies": sorted({r["policy"] for r in rows}), "formats": sorted({r["format"] for r in rows})}


def _kraken(members, channel, nature):
    if channel == "book":
        from observability.radar_composite import kraken_book_replay as kbr
        try:
            manifest, events = kbr.read_capture(members)
        except kbr.JournalRefusal as exc:
            raise Refusal(INPUT_REFUSED, f"KRAKEN_BOOK:{exc}") from None
    else:
        from observability.market_flow import kraken_trades as kt
        try:
            manifest = strict_json(members["manifest.json"])
            events = kt.verify_journal(manifest, members["events.jsonl"], members["frames.bin"])
        except kt.JournalRefusal as exc:
            raise Refusal(INPUT_REFUSED, f"KRAKEN_TRADES:{exc}") from None
    kind = manifest.get("evidence_kind")
    if (kind == "SYNTHETIC") != (nature == "SYNTHETIC"):
        raise Refusal(NATURE_MISMATCH, f"KRAKEN_{channel.upper()}:{kind}")
    recv = [e["recv_wall_ns"] for e in events]
    return {"events": len(events), "evidence_kind": kind, "first_recv_ns": min(recv) if recv else None,
            "last_recv_ns": max(recv) if recv else None, "code_digest": (manifest.get("code") or {}).get("digest")}


# ---- bundle reading --------------------------------------------------------------------------------

def _safe_name(name):
    if not name or name.startswith("/") or "\\" in name or any(p in ("", ".", "..") for p in name.split("/")):
        raise Refusal(BUNDLE_CORRUPT, f"UNSAFE_PATH:{name}")
    return name


def read_bundle(path):
    """A bundle is a .tar.gz produced by an extractor, or a directory (tests). Returns (archive|None, files)."""
    p = Path(path)
    files, archive = {}, None
    if p.is_file():
        archive = p.read_bytes()
        if len(archive) > MAX_BUNDLE_BYTES:
            raise Refusal(BUNDLE_CORRUPT, "ARCHIVE_TOO_LARGE")
        try:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:*") as tar:
                members = tar.getmembers()
                if len(members) > MAX_MEMBERS:
                    raise Refusal(BUNDLE_CORRUPT, "TOO_MANY_MEMBERS")
                for m in members:
                    if m.isdir():
                        continue
                    if not m.isreg():
                        raise Refusal(BUNDLE_CORRUPT, f"NOT_A_REGULAR_FILE:{m.name}")
                    name = _safe_name(m.name[2:] if m.name.startswith("./") else m.name)
                    if name in files:
                        raise Refusal(BUNDLE_CORRUPT, f"DUPLICATE_MEMBER:{name}")
                    if m.size > MAX_FILE_BYTES:
                        raise Refusal(BUNDLE_CORRUPT, f"FILE_TOO_LARGE:{name}")
                    files[name] = tar.extractfile(m).read()
        except (tarfile.TarError, OSError, EOFError):
            raise Refusal(BUNDLE_CORRUPT, "ARCHIVE_UNREADABLE") from None
    elif p.is_dir():
        for f in sorted(p.rglob("*")):
            if f.is_symlink():
                raise Refusal(BUNDLE_CORRUPT, f"SYMLINK:{f}")
            if f.is_file():
                files[_safe_name(f.relative_to(p).as_posix())] = f.read_bytes()
    else:
        raise Refusal(BUNDLE_CORRUPT, "BUNDLE_NOT_FOUND")
    return archive, files


def parse_bundle(files, nature):
    raw = files.get("bundle.json")
    if raw is None or len(raw) > MAX_MANIFEST_BYTES:
        raise Refusal(BUNDLE_CORRUPT, "BUNDLE_MANIFEST_MISSING")
    man = strict_json(raw, BUNDLE_CORRUPT)
    if not isinstance(man, dict) or man.get("schema") != BUNDLE_SCHEMA:
        raise Refusal(UNKNOWN_SCHEMA_VERSION, f"BUNDLE:{man.get('schema') if isinstance(man, dict) else None}")
    if man.get("nature") != nature:
        raise Refusal(NATURE_MISMATCH, f"BUNDLE:{man.get('nature')}")
    if man.get("source") not in SOURCES:
        raise Refusal(INPUT_REFUSED, f"UNKNOWN_SOURCE:{man.get('source')}")
    listed = man.get("files")
    if not isinstance(listed, list) or not listed:
        raise Refusal(BUNDLE_CORRUPT, "NO_FILES")
    seen = set()
    for f in listed:
        name = _safe_name(f.get("path") if isinstance(f, dict) else None)
        if name in seen or name == "bundle.json":
            raise Refusal(BUNDLE_CORRUPT, f"DUPLICATE_LISTED_FILE:{name}")
        seen.add(name)
        if name not in files:
            raise Refusal(BUNDLE_CORRUPT, f"LISTED_FILE_ABSENT:{name}")
        if sha256(files[name]) != f.get("sha256") or len(files[name]) != f.get("bytes"):
            raise Refusal(BUNDLE_CORRUPT, f"FILE_HASH_MISMATCH:{name}")
        if f.get("role") not in ROLE_SOURCES[man["source"]] or not ROLES[f["role"]].fullmatch(name):
            raise Refusal(INPUT_REFUSED, f"ROLE_REFUSED:{f.get('role')}:{name}")
    extra = set(files) - seen - {"bundle.json"}
    if extra:
        raise Refusal(BUNDLE_CORRUPT, "UNLISTED_FILES:" + ",".join(sorted(extra)[:5]))
    return man


# ---- the vault -------------------------------------------------------------------------------------

class Vault:
    def __init__(self, root, clock_ms=None):
        self.root = Path(root)
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        meta = self.root / "vault.json"
        if not meta.is_file():
            raise Refusal(NOT_A_VAULT, str(self.root))
        self.meta = strict_json(meta.read_bytes(), NOT_A_VAULT)
        if self.meta.get("schema") != VAULT_SCHEMA or self.meta.get("nature") not in NATURES:
            raise Refusal(NOT_A_VAULT, "VAULT_SCHEMA")
        self.nature = self.meta["nature"]

    # objects ------------------------------------------------------------------------------------------
    def object_path(self, digest):
        return self.root / "objects" / digest[:2] / digest

    def read_object(self, digest):
        p = self.object_path(digest)
        if not p.is_file() or p.is_symlink():
            raise Refusal(OBJECT_MISSING, digest)
        data = p.read_bytes()
        if sha256(data) != digest:
            raise Refusal(OBJECT_CORRUPT, digest)
        return data

    def _put(self, data):
        digest = sha256(data)
        target = self.object_path(digest)
        if target.exists():
            self.read_object(digest)          # an existing proof is re-verified, never rewritten
            return digest
        if not target.parent.is_dir():
            target.parent.mkdir(mode=0o700, exist_ok=True)
            _fsync_dir(target.parent.parent)
        self._publish(target, data)
        return digest

    def _publish(self, target, data):
        """GPT-MEM1-04: a proof appears whole or not at all, and never replaces one. The bytes are written, set
        read-only and synced under ``tmp/``, then linked: ``link`` refuses an existing name. A killed process leaves
        at most an orphan in ``tmp/``, which nothing reads and nothing deletes."""
        tmp = self.root / "tmp" / f"{target.name}.{uuid.uuid4().hex}"
        tmp.parent.mkdir(mode=0o700, exist_ok=True)    # a vault restored from its mirror has none
        _write_new(tmp, data, 0o400)
        try:
            os.link(tmp, target)
        finally:
            tmp.unlink()
        _fsync_dir(target.parent)

    # accessions ---------------------------------------------------------------------------------------
    def accessions(self):
        """Verified chain: list of (record, sha256 of its bytes). Refuses any break."""
        out, prev = [], None
        files = sorted((self.root / "accessions").glob("*.json"))
        for i, f in enumerate(files, 1):
            if f.name != f"{i:08d}.json":
                raise Refusal(CHAIN_BROKEN, f"SEQUENCE_GAP_AT:{i}")
            raw = f.read_bytes()
            if incomplete(raw):
                raise Refusal(CHAIN_BROKEN, f"ACCESSION_INCOMPLETE:{i}:{len(raw)}_BYTES")
            rec = strict_json(raw, CHAIN_BROKEN)
            if rec.get("schema") != ACCESSION_SCHEMA or rec.get("seq") != i:
                raise Refusal(CHAIN_BROKEN, f"ACCESSION_HEADER:{i}")
            if rec.get("predecessor_sha256") != (prev[1] if prev else None):
                raise Refusal(CHAIN_BROKEN, f"PREDECESSOR:{i}")
            if prev and rec["t_known_ms"] <= prev[0]["t_known_ms"]:
                raise Refusal(CHAIN_BROKEN, f"T_KNOWN_NOT_STRICTLY_INCREASING:{i}")
            prev = (rec, sha256(raw))
            out.append(prev)
        return out

    def verify(self):
        """Full fixity check: chain, then every object any accession names (bytes re-hashed)."""
        chain = self.accessions()
        objects = 0
        for rec, _ in chain:
            for d in _named_objects(rec):
                self.read_object(d)
                objects += 1
        head = chain[-1] if chain else (None, None)
        return {"nature": self.nature, "accessions": len(chain), "objects_checked": objects,
                "head_seq": head[0]["seq"] if head[0] else 0, "head_sha256": head[1]}

    def knowledge(self, as_of_ms=None):
        """Revisions per logical key, from accessions with t_known <= as_of (all if None), in order."""
        keys, used = {}, []
        for rec, digest in self.accessions():
            if as_of_ms is not None and rec["t_known_ms"] > as_of_ms:
                break
            used.append({"seq": rec["seq"], "sha256": digest, "t_known_ms": rec["t_known_ms"]})
            for it in rec["items"]:
                keys.setdefault(it["key"], []).append(dict(it, seq=rec["seq"], t_known_ms=rec["t_known_ms"],
                                                          extracted_at_ms=rec["bundle"]["extracted_at_ms"]))
        return keys, used

    # ingest -------------------------------------------------------------------------------------------
    def ingest(self, bundle_path, corrections=None):
        """Accept a bundle whole, or refuse it whole. ``corrections``: {key: reason} declared by the operator."""
        corrections = dict(corrections or {})
        with _Lock(self.root / "writer.lock"):
            chain = self.accessions()
            archive, files = read_bundle(bundle_path)
            man = parse_bundle(files, self.nature)
            known, _ = self.knowledge()
            plan, unchanged = self._plan(man, files, known, corrections)
            unused = set(corrections) - {it["key"] for it in plan if it["change"] == "CORRECTION"}
            if unused:
                raise Refusal(INPUT_REFUSED, "CORRECTION_NOT_NEEDED:" + ",".join(sorted(unused)))
            if not plan:
                return {"status": "NO_OP", "unchanged": unchanged}
            t_known = self.clock_ms()
            if chain and t_known < chain[-1][0]["t_known_ms"]:
                raise Refusal(CLOCK_REGRESSION, str(t_known))
            if chain and t_known == chain[-1][0]["t_known_ms"]:
                # GPT-MEM-04: an as-of cut must select the same accessions forever. Two accessions at the same
                # millisecond would let a later one join an earlier cut. Refused; nothing is written; the operator
                # ingests again a moment later. No time is invented or shifted.
                raise Refusal(T_KNOWN_COLLISION, str(t_known))
            bundle_ref = {"manifest_sha256": self._put(files["bundle.json"]),
                          "archive_sha256": self._put(archive) if archive is not None else None,
                          "source": man["source"], "extracted_at_ms": man.get("extracted_at_ms"),
                          "extracted_at_basis": man.get("extracted_at_basis"), "extractor": man.get("extractor")}
            for it in plan:
                self._put(files[it["path"]])
            rec = {"schema": ACCESSION_SCHEMA, "seq": len(chain) + 1,
                   "predecessor_sha256": chain[-1][1] if chain else None,
                   "t_known_ms": t_known, "t_known_basis": T_KNOWN_BASIS, "nature": self.nature,
                   "bundle": bundle_ref, "items": plan, "unchanged": unchanged}
            raw = canonical(rec)
            try:
                self._publish(self.root / "accessions" / f"{rec['seq']:08d}.json", raw)
            except FileExistsError:                # another writer despite the lock: its accession stays as it is
                raise Refusal(WRITER_BUSY, f"ACCESSION_ALREADY_PUBLISHED:{rec['seq']}") from None
            return {"status": "ACCEPTED", "seq": rec["seq"], "sha256": sha256(raw), "t_known_ms": t_known,
                    "items": [(i["key"], i["change"]) for i in plan], "unchanged": unchanged}

    def _raw_of(self, it):
        data = self.read_object(it["sha256"])
        return gzip.decompress(data) if it["role"] == "I1_SEALED_DAY" else data

    def _plan(self, man, files, known, corrections):
        nature, listed = self.nature, {f["path"]: f for f in man["files"]}
        ledger_events = []
        if "ledger.jsonl" in listed:
            if not files["ledger.jsonl"].endswith(b"\n") and files["ledger.jsonl"]:
                raise Refusal(INPUT_REFUSED, "LEDGER_PARTIAL_LAST_LINE")
            ledger_events = [strict_json(x) for x in files["ledger.jsonl"].splitlines()]
        plan, unchanged, groups = [], [], {}
        for path, f in sorted(listed.items()):
            role = f["role"]
            m = ROLES[role].fullmatch(path)
            data = files[path]
            item = {"role": role, "path": path, "sha256": f["sha256"], "bytes": f["bytes"], "raw_sha256": None,
                    "change": None, "supersedes_sha256": None, "correction_reason": None, "summary": None,
                    "attest": None}
            if role in ("I1_SEALED_DAY", "I1_OPEN_DAY"):
                day = m.group(1)
                try:
                    raw = gzip.decompress(data) if role == "I1_SEALED_DAY" else data
                except (OSError, EOFError):
                    raise Refusal(INPUT_REFUSED, f"I1_GZIP_UNREADABLE:{day}") from None
                item.update(key=f"I1_DAY/{day}", raw_sha256=sha256(raw), summary=i1_lines(raw, day, nature),
                            state="SEALED" if role == "I1_SEALED_DAY" else "OPEN")
                if role == "I1_SEALED_DAY":
                    item["attest"] = _sealed_attest(ledger_events, day, f["sha256"], item["summary"]["minutes"],
                                                    item["raw_sha256"], "ledger.jsonl" in listed)
                else:
                    item["attest"] = {"line_present_at_extraction": True,
                                      "basis": "EXTRACTED_SNAPSHOT_COMPLETE_LINES_ONLY"}
                kind = "I1_DAY"
            elif role == "I1_LEDGER":
                item.update(key="I1_LEDGER", raw_sha256=f["sha256"],
                            summary={"events": len(ledger_events),
                                     "kinds": sorted({e.get("event") for e in ledger_events if isinstance(e, dict)})})
                raw, kind = data, "PREFIX"
            elif role == "I1_EXTRACT_CSV":
                _rows, summ = csv_rows(data)
                item.update(key=f"I1_EXTRACT_CSV/{summ['first_minute']}/{summ['last_minute']}", summary=summ)
                raw, kind = data, "EXACT"
            elif role == "KRAKEN_CAPTURE":
                sid, channel = m.group(1), "book" if m.group(2) else "trades"
                groups.setdefault((sid, channel), {})[m.group(3)] = (path, f)
                continue
            elif role == "KRAKEN_LISTING":
                listing = strict_json(data)
                if not isinstance(listing, dict) or listing.get("day") != m.group(1) \
                        or not isinstance(listing.get("slices"), list):
                    raise Refusal(INPUT_REFUSED, "LISTING_SHAPE")
                item.update(key=f"KRAKEN_LISTING/{m.group(1)}", summary={"slices": len(listing["slices"])})
                raw, kind = data, "EXACT"
            elif role == "WITNESS_COMMITMENT":
                from research.ex_mkt_02_mem0 import witness
                c = witness.check_commitment(strict_json(data), m.group(1))
                item.update(key=f"WITNESS_COMMITMENT/{m.group(1)}", summary=c)
                raw, kind = data, "EXACT"
            else:  # I1_REPORT
                item.update(key=f"I1_REPORT/{m.group(1)}")
                raw, kind = data, "EXACT"
            self._decide(item, raw, kind, known, corrections, plan, unchanged)
        for (sid, channel), parts in sorted(groups.items()):
            if set(parts) != set(KRAKEN_FILES):
                raise Refusal(BUNDLE_CORRUPT, f"KRAKEN_INCOMPLETE:{sid}:{channel}")
            members = {n: files[p] for n, (p, _f) in parts.items()}
            summ = _kraken(members, channel, nature)
            t0 = calendar.timegm(time.strptime(sid, "%Y%m%dT%H%M%SZ")) * 1_000_000_000
            if summ["first_recv_ns"] is None or not t0 <= summ["first_recv_ns"] < t0 + 20 * 60 * 1_000_000_000:
                raise Refusal(INPUT_REFUSED, f"SLICE_ID_TIME_MISMATCH:{sid}:{channel}")
            digest = sha256(canonical({n: f["sha256"] for n, (_p, f) in parts.items()}))
            for n in KRAKEN_FILES:
                p, f = parts[n]
                item = {"role": "KRAKEN_CAPTURE", "path": p, "sha256": f["sha256"], "bytes": f["bytes"],
                        "raw_sha256": digest, "change": None, "supersedes_sha256": None, "correction_reason": None,
                        "summary": summ if n == "manifest.json" else None, "attest": None,
                        "key": f"KRAKEN/{sid}/{channel}/{n}"}
                self._decide(item, files[p], "EXACT", known, corrections, plan, unchanged)
        return plan, unchanged

    def _decide(self, item, raw, kind, known, corrections, plan, unchanged):
        revs = known.get(item["key"], [])
        prev = revs[-1] if revs else None
        key = item["key"]
        if prev is None:
            item["change"] = "NEW"
        elif prev["sha256"] == item["sha256"] or (kind == "I1_DAY" and prev.get("state") == item.get("state")
                                                    and prev["raw_sha256"] == item["raw_sha256"]):
            unchanged.append({"key": key, "path": item["path"], "sha256": item["sha256"], "reason": "IDENTICAL"})
            return
        else:
            old = self._raw_of(prev)
            extends = raw.startswith(old) and len(raw) > len(old)
            if kind == "I1_DAY" and prev.get("state") == "SEALED" and item["state"] == "OPEN" and old.startswith(raw):
                unchanged.append({"key": key, "path": item["path"], "sha256": item["sha256"],
                                  "reason": "OPEN_SNAPSHOT_ALREADY_SEALED"})
                return
            if kind == "I1_DAY" and prev.get("state") == "OPEN" and item["state"] == "SEALED" \
                    and (raw.startswith(old)):
                item["change"] = "SEAL"
            elif kind == "I1_DAY" and prev.get("state") == "OPEN" and item["state"] == "OPEN" and extends:
                item["change"] = "EXTENSION"
            elif kind == "PREFIX" and extends:
                item["change"] = "EXTENSION"
            elif key in corrections:
                item["change"] = "CORRECTION"
                item["correction_reason"] = str(corrections[key])
            else:
                raise Refusal(CONFLICT, key)
            item["supersedes_sha256"] = prev["sha256"]
        if key in {p["key"] for p in plan}:
            raise Refusal(DUPLICATE, f"SAME_KEY_TWICE_IN_BUNDLE:{key}")
        plan.append(item)


def _sealed_attest(events, day, gz_sha, minutes, raw_sha, ledger_present):
    if not ledger_present:
        return {"ledger_sealed": False, "reason": "LEDGER_NOT_IN_BUNDLE", "t_sealed_ms": None}
    sealed = [e for e in events if isinstance(e, dict) and e.get("event") == "SEALED" and e.get("day") == day]
    match = [e for e in sealed if e.get("sha256") == gz_sha]
    if sealed and not match:
        raise Refusal(SEALED_HASH_MISMATCH, day)
    if not match:
        return {"ledger_sealed": False, "reason": "NO_SEALED_EVENT_FOR_DAY", "t_sealed_ms": None}
    e = match[-1]
    if e.get("raw_sha256") not in (None, raw_sha) or e.get("lines") not in (None, minutes):
        raise Refusal(SEALED_HASH_MISMATCH, f"{day}:RAW_OR_LINES")
    return {"ledger_sealed": True, "t_sealed_ms": e.get("at_ms"), "t_sealed_basis": "VPS_WALL_CLOCK_UNATTESTED",
            "note": "SEALED proves the bytes were sealed at t_sealed; it does not prove t_avail of any minute"}


def _named_objects(rec):
    b = rec["bundle"]
    out = [b["manifest_sha256"]] + ([b["archive_sha256"]] if b.get("archive_sha256") else [])
    return out + [it["sha256"] for it in rec["items"]]


def incomplete(raw):
    """Bytes that cannot be a whole accession: empty, or cut before the last brace of its canonical JSON."""
    return not raw.endswith(b"}")


def _write_new(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)            # before the sync: the read-only mode is as durable as the bytes
            os.fsync(f.fileno())
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class _Lock:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            raise Refusal(WRITER_BUSY) from None
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def init(root, nature):
    """Create an empty vault (explicit absolute path, outside the repository). Refuses an existing one."""
    if nature not in NATURES:
        raise Refusal(INPUT_REFUSED, f"NATURE:{nature}")
    root = Path(root)
    if not root.is_absolute():
        raise Refusal(INPUT_REFUSED, "ROOT_NOT_ABSOLUTE")
    repo = Path(__file__).resolve().parents[2]
    if root.resolve() == repo or repo in root.resolve().parents:
        raise Refusal(INPUT_REFUSED, "ROOT_INSIDE_REPOSITORY")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise Refusal(INPUT_REFUSED, "ROOT_NOT_EMPTY")
    for d in ("objects", "accessions", "tmp"):
        (root / d).mkdir(mode=0o700)
    _write_new(root / "vault.json", canonical({"schema": VAULT_SCHEMA, "nature": nature}), 0o400)
    _fsync_dir(root)
    return Vault(root)
