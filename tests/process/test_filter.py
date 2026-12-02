from __future__ import annotations

from rtop.collector import ProcessInfo
from rtop.process.filter import matches


def _process() -> ProcessInfo:
    return ProcessInfo(
        pid=4242,
        ppid=1,
        name="WebWorker",
        cmd=["python", "/opt/Example/worker.py", "--quiet"],
        exe="/opt/Example/python",
        username="Alice",
        uid=1000,
        cpu_percent=12.5,
        rss=1024,
        vms=2048,
        status="running",
        create_time=100.0,
        num_threads=2,
        is_system=False,
    )


def test_matches_plain_text_and_fielded_queries_case_insensitively() -> None:
    process = _process()

    assert matches(process, "  ")
    assert matches(process, "WEBWORKER")
    assert matches(process, "quiet")
    assert matches(process, "pid:4242")
    assert matches(process, "user:ALI")
    assert matches(process, "path:EXAMPLE")


def test_fielded_queries_do_not_match_unrelated_fields() -> None:
    process = _process()

    assert not matches(process, "pid:424")
    assert not matches(process, "user:python")
    assert not matches(process, "path:worker.py")
    assert not matches(process, "pid:not-a-number")
    assert not matches(process, "unknown:worker")
