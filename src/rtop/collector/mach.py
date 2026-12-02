"""Darwin Mach and libproc bindings, isolated from collector logic."""

from __future__ import annotations

import ctypes
import sys
from functools import lru_cache
from typing import Any

MAX_PIDS = 65_536
PROC_ALL_PIDS = 1
PROC_PIDTASKINFO = 4
PROC_PIDPATHINFO_MAXSIZE = 4096
HOST_VM_INFO64 = 4


class ProcTaskInfo(ctypes.Structure):
    """Layout of Darwin's proc_taskinfo structure from sys/proc_info.h."""

    _fields_ = [
        ("virtual_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("total_user", ctypes.c_uint64),
        ("total_system", ctypes.c_uint64),
        ("threads_user", ctypes.c_uint64),
        ("threads_system", ctypes.c_uint64),
        ("policy", ctypes.c_int32),
        ("faults", ctypes.c_int32),
        ("pageins", ctypes.c_int32),
        ("cow_faults", ctypes.c_int32),
        ("messages_sent", ctypes.c_int32),
        ("messages_received", ctypes.c_int32),
        ("syscalls_mach", ctypes.c_int32),
        ("syscalls_unix", ctypes.c_int32),
        ("csw", ctypes.c_int32),
        ("threadnum", ctypes.c_int32),
        ("numrunning", ctypes.c_int32),
        ("priority", ctypes.c_int32),
    ]


class VMStatistics64(ctypes.Structure):
    """Layout of Darwin's vm_statistics64 structure from mach/vm_statistics.h."""

    _fields_ = [
        ("free_count", ctypes.c_uint32),
        ("active_count", ctypes.c_uint32),
        ("inactive_count", ctypes.c_uint32),
        ("wire_count", ctypes.c_uint32),
        ("zero_fill_count", ctypes.c_uint64),
        ("reactivations", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64),
        ("pageouts", ctypes.c_uint64),
        ("faults", ctypes.c_uint64),
        ("cow_faults", ctypes.c_uint64),
        ("lookups", ctypes.c_uint64),
        ("hits", ctypes.c_uint64),
        ("purges", ctypes.c_uint64),
        ("purgeable_count", ctypes.c_uint32),
        ("speculative_count", ctypes.c_uint32),
        ("decompressions", ctypes.c_uint64),
        ("compressions", ctypes.c_uint64),
        ("swapins", ctypes.c_uint64),
        ("swapouts", ctypes.c_uint64),
        ("compressor_page_count", ctypes.c_uint32),
        ("throttled_count", ctypes.c_uint32),
        ("external_page_count", ctypes.c_uint32),
        ("internal_page_count", ctypes.c_uint32),
        ("total_uncompressed_pages_in_compressor", ctypes.c_uint64),
        ("swapped_count", ctypes.c_uint64),
        ("total_tag_storage_pages", ctypes.c_uint64),
        ("nontag_pageable_tag_storage_pages", ctypes.c_uint64),
        ("nontag_wired_tag_storage_pages", ctypes.c_uint64),
        ("free_tag_storage_pages", ctypes.c_uint64),
        ("tag_storing_tag_storage_pages", ctypes.c_uint64),
        ("total_tagged_pages", ctypes.c_uint64),
        ("resident_tagged_pages", ctypes.c_uint64),
        ("compressed_tagged_pages", ctypes.c_uint64),
        ("tagged_compressions", ctypes.c_uint64),
        ("tagged_decompressions", ctypes.c_uint64),
        ("compressed_tag_storage_bytes", ctypes.c_uint64),
        ("speculative_pages_created", ctypes.c_uint64),
        ("speculative_pages_activated", ctypes.c_uint64),
        ("swap_count", ctypes.c_uint64),
        ("empty_tag_storing_tag_storage_pages", ctypes.c_uint64),
        ("executable_count", ctypes.c_uint64),
        ("shared_region_count", ctypes.c_uint64),
        ("boot_stolen_count", ctypes.c_uint64),
        ("secluded_count", ctypes.c_uint64),
        ("active_internal_count", ctypes.c_uint64),
        ("inactive_internal_count", ctypes.c_uint64),
        ("active_external_count", ctypes.c_uint64),
        ("inactive_external_count", ctypes.c_uint64),
        ("purgeable_pageable_count", ctypes.c_uint64),
        ("purgeable_wired_count", ctypes.c_uint64),
        ("background_internal_count", ctypes.c_uint64),
        ("background_external_count", ctypes.c_uint64),
        ("donated_count", ctypes.c_uint64),
        ("realtime_count", ctypes.c_uint64),
        ("max_mem_count", ctypes.c_uint64),
        ("phantom_ghosts_found", ctypes.c_uint64),
        ("phantom_ghosts_added", ctypes.c_uint64),
    ]


@lru_cache(maxsize=1)
def _load_library() -> ctypes.CDLL:
    return ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)


