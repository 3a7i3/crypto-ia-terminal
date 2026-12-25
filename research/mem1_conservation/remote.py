"""Remote store adapter: the ``store.Store`` operations over the Cloud Storage JSON API, with typed failures.

Nothing here opens a connection. Every request goes through ``send(method, url, headers, body)``, given by the
caller, which returns ``(status, headers, body)`` or raises ``TimeoutError``; the bench gives a simulated service and
no real sender exists in this repository yet. A failure is never read as an absence: only a 404 means "no such
object", and a list that cannot be read to its last page is refused whole.

Identity: the host asks its metadata server for an instance token (project, zone, instance), Google's token service
checks it against a federation condition and returns a short-lived storage token. No key exists anywhere.
"""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import quote, urlencode

from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation.store import CREATED, EXISTS, no_hook

METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/"
STS = "https://sts.googleapis.com/v1/token"
STORAGE = "https://storage.googleapis.com"
SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"
PAGE = 1000
ATTEMPTS = 4                       # per request; then the failure is reported
TRANSIENT = (408, 429, 500, 502, 503, 504)
MARGIN_MS = 300_000                # a token is renewed five minutes before it ends

UNAUTHENTICATED, FORBIDDEN, RATE_LIMITED = "UNAUTHENTICATED", "FORBIDDEN", "RATE_LIMITED"
UNAVAILABLE, TIMEOUT, UNEXPECTED = "UNAVAILABLE", "TIMEOUT", "UNEXPECTED_RESPONSE"
LIST_INCOMPLETE = "LIST_INCOMPLETE"
CREATE_UNCERTAIN = "CREATE_FORBIDDEN_OR_EXISTS"
UPLOAD_CORRUPT = "UPLOAD_CORRUPT"


class StoreError(Exception):
    """The remote store did not give an answer that can be used. Says nothing about the existence of an object."""

    def __init__(self, kind, detail=""):
        super().__init__(f"{kind}:{detail}" if detail else kind)
        self.kind, self.detail = kind, detail


def md5(data):
    return base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode()


def _kind(status):
    return {401: UNAUTHENTICATED, 403: FORBIDDEN, 408: TIMEOUT, 429: RATE_LIMITED}.get(
        status, UNAVAILABLE if status >= 500 else UNEXPECTED)


def _json(body, what):
    try:
        doc = json.loads(body)
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        raise StoreError(UNEXPECTED, what)
    return doc


class _Identity:
    """A short-lived access token, kept in memory only."""

    def __init__(self, send, clock_ms):
        self.send, self.clock_ms, self._token, self._until = send, clock_ms, None, 0

    def token(self, *, renew=False):
        if renew or self._token is None or self.clock_ms() >= self._until - MARGIN_MS:
            now, doc = self.clock_ms(), self._fetch()
            if not isinstance(doc.get("access_token"), str) or type(doc.get("expires_in")) is not int:
                raise StoreError(UNEXPECTED, "TOKEN")
            self._token, self._until = doc["access_token"], now + doc["expires_in"] * 1000
        return self._token

    def _call(self, method, url, headers, body, what):
        try:
            status, _h, out = self.send(method, url, headers, body)
        except TimeoutError:
            raise StoreError(TIMEOUT, what) from None
        if status != 200:                          # the answer may quote the token: only its status is kept
            raise StoreError(UNAUTHENTICATED if status in (400, 401, 403) else _kind(status), f"{what}:{status}")
        return out


class InstanceIdentity(_Identity):
    """Producer: instance token -> federated token. ``provider``: full resource name of the federation provider."""

    def __init__(self, send, clock_ms, provider):
        super().__init__(send, clock_ms)
        self.provider = provider

    def _fetch(self):
        url = METADATA + "identity?" + urlencode({"audience": "https:" + self.provider, "format": "full"})
        proof = self._call("GET", url, {"Metadata-Flavor": "Google"}, None, "INSTANCE_TOKEN").decode()
        body = json.dumps({"grantType": "urn:ietf:params:oauth:grant-type:token-exchange", "audience": self.provider,
                           "scope": SCOPE, "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
                           "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt", "subjectToken": proof}).encode()
        return _json(self._call("POST", STS, {"Content-Type": "application/json"}, body, "TOKEN_EXCHANGE"), "TOKEN_EXCHANGE")


class ServiceIdentity(_Identity):
    """Verifier and monitor: the token of the service account attached to their own job."""

    def _fetch(self):
        return _json(self._call("GET", METADATA + "token", {"Metadata-Flavor": "Google"}, None, "SERVICE_TOKEN"), "SERVICE_TOKEN")


def federation_condition(project_id, zone, instance_id):
    """The condition to put on the federation provider: this exact machine, whatever account it shares."""
    base = "assertion.google.compute_engine"
    return (f"{base}.project_id == '{project_id}' && {base}.zone == '{zone}' && "
            f"{base}.instance_id == '{instance_id}'")


