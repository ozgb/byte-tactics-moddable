"""Tests for replaystale.py, on temporary git repositories.

    uv run tools/test_replaystale.py
"""

import json
import subprocess
from unittest import mock
import tempfile
import unittest
from pathlib import Path

import renumber_orders
import replay
import replaystale

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]

SCENARIO = "game_seed 1\nticks 300\ninput 10 mouse move 1 1\ninput 200 mouse move 2 2\n"


class ReplayStaleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git("init", "-q")
        self.write("reference/scenarios/ui-a.txt", SCENARIO)
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\n")
        self.write("tests/replay/economy/long/ui-a.txt", "bt-replay 2\n")
        self.write("tests/replay/windows.json", json.dumps({"economy/ui-a": [50, 100]}))
        self.commit()
        for target, value in (("RECORDINGS", self.root / "tests/replay"), ("WINDOWS", self.root / "tests/replay/windows.json"),
                              ("PLAYTESTS", self.root / "tests/replay/playtests.json")):
            patcher = mock.patch.object(replay, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def git(self, *args):
        subprocess.run([*GIT, *args], cwd=self.root, check=True, capture_output=True)

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def stale(self):
        return replaystale.stale(str(self.root), "HEAD~1...HEAD")

    def test_unchanged_recordings_are_named(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("input 10 ", "input 11 "))
        self.commit()
        self.assertEqual(sorted(r for r, _ in self.stale()), ["economy/long/ui-a.txt", "map/ui-a.txt"])

    def test_recorded_again_is_fine(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("input 10 ", "input 11 "))
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\nnew\n")
        self.write("tests/replay/economy/long/ui-a.txt", "bt-replay 2\nnew\n")
        self.commit()
        self.assertEqual(self.stale(), [])

    def test_window_ending_before_the_change_does_not_count(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("input 200 ", "input 201 "))
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\nnew\n")
        self.commit()
        self.assertEqual(self.stale(), [])

    def test_window_holding_the_change_counts(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("input 10 ", "input 60 "))
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\nnew\n")
        self.commit()
        self.assertEqual([r for r, _ in self.stale()], ["economy/long/ui-a.txt"])

    def test_header_change_touches_tick_zero(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("game_seed 1", "game_seed 2"))
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\nnew\n")
        self.commit()
        self.assertEqual([r for r, _ in self.stale()], ["economy/long/ui-a.txt"])

    def test_ticks_change_touches_the_smaller_count(self):
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("ticks 300", "ticks 90"))
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\nnew\n")
        self.commit()
        self.assertEqual([r for r, _ in self.stale()], ["economy/long/ui-a.txt"])

    def test_scenario_without_recording_is_fine(self):
        self.write("reference/scenarios/other.txt", SCENARIO)
        self.commit()
        self.write("reference/scenarios/other.txt", SCENARIO + "console 5 x\n")
        self.commit()
        self.assertEqual(self.stale(), [])

    def test_comment_and_blank_line_edits_are_fine(self):
        self.write("reference/scenarios/ui-a.txt", "# a note\n\n" + SCENARIO)
        self.commit()
        self.assertEqual(self.stale(), [])

    def test_playtest_recordings_are_skipped(self):
        self.write("tests/replay/playtests.json", json.dumps({"map/ui-a": "cmd"}))
        self.commit()
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("game_seed 1", "game_seed 2"))
        self.commit()
        self.assertEqual([r for r, _ in self.stale()], ["economy/long/ui-a.txt"])

    def test_derived_and_hidden_recordings_are_skipped(self):
        self.write("tests/replay/map/.hidden/ui-a.txt", "bt-replay 2\n")
        self.write("tests/replay/map/ui-a.txt", "bt-replay 2\n")
        self.commit()
        derived = [self.root / "tests/replay/map/ui-a.txt"]
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("game_seed 1", "game_seed 2"))
        self.commit()
        with mock.patch.object(renumber_orders, "DERIVED", derived):
            self.assertEqual([r for r, _ in self.stale()], ["economy/long/ui-a.txt"])

    def test_long_recording_with_window_after_the_change_counts(self):
        self.write("tests/replay/windows.json", json.dumps({"economy/ui-a": [50, 250]}))
        self.commit()
        self.write("reference/scenarios/ui-a.txt", SCENARIO.replace("input 200 ", "input 201 "))
        self.commit()
        self.assertIn("economy/long/ui-a.txt", [r for r, _ in self.stale()])


if __name__ == "__main__":
    unittest.main()