def sysctl_value[T: ctypes._SimpleCData[Any]](name: str, ctype: type[T]) -> T | None:
    """Read a fixed-size typed sysctl value, requiring an exact result size."""
    if sys.platform != "darwin":
        return None
    library = _load_library()
    sysctlbyname = library.sysctlbyname
    sysctlbyname.restype = ctypes.c_int
    sysctlbyname.argtypes = [
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    value = ctype()
    expected_size = ctypes.sizeof(ctype)
    actual_size = ctypes.c_size_t(expected_size)
    name_bytes = name.encode("ascii") + b"\0"
    result = sysctlbyname(
        name_bytes,
        ctypes.c_void_p(ctypes.addressof(value)),
        ctypes.byref(actual_size),
        None,
        0,
    )
    if result != 0 or actual_size.value != expected_size:
        return None
    return value


def sysctl_int(name: str) -> int | None:
    """Read an integer sysctl value."""
    value = sysctl_value(name, ctypes.c_int)
    return None if value is None else int(value.value)


def sysctl_uint64(name: str) -> int | None:
    """Read an unsigned 64-bit sysctl value."""
    value = sysctl_value(name, ctypes.c_uint64)
    return None if value is None else int(value.value)


def native_process_pids() -> list[int]:
    """Enumerate Darwin PIDs, bounding buffer growth at 65,536 entries."""
    if sys.platform != "darwin":
        return []
    library = _load_library()
    proc_listpids = library.proc_listpids
    proc_listpids.restype = ctypes.c_int
    proc_listpids.argtypes = [
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_int,
    ]

    capacity = min(1024, MAX_PIDS)
    while True:
        buffer = (ctypes.c_uint32 * capacity)()
        buffer_size = ctypes.sizeof(buffer)
        count_bytes = proc_listpids(
            PROC_ALL_PIDS,
            0,
            ctypes.cast(buffer, ctypes.c_void_p),
            buffer_size,
        )
        if count_bytes < 0:
            raise OSError("proc_listpids failed")
        if count_bytes < buffer_size:
            count = min(count_bytes // ctypes.sizeof(ctypes.c_uint32), capacity)
            return sorted(
                {int(buffer[index]) for index in range(count) if buffer[index]}
            )
        if capacity == MAX_PIDS:
            raise OverflowError("proc_listpids exceeded the 65,536 PID buffer limit")
        capacity = min(capacity * 2, MAX_PIDS)


def native_process_details(
    pid: int,
) -> tuple[int | None, int | None, int | None, str | None] | None:
    """Read native memory, thread, and executable details for one PID."""
    if sys.platform != "darwin":
        return None
    library = _load_library()
    proc_pidinfo = library.proc_pidinfo
    proc_pidinfo.restype = ctypes.c_int
    proc_pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    task_info = ProcTaskInfo()
    expected_size = ctypes.sizeof(task_info)
    result_size = proc_pidinfo(
        pid,
        PROC_PIDTASKINFO,
        0,
        ctypes.byref(task_info),
        expected_size,
    )
    if result_size != expected_size:
        return None

    proc_pidpath = library.proc_pidpath
    proc_pidpath.restype = ctypes.c_int
    proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    path_buffer = ctypes.create_string_buffer(PROC_PIDPATHINFO_MAXSIZE)
    path_length = proc_pidpath(
        pid,
        ctypes.cast(path_buffer, ctypes.c_void_p),
        ctypes.sizeof(path_buffer),
    )
    executable = (
        path_buffer.value.decode("utf-8", errors="replace") if path_length > 0 else None
    )
    return (
        int(task_info.resident_size),
        int(task_info.virtual_size),
        int(task_info.threadnum),
        executable,
    )


def memory_statistics() -> VMStatistics64 | None:
    """Read a correctly sized, zero-initialized Darwin VM statistics structure."""
    if sys.platform != "darwin":
        return None
    library = _load_library()
    mach_host_self = library.mach_host_self
    mach_host_self.restype = ctypes.c_uint
    mach_host_self.argtypes = []
    host_statistics64 = library.host_statistics64
    host_statistics64.restype = ctypes.c_int
    host_statistics64.argtypes = [
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint),
    ]

    statistics = VMStatistics64()
    expected_count = ctypes.sizeof(statistics) // ctypes.sizeof(ctypes.c_int)
    count = ctypes.c_uint(expected_count)
    result = host_statistics64(
        mach_host_self(),
        HOST_VM_INFO64,
        ctypes.byref(statistics),
        ctypes.byref(count),
    )
    # Older kernels may return a shorter version; only the prefix is consumed.
    required_bytes = VMStatistics64.compressor_page_count.offset + ctypes.sizeof(
        ctypes.c_uint32
    )
    required_count = required_bytes // ctypes.sizeof(ctypes.c_int)
    if result != 0 or not required_count <= count.value <= expected_count:
        return None
    return statistics
