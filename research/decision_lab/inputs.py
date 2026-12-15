"""Entrées figées du banc : bougies gelées (decision-lab-candles/1) et états MEO scellés (meo-market-state/1).

Aucune lecture réseau. Chaque cas ne voit que les bougies closes à son instant (pas de regard vers le futur)
et le dernier état MEO scellé avant cet instant ; sans état vérifié et frais, le contexte MEO est UNKNOWN.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from research.decision_lab import CANDLES_SCHEMA
from research.decision_lab.canonical import sha256

TF_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
# Fenêtres de l'ancien Advisor : ADVISOR_1H_LIMIT=96, MultiTimeframeScanner _TF_LIMIT 4h=60 et 1d=50.
ADVISOR_WINDOWS = {"1h": 96, "4h": 60, "1d": 50}
MEO_STATE_SCHEMA = "meo-market-state/1"
MEO_BUCKET_MS = 300_000
MEO_MAX_AGE_MS = (
    600_000  # un état plus vieux que 2 tranches ne décrit plus l'instant : UNKNOWN
)
PRICE_FIELDS = ("open", "high", "low", "close", "volume")


class InputError(ValueError):
    pass


@dataclass(frozen=True)
class FrozenCandles:
    symbol: str
    source: str
    provenance: str
    sha256: str
    timeframes: (
        dict  # {tf: [candle dict with ts_ms (open time) + OHLCV], chronological}
    )


@dataclass(frozen=True)
class SealedState:
    bucket_start_ms: int
    file: str
    sha256: str
    doc: dict


@dataclass
class StateLoad:
    states: list = field(default_factory=list)
    rejected: dict = field(
        default_factory=dict
    )  # file -> reason (UNKNOWN ≠ absent : on compte et on garde la raison)


@dataclass(frozen=True)
class Case:
    case_id: str
    symbol: str
    as_of_ms: int
    mtf_candles: dict
    windows: dict
    candles_sha256: str
    meo: SealedState | None
    meo_status: str  # VERIFIED | UNKNOWN


def load_candles(path) -> FrozenCandles:
    data = Path(path).read_bytes()
    doc = json.loads(data)
    if doc.get("schema") != CANDLES_SCHEMA:
        raise InputError(f"schéma inattendu : {doc.get('schema')!r}")
    tfs = {}
    for tf, rows in (doc.get("timeframes") or {}).items():
        if tf not in TF_MS:
            raise InputError(f"unité de temps inconnue : {tf}")
        last = None
        for row in rows:
            if not isinstance(row.get("ts_ms"), int) or any(
                k not in row for k in PRICE_FIELDS
            ):
                raise InputError(f"bougie incomplète en {tf}")
            if last is not None and row["ts_ms"] <= last:
                raise InputError(f"bougies non chronologiques en {tf}")
            last = row["ts_ms"]
        tfs[tf] = rows
    if "1h" not in tfs:
        raise InputError("la série 1h est requise (pas du banc)")
    return FrozenCandles(
        doc["symbol"],
        doc.get("source", "UNKNOWN"),
        doc.get("provenance", "UNKNOWN"),
        sha256(data),
        tfs,
    )


_SHA_HEX = frozenset("0123456789abcdef")


def _entry_problem(e) -> str | None:
    """Motif de refus d'une ligne de registre, ou None. Chemin relatif simple sous la racine, jamais ailleurs."""
    if not isinstance(e, dict):
        return "LEDGER_LINE_INVALID"
    b, f, h = e.get("bucket_start_ms"), e.get("file"), e.get("sha256")
    if not isinstance(b, int) or isinstance(b, bool) or b < 0:
        return "LEDGER_LINE_INVALID"
    if not isinstance(h, str) or len(h) != 64 or not set(h) <= _SHA_HEX:
        return "LEDGER_LINE_INVALID"
    if not isinstance(f, str) or not f or "\\" in f or "\x00" in f:
        return "PATH_INVALID"
    parts = f.split("/")
    if Path(f).is_absolute() or any(x in ("..", ".", "") for x in parts) or not f.endswith(".json"):
        return "PATH_INVALID"
    return None


