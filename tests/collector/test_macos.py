from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING

import psutil
import pytest

from rtop.collector import mach, macos
from rtop.collector.native import NativeCollector

if TYPE_CHECKING:
    from pathlib import Path


def test_proc_taskinfo_matches_sdk_size_and_offsets() -> None:
    assert ctypes.sizeof(mach.ProcTaskInfo) == 96
    assert mach.ProcTaskInfo.resident_size.offset == 8
    assert mach.ProcTaskInfo.threadnum.offset == 84
    assert ctypes.sizeof(mach.VMStatistics64) == 416
    assert mach.VMStatistics64.compressor_page_count.offset == 128


def test_sysctl_value_requires_exact_size(monkeypatch: object) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")

    def sysctlbyname(
        name: bytes,
        old_value: ctypes.c_void_p,
        old_size: ctypes._Pointer[ctypes.c_size_t],
        _new_value: ctypes.c_void_p,
        _new_size: int,
    ) -> int:
        assert name == b"hw.memsize\0"
        ctypes.cast(old_value, ctypes.POINTER(ctypes.c_uint64)).contents.value = 8192
        ctypes.cast(old_size, ctypes.POINTER(ctypes.c_size_t)).contents.value = 8
        return 0

    monkeypatch.setattr(
        mach,
        "_load_library",
        lambda: SimpleNamespace(sysctlbyname=sysctlbyname),
    )

    value = mach.sysctl_value("hw.memsize", ctypes.c_uint64)

    assert value is not None
    assert value.value == 8192


def test_sysctl_value_rejects_mismatched_size(monkeypatch: object) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")

    def sysctlbyname(
        _name: bytes,
        _old_value: ctypes.c_void_p,
        old_size: ctypes._Pointer[ctypes.c_size_t],
        _new_value: ctypes.c_void_p,
        _new_size: int,
    ) -> int:
        ctypes.cast(old_size, ctypes.POINTER(ctypes.c_size_t)).contents.value = 4
        return 0

    monkeypatch.setattr(
        mach,
        "_load_library",
        lambda: SimpleNamespace(sysctlbyname=sysctlbyname),
    )

    assert mach.sysctl_value("hw.memsize", ctypes.c_uint64) is None


def test_process_pid_buffer_grows_and_uses_uint32_byte_sizes(
    monkeypatch: object,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    observed_sizes: list[int] = []

    def proc_listpids(
        _process_type: int,
        _type_info: int,
        buffer: ctypes.c_void_p,
        buffer_size: int,
    ) -> int:
        observed_sizes.append(buffer_size)
        values = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_uint32))
        if len(observed_sizes) == 1:
            return buffer_size
        values[0] = 7
        values[1] = 11
        return 2 * ctypes.sizeof(ctypes.c_uint32)

    monkeypatch.setattr(
        mach,
        "_load_library",
        lambda: SimpleNamespace(proc_listpids=proc_listpids),
    )

    assert mach.native_process_pids() == [7, 11]
    assert observed_sizes == [1024 * 4, 2048 * 4]


def test_native_process_details_returns_none_when_pid_is_inaccessible(
    monkeypatch: object,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")

    def proc_pidinfo(*_args: object) -> int:
        return -1

    monkeypatch.setattr(
        mach,
        "_load_library",
        lambda: SimpleNamespace(proc_pidinfo=proc_pidinfo),
    )

    assert mach.native_process_details(999_999) is None


@pytest.mark.parametrize(
    ("count", "expected"),
    [(32, False), (33, True), (40, True), (104, True), (105, False)],
)
def test_memory_statistics_accepts_only_complete_supported_prefixes(
    monkeypatch: pytest.MonkeyPatch, count: int, expected: bool
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")

    def mach_host_self() -> int:
        return 1

    def host_statistics64(
        _host: int,
        _flavor: int,
        statistics: ctypes.c_void_p,
        result_count: ctypes._Pointer[ctypes.c_uint],
    ) -> int:
        result = ctypes.cast(statistics, ctypes.POINTER(mach.VMStatistics64))
        result.contents.compressor_page_count = 42
        ctypes.cast(result_count, ctypes.POINTER(ctypes.c_uint)).contents.value = count
        return 0

    monkeypatch.setattr(
        mach,
        "_load_library",
        lambda: SimpleNamespace(
            mach_host_self=mach_host_self, host_statistics64=host_statistics64
        ),
    )

    result = mach.memory_statistics()

    assert (result is not None) is expected
    if result is not None:
        assert result.compressor_page_count == 42


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin SDK integration")
def test_native_structure_layouts_match_installed_sdk(tmp_path: Path) -> None:
    source = """
#include <mach/vm_statistics.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/proc_info.h>
int main(void) {
    printf("%zu %zu %zu %zu %zu %zu %zu %zu\\n",
        sizeof(struct proc_taskinfo),
        offsetof(struct proc_taskinfo, pti_resident_size),
        offsetof(struct proc_taskinfo, pti_threadnum),
        sizeof(vm_statistics64_data_t),
        offsetof(vm_statistics64_data_t, inactive_count),
        offsetof(vm_statistics64_data_t, wire_count),
        offsetof(vm_statistics64_data_t, compressor_page_count),
        sizeof(((vm_statistics64_data_t *)0)->compressor_page_count));
    return 0;
}
"""
    executable = tmp_path / "abi-check"
    subprocess.run(
        ["xcrun", "clang", "-x", "c", "-o", str(executable), "-"],
        input=source,
        text=True,
        check=True,
    )
    fields = subprocess.check_output([str(executable)], text=True).split()
    task_size, resident, threads, vm_size, inactive, wired, compressed, width = map(
        int, fields
    )

    assert ctypes.sizeof(mach.ProcTaskInfo) == task_size
    assert mach.ProcTaskInfo.resident_size.offset == resident
    assert mach.ProcTaskInfo.threadnum.offset == threads
    assert ctypes.sizeof(mach.VMStatistics64) >= vm_size
    assert mach.VMStatistics64.inactive_count.offset == inactive
    assert mach.VMStatistics64.wire_count.offset == wired
    assert mach.VMStatistics64.compressor_page_count.offset == compressed
    assert ctypes.sizeof(ctypes.c_uint32) == width


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin native integration")
def test_current_process_has_native_memory_and_thread_details() -> None:
    pid = os.getpid()
    details = macos.native_process_details(pid)
    memory = macos.memory_details()
    process = psutil.Process(pid)
    independent_memory = process.memory_info()
    physical_memory = int(
        subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
    )

    assert details is not None
    assert details.rss is not None and details.rss > 0
    assert details.vms is not None and details.vms > 0
    assert abs(details.rss - independent_memory.rss) < 64 * 1024 * 1024
    assert abs(details.vms - independent_memory.vms) < 64 * 1024 * 1024
    assert details.num_threads == process.num_threads()
    assert details.exe is not None and os.path.samefile(details.exe, process.exe())
    assert pid in macos.native_process_pids()
    assert macos.physical_memory_size() == physical_memory
    assert memory is not None
    assert memory.wired is not None and memory.wired > 0
    assert memory.compressed is not None and memory.compressed >= 0
    assert memory.cached is not None and memory.cached >= 0

    snapshot = NativeCollector().refresh()
    current = next(process for process in snapshot.processes if process.pid == pid)
    assert current.rss is not None and current.rss > 0
    assert current.vms is not None and current.vms > 0
    assert current.num_threads > 0
    assert snapshot.memory.total == physical_memory
    assert snapshot.memory.wired is not None
