from __future__ import annotations

from importlib.metadata import entry_points

from rtop.collector import Snapshot


def test_package_imports() -> None:
    assert Snapshot.empty().processes == []


def test_console_script_resolves_to_importable_main() -> None:
    scripts = entry_points(group="console_scripts")
    rtop_script = next((script for script in scripts if script.name == "rtop"), None)

    assert rtop_script is not None
    assert rtop_script.value == "rtop.__main__:main"
    assert callable(rtop_script.load())
