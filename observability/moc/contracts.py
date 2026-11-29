"""JSON and bounded contract primitives for MOC, with the B02 wire format."""

from __future__ import annotations

import re
from decimal import Decimal

from observability.meo_memory.canon import MemoryRefusal as Refusal
from observability.meo_memory.canon import is_sha256, sha256, strict_json

CONTROL_ESCAPES = {point: f"\\u{point:04x}" for point in range(32)}
CONTROL_ESCAPES.update({ord('"'): '\\"', ord('\\'): '\\\\'})
DECIMAL = re.compile(r"(?:0|-?[1-9][0-9]*(?:\.[0-9]*[1-9])?|-?0\.[0-9]*[1-9])")
INDEX = re.compile(r"0|[1-9][0-9]{0,18}")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*")
SAFE_INTEGER = 2**53 - 1


def _encode(value, depth: int) -> str:
    if depth > 48:
        raise Refusal("INPUT_REFUSED", "JSON_DEPTH")
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int and abs(value) <= SAFE_INTEGER:
        return str(value)
    if isinstance(value, str):
        return '"' + value.translate(CONTROL_ESCAPES) + '"'
    if isinstance(value, list):
        return "[" + ",".join(_encode(v, depth + 1) for v in value) + "]"
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        fields = (_encode(k, depth + 1) + ":" + _encode(value[k], depth + 1) for k in sorted(value))
        return "{" + ",".join(fields) + "}"
    raise Refusal("INPUT_REFUSED", "JSON_TYPE_OR_INTEGER")


def canonical(value) -> bytes:
    try:
        return _encode(value, 0).encode("utf-8")
    except UnicodeEncodeError:
        raise Refusal("INPUT_REFUSED", "JSON_SURROGATE") from None


def object_bytes(raw: bytes, cap: int, *, category: str = "INPUT_REFUSED") -> dict:
    if len(raw) > cap:
        raise Refusal("BUDGET_EXCEEDED", "DOCUMENT_BYTES")
    obj = strict_json(raw, category)
    if not isinstance(obj, dict):
        raise Refusal(category, "JSON_OBJECT_REQUIRED")
    try:
        canonical(obj)
    except Refusal as exc:
        raise Refusal(category, exc.detail) from None
    return obj


def fields(value, required: str, optional: str = "") -> dict:
    required_keys = set(required.split())
    if not isinstance(value, dict) or not required_keys <= value.keys() <= required_keys | set(optional.split()):
        raise Refusal("INPUT_REFUSED", "OBJECT_FIELDS")
    return value


def choice(value, choices) -> None:
    if not isinstance(value, str) or value not in choices:
        raise Refusal("INPUT_REFUSED", "ENUM")


def token(value, *, fixture: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 160 or not TOKEN.fullmatch(value):
        raise Refusal("INPUT_REFUSED", "TOKEN")
    if fixture and (not value.startswith("fixture:") or "/" in value or ".." in value):
        raise Refusal("INPUT_REFUSED", "FIXTURE_LOCATOR")
    return value


def index(value) -> int:
    if not isinstance(value, str) or not INDEX.fullmatch(value) or int(value) > 2**63 - 1:
        raise Refusal("INPUT_REFUSED", "INDEX")
    return int(value)


def decimal(value) -> Decimal:
    if not isinstance(value, str) or len(value) > 128 or not DECIMAL.fullmatch(value):
        raise Refusal("INPUT_REFUSED", "DECIMAL")
    return Decimal(value)


def array(value, *, cap: int = 100) -> list:
    if not isinstance(value, list) or len(value) > cap:
        raise Refusal("INPUT_REFUSED", "ARRAY")
    return value


def tokens(value, *, ordered: bool = False) -> list:
    result = [token(item) for item in array(value)]
    if len(result) != len(set(result)) or (ordered and result != sorted(result)):
        raise Refusal("INPUT_REFUSED", "TOKEN_ORDER_OR_DUPLICATE")
    return result


def digest(value) -> str:
    if not is_sha256(value):
        raise Refusal("INPUT_REFUSED", "SHA256")
    return value


def fingerprint(value) -> str:
    return sha256(canonical(value))
