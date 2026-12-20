"""Minute aggregates: criteria A01–A08, A11 of the EX-MKT-01 I1 plan (adapted per EX-MKT-I1-01)."""
from observability.meo_observatory import source as src
from observability.meo_observatory.policy import canonical
from observability.meo_observatory.timing import Observatory, quantile
from observability.perp_depth import ASSETS, VENUES
from tests.meo_observatory.helpers import b03_doc, b03_row, hist_doc, hist_row

T0 = 1_766_000_000_000 // 60_000 * 60_000      # a minute boundary


def feed(obs, docs, fmt, start=T0, step=1000):
    out = []
    for i, raw in enumerate(docs):
        reading = raw if isinstance(raw, src.Reading) else src.classify(raw, fmt)
        out += obs.ingest(reading, start + i * step + 500, i * step)
    return out


def minute_docs(fmt, n=60, **kw):
    make = hist_doc if fmt == src.HISTORICAL else b03_doc
    return [make(T0 + i * 1000, **({"seq": i + 1} if fmt == src.B03 else {}), **kw) for i in range(n)]


def close(obs, fmt):
    """Close the open minute with one read in the next minute."""
    return obs.ingest(src.Reading("MISSING"), obs.minute + 60_000, 10**9)


def test_a01_two_runs_give_identical_bytes():
    def once():
        o = Observatory(src.B03, "SYNTHETIC")
        feed(o, minute_docs(src.B03), src.B03)
        return canonical(close(o, src.B03))
    assert once() == once()


def test_a02_offsets_and_ages_land_in_the_expected_bins():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    docs = [hist_doc(T0 + i * 1000, rcv_lag=100 + i, src_lag=700) for i in range(60)]   # new version each read
    feed(o, docs, src.HISTORICAL)
    rec = close(o, src.HISTORICAL)[0]
    p = rec["pairs"]["gate"]["BTC"]
    assert p["new_observations_sampled"] == 60
    assert quantile(p["offset_rcv_minus_src_ms"], .5) == [500, 1000]
    assert quantile(p["offset_rcv_minus_src_ms"], .95) == [500, 1000]
    # age at read = (read 500 ms after publication) + rcv_lag in [100, 159] -> [600, 659]
    assert quantile(p["age_at_read_ms"], .95) == [500, 1000]
    assert p["states"] == {"FRESH": 60}


def test_a03_one_venue_cut_leaves_the_others_byte_identical():
    def run(cut):
        o = Observatory(src.B03, "SYNTHETIC")
        docs = []
        for i in range(60):
            rows = {}
            if cut and i >= 20:
                rows = {(a, "okx"): b03_row(a, "okx", T0 + i * 1000, status="NetworkError") for a in ASSETS}
            docs.append(b03_doc(T0 + i * 1000, seq=i + 1, rows=rows))
        feed(o, docs, src.B03)
        return close(o, src.B03)[0]
    ref, cut = run(False), run(True)
    assert cut["pairs"]["okx"]["BTC"]["not_ok"] == {"NetworkError": 40}
    assert cut["pairs"]["okx"]["BTC"]["states"]["NOT_OK"] == 40
    for v in VENUES:
        if v != "okx":
            assert canonical(cut["pairs"][v]) == canonical(ref["pairs"][v])


def test_a04_same_version_read_60_times_is_one_observation():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    same = hist_doc(T0, rcv_lag=0, src_lag=10)
    docs = [same] * 60
    feed(o, docs, src.HISTORICAL, step=10)          # 60 reads in 0.6 s: the version stays fresh
    p = close(o, src.HISTORICAL)[0]["pairs"]["okx"]["BTC"]
    assert p["new_observations_sampled"] == 1
    assert sum(n for _lo, _hi, n in p["offset_rcv_minus_src_ms"]) == 1
    assert sum(n for _lo, _hi, n in p["age_at_read_ms"]) == 60


def test_a05_missing_source_time_is_unknown_never_zero():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    docs = [hist_doc(T0 + i * 1000, rows={(a, v): hist_row(T0 + i * 1000 - 50, None) for a in ASSETS
                                          for v in VENUES}) for i in range(60)]
    feed(o, docs, src.HISTORICAL)
    p = close(o, src.HISTORICAL)[0]["pairs"]["mexc"]["SOL"]
    assert p["without_source"] == p["new_observations_sampled"] == 60
    assert p["offset_rcv_minus_src_ms"] == []
    assert p["states"] == {"RECEIPT_ONLY": 60}


