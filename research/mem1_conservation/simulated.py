"""Simulated Google side for the bench: metadata server, token exchange and object storage, in memory, no network.

It answers the exact requests that ``remote`` builds. It proves our own logic (rights matrix, retries, pages, lost
answers); it does not prove how Google behaves. What it assumes is listed in the contract (§9).
"""
from __future__ import annotations

import base64
import collections
import hashlib
import hmac
import json
from urllib.parse import parse_qs, unquote, urlsplit

from research.mem1_conservation.remote import METADATA, PAGE, SCOPE, STORAGE, md5

PROVIDER = "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/synthetic/providers/vm"
BUCKET = "synthetic-bucket"
VM = {"project_id": "synthetic-project", "zone": "us-central1-a", "instance_id": "1111"}
ACCOUNT = "shared-default@synthetic"
# The rights table of the plan, as the service enforces it. Nobody may replace or delete.
GRANTS = {
    "producer": {"create": ("lots/", "waiting/", "reports/", "status/producer/"),
                 "read": ("receipts/", "report-receipts/", "rejects/", "waiting/")},
    "verifier": {"create": ("receipts/", "report-receipts/", "rejects/", "mirror/", "replays/", "inventory/", "status/verifier/"),
                 "read": ("",)},
    "monitor": {"create": ("monitor/",), "read": ("",)},
    "operator": {"create": (), "read": ("",)},
}
CLASS_A, CLASS_B = ("create", "list"), ("read",)


class Google:
    def __init__(self, clock_ms):
        self.clock_ms, self.objects, self._tokens, self._secret = clock_ms, {}, {}, b"synthetic-signature-key"
        self._generation, self.faults, self.page = 1000, [], PAGE
        self.exists_answers_403 = False            # a service that checks the right to replace before the precondition
        self.calls, self.bytes_out = collections.Counter(), collections.Counter()
        self.disabled, self.rejected = False, 0

    # faults ------------------------------------------------------------------------------------------
    def fail(self, op, match, action, times=1, skip=0):
        """``action``: an HTTP status, ``lost_before`` (never arrives) or ``lost_after`` (done, answer lost)."""
        self.faults.append({"op": op, "match": match, "action": action, "times": times, "skip": skip})

    def _fault(self, op, name):
        for f in self.faults:
            if f["op"] == op and f["match"] in name and f["times"] > 0:
                if f["skip"]:
                    f["skip"] -= 1
                    continue
                f["times"] -= 1
                return f["action"]
        return None

    # identity ----------------------------------------------------------------------------------------
    def _sign(self, claims):
        body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode()).decode()
        return body + "." + hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()

    def instance_token(self, vm, audience, lifetime_s=3600):
        return self._sign({"iss": "https://accounts.google.com", "aud": audience, "email": ACCOUNT, "sub": "42",
                           "exp": self.clock_ms() // 1000 + lifetime_s, "google": {"compute_engine": vm}})

    def _exchange(self, body):
        q = json.loads(body)
        claims, _, mac = q["subjectToken"].partition(".")
        if not hmac.compare_digest(mac, hmac.new(self._secret, claims.encode(), hashlib.sha256).hexdigest()):
            return 400, {}
        c = json.loads(base64.urlsafe_b64decode(claims))
        ok = (not self.disabled and q["audience"] == PROVIDER and c["aud"] == "https:" + PROVIDER and q["scope"] == SCOPE
              and c["exp"] * 1000 > self.clock_ms() and c.get("google", {}).get("compute_engine") == VM)
        return (200, self._grant("producer")) if ok else (400, {})

    def _grant(self, role):
        token = hashlib.sha256(f"{role}{len(self._tokens)}".encode()).hexdigest()
        self._tokens[token] = (role, self.clock_ms() + 3_600_000)
        return {"access_token": token, "expires_in": 3600}

    # transport ---------------------------------------------------------------------------------------
    def host(self, *, vm=None, account=None):
        """``send`` as seen from one place: a virtual machine, or a job with its own service account."""
        def send(method, url, headers, body):
            if url.startswith(METADATA):
                if headers.get("Metadata-Flavor") != "Google" or (vm is None and account is None):
                    return 404, {}, b""
                if "identity?" in url:
                    return 200, {}, self.instance_token(vm, parse_qs(urlsplit(url).query)["audience"][0]).encode()
                return 200, {}, json.dumps(self._grant(account)).encode()
            if url == "https://sts.googleapis.com/v1/token":
                status, doc = self._exchange(body)
                return status, {}, json.dumps(doc).encode()
            return self._storage(method, url, headers, body)
        return send

    def _storage(self, method, url, headers, body):
        u = urlsplit(url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        assert url.startswith(STORAGE) and f"/b/{BUCKET}/o" in u.path
        name = unquote(u.path.partition(f"/b/{BUCKET}/o/")[2])
        op = {"POST": "create", "GET": "read" if name else "list"}.get(method, "delete")
        target = q.get("name") or name or q.get("prefix", "")
        action = self._fault(op, target)
        if action == "lost_before":
            raise TimeoutError
        if isinstance(action, int):
            return action, {}, b"{}"
        role, until = self._tokens.get(headers.get("Authorization", "")[7:], (None, 0))
        if role is None or until <= self.clock_ms():
            self.rejected += 1
            return 401, {}, b"{}"
        self.calls[role, op] += 1
        answer = getattr(self, "_" + op)(GRANTS[role], target, q, body)
        if op == "read":
            self.bytes_out[role] += len(answer[2])
        if action == "lost_after":
            raise TimeoutError
        return answer

    def _create(self, grant, name, q, body):
        if not name.startswith(grant["create"] or ("\0",)):
            return 403, {}, b"{}"
        if name in self.objects:                   # replacing needs the right to delete, which nobody has
            return (412 if q.get("ifGenerationMatch") == "0" and not self.exists_answers_403 else 403), {}, b"{}"
        self.put(name, body)
        return 200, {}, json.dumps({"name": name, "md5Hash": md5(body)}).encode()

    def _read(self, grant, name, q, _body):
        if not name.startswith(grant["read"]):
            return 403, {}, b"{}"
        it = self.objects.get(name)
        if it is None or q.get("generation", it["generation"]) != it["generation"]:
            return 404, {}, b"{}"
        return 200, {"x-goog-hash": "crc32c=AAAAAA==,md5=" + it["md5"]}, it["data"]

    def _list(self, grant, prefix, q, _body):
        if not prefix.startswith(grant["read"]):
            return 403, {}, b"{}"
        after = q.get("pageToken") or q.get("startOffset", "")
        names = sorted(n for n in self.objects if n.startswith(prefix) and n >= after)
        size = min(self.page, int(q["maxResults"]))
        doc = {"items": [{"name": n, "generation": self.objects[n]["generation"], "size": str(len(self.objects[n]["data"])),
                          "md5Hash": self.objects[n]["md5"]} for n in names[:size]]}
        if len(names) > size:
            doc["nextPageToken"] = names[size]
        return 200, {}, json.dumps(doc).encode()

    def _delete(self, _grant, _name, _q, _body):
        return 403, {}, b"{}"

    # hands of the bench (an accident, or an administrator), outside any role ---------------------------
    def put(self, name, data):
        self._generation += 1
        self.objects[name] = {"data": data, "md5": md5(data), "generation": str(self._generation)}

    def rot(self, name):
        """Bytes change, the service's own metadata do not."""
        data = bytearray(self.objects[name]["data"])
        data[len(data) // 2] ^= 1
        self.objects[name]["data"] = bytes(data)

    def export(self, folder):
        for name, it in self.objects.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(it["data"])
