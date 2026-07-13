"""Linux health data collectors."""

from __future__ import annotations

import os
import platform
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from commands import CommandRunner
from logger import CommandLogger
from utils import (
    boot_time_from_proc,
    current_user,
    first_number,
    list_dir,
    parse_float,
    parse_int,
    parse_key_value_lines,
    parse_meminfo,
    percent,
    read_first_line,
    read_proc_net_dev,
    read_text,
    safe_hostname,
    uptime_from_proc,
)


CollectorFunction = Callable[[], dict[str, Any]]


class HealthCollector:
    """Collect health data while isolating failures by category."""

    def __init__(
        self,
        *,
        command_logger: CommandLogger,
        default_timeout: float = 8.0,
        internet_host: str = "8.8.8.8",
    ) -> None:
        self.command_logger = command_logger
        self.runner = CommandRunner(command_logger, default_timeout)
        self.internet_host = internet_host

    def collect_simple(self) -> dict[str, Any]:
        """Collect a concise report for common users and technical readers."""
        lscpu = self.runner.run("CPU", ["lscpu"])
        free_h = self.runner.run("RAM", ["free", "-h"])
        df_kh = self.runner.run("DISK", ["df", "-kh"])
        top_cpu = self.runner.run(
            "PROCESSES",
            ["ps", "-eo", "pid,user,pcpu,pmem,args", "--sort=-pcpu"],
        )
        top_ram = self.runner.run(
            "PROCESSES",
            ["ps", "-eo", "pid,user,pcpu,pmem,args", "--sort=-pmem"],
        )
        netstat = self.runner.run("NETWORK", ["netstat", "-tunap"], timeout=6)
        ss = self.runner.run("NETWORK", ["ss", "-tunap"], timeout=6)
        ip_addr = self.runner.run("NETWORK", ["ip", "-o", "addr"])
        route = self.runner.run("NETWORK", ["ip", "route"])
        dns_lookup = self.runner.run("NETWORK", ["getent", "hosts", "example.com"], timeout=4)
        internet_ping = self.runner.run(
            "NETWORK", ["ping", "-c", "3", "-W", "2", self.internet_host], timeout=8
        )
        mysqld_active = self.runner.run("SERVICES", ["systemctl", "is-active", "mysqld"], timeout=4)
        mysqld_enabled = self.runner.run("SERVICES", ["systemctl", "is-enabled", "mysqld"], timeout=4)
        mysqld_pgrep = self.runner.run("SERVICES", ["pgrep", "-a", "mysqld"], timeout=4)
        rundeckd_active = self.runner.run("SERVICES", ["systemctl", "is-active", "rundeckd"], timeout=4)
        rundeckd_enabled = self.runner.run("SERVICES", ["systemctl", "is-enabled", "rundeckd"], timeout=4)
        rundeckd_pgrep = self.runner.run("SERVICES", ["pgrep", "-a", "rundeckd"], timeout=4)

        cpu = self._simple_cpu(lscpu)
        ram = self._simple_ram(free_h)
        disk = self._simple_disk(df_kh)
        processes = {
            "top_cpu_processes": _parse_ps(top_cpu.stdout, 5) if top_cpu.ok else [],
            "top_ram_processes": _parse_ps(top_ram.stdout, 5) if top_ram.ok else [],
            "note": "Only the heaviest processes are listed.",
        }
        network = self._simple_network(netstat, ss, ip_addr, route, dns_lookup, internet_ping)
        services = {
            "mysqld": _service_health("mysqld", mysqld_active, mysqld_enabled, mysqld_pgrep),
            "rundeckd": _service_health("rundeckd", rundeckd_active, rundeckd_enabled, rundeckd_pgrep),
        }
        summary = _simple_summary(cpu, ram, disk, network, services)

        return {
            "schema_version": "1.0",
            "report_time": datetime.now().isoformat(timespec="seconds"),
            "hostname": safe_hostname(),
            "summary": summary,
            "cpu_health": cpu,
            "ram_health": ram,
            "disk_health": disk,
            "network_health": network,
            "services_health": services,
            "heavy_processes": processes,
            "commands_run": {
                "lscpu": _command_status(lscpu),
                "free_h": _command_status(free_h),
                "df_kh": _command_status(df_kh),
                "netstat_tunap": _command_status(netstat),
                "ss_tunap_fallback": _command_status(ss),
                "systemctl_is_active_mysqld": _command_status(mysqld_active),
                "systemctl_is_active_rundeckd": _command_status(rundeckd_active),
            },
            "commands_that_could_not_run": _unavailable(
                [
                    lscpu,
                    free_h,
                    df_kh,
                    top_cpu,
                    top_ram,
                    netstat,
                    ss,
                    ip_addr,
                    route,
                    dns_lookup,
                    internet_ping,
                    mysqld_active,
                    mysqld_enabled,
                    mysqld_pgrep,
                    rundeckd_active,
                    rundeckd_enabled,
                    rundeckd_pgrep,
                ]
            ),
        }

    def _simple_cpu(self, lscpu: Any) -> dict[str, Any]:
        cpuinfo = read_text("/proc/cpuinfo") or ""
        stat_before = _read_cpu_stat()
        time.sleep(0.25)
        stat_after = _read_cpu_stat()
        usage = _cpu_usage(stat_before, stat_after)
        info = parse_key_value_lines(lscpu.stdout) if lscpu.ok else {}
        status = _usage_status(usage, warning=70, critical=90)
        return {
            "status": status,
            "message": _health_message("CPU", status, usage),
            "current_usage_percent": usage,
            "model": info.get("Model name") or _cpu_model_from_proc(cpuinfo),
            "cores": {
                "logical": parse_int(info.get("CPU(s)")) or os.cpu_count(),
                "physical": _physical_cores(info),
            },
            "architecture": info.get("Architecture") or platform.machine(),
            "load_average": list(os.getloadavg()) if hasattr(os, "getloadavg") else None,
            "command_used": "lscpu",
        }

    def _simple_ram(self, free_h: Any) -> dict[str, Any]:
        meminfo = parse_meminfo()
        total = meminfo.get("MemTotal")
        available = meminfo.get("MemAvailable")
        used = total - available if total is not None and available is not None else None
        swap_total = meminfo.get("SwapTotal")
        swap_free = meminfo.get("SwapFree")
        swap_used = (
            swap_total - swap_free
            if swap_total is not None and swap_free is not None
            else None
        )
        usage = percent(used, total)
        status = _usage_status(usage, warning=70, critical=90)
        return {
            "status": status,
            "message": _health_message("RAM", status, usage),
            "current_usage_percent": usage,
            "total": _human_bytes(total),
            "used": _human_bytes(used),
            "available": _human_bytes(available),
            "swap_usage_percent": percent(swap_used, swap_total),
            "command_used": "free -h",
            "free_h_summary": free_h.stdout.splitlines() if free_h.ok else [],
        }

    def _simple_disk(self, df_kh: Any) -> dict[str, Any]:
        mount_points = _parse_df_kh(df_kh.stdout) if df_kh.ok else []
        red_list = [
            mount for mount in mount_points if (mount.get("usage_percent") or 0) > 60
        ]
        status = "Healthy"
        if any((mount.get("usage_percent") or 0) >= 90 for mount in mount_points):
            status = "Critical"
        elif red_list:
            status = "Warning"
        return {
            "status": status,
            "message": (
                "Disk usage needs attention."
                if red_list
                else "Disk usage looks okay."
            ),
            "mount_points": mount_points,
            "red_list_mount_points_over_60_percent": red_list,
            "command_used": "df -kh",
        }

    def _simple_network(
        self,
        netstat: Any,
        ss: Any,
        ip_addr: Any,
        route: Any,
        dns_lookup: Any,
        internet_ping: Any,
    ) -> dict[str, Any]:
        dns_ok = _connectivity_status(dns_lookup)
        internet_ok = _connectivity_status(internet_ping)
        status = "Healthy"
        messages = []
        if dns_ok is False:
            status = "Warning"
            messages.append("DNS lookup failed.")
        if internet_ok is False:
            status = "Warning"
            messages.append("Internet ping failed.")
        if dns_ok is None and internet_ok is None:
            status = "Unknown"
            messages.append("Network checks could not be fully performed.")
        if not messages:
            messages.append("Network checks look okay.")
        connection_source = "netstat -tunap" if netstat.ok else "ss -tunap"
        connections = (
            _parse_netstat(netstat.stdout)
            if netstat.ok
            else _parse_ss_for_dashboard(ss.stdout) if ss.ok else []
        )
        return {
            "status": status,
            "message": " ".join(messages),
            "dns_resolution": dns_ok,
            "internet_ping": internet_ok,
            "internet_latency_ms": _ping_latency(internet_ping.stdout),
            "packet_loss_percent": _packet_loss(internet_ping.stdout),
            "default_gateway": _default_gateway(route.stdout),
            "interfaces": _parse_ip_addr(ip_addr.stdout) if ip_addr.ok else _interfaces_from_sysfs(),
            "tcp_state_counts": _state_counts(connections, "tcp"),
            "udp_state_counts": _state_counts(connections, "udp"),
            "active_connections_sample": connections[:20],
            "listening_ports": _listening_ports(connections),
            "command_used": connection_source,
        }

    def collect(self) -> dict[str, Any]:
        """Collect the full report payload."""
        report: dict[str, Any] = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "hostname": safe_hostname(),
            "system": {},
            "cpu": {},
            "memory": {},
            "disk": {},
            "network": {},
            "processes": {},
            "services": {},
            "security": {},
            "battery": {},
            "gpu": {},
            "logs": {},
            "analysis": {},
            "summary": {},
        }

        collectors: dict[str, CollectorFunction] = {
            "system": self.collect_system,
            "cpu": self.collect_cpu,
            "memory": self.collect_memory,
            "disk": self.collect_disk,
            "processes": self.collect_processes,
            "network": self.collect_network,
            "services": self.collect_services,
            "security": self.collect_security,
            "battery": self.collect_battery,
            "gpu": self.collect_gpu,
            "logs": self.collect_logs,
        }
        with ThreadPoolExecutor(max_workers=min(6, len(collectors))) as executor:
            future_map = {executor.submit(func): name for name, func in collectors.items()}
            for future in as_completed(future_map):
                name = future_map[future]
                try:
                    report[name] = future.result()
                except Exception as error:  # noqa: BLE001
                    self.command_logger.log_exception(
                        module=name.upper(), action=f"collect_{name}", error=error
                    )
                    report[name] = {"error": f"{type(error).__name__}: {error}"}
        return report

    def collect_system(self) -> dict[str, Any]:
        """Collect host and operating system metadata."""
        os_release = parse_key_value_lines(read_text("/etc/os-release") or "", "=")
        who = self.runner.run("SYSTEM", ["who"])
        timedate = self.runner.run("SYSTEM", ["timedatectl"], timeout=4)
        timezone = _timezone_from_timedate(timedate.stdout) or time.tzname[0]
        return {
            "hostname": safe_hostname(),
            "os": os_release.get("PRETTY_NAME", platform.platform()).strip('"'),
            "kernel": platform.release(),
            "architecture": platform.machine(),
            "uptime": uptime_from_proc(),
            "boot_time": boot_time_from_proc(),
            "current_user": current_user(),
            "logged_in_users": _parse_who(who.stdout) if who.ok else [],
            "timezone": timezone,
            "unavailable_commands": _unavailable([who, timedate]),
        }

    def collect_cpu(self) -> dict[str, Any]:
        """Collect CPU topology and activity."""
        lscpu = self.runner.run("CPU", ["lscpu"])
        cpuinfo = read_text("/proc/cpuinfo") or ""
        stat_before = _read_cpu_stat()
        time.sleep(0.25)
        stat_after = _read_cpu_stat()
        usage = _cpu_usage(stat_before, stat_after)
        proc_stat = read_text("/proc/stat") or ""
        load = os.getloadavg() if hasattr(os, "getloadavg") else None
        sensors = self.collect_temperatures()
        info = parse_key_value_lines(lscpu.stdout) if lscpu.ok else {}
        return {
            "model": info.get("Model name") or _cpu_model_from_proc(cpuinfo),
            "architecture": info.get("Architecture") or platform.machine(),
            "logical_cores": parse_int(info.get("CPU(s)")) or os.cpu_count(),
            "physical_cores": _physical_cores(info),
            "utilization_percent": usage,
            "load_average": list(load) if load else None,
            "frequency": info.get("CPU max MHz") or info.get("CPU MHz"),
            "temperature_celsius": _max_temperature(sensors),
            "context_switches": _proc_stat_value(proc_stat, "ctxt"),
            "interrupts": _proc_stat_value(proc_stat, "intr"),
            "temperature_sensors": sensors,
            "unavailable_commands": _unavailable([lscpu]),
        }

    def collect_memory(self) -> dict[str, Any]:
        """Collect memory and swap usage."""
        free = self.runner.run("MEMORY", ["free", "-b"])
        meminfo = parse_meminfo()
        total = meminfo.get("MemTotal")
        available = meminfo.get("MemAvailable")
        free_mem = meminfo.get("MemFree")
        buffers = meminfo.get("Buffers")
        cached = (meminfo.get("Cached") or 0) + (meminfo.get("SReclaimable") or 0)
        used = total - available if total is not None and available is not None else None
        swap_total = meminfo.get("SwapTotal")
        swap_free = meminfo.get("SwapFree")
        swap_used = (
            swap_total - swap_free
            if swap_total is not None and swap_free is not None
            else None
        )
        return {
            "total_ram": total,
            "used_ram": used,
            "free_ram": free_mem,
            "cached": cached,
            "buffers": buffers,
            "available_memory": available,
            "ram_usage_percent": percent(used, total),
            "swap_total": swap_total,
            "swap_used": swap_used,
            "swap_free": swap_free,
            "swap_usage_percent": percent(swap_used, swap_total),
            "free_output": free.stdout if free.ok else None,
            "unavailable_commands": _unavailable([free]),
        }

    def collect_disk(self) -> dict[str, Any]:
        """Collect filesystem usage and optional SMART details."""
        df = self.runner.run("DISK", ["df", "-PT"])
        mounts = _parse_df(df.stdout) if df.ok else []
        smart = self._collect_smart()
        return {
            "filesystems": mounts,
            "read_only_mounts": [m for m in mounts if "ro" in m.get("mount_options", [])],
            "smart": smart,
            "unavailable_commands": _unavailable([df]) + smart.get("unavailable_commands", []),
        }

    def collect_processes(self) -> dict[str, Any]:
        """Collect top CPU and memory consumers."""
        cpu = self.runner.run(
            "PROCESSES",
            ["ps", "-eo", "pid,user,pcpu,pmem,args", "--sort=-pcpu"],
        )
        mem = self.runner.run(
            "PROCESSES",
            ["ps", "-eo", "pid,user,pcpu,pmem,args", "--sort=-pmem"],
        )
        return {
            "top_cpu": _parse_ps(cpu.stdout, 10) if cpu.ok else [],
            "top_memory": _parse_ps(mem.stdout, 10) if mem.ok else [],
            "unavailable_commands": _unavailable([cpu, mem]),
        }

    def collect_network(self) -> dict[str, Any]:
        """Collect network interfaces, sockets, routes, and connectivity."""
        ip_addr = self.runner.run("NETWORK", ["ip", "-o", "addr"])
        route = self.runner.run("NETWORK", ["ip", "route"])
        route6 = self.runner.run("NETWORK", ["ip", "-6", "route"])
        resolv = read_text("/etc/resolv.conf") or ""
        ss_tcp = self.runner.run("NETWORK", ["ss", "-tunap"], timeout=6)
        ss_listen = self.runner.run("NETWORK", ["ss", "-lntup"], timeout=6)
        ping_local = self.runner.run("NETWORK", ["ping", "-c", "1", "-W", "1", "127.0.0.1"], timeout=3)
        gateway = _default_gateway(route.stdout)
        ping_gateway = (
            self.runner.run("NETWORK", ["ping", "-c", "2", "-W", "1", gateway], timeout=5)
            if gateway
            else None
        )
        dns_lookup = self.runner.run("NETWORK", ["getent", "hosts", "example.com"], timeout=4)
        internet_ping = self.runner.run(
            "NETWORK", ["ping", "-c", "3", "-W", "2", self.internet_host], timeout=8
        )
        throughput = _network_throughput()
        return {
            "hostname": safe_hostname(),
            "interfaces": _parse_ip_addr(ip_addr.stdout) if ip_addr.ok else _interfaces_from_sysfs(),
            "default_gateway": gateway,
            "routing_table": route.stdout.splitlines() if route.ok else [],
            "ipv6_routing_table": route6.stdout.splitlines() if route6.ok else [],
            "dns_servers": _parse_dns_servers(resolv),
            "tcp_connections": _parse_ss(ss_tcp.stdout, "tcp") if ss_tcp.ok else [],
            "udp_connections": _parse_ss(ss_tcp.stdout, "udp") if ss_tcp.ok else [],
            "listening_ports": _parse_ss(ss_listen.stdout, None) if ss_listen.ok else [],
            "statistics": read_proc_net_dev(),
            "connectivity": {
                "localhost": _connectivity_status(ping_local),
                "default_gateway": _connectivity_status(ping_gateway) if ping_gateway else None,
                "dns_resolution": _connectivity_status(dns_lookup),
                "internet": _connectivity_status(internet_ping),
                "internet_latency_ms": _ping_latency(internet_ping.stdout),
                "packet_loss_percent": _packet_loss(internet_ping.stdout),
            },
            "resource_snapshot": {
                "network_throughput_bytes_per_sec": throughput,
            },
            "unavailable_commands": _unavailable(
                [ip_addr, route, route6, ss_tcp, ss_listen, ping_local, dns_lookup, internet_ping]
                + ([ping_gateway] if ping_gateway else [])
            ),
        }

    def collect_services(self) -> dict[str, Any]:
        """Collect systemd service state when available."""
        failed = self.runner.run(
            "SERVICES",
            ["systemctl", "list-units", "--type=service", "--state=failed", "--no-pager", "--no-legend"],
            timeout=6,
        )
        running = self.runner.run(
            "SERVICES",
            ["systemctl", "list-units", "--type=service", "--state=running", "--no-pager", "--no-legend"],
            timeout=6,
        )
        inactive = self.runner.run(
            "SERVICES",
            ["systemctl", "list-units", "--type=service", "--state=inactive", "--no-pager", "--no-legend"],
            timeout=6,
        )
        return {
            "systemd_available": failed.available,
            "failed_services": _parse_systemctl_units(failed.stdout) if failed.ok else [],
            "running_services": _parse_systemctl_units(running.stdout) if running.ok else [],
            "inactive_services": _parse_systemctl_units(inactive.stdout) if inactive.ok else [],
            "unavailable_commands": _unavailable([failed, running, inactive]),
        }

    def collect_logs(self) -> dict[str, Any]:
        """Collect recent journal warnings and errors if journalctl exists."""
        errors = self.runner.run(
            "LOGS", ["journalctl", "-p", "err", "-n", "50", "--no-pager"], timeout=8
        )
        warnings = self.runner.run(
            "LOGS", ["journalctl", "-p", "warning", "-n", "50", "--no-pager"], timeout=8
        )
        return {
            "journal_available": errors.available,
            "recent_errors": errors.stdout.splitlines() if errors.ok else [],
            "recent_warnings": warnings.stdout.splitlines() if warnings.ok else [],
            "unavailable_commands": _unavailable([errors, warnings]),
        }

    def collect_security(self) -> dict[str, Any]:
        """Collect high-level security posture signals."""
        ufw = self.runner.run("SECURITY", ["ufw", "status"], timeout=5)
        firewall_cmd = self.runner.run("SECURITY", ["firewall-cmd", "--state"], timeout=5)
        ssh = self.runner.run("SECURITY", ["systemctl", "is-active", "ssh"], timeout=4)
        sshd = self.runner.run("SECURITY", ["systemctl", "is-active", "sshd"], timeout=4)
        failed_logins = self.runner.run("SECURITY", ["lastb", "-n", "20"], timeout=5)
        ss_listen = self.runner.run("SECURITY", ["ss", "-lntup"], timeout=6)
        return {
            "firewall": _firewall_status(ufw, firewall_cmd),
            "ssh_service": _ssh_status(ssh, sshd),
            "failed_logins": failed_logins.stdout.splitlines() if failed_logins.ok else [],
            "listening_ports": _parse_ss(ss_listen.stdout, None) if ss_listen.ok else [],
            "unavailable_commands": _unavailable([ufw, firewall_cmd, ssh, sshd, failed_logins, ss_listen]),
        }

    def collect_battery(self) -> dict[str, Any]:
        """Collect laptop battery details from sysfs."""
        batteries = []
        for battery in list_dir("/sys/class/power_supply"):
            if not battery.name.startswith("BAT"):
                continue
            energy_full = parse_int(read_first_line(battery / "energy_full"))
            energy_design = parse_int(read_first_line(battery / "energy_full_design"))
            charge_full = parse_int(read_first_line(battery / "charge_full"))
            charge_design = parse_int(read_first_line(battery / "charge_full_design"))
            full = energy_full or charge_full
            design = energy_design or charge_design
            batteries.append(
                {
                    "name": battery.name,
                    "percentage": parse_int(read_first_line(battery / "capacity")),
                    "status": read_first_line(battery / "status"),
                    "health_percent": percent(full, design),
                    "cycle_count": parse_int(read_first_line(battery / "cycle_count")),
                }
            )
        return {
            "detected": bool(batteries),
            "batteries": batteries,
            "message": None if batteries else "Battery not detected",
        }

    def collect_gpu(self) -> dict[str, Any]:
        """Collect GPU information from common command line tools."""
        nvidia = self.runner.run(
            "GPU",
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,temperature.gpu,memory.total,memory.used",
                "--format=csv,noheader,nounits",
            ],
            timeout=6,
        )
        lspci = self.runner.run("GPU", ["lspci"], timeout=6)
        gpus: list[dict[str, Any]] = []
        if nvidia.ok:
            for line in nvidia.stdout.splitlines():
                parts = [part.strip() for part in line.split(",")]
                if len(parts) >= 5:
                    gpus.append(
                        {
                            "name": parts[0],
                            "utilization_percent": parse_float(parts[1]),
                            "temperature_celsius": parse_float(parts[2]),
                            "memory_total_mib": parse_int(parts[3]),
                            "memory_used_mib": parse_int(parts[4]),
                        }
                    )
        if not gpus and lspci.ok:
            for line in lspci.stdout.splitlines():
                if re.search(r"vga|3d|display", line, re.IGNORECASE):
                    gpus.append({"name": line, "utilization_percent": None})
        return {
            "detected": bool(gpus),
            "gpus": gpus,
            "message": None if gpus else "GPU not detected",
            "unavailable_commands": _unavailable([nvidia, lspci]),
        }

    def collect_temperatures(self) -> list[dict[str, Any]]:
        """Collect thermal sensor temperatures from sysfs."""
        sensors = []
        for zone in list_dir("/sys/class/thermal"):
            if not zone.name.startswith("thermal_zone"):
                continue
            raw_temp = parse_int(read_first_line(zone / "temp"))
            if raw_temp is None:
                continue
            sensors.append(
                {
                    "name": read_first_line(zone / "type") or zone.name,
                    "temperature_celsius": round(raw_temp / 1000.0, 2),
                }
            )
        return sensors

    def _collect_smart(self) -> dict[str, Any]:
        smartctl = self.runner.run("DISK", ["smartctl", "--scan"], timeout=5)
        devices: list[dict[str, Any]] = []
        if smartctl.ok:
            for line in smartctl.stdout.splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                device = line.split()[0]
                result = self.runner.run("DISK", ["smartctl", "-H", device], timeout=8)
                devices.append(
                    {
                        "device": device,
                        "available": result.available,
                        "healthy": _smart_healthy(result.stdout) if result.ok else None,
                        "raw_output": result.stdout if result.ok else None,
                        "error": result.stderr if not result.ok else None,
                    }
                )
        return {
            "devices": devices,
            "unavailable_commands": _unavailable([smartctl]),
        }


