"""Pure hooks for decoded market-books inputs. No connection or subscriptions."""

from journal import stamp


def origin(venue, payload, rest=False):
    if rest:
        field = {"MEXC": "timestamp", "KUCOIN": "snapshot.ts"}[venue]
    elif venue == "MEXC":
        field = "cts" if payload["data"].get("cts") else "ts"
    else:
        field = {
            "OKX": "ts",
            "BITGET": "ts",
            "KUCOIN": "timestamp",
            "HTX": "tick.ts",
            "GATE": "t",
        }[venue]
    if field == "tick.ts":
        value = payload["tick"]["ts"]
    elif field == "cts":
        value = payload["data"]["cts"]
    else:
        value = payload[field.split(".")[-1]]
    if type(value) not in (int, str) or not str(value).isdigit() or int(value) <= 0:
        raise ValueError("time")
    value = int(value)
    factor = 1000000 if field == "snapshot.ts" else 1
    return dict(
        field=field, raw_time=value, unit="ns" if rest and venue == "KUCOIN" else "ms"
    ), value // factor


class Batches:
    """Pass the stamp taken when the completing socket read returns."""

    def __init__(self):
        self.number = 0

    def received(self, docs, received):
        self.number += 1
        for rank, doc in enumerate(docs):
            if doc in (None, "ping", "pong"):
                continue
            yield (
                doc,
                dict(
                    receive=received, decode=stamp(), batch=str(self.number), rank=rank
                ),
            )


def poll_trace(
    queued, request, received, decoded, applied, pages, holes, recovery, last
):
    return dict(
        queued_ns=queued[1],
        request_ns=request[1],
        receive=received,
        decode=decoded,
        apply=applied,
        pages=pages,
        holes=holes,
        recovery=recovery,
        last_event=last,
    )
