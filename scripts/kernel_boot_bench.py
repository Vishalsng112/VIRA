#!/usr/bin/env python3
"""Boot-time baseline for the kernel.

Starts a throwaway server with a temporary database and data directories, waits
for /livez, records the time, then stops it. Does not touch the user's data.

    python3 scripts/kernel_boot_bench.py
    python3 scripts/kernel_boot_bench.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait(url: str, process: subprocess.Popen, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def bench_boot(timeout: float = 45.0) -> Dict[str, Any]:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    port = _free_port()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        kernel = config.setdefault("kernel", {})
        kernel["checkpoint_dir"] = str(tmp_path / "checkpoints")
        kernel["logs_dir"] = str(tmp_path / "logs")
        kernel["modules_dir"] = str(ROOT / "vira" / "modules" / "core")
        kernel["plugins_dir"] = str(ROOT / "vira" / "plugins")
        kernel["sensors_dir"] = str(ROOT / "vira" / "sensors")
        config.setdefault("auth", {})["database_url"] = (
            f"sqlite:///{tmp_path / 'vira.sqlite3'}")
        config.setdefault("tools", {})["workspace_root"] = str(tmp_path / "workspace")
        config.setdefault("workspace", {})["root"] = str(tmp_path / "workspaces")
        config.setdefault("agent_scheduler", {})["enabled"] = False
        config_path = tmp_path / "config.yaml"
        config_path.write_text(
            yaml.safe_dump(config, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        log_path = tmp_path / "boot.log"
        env = {
            **os.environ,
            "VIRA_CONFIG": str(config_path),
            "VIRA_PORT": str(port),
            "VIRA_HOST": "127.0.0.1",
            "VIRA_OLLAMA_URL": os.getenv("VIRA_OLLAMA_URL", "http://127.0.0.1:11434"),
        }
        started = time.perf_counter()
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / "run.py")],
                cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                ok = _wait(f"http://127.0.0.1:{port}/livez", process, timeout)
                elapsed = time.perf_counter() - started
            finally:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
    return {
        "ok": bool(ok),
        "seconds": round(elapsed, 3),
        "port": port,
        "log_tail": tail if not ok else "",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = bench_boot(args.timeout)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Kernel boot: {'ok' if result['ok'] else 'FAILED'} "
              f"in {result['seconds']} s (port {result['port']})")
        if not result["ok"]:
            print(result["log_tail"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
