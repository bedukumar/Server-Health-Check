#!/usr/bin/env python3
"""Serve a small HTML dashboard from health and Splunk JSON reports."""

from __future__ import annotations

import argparse
import html
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


DEFAULT_HEALTH_REPORT = Path("output/health_report.json")
DEFAULT_SPLUNK_REPORT = Path("output/splunk_report.json")


def build_parser() -> argparse.ArgumentParser:
    """Create the command line parser."""
    parser = argparse.ArgumentParser(
        description="Serve a dashboard from health_report.json and splunk_report.json."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port.")
    parser.add_argument(
        "--health-report",
        default=str(DEFAULT_HEALTH_REPORT),
        help="Path to health_report.json.",
    )
    parser.add_argument(
        "--splunk-report",
        default=str(DEFAULT_SPLUNK_REPORT),
        help="Path to splunk_report.json.",
    )
    return parser


def main() -> int:
    """Start the dashboard server."""
    args = build_parser().parse_args()
    health_path = Path(args.health_report)
    splunk_path = Path(args.splunk_report)

    class DashboardHandler(BaseHTTPRequestHandler):
        """HTTP handler bound to the configured report paths."""

        def do_GET(self) -> None:  # noqa: N802 - http.server API name.
            route = urlparse(self.path).path
            if route == "/":
                self._send_html(render_dashboard(health_path, splunk_path))
                return
            if route == "/data":
                payload = {
                    "health_report": load_json(health_path),
                    "splunk_report": load_json(splunk_path),
                }
                self._send_json(payload)
                return
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

        def log_message(self, format: str, *args: Any) -> None:
            """Keep the console quieter than the default handler."""
            print(f"{self.address_string()} - {format % args}")

        def _send_html(self, body: str) -> None:
            encoded = body.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _send_json(self, payload: Any) -> None:
            encoded = json.dumps(payload, indent=2, default=str).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"Dashboard running at http://{args.host}:{args.port}/")
    print(f"Reading health report from {health_path}")
    print(f"Reading Splunk report from {splunk_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard.")
    finally:
        server.server_close()
    return 0


