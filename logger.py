"""Logging support for command execution."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import Lock


class CommandLogger:
    """Append human-readable command execution records to a log file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self.path.write_text("", encoding="utf-8")

    def log(
        self,
        *,
        module: str,
        command: str,
        exit_code: int | None,
        duration: float,
        stdout: str,
        stderr: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Write one command execution record."""
        stamp = (timestamp or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
        exit_text = "N/A" if exit_code is None else str(exit_code)
        entry = (
            "=================================================\n"
            f"Timestamp : {stamp}\n\n"
            f"Module : {module}\n\n"
            "Command :\n"
            f"{command}\n\n"
            f"Exit Code : {exit_text}\n\n"
            f"Duration : {duration:.2f} sec\n\n"
            "STDOUT\n"
            "----------------------------------------\n"
            f"{stdout.rstrip()}\n\n"
            "STDERR\n"
            "----------------------------------------\n"
            f"{stderr.rstrip()}\n\n"
            "=================================================\n\n"
        )
        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(entry)

    def log_exception(self, *, module: str, action: str, error: BaseException) -> None:
        """Log an internal failure using the same report-friendly format."""
        self.log(
            module=module,
            command=action,
            exit_code=None,
            duration=0.0,
            stdout="",
            stderr=f"{type(error).__name__}: {error}",
        )
