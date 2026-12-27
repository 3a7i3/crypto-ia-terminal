"""Client WebSocket minimal, bibliothèque standard seule : lecture publique, une connexion, un seul fil.

Seul ce qu'il faut à la collecte est écrit : texte, réponse aux pings, messages en plusieurs morceaux. Aucune extension
n'est demandée ; une trame inattendue ferme la connexion et l'appelant en ouvre une autre.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import urllib.parse
from decimal import Decimal

_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 8_000_000
TEXT, CLOSE, PING, PONG = 1, 8, 9, 10


class Closed(OSError):
    pass


def frame(kind: int, payload: bytes, mask: bytes) -> bytes:
    """Trame d'un client : toujours entière et masquée."""
    size = len(payload)
    head = bytes([0x80 | kind])
    if size < 126:
        head += bytes([0x80 | size])
    elif size < 65_536:
        head += bytes([0x80 | 126]) + struct.pack("!H", size)
    else:
        head += bytes([0x80 | 127]) + struct.pack("!Q", size)
    return head + mask + bytes(value ^ mask[i % 4] for i, value in enumerate(payload))


def parse(buffer: bytes) -> tuple[bool, int, bytes, int] | None:
    """``(dernier morceau, genre, contenu, octets lus)`` ; ``None`` tant que la trame n'est pas entière."""
    if len(buffer) < 2:
        return None
    first, second = buffer[0], buffer[1]
    if first & 0x70 or second & 0x80:
        raise Closed("trame inattendue")
    size, at = second & 0x7F, 2
    if size == 126:
        if len(buffer) < 4:
            return None
        size, at = struct.unpack_from("!H", buffer, 2)[0], 4
    elif size == 127:
        if len(buffer) < 10:
            return None
        size, at = struct.unpack_from("!Q", buffer, 2)[0], 10
    if size > MAX_MESSAGE:
        raise Closed("trame trop longue")
    if len(buffer) < at + size:
        return None
    return bool(first & 0x80), first & 0x0F, bytes(buffer[at : at + size]), at + size


class Socket:
    """``receive`` rend un message JSON, un texte simple, ou ``None`` si rien n'arrive pendant ``wait_s``."""

    def __init__(self, url: str, wait_s: float = 1.0, timeout_s: float = 10.0):
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY", ""))  # absent en production
        raw = socket.create_connection((proxy.hostname, proxy.port) if proxy.hostname else (host, 443), timeout_s)
        try:
            if proxy.hostname:
                raw.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode())
                if b" 200" not in self._headers(raw)[0].split(b"\r\n")[0]:
                    raise Closed("tunnel refusé")
            self._link = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            key = base64.b64encode(os.urandom(16))
            self._link.sendall(
                f"GET {parts.path or '/'} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key.decode()}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: market-tape\r\n\r\n".encode()
            )
            head, rest = self._headers(self._link)
            proof = base64.b64encode(hashlib.sha1(key + _GUID).digest())
            if b" 101" not in head.split(b"\r\n")[0] or proof not in head:
                raise Closed(f"refus {head[:40]!r}")
        except BaseException:
            raw.close()
            raise
        self._link.settimeout(wait_s)
        self._buffer, self._parts = bytearray(rest), bytearray()

    @staticmethod
    def _headers(link) -> tuple[bytes, bytes]:
        held = b""
        while b"\r\n\r\n" not in held:
            piece = link.recv(4_096)
            if not piece or len(held) > 65_536:
                raise Closed("réponse coupée")
            held += piece
        head, rest = held.split(b"\r\n\r\n", 1)
        return head, rest

    def send(self, value) -> None:
        text = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
        self._send(TEXT, text.encode())

    def _send(self, kind: int, payload: bytes) -> None:
        self._link.sendall(frame(kind, payload, os.urandom(4)))

    def receive(self):
        while True:
            found = parse(self._buffer)
            if found is None:
                try:
                    piece = self._link.recv(65_536)
                except (socket.timeout, ssl.SSLWantReadError):
                    return None
                if not piece:
                    raise Closed("connexion fermée")
                self._buffer += piece
                continue
            last, kind, payload, used = found
            del self._buffer[:used]
            if kind == PING:
                self._send(PONG, payload)
            elif kind == CLOSE:
                raise Closed("fermée par l'exchange")
            elif kind in (0, TEXT):
                self._parts += payload
                if len(self._parts) > MAX_MESSAGE:
                    raise Closed("message trop long")
                if last:
                    text = bytes(self._parts)
                    self._parts.clear()
                    return json.loads(text, parse_float=Decimal) if text[:1] in b"{[" else text.decode()

    def close(self) -> None:
        try:
            self._link.close()
        except OSError:
            pass
