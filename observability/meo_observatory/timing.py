"""Per-minute time-reliability aggregates of each exchange (pure: no I/O, no clock read).

Three times are never merged: ``t_src`` (exchange_ms, the venue's stamp), ``t_rcv`` (received_ms, the
collector host's clock) and the observatory's read time ``t_read``. ``t_rcv − t_src`` is an *offset between
receipt and source stamp*: it mixes the venue's clock error, its publication delay and the network; it is
never called a latency.

Three notions are kept apart:
- observation   : a new version of a book seen by the 1 Hz sampler (identity changed since the last read).
                  Re-reading the same version adds nothing. This is a SAMPLED count.
- availability  : the state of each pair at each read (FRESH, RECEIPT_ONLY, LAGGED_SOURCE, SILENT, …).
- qualification : what the input format can prove. HISTORICAL proves no lock, no session, no continuity;
                  B03 proves the producer lock, the book identity and, through sequences, the EXHAUSTIVE
                  number of versions published between two reads of the same session.
Nothing here is for decision use.
"""
from observability.meo_observatory import policy as pol
from observability.meo_observatory import source as src
from observability.perp_depth import ASSETS, MAX_AGE_MS, VENUES

SCHEMA = "meo-observatory-minute/1"
NATURES = ("OBSERVATION", "SYNTHETIC")
# Fixed bin edges in ms (contract MEO_OBSERVATORY_01 §4). Bin i = [EDGES[i], EDGES[i+1]); last bin open.
EDGES = (0, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 60000)
CLOCK_STEP_MS = 1000
PAIR_STATES = ("FRESH", "RECEIPT_ONLY", "LAGGED_SOURCE", "SILENT", "FUTURE_ROW", "SOURCE_AFTER_RECEIPT",
               "NOT_OK", "INVALID_ROW", "NO_ROW")


def _bin(value):
    """Signed value -> bin key: [lo, hi] with hi None for the open bin; negatives mirror positives."""
    mag = -value if value < 0 else value
    i = len(EDGES) - 1
    for k in range(1, len(EDGES)):
        if mag < EDGES[k]:
            i = k - 1
            break
    lo, hi = EDGES[i], EDGES[i + 1] if i + 1 < len(EDGES) else None
    if value < 0:
        return (-hi if hi is not None else None, -lo)
    return (lo, hi)


class Histogram:
    """Sparse fixed-bin histogram; serialised as sorted [lo, hi, count] (None = unbounded)."""

    __slots__ = ("bins",)

    def __init__(self):
        self.bins = {}

    def add(self, value, count=1):
        key = _bin(value)
        self.bins[key] = self.bins.get(key, 0) + count

    def merge(self, rows):
        for lo, hi, n in rows:
            self.bins[(lo, hi)] = self.bins.get((lo, hi), 0) + n

    def total(self):
        return sum(self.bins.values())

    def rows(self):
        def order(k):
            lo, hi = k
            return (lo if lo is not None else -10**12, hi if hi is not None else 10**12)
        return [[lo, hi, self.bins[(lo, hi)]] for lo, hi in sorted(self.bins, key=order)]