def test_a06_unusable_publication_observes_nothing_and_fills_nothing():
    for fmt in (src.HISTORICAL, src.B03):
        o = Observatory(fmt, "SYNTHETIC")
        make = hist_doc if fmt == src.HISTORICAL else b03_doc
        docs = [src.Reading("UNLOCKED") if fmt == src.B03 else src.Reading("FORMAT_MISMATCH")] * 10
        docs += [make(T0 + 10_000 - 5_000)] * 10                  # published 5 s before the read: stale
        docs += [make(T0 + 25_000)] * 5                           # published in the future of the read
        feed(o, docs, fmt)
        rec = close(o, fmt)[0]
        assert rec["reads"]["attempted"] == 25
        assert rec["reads"]["states"]["PUBLICATION_STALE"] == 10
        assert rec["reads"]["states"]["PUBLICATION_FUTURE"] == 5
        p = rec["pairs"]["okx"]["BTC"]
        assert p["observable_reads"] == 0 and p["new_observations_sampled"] == 0
        assert rec["coverage"]["by_asset"]["BTC"]["fresh_reads"] == 0
        assert rec["lock_guarantee"] == ("NONE" if fmt == src.HISTORICAL else "B03_PRODUCER_LOCK_CHECKED")
        assert rec["decision_use"] is False


def test_a07_clock_regression_is_counted_and_observes_nothing():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    o.ingest(src.classify(hist_doc(T0 + 5_000), src.HISTORICAL), T0 + 5_500, 0)
    o.ingest(src.classify(hist_doc(T0 + 6_000), src.HISTORICAL), T0 + 2_000, 1_000)      # wall went back
    o.ingest(src.classify(hist_doc(T0 + 7_000), src.HISTORICAL), T0 + 7_500, 2_000)
    rec = close(o, src.HISTORICAL)[0]
    assert rec["reads"]["clock_regressions"] == 1 and rec["reads"]["attempted"] == 2
    assert rec["pairs"]["okx"]["BTC"]["new_observations_sampled"] == 2
    assert all(lo is None or lo >= 0 for lo, _hi, _n in rec["pairs"]["okx"]["BTC"]["age_at_read_ms"])


def test_clock_step_forward_is_flagged():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    o.ingest(src.classify(hist_doc(T0 + 1_000), src.HISTORICAL), T0 + 1_100, 0)
    o.ingest(src.classify(hist_doc(T0 + 4_000), src.HISTORICAL), T0 + 4_100, 1_000)      # wall +3 s, mono +1 s
    assert close(o, src.HISTORICAL)[0]["reads"]["clock_steps"] == 1


def test_a08_b03_session_change_is_a_proven_break():
    o = Observatory(src.B03, "SYNTHETIC")
    docs = [b03_doc(T0 + i * 1000, seq=i + 1) for i in range(30)]
    docs += [b03_doc(T0 + i * 1000, seq=i - 29,
                     rows={(a, v): b03_row(a, v, T0 + i * 1000 - 100, T0 + i * 1000 - 130, seq=i - 29,
                                           session="b" * 32) for a in ASSETS for v in VENUES})
             for i in range(30, 60)]
    feed(o, docs, src.B03)
    p = close(o, src.B03)[0]["pairs"]["okx"]["BTC"]
    assert p["breaks"]["session_changes"] == 1
    assert p["versions_exhaustive"] == {"within_minute": 29 + 29, "complete": False, "spanning": None}


def test_a08_historical_never_attributes_a_restart():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    docs = [hist_doc(T0 + i * 1000) for i in range(10)]
    docs += [hist_doc(T0 + i * 1000, rows={(a, v): hist_row(T0 + i * 1000, status="pending") for a in ASSETS
                                           for v in VENUES}) for i in range(10, 20)]
    feed(o, docs, src.HISTORICAL)
    rec = close(o, src.HISTORICAL)[0]
    p = rec["pairs"]["okx"]["BTC"]
    assert p["breaks"] is None and p["versions_exhaustive"] is None and rec["counters"] is None
    assert p["not_ok"] == {"pending": 10}
    assert rec["identity"] == "RECEIPT_SOURCE_TIMES"


