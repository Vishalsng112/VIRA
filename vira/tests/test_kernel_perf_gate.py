"""Performance gates run in CI as a deterministic smoke check."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class KernelPerformanceGateTests(unittest.TestCase):
    def test_quick_gate_passes_and_reports_budgets(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "kernel_perf_gate.py"),
             "--quick", "--json",
             "--min-events-per-second", "100",
             "--max-us-per-lookup", "500",
             "--max-swap-ms", "500"],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertGreater(payload["event_bus"]["delivered"], 0)
        self.assertIn("events_per_second", payload["event_bus"])
        self.assertIn("us_per_lookup", payload["agent_index"])
        self.assertIn("swap_ms", payload["routing_swap"])


if __name__ == "__main__":
    unittest.main()
