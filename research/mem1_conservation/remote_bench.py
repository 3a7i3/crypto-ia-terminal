"""P3 bench: scenarios P3-01 to P3-14 on the simulated service. Offline, SYNTHETIC minutes, injected clock.

``python3 -m research.mem1_conservation remote-bench --out DIR``. The verifier and the monitor get a new working
directory at every run and lose it afterwards; only the simulated bucket lasts.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from observability.meo_observatory import archive as arc
from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import bench, cloud, day as d, months as mth, remote, restoration, simulated as sim
from research.mem1_conservation.bench import MIN, SYN
from research.mem1_conservation.store import EXISTS, no_hook

NIGHT = (("00:15", "producer"), ("00:20", "verifier"), ("00:30", "producer"), ("00:35", "verifier"), ("01:00", "monitor"),
         ("01:30", "producer"), ("01:35", "verifier"), ("05:30", "producer"), ("05:35", "verifier"), ("05:40", "restore"),
         ("06:00", "monitor"))


class Killed(BaseException):
    """The process stops here."""


class World(bench.World):
    """One VPS and one bucket. No verifier directory, no monitor directory."""

    def __init__(self, root, *, base="vps", start=bench.START):
        self.root, self.start, self.base = Path(root), start, Path(root) / base
        self.root.mkdir(parents=True, exist_ok=True)
        self.now, self._t0, self.sent, self.spent = 0, time.monotonic_ns(), [], {}
        self.google = sim.Google(lambda: self.now)
        self.stores = {"producer": self.client(remote.InstanceIdentity, vm=sim.VM, provider=sim.PROVIDER)}
        for role in ("verifier", "monitor", "operator"):
            self.stores[role] = self.client(remote.ServiceIdentity, account=role)

    def client(self, identity, *, vm=None, account=None, **kw):
        send = self.google.host(vm=vm, account=account)
        return remote.RemoteStore(send, sim.BUCKET, identity(send, lambda: self.now, **kw))

    def clock(self):
        return self.now + (time.monotonic_ns() - self._t0) // 1_000_000

    def run(self, role, hook=no_hook, **kw):
        if role == "producer":
            return cloud.produce(self.base, self.stores[role], start=self.start, nature=SYN, now_ms=self.now, hook=hook)
        if role == "monitor":
            return cloud.check(self.stores[role], kw.get("notify", self.sent.append), start=self.start, now_ms=self.now)
        with tempfile.TemporaryDirectory(dir=self.root) as work:
            return cloud.verify(self.stores["verifier"], Path(work) / "w", start=self.start, nature=SYN, now_ms=self.now,
                                replay=role == "restore", hook=hook, clock_ms=self.clock)

    def night(self, day, without=(), report=True, replay=True):
        state = None
        if report and "vps" not in without:
            self.now = max(self.now, d.at(day, "00:05"))
            self.report(d.expected_days(self.start, self.now)[-1])
        for hhmm, role in NIGHT:
            self.now = max(self.now, d.at(day, hhmm))
            if role in without or (role == "producer" and "vps" in without) or (role == "restore" and not replay):
                continue
            got = self.run(role)
            state = got if role == "monitor" else state
        return state

    def live(self, days, **kw):
        """Full days: the rest of each day is observed, the next one starts, its night runs."""
        state = None
        for day in days:
            self.observe(day, [0] if day == self.start else range(1, 3))
            after = d.next_day(day)
            self.observe(after, [0])
            state = self.night(after, **kw)
        return state

    def names(self, prefix=""):
        return sorted(n for n in self.google.objects if n.startswith(prefix))

    def receipts(self):
        return {n[9:17]: d.unsign(self.google.objects[n]["data"]) for n in self.names("receipts/")}

    def alerts(self, kind=None):
        return [n for n in self.sent if kind in (None, n["kind"])]

    def chain(self, month="202612"):
        return d.read_chain(mth.MonthView(self.stores["operator"], month))

    def restored(self, name, **kw):
        return restoration.restore(self.stores["operator"], self.root / name, **kw)


def two_days(root):
    w = World(root)
    for day in ("20261220", "20261221"):
        w.observe(day)
    w.observe("20261222", [0])
    w.now = d.at("20261222", "00:14")
    return w


def refused(fn, *kinds):
    try:
        fn()
    except remote.StoreError as exc:
        assert not kinds or exc.kind in kinds, exc
        return exc.kind
    raise AssertionError("ACCEPTED")


def days_between(first, last):
    out = [first]
    while out[-1] < last:
        out.append(d.next_day(out[-1]))
    return out


# ---- scenarios --------------------------------------------------------------------------------------

def p01(root):
    w = two_days(root)
    s = w.night("20261222")
    assert s["all_clear"] and set(w.receipts()) == {"20261220", "20261221"}
    assert len(w.names("lots/20261221/")) == len(w.names("receipts/20261221")) == 1
    assert not [n for n in w.names() if "20261222" in n]
    before = len(w.names("mirror/"))
    w.now += MIN
    w.run("verifier")
    assert len(w.names("mirror/")) == before
    return "J−1 déposé et reçu une fois ; la journée ouverte ne laisse aucune trace.", {"receipt": w.receipts()["20261221"]}


def p02(root):
    w = two_days(root)
    g, provider = w.google, sim.PROVIDER
    twin = dict(sim.VM, instance_id="2222")
    cases = {"autre instance, même compte": w.client(remote.InstanceIdentity, vm=twin, provider=provider),
             "autre zone": w.client(remote.InstanceIdentity, vm=dict(sim.VM, zone="europe-west1-b"), provider=provider),
             "autre projet": w.client(remote.InstanceIdentity, vm=dict(sim.VM, project_id="other"), provider=provider),
             "mauvaise audience": w.client(remote.InstanceIdentity, vm=sim.VM, provider=provider + "x"),
             "sans identité": w.client(remote.InstanceIdentity, provider=provider)}
    forged = g.host(vm=sim.VM)

    def replacing(change):
        def send(method, url, headers, body):
            if url == remote.STS:
                q = json.loads(body)
                body = json.dumps(dict(q, subjectToken=change(q["subjectToken"]))).encode()
            return forged(method, url, headers, body)
        return remote.RemoteStore(send, sim.BUCKET, remote.InstanceIdentity(send, lambda: w.now, provider))
    cases["preuve expirée"] = replacing(lambda _t: g.instance_token(sim.VM, "https:" + provider, lifetime_s=-1))
    cases["signature altérée"] = replacing(lambda t: t[:-1] + ("0" if t[-1] != "0" else "1"))
    got = {}
    for name, store in cases.items():
        got[name] = [refused(lambda s=store, o=op: o(s)) for op in (
            lambda s: s.put_new("lots/x", b"1"), lambda s: s.read("receipts/20261220.json"), lambda s: s.list("receipts/"))]
    assert not g.objects and not g.calls
    # a token that ends in the middle of the work is renewed; a disabled provider stops the producer at the next exchange
    good = w.stores["producer"]
    good.put_new("waiting/a", b"1")
    w.now += 2 * 3_600_000
    good.put_new("waiting/b", b"1")
    assert g.rejected == 0                         # renewed before its end, not after a refusal
    g._tokens.clear()                              # withdrawn early: one refusal, one new token
    assert good.read("waiting/a") == b"1" and g.rejected == 1
    g.disabled = True
    w.now += 2 * 3_600_000
    refused(lambda: good.put_new("waiting/c", b"1"), remote.UNAUTHENTICATED)
    assert w.names() == ["waiting/a", "waiting/b"]
    return f"{len(cases)} identités refusées pour créer, lire et lister ; jeton renouvelé ; fournisseur désactivé : arrêt.", {"refusals": got}


def p03(root):
    w = two_days(root)
    w.night("20261222")
    folders = ("lots/", "waiting/", "reports/", "status/producer/", "receipts/", "report-receipts/", "rejects/", "mirror/",
               "replays/", "inventory/", "status/verifier/", "monitor/", "ailleurs/")
    matrix = {}
    for role, grant in sim.GRANTS.items():
        s = w.stores[role]
        for f in folders:
            may = f in grant["create"]
            if may:
                assert s.put_new(f + "zz-essai", b"1") == "CREATED" and s.put_new(f + "zz-essai", b"2") == EXISTS
                assert w.google.objects.pop(f + "zz-essai")["data"] == b"1"
            else:
                refused(lambda: s.put_new(f + "zz-essai", b"1"), remote.CREATE_UNCERTAIN)
            sees = f.startswith(tuple(grant["read"]))
            if sees:
                assert s.read(f + "absent") is None
                s.list(f)
            else:
                refused(lambda: s.read(f + "absent"), remote.FORBIDDEN)
                refused(lambda: s.list(f), remote.FORBIDDEN)
            matrix[f"{role} {f}"] = ("crée " if may else "") + ("lit" if sees else "")
        if role == "producer":
            refused(lambda: s.list(""), remote.FORBIDDEN)      # no name outside its folders is ever shown
        status, _h, _b = w.google.host()("DELETE", s._object(w.names("lots/")[0]),
                                         {"Authorization": "Bearer " + s.identity.token()}, None)
        assert status == 403 and not any(hasattr(s, x) for x in ("delete", "replace", "overwrite"))
    raw = w.names("receipts/")[0]
    held = w.google.objects[raw]["data"]
    refused(lambda: w.stores["producer"].put_new(raw, b"faux"), remote.CREATE_UNCERTAIN)
    assert w.google.objects[raw]["data"] == held
    return f"{len(matrix)} couples rôle × dossier conformes ; ni remplacement, ni suppression, ni faux reçu.", {"matrix": matrix}


def p04(root):
    got = {}
    for name, action, forbidden in (("réponse perdue après écriture", "lost_after", False), ("requête perdue", "lost_before", False),
                                    ("présent annoncé par 403", "lost_after", True)):
        w = two_days(root / name.replace(" ", "-"))
        w.google.exists_answers_403 = forbidden
        w.google.fail("create", "lots/20261220/", action)
        state = w.run("producer")["days"][0]["state"]
        assert state == {("lost_after", False): "ALREADY_DEPOSITED", ("lost_before", False): "DEPOSITED",
                         ("lost_after", True): "STORE_UNREACHABLE"}[action, forbidden]
        assert not w.receipts()                    # whatever the producer believes, only the verifier concludes
        s = w.night("20261222")
        assert s["all_clear"] and len(w.names("lots/20261220/")) == 1, s["incidents"]
        got[name] = state
    # stopped after the copy: the next attempt has another envelope (its time), the same minutes; no false conflict
    w = two_days(root / "arret")
    try:
        w.run("producer", _dies("after_copy:20261220"))
        raise AssertionError
    except Killed:
        pass
    assert w.night("20261222")["all_clear"] and len(w.names("lots/20261220/")) == 1
    # someone else's bytes under the same name: refused by the verifier, a second copy repairs, nothing is replaced
    w = two_days(root / "autre")
    name = d.lot_name("20261220", vlt.sha256(w.sealed("20261220").read_bytes()))
    w.google.put(name, b"autre contenu")
    s = w.night("20261222")
    assert w.google.objects[name]["data"] == b"autre contenu" and s["all_clear"] and len(w.names("lots/20261220/")) == 2
    # an unreadable upload answer or a persistent failure is an error, never a success
    st = w.stores["producer"]
    w.google.fail("create", "waiting/panne", 503, times=9)
    refused(lambda: st.put_new("waiting/panne", b"1"), remote.UNAVAILABLE)
    assert "waiting/panne" not in w.google.objects
    return "Coupures, 412, 403 et contenu étranger : un lot retenu, aucun faux succès, aucun faux conflit.", {"states": got}


def _dies(prefix):
    def hook(step):
        if step.startswith(prefix):
            raise Killed(step)
    return hook


def p05(root):
    w = two_days(root)
    s = w.night("20261222")
    g, st = w.google, w.stores["verifier"]
    g.page = 5
    whole = w.names()
    assert st.list("") == whole and g.calls["verifier", "list"] > len(whole) // 5
    for action in (429, 500, 503, "lost_before", "lost_after"):
        g.fail("list", "", action, times=2, skip=2)   # recovered inside the same page
        assert st.list("") == whole
        g.fail("list", "", action, times=9, skip=2)   # not recovered: no list at all
        refused(lambda: st.list(""), remote.LIST_INCOMPLETE)
        g.faults.clear()
    g.fail("list", "", 403, skip=2)
    refused(lambda: st.list(""), remote.FORBIDDEN)
    assert st.read("receipts/20250101.json") is None
    for action, kind in ((403, remote.FORBIDDEN), (429, remote.RATE_LIMITED), (500, remote.UNAVAILABLE), ("lost_before", remote.TIMEOUT)):
        g.fail("read", "receipts/", action, times=9)
        refused(lambda: st.read("receipts/20261220.json"), kind)
        g.faults.clear()
    # whole roles: nothing is written, nothing is concluded
    w.now += MIN
    count, sent = len(g.objects), len(w.sent)
    for role, op, prefix in (("monitor", "list", "receipts/"), ("monitor", "read", "receipts/"), ("verifier", "list", "mirror/"),
                             ("verifier", "read", "mirror/")):
        g.fail(op, prefix, 503, times=99)
        refused(lambda: w.run(role))
        g.faults.clear()
    assert len(g.objects) == count and len(w.sent) == sent and s["all_clear"] and w.run("monitor")["all_clear"]
    return "Listes multi-pages complètes ou refusées ; 404 seul vaut absence ; un rôle gêné n'écrit et ne conclut rien.", {}


def p06(root):
    w = two_days(root / "vps")
    assert w.night("20261222")["all_clear"]
    for day in ("20261223", "20261224"):           # the machine is off for 48 hours
        s = w.night(day, without=("vps",))
    assert s["silent"] == ["producer"] and s["unresolved"] == ["20261222", "20261223"]
    w.observe("20261225", [0])
    s = w.night("20261225", report=False)
    states = {x["day"]: x["status"] for x in s["days"]}
    assert states["20261222"] == "VERIFIED" and states["20261223"] == states["20261224"] == "NO_RECEIPT"
    e = two_days(root / "export")
    e.night("20261222")
    for day in ("20261222", "20261223"):           # only the export stops, I1 goes on
        s = e.live([day], without=("producer",)) if day != "20261222" else (e.observe(day, range(1, 3)), e.observe("20261223", [0]),
                                                                            e.night("20261223", without=("producer",)))[2]
    assert len(s["unresolved"]) == 2 and not s["all_clear"]
    e.live(["20261224"])
    s = e.run("monitor")
    assert not s["unresolved"] and s["all_conserved"]
    return ("VPS arrêté 48 h : le 22 rattrapé, les 23 et 24 restent des lacunes. Export seul arrêté : tout est rattrapé.",
            {"vps": states})


def p07(root):
    w = two_days(root)
    w.night("20261222")
    w.observe("20261222", range(1, 3))
    w.observe("20261223", [0])
    w.now = d.at("20261223", "01:00")
    for _ in range(6):                             # a new working directory each time: only the bucket remembers
        w.now += MIN
        s = w.run("monitor")
    opened = {k: v["since_ms"] for k, v in s["incidents"].items()}
    assert set(opened) == {"DAY/20261222", "SILENCE/producer", "SILENCE/verifier"} and len(w.alerts("ALERT")) == 1
    assert set(opened.values()) == {d.at("20261223", "01:01")}
    w.night("20261223")
    for _ in range(3):
        w.now += MIN
        s = w.run("monitor")
    told = [k for n in w.alerts("RECOVERY") for k in n["incidents"]]
    assert s["all_clear"] and sorted(told) == sorted(opened) and len({n["id"] for n in w.sent}) == len(w.sent)
    # stopped between writing and sending, then between sending and recording: said again with the same id, never lost
    for after_send in (False, True):
        w.now += MIN
        w.google.objects.pop(w.names("receipts/20261221")[0]) if not after_send else w.google.objects.pop(w.names("receipts/20261220")[0])
        said = []

        def cut(note):
            if after_send:
                said.append(note)
            raise Killed
        try:
            w.run("monitor", notify=cut)
            raise AssertionError
        except Killed:
            pass
        w.now += MIN
        w.run("monitor", notify=said.append)
        assert len({n["id"] for n in said}) == 1 and len(said) == 1 + after_send, said
    # two monitors at once: one entry, one voice
    w.now += MIN
    twin = []
    w.google.objects.pop(w.names("report-receipts/")[0])
    real = w.stores["monitor"].put_new

    busy = []

    def first(name, data):
        if not busy:
            busy.append(1)
            cloud.check(w.client(remote.ServiceIdentity, account="monitor"), twin.append, start=w.start, now_ms=w.now)
        return real(name, data)
    w.stores["monitor"].put_new = first
    mine = []
    assert w.run("monitor", notify=mine.append)["superseded"] and not mine
    del w.stores["monitor"].put_new
    # an unreadable memory stops the monitor instead of starting again from nothing
    w.google.rot(w.names("monitor/")[-1])
    try:
        w.run("monitor")
        raise AssertionError
    except vlt.Refusal:
        pass
    return "6 contrôles sans mémoire locale : 1 alerte, 1 rétablissement par incident ; coupure à l'envoi : redite avec le même numéro.", {
        "alerts": len(w.sent)}


def p08(root):
    w = two_days(root)
    w.run("producer")
    other = []

    def interleave(step):
        if step.startswith("after_ingest:20261220") and not other:
            other.append(1)
            w.now += 1
            other.append(w.run("verifier"))        # a whole second verifier, between the accession and its copy
    first = w.run("verifier", hook=interleave)
    assert len(w.names("receipts/")) == 2 and {x["state"] for x in first["months"]["202612"]["days"]} == {"VERIFIED"}
    for step in ("after_ingest:20261220", "after_ingest:20261221"):
        c = two_days(root / step[-8:])
        c.run("producer")
        try:
            c.run("verifier", hook=_dies(step))
            raise AssertionError
        except Killed:
            pass
        assert step[-8:] not in c.receipts()
        assert c.night("20261222")["all_clear"]
        _shas, records, broken = c.chain()
        assert broken is None and sum(i["key"] == f"I1_DAY/{step[-8:]}" for r in records for i in r["items"]) == 1
    # stopped once the accession is in the store and before the receipt
    c = two_days(root / "recu")
    c.run("producer")
    c.google.fail("create", "receipts/20261220", 503, times=4)
    c.run("verifier")
    assert "20261220" not in c.receipts() and c.names("mirror/202612/accessions/")
    s = c.night("20261222")
    _shas, records, broken = c.chain()
    assert s["all_clear"] and broken is None
    assert sum(i["key"] == "I1_DAY/20261220" for r in records for i in r["items"]) == 1
    s = w.night("20261222")
    assert s["all_clear"] and w.chain()[2] is None
    return "Deux vérificateurs entrelacés et trois arrêts : une seule chaîne, un maillon par jour, aucun reçu perdu.", {"links": len(w.chain()[0])}


def p09(root):
    got = {}
    for what in ("dernier maillon perdu", "dernier maillon altéré", "objet altéré", "chaîne raccourcie avec ses reçus",
                 "dernier maillon vide", "dernier maillon coupé"):
        w = two_days(root / what.replace(" ", "-"))
        assert w.night("20261222")["all_clear"]
        g, last = w.google, w.names("mirror/202612/accessions/")[-1]
        sha = w.receipts()["20261221"]["gz_sha256"]
        name = f"mirror/202612/objects/{sha[:2]}/{sha}" if what == "objet altéré" else last
        saved = {n: dict(it) for n, it in g.objects.items()}
        if what == "dernier maillon perdu":
            g.objects.pop(name)
        elif what == "chaîne raccourcie avec ses reçus":   # everything that names the last links goes too
            for n in w.names("mirror/202612/accessions/")[1:] + w.names("receipts/20261221") + w.names("report-receipts/") + w.names("status/verifier/"):
                g.objects.pop(n)
        elif what in ("dernier maillon vide", "dernier maillon coupé"):
            data = g.objects[name]["data"]
            g.put(name, b"" if "vide" in what else data[:-1])
            kept, proofs = dict(g.objects), set(w.names("mirror/") + w.names("receipts/"))
            w.now += MIN
            part = w.run("verifier")["months"]["202612"]
            assert part["vault"]["refusal"].startswith("MIRROR_INCOMPLETE:")
            assert {x["state"] for x in part["days"]} == {"MIRROR_INCOMPLETE"}
            assert set(w.names("mirror/") + w.names("receipts/")) == proofs
            assert all(g.objects[n] is it for n, it in kept.items())     # nothing added beside it, repaired or erased
        else:
            g.rot(name)
        w.now += MIN
        s = w.run("monitor")
        assert not s["all_conserved"] and len(w.alerts("ALERT")) == 1, what
        got[what] = {k: v["reason"] for k, v in s["incidents"].items()}
        assert what == "objet altéré" or got[what]["CHAIN/202612"] == (
            "LINK_ALTERED" if "maillon altéré" in what else "LINK_LOST" if "perdu" in what or "chaîne" in what else "LINK_INCOMPLETE")
        assert not w.restored("avant")["ok"]
        g.objects.update({n: it for n, it in saved.items() if g.objects.get(n) != it})   # put back from a sound copy
        w.now += MIN
        s = w.run("monitor")
        chain = [k for k in got[what] if k.startswith("CHAIN")]
        assert not chain or s["incidents"][chain[0]]["reason"] == "RESTORATION_DUE"
        w.now += MIN
        w.run("restore")
        w.now += MIN
        assert w.run("monitor")["all_clear"] and w.restored("apres")["ok"]
    return "Six atteintes vues au contrôle suivant ; chaîne close seulement après restauration complète.", {"incidents": got}


def p10(root):
    w = two_days(root)
    w.night("20261222")
    w.live(["20261222", "20261223"])
    originals = {x: w.sealed(x).read_bytes() for x in ("20261220", "20261221", "20261222", "20261223")}
    shutil.rmtree(w.base)
    r = w.restored("neuf")
    m = r["months"]["202612"]
    assert r["ok"] and m["current"]["status"] == m["historical"]["status"] == "IDENTICAL" and m["expected_head"] == m["head"]
    v = vlt.Vault(w.root / "neuf" / "202612" / "coffre")
    assert all(v.read_object(m["days"][x]) == gz for x, gz in originals.items())
    # the same from a plain copy of the bucket, without the service
    w.google.export(w.root / "copie")
    copy = restoration.restore(restoration.Export(w.root / "copie"), w.root / "hors-ligne")
    assert copy["ok"] and copy["months"]["202612"]["days"] == m["days"]
    # a chain that is only shorter is coherent with itself: the expected head is what refuses it
    for n in sorted((w.root / "copie/mirror/202612/accessions").iterdir())[-1:]:
        n.unlink()
    short = restoration.restore(restoration.Export(w.root / "copie"), w.root / "courte")["months"]["202612"]["status"]
    shutil.rmtree(w.root / "copie/monitor")
    blind = restoration.restore(restoration.Export(w.root / "copie"), w.root / "aveugle")["months"]["202612"]["status"]
    assert short == "HEAD_MISMATCH" and blind == "HEAD_NOT_PROVEN"
    return ("VPS et vérificateur absents : tête courante et coupure précédente identiques, 4 jours identiques octet à octet, "
            "aussi depuis une copie hors ligne. Copie raccourcie : refusée.", {"months": r["months"], "short": short, "blind": blind})


def p11(root):
    w = two_days(root)
    w.now = d.at("20261222", "00:05")
    w.report("20261221")
    path = w.base / "reports" / "20261221.json"
    good = path.read_bytes()
    path.chmod(0o600)
    path.write_bytes(good.replace(b'"20261221"', b'"20261220"', 1))
    assert path.read_bytes() != good
    s = w.night("20261222", report=False)
    assert s["all_conserved"] and s["incidents"]["REPORT/20261221"]["reason"] == "REPORT_MISMATCH" and not w.names("report-receipts/")
    path.write_bytes(good)
    w.now += MIN
    for role in ("producer", "verifier", "monitor"):
        s = w.run(role)
    assert s["all_clear"] and len(w.names("reports/20261221/")) == 2 and len(w.names("report-receipts/")) == 1
    late = two_days(root / "registre")
    ledger = late.ledger().read_bytes()
    late.ledger().unlink()
    s = late.night("20261222", report=False)
    assert {x["reason"] for x in s["days"]} == {"AWAITING_PROOF"} and not late.names("lots/")
    late.sealed("20261220").unlink()
    late.observe("20261223", [0])
    late.ledger().write_bytes(ledger + late.ledger().read_bytes())
    s = late.night("20261223", report=False)
    assert s["all_conserved"] and set(late.receipts()) == {"20261220", "20261221", "20261222"}
    return "Rapport faux gardé à part puis remplacé par le juste ; registre tardif repris ; sans rapport, minutes reçues.", {}


def p13(root):
    start = "20261228"
    w = World(root, start=start)
    w.live(days_between(start, "20261230"))
    # the 31st is sealed but the export is stopped for the first four nights of January
    s = w.live(days_between("20261231", "20270103"), without=("producer",))
    assert "20261231" in s["unresolved"]
    s = w.live(days_between("20270104", "20270108"), replay=False)
    assert s["all_conserved"] and not w.names("inventory/")
    held = len(w.names("receipts/202612"))
    s = w.live(days_between("20270109", "20270111"))
    assert w.names("inventory/") == ["inventory/202612.json"] and s["months"]["202612"]["closed"] and s["all_clear"], s["incidents"]
    inv = d.unsign(w.google.objects["inventory/202612.json"]["data"])
    assert set(inv["days"]) == set(days_between(start, "20261231")) and held == 4 and not inv["absent"]
    assert set(w.receipts()) == set(days_between(start, "20270111")) and w.chain("202701")[2] is None
    r = w.restored("deux-mois")
    assert r["ok"] and list(r["months"]) == ["202612", "202701"]
    # a closed month: replacement and loss are seen at once, silent rot within the rotation, a late piece is not taken in
    g, seen = w.google, {}
    lot = w.names("lots/20261230/")[0]
    for what in ("remplacé", "perdu", "pièce tardive"):
        saved = dict(g.objects[lot])
        if what == "remplacé":
            g.put(lot, saved["data"][::-1])        # same size: only the hash differs
        elif what == "perdu":
            g.objects.pop(lot)
        else:
            g.put("lots/20261229/" + "0" * 64 + "-1.tar.gz", b"x")
        w.now += MIN
        s = w.run("monitor")
        seen[what] = s["incidents"]["ARCHIVE/202612"]["reason"]
        g.objects[lot] = saved
        g.objects.pop("lots/20261229/" + "0" * 64 + "-1.tar.gz", None)
        w.now += MIN
        assert w.run("monitor")["all_clear"]
    g.rot(lot)
    s, nights = None, 0
    while not (s and "ARCHIVE/202612" in s["incidents"]):
        nights += 1
        assert nights <= cloud.ROTATION_DAYS
        w.now += d.DAY_MS
        s = w.run("monitor")
    w.now += d.DAY_MS
    assert "ARCHIVE/202612" in w.run("monitor")["incidents"]   # it does not close because the rotation has moved on
    g.rot(lot)
    w.now += MIN
    assert "ARCHIVE/202612" not in w.run("monitor")["incidents"]
    # a lost inventory is not made again from what is left
    lost = g.objects.pop("inventory/202612.json")
    w.now += MIN
    assert w.run("monitor")["incidents"]["ARCHIVE/202612"]["reason"] == "INVENTORY_LOST"
    g.objects["inventory/202612.json"] = lost
    # a month with a day lost for good is closed with that day named
    p = World(root / "perte", start=start)
    p.live(days_between(start, "20261229"))
    for day in days_between("20261230", "20270108"):
        p.observe(day, range(1, 3))
        p.observe(d.next_day(day), [0])
        p.night(d.next_day(day), without=("producer",), replay=False)
    s = p.live(days_between("20270109", "20270112"))
    inv = d.unsign(p.google.objects["inventory/202612.json"]["data"])
    assert inv["absent"] == {"20261230": "PURGED_AT_SOURCE", "20261231": "PURGED_AT_SOURCE"}, inv["absent"]
    assert all(f"LOSS/{x}" in s["incidents"] for x in inv["absent"]) and not s["all_conserved"]
    return ("Jour en retard reçu dans son mois, décembre clos une fois, deux mois restaurés ; atteintes au mois clos vues ; "
            f"altération muette vue en {nights} jour(s).", {"closed_month": seen, "absent": inv["absent"], "rot_seen_after_days": nights})


def p14(root):
    w = two_days(root)
    assert w.night("20261222")["all_clear"]
    budget = arc.budgets(arc.CAP_BYTES)["ledger"]
    line = vlt.canonical({"at_ms": 1, "event": "DUPLICATE_MINUTE", "last_minute_start_ms": 1, "minute_start_ms": 1}) + b"\n"

    def fill(share):
        with open(w.ledger(), "ab") as f:
            f.write(line * ((int(budget * share) - w.ledger().stat().st_size) // len(line)))
    fill(0.51)
    w.observe("20261222", range(1, 3))
    w.observe("20261223", [0])
    s = w.night("20261223")
    assert s["incidents"]["LEDGER/I1"]["reason"] == "LEDGER_HALF_FULL" and s["all_conserved"] and not s["all_clear"]
    fill(1)
    w.observe("20261223", range(1, 3))
    w.observe("20261224", [0])
    s = w.night("20261224", report=False)
    assert s["incidents"]["LEDGER/I1"]["reason"] == "LEDGER_FULL" and s["unresolved"] == ["20261223"]
    assert not w.sealed("20261223").exists() and s["incidents"]["DAY/20261223"]["reason"] == "NOT_SEALED_YET"
    first = [k for n in w.alerts("ALERT") for k in n["incidents"]]
    assert first.index("LEDGER/I1") < first.index("DAY/20261223")
    return "Alerte à 50 % alors que tout est conservé ; registre plein : I1 ne scelle plus, le jour reste ouvert et signalé.", {}


def p12(root, horizons=(1, 7, 30, 60)):
    """Calls, bytes and objects of one night at each age (days of 3 minutes: only the counts are meaningful)."""
    w, rows = World(root), {}
    days = days_between(w.start, "20270228")[:max(horizons)]
    for k, day in enumerate(days, 1):
        w.observe(day, [0] if day == w.start else range(1, 3))
        w.observe(d.next_day(day), [0])
        w.google.calls.clear()
        w.google.bytes_out.clear()
        t = time.monotonic()
        s = w.night(d.next_day(day), replay=k in horizons or k > max(horizons) - 3 or k == 25)
        assert s["all_conserved"], s["incidents"]
        if k in horizons:
            c = w.google.calls
            by = {op: sum(v for (_r, o), v in c.items() if o == op) for op in ("create", "list", "read")}
            rows[k] = {"calls": by, "by_role": {f"{r}.{o}": v for (r, o), v in sorted(c.items())},
                       "bytes_read": dict(w.google.bytes_out), "objects": len(w.google.objects),
                       "seconds": round(time.monotonic() - t, 2), "closed_months": len(w.names("inventory/"))}
    last = rows[max(rows)]["calls"]
    assert last["list"] < 2 * rows[30]["calls"]["list"] and last["read"] < 2.5 * rows[30]["calls"]["read"]
    return "Appels par nuit : " + " ; ".join(f"J{k} {sum(r['calls'].values())}" for k, r in rows.items()) + ".", {"nights": rows}


SCENARIOS = {
    "P3-01": (p01, "Dépôt de J−1, journée ouverte"), "P3-02": (p02, "Identités refusées"),
    "P3-03": (p03, "Droits de chaque rôle"), "P3-04": (p04, "Créations concurrentes et coupures"),
    "P3-05": (p05, "Listes et pannes du stockage"), "P3-06": (p06, "VPS perdu ou export arrêté"),
    "P3-07": (p07, "Surveillant sans mémoire locale"), "P3-08": (p08, "Deux vérificateurs, arrêts"),
    "P3-09": (p09, "Chaîne ou objet altéré"), "P3-10": (p10, "Restauration depuis le vide"),
    "P3-11": (p11, "Rapports et registre tardif"), "P3-12": (p12, "Mesures par horizon"),
    "P3-13": (p13, "Changement de mois et clôture"), "P3-14": (p14, "Registre I1 presque plein"),
}


def run_all(out):
    bench.forbid_network()
    out = Path(out).resolve()
    if d.ROOT in out.parents:
        raise SystemExit("REFUS : la sortie du banc doit rester hors du dépôt")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows = []
    for ident, (fn, title) in SCENARIOS.items():
        t = time.monotonic()
        try:
            got, evidence = fn(out / ident)
            status = "PASS"
        except Exception as exc:
            got, evidence, status = f"{exc.__class__.__name__}: {exc}", {}, "FAIL"
        rows.append({"id": ident, "title": title, "obtained": got, "status": status, "evidence": evidence,
                     "seconds": round(time.monotonic() - t, 2)})
        print(f"{ident} {status} {rows[-1]['seconds']:.1f}s {got}", flush=True)
    doc = {"schema": "cat-mem1-p3-bench/1", "code_sha256": d.code_sha256(), "python": sys.version.split()[0], "nature": SYN,
           "network": "FORBIDDEN", "service": "SIMULATED", "rows": rows}
    (out / "resultats.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True))
    return 0 if all(r["status"] == "PASS" for r in rows) else 1