def _unavailable(results: list[Any]) -> list[str]:
    return [r.command[0] for r in results if r is not None and not r.available]


def _command_status(result: Any) -> dict[str, Any]:
    return {
        "command": result.command_text,
        "available": result.available,
        "exit_code": result.exit_code,
        "note": (
            "Full stdout/stderr is available in healthcheck.log."
            if result.available
            else result.stderr
        ),
    }


def _usage_status(value: float | None, *, warning: float, critical: float) -> str:
    if value is None:
        return "Unknown"
    if value >= critical:
        return "Critical"
    if value >= warning:
        return "Warning"
    return "Healthy"


def _health_message(label: str, status: str, usage: float | None) -> str:
    if usage is None:
        return f"{label} usage could not be measured."
    if status == "Healthy":
        return f"{label} usage is normal at {usage}%."
    if status == "Warning":
        return f"{label} usage is high at {usage}%."
    return f"{label} usage is critical at {usage}%."


def _human_bytes(value: int | None) -> str | None:
    if value is None:
        return None
    amount = float(value)
    for unit in ["B", "KB", "MB", "GB", "TB", "PB"]:
        if amount < 1024 or unit == "PB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return None


def _parse_df_kh(text: str) -> list[dict[str, Any]]:
    mounts = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        usage = parse_int(parts[4].rstrip("%"))
        mounts.append(
            {
                "filesystem": parts[0],
                "max_allocated_size": parts[1],
                "current_used": parts[2],
                "available": parts[3],
                "usage_percent": usage,
                "mount_point": parts[5],
                "mounted_on": parts[5],
            }
        )
    return mounts


