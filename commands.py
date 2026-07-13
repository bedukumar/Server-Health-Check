"""External command execution primitives."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime

from logger import CommandLogger


@dataclass(frozen=True)
class CommandResult:
    """Result of one attempted command execution."""

    command: list[str]
    module: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration: float
    available: bool
    timed_out: bool = False

    @property
    def command_text(self) -> str:
        """Return a shell-like display string for the command."""
        return " ".join(shlex.quote(part) for part in self.command)

    @property
    def ok(self) -> bool:
        """Whether the command was available and exited successfully."""
        return self.available and self.exit_code == 0 and not self.timed_out


class CommandRunner:
    """Run commands safely and log every attempt."""

    def __init__(self, command_logger: CommandLogger, default_timeout: float = 8.0) -> None:
        self.command_logger = command_logger
        self.default_timeout = default_timeout

    def run(
        self,
        module: str,
        command: list[str],
        *,
        timeout: float | None = None,
    ) -> CommandResult:
        """Execute a command with timeout and no exception leakage."""
        started_at = datetime.now()
        start = time.monotonic()
        command_text = " ".join(shlex.quote(part) for part in command)

        if not command:
            result = CommandResult(command, module, None, "", "Empty command", 0.0, False)
            self._log(result, started_at)
            return result

        executable = command[0]
        if shutil.which(executable) is None:
            duration = time.monotonic() - start
            result = CommandResult(
                command=command,
                module=module,
                exit_code=None,
                stdout="",
                stderr=f"Command unavailable: {executable}",
                duration=duration,
                available=False,
            )
            self._log(result, started_at)
            return result

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout if timeout is not None else self.default_timeout,
                check=False,
            )
            duration = time.monotonic() - start
            result = CommandResult(
                command=command,
                module=module,
                exit_code=completed.returncode,
                stdout=completed.stdout,
                stderr=completed.stderr,
                duration=duration,
                available=True,
            )
        except subprocess.TimeoutExpired as error:
            duration = time.monotonic() - start
            stdout = _to_text(error.stdout)
            stderr = _to_text(error.stderr)
            if stderr:
                stderr = f"{stderr.rstrip()}\nCommand timed out"
            else:
                stderr = "Command timed out"
            result = CommandResult(
                command=command,
                module=module,
                exit_code=None,
                stdout=stdout,
                stderr=stderr,
                duration=duration,
                available=True,
                timed_out=True,
            )
        except Exception as error:  # noqa: BLE001 - this utility must keep collecting.
            duration = time.monotonic() - start
            result = CommandResult(
                command=command,
                module=module,
                exit_code=None,
                stdout="",
                stderr=f"{type(error).__name__}: {error}",
                duration=duration,
                available=True,
            )

        self._log(result, started_at)
        return result

    def _log(self, result: CommandResult, started_at: datetime) -> None:
        self.command_logger.log(
            module=result.module,
            command=result.command_text,
            exit_code=result.exit_code,
            duration=result.duration,
            stdout=result.stdout,
            stderr=result.stderr,
            timestamp=started_at,
        )


def _to_text(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
