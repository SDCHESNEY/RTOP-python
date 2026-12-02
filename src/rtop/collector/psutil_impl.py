"""Portable system collection using psutil."""

from __future__ import annotations

import os
import pwd
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import psutil  # type: ignore[import-untyped]

from rtop.collector import (
    CoreKind,
    CoreUsage,
    DiskInfo,
    MemoryStats,
    ProcessInfo,
    Snapshot,
    SystemCollector,
)

MAX_DISKS = 32
SYSTEM_PATHS = ("/System", "/usr", "/sbin")


class PsutilCollector(SystemCollector):
    """Collect portable CPU, memory, process, and disk information."""

    def __init__(self) -> None:
        self._process_cache: dict[int, psutil.Process] = {}
        self._users = {user.pw_uid: user.pw_name for user in pwd.getpwall()}
        self._has_cpu_sample = False
        self._boot_time = psutil.boot_time()

    def refresh(self) -> Snapshot:
        """Return one portable system snapshot."""
        raw_per_core = psutil.cpu_percent(percpu=True)
        first_sample = not self._has_cpu_sample
        self._has_cpu_sample = True
        core_kinds = self._core_kinds(len(raw_per_core))
        per_core = [
            CoreUsage(
                index=index,
                kind=core_kinds[index],
                usage=None if first_sample else usage,
            )
            for index, usage in enumerate(raw_per_core)
        ]
        cpu_percent = (
            0.0
            if first_sample or not raw_per_core
            else sum(raw_per_core) / len(raw_per_core)
        )

        virtual_memory = psutil.virtual_memory()
        swap_memory = psutil.swap_memory()
        memory = MemoryStats(
            total=virtual_memory.total,
            used=virtual_memory.used,
            available=virtual_memory.available,
            percent=virtual_memory.percent,
            swap_total=swap_memory.total,
            swap_used=swap_memory.used,
        )
        if hasattr(os, "uname") and os.uname().sysname == "Darwin":
            from rtop.collector import macos

            try:
                details = macos.memory_details()
            except OSError:
                details = None
            if details is not None:
                memory = replace(
                    memory,
                    wired=details.wired,
                    compressed=details.compressed,
                    cached=details.cached,
                    pressure=details.pressure,
                )
        processes = self._collect_processes()
        disks = self._collect_disks()
        load = self._load_average()

        return Snapshot(
            collected_at=datetime.now(UTC),
            cpu_percent=cpu_percent,
            per_core=per_core,
            memory=memory,
            load=load,
            uptime=max(0.0, time.time() - self._boot_time),
            thread_count=sum(process.num_threads for process in processes),
            processes=processes,
            disks=disks,
        )

    def _collect_processes(self) -> list[ProcessInfo]:
        pids = sorted(set(psutil.pids()))
        active_pids = set(pids)
        self._process_cache = {
            pid: process
            for pid, process in self._process_cache.items()
            if pid in active_pids
        }

        records: list[ProcessInfo] = []
        for pid in pids:
            process = self._process_cache.get(pid)
            if process is not None:
                try:
                    if not process.is_running():
                        process = None
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    psutil.ZombieProcess,
                ):
                    self._process_cache.pop(pid, None)
                    continue
            if process is None:
                try:
                    process = psutil.Process(pid)
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    psutil.ZombieProcess,
                ):
                    continue
                self._process_cache[pid] = process
            try:
                with process.oneshot():
                    records.append(self._process_record(process))
            except (
                psutil.NoSuchProcess,
                psutil.AccessDenied,
                psutil.ZombieProcess,
            ):
                self._process_cache.pop(pid, None)
        return records

    def _process_record(self, process: psutil.Process) -> ProcessInfo:
        pid = process.pid
        ppid = process.ppid()
        name = process.name()
        command = process.cmdline()
        executable = process.exe() or None
        uid = process.uids().real
        username = self._users.get(uid)
        try:
            cpu_percent = process.cpu_percent()
        except psutil.AccessDenied:
            cpu_percent = None
        try:
            memory = process.memory_info()
            rss: int | None = memory.rss
            vms: int | None = memory.vms
        except psutil.AccessDenied:
            rss = None
            vms = None

        status = process.status()
        if status == psutil.STATUS_ZOMBIE:
            raise psutil.ZombieProcess(pid)
        create_time = process.create_time()
        num_threads = process.num_threads()
        return ProcessInfo(
            pid=pid,
            ppid=ppid,
            name=name,
            cmd=command,
            exe=executable,
            username=username,
            uid=uid,
            cpu_percent=cpu_percent,
            rss=rss,
            vms=vms,
            status=status,
            create_time=create_time,
            num_threads=num_threads,
            is_system=uid == 0 or self._is_system_path(executable),
        )

    def _collect_disks(self) -> list[DiskInfo]:
        disks: list[DiskInfo] = []
        for partition in sorted(
            psutil.disk_partitions(all=False),
            key=lambda item: (item.mountpoint, item.device),
        ):
            try:
                usage = psutil.disk_usage(partition.mountpoint)
            except (OSError, psutil.Error):
                continue
            disks.append(
                DiskInfo(
                    device=partition.device,
                    mountpoint=partition.mountpoint,
                    free=usage.free,
                    total=usage.total,
                )
            )
            if len(disks) == MAX_DISKS:
                break
        return disks

    @staticmethod
    def _load_average() -> tuple[float, float, float]:
        try:
            return os.getloadavg()
        except (AttributeError, OSError):
            return (0.0, 0.0, 0.0)

    @staticmethod
    def _core_kinds(count: int) -> list[CoreKind]:
        if not hasattr(os, "uname") or os.uname().sysname != "Darwin":
            return [CoreKind.UNKNOWN] * count
        from rtop.collector import macos

        try:
            performance = macos.performance_core_count()
            efficiency = macos.efficiency_core_count()
        except OSError:
            return [CoreKind.UNKNOWN] * count
        if performance is None or efficiency is None:
            return [CoreKind.UNKNOWN] * count
        return [
            CoreKind.PERFORMANCE
            if index < performance
            else (
                CoreKind.EFFICIENCY
                if index < performance + efficiency
                else CoreKind.UNKNOWN
            )
            for index in range(count)
        ]

    @staticmethod
    def _is_system_path(executable: str | None) -> bool:
        if executable is None:
            return False
        path = Path(executable)
        try:
            return any(
                os.path.commonpath((str(path), root)) == root for root in SYSTEM_PATHS
            )
        except ValueError:
            return False