def test_b03_versions_are_exhaustive_between_reads():
    o = Observatory(src.B03, "SYNTHETIC")
    feed(o, [b03_doc(T0 + i * 1000, seq=1 + 7 * i) for i in range(60)], src.B03)
    p = close(o, src.B03)[0]["pairs"]["gate"]["ETH"]
    assert p["new_observations_sampled"] == 60
    assert p["versions_exhaustive"] == {"within_minute": 59 * 7, "complete": False, "spanning": None}
    feed(o, [b03_doc(T0 + 60_000 + i * 1000, seq=500 + i) for i in range(60)], src.B03, start=T0 + 60_000)
    p = close(o, src.B03)[0]["pairs"]["gate"]["ETH"]
    # The closing MISSING read of the first minute broke the chain: 86 versions proven, time not placed.
    assert p["versions_exhaustive"] == {"within_minute": 59, "complete": False,
                                        "spanning": {"count": 500 - 414, "from_ms": T0 + 59_500,
                                                     "to_ms": T0 + 60_500}}
    feed(o, [b03_doc(T0 + 120_000 + i * 1000, seq=600 + i) for i in range(60)], src.B03, start=T0 + 120_000)
    p = close(o, src.B03)[0]["pairs"]["gate"]["ETH"]
    assert p["versions_exhaustive"]["within_minute"] == 59 and p["versions_exhaustive"]["complete"] is False


def test_b03_counters_delta_and_reset():
    o = Observatory(src.B03, "SYNTHETIC")
    feed(o, [b03_doc(T0 + i * 1000, seq=i + 1, counters=10 * i) for i in range(60)], src.B03)
    rec = close(o, src.B03)[0]
    assert rec["counters"]["state"] == "OK" and rec["counters"]["delta"]["okx"]["accepted"] == 590
    feed(o, [b03_doc(T0 + 60_000 + i * 1000, seq=i + 1, counters=(5 if i else 1000)) for i in range(60)],
         src.B03, start=T0 + 60_000)
    assert close(o, src.B03)[0]["counters"] == {"state": "COUNTER_RESET", "delta": None}


def test_a11_policy_exclusion_is_not_unavailability():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    feed(o, minute_docs(src.HISTORICAL), src.HISTORICAL)
    rec = close(o, src.HISTORICAL)[0]
    assert rec["pairs"]["binanceusdm"]["BTC"]["policy"] == "EXCLUDED_POLICY"
    assert rec["coverage"]["by_venue"]["bitfinex"]["policy"] == "EXCLUDED_POLICY"
    btc = rec["coverage"]["by_asset"]["BTC"]
    assert btc["attempted_reads"] == 6 * 60 and btc["fresh_reads"] == 6 * 60
    assert rec["policy"]["id"] == "meo-venue-policy/1" and len(rec["policy"]["sha256"]) == 64


def test_silent_lagged_future_and_inversions():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    def rows(i):
        return {("BTC", "okx"): hist_row(T0 + i * 1000 - 3_000, T0 + i * 1000 - 3_100),     # silent
                ("BTC", "gate"): hist_row(T0 + i * 1000 - 100, T0 + i * 1000 - 2_600),     # lagged source
                ("BTC", "htx"): hist_row(T0 + i * 1000 - 100, T0 + i * 1000 + 50),         # source after receipt
                ("BTC", "mexc"): hist_row(T0 + i * 1000 - 100, T0 - i * 1000)}             # source goes back
    feed(o, [hist_doc(T0 + i * 1000, rows=rows(i)) for i in range(60)], src.HISTORICAL)
    rec = close(o, src.HISTORICAL)[0]["pairs"]
    assert rec["okx"]["BTC"]["states"] == {"SILENT": 60}
    assert rec["gate"]["BTC"]["states"] == {"LAGGED_SOURCE": 60}
    assert rec["htx"]["BTC"]["states"] == {"SOURCE_AFTER_RECEIPT": 60}
    assert rec["mexc"]["BTC"]["source_inversions"] == 59


def test_quantile_needs_twenty_values():
    assert quantile([[0, 1, 19]], .5) is None
    assert quantile([[0, 1, 10], [1, 2, 10]], .5) == [0, 1]
    assert quantile([[0, 1, 10], [1, 2, 10]], .95) == [1, 2]


