"""Return model memory to the operating system.

Releasing a Whisper or Piper model in Python frees the objects, but glibc keeps
the arenas, so resident memory stays high. On this approximately 2 GB sandbox
that accumulation has caused the OOM killer to terminate real voice test runs,
so model release is completed with an explicit ``malloc_trim``.
"""
from __future__ import annotations

import ctypes
import gc
import logging

logger = logging.getLogger("helpdesk.voice")


def release_memory() -> None:
    """Collect garbage and ask libc to return freed arena memory to the OS."""
    gc.collect()
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:  # noqa: BLE001 - platform without glibc: collection alone
        logger.debug("malloc_trim unavailable on this platform")


def resident_mb() -> float | None:
    """Current resident set size in MiB, or None where unavailable."""
    try:
        with open("/proc/self/status") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
    except Exception:  # noqa: BLE001 - metric is optional
        return None
