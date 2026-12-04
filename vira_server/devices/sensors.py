"""Host sensor components for device and system context."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import time
from pathlib import Path

from vira_server.devices.contracts import HostSensorSummary, SensorReading


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def _meminfo() -> dict:
    values = {}
    for line in _read("/proc/meminfo").splitlines():
        parts = line.split(":")
        if len(parts) == 2:
            values[parts[0].strip()] = parts[1].strip()
    total = int(values.get("MemTotal", "0 kB").split()[0])
    available = int(values.get("MemAvailable", "0 kB").split()[0])
    return {"total_kb": total, "available_kb": available}


class SystemSensor:
    name = "system"

    def collect(self) -> SensorReading:
        uptime = 0.0
        try:
            uptime = float(_read("/proc/uptime").split()[0])
        except (IndexError, ValueError):
            pass
        return SensorReading(
            sensor=self.name,
            values={
                "hostname": socket.gethostname(),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "uptime_seconds": int(uptime),
                "load_average": list(os.getloadavg()) if hasattr(os, "getloadavg") else [],
            },
        )


class HardwareSensor:
    name = "hardware"

    def collect(self) -> SensorReading:
        memory = _meminfo()
        disk = shutil.disk_usage("/")
        return SensorReading(
            sensor=self.name,
            values={
                "cpu_count": os.cpu_count() or 1,
                "memory_total_kb": memory["total_kb"],
                "memory_available_kb": memory["available_kb"],
                "disk_total": disk.total,
                "disk_free": disk.free,
            },
        )


class ProcessSensor:
    name = "process"

    def collect(self) -> SensorReading:
        processes = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                stat = (entry / "stat").read_text(encoding="utf-8").split()
                processes.append({
                    "pid": int(entry.name),
                    "name": stat[1].strip("()"),
                    "state": stat[2],
                })
            except (OSError, IndexError, ValueError):
                continue
            if len(processes) >= 20:
                break
        return SensorReading(sensor=self.name, values={"count": len(processes), "sample": processes})


class NetworkSensor:
    name = "network"

    def collect(self) -> SensorReading:
        interfaces = {}
        for name in os.listdir("/sys/class/net") if Path("/sys/class/net").exists() else []:
            state = _read(f"/sys/class/net/{name}/operstate").strip()
            address = _read(f"/sys/class/net/{name}/address").strip()
            interfaces[name] = {"state": state, "mac": address}
        return SensorReading(
            sensor=self.name,
            values={"hostname": socket.gethostname(), "interfaces": interfaces},
        )


class ActivitySensor:
    name = "activity"

    def collect(self) -> SensorReading:
        return SensorReading(
            sensor=self.name,
            values={"timestamp": time.time(), "timezone": time.tzname},
        )


class HostSensorRegistry:
    def __init__(self, sensors=None) -> None:
        self.sensors = sensors or [
            SystemSensor(),
            HardwareSensor(),
            ProcessSensor(),
            NetworkSensor(),
            ActivitySensor(),
        ]

    def collect(self) -> HostSensorSummary:
        readings = []
        for sensor in self.sensors:
            try:
                readings.append(sensor.collect())
            except Exception as exc:
                readings.append(SensorReading(
                    sensor=getattr(sensor, "name", "unknown"),
                    available=False,
                    values={"error": str(exc)},
                ))
        return HostSensorSummary(readings=readings)
