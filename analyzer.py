"""Rule-based health analysis."""

from __future__ import annotations

from typing import Any


SEVERITY_ORDER = {"Healthy": 0, "Warning": 1, "Critical": 2}


class HealthAnalyzer:
    """Apply health rules and produce summary recommendations."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        self.critical: list[str] = []
        self.warnings: list[str] = []
        self.recommendations: list[str] = []

    def analyze(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Analyze all categories and return analysis plus summary."""
        analysis = {
            "cpu": self._cpu(),
            "memory": self._memory(),
            "disk": self._disk(),
            "network": self._network(),
            "services": self._services(),
            "security": self._security(),
            "battery": self._battery(),
            "gpu": self._gpu(),
            "logs": self._logs(),
        }
        score = self._score(analysis)
        summary = {
            "critical_issues": self.critical,
            "warnings": self.warnings,
            "recommendations": self.recommendations,
            "overall_status": self._score_label(score),
            "overall_score": score,
        }
        return analysis, summary

    def _cpu(self) -> dict[str, Any]:
        cpu = self.report.get("cpu", {})
        usage = cpu.get("utilization_percent")
        temp = cpu.get("temperature_celsius")
        status = "Healthy"
        reasons = []
        if usage is not None and usage > 98:
            status = "Critical"
            reasons.append(f"CPU utilization is {usage}%")
            self.critical.append("CPU utilization is critical.")
            self.recommendations.append("Identify CPU-bound processes and reduce workload.")
        elif usage is not None and usage > 90:
            status = "Warning"
            reasons.append(f"CPU utilization is {usage}%")
            self.warnings.append("CPU utilization is high.")
        if temp is not None and temp > 95:
            status = "Critical"
            reasons.append(f"CPU temperature is {temp}C")
            self.critical.append("CPU temperature is critical.")
            self.recommendations.append("Check cooling, airflow, fan operation, and CPU load.")
        elif temp is not None and temp > 85 and status != "Critical":
            status = "Warning"
            reasons.append(f"CPU temperature is {temp}C")
            self.warnings.append("CPU temperature is high.")
        return {"status": status, "reasons": reasons}

    def _memory(self) -> dict[str, Any]:
        memory = self.report.get("memory", {})
        ram = memory.get("ram_usage_percent")
        swap = memory.get("swap_usage_percent")
        status = "Healthy"
        reasons = []
        if ram is not None and ram > 95:
            status = "Critical"
            reasons.append(f"RAM usage is {ram}%")
            self.critical.append("Memory usage is critical.")
            self.recommendations.append("Stop memory-heavy processes or add RAM.")
        elif ram is not None and ram > 85:
            status = "Warning"
            reasons.append(f"RAM usage is {ram}%")
            self.warnings.append("Memory usage is high.")
        if swap is not None and swap > 50:
            if status != "Critical":
                status = "Warning"
            reasons.append(f"Swap usage is {swap}%")
            self.warnings.append("Swap usage is heavy.")
            self.recommendations.append("Investigate memory pressure causing swap usage.")
        return {"status": status, "reasons": reasons}

    def _disk(self) -> dict[str, Any]:
        disk = self.report.get("disk", {})
        status = "Healthy"
        reasons = []
        for filesystem in disk.get("filesystems", []):
            usage = filesystem.get("usage_percent")
            mount = filesystem.get("mount_point")
            if usage is not None and usage > 95:
                status = "Critical"
                reasons.append(f"{mount} is {usage}% full")
                self.critical.append(f"Disk partition {mount} is critically full.")
            elif usage is not None and usage > 90 and status != "Critical":
                status = "Warning"
                reasons.append(f"{mount} is {usage}% full")
                self.warnings.append(f"Disk partition {mount} is above 90%.")
        if disk.get("read_only_mounts"):
            if status != "Critical":
                status = "Warning"
            reasons.append("Read-only mounts detected")
            self.warnings.append("One or more filesystems are mounted read-only.")
        for device in disk.get("smart", {}).get("devices", []):
            if device.get("healthy") is False:
                status = "Critical"
                reasons.append(f"SMART failure on {device.get('device')}")
                self.critical.append(f"SMART failure detected on {device.get('device')}.")
                self.recommendations.append("Back up data and replace failing storage.")
        return {"status": status, "reasons": reasons}

    def _network(self) -> dict[str, Any]:
        network = self.report.get("network", {})
        connectivity = network.get("connectivity", {})
        loss = connectivity.get("packet_loss_percent")
        status = "Healthy"
        reasons = []
        if connectivity.get("localhost") is False:
            status = "Critical"
            reasons.append("Localhost ping failed")
            self.critical.append("Localhost connectivity test failed.")
        if connectivity.get("dns_resolution") is False:
            status = _max_status(status, "Warning")
            reasons.append("DNS resolution failed")
            self.warnings.append("DNS resolution failed.")
        if loss is not None and loss > 5:
            status = _max_status(status, "Warning")
            reasons.append(f"Packet loss is {loss}%")
            self.warnings.append("Network packet loss is above 5%.")
        return {"status": status, "reasons": reasons}

    def _services(self) -> dict[str, Any]:
        services = self.report.get("services", {})
        failed = services.get("failed_services", [])
        if failed:
            self.warnings.append("Failed systemd services detected.")
            self.recommendations.append("Inspect failed services with systemctl status.")
            return {"status": "Warning", "reasons": [f"{len(failed)} failed services"]}
        return {"status": "Healthy", "reasons": []}

    def _security(self) -> dict[str, Any]:
        security = self.report.get("security", {})
        reasons = []
        status = "Healthy"
        firewall_status = str(security.get("firewall", {}).get("status", "")).lower()
        if "inactive" in firewall_status or "not running" in firewall_status:
            status = "Warning"
            reasons.append("Firewall appears inactive")
            self.warnings.append("Firewall appears inactive.")
            self.recommendations.append("Enable and configure a host firewall if appropriate.")
        if security.get("failed_logins"):
            status = _max_status(status, "Warning")
            reasons.append("Recent failed logins detected")
            self.warnings.append("Recent failed login attempts were found.")
        return {"status": status, "reasons": reasons}

    def _battery(self) -> dict[str, Any]:
        battery = self.report.get("battery", {})
        reasons = []
        status = "Healthy"
        for item in battery.get("batteries", []):
            health = item.get("health_percent")
            percentage = item.get("percentage")
            if health is not None and health < 60:
                status = "Warning"
                reasons.append(f"{item.get('name')} health is {health}%")
                self.warnings.append("Battery health is degraded.")
            if percentage is not None and percentage < 10 and item.get("status") != "Charging":
                status = _max_status(status, "Warning")
                reasons.append(f"{item.get('name')} charge is {percentage}%")
        return {"status": status, "reasons": reasons}

    def _gpu(self) -> dict[str, Any]:
        gpu = self.report.get("gpu", {})
        reasons = []
        status = "Healthy"
        for item in gpu.get("gpus", []):
            temp = item.get("temperature_celsius")
            if temp is not None and temp > 95:
                status = "Critical"
                reasons.append(f"GPU temperature is {temp}C")
                self.critical.append("GPU temperature is critical.")
            elif temp is not None and temp > 85:
                status = _max_status(status, "Warning")
                reasons.append(f"GPU temperature is {temp}C")
                self.warnings.append("GPU temperature is high.")
        return {"status": status, "reasons": reasons}

    def _logs(self) -> dict[str, Any]:
        logs = self.report.get("logs", {})
        errors = logs.get("recent_errors", [])
        if errors:
            self.warnings.append("Recent journal errors were found.")
            return {"status": "Warning", "reasons": [f"{len(errors)} recent journal errors"]}
        return {"status": "Healthy", "reasons": []}

    def _score(self, analysis: dict[str, Any]) -> int:
        score = 100
        for category in analysis.values():
            status = category.get("status")
            if status == "Critical":
                score -= 20
            elif status == "Warning":
                score -= 8
        return max(0, min(100, score))

    def _score_label(self, score: int) -> str:
        if score >= 90:
            return "Excellent"
        if score >= 75:
            return "Good"
        if score >= 55:
            return "Fair"
        if score >= 30:
            return "Poor"
        return "Critical"


def _max_status(left: str, right: str) -> str:
    return left if SEVERITY_ORDER[left] >= SEVERITY_ORDER[right] else right