class RemoteStore:
    """Same operations as the local store. The rights are those of the identity, enforced by the service."""

    def __init__(self, send, bucket, identity, *, sleep=lambda _s: None, hook=no_hook):
        self.send, self.bucket, self.identity, self.sleep, self.hook = send, bucket, identity, sleep, hook
        self.bytes_put = 0

    def role(self, *, create=(), read=(), hook=no_hook):
        return RemoteStore(self.send, self.bucket, self.identity, sleep=self.sleep, hook=hook)

    def _request(self, method, url, body=None, headers=None):
        """(status, headers, body, number of attempts whose outcome is unknown). Repeats what may be repeated."""
        unknown, last, renew = 0, None, False
        for attempt in range(ATTEMPTS):
            if attempt:
                self.sleep(2 ** (attempt - 1))
            try:
                status, h, out = self.send(method, url, dict(
                    headers or {}, Authorization="Bearer " + self.identity.token(renew=renew)), body)
            except TimeoutError:
                unknown, last = unknown + 1, StoreError(TIMEOUT)
                continue
            if status == 401 and not renew:
                renew, last = True, StoreError(UNAUTHENTICATED)
                continue
            renew = False
            if status not in TRANSIENT:
                return status, h, out, unknown
            unknown, last = unknown + 1, StoreError(_kind(status), str(status))
        raise last

    def _object(self, name):
        return f"{STORAGE}/storage/v1/b/{self.bucket}/o/{quote(name, safe='')}"

    def put_new(self, name, data):
        """CREATED: these bytes are there. EXISTS: an object of that name was there first, its bytes are not judged
        here. Anything else raises: a creation that is not established is never reported as done."""
        vlt._safe_name(name)
        q = urlencode({"uploadType": "media", "name": name, "ifGenerationMatch": 0})
        status, _h, out, unknown = self._request("POST", f"{STORAGE}/upload/storage/v1/b/{self.bucket}/o?{q}", data,
                                                 {"Content-Type": "application/octet-stream"})
        if status == 200:
            if _json(out, "CREATE").get("md5Hash") != md5(data):
                raise StoreError(UPLOAD_CORRUPT, name)
            self.bytes_put += len(data)
            return CREATED
        if status == 412:
            if unknown:                            # perhaps our own write, whose answer was lost: compare if allowed
                try:
                    if self.read(name) == data:
                        return CREATED
                except StoreError as exc:
                    if exc.kind != FORBIDDEN:
                        raise
            return EXISTS
        if status == 403:                          # no right to replace may also be answered this way
            raise StoreError(CREATE_UNCERTAIN, name)
        raise StoreError(_kind(status), f"CREATE:{status}")

    def read(self, name, generation=None):
        """Bytes of an object (of one generation if given), or None only if the service says it does not exist."""
        vlt._safe_name(name)
        url = self._object(name) + "?alt=media" + (f"&generation={generation}" if generation else "")
        for attempt in (1, 2):
            status, h, out, _unknown = self._request("GET", url)
            if status == 404:
                return None
            if status != 200:
                raise StoreError(_kind(status), f"READ:{status}")
            announced = [x.strip()[4:] for x in h.get("x-goog-hash", "").split(",") if x.strip().startswith("md5=")]
            if not announced or announced[0] == md5(out):
                break                              # after a second difference the bytes are returned: the caller hashes them
        return out

    def list_items(self, prefix, after=None):
        """Every object under a prefix with size, MD5 and generation, or a refusal: never a partial list."""
        items, page, seen = [], None, set()
        while True:
            q = {"prefix": prefix, "maxResults": PAGE, "fields": "nextPageToken,items(name,generation,size,md5Hash)"}
            if after:
                q["startOffset"] = after
            if page:
                q["pageToken"] = page
            try:
                status, _h, out, _unknown = self._request("GET", f"{STORAGE}/storage/v1/b/{self.bucket}/o?{urlencode(q)}")
            except StoreError as exc:
                raise StoreError(LIST_INCOMPLETE, f"{prefix}:{exc}") from None
            if status != 200:
                raise StoreError(FORBIDDEN if status == 403 else LIST_INCOMPLETE, f"LIST:{prefix}:{status}")
            doc = _json(out, "LIST")
            for it in doc.get("items", []):
                if not it["name"].startswith(prefix) or (items and it["name"] <= items[-1]["name"]):
                    raise StoreError(LIST_INCOMPLETE, f"{prefix}:ORDER")
                items.append({"name": it["name"], "generation": str(it["generation"]), "bytes": int(it["size"]),
                              "md5": it.get("md5Hash")})
            page = doc.get("nextPageToken")
            if not page:
                return items
            if page in seen:
                raise StoreError(LIST_INCOMPLETE, f"{prefix}:PAGE_REPEATED")
            seen.add(page)

    def list(self, prefix):
        return [it["name"] for it in self.list_items(prefix)]