def quantile(rows, q):
    """Bin [lo, hi] holding the q-quantile (rank ceil(q*n)); None when n < 20 (contract rule)."""
    n = sum(r[2] for r in rows)
    if n < 20:
        return None
    rank = -(-q * n // 1)
    seen = 0
    for lo, hi, c in rows:
        seen += c
        if seen >= rank:
            return [lo, hi]
    return None


class _Pair:
    __slots__ = ("states", "not_ok", "new_obs", "offset", "without_source", "source_invalid",
                 "source_inversions", "age", "versions", "versions_complete", "session_changes",
                 "generation_changes", "sequence_regressions", "last_identity", "last_src", "last_ref",
                 "last_state", "last_age", "last_offset", "last_fresh_ms", "versions_span", "span_from",
                 "span_to", "last_seen_ms", "broken")

    def __init__(self):
        self.last_identity = self.last_src = self.last_ref = None
        self.last_state = self.last_age = self.last_offset = self.last_fresh_ms = None
        self.last_seen_ms = None        # read time of the last version whose sequence is known (B-03)
        self.broken = False             # a read since then could not see the pair: the delta is not localised
        self.reset()

    def reset(self):
        self.states = {}
        self.not_ok = {}
        self.new_obs = 0
        self.offset = Histogram()
        self.without_source = self.source_invalid = self.source_inversions = 0
        self.age = Histogram()
        self.versions = 0               # versions published between two consecutive reads of this minute
        self.versions_span = 0          # proven versions whose time cannot be placed in this minute
        self.span_from = self.span_to = None
        self.versions_complete = True
        self.session_changes = self.generation_changes = self.sequence_regressions = 0


class Observatory:
    """Feed reads in time order with ``ingest``; it returns the minute records it closes."""

    def __init__(self, fmt, nature, policy=None):
        if fmt not in src.FORMATS or nature not in NATURES:
            raise ValueError("format or nature")
        self.fmt, self.nature = fmt, nature
        self.policy = policy or pol.POLICY
        self.policy_ref = pol.policy_ref(self.policy)
        self.pairs = {(a, v): _Pair() for a in ASSETS for v in VENUES}
        self.minute = None
        self.last_wall = self.last_mono = None
        self.stats_base = None
        self.last_read_state = None
        self._reset_minute()

    def _reset_minute(self):
        self.reads = 0
        self.read_states = {}
        self.clock_regressions = 0
        self.clock_steps = 0
        self.pub_age = Histogram()
        self.stats_last = None
        self.stats_reset = False
        for p in self.pairs.values():
            p.reset()

    # ---- one read -------------------------------------------------------------------------------
    def ingest(self, reading, wall_ms, mono_ms):
        closed = []
        if self.last_wall is not None and wall_ms < self.last_wall:
            # The local wall clock went back: no age can be computed safely. Nothing is observed and the
            # minute does not move; the regression is counted in the open minute.
            self.clock_regressions += 1
            self.last_read_state = "CLOCK_REGRESSION"
            self.last_mono = mono_ms
            return closed
        minute = wall_ms // 60_000 * 60_000
        if self.minute is not None and minute != self.minute:
            closed.append(self._close())
        if self.minute != minute:
            self.minute = minute
        if (self.last_wall is not None and self.last_mono is not None
                and (wall_ms - self.last_wall) - (mono_ms - self.last_mono) > CLOCK_STEP_MS):
            self.clock_steps += 1
        self.last_wall, self.last_mono = wall_ms, mono_ms
        self.reads += 1
        state = reading.state
        if state == src.OK:
            if reading.published_ms > wall_ms:
                state = "PUBLICATION_FUTURE"
            elif wall_ms - reading.published_ms > MAX_AGE_MS:
                state = "PUBLICATION_STALE"
        self.read_states[state] = self.read_states.get(state, 0) + 1
        self.last_read_state = state
        if state != src.OK:
            for p in self.pairs.values():
                p.last_state = "UNOBSERVABLE"
                p.broken = True
                p.versions_complete = False
            return closed
        self.pub_age.add(wall_ms - reading.published_ms)
        for key, pair in self.pairs.items():
            self._pair(pair, reading.rows.get(key), wall_ms)
        if reading.stats is not None:
            self._stats(reading.stats)
        return closed

    def _pair(self, p, row, now):
        if row is None:
            st = "NO_ROW"
        elif row.kind == "invalid":
            st = "INVALID_ROW"
        elif row.kind == "not_ok":
            st = "NOT_OK"
            p.not_ok[row.status] = p.not_ok.get(row.status, 0) + 1
        else:
            st = self._ok(p, row, now)
        if row is None or row.kind != "ok" or st == "FUTURE_ROW":
            p.broken = True                 # this read could not see the pair's sequence
            p.versions_complete = False
        p.states[st] = p.states.get(st, 0) + 1
        p.last_state = st
        if st == "FRESH":
            p.last_fresh_ms = now

    def _ok(self, p, row, now):
        rcv, t_src = row.received_ms, row.exchange_ms
        if rcv > now:
            return "FUTURE_ROW"
        identity = row.identity()
        if identity != p.last_identity:
            self._observe(p, row, identity)
        if self.fmt == src.B03:
            self._versions(p, row, now)
        age = now - rcv
        p.age.add(age)
        p.last_age = age
        if not row.source_valid:
            return "INVALID_ROW"
        if t_src is not None and t_src > rcv:
            return "SOURCE_AFTER_RECEIPT"
        if age > MAX_AGE_MS:
            return "SILENT"
        if t_src is None:
            return "RECEIPT_ONLY"
        if now - t_src > MAX_AGE_MS:
            return "LAGGED_SOURCE"
        return "FRESH"

    def _observe(self, p, row, identity):
        """A new version, counted once. Offsets only from new versions: no observation is multiplied."""
        p.new_obs += 1
        if not row.source_valid:
            p.source_invalid += 1
        elif row.exchange_ms is None:
            p.without_source += 1
        else:
            off = row.received_ms - row.exchange_ms
            p.offset.add(off)
            p.last_offset = off
            if p.last_src is not None and row.exchange_ms < p.last_src:
                p.source_inversions += 1
            p.last_src = row.exchange_ms
        p.last_identity = identity

    def _versions(self, p, row, now):
        """B-03 sequences, at every read where the pair is OK (GPT-I1-02).

        A delta between two consecutive reads of the same minute, with nothing unobservable between them, is
        placed in that minute. Any other proven delta (across a minute boundary, after a read that could not
        see the pair) is kept apart with its interval: its versions exist, their time is unknown."""
        ref = (row.session, row.generation, row.sequence)
        last = p.last_ref
        if last is None:
            p.versions_complete = False          # first version seen: what came before is unknown
        elif last[0] != ref[0]:
            p.session_changes += 1               # new producer session: proven break, count unknown
            p.versions_complete = False
        elif ref[2] < last[2]:
            p.sequence_regressions += 1
            p.versions_complete = False
        else:
            delta = ref[2] - last[2]
            if ref[1] != last[1]:
                p.generation_changes += 1
            if not p.broken and p.last_seen_ms // 60_000 * 60_000 == self.minute:
                p.versions += delta
            else:
                p.versions_span += delta
                p.span_from = p.last_seen_ms if p.span_from is None else min(p.span_from, p.last_seen_ms)
                p.span_to = now if p.span_to is None else max(p.span_to, now)
        p.last_ref = ref
        p.last_seen_ms = now
        p.broken = False

    def _stats(self, stats):
        if self.stats_base is not None and any(stats[v][k] < self.stats_base[v][k]
                                               for v in stats for k in src.STAT_KEYS):
            self.stats_reset = True
            self.stats_base = None
        if self.stats_base is None:
            self.stats_base = stats
        self.stats_last = stats

    # ---- minute record -------------------------------------------------------------------------
    def _close(self):
        rec = self.record()
        if self.stats_last is not None:
            self.stats_base = self.stats_last
        self._reset_minute()
        return rec

    def record(self):
        b03 = self.fmt == src.B03
        attempted = self.reads
        pairs = {}
        by_venue, by_asset = {}, {}
        for venue in VENUES:
            vpol = self.policy["venues"].get(venue, pol.EXCLUDED)
            pairs[venue] = {}
            for asset in ASSETS:
                p = self.pairs[(asset, venue)]
                observable = sum(p.states.values())
                fresh = p.states.get("FRESH", 0)
                pairs[venue][asset] = {
                    "policy": vpol,
                    "observable_reads": observable,
                    "states": dict(sorted(p.states.items())),
                    "not_ok": dict(sorted(p.not_ok.items())),
                    "new_observations_sampled": p.new_obs,
                    "without_source": p.without_source,
                    "source_invalid": p.source_invalid,
                    "source_inversions": p.source_inversions,
                    "offset_rcv_minus_src_ms": p.offset.rows(),
                    "age_at_read_ms": p.age.rows(),
                    # No version ever seen for this pair: nothing proves that none was published.
                    # within_minute: exact count between the first and the last read of the minute, when
                    # complete. spanning: proven versions whose time is only known to lie in [from_ms, to_ms].
                    "versions_exhaustive": ({"within_minute": p.versions,
                                             "complete": p.versions_complete and p.last_ref is not None,
                                             "spanning": ({"count": p.versions_span, "from_ms": p.span_from,
                                                           "to_ms": p.span_to} if p.span_from is not None
                                                          else None)}
                                            if b03 else None),
                    "breaks": ({"session_changes": p.session_changes,
                                "generation_changes": p.generation_changes,
                                "sequence_regressions": p.sequence_regressions} if b03 else None),
                }
                for table, k in ((by_venue, venue), (by_asset, asset)):
                    if vpol != pol.ACTIVE and table is by_asset:
                        continue
                    t = table.setdefault(k, {"fresh_reads": 0, "observable_reads": 0, "attempted_reads": 0})
                    t["fresh_reads"] += fresh
                    t["observable_reads"] += observable
                    t["attempted_reads"] += attempted
        for venue in VENUES:
            by_venue[venue]["policy"] = self.policy["venues"].get(venue, pol.EXCLUDED)
        counters = None
        if b03:
            if self.stats_reset or self.stats_last is None or self.stats_base is None:
                counters = {"state": "COUNTER_RESET" if self.stats_reset else "NOT_SEEN", "delta": None}
            else:
                counters = {"state": "OK", "delta": {
                    v: {k: self.stats_last[v][k] - self.stats_base[v][k] for k in src.STAT_KEYS}
                    for v in VENUES}}
        return {
            "schema": SCHEMA,
            "minute_start_ms": self.minute,
            "nature": self.nature,
            "input_format": self.fmt,
            "lock_guarantee": "B03_PRODUCER_LOCK_CHECKED" if b03 else "NONE",
            "identity": "BOOK_REF" if b03 else "RECEIPT_SOURCE_TIMES",
            "decision_use": False,
            "policy": self.policy_ref,
            "max_age_ms": MAX_AGE_MS,
            "reads": {"attempted": attempted, "states": dict(sorted(self.read_states.items())),
                      "clock_regressions": self.clock_regressions, "clock_steps": self.clock_steps},
            "publication_age_ms": self.pub_age.rows(),
            "counters": counters,
            "coverage": {"by_venue": by_venue, "by_asset": by_asset},
            "pairs": pairs,
        }

    def current(self):
        """Live view of the last read (for current.json). Not a record, not archived."""
        venues = {}
        for venue in VENUES:
            venues[venue] = {"policy": self.policy["venues"].get(venue, pol.EXCLUDED), "assets": {}}
            for asset in ASSETS:
                p = self.pairs[(asset, venue)]
                venues[venue]["assets"][asset] = {"state": p.last_state, "age_at_read_ms": p.last_age,
                                                  "last_offset_rcv_minus_src_ms": p.last_offset,
                                                  "last_fresh_read_ms": p.last_fresh_ms}
        return {"minute_start_ms": self.minute, "reads_this_minute": self.reads,
                "last_read_state": self.last_read_state, "venues": venues}