def test_two_second_bound_is_inclusive_like_the_reader():
    o = Observatory(src.HISTORICAL, "SYNTHETIC")
    o.ingest(src.classify(hist_doc(T0 + 1_000, rows={("BTC", "okx"): hist_row(T0 + 500, T0 + 500),
                                                     ("BTC", "gate"): hist_row(T0 + 499, T0 + 499)}),
                          src.HISTORICAL), T0 + 2_500, 0)
    p = close(o, src.HISTORICAL)[0]["pairs"]
    assert p["okx"]["BTC"]["states"] == {"FRESH": 1}           # age 2 000 ms: still fresh
    assert p["gate"]["BTC"]["states"] == {"SILENT": 1}         # age 2 001 ms


def test_b03_pair_never_seen_has_no_complete_version_count():
    o = Observatory(src.B03, "SYNTHETIC")
    rows = {(a, "okx"): b03_row(a, "okx", T0, status="ExchangeNotAvailable") for a in ASSETS}
    feed(o, [b03_doc(T0 + i * 1000, seq=i + 1, rows=rows) for i in range(60)], src.B03)
    p = close(o, src.B03)[0]["pairs"]["okx"]["BTC"]
    assert p["versions_exhaustive"] == {"within_minute": 0, "complete": False, "spanning": None}


def test_gpt_i1_02_versions_after_a_gap_are_never_placed_in_the_return_minute():
    o = Observatory(src.B03, "SYNTHETIC")
    recs = []
    recs += o.ingest(src.classify(b03_doc(T0 - 100, seq=1), src.B03), T0, 0)
    recs += o.ingest(src.Reading("MISSING"), T0 + 60_000, 60_000)
    recs += o.ingest(src.classify(b03_doc(T0 + 119_900, seq=121), src.B03), T0 + 120_000, 120_000)
    recs += o.ingest(src.classify(b03_doc(T0 + 179_900, seq=181), src.B03), T0 + 180_000, 180_000)
    recs += o.ingest(src.Reading("MISSING"), T0 + 240_000, 240_000)
    v = [r["pairs"]["okx"]["BTC"]["versions_exhaustive"] for r in recs]
    assert v[0] == {"within_minute": 0, "complete": False, "spanning": None}        # first version
    assert v[1] == {"within_minute": 0, "complete": False, "spanning": None}        # unobservable minute
    assert v[2] == {"within_minute": 0, "complete": True,
                    "spanning": {"count": 120, "from_ms": T0, "to_ms": T0 + 120_000}}
    assert v[3] == {"within_minute": 0, "complete": True,
                    "spanning": {"count": 60, "from_ms": T0 + 120_000, "to_ms": T0 + 180_000}}
    # Demonstrable total preserved: 120 + 60 = 181 - 1.
    assert sum(x["within_minute"] + (x["spanning"] or {}).get("count", 0) for x in v) == 180


def test_versions_across_a_minute_boundary_and_a_not_ok_read_are_kept_apart():
    o = Observatory(src.B03, "SYNTHETIC")
    recs = o.ingest(src.classify(b03_doc(T0 + 58_900, seq=10), src.B03), T0 + 59_000, 0)
    recs += o.ingest(src.classify(b03_doc(T0 + 59_900, seq=12), src.B03), T0 + 60_000, 1_000)    # boundary
    down = {("BTC", "okx"): b03_row("BTC", "okx", T0, status="NetworkError")}
    recs += o.ingest(src.classify(b03_doc(T0 + 60_900, seq=13, rows=down), src.B03), T0 + 61_000, 2_000)
    recs += o.ingest(src.classify(b03_doc(T0 + 61_900, seq=20), src.B03), T0 + 62_000, 3_000)
    recs += o.ingest(src.classify(b03_doc(T0 + 62_900, seq=21), src.B03), T0 + 63_000, 4_000)
    recs += o.ingest(src.Reading("MISSING"), T0 + 120_000, 5_000)
    v = recs[1]["pairs"]["okx"]["BTC"]["versions_exhaustive"]
    assert v == {"within_minute": 1, "complete": False,
                 "spanning": {"count": 2 + 8, "from_ms": T0 + 59_000, "to_ms": T0 + 62_000}}
    assert recs[1]["pairs"]["gate"]["BTC"]["versions_exhaustive"] == {
        "within_minute": 13 - 12 + 20 - 13 + 1, "complete": True,
        "spanning": {"count": 2, "from_ms": T0 + 59_000, "to_ms": T0 + 60_000}}
