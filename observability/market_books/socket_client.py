"""Une connexion WebSocket publique, bibliothèque standard seule. Le codage vient de ``radar_composite.bbo_wire``."""

from __future__ import annotations

import json
import os
import socket
import ssl
import time
import urllib.parse
import zlib

from observability.radar_composite import bbo_wire as wire

TIMEOUT_S = 10.0
MAX_MESSAGE = 8_000_000
MAX_HEAD = 16_384
_TLS = ssl.create_default_context()


class Closed(OSError):
    """La connexion ne sert plus : fermée par l'exchange, muette ou illisible."""


class Socket:
    def __init__(self, host: str, path: str, headers: dict[str, str] | None = None):
        name, _, port = host.partition(":")
        self._sock = _TLS.wrap_socket(_dial(name, int(port or 443)), server_hostname=name)
        self._parser = wire.FrameParser(MAX_MESSAGE)
        self.heard = time.monotonic()
        try:
            key = wire.new_key()
            head = wire.handshake_request(name, path, key, user_agent="market-books")
            extra = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items()).encode("ascii")
            self._sock.sendall(head[:-2] + extra + b"\r\n")
            raw = b""
            while b"\r\n\r\n" not in raw:
                piece = self._sock.recv(4096)
                if not piece or len(raw) > MAX_HEAD:
                    raise Closed("refus de la connexion")
                raw += piece
            self._first = wire.parse_handshake_response(raw, key)[1]
        except BaseException:
            self._sock.close()
            raise

    def send(self, payload: bytes, opcode: int = wire.OP_TEXT) -> None:
        self._sock.settimeout(TIMEOUT_S)
        self._sock.sendall(wire.encode_client_frame(opcode, payload))

    def ping(self) -> None:
        self.send(b"", wire.OP_PING)

    def messages(self, wait_s: float) -> list[dict]:
        """Messages JSON arrivés avant ``wait_s`` ; vide si rien n'est venu."""
        data, self._first = self._first, b""
        if not data:
            self._sock.settimeout(wait_s)
            try:
                data = self._sock.recv(262_144)
            except TimeoutError:
                return []
            if not data:
                raise Closed("fermée par l'exchange")
        self.heard = time.monotonic()
        out = []
        try:
            for opcode, payload in self._parser.feed(data):
                if opcode == wire.OP_PING:
                    self.send(payload, wire.OP_PONG)
                elif opcode == wire.OP_CLOSE:
                    raise Closed("fermée par l'exchange")
                elif opcode in wire.DATA_OPCODES:
                    if payload[:2] == b"\x1f\x8b":
                        payload = _inflate(payload)
                    if payload != b"pong":
                        out.append(json.loads(payload))
        except wire.WireError as exc:
            raise Closed(f"trame illisible ({exc.code})") from exc
        return out

    def close(self) -> None:
        self._sock.close()


def _inflate(payload: bytes) -> bytes:
    unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = unpack.decompress(payload, MAX_MESSAGE)
    except zlib.error as exc:
        raise Closed("message illisible") from exc
    if unpack.unconsumed_tail or not unpack.eof:
        raise Closed("message trop long ou coupé")
    return out


def _dial(host: str, port: int) -> socket.socket:
    proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY", ""))  # absent en production
    if not proxy.hostname:
        return socket.create_connection((host, port), TIMEOUT_S)
    link = socket.create_connection((proxy.hostname, proxy.port), TIMEOUT_S)
    link.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
    raw = b""
    while b"\r\n\r\n" not in raw and (piece := link.recv(1)):
        raw += piece
    if b" 200" not in raw.split(b"\r\n", 1)[0]:
        link.close()
        raise Closed("relais refusé")
    return link
