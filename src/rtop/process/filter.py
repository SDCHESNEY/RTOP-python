"""Case-insensitive process matching."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rtop.collector import ProcessInfo


def matches(process: ProcessInfo, query: str) -> bool:
    """Return whether a process matches a plain-text or fielded query."""
    normalized = query.strip().casefold()
    if not normalized:
        return True

    field, separator, value = normalized.partition(":")
    value = value.strip()
    if separator and field == "pid":
        return value.isdecimal() and process.pid == int(value)
    if separator and field == "user":
        return (
            bool(value)
            and process.username is not None
            and value in process.username.casefold()
        )
    if separator and field == "path":
        return (
            bool(value) and process.exe is not None and value in process.exe.casefold()
        )

    command = " ".join(process.cmd).casefold()
    return normalized in process.name.casefold() or normalized in command