def load_json(path: Path) -> dict[str, Any]:
    """Load a JSON object, returning an error object if it cannot be read."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
        return {"error": f"{path} does not contain a JSON object."}
    except Exception as error:  # noqa: BLE001 - dashboard should still render.
        return {"error": f"{type(error).__name__}: {error}"}


def render_dashboard(health_path: Path, splunk_path: Path) -> str:
    """Render the full dashboard HTML."""
    health = load_json(health_path)
    splunk = load_json(splunk_path)
    summary = health.get("summary", {})
    splunk_summary = summarize_splunk(splunk)
    title_status = summary.get("overall_status", "Unknown")

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Health Dashboard</title>
  <style>
    :root {{
      --bg: #f6f7f9;
      --panel: #ffffff;
      --text: #17202a;
      --muted: #627082;
      --line: #d8dee6;
      --healthy: #13795b;
      --warning: #9a6700;
      --critical: #c62828;
      --unknown: #596579;
      --accent: #2457c5;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }}
    header {{
      background: #111827;
      color: #fff;
      padding: 22px 28px;
    }}
    main {{
      max-width: 1380px;
      margin: 0 auto;
      padding: 24px;
    }}
    h1, h2, h3 {{ margin: 0; }}
    h1 {{ font-size: 26px; font-weight: 700; }}
    h2 {{ font-size: 18px; margin-bottom: 14px; }}
    h3 {{ font-size: 15px; margin-bottom: 10px; }}
    .subhead {{ margin-top: 6px; color: #cbd5e1; }}
    .grid {{ display: grid; gap: 16px; }}
    .cards {{ grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); }}
    .two {{ grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 16px;
      overflow: hidden;
    }}
    .metric {{
      min-height: 116px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .metric-label {{ color: var(--muted); font-size: 13px; }}
    .metric-value {{ font-size: 26px; font-weight: 750; margin-top: 8px; }}
    .metric-note {{ color: var(--muted); font-size: 13px; margin-top: 8px; }}
    .status {{
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      padding: 3px 9px;
      font-size: 12px;
      font-weight: 700;
      border: 1px solid currentColor;
      width: fit-content;
    }}
    .Healthy {{ color: var(--healthy); background: #e8f5ef; }}
    .Warning {{ color: var(--warning); background: #fff4d6; }}
    .Critical {{ color: var(--critical); background: #fde8e8; }}
    .Unknown {{ color: var(--unknown); background: #eef1f5; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    th, td {{
      text-align: left;
      padding: 9px 8px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-weight: 700;
      background: #fafbfc;
    }}
    .bar {{
      height: 8px;
      border-radius: 999px;
      background: #e7ebf0;
      overflow: hidden;
      min-width: 90px;
    }}
    .bar > span {{
      display: block;
      height: 100%;
      background: var(--accent);
    }}
    .bar > span.warn {{ background: var(--warning); }}
    .bar > span.crit {{ background: var(--critical); }}
    .list {{
      margin: 0;
      padding-left: 18px;
    }}
    .list li {{ margin: 6px 0; }}
    .section {{ margin-top: 18px; }}
    .mono {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      overflow-wrap: anywhere;
    }}
    .ok-dot, .bad-dot {{
      display: inline-block;
      width: 8px;
      height: 8px;
      border-radius: 50%;
      margin-right: 6px;
    }}
    .ok-dot {{ background: var(--healthy); }}
    .bad-dot {{ background: var(--critical); }}
    footer {{
      color: var(--muted);
      font-size: 12px;
      padding: 16px 24px 28px;
      max-width: 1380px;
      margin: 0 auto;
    }}
    @media (max-width: 700px) {{
      main {{ padding: 14px; }}
      header {{ padding: 18px; }}
      .two {{ grid-template-columns: 1fr; }}
      table {{ font-size: 12px; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>{escape(health.get("hostname", "Health Dashboard"))}</h1>
    <div class="subhead">
      {escape(health.get("report_time", "No report time"))}
      · Schema {escape(health.get("schema_version", "unknown"))}
      · <span class="status {status_class(title_status)}">{escape(title_status)}</span>
    </div>
  </header>
  <main class="grid">
    {render_top_cards(health, splunk_summary)}
    {render_attention(summary)}
    <section class="grid two">
      {render_disk_panel(health.get("disk_health", {}))}
      {render_network_panel(health.get("network_health", {}))}
    </section>
    <section class="grid two">
      {render_services_panel(health.get("services_health", {}))}
      {render_splunk_panel(splunk_summary)}
    </section>
    <section class="grid two">
      {render_process_panel("Top CPU Processes", health.get("heavy_processes", {}).get("top_cpu_processes", []))}
      {render_process_panel("Top RAM Processes", health.get("heavy_processes", {}).get("top_ram_processes", []))}
    </section>
    <section class="panel">
      <h2>Command Status</h2>
      {render_command_table(health.get("commands_run", {}), health.get("commands_that_could_not_run", []))}
    </section>
  </main>
  <footer>
    Data source: {escape(str(health_path))} and {escape(str(splunk_path))}. Raw merged JSON is available at /data.
  </footer>
</body>
</html>"""


def render_top_cards(health: dict[str, Any], splunk_summary: dict[str, Any]) -> str:
    """Render the high-level metric cards."""
    summary = health.get("summary", {})
    cpu = health.get("cpu_health", {})
    ram = health.get("ram_health", {})
    disk = health.get("disk_health", {})
    network = health.get("network_health", {})
    return f"""<section class="grid cards">
      {metric_card("Overall", summary.get("overall_status"), summary.get("plain_english"), summary.get("overall_status"))}
      {metric_card("CPU", percent_text(cpu.get("current_usage_percent")), cpu.get("message"), cpu.get("status"))}
      {metric_card("RAM", percent_text(ram.get("current_usage_percent")), f"{ram.get('used', 'n/a')} used of {ram.get('total', 'n/a')}", ram.get("status"))}
      {metric_card("Disk Red List", str(len(disk.get("red_list_mount_points_over_60_percent", []))), "Mounts above 60% usage", disk.get("status"))}
      {metric_card("Network", network.get("status"), network.get("message"), network.get("status"))}
      {metric_card("Splunk", splunk_summary.get("status"), splunk_summary.get("message"), splunk_summary.get("status"))}
    </section>"""


