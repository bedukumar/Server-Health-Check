"""Report serialization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class ReportWriter:
    """Write health reports as stable, pretty JSON."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, report: dict[str, Any]) -> None:
        """Write the report to disk."""
        self.path.write_text(
            json.dumps(report, indent=2, sort_keys=False, default=str) + "\n",
            encoding="utf-8",
        )
