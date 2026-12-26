"""Per-process disk I/O byte counters."""

import ctypes
import os
import sys
from functools import lru_cache

import psutil


class _MacRusageInfoV2(ctypes.Structure):
    # Layout of struct rusage_info_v2 in macOS sys/resource.h.
    _fields_ = [
        ("uuid", ctypes.c_ubyte * 16),
        ("preceding_fields", ctypes.c_uint64 * 16),
        ("disk_bytes_read", ctypes.c_uint64),
        ("disk_bytes_written", ctypes.c_uint64),
    ]


@lru_cache(maxsize=1)
def _mac_libproc() -> ctypes.CDLL:
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    libproc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    libproc.proc_pid_rusage.restype = ctypes.c_int
    return libproc


def read_process_disk_io(process: psutil.Process) -> tuple[int, int] | None:
    if sys.platform == "darwin":
        usage = _MacRusageInfoV2()
        if _mac_libproc().proc_pid_rusage(process.pid, 2, ctypes.byref(usage)) != 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        return usage.disk_bytes_read, usage.disk_bytes_written
    if hasattr(process, "io_counters"):
        counters = process.io_counters()
        return counters.read_bytes, counters.write_bytes
    return None