def metric_card(label: str, value: Any, note: Any, status: Any) -> str:
    """Render one metric card."""
    status_text = str(status or "Unknown")
    return f"""<article class="panel metric">
      <div>
        <div class="metric-label">{escape(label)}</div>
        <div class="metric-value">{escape(value)}</div>
      </div>
      <div>
        <span class="status {status_class(status_text)}">{escape(status_text)}</span>
        <div class="metric-note">{escape(note)}</div>
      </div>
    </article>"""


def render_attention(summary: dict[str, Any]) -> str:
    """Render the attention list."""
    items = summary.get("needs_attention") or []
    if not items:
        body = "<p class=\"metric-note\">No current attention items.</p>"
    else:
        body = "<ul class=\"list\">" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"
    return f"""<section class="panel">
      <h2>Needs Attention</h2>
      {body}
    </section>"""


def render_disk_panel(disk: dict[str, Any]) -> str:
    """Render disk usage and red-list mounts."""
    red = disk.get("red_list_mount_points_over_60_percent") or []
    mounts = disk.get("mount_points") or []
    red_body = (
        render_mount_table(red)
        if red
        else "<p class=\"metric-note\">No mount points above 60%.</p>"
    )
    return f"""<section class="panel">
      <h2>Disk Health <span class="status {status_class(disk.get("status"))}">{escape(disk.get("status", "Unknown"))}</span></h2>
      <h3>Red List</h3>
      {red_body}
      <div class="section">
        <h3>All Mount Points</h3>
        {render_mount_table(mounts)}
      </div>
    </section>"""


def render_mount_table(mounts: list[dict[str, Any]]) -> str:
    """Render mount point rows."""
    rows = []
    for mount in mounts:
        usage = mount.get("usage_percent")
        rows.append(
            "<tr>"
            f"<td class=\"mono\">{escape(mount.get('mounted_on') or mount.get('mount_point'))}</td>"
            f"<td>{escape(mount.get('filesystem'))}</td>"
            f"<td>{escape(mount.get('max_allocated_size'))}</td>"
            f"<td>{escape(mount.get('current_used'))}</td>"
            f"<td>{escape(mount.get('available'))}</td>"
            f"<td>{render_usage_bar(usage)}</td>"
            "</tr>"
        )
    return table(["Mounted On", "Filesystem", "Size", "Used", "Available", "Usage"], rows)


def render_network_panel(network: dict[str, Any]) -> str:
    """Render network health, state counts, and listening ports."""
    listening = network.get("listening_ports") or []
    return f"""<section class="panel">
      <h2>Network Health <span class="status {status_class(network.get("status"))}">{escape(network.get("status", "Unknown"))}</span></h2>
      <div class="grid cards">
        {small_fact("DNS", bool_text(network.get("dns_resolution")))}
        {small_fact("Internet", bool_text(network.get("internet_ping")))}
        {small_fact("Latency", f"{network.get('internet_latency_ms')} ms" if network.get("internet_latency_ms") is not None else "n/a")}
        {small_fact("Gateway", network.get("default_gateway") or "n/a")}
      </div>
      <div class="section grid two">
        <div>
          <h3>TCP States</h3>
          {render_count_table(network.get("tcp_state_counts") or {})}
        </div>
        <div>
          <h3>UDP States</h3>
          {render_count_table(network.get("udp_state_counts") or {})}
        </div>
      </div>
      <div class="section">
        <h3>Listening Ports</h3>
        {render_listening_table(listening)}
      </div>
    </section>"""


