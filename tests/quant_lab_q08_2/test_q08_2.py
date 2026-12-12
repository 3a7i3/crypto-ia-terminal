"""Q08.2 · qualification de mesure par groupe natif et défauts injectés. Flux 100 % SYNTHETIC, sans réseau."""
import copy
import importlib
import json
import random
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from observability.radar_composite import bbo_book as bb
from observability.radar_composite import kraken_book_replay as kbr

q = importlib.import_module("research.quant_lab.q08-2-v1.qualify")
fx = importlib.import_module("research.quant_lab.q08-2-v1.faults")

S, MS, US = 1_000_000_000, 1_000_000, 1_000
T0 = 1_796_868_205_000_000_000


def rfc(ns):
    sec, rest = divmod(ns, S)
    return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + ".%06dZ" % (rest // US)


class Synth:
    """Flux Kraken v2 fictifs mais cohérents : carnet profondeur 10 avec CRC exact, trades à ids contigus.

    Un trade baisse le niveau passif au même instant natif. Un « balayage » produit deux trades et deux
    messages carnet au même instant. Tout est marqué SYNTHETIC.
    """

    def __init__(self, seed=7, steps=600, trade_every=9, sweep_every=5, rest_offset_ns=0):
        self.rng = random.Random(seed)
        self.book = bb._Book()
        self.mid = 490_000  # dixièmes
        for i in range(10):
            self.book.set_level("bid", self.p(self.mid - 5 - 10 * i), self.qty())
            self.book.set_level("ask", self.p(self.mid + 5 + 10 * i), self.qty())
        self.bev, self.tev, self.rest = [], [], []
        self.t = T0
        self.rx_b = self.rx_t = T0
        self.tid = 5000
        self.trades = []
        self.trade_t, self.other_t = set(), set()
        self._ev(self.bev, "ws_open", b"", T0)
        self._ev(self.bev, "ws_message", b'{"method":"subscribe","result":{"channel":"book","depth":10,'
                                         b'"snapshot":true,"symbol":"BTC/USDT"},"success":true,"req_id":1}', T0 + MS)
        self._book_msg("snapshot", [(p, qq) for p, qq in self.levels("bid")], [(p, qq) for p, qq in self.levels("ask")],
                       T0 - S)
        self._ev(self.tev, "ws_open", b"", T0)
        self._ev(self.tev, "ws_message", b'{"method":"subscribe","result":{"channel":"trade","snapshot":true,'
                                         b'"symbol":"BTC/USDT"},"success":true,"req_id":1}', T0 + MS)
        snap = [self._trade_item("buy", "48999.9", "0.00100000", T0 - 60 * S + k * S) for k in range(5)]
        self._ev(self.tev, "ws_message", self._trade_payload("snapshot", snap), T0 + 2 * MS)
        last_hb = T0
        for k in range(1, steps + 1):
            self.t += self.rng.choice((0, 1 * US, 3 * MS, 20 * MS, 150 * MS, 400 * MS))
            if k % trade_every == 0:
                self._trade_step(sweep=(k // trade_every) % sweep_every == 0)
                self.trade_t.add(self.t)
            elif self.rng.random() < 0.3:
                self._replace_step()
                self.other_t.add(self.t)
            else:
                self._modify_step()
                self.other_t.add(self.t)
            while last_hb + S < self.rx_b:
                last_hb += S
                self._ev(self.bev, "ws_message", b'{"channel":"heartbeat"}', last_hb, sort=True)
        end = self.t + 2 * S
        tail = self._trade_item("sell", "48000.0", "0.00100000", end + 60 * S)  # REST encadre la fin
        for ev in (self.bev, self.tev):
            self._ev(ev, "closed_by_pilot", b"", max(e["recv_wall_ns"] for e in ev) + MS)
        for item in snap + self.trades + [tail]:
            self.rest.append([item["price"], item["qty"], self._rest_time(item["_t"] + rest_offset_ns),
                              "b" if item["side"] == "buy" else "s", "m", "", item["trade_id"]])
        self._ev(self.tev, "rest", self._rest_payload(), self.tev[-1]["recv_wall_ns"] + MS, endpoint="trades",
                 status=200)
        for ev in (self.bev, self.tev):
            for i, e in enumerate(ev):
                e["seq"] = i + 1

    # -- helpers
    @staticmethod
    def p(tenths):
        return f"{tenths // 10}.{tenths % 10}"

    def qty(self):
        return "0.%08d" % self.rng.randint(10_000_000, 99_999_999)

    def levels(self, side):
        rows = self.book.sorted_bids() if side == "bid" else self.book.sorted_asks()
        return [(v[1], v[2]) for _, v in rows]

    def _ev(self, lst, kind, payload, rx, sort=False, **extra):
        e = {"kind": kind, "venue": "kraken", "recv_wall_ns": rx, "recv_mono_ns": rx - T0 + 10 * S,
             "payload": payload, **extra}
        if kind == "ws_message":
            e["opcode"] = 1
        lst.append(e)
        if sort:
            lst.sort(key=lambda x: x["recv_wall_ns"])

    def _book_msg(self, typ, bids, asks, t):
        self.book.truncate(10)
        ck = bb.kraken_checksum(self.levels("ask"), self.levels("bid"))

        def lv(rows):
            return "[" + ",".join('{"price":%s,"qty":%s}' % r for r in rows) + "]"
        payload = ('{"channel":"book","type":"%s","data":[{"symbol":"BTC/USDT","bids":%s,"asks":%s,'
                   '"checksum":%d,"timestamp":"%s"}]}' % (typ, lv(bids), lv(asks), ck, rfc(t))).encode()
        self.rx_b = max(self.rx_b + 1000, t + 60 * MS + self.rng.randint(0, 30 * MS))
        self._ev(self.bev, "ws_message", payload, self.rx_b)

    def _modify_step(self):
        side = self.rng.choice(("bid", "ask"))
        price = self.rng.choice([p for p, _ in self.levels(side)])
        qty = self.qty()
        self.book.set_level(side, price, qty)
        self._book_msg("update", [(price, qty)] if side == "bid" else [], [(price, qty)] if side == "ask" else [],
                       self.t)

    def _replace_step(self):
        side = self.rng.choice(("bid", "ask"))
        rows = self.levels(side)
        gone = self.rng.choice(rows[:-1])[0]
        worst = Decimal(rows[-1][0])
        new = self.p(int((worst - 1 if side == "bid" else worst + 1) * 10))
        qty = self.qty()
        self.book.set_level(side, gone, "0.00000000")
        self.book.set_level(side, new, qty)
        change = [(gone, "0.00000000"), (new, qty)]
        self._book_msg("update", change if side == "bid" else [], change if side == "ask" else [], self.t)

    def _trade_item(self, side, price, qty, t):
        self.tid += 1
        return {"symbol": "BTC/USDT", "side": side, "price": price, "qty": qty, "ord_type": "market",
                "trade_id": self.tid, "timestamp": rfc(t), "_t": t}

    def _trade_payload(self, typ, items):
        body = ",".join('{"symbol":"BTC/USDT","side":"%s","price":%s,"qty":%s,"ord_type":"market","trade_id":%d,'
                        '"timestamp":"%s"}' % (i["side"], i["price"], i["qty"], i["trade_id"], i["timestamp"])
                        for i in items)
        return ('{"channel":"trade","type":"%s","data":[%s]}' % (typ, body)).encode()

    def _trade_step(self, sweep):
        side = self.rng.choice(("buy", "sell"))
        book_side = "ask" if side == "buy" else "bid"
        rows = self.levels(book_side)
        items = []
        if sweep:  # niveau 1 entièrement pris, niveau 2 en partie : deux messages carnet, même instant
            p1, q1 = rows[0]
            p2, q2 = rows[1]
            take2 = "0.00500000"
            items.append(self._trade_item(side, p1, q1, self.t))
            items.append(self._trade_item(side, p2, take2, self.t))
            self.book.set_level(book_side, p1, "0.00000000")
            refill = self.p(int((Decimal(rows[-1][0]) + (1 if book_side == "ask" else -1)) * 10))
            fresh = self.qty()
            self.book.set_level(book_side, refill, fresh)
            ch = [(p1, "0.00000000"), (refill, fresh)]
            self._book_msg("update", ch if book_side == "bid" else [], ch if book_side == "ask" else [], self.t)
            left = format(Decimal(q2) - Decimal(take2), "f")
            self.book.set_level(book_side, p2, left)
            ch = [(p2, left)]
            self._book_msg("update", ch if book_side == "bid" else [], ch if book_side == "ask" else [], self.t)
        else:
            p1, q1 = rows[0]
            take = "0.00200000"
            items.append(self._trade_item(side, p1, take, self.t))
            left = format(Decimal(q1) - Decimal(take), "f")
            self.book.set_level(book_side, p1, left)
            ch = [(p1, left)]
            self._book_msg("update", ch if book_side == "bid" else [], ch if book_side == "ask" else [], self.t)
        self.trades.extend(items)
        self.rx_t = max(self.rx_t + 1000, self.t + 60 * MS + self.rng.randint(0, 120 * MS))
        self._ev(self.tev, "ws_message", self._trade_payload("update", items), self.rx_t)

    @staticmethod
    def _rest_time(ns):
        sec, rest = divmod(ns, S)
        return "%d.%07d" % (sec, rest // 100)

    def _rest_payload(self):
        rows = ",".join('["%s","%s",%s,"%s","%s","%s",%d]' % tuple(r) for r in self.rest)
        return ('{"error":[],"result":{"XBTUSDT":[%s],"last":"%d"}}' % (rows, self.tid)).encode()


def build(**kw):
    s = Synth(**kw)
    return s, {"evidence_kind": "SYNTHETIC", "status": "COMPLETED", "resyncs": 0}, \
        {"evidence_kind": "SYNTHETIC", "status": "COMPLETED"}


@pytest.fixture(scope="module")
def clean():
    s, bm, tm = build(steps=2000)
    return s, bm, tm, q.qualify_slice(bm, s.bev, tm, s.tev)


# --- socle ------------------------------------------------------------------------------------------

def test_state_helper_is_the_production_definition():
    s, *_ = build(steps=80)
    instants = sorted(e["recv_wall_ns"] for e in s.bev if fx.is_update(e))
    expected, _ = kbr.sample(s.bev, instants)
    src = bb.KrakenSource(kbr.SYMBOL, kbr.DEPTH)
    got, i = [], 0
    for e in s.bev:
        while i < len(instants) and instants[i] < e["recv_wall_ns"]:
            got.append(q.state(src, instants[i]))
            i += 1
        q.apply(src, e)
    while i < len(instants):
        got.append(q.state(src, instants[i]))
        i += 1
    assert got == expected


def test_clean_slice_every_group_is_matched_and_nothing_is_unknown(clean):
    s, _, _, r = clean
    assert r["evidence_kind"] == {"book": "SYNTHETIC", "trades": "SYNTHETIC"}
    c = r["c2_book"]["counters"]
    assert c["checksum_ok"] == c["updates"] + 1 and "checksum_mismatch" not in c
    assert r["c5_groups"]["status"] == {"MATCHED": len(r["c5_groups"]["groups"])}
    assert r["c5_groups"]["trades"] == len(s.trades)
    assert r["c1_trades"]["coverage"]["id_gaps_count"] == 0 and r["c1_trades"]["ledger"]["conflicts_count"] == 0
    traded = sum(Decimal(t["qty"]) for t in s.trades)
    c6 = {k: Decimal(v) for k, v in r["c6_liquidity"]["qty"].items()}
    assert c6["execution_compatible"] == traded and c6["executed_not_visible"] == 0
    assert c6["implicit_change"] == 0
    # une baisse non couverte par l'exécution n'est « ambiguë » que si un autre changement partage l'instant
    shared = s.trade_t & s.other_t
    assert (c6["ambiguous_simultaneous"] > 0) == bool(shared)
    assert r["c2_book"]["groups_without_valid_pre_or_post"] == {}


def test_a_sweep_is_one_native_group_two_trades_two_book_messages(clean):
    _, _, _, r = clean
    sweeps = [g for g in r["c5_groups"]["groups"] if g["n"] == 2]
    assert sweeps and all(g["book_messages"] >= 2 and g["status"] == "MATCHED" for g in sweeps)
    # le pré-état est celui d'avant le groupe : le niveau 1 balayé y est visible en entier
    lv = sweeps[0]["levels"]
    assert any(x["pre_qty"] == x["executed"] and x["post_qty"] == "0" for x in lv)


def test_delta_is_checked_per_side_at_every_resolution(clean):
    _, _, _, r = clean
    for res in ("1", "5", "60"):
        w = r["c4_delta"][res]
        assert w["covered_windows"] > 0 and w["mismatch"] == 0 and w["cvd_max_abs_diff"] == "0"


def test_rest_with_100ns_resolution_is_placed_by_ws_time_at_window_edges():
    s, bm, tm = build(steps=2000, rest_offset_ns=900)  # le REST paraît 900 ns plus tard
    r = q.qualify_slice(bm, s.bev, tm, s.tev)
    assert all(r["c4_delta"][k]["mismatch"] == 0 for k in ("1", "5", "60"))


def test_equal_delta_can_hide_two_opposite_errors_and_is_still_refused(clean):
    s, bm, tm, r0 = clean
    rest = q.rest_rows_from_capture(s.tev)
    spans = [(int(a), int(b)) for a, b in r0["c1_trades"]["coverage"]["spans_ns"]]
    step = 60 * S
    live = min(t["_t"] for t in s.trades)
    w = next(-(-max(a, live) // step) * step for a, b in spans if -(-max(a, live) // step) * step + step <= b)
    inside = [t for t in s.trades if w <= t["_t"] < w + step]
    buy = next(t for t in inside if t["side"] == "buy")
    sell = next(t for t in inside if t["side"] == "sell")
    for t in (buy, sell):   # +0,001 BTC de chaque côté : le delta reste identique
        row = rest[str(t["trade_id"])]
        row["qty"] = format(Decimal(row["qty"]) + Decimal("0.001"), "f")
    r = q.qualify_slice(bm, s.bev, tm, s.tev, extra_rest=rest)
    fails = [m["failed"] for m in r["c4_delta"]["60"]["mismatches"] if m["start_ns"] == w]
    assert fails == [["buy", "sell"]]


def test_report_is_deterministic(clean):
    s, bm, tm, r = clean
    assert q.dumps(r) == q.dumps(q.qualify_slice(bm, s.bev, tm, s.tev))


# --- tranches dégradées : classées, jamais d'exception ----------------------------------------------

def test_after_a_bad_checksum_later_groups_are_unknown_with_their_reason(clean):
    s, bm, tm, _ = clean
    pos = fx.update_positions(s.bev)
    ev = fx.bad_checksum(s.bev, pos[len(pos) // 2])
    r = q.qualify_slice(bm, ev, tm, s.tev)
    st = r["c5_groups"]["status"]
    assert st.get("UNKNOWN_PRE", 0) > 0 and st.get("MATCHED", 0) > 0
    reasons = {g.get("pre_reason") for g in r["c5_groups"]["groups"] if g["status"] == "UNKNOWN_PRE"}
    assert reasons == {"BOOK_CHECKSUM_MISMATCH"}
    assert [e["reason"] for e in r["c2_book"]["unknown_episodes"]] == ["STARTUP_BEFORE_SNAPSHOT",
                                                                     "CHECKSUM_MISMATCH"]


def test_a_trade_without_book_change_at_its_instant_is_not_matched(clean):
    s, bm, tm, _ = clean
    tev = copy.deepcopy(s.tev)
    i = fx._trade_updates(tev)[3]
    doc = json.loads(tev[i]["payload"], parse_float=bb.Num, parse_int=bb.Num)
    for it in doc["data"]:
        it["timestamp"] = rfc(q.parse_rfc3339_ns(it["timestamp"]) + 7 * US)
    tev[i] = dict(tev[i], payload=fx.dump(doc).encode())
    r = q.qualify_slice(bm, s.bev, tm, tev)
    assert r["c5_groups"]["status"].get("NO_NATIVE_BOOK_GROUP") == 1


def test_native_inversion_is_counted_not_fatal(clean):
    s, bm, tm, _ = clean
    pos = fx.update_positions(s.bev)
    i = pos[40]
    doc = fx._doc(s.bev[i])
    doc["data"][0]["timestamp"] = rfc(T0 - 30 * S)
    ev = s.bev[:i] + [fx._with(s.bev[i], doc)] + s.bev[i + 1:]
    r = q.qualify_slice(bm, ev, tm, s.tev)
    assert r["c2_book"]["native_inversions"] >= 1


# --- Phase D ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def suite():
    s, bm, tm = build(steps=300)
    before = copy.deepcopy((s.bev, s.tev))
    out = fx.run_suite(s.bev, tm, s.tev, per_class=12, seed=82)
    assert (s.bev, s.tev) == before  # les originaux ne sont jamais modifiés
    return out


def test_suite_is_labelled_synthetic(suite):
    assert suite["evidence_kind"] == "SYNTHETIC"


@pytest.mark.parametrize("name", ["bad_checksum", "multi_mod_fake_last", "no_snapshot", "truncated_snapshot",
                                  "interruption_5s", "trade_drop", "trade_duplicate", "trade_conflict",
                                  "trade_reorder"])
def test_faults_that_must_be_detected_are_detected(suite, name):
    c = suite["classes"][name]
    assert c["unexpected"] == 0 and c["silent_changes"] == 0, c


@pytest.mark.parametrize("name", ["multi_mod_final_last", "same_timestamp", "duplicate_now"])
def test_faults_without_effect_on_state_are_proven_neutral(suite, name):
    c = suite["classes"][name]
    assert c["outcomes"] == {"NEUTRAL": sum(c["outcomes"].values())}, c


def test_swap_and_reordering_delay_never_change_state_silently(suite):
    for name in ("swap", "delay_reorder", "duplicate_late"):
        assert suite["classes"][name]["silent_changes"] == 0, (name, suite["classes"][name])


def test_time_faults_are_visible_in_the_measured_delays(suite):
    for name in ("delay_300ms_one", "saturation_5ms"):
        c = suite["classes"][name]
        assert c["silent_changes"] == 0 and c["unexpected"] == 0, (name, c)


def test_a_lost_message_overwritten_by_the_next_one_is_invisible_to_the_crc():
    """Limite de Kraken v2 (pas de séquence) : la machine ne peut pas la détecter ; la suite la compte."""
    s, *_ = build(steps=60)
    pos = fx.update_positions(s.bev)
    # deux mises à jour consécutives du même niveau : on fabrique la seconde
    i = pos[20]
    doc = fx._doc(s.bev[i])
    item = doc["data"][0]
    side = "bids" if item["bids"] else "asks"
    if len(item[side]) != 1:
        pytest.skip("message à un niveau requis")
    price = item[side][0]["price"]
    src = bb.KrakenSource(kbr.SYMBOL, kbr.DEPTH)
    for e in s.bev[:i + 1]:
        q.apply(src, e)
    book = src.book
    book.set_level("bid" if side == "bids" else "ask", price, "0.33333333")
    ck = bb.kraken_checksum([(v[1], v[2]) for _, v in book.sorted_asks()][:10],
                            [(v[1], v[2]) for _, v in book.sorted_bids()][:10])
    nxt = {"channel": "book", "type": "update", "data": [{"symbol": "BTC/USDT",
            side: [{"price": price, "qty": bb.Num("0.33333333")}], ("asks" if side == "bids" else "bids"): [],
            "checksum": bb.Num(str(ck)), "timestamp": item["timestamp"]}]}
    extra = dict(s.bev[i], payload=fx.dump(nxt).encode(), recv_wall_ns=s.bev[i]["recv_wall_ns"] + 1)
    stream = s.bev[:i + 1] + [extra] + s.bev[i + 1:]
    for k, e in enumerate(stream):
        e = dict(e, seq=k + 1)
        stream[k] = e
    base = fx._trace(stream)
    faulty = fx.drop(stream, i)
    assert fx.evaluate_book(base, faulty) == fx.SILENT_CHANGE


# --- Phases B/C/F : matrice ------------------------------------------------------------------------

mx = importlib.import_module("research.quant_lab.q08-2-v1.matrix")


def test_clopper_pearson_rule_of_three():
    # 0 échec sur 59 minutes : borne basse >= 95 % ; sur 30 : environ 90 % seulement (cas Q08)
    assert mx.cp_lower(59, 59) >= 0.95 > mx.cp_lower(58, 58)
    assert abs(mx.cp_lower(30, 30) - 0.05 ** (1 / 30)) < 1e-9
    assert mx.cp_upper(0, 10) == pytest.approx(1 - 0.05 ** (1 / 10), abs=1e-9)


def test_small_samples_are_unknown_never_verified():
    v = mx._rate_verdict(40, 40, 10)
    assert v["verdict"] == "UNKNOWN"
    assert mx._rate_verdict(200, 200, 3)["verdict"] == "UNKNOWN"   # trop peu de tranches
    assert mx._rate_verdict(200, 200, 10)["verdict"] == "VERIFIED"
    assert mx._rate_verdict(100, 200, 10)["verdict"] == "INVALID"


def test_regime_labels_overlap_and_use_frozen_thresholds():
    th = {f: {"n": 100, "p50": 1.0, "p90": 10.0, "p99": 100.0} for f in mx.FEATURES}
    base = {f: 0.5 for f in mx.FEATURES}
    base.update(unknown_messages=0)
    assert mx.labels(base, th) == ["1_calme"]
    busy = dict(base, trades=50.0, range_bp=20.0)
    assert mx.labels(busy, th) == ["3_forte_activite_trades", "6_forte_volatilite"]
    wild = dict(base, book_messages=500.0)
    assert "8_extreme" in mx.labels(wild, th) and "4_carnet_agite_sans_deplacement" in mx.labels(wild, th)
    assert "0_etat_inconnu" in mx.labels(dict(base, unknown_messages=3), th)


def test_matrix_end_to_end_on_synthetic_reports(tmp_path):
    reps = tmp_path / "r"
    reps.mkdir()
    for k in range(3):
        s, bm, tm = build(seed=k, steps=1500)
        (reps / f"s{k}.q082.json").write_text(q.dumps(q.qualify_slice(bm, s.bev, tm, s.tev)))
    mx.main(["--reports", str(reps), "--calib-end", "2026-12-10T02:00:00Z", "--out", str(tmp_path / "m")])
    m = json.loads((tmp_path / "m" / "matrix.json").read_text())
    assert m["minutes_J1_calibration"] == 0 and m["minutes_J2_evaluation"] > 0
    allm = m["regimes"]["toutes_minutes_J2"]
    assert allm["C5_pre_etat_groupe"]["verdict"] == "UNKNOWN"     # 3 tranches synthétiques : jamais certifié
    assert allm["C4_delta"]["mismatch"] == 0
