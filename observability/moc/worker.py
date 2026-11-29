"""Trusted entry point for a bounded generic child. No research profiles run here."""

from __future__ import annotations

import ctypes as c
import errno
import json
import os
import resource
import signal
import socket
import sys
import time

READY = b"MOC03B\n"
CHILD_BYTES = 32 * 1024
CHILD_ADDRESS_SPACE = 192 * 1024**2
ALLOW = 0x7FFF0000
ERRNO = 0x00050000
EQ = 4
PR_SET_PDEATHSIG = 1


class Arg(c.Structure):
    _fields_ = [("index", c.c_uint), ("op", c.c_int), ("value", c.c_uint64), ("second", c.c_uint64)]


def install_filter() -> None:
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes, lib.seccomp_init.restype = [c.c_uint32], c.c_void_p
    lib.seccomp_release.argtypes, lib.seccomp_release.restype = [c.c_void_p], None
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Arg)]
    lib.seccomp_load.argtypes = [c.c_void_p]
    context = lib.seccomp_init(ERRNO | errno.EPERM)
    if not context:
        raise OSError("seccomp_init")
    try:
        def allow(name: str, descriptor: int | None = None) -> None:
            number = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            if number < 0:
                raise OSError("seccomp syscall")
            comparison = c.pointer(Arg(0, EQ, descriptor, 0)) if descriptor is not None else None
            if lib.seccomp_rule_add_array(context, ALLOW, number, int(comparison is not None), comparison):
                raise OSError("seccomp rule")

        # Children inherit only pipes for input/output. File opens, process
        # creation, sockets, and IPC outside those pipes are denied by default.
        for syscall in ("exit", "exit_group", "brk", "mmap", "munmap", "mremap",
                        "mprotect", "madvise", "futex", "clock_gettime", "rt_sigreturn",
                        "rt_sigaction", "rt_sigprocmask", "close"):
            allow(syscall)
        allow("read", 0)
        allow("write", 1)
        allow("write", 2)
        if lib.seccomp_load(context):
            raise OSError("seccomp_load")
    finally:
        lib.seccomp_release(context)


def _read() -> bytes:
    data = bytearray()
    while len(data) <= CHILD_BYTES:
        chunk = os.read(0, CHILD_BYTES + 1 - len(data))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > CHILD_BYTES:
        os._exit(65)
    return bytes(data)


def _write(data: bytes) -> None:
    while data:
        data = data[os.write(1, data):]


def _rights_probe(path: str) -> bytes:
    results = {}
    for name, action in (
        ("read_file", lambda: os.open(path, os.O_RDONLY)),
        ("write_file", lambda: os.open(path, os.O_WRONLY)),
        ("network_socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM)),
    ):
        try:
            value = action()
        except OSError as exc:
            results[name] = exc.errno
        else:
            if isinstance(value, int):
                os.close(value)
            else:
                value.close()
            results[name] = 0
    return json.dumps(results, sort_keys=True).encode()


def main() -> None:
    mode, cpu, parent = sys.argv[1:4]
    try:
        libc = c.CDLL(None)
        if libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) or os.getppid() != int(parent):
            os._exit(70)
        resource.setrlimit(resource.RLIMIT_CPU, (int(cpu), int(cpu)))
        resource.setrlimit(resource.RLIMIT_AS, (CHILD_ADDRESS_SPACE, CHILD_ADDRESS_SPACE))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        install_filter()
    except (OSError, ValueError):
        os._exit(70)  # fail closed before consuming any fixture
    _write(READY)
    data = _read()
    if mode == "echo":
        _write(data)
    elif mode == "rights":
        _write(_rights_probe(data.decode()))
    elif mode == "resource":
        try:
            bytearray(CHILD_ADDRESS_SPACE + 1)
        except MemoryError:
            os._exit(74)
        os._exit(71)
    elif mode == "timeout":
        # Only used by the acceptance harness with a short deadline.
        end = time.monotonic() + 30
        while time.monotonic() < end:
            pass
    else:
        os._exit(65)
    os._exit(0)


if __name__ == "__main__":
    main()
