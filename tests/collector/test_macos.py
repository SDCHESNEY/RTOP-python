from __future__ import annotations

import ctypes
import os
import sys
from types import SimpleNamespace

import pytest

from rtop.collector import mach, macos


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


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin native integration")
def test_current_process_has_native_memory_and_thread_details() -> None:
    details = macos.native_process_details(os.getpid())
    memory = macos.memory_details()

    assert details is not None
    assert details.rss is not None and details.rss > 0
    assert details.vms is not None and details.vms > 0
    assert details.num_threads is not None and details.num_threads > 0
    assert memory is not None
