"""Tests for replaystale.py, on temporary git repositories.

    uv run tools/test_replaystale.py
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
