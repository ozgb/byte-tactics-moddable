"""Tests for tools/perfcompare.py: its parsing and its refusal of builds that played different matches.

    uv run tools/test_perfcompare.py
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import perfcompare

TIMING = """bt-timing 1
load 20000000
wall_counter 50000000
wall_ms 5000
tick 1 10000
frame 1 30000
tick 2 20000
frame 2 40000
tick 3 90000
"""


class Parsing(unittest.TestCase):
    def test_timing_file(self):
        t = perfcompare.parse_timing(TIMING)
        self.assertEqual(t["hz"], 1e7)
        self.assertAlmostEqual(t["load"], 2.0)
        self.assertEqual(len(t["ticks"]), 3)
        self.assertAlmostEqual(t["ticks"][2], 0.009)
        self.assertEqual(len(t["frames"]), 2)

    def test_named_rate_wins(self):
        t = perfcompare.parse_timing(TIMING.replace("load", "counter_hz 1000000\nload", 1))
        self.assertEqual(t["hz"], 1000000)

    def test_bad_timing_files(self):
        with self.assertRaises(ValueError):
            perfcompare.parse_timing("bt-trace 10\n")
        with self.assertRaises(ValueError):
            perfcompare.parse_timing("bt-timing 1\nload 5\n")
        with self.assertRaises(ValueError):
            perfcompare.parse_timing(TIMING + "tick x\n")

    def test_rate_is_snapped_or_kept(self):
        self.assertEqual(perfcompare.counter_rate(49000000, 5000), 1e7)
        self.assertAlmostEqual(perfcompare.counter_rate(3579545 * 5, 5000), 3579545.0)

    def test_btm_times(self):
        text = "TIMES runtime wasmi\nTIMES session 2000.0 ms, without the state hash 900.5 ms (0.500 ms a tick over 1800 ticks)\n"
        self.assertEqual(perfcompare.parse_btm_times(text), {"session": 0.9005, "ticks": 1800})
        with self.assertRaises(ValueError):
            perfcompare.parse_btm_times("nothing\n")

    def test_percentile_and_stats(self):
        values = [float(v) for v in range(1, 101)]
        self.assertEqual(perfcompare.percentile(values, 99), 99.0)
        self.assertEqual(perfcompare.percentile([5.0], 99), 5.0)
        self.assertEqual(perfcompare.stats(values), {"median": 50.5, "p99": 99.0, "max": 100.0})

    def test_ticks_line_is_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            scenario = Path(tmp) / "s.txt"
            scenario.write_text("# c\nticks 100\nmap X\n")
            out = perfcompare.with_ticks(scenario, 7, Path(tmp))
            self.assertIn("ticks 7\n", out.read_text())
            self.assertEqual(perfcompare.ticks_of(out), 7)
            self.assertEqual(perfcompare.with_ticks(scenario, None, Path(tmp)), scenario)


class Lines(unittest.TestCase):
    def test_last_line_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            scenario = Path(tmp) / "s.txt"
            scenario.write_text("ticks 100\nspawn 5 0 A 1 1\norder 40 0:all move 1 1\ninput 20 key down a\n# order 90\n")
            self.assertEqual(perfcompare.last_line_tick(scenario), 40)


class Refusal(unittest.TestCase):
    def test_equal_hashes_pass(self):
        rows = {1: "aa", 2: "bb"}
        perfcompare.check_equal(("a", rows), [("b", dict(rows))])

    def test_unequal_hash_names_the_tick(self):
        with self.assertRaises(perfcompare.Unequal) as ctx:
            perfcompare.check_equal(("a", {1: "aa", 2: "bb"}), [("b", {1: "aa", 2: "cc"})])
        self.assertIn("tick 2", str(ctx.exception))

    def test_a_missing_tick_is_unequal(self):
        with self.assertRaises(perfcompare.Unequal):
            perfcompare.check_equal(("a", {1: "aa", 2: "bb"}), [("b", {1: "aa"})])

    def test_no_hashes_is_unequal(self):
        with self.assertRaises(perfcompare.Unequal):
            perfcompare.check_equal(("a", {}), [("b", {})])

    def test_main_times_nothing_when_unequal(self):
        class Fake:
            def __init__(self, label, rows):
                self.label, self.rows, self.timed_calls = label, rows, 0

            def hashes(self, scenario):
                return self.rows

            def timed(self, scenario, scratch):
                self.timed_calls += 1
                raise AssertionError("timed a run of unequal builds")

        a, b = Fake("a", {1: "aa"}), Fake("b", {1: "zz"})
        with tempfile.TemporaryDirectory() as tmp:
            scenario = Path(tmp) / "s.txt"
            scenario.write_text("ticks 1\n")
            argv = ["perfcompare", "--exe", "a=/x", "--exe", "b=/y", str(scenario)]
            with mock.patch.object(perfcompare, "Exe", side_effect=[a, b]), mock.patch.object(sys, "argv", argv):
                self.assertEqual(perfcompare.main(), 2)
        self.assertEqual(a.timed_calls + b.timed_calls, 0)

    def test_too_few_runs_are_refused(self):
        argv = ["perfcompare", "--exe", "a=/x", "--exe", "b=/y", "--runs", "3", "s.txt"]
        with mock.patch.object(sys, "argv", argv):
            self.assertEqual(perfcompare.main(), 2)


class Summary(unittest.TestCase):
    def test_summary_and_report(self):
        run = lambda load, mean: {"load": load, "tick": None, "tick_mean": mean, "frame": None, "memory": None}
        a = perfcompare.summarise([run(1.0, 0.001), run(2.0, 0.002), run(3.0, 0.003)])
        b = perfcompare.summarise([run(2.0, 0.002)] * 3)
        self.assertEqual(a["load"], {"median": 2.0, "min": 1.0, "max": 3.0})
        self.assertIsNone(a["tick_median"])
        text = perfcompare.report("s", {"a": a, "b": b})
        self.assertIn("x1.00", text)
        self.assertIn("n/a", text)


if __name__ == "__main__":
    unittest.main()
