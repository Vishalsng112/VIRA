"""Phase 0 evidence: the kernel benchmark runs and reports the expected fields."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class KernelBenchTests(unittest.TestCase):
    def test_event_and_router_benchmark_runs(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "kernel_bench.py"),
             "--events", "20", "--subscribers", "2",
             "--router-agents", "10", "--router-lookups", "10", "--json"],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["phase"], 0)
        self.assertEqual(payload["event_bus"]["events"], 20)
        self.assertGreater(payload["event_bus"]["delivered"], 0)
        self.assertEqual(payload["router_scan"]["agents"], 10)
        self.assertIn("max_rss_mb", payload)


if __name__ == "__main__":
    unittest.main()
