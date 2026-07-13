"""Parsing and system helper functions."""

from __future__ import annotations

import os
import pwd
import re
import socket
import time
from datetime import datetime
from pathlib import Path
from typing import Any


def read_text(path: str | Path) -> str | None:
    """Read a text file safely."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def read_first_line(path: str | Path) -> str | None:
    """Read the first line from a text file safely."""
    text = read_text(path)
    if text is None:
        return None
    return text.splitlines()[0].strip() if text.splitlines() else ""


def parse_key_value_lines(text: str, separator: str = ":") -> dict[str, str]:
    """Parse lines like 'Key: Value' into a dictionary."""
    data: dict[str, str] = {}
    for line in text.splitlines():
        if separator not in line:
            continue
        key, value = line.split(separator, 1)
        data[key.strip()] = value.strip()
    return data


def parse_int(value: str | None) -> int | None:
    """Return an int from a string, or None if parsing fails."""
    if value is None:
        return None
    try:
        return int(value.strip())
    except (TypeError, ValueError):
        return None


def parse_float(value: str | None) -> float | None:
    """Return a float from a string, or None if parsing fails."""
    if value is None:
        return None
    try:
        return float(value.strip())
    except (TypeError, ValueError):
        return None


def bytes_from_kib(value: int | None) -> int | None:
    """Convert KiB to bytes."""
    return value * 1024 if value is not None else None


def percent(numerator: float | int | None, denominator: float | int | None) -> float | None:
    """Calculate a rounded percentage."""
    if numerator is None or denominator in (None, 0):
        return None
    return round((float(numerator) / float(denominator)) * 100.0, 2)


def safe_hostname() -> str:
    """Return the hostname without raising."""
    try:
        return socket.gethostname()
    except OSError:
        return "unknown"


def current_user() -> str:
    """Return the current user without raising."""
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:  # noqa: BLE001
        return str(os.getuid())


def boot_time_from_proc() -> str | None:
    """Read boot time from /proc/stat as an ISO timestamp."""
    text = read_text("/proc/stat")
    if not text:
        return None
    for line in text.splitlines():
        if line.startswith("btime "):
            seconds = parse_int(line.split()[1])
            if seconds is not None:
                return datetime.fromtimestamp(seconds).isoformat(timespec="seconds")
    return None


def uptime_from_proc() -> dict[str, Any]:
    """Return uptime seconds and a human-friendly duration from /proc/uptime."""
    text = read_text("/proc/uptime")
    seconds = parse_float(text.split()[0]) if text else None
    return {
        "seconds": seconds,
        "human": human_duration(seconds) if seconds is not None else None,
    }


def human_duration(seconds: float | int | None) -> str | None:
    """Format seconds as a compact duration."""
    if seconds is None:
        return None
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{days}d {hours}h {minutes}m {secs}s"


def parse_meminfo() -> dict[str, int]:
    """Parse /proc/meminfo into byte values."""
    text = read_text("/proc/meminfo") or ""
    data: dict[str, int] = {}
    for line in text.splitlines():
        match = re.match(r"^([^:]+):\s+(\d+)\s+kB", line)
        if match:
            data[match.group(1)] = int(match.group(2)) * 1024
    return data


def list_dir(path: str | Path) -> list[Path]:
    """Return directory entries safely."""
    try:
        return list(Path(path).iterdir())
    except OSError:
        return []


def read_proc_net_dev() -> dict[str, dict[str, int]]:
    """Parse /proc/net/dev interface counters."""
    text = read_text("/proc/net/dev") or ""
    interfaces: dict[str, dict[str, int]] = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, values = line.split(":", 1)
        parts = values.split()
        if len(parts) < 16:
            continue
        interfaces[name.strip()] = {
            "rx_bytes": int(parts[0]),
            "rx_packets": int(parts[1]),
            "rx_errors": int(parts[2]),
            "rx_dropped": int(parts[3]),
            "tx_bytes": int(parts[8]),
            "tx_packets": int(parts[9]),
            "tx_errors": int(parts[10]),
            "tx_dropped": int(parts[11]),
        }
    return interfaces


def first_number(text: str | None) -> float | None:
    """Extract the first numeric value from text."""
    if not text:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None
