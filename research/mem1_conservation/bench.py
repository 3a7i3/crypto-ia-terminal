"""Offline bench of MEM-1: simulated clock, real I1 archive and report code, real MEM-0 vault, SYNTHETIC minutes.

``python3 -m research.mem1_conservation bench --out DIR`` runs T01–T18 and writes results, pages, receipts and alerts.
Interruptions are real: the role runs in a child process which is ended with ``os._exit`` at the injected step.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import sys
import time
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from observability.meo_observatory import __main__ as i1, archive as arc, source as src
from observability.meo_observatory.timing import Observatory
from research.ex_mkt_02_mem0 import recompute, restore, vault as vlt
from research.mem1_conservation import day as d, monitor, page, producer, verifier
from research.mem1_conservation.store import Store, no_hook
from tests.meo_observatory.helpers import hist_doc

SYN = "SYNTHETIC"
MIN = 60_000
START = "20261220"
NIGHT = (("00:15", "producer"), ("00:20", "verifier"), ("00:30", "producer"), ("00:35", "verifier"),
         ("01:00", "monitor"), ("01:30", "producer"), ("01:35", "verifier"), ("05:30", "producer"),
         ("05:35", "verifier"), ("06:00", "monitor"))


def minute_record(minute, nature=SYN, lag=100):
    o = Observatory(src.HISTORICAL, nature, None)
    o.ingest(src.classify(hist_doc(minute + 500, rcv_lag=lag), src.HISTORICAL), minute + 600, 0)
    return o.record()


class World:
    """One VPS (I1 base), one store, one verifier (vault) and one monitor, each in its own directory."""

    def __init__(self, root, *, base="vps", start=START):
        self.root, self.start = Path(root), start
        self.base, self.store = self.root / base, Store(self.root / "store")
        self.state = self.root / "monitor"
        self.now, self._t0 = 0, time.monotonic_ns()
        if not (self.root / "verifier").exists():
            vlt.init(self.root / "verifier", SYN)
        self.vault = vlt.Vault(self.root / "verifier", clock_ms=lambda: self.now + (time.monotonic_ns() - self._t0) // 1_000_000)

    def observe(self, day, minutes=range(6), **kw):
        a = arc.Archive(self.base, clock_ms=lambda: self.now).open()
        for k in minutes:
            m = d.at(day, "00:00") + k * MIN
            self.now = m + MIN
            assert a.append(minute_record(m, **kw))
        a.close()

    def report(self, day):
        with redirect_stderr(StringIO()):          # the real I1 command, refusing when the day has no minute
            return i1.write_report(self.base, day)

    def run(self, role, hook=no_hook):
        if role == "producer":
            return producer.run(self.base, self.store, start=self.start, nature=SYN, now_ms=self.now, hook=hook)
        if role == "verifier":
            return verifier.run(self.store, self.vault, start=self.start, now_ms=self.now, hook=hook)
        return monitor.check(self.store, self.state, start=self.start, now_ms=self.now)

    def night(self, day, without=(), report=True):
        """The scheduled hours of one UTC day; returns the last monitor state."""
        state = None
        if report and "vps" not in without:
            self.now = max(self.now, d.at(day, "00:05"))
            self.report(d.expected_days(self.start, self.now)[-1])
        for hhmm, role in NIGHT:
            self.now = max(self.now, d.at(day, hhmm))
            if role in without or (role == "producer" and "vps" in without):
                continue
            state = self.run(role) if role == "monitor" else (self.run(role), state)[1]
        return state

    # facts -----------------------------------------------------------------------------------------
    def receipts(self):
        return {n[9:17]: d.load_signed(self.store, n)[0] for n in self.store.list("receipts/")}

    def revisions(self, day):
        return self.vault.knowledge()[0].get(f"I1_DAY/{day}", [])

    def alerts(self, kind=None):
        log = self.state / "alerts.jsonl"
        notes = [json.loads(x) for x in log.read_bytes().splitlines()] if log.exists() else []
        return [n for n in notes if kind in (None, n["kind"])]

    def ledger(self):
        return self.base / "ledger.jsonl"

    def sealed(self, day):
        return self.base / "minutes" / f"{day}.jsonl.gz"


def child(fn):
    """Run fn in a forked process, return its exit code (9 = ended by the injected interruption)."""
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            fn()
            code = 0
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def dies_at(prefix):
    def hook(step):
        if step.startswith(prefix):
            os._exit(9)
    return hook


def flip(path, offset=None):
    path.chmod(0o600)
    data = bytearray(path.read_bytes())
    data[len(data) // 2 if offset is None else offset] ^= 1
    path.write_bytes(data)


def two_days(root):
    """The 20th and the 21st sealed (6 minutes each), the 22nd open; it is the 22nd, 00:14."""
    w = World(root)
    for day in ("20261220", "20261221"):
        w.observe(day)
    w.observe("20261222", [0])
    w.now = d.at("20261222", "00:14")
    return w


def edit_ledger(w, change):
    out = []
    for line in w.ledger().read_bytes().splitlines():
        out += change(json.loads(line))
    w.ledger().write_bytes(b"".join(vlt.canonical(e) + b"\n" for e in out))


# ---- scenarios: each returns (obtained, evidence) or raises AssertionError ------------------------------

def t01(root):
    w = two_days(root)
    ledger = w.ledger().read_bytes()
    w.ledger().unlink()
    s = w.night("20261222")
    assert not w.receipts() and not w.store.list("lots/") and w.vault.verify()["accessions"] == 0
    assert {x["reason"] for x in s["days"]} == {"AWAITING_PROOF"} and all(x["waiting"] for x in s["days"])
    w.sealed("20261220").unlink()                  # the source is even gone: only the waiting bytes remain
    w.observe("20261223", [0])
    w.ledger().write_bytes(ledger + w.ledger().read_bytes())
    s = w.night("20261223")
    revs = w.revisions("20261220")
    assert len(revs) == 1 and revs[0]["attest"]["ledger_sealed"] is True and s["all_conserved"]
    assert len(w.store.list("receipts/20261220")) == len(w.store.list("lots/20261220/")) == 1
    return ("Sans registre : 0 reçu, 0 dépôt, octets en attente. Preuve revenue (source supprimée entre-temps) : "
            "1 révision attestée, 1 reçu.", {"receipt": w.receipts()["20261220"]})


def t02(root):
    w = two_days(root)
    files = {"minutes/20261220.jsonl.gz": ("I1_SEALED_DAY", w.sealed("20261220").read_bytes())}
    old = []
    for extra in ({}, {"ledger.jsonl": ("I1_LEDGER", w.ledger().read_bytes())}, {"ledger.jsonl": ("I1_LEDGER", w.ledger().read_bytes())}):
        (w.root / "old.tar.gz").write_bytes(d.lot_bytes(SYN, {**files, **extra}, w.now, w.root))
        old.append(w.vault.ingest(w.root / "old.tar.gz")["status"])
    assert old == ["ACCEPTED", "ACCEPTED", "NO_OP"] and w.revisions("20261220")[-1]["attest"]["ledger_sealed"] is False
    before = [p.read_bytes() for p in sorted((w.vault.root / "accessions").iterdir())]
    s = w.night("20261222")
    day = s["days"][0]
    assert day["reason"] == "BLOCKED_UNATTESTED_REVISION" and "20261220" not in w.receipts()
    assert "20261221" in w.receipts() and len(w.revisions("20261220")) == 1
    assert [p.read_bytes() for p in sorted((w.vault.root / "accessions").iterdir())][:len(before)] == before
    return ("Ancien parcours : ACCEPTED, ACCEPTED, NO_OP avec une révision jamais attestée. Nouveau parcours : "
            "blocage explicite, aucun reçu, historique identique octet à octet, jour suivant traité.",
            {"old_path": old, "detail": day["detail"]})


def t03(root):
    w = World(root)
    w.observe("20261220", range(1227, 1440))
    w.observe("20261221", range(677))
    for role in ("producer", "verifier"):
        w.run(role)
    s = w.run("monitor")
    c = w.receipts()["20261220"]["coverage"]
    assert c["recorded"] == 213 and c["before_first"] == 1227 and c["inner_missing"] == 0 and not c["complete"]
    assert list(w.receipts()) == ["20261220"] and not [n for n in w.store.list("") if "20261221" in n]
    assert [x["day"] for x in s["days"]] == ["20261220"] and not w.revisions("20261221")
    return ("Réplique synthétique du lot : 213 / 1 440 minutes conservées, 1 227 hors couverture, rien pour le 21 ouvert.",
            {"coverage": c})


def t04(root):
    w = two_days(root)
    s = w.night("20261222", report=False)
    assert set(w.receipts()) == {"20261220", "20261221"} and not any(x["report"] for x in s["days"])
    first = w.receipts()
    assert w.report("20261221") == 0
    w.observe("20261223", [0])
    s = w.night("20261223", report=False)
    s = w.run("monitor")
    assert len(w.store.list("report-receipts/")) == len(w.store.list("reports/")) == 1
    assert {k: w.receipts()[k] for k in first} == first and s["days"][1]["report"] and not s["days"][0]["report"]
    assert len(w.vault.knowledge()[0]["I1_REPORT/20261221.json"]) == 1
    return "2 jours sauvegardés avant tout rapport ; rapport rattaché ensuite, une fois ; reçus des jours inchangés.", {}


def t05(root):
    w = two_days(root)
    for role in ("producer", "producer"):
        w.run(role)
    codes = []
    for role in ("producer", "verifier"):          # four processes at once for each role
        go = w.root / f"go-{role}"
        pids = []
        for k in range(4):
            pid = os.fork()
            if pid == 0:
                code = 1
                try:
                    while not go.exists():
                        time.sleep(0.001)
                    w.now += k                     # distinct status names, as distinct hosts would have
                    w.run(role)
                    code = 0
                finally:
                    os._exit(code)
            pids.append(pid)
        go.touch()
        codes += [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids]
    assert codes == [0] * 8
    w.now = d.at("20261222", "00:35")
    w.run("verifier")
    assert len(w.store.list("lots/")) == 2 and len(w.store.list("receipts/")) == 2
    assert all(len(w.revisions(x)) == 1 for x in ("20261220", "20261221")) and w.vault.verify()["accessions"] == 2
    s = w.run("monitor")
    assert s["all_conserved"]
    return "4 producteurs puis 4 vérificateurs simultanés : 1 lot, 1 révision, 1 reçu par jour.", {}


def _refused(root, name, tamper, expected):
    """The tampered 20th is refused by the producer, then by the verifier when the producer is bypassed."""
    w = two_days(Path(root) / name)
    tamper(w)
    said = w.run("producer")["days"][0]
    assert said["state"] == "REFUSED" and expected in said["detail"], (name, said)
    gz, ledger = w.sealed("20261220").read_bytes(), w.ledger().read_bytes()
    lot = d.lot_bytes(SYN, {"minutes/20261220.jsonl.gz": ("I1_SEALED_DAY", gz), "ledger.jsonl": ("I1_LEDGER", ledger)},
                      w.now, w.root)
    w.store.put_new(d.lot_name("20261220", vlt.sha256(gz)), lot)
    seen = w.run("verifier")["days"][0]
    assert seen["state"] == said["detail"].split(":")[0], (name, seen)
    assert "20261220" not in w.receipts() and not w.revisions("20261220") and "20261221" in w.receipts()
    assert w.store.list("waiting/20261220/")        # the refused bytes are kept as evidence, outside the vault
    return said["detail"]


def _sealed_field(field, value):
    return lambda w: edit_ledger(w, lambda e: [dict(e, **{field: value})] if e.get("day") == "20261220" else [e])


def t06(root):
    def broken_gzip(w):
        p = w.sealed("20261220")
        p.write_bytes(p.read_bytes()[:-20])
        _sealed_field("sha256", vlt.sha256(p.read_bytes()))(w)

    def twice(**change):
        return lambda w: edit_ledger(w, lambda e: [e, dict(e, **change)] if e.get("day") == "20261220" else [e])

    cases = {"taille": (_sealed_field("bytes", 1), "SEALED_HASH_MISMATCH"),
             "empreinte_gzip": (_sealed_field("sha256", "0" * 64), "SEALED_HASH_MISMATCH"),
             "empreinte_brute": (_sealed_field("raw_sha256", "0" * 64), "SEALED_HASH_MISMATCH"),
             "nombre_de_lignes": (_sealed_field("lines", 7), "SEALED_HASH_MISMATCH"),
             "gzip_tronque": (broken_gzip, "I1_GZIP_UNREADABLE"),
             "deux_SEALED_identiques": (twice(), "SEALED_NOT_UNIQUE"),
             "deux_SEALED_contradictoires": (twice(lines=7), "SEALED_NOT_UNIQUE")}
    got = {k: _refused(root, k, *v) for k, v in cases.items()}
    return f"{len(got)} variantes refusées par le producteur et, producteur contourné, par le vérificateur.", {"refusals": got}


def _reseal(change):
    """Rewrite the day and its SEALED event coherently, so that only the content checks can catch it."""
    def tamper(w):
        p = w.sealed("20261220")
        raw = b"".join(change(gzip.decompress(p.read_bytes()).splitlines(keepends=True)))
        gz = arc.gzip_bytes(raw)
        p.write_bytes(gz)
        new = {"sha256": vlt.sha256(gz), "raw_sha256": vlt.sha256(raw), "bytes": len(gz), "lines": raw.count(b"\n")}
        edit_ledger(w, lambda e: [dict(e, **new)] if e.get("day") == "20261220" else [e])
    return tamper


def t07(root):
    def line(minute, **kw):
        return vlt.canonical(minute_record(minute, **kw)) + b"\n"
    first = d.at("20261220", "00:00")
    cases = {"minute_dupliquee": (_reseal(lambda x: x + [x[-1]]), "DUPLICATE"),
             "minutes_desordonnees": (_reseal(lambda x: [x[1], x[0]] + x[2:]), "DUPLICATE"),
             "minute_hors_date": (_reseal(lambda x: x + [line(first + 1440 * MIN)]), "I1_MINUTE_OUTSIDE_DAY"),
             "nature_melangee": (_reseal(lambda x: x + [line(first + 6 * MIN, nature="OBSERVATION")]), "NATURE_MISMATCH")}
    got = {k: _refused(root, k, *v) for k, v in cases.items()}
    return f"{len(got)} variantes au scellement cohérent refusées avec leur motif ; coffre sans trace du jour refusé.", {"refusals": got}


def t08(root):
    w = World(root)
    w.observe("20261220", [k for k in range(1440) if not 600 <= k < 610])
    w.observe("20261221", [0])
    s = w.night("20261221")
    day = s["days"][0]
    assert day["status"] == "VERIFIED" and s["all_conserved"]
    assert day["coverage"]["inner_missing"] == 10 and not day["coverage"]["complete"]
    assert day["coverage"]["inner_holes"][0]["from"] == "2026-12-20T10:00:00Z" and "trou de 10 min" in page.body(s)
    return "Sauvegarde vérifiée ; 1 430 / 1 440 minutes ; trou de 10 min dès 10:00 affiché.", {"coverage": day["coverage"]}


def t09(root):
    w = two_days(root)
    w.run("producer")
    lot = w.store.list("lots/20261220/")[0]
    flip(w.store.root / "objects" / lot)
    w.run("verifier")
    before = w.run("monitor")["days"][0]
    assert "20261220" not in w.receipts() and before["reason"] == "LOT_CORRUPT"
    s = w.night("20261222")                        # the producer sends copy 2, the altered copy 1 stays as evidence
    assert s["all_conserved"] and len(w.store.list("lots/20261220/")) == 2
    # after the receipt
    flip(w.store.root / "objects" / w.store.list("lots/20261221/")[0], 4)     # a gzip header byte: still readable
    hurt = w.run("monitor")["days"][1]
    assert hurt["status"] == "DEGRADED" and hurt["reason"] == "BUNDLE_CORRUPT"
    w.now += MIN
    w.run("verifier")
    w.now += MIN
    w.run("producer")
    assert w.run("monitor")["days"][1]["status"] == "VERIFIED"
    sha = w.receipts()["20261220"]["gz_sha256"]
    flip(w.store.root / "objects" / f"mirror/objects/{sha[:2]}/{sha}")
    w.now += MIN
    w.run("verifier")
    s = w.run("monitor")
    assert s["days"][0]["status"] == "DEGRADED" and s["days"][0]["reason"] == "OBJECT_CORRUPT" and not s["all_conserved"]
    return ("Lot altéré avant contrôle : rejeté sans reçu, copie 2 automatique. Lot altéré après reçu : dégradé, puis réparé "
            "par copie. Objet du coffre altéré : dégradé, action demandée.", {"alerts": [a["text"] for a in w.alerts()]})


def t10(root):
    facts = {}
    for step, role in (("copy_partial:lots/", "producer"), ("after_copy:", "producer"), ("after_ingest:", "verifier"),
                       ("copy_partial:mirror/accessions/", "verifier"), ("copy_partial:receipts/", "verifier")):
        w = two_days(Path(root) / step.replace(":", "_").replace("/", "_"))
        if role == "verifier":
            w.run("producer")
        assert child(lambda: w.run(role, hook=dies_at(step))) == 9
        w.run("monitor")
        assert not w.receipts()                    # interrupted on the first day: no success at all
        w.now += MIN
        put = w.run("producer")["bytes_put"]
        w.run("verifier")
        w.now += MIN
        s = w.run("monitor")
        assert s["all_conserved"] and w.vault.verify()["accessions"] == 2
        assert len(w.store.list("lots/")) == 2 and len(w.store.list("receipts/")) == 2
        lots = sum(len(w.store.read(n)) for n in w.store.list("lots/"))
        if role == "verifier":
            assert put < lots / 2                  # nothing but the status is transferred again
        facts[step] = {"bytes_sent_again": put, "bytes_of_lots": lots}
    return "5 coupures réelles (processus tué) : jamais de reçu, reprise sans doublon, aucun lot renvoyé s'il était arrivé.", facts


def t11(root):
    w = two_days(root)
    rogue = World(root, base="other-vps")
    rogue.observe("20261220", range(9), lag=300)
    rogue.observe("20261221", [0])
    w.run("producer")
    rogue.now = w.now + 1
    rogue.run("producer")
    s = w.night("20261222")
    assert s["days"][0]["status"] == "CONFLICT" and "20261220" not in w.receipts() and not w.revisions("20261220")
    assert len(w.store.list("lots/20261220/")) == 2 and s["days"][1]["status"] == "VERIFIED"
    rogue.observe("20261221", range(1, 4), lag=300)
    rogue.observe("20261222", [0])
    receipt = w.receipts()["20261221"]
    rogue.now = w.now + 1
    rogue.run("producer")
    s = w.run("monitor")
    assert s["days"][1]["status"] == "CONFLICT" and w.receipts()["20261221"] == receipt
    return ("Conflit isolé avant reçu comme après reçu : les deux lots gardés, aucun reçu nouveau ni réécrit, autre jour traité.",
            {"lots": w.store.list("lots/")})


def _outage(root, minutes=6):
    """Normal nights, then two nights without the producer, then its return. Returns (world, three states)."""
    w, views = World(root), {}

    def day(name, minutes_of_day, **night):        # the next day's minute 0 is what makes I1 seal this one
        w.observe(name, minutes_of_day)
        w.observe(d.next_day(name), [0])
        return w.night(d.next_day(name), **night)

    rest = range(1, minutes)
    day("20261220", range(1440 - min(minutes, 213), 1440))
    day("20261221", rest)
    verifier.replay(w.store, w.vault, w.root / "replay-1", now_ms=w.now)
    views["normal"] = w.run("monitor")
    day("20261222", rest, without=("producer",))
    views["panne"] = day("20261223", rest, without=("producer",))
    day("20261224", rest)
    verifier.replay(w.store, w.vault, w.root / "replay-2", now_ms=w.now)
    views["reprise"] = w.run("monitor")
    return w, views


def t12(root, minutes=6):
    w, views = _outage(root, minutes)
    out = views["panne"]
    assert views["normal"]["all_conserved"] and out["unresolved"] == ["20261222", "20261223"] and out["silent"] == ["producer"]
    assert {x["reason"] for x in out["days"] if x["day"] in out["unresolved"]} == {"CAUSE_UNKNOWN"}     # no cause without proof
    known = [w.revisions(x)[0]["t_known_ms"] for x in ("20261220", "20261221", "20261222", "20261223", "20261224")]
    assert views["reprise"]["all_conserved"] and known == sorted(known)
    assert views["reprise"]["last_replay"]["status"] == "IDENTICAL"
    kinds = [(a["kind"], sorted(a["incidents"])) for a in w.alerts()]
    assert kinds == [("ALERT", ["DAY/20261222", "SILENCE/producer"]), ("ALERT", ["DAY/20261223"]),
                     ("RECOVERY", ["DAY/20261222", "DAY/20261223", "SILENCE/producer"])], kinds
    return ("Alerte extérieure dès la première nuit, 2 jours en retard, rattrapés du plus ancien au plus récent, "
            "1 seul message de rétablissement.", {"alerts": [a["text"] for a in w.alerts()], "views": views})


def t13(root):
    w = World(root)
    w.observe("20261220")
    w.observe("20261221", range(6))
    w.night("20261221")
    for day in ("20261222", "20261223", "20261224"):       # the whole VPS is off: nothing is recorded
        s = w.night(day, without=("vps",))
    assert s["silent"] == ["producer"] and s["unresolved"] == ["20261221", "20261222", "20261223"]
    assert w.alerts("ALERT")[0]["incidents"]["SILENCE/producer"] == "PRODUCER_SILENT"
    w.observe("20261224", range(600, 606))
    w.observe("20261225", [0])
    s = w.night("20261225")
    by = {x["day"]: x for x in s["days"]}
    assert by["20261221"]["status"] == by["20261224"]["status"] == "VERIFIED" and not s["silent"]
    assert s["unresolved"] == ["20261222", "20261223"] and not s["all_conserved"]
    for x in ("20261222", "20261223"):
        assert by[x]["reason"] == "ABSENT_CAUSE_UNKNOWN" and by[x]["recorded"] is None and not w.store.list(f"lots/{x}/")
    assert sorted(w.alerts("RECOVERY")[-1]["incidents"]) == ["DAY/20261221", "SILENCE/producer"]
    return ("Silence détecté sans le producteur. Au retour : le 21 est récupéré, les 22 et 23 restent des lacunes, "
            "rien n'est inventé.", {"alerts": [a["text"] for a in w.alerts()]})


def t14(root):
    w = World(root)
    days = d.expected_days(START, d.at("20261229", "00:00"))
    for day in days:
        w.observe(day)
    w.observe("20261229", [0])                      # I1 itself purges what is older than seven days
    s = w.night("20261229")
    by = {x["day"]: x for x in s["days"]}
    lost = [x for x in by if by[x]["status"] == "LOST"]
    assert lost == ["20261220", "20261221"] and by["20261228"]["status"] == "VERIFIED" and not s["all_conserved"]
    assert by["20261220"]["detail"].startswith("PURGED:") and "2 journées ne sont pas sauvegardées" in page.body(s)
    assert [k for k in s["incidents"]] == ["LOSS/20261220", "LOSS/20261221"]
    w.now = d.at("20261230", "01:00")
    w.run("verifier")                               # later, even with a silent producer, the loss stays visible
    assert {x["day"] for x in w.run("monitor")["days"] if x["status"] == "LOST"} == set(lost)
    later = monitor.check(w.store, w.state, start="20261225", now_ms=w.now + 1)
    assert set(later["incidents"]) >= {"LOSS/20261220", "LOSS/20261221"} and not later["all_conserved"]
    return "Les 20 et 21, purgés par I1, restent « Perdus » avec la trace de purge ; 7 jours récents valides ; pas de vert global.", {}


def t15(root):
    w = two_days(root)
    for hhmm in ("01:00", "02:00", "03:00", "06:00"):
        w.now = d.at("20261222", hhmm)
        w.run("monitor")
    assert len(w.alerts()) == 1
    log = w.state / "alerts.jsonl"
    log.write_bytes(b"")                            # killed after saving its state, before sending
    book = json.loads((w.state / "incidents.json").read_bytes())
    book["outbox"] = [{"id": "x", "kind": "ALERT", "text": "", "incidents": {}, "at_ms": 0, "still_open": []}]
    (w.state / "incidents.json").write_bytes(vlt.canonical(book))
    w.run("monitor")
    w.run("monitor")
    assert len(w.alerts("ALERT")) == 1
    w.run("producer")                               # a deposit alone is not a recovery
    w.now += 1
    w.run("verifier")
    w.store.root.joinpath("objects", w.store.list("receipts/20261220")[0]).rename(w.root / "hidden")
    w.run("monitor")
    closed = [k for a in w.alerts("RECOVERY") for k in a["incidents"]]
    assert "DAY/20261220" not in closed
    (w.root / "hidden").rename(w.store.root / "objects/receipts/20261220.json")
    for _ in range(4):
        w.run("monitor")
    closed = [k for a in w.alerts("RECOVERY") for k in a["incidents"]]
    assert sorted(closed) == ["DAY/20261220", "DAY/20261221", "SILENCE/producer", "SILENCE/verifier"]
    return "8 relances : 1 alerte par incident, 1 rétablissement par incident, seulement après relecture des octets.", {}


def t16(root):
    w = World(root)
    w.observe("20261220")
    for day in ("20261221", "20261222", "20261223"):
        w.observe(day, [0])
        w.night(day)
        w.observe(day, range(1, 6))
    originals = {x: w.sealed(x).read_bytes() for x in ("20261220", "20261221", "20261222")}
    ref = recompute.recompute(w.vault)
    recompute.write_outputs(ref, w.root / "reference")
    reference = w.root / "reference" / "report.json"
    shutil.rmtree(w.vault.root)                     # producer and verifier are gone: only the store remains
    shutil.rmtree(w.base)
    mirror = w.store.root / "objects" / "mirror"
    r = restore.drill(mirror, reference, w.root / "restored")
    assert r["status"] == "IDENTICAL" and r["result_sha256"] == ref["result_sha256"]
    back = vlt.Vault(w.root / "restored" / "vault")
    for day, gz in originals.items():
        assert back.read_object(back.knowledge()[0][f"I1_DAY/{day}"][-1]["sha256"]) == gz
    shutil.copytree(mirror, w.root / "short")
    sorted((w.root / "short" / "accessions").iterdir())[-1].unlink()
    short = restore.drill(w.root / "short", reference, w.root / "r-short")["status"]
    shutil.copytree(mirror, w.root / "bad")
    sha = vlt.sha256(originals["20261221"])
    flip(w.root / "bad" / "objects" / sha[:2] / sha)
    bad = restore.drill(w.root / "bad", reference, w.root / "r-bad")["status"]
    assert short == "HEAD_MISMATCH" and bad == "REFUSED:OBJECT_CORRUPT"
    return ("VPS et vérificateur supprimés : restauration depuis le stockage seul, résultat identique, 3 jours identiques "
            "octet à octet. Contre-exemples : objet altéré refusé, dernier maillon manquant détecté.",
            {"result_sha256": r["result_sha256"], "altered": bad, "truncated": short})


def t17(root):
    w = World(root)
    w.observe("20261220")
    w.observe("20261221", range(5))
    ledger, open_day = w.ledger().read_bytes(), (w.base / "minutes/20261221.jsonl").read_bytes()
    (w.root / "manual.tar.gz").write_bytes(d.lot_bytes(SYN, {
        "minutes/20261220.jsonl.gz": ("I1_SEALED_DAY", w.sealed("20261220").read_bytes()), "ledger.jsonl": ("I1_LEDGER", ledger),
        "minutes/20261221.jsonl": ("I1_OPEN_DAY", open_day)}, w.now, w.root))
    w.vault.ingest(w.root / "manual.tar.gz")        # what the operator's manual MEM-0 extraction leaves
    cut = recompute.recompute(w.vault)
    w.observe("20261221", range(5, 9))
    w.observe("20261222", [0])
    s = w.night("20261222")
    revs = w.revisions("20261221")
    assert [r["change"] for r in revs] == ["NEW", "SEAL"] and s["all_conserved"]
    again = recompute.recompute(w.vault, cut["result"]["params"]["as_of_ms"])
    now = recompute.recompute(w.vault)
    assert again["result_sha256"] == cut["result_sha256"] != now["result_sha256"]
    seen = {x["day"]: x["minutes"]["recorded"] for x in now["result"]["populations"]["I1_MINUTES"]["days"]}
    assert seen["20261221"] == 9 and w.receipts()["20261220"]["vault"]["seq"] == 1
    return "Coupure antérieure inchangée ; le 21 scellé apparaît en révision 2 après elle ; le 20 n'est pas dupliqué.", {
        "cut": cut["result_sha256"], "after": now["result_sha256"]}


SCENARIOS = {
    "T01": (t01, "Jour sans registre, puis preuve valide", "Aucun succès, puis 1 révision attestée et 1 reçu"),
    "T02": (t02, "Révision identique déjà non attestée", "Blocage explicite, historique intact"),
    "T03": (t03, "Lot du 20 (partiel) et 21 ouvert", "213 minutes, aucun reçu pour le 21"),
    "T04": (t04, "Rapports différés", "Sauvegarde avant rapport, rattachement unique"),
    "T05": (t05, "Tentatives identiques puis concurrentes", "Un seul dépôt logique, aucun reçu contradictoire"),
    "T06": (t06, "Taille, empreintes, gzip, lignes, deux SEALED", "Chaque variante refusée"),
    "T07": (t07, "Minute dupliquée, désordonnée, hors date, nature", "Refus motivé, coffre intact"),
    "T08": (t08, "Trou interne, scellement valide", "Sauvegarde vérifiée, trou visible"),
    "T09": (t09, "Octet altéré avant ou après le reçu", "Pas de succès, état dégradé"),
    "T10": (t10, "Coupures pendant et après la copie, après ingestion", "Pas de faux succès, reprise sans doublon"),
    "T11": (t11, "Deux contenus pour un jour", "Conflit isolé, deux preuves gardées"),
    "T12": (t12, "48 h sans export", "Alerte extérieure, rattrapage dans l'ordre"),
    "T13": (t13, "VPS arrêté, rien d'observé", "Silence détecté, lacune maintenue"),
    "T14": (t14, "Jour ancien purgé, jour récent valide", "Perte visible, pas de vert global"),
    "T15": (t15, "Relances du surveillant", "Une alerte, un rétablissement"),
    "T16": (t16, "Trois dépôts, restauration à neuf", "Chaîne vérifiée, empreinte identique"),
    "T17": (t17, "Jour ouvert prolongé puis scellé", "Coupure inchangée, nouvelle révision"),
}
REAL_ONLY = {"T03": "partie réelle", "T18": "Restauration du coffre OBSERVATION fourni"}


def forbid_network():
    def hook(event, _args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto", "socket.bind"):
            raise RuntimeError("NETWORK_FORBIDDEN_IN_BENCH:" + event)
    sys.addaudithook(hook)


def run_all(out, *, full=True):
    forbid_network()
    out = Path(out).resolve()
    if vlt.__file__ and Path(vlt.__file__).resolve().parents[2] in out.parents:
        raise SystemExit("REFUS : la sortie du banc doit rester hors du dépôt")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows, views = [], {}
    for ident, (fn, title, expected) in SCENARIOS.items():
        t = time.monotonic()
        try:
            got, evidence = fn(out / "work" / ident, *([1440] if ident == "T12" and full else []))
            status = "PASS"
        except Exception as exc:                   # a crash of the bench is a failure, never a skip
            got, evidence, status = f"{exc.__class__.__name__}: {exc}", {}, "FAIL"
        views = evidence.pop("views", views)
        for name, state in views.items() if ident == "T12" else ():
            (out / f"page-{name}.html").write_text(page.html(state, note="Banc MEM-1, données synthétiques, horloge simulée"))
            (out / f"etat-{name}.json").write_bytes(vlt.canonical(state))
        rows.append({"id": ident, "title": title, "expected": expected, "obtained": got, "status": status,
                     "seconds": round(time.monotonic() - t, 2), "evidence": evidence})
        print(f"{ident} {status} {rows[-1]['seconds']:.1f}s {got}", flush=True)
    rows.append({"id": "T18", "title": REAL_ONLY["T18"], "expected": "Empreinte réelle de référence retrouvée",
                 "obtained": "Pièce privée nécessaire : commande « private ».", "status": "NOT_RUN", "seconds": 0, "evidence": {}})
    doc = {"schema": "cat-mem1-bench/1", "code_sha256": d.code_sha256(), "python": sys.version.split()[0],
           "nature": SYN, "network": "FORBIDDEN", "real_part_not_run": REAL_ONLY, "rows": rows}
    (out / "resultats.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True))
    if views:
        (out / "demonstration.html").write_text(page.demonstration(views, rows))
    return 0 if all(r["status"] != "FAIL" for r in rows) else 1
