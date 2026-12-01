"""assets/launcher is the CalWeave.app executable: its bytes are part of the app's cdhash,
which is what macOS ties the Calendar and Accessibility grants to. A rebuilt launcher means
every user grants permissions again, so it must only ever change on purpose."""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "assets" / "launcher"

# Update only together with a deliberate launcher rebuild (and say so in the release notes).
PINNED_SHA256 = "f9bc03b958b21a1f1ae25ffe362341e74f0fdd370ba1cf00dd4db437daf35f35"

FAT_MAGIC = 0xCAFEBABE
CPU_X86_64 = 0x01000007
CPU_ARM64 = 0x0100000C


def test_launcher_sha256_is_pinned():
    assert hashlib.sha256(LAUNCHER.read_bytes()).hexdigest() == PINNED_SHA256


def test_launcher_is_universal_binary():
    data = LAUNCHER.read_bytes()
    magic, count = struct.unpack(">II", data[:8])
    assert magic == FAT_MAGIC
    cputypes = {struct.unpack(">I", data[8 + 20 * i:12 + 20 * i])[0] for i in range(count)}
    assert {CPU_X86_64, CPU_ARM64} <= cputypes


def test_launcher_source_reads_launch_conf():
    src = (ROOT / "assets" / "launcher.c").read_text()
    assert "launch.conf" in src
