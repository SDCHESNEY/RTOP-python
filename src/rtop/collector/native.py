"""Hybrid collector that enriches portable snapshots with Darwin data."""

from __future__ import annotations

import os
import sys
from contextlib import suppress
from dataclasses import replace

from rtop.collector import MemoryStats, ProcessInfo, Snapshot, SystemCollector, macos
from rtop.collector.psutil_impl import PsutilCollector


class NativeCollector(SystemCollector):
    """Use psutil everywhere and safely enrich snapshots on macOS."""

    def __init__(self, fallback: SystemCollector | None = None) -> None:
        self._fallback = PsutilCollector() if fallback is None else fallback

    def refresh(self) -> Snapshot:
        """Collect a portable baseline and replace only available native data."""
        snapshot = self._fallback.refresh()
        if sys.platform != "darwin":
            return snapshot

        try:
            native_pids = set(macos.native_process_pids())
        except (OSError, OverflowError):
            native_pids = set()
        processes = snapshot.processes
        if native_pids:
            processes = [process for process in processes if process.pid in native_pids]

        native_processes: list[ProcessInfo] = []
        for process in processes:
            try:
                details = macos.native_process_details(process.pid)
            except OSError:
                details = None
            if details is None:
                native_processes.append(process)
                continue
            executable = details.exe if details.exe is not None else process.exe
            native_processes.append(
                replace(
                    process,
                    exe=executable,
                    rss=details.rss if details.rss is not None else process.rss,
                    vms=details.vms if details.vms is not None else process.vms,
                    num_threads=(
                        details.num_threads
                        if details.num_threads is not None
                        else process.num_threads
                    ),
                    is_system=process.is_system or _is_system_path(executable),
                )
            )

        memory = snapshot.memory
        if any(
            value is not None
            for value in (
                memory.wired,
                memory.compressed,
                memory.cached,
                memory.pressure,
            )
        ):
            memory_details = None
        else:
            try:
                memory_details = macos.memory_details()
            except OSError:
                memory_details = None
        physical_memory = None
        with suppress(OSError):
            physical_memory = macos.physical_memory_size()
        if memory_details is not None or physical_memory is not None:
            total = memory.total if physical_memory is None else physical_memory
            memory = MemoryStats(
                total=total,
                used=memory.used,
                available=min(memory.available, total),
                percent=(memory.used / total * 100.0 if total else 0.0),
                swap_total=memory.swap_total,
                swap_used=memory.swap_used,
                wired=(
                    memory.wired
                    if memory_details is None or memory_details.wired is None
                    else memory_details.wired
                ),
                compressed=(
                    memory.compressed
                    if memory_details is None or memory_details.compressed is None
                    else memory_details.compressed
                ),
                cached=(
                    memory.cached
                    if memory_details is None or memory_details.cached is None
                    else memory_details.cached
                ),
                pressure=(
                    memory.pressure
                    if memory_details is None or memory_details.pressure is None
                    else memory_details.pressure
                ),
            )
        return replace(snapshot, memory=memory, processes=native_processes)


def _is_system_path(executable: str | None) -> bool:
    if executable is None:
        return False
    try:
        return any(
            os.path.commonpath((executable, root)) == root
            for root in ("/System", "/usr", "/sbin")
        )
    except ValueError:
        return False