def render_count_table(counts: dict[str, Any]) -> str:
    """Render a state count table."""
    if not counts:
        return "<p class=\"metric-note\">No data.</p>"
    rows = [
        f"<tr><td>{escape(state)}</td><td>{escape(count)}</td></tr>"
        for state, count in sorted(counts.items())
    ]
    return table(["State", "Count"], rows)


def render_listening_table(rows_data: list[dict[str, Any]]) -> str:
    """Render listening port rows."""
    if not rows_data:
        return "<p class=\"metric-note\">No listening ports found in report.</p>"
    rows = []
    for item in rows_data:
        rows.append(
            "<tr>"
            f"<td>{escape(item.get('protocol'))}</td>"
            f"<td class=\"mono\">{escape(item.get('local_address'))}</td>"
            f"<td>{escape(item.get('port'))}</td>"
            f"<td>{escape(item.get('state'))}</td>"
            f"<td>{escape(item.get('process') or 'n/a')}</td>"
            f"<td>{escape(item.get('pid') or 'n/a')}</td>"
            "</tr>"
        )
    return table(["Protocol", "Local Address", "Port", "State", "Process", "PID"], rows)


def render_services_panel(services: dict[str, Any]) -> str:
    """Render service health cards."""
    cards = []
    for name in ["mysqld", "rundeckd"]:
        service = services.get(name, {})
        cards.append(
            f"""<article class="panel metric">
              <div>
                <div class="metric-label">{escape(name)}</div>
                <div class="metric-value">{escape(service.get('status', 'Unknown'))}</div>
              </div>
              <div>
                <span class="status {status_class(service.get('status'))}">{escape(service.get('status', 'Unknown'))}</span>
                <div class="metric-note">{escape(service.get('message', 'No service data.'))}</div>
                <div class="metric-note">systemd: {escape(service.get('systemd_active_state') or 'n/a')}</div>
              </div>
            </article>"""
        )
    return f"""<section>
      <h2>Services</h2>
      <div class="grid cards">{''.join(cards)}</div>
    </section>"""


def render_splunk_panel(summary: dict[str, Any]) -> str:
    """Render Splunk availability and source counts."""
    rows = []
    for item in summary.get("data_sources", []):
        rows.append(
            "<tr>"
            f"<td>{escape(item.get('name'))}</td>"
            f"<td>{escape(item.get('status'))}</td>"
            f"<td>{escape(item.get('count'))}</td>"
            "</tr>"
        )
    systems = ", ".join(summary.get("systems", [])) or "n/a"
    return f"""<section class="panel">
      <h2>Splunk Report <span class="status {status_class(summary.get("status"))}">{escape(summary.get("status", "Unknown"))}</span></h2>
      <div class="grid cards">
        {small_fact("Systems", summary.get("system_count", "0"))}
        {small_fact("System IDs", systems)}
      </div>
      <div class="section">
        {table(["Source", "Status", "Count"], rows)}
      </div>
    </section>"""


def render_process_panel(title: str, processes: list[dict[str, Any]]) -> str:
    """Render a process table."""
    rows = []
    for process in processes:
        rows.append(
            "<tr>"
            f"<td>{escape(process.get('pid'))}</td>"
            f"<td>{escape(process.get('user'))}</td>"
            f"<td>{escape(process.get('cpu_percent'))}</td>"
            f"<td>{escape(process.get('memory_percent'))}</td>"
            f"<td class=\"mono\">{escape(process.get('command'))}</td>"
            "</tr>"
        )
    return f"""<section class="panel">
      <h2>{escape(title)}</h2>
      {table(["PID", "User", "CPU %", "RAM %", "Command"], rows)}
    </section>"""


