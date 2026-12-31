"""Linux half of the wall (#1472): close TCP ports for this program and everything it starts, then run it.

`python wall_landlock.py 8765,8443 -- cmd args`: a Landlock ruleset (kernel 6.7 and newer, ABI 4) that handles
`connect()` on TCP and allows every port except the closed ones. Landlock only has "allow these" rules, so it adds a rule
for each of the other 65 533 ports (about 0.1 s). It runs standalone (`python -S`): ctypes and the standard library only.
Exit 126 and one line on stderr when the kernel cannot do it, so `wall.check()` finds out before a step relies on it."""

from __future__ import annotations

import _signal as signal  # the C module: `signal` costs an import of `enum` on every command
import ctypes
import os
import struct
import sys

SYS_CREATE, SYS_ADD, SYS_RESTRICT = 444, 445, 446  # the same number on every architecture
CREATE_VERSION = 1 << 0
ACCESS_NET_CONNECT_TCP = 1 << 1
RULE_NET_PORT = 2
PR_SET_NO_NEW_PRIVS = 38


def restrict(closed: set[int]) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = libc.syscall(SYS_CREATE, None, 0, CREATE_VERSION)
    if abi < 4:
        raise OSError(f"Landlock network rules need ABI 4 (Linux 6.7); this kernel has {abi if abi > 0 else 'none'}")
    attr = struct.pack("QQ", 0, ACCESS_NET_CONNECT_TCP)  # handled_access_fs, handled_access_net
    fd = libc.syscall(SYS_CREATE, ctypes.c_char_p(attr), len(attr), 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset failed")
    rule = ctypes.create_string_buffer(16)
    for port in range(65536):
        if port in closed:
            continue
        struct.pack_into("QQ", rule, 0, ACCESS_NET_CONNECT_TCP, port)
        if libc.syscall(SYS_ADD, fd, RULE_NET_PORT, rule, 0) != 0:
            raise OSError(ctypes.get_errno(), f"landlock_add_rule failed for port {port}")
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(NO_NEW_PRIVS) failed")
    if libc.syscall(SYS_RESTRICT, fd, 0) != 0:
        raise OSError(ctypes.get_errno(), "landlock_restrict_self failed")
    os.close(fd)


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: wall_landlock.py PORT[,PORT...] -- cmd [args]", file=sys.stderr)
        return 2
    try:
        restrict({int(p) for p in argv[1].split(",") if p})
    except (OSError, ValueError) as exc:
        print(f"error: the wall could not close ports: {exc}", file=sys.stderr)
        return 126
    for sig in (signal.SIGPIPE, signal.SIGXFSZ):  # Python starts with these ignored and exec keeps that: the command must see its own
        signal.signal(sig, signal.SIG_DFL)
    try:
        os.execvp(argv[3], argv[3:])
    except OSError as exc:
        print(f"error: could not start {argv[3]}: {exc}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv))
