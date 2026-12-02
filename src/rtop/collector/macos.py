"""Typed bridge to Darwin Mach and libproc APIs."""

from __future__ import annotations

from dataclasses import dataclass

from rtop.collector import MemoryDetails, MemoryPressure, mach


@dataclass(frozen=True)
class NativeProcessDetail:
    """Native fields that may augment one portable process record."""

    rss: int | None
    vms: int | None
    num_threads: int | None
    exe: str | None


def performance_core_count() -> int | None:
    """Return the number of logical performance CPUs when reported."""
    return mach.sysctl_int("hw.perflevel0.logicalcpu")


def efficiency_core_count() -> int | None:
    """Return the number of logical efficiency CPUs when reported."""
    levels = mach.sysctl_int("hw.nperflevels")
    if levels is None or levels < 2:
        return None
    return mach.sysctl_int("hw.perflevel1.logicalcpu")


def thread_count(pid: int) -> int | None:
    """Return a process's native thread count when it can be inspected."""
    details = native_process_details(pid)
    return None if details is None else details.num_threads


def memory_details() -> MemoryDetails | None:
    """Return native memory details, preserving unavailable values as None."""
    statistics = mach.memory_statistics()
    if statistics is None:
        return None
    page_size = mach.sysctl_int("hw.pagesize")
    if page_size is None or page_size <= 0:
        return None
    pressure_value = mach.sysctl_int("kern.memorystatus_vm_pressure_level")
    pressure_levels = {
        1: MemoryPressure.NORMAL,
        2: MemoryPressure.WARNING,
        4: MemoryPressure.CRITICAL,
    }
    pressure = None if pressure_value is None else pressure_levels.get(pressure_value)
    return MemoryDetails(
        wired=statistics.wire_count * page_size,
        compressed=statistics.compressor_page_count * page_size,
        cached=statistics.inactive_count * page_size,
        pressure=pressure,
    )


def physical_memory_size() -> int | None:
    """Return physical memory size when the Darwin sysctl is available."""
    value = mach.sysctl_uint64("hw.memsize")
    return value if value is not None and value > 0 else None


def native_process_pids() -> list[int]:
    """Return native process IDs on Darwin and an empty list elsewhere."""
    return mach.native_process_pids()


def native_process_details(pid: int) -> NativeProcessDetail | None:
    """Return optional native process details without failing other PIDs."""
    values = mach.native_process_details(pid)
    if values is None:
        return None
    rss, vms, num_threads, executable = values
    return NativeProcessDetail(rss, vms, num_threads, executable)