def load_meo_states(root) -> StateLoad:
    """Lit ledger.jsonl (ou index.json) et ne garde que les états dont l'empreinte correspond au fichier.

    Aucune observation invalide n'interrompt le tick (MKT-01B-A2-R2, R-A2-03) : registre illisible, ligne
    malformée ou mal typée, chemin hors racine, fichier illisible ou JSON invalide sont refusés avec un motif."""
    root = Path(root)
    out = StateLoad()
    ledger, index = root / "ledger.jsonl", root / "index.json"
    raw: list = []
    try:
        if ledger.exists():
            for n, line in enumerate(ledger.read_text(errors="replace").splitlines(), 1):
                if not line.strip():
                    continue
                try:  # ligne tronquée (copie interrompue) : motif visible, jamais d'arrêt du tick
                    raw.append((f"ledger.jsonl:{n}", json.loads(line)))
                except ValueError:
                    out.rejected[f"ledger.jsonl:{n}"] = "LEDGER_LINE_INVALID"
        elif index.exists():
            doc = json.loads(index.read_text(errors="replace"))
            items = doc.get("entries") if isinstance(doc, dict) else None
            if not isinstance(items, list):
                out.rejected["index.json"] = "LEDGER_INVALID"
                return out
            raw = [(f"index.json:{n}", e) for n, e in enumerate(items, 1)]
        else:
            return out
    except (OSError, ValueError):
        out.rejected[ledger.name if ledger.exists() else index.name] = "LEDGER_UNREADABLE"
        return out
    for where, e in raw:
        why = _entry_problem(e)
        if why:
            out.rejected[where] = why
            continue
        path = root / e["file"]
        try:
            if not path.is_file():
                out.rejected[e["file"]] = "MISSING"
                continue
            data = path.read_bytes()
        except OSError:
            out.rejected[e["file"]] = "UNREADABLE"
            continue
        if sha256(data) != e["sha256"]:
            out.rejected[e["file"]] = "SHA_MISMATCH"
            continue
        try:
            doc = json.loads(data)
        except ValueError:
            out.rejected[e["file"]] = "STATE_JSON_INVALID"
            continue
        if (
            not isinstance(doc, dict)
            or doc.get("schema") != MEO_STATE_SCHEMA
            or doc.get("bucket_start_ms") != e["bucket_start_ms"]
        ):
            out.rejected[e["file"]] = "SCHEMA_OR_BUCKET_MISMATCH"
            continue
        out.states.append(
            SealedState(e["bucket_start_ms"], e["file"], e["sha256"], doc)
        )
    # Deux états vérifiés pour une même tranche : aucune version n'est choisie en silence (MKT-01B, épreuve F6).
    # La tranche entière est refusée avec un motif ; _meo_at se replie sur une tranche antérieure admissible.
    # Une même ligne (fichier et empreinte) répétée dans le registre n'est pas une seconde version.
    uniq = {}
    for s in out.states:
        uniq.setdefault((s.file, s.sha256), s)
    out.states = list(uniq.values())
    seen = {}
    for s in out.states:
        seen.setdefault(s.bucket_start_ms, []).append(s)
    for dup in (v for v in seen.values() if len(v) > 1):
        for s in dup:
            out.rejected[s.file] = "DUPLICATE_BUCKET"
    out.states = [s for s in out.states if len(seen[s.bucket_start_ms]) == 1]
    out.states.sort(key=lambda s: s.bucket_start_ms)
    return out


def _meo_at(states, as_of_ms):
    best = None
    for s in states:
        if s.bucket_start_ms + MEO_BUCKET_MS <= as_of_ms:
            best = s
        else:
            break
    if (
        best is None
        or as_of_ms - (best.bucket_start_ms + MEO_BUCKET_MS) > MEO_MAX_AGE_MS
    ):
        return None
    # Causalité (MKT-01B-A2-R1 A03) : l'état est daté par sa réception (received_ms, dans sa tranche), jamais
    # par la fin théorique de la tranche. Un état reçu après as_of n'est jamais admis.
    received = best.doc.get("received_ms")
    if not isinstance(received, int) or received > as_of_ms:
        return None
    return best


def build_cases(candles: FrozenCandles, states=(), windows=None, step_tf="1h"):
    """Un cas par bougie step_tf close, dès que la fenêtre step_tf est pleine.

    À l'instant as_of (clôture de la bougie), chaque unité de temps ne contient que des bougies
    dont la clôture est ≤ as_of, limitées à la fenêtre de l'Advisor."""
    windows = dict(windows or ADVISOR_WINDOWS)
    step = candles.timeframes[step_tf]
    need = windows.get(step_tf, 1)
    cases = []
    for i in range(need - 1, len(step)):
        as_of = step[i]["ts_ms"] + TF_MS[step_tf]
        mtf, used = {}, {}
        for tf, rows in candles.timeframes.items():
            if tf not in windows:
                continue
            closed = [r for r in rows if r["ts_ms"] + TF_MS[tf] <= as_of][
                -windows[tf] :
            ]
            mtf[tf] = closed
            used[tf] = {
                "n": len(closed),
                "first_ts_ms": closed[0]["ts_ms"] if closed else None,
                "last_ts_ms": closed[-1]["ts_ms"] if closed else None,
            }
        meo = _meo_at(states, as_of)
        cases.append(
            Case(
                f"{candles.symbol}@{as_of}",
                candles.symbol,
                as_of,
                mtf,
                used,
                candles.sha256,
                meo,
                "VERIFIED" if meo else "UNKNOWN",
            )
        )
    return cases
