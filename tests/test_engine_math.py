"""Engine math + rate-limit cooldown tests (2026-12-23 upgrade).

Extracts functions from tracker.py source without importing it
(importing starts the live poll thread), same pattern as the
existing suite. Verifies the fixed v1 formula is unchanged:
direction = UP if spot >= target else DOWN;
confidence = min(95, 50 + 22 * |spot-target| / sigma).
"""
import math
import re
import time
import unittest
import urllib.error
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "tracker.py").read_text()


def extract(name, extra_globals=None):
    m = re.search(rf"^def {name}\(.*?(?=^def |\Z)", SRC, re.M | re.S)
    assert m, f"{name} not found in tracker.py"
    g = {"math": math, "time": time, "urllib": __import__("urllib")}
    if extra_globals:
        g.update(extra_globals)
    exec(m.group(0), g)
    return g[name]


class TestDirectionAndConfidence(unittest.TestCase):
    def setUp(self):
        self.f = extract("direction_and_confidence")

    def test_up_at_target(self):
        d, c, _, _ = self.f(100.0, 100.0, 10.0)
        self.assertEqual(d, "UP")
        self.assertEqual(c, 50.0)

    def test_down_below_target(self):
        d, c, _, _ = self.f(90.0, 100.0, 10.0)
        self.assertEqual(d, "DOWN")
        self.assertEqual(c, 72.0)  # z=1 -> 50+22

    def test_confidence_capped_at_95(self):
        _, c, _, _ = self.f(1000.0, 100.0, 1.0)
        self.assertEqual(c, 95.0)

    def test_zero_or_missing_sigma_is_50(self):
        self.assertEqual(self.f(110.0, 100.0, 0)[1], 50.0)
        self.assertEqual(self.f(110.0, 100.0, None)[1], 50.0)

    def test_missing_inputs_hold(self):
        self.assertEqual(self.f(None, 100.0, 1.0)[2], "HOLD")
        self.assertEqual(self.f(100.0, None, 1.0)[2], "HOLD")


class TestFetchCooldown(unittest.TestCase):
    def test_429_sets_cooldown_and_fails_fast(self):
        cooldown = {}
        calls = []

        class FakeResp:
            def __enter__(self):
                raise urllib.error.HTTPError(
                    "https://example.com/x", 429, "Too Many Requests",
                    {"Retry-After": "30"}, None)

            def __exit__(self, *a):
                return False

        import urllib.request
        orig = urllib.request.urlopen
        urllib.request.urlopen = lambda req, timeout=None: (calls.append(1), FakeResp())[1]
        try:
            fetch = extract("fetch_json", {"_host_cooldown_until": cooldown, "json": __import__("json")})
            with self.assertRaises(urllib.error.HTTPError):
                fetch("https://example.com/x")
            self.assertIn("example.com", cooldown)
            # Second call must fail fast without another network call.
            with self.assertRaises(RuntimeError):
                fetch("https://example.com/x")
            self.assertEqual(len(calls), 1)
        finally:
            urllib.request.urlopen = orig


if __name__ == "__main__":
    unittest.main()