def render_command_table(commands: dict[str, Any], unavailable: list[Any]) -> str:
    """Render command execution status."""
    rows = []
    for key, command in commands.items():
        available = command.get("available")
        rows.append(
            "<tr>"
            f"<td>{escape(key)}</td>"
            f"<td class=\"mono\">{escape(command.get('command'))}</td>"
            f"<td>{'<span class=\"ok-dot\"></span>yes' if available else '<span class=\"bad-dot\"></span>no'}</td>"
            f"<td>{escape(command.get('exit_code'))}</td>"
            "</tr>"
        )
    missing = ", ".join(str(item) for item in unavailable) or "None"
    return table(["Key", "Command", "Available", "Exit"], rows) + f"<p class=\"metric-note\">Unavailable: {escape(missing)}</p>"


def summarize_splunk(splunk: dict[str, Any]) -> dict[str, Any]:
    """Convert the Splunk report into dashboard-friendly fields."""
    if splunk.get("error"):
        return {
            "status": "Critical",
            "message": str(splunk.get("error")),
            "systems": [],
            "system_count": 0,
            "data_sources": [],
        }
    result = (splunk.get("results") or [{}])[0]
    systems = result.get("distinct_SYSTEM_ID") or []
    if not isinstance(systems, list):
        systems = [systems]
    sources = [
        ("SAP SAPT", result.get("sap_sapt_status"), result.get("sap_sapt_count")),
        ("Batch Monitoring", result.get("batch_monitoring_status"), result.get("batch_monitoring_count")),
        ("ACN Ticket Default", result.get("acn_ticket_default_status"), result.get("acn_ticket_default_count")),
        ("SAP HANA Service M1P", result.get("sap_hana_service_status"), result.get("sap_hana_service_count_M1P")),
        ("SAP HANA Service F1P", result.get("sap_hana_service_status"), result.get("sap_hana_service_count_F1P")),
    ]
    data_sources = [
        {"name": name, "status": status or "Unknown", "count": count or "0"}
        for name, status, count in sources
    ]
    missing = [item["name"] for item in data_sources if item["status"] == "Data Not Available"]
    if splunk.get("success") is not True:
        status = "Critical"
        message = "Splunk query did not succeed."
    elif missing:
        status = "Warning"
        message = f"Missing data: {', '.join(missing)}."
    else:
        status = "Healthy"
        message = "Splunk data is available."
    return {
        "status": status,
        "message": message,
        "systems": systems,
        "system_count": result.get("distinct_SYSTEM_ID_count", len(systems)),
        "data_sources": data_sources,
    }


def small_fact(label: str, value: Any) -> str:
    """Render a compact fact card."""
    return f"""<div class="panel">
      <div class="metric-label">{escape(label)}</div>
      <div class="metric-note">{escape(value)}</div>
    </div>"""


def table(headers: list[str], rows: list[str]) -> str:
    """Render a simple table."""
    if not rows:
        return "<p class=\"metric-note\">No rows.</p>"
    head = "".join(f"<th>{escape(header)}</th>" for header in headers)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def render_usage_bar(value: Any) -> str:
    """Render a usage bar."""
    try:
        percent = max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        return "n/a"
    cls = "crit" if percent >= 90 else "warn" if percent > 60 else ""
    return f"""<div>{percent:.0f}%</div><div class="bar"><span class="{cls}" style="width:{percent:.0f}%"></span></div>"""


def percent_text(value: Any) -> str:
    """Format a percentage value."""
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.1f}%"
    except (TypeError, ValueError):
        return str(value)


def bool_text(value: Any) -> str:
    """Format tri-state booleans."""
    if value is True:
        return "OK"
    if value is False:
        return "Failed"
    return "Unknown"


def status_class(value: Any) -> str:
    """Return a safe CSS class for a status value."""
    value_text = str(value or "Unknown")
    if value_text in {"Healthy", "Warning", "Critical", "Unknown"}:
        return value_text
    return "Unknown"


def escape(value: Any) -> str:
    """HTML-escape any value."""
    if value is None:
        return "n/a"
    return html.escape(str(value), quote=True)


if __name__ == "__main__":
    raise SystemExit(main())
