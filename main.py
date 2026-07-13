#!/usr/bin/env python3
"""Command line entry point for the Linux health check utility."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from collector import HealthCollector
from logger import CommandLogger
from report import ReportWriter


def build_parser() -> argparse.ArgumentParser:
    """Create the command line parser."""
    parser = argparse.ArgumentParser(
        description="Collect Linux system health data and write JSON/log reports."
    )
    parser.add_argument(
        "--output-dir",
        default="output",
        help="Directory for health_report.json and healthcheck.log (default: output).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=8.0,
        help="Default timeout in seconds for external commands (default: 8).",
    )
    parser.add_argument(
        "--internet-host",
        default="8.8.8.8",
        help="Host used for optional internet ping test (default: 8.8.8.8).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the health check and return a process exit code."""
    args = build_parser().parse_args(argv)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    command_logger = CommandLogger(output_dir / "healthcheck.log")
    collector = HealthCollector(
        command_logger=command_logger,
        default_timeout=args.timeout,
        internet_host=args.internet_host,
    )

    report = collector.collect_simple()

    writer = ReportWriter(output_dir / "health_report.json")
    writer.write(report)

    print(f"Health report written to {output_dir / 'health_report.json'}")
    print(f"Command log written to {output_dir / 'healthcheck.log'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