def _parse_netstat(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines():
        if not line.startswith(("tcp", "udp")):
            continue
        parts = line.split()
        if len(parts) < 6:
            continue
        proto = parts[0]
        local_address = parts[3]
        remote_address = parts[4]
        state = parts[5] if proto.startswith("tcp") else "UNCONN"
        program_index = 6 if proto.startswith("tcp") else 5
        program = parts[program_index] if len(parts) > program_index else None
        pid = None
        process = None
        if program and "/" in program:
            pid_text, process = program.split("/", 1)
            pid = parse_int(pid_text)
        rows.append(
            {
                "protocol": proto,
                "local_address": local_address,
                "local_port": _port_from_address(local_address),
                "remote_address": remote_address,
                "state": state,
                "pid": pid,
                "process": process,
            }
        )
    return rows


def _parse_ss_for_dashboard(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        proto = parts[0].lower()
        if not proto.startswith(("tcp", "udp")):
            continue
        process_text = " ".join(parts[6:]) if len(parts) > 6 else ""
        pid_match = re.search(r"pid=(\d+)", process_text)
        proc_match = re.search(r'users:\(\("([^"]+)"', process_text)
        rows.append(
            {
                "protocol": proto,
                "local_address": parts[4],
                "local_port": _port_from_address(parts[4]),
                "remote_address": parts[5],
                "state": parts[1],
                "pid": parse_int(pid_match.group(1)) if pid_match else None,
                "process": proc_match.group(1) if proc_match else None,
            }
        )
    return rows


def _port_from_address(address: str) -> int | None:
    if not address or ":" not in address:
        return None
    port_text = address.rsplit(":", 1)[-1]
    if port_text == "*":
        return None
    return parse_int(port_text)


def _state_counts(connections: list[dict[str, Any]], protocol_prefix: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in connections:
        protocol = str(item.get("protocol", "")).lower()
        if not protocol.startswith(protocol_prefix):
            continue
        state = str(item.get("state") or "UNKNOWN").upper()
        counts[state] = counts.get(state, 0) + 1
    return dict(sorted(counts.items()))


def _listening_ports(connections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ports = []
    seen = set()
    for item in connections:
        protocol = str(item.get("protocol", "")).lower()
        state = str(item.get("state") or "").upper()
        if protocol.startswith("tcp") and state != "LISTEN":
            continue
        if protocol.startswith("udp") and state not in {"UNCONN", "LISTEN"}:
            continue
        key = (
            protocol,
            item.get("local_address"),
            item.get("pid"),
            item.get("process"),
        )
        if key in seen:
            continue
        seen.add(key)
        ports.append(
            {
                "protocol": item.get("protocol"),
                "local_address": item.get("local_address"),
                "port": item.get("local_port"),
                "state": item.get("state"),
                "pid": item.get("pid"),
                "process": item.get("process"),
            }
        )
    return ports


def _service_health(
    service_name: str,
    active_result: Any,
    enabled_result: Any,
    pgrep_result: Any,
) -> dict[str, Any]:
    active_text = active_result.stdout.strip() if active_result.stdout else ""
    enabled_text = enabled_result.stdout.strip() if enabled_result.stdout else ""
    process_lines = pgrep_result.stdout.splitlines() if pgrep_result.ok else []

    if active_result.ok and active_text == "active":
        status = "Healthy"
        message = f"{service_name} is running."
        running = True
    elif process_lines:
        status = "Warning"
        message = f"{service_name} process exists, but systemd did not report it as active."
        running = True
    elif active_result.available:
        status = "Critical"
        message = f"{service_name} is not running."
        running = False
    elif pgrep_result.available:
        status = "Critical" if not process_lines else "Warning"
        message = (
            f"{service_name} is not running."
            if not process_lines
            else f"{service_name} process exists."
        )
        running = bool(process_lines)
    else:
        status = "Unknown"
        message = f"{service_name} health could not be checked."
        running = None

    return {
        "status": status,
        "message": message,
        "service_name": service_name,
        "running": running,
        "systemd_active_state": active_text or None,
        "systemd_enabled_state": enabled_text or None,
        "processes": [_shorten(line, 180) for line in process_lines],
        "commands_used": [
            f"systemctl is-active {service_name}",
            f"systemctl is-enabled {service_name}",
            f"pgrep -a {service_name}",
        ],
    }


def _simple_summary(
    cpu: dict[str, Any],
    ram: dict[str, Any],
    disk: dict[str, Any],
    network: dict[str, Any],
    services: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    statuses = [
        cpu.get("status"),
        ram.get("status"),
        disk.get("status"),
        network.get("status"),
        *[service.get("status") for service in services.values()],
    ]
    if "Critical" in statuses:
        overall = "Critical"
    elif "Warning" in statuses:
        overall = "Warning"
    elif all(status == "Healthy" for status in statuses):
        overall = "Healthy"
    else:
        overall = "Unknown"

    attention = []
    for name, section in [
        ("CPU", cpu),
        ("RAM", ram),
        ("Disk", disk),
        ("Network", network),
        *[(name, service) for name, service in services.items()],
    ]:
        if section.get("status") in {"Warning", "Critical", "Unknown"}:
            attention.append(f"{name}: {section.get('message')}")

    return {
        "overall_status": overall,
        "plain_english": (
            "System looks healthy."
            if overall == "Healthy"
            else "Some areas need attention."
        ),
        "needs_attention": attention,
        "red_list_count": len(disk.get("red_list_mount_points_over_60_percent", [])),
        "services_checked": list(services),
    }


def _parse_who(text: str) -> list[dict[str, str]]:
    users = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            users.append({"user": parts[0], "tty": parts[1], "details": " ".join(parts[2:])})
    return users


def _timezone_from_timedate(text: str) -> str | None:
    for line in text.splitlines():
        if "Time zone:" in line:
            return line.split("Time zone:", 1)[1].strip()
    return None


def _cpu_model_from_proc(text: str) -> str | None:
    for line in text.splitlines():
        if line.lower().startswith("model name"):
            return line.split(":", 1)[1].strip()
    return None


def _physical_cores(info: dict[str, str]) -> int | None:
    sockets = parse_int(info.get("Socket(s)"))
    cores = parse_int(info.get("Core(s) per socket"))
    if sockets and cores:
        return sockets * cores
    return parse_int(info.get("Core(s) per cluster"))


def _read_cpu_stat() -> list[int]:
    line = (read_text("/proc/stat") or "").splitlines()[0]
    return [int(value) for value in line.split()[1:] if value.isdigit()]


def _cpu_usage(before: list[int], after: list[int]) -> float | None:
    if len(before) < 5 or len(after) < 5:
        return None
    idle_before = before[3] + before[4]
    idle_after = after[3] + after[4]
    total_before = sum(before)
    total_after = sum(after)
    total_delta = total_after - total_before
    idle_delta = idle_after - idle_before
    if total_delta <= 0:
        return None
    return round((1.0 - (idle_delta / total_delta)) * 100.0, 2)


def _proc_stat_value(text: str, key: str) -> int | None:
    for line in text.splitlines():
        if line.startswith(key + " "):
            return parse_int(line.split()[1])
    return None


def _max_temperature(sensors: list[dict[str, Any]]) -> float | None:
    values = [sensor["temperature_celsius"] for sensor in sensors if sensor.get("temperature_celsius") is not None]
    return max(values) if values else None


def _parse_df(text: str) -> list[dict[str, Any]]:
    mounts_by_point = _mount_options()
    filesystems = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        used_percent = parse_int(parts[5].rstrip("%"))
        mount_point = parts[6]
        filesystems.append(
            {
                "filesystem": parts[0],
                "type": parts[1],
                "total_1k_blocks": parse_int(parts[2]),
                "used_1k_blocks": parse_int(parts[3]),
                "available_1k_blocks": parse_int(parts[4]),
                "usage_percent": used_percent,
                "mount_point": mount_point,
                "mount_options": mounts_by_point.get(mount_point, []),
            }
        )
    return filesystems


def _mount_options() -> dict[str, list[str]]:
    mounts: dict[str, list[str]] = {}
    for line in (read_text("/proc/self/mounts") or "").splitlines():
        parts = line.split()
        if len(parts) >= 4:
            mounts[parts[1]] = parts[3].split(",")
    return mounts


def _smart_healthy(text: str) -> bool | None:
    lowered = text.lower()
    if "passed" in lowered:
        return True
    if "failed" in lowered or "failure" in lowered:
        return False
    return None


def _parse_ps(text: str, limit: int) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines()[1 : limit + 1]:
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        rows.append(
            {
                "pid": parse_int(parts[0]),
                "user": parts[1],
                "cpu_percent": parse_float(parts[2]),
                "memory_percent": parse_float(parts[3]),
                "command": _shorten(parts[4], 160),
            }
        )
    return rows


def _shorten(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


def _parse_ip_addr(text: str) -> dict[str, dict[str, Any]]:
    interfaces: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        name = parts[1]
        family = parts[2]
        address = parts[3].split("/")[0]
        item = interfaces.setdefault(name, {"ipv4": [], "ipv6": [], "mac": None})
        if family == "inet":
            item["ipv4"].append(address)
        elif family == "inet6":
            item["ipv6"].append(address)
    for name, item in interfaces.items():
        item["mac"] = read_first_line(Path("/sys/class/net") / name / "address")
    return interfaces


def _interfaces_from_sysfs() -> dict[str, dict[str, Any]]:
    interfaces = {}
    for iface in list_dir("/sys/class/net"):
        interfaces[iface.name] = {
            "ipv4": [],
            "ipv6": [],
            "mac": read_first_line(iface / "address"),
        }
    return interfaces


def _default_gateway(route_text: str) -> str | None:
    for line in route_text.splitlines():
        parts = line.split()
        if parts and parts[0] == "default" and "via" in parts:
            return parts[parts.index("via") + 1]
    return None


def _parse_dns_servers(text: str) -> list[str]:
    servers = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            servers.append(parts[1])
    return servers


def _parse_ss(text: str, protocol: str | None) -> list[dict[str, Any]]:
    sockets = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        proto = parts[0].lower()
        if protocol and proto != protocol:
            continue
        process_text = " ".join(parts[6:]) if len(parts) > 6 else ""
        pid_match = re.search(r"pid=(\d+)", process_text)
        proc_match = re.search(r'users:\(\("([^"]+)"', process_text)
        sockets.append(
            {
                "protocol": proto,
                "state": parts[1],
                "local_address": parts[4],
                "remote_address": parts[5],
                "pid": parse_int(pid_match.group(1)) if pid_match else None,
                "process": proc_match.group(1) if proc_match else None,
            }
        )
    return sockets


def _connectivity_status(result: Any) -> bool | None:
    if not result.available:
        return None
    if result.exit_code == 2 and "operation not permitted" in result.stderr.lower():
        return None
    return result.ok


def _ping_latency(text: str) -> float | None:
    match = re.search(r"rtt [^=]+ = ([\d.]+)/", text)
    if match:
        return parse_float(match.group(1))
    return first_number(next((line for line in text.splitlines() if "time=" in line), None))


def _packet_loss(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)%\s+packet loss", text)
    return parse_float(match.group(1)) if match else None


def _network_throughput() -> dict[str, float]:
    before = read_proc_net_dev()
    time.sleep(0.25)
    after = read_proc_net_dev()
    elapsed = 0.25
    total_rx = sum(after.get(k, {}).get("rx_bytes", 0) - v.get("rx_bytes", 0) for k, v in before.items())
    total_tx = sum(after.get(k, {}).get("tx_bytes", 0) - v.get("tx_bytes", 0) for k, v in before.items())
    return {"rx": round(total_rx / elapsed, 2), "tx": round(total_tx / elapsed, 2)}


def _parse_systemctl_units(text: str) -> list[dict[str, str]]:
    units = []
    for line in text.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4:
            units.append(
                {
                    "unit": parts[0],
                    "load": parts[1],
                    "active": parts[2],
                    "sub": parts[3],
                    "description": parts[4] if len(parts) > 4 else "",
                }
            )
    return units


def _firewall_status(ufw: Any, firewall_cmd: Any) -> dict[str, Any]:
    if ufw.ok:
        return {"tool": "ufw", "status": ufw.stdout.strip()}
    if firewall_cmd.ok:
        return {"tool": "firewalld", "status": firewall_cmd.stdout.strip()}
    return {"tool": None, "status": "unknown"}


def _ssh_status(ssh: Any, sshd: Any) -> str:
    if ssh.ok:
        return ssh.stdout.strip()
    if sshd.ok:
        return sshd.stdout.strip()
    return "unknown"
