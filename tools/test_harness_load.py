"""Test that a scenario with a load line reports the load line's error before a decided key's value error.

Plays scenarios on build/modern/TotalA.exe under Wine, so it skips when either is missing.

    uv run tools/test_harness_load.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "build/modern/TotalA.exe"
GAME_DIR = os.environ.get("BT_GAME_DIR", str(Path.home() / ".ta"))
LOAD_ERROR = "cannot be set by a scenario with a load line"


class Plays(unittest.TestCase):
    def play(self, lines: list[str]) -> tuple[int, str]:
        """The exe's exit status and its stderr text for a scenario of `lines`."""
        (ROOT / "build/scratch").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="load-order-", dir=ROOT / "build/scratch") as tmp:
            scenario = Path(tmp) / "order.txt"
            scenario.write_text("\n".join(lines) + "\n")
            cmd = [sys.executable, str(ROOT / "tools/playtest.py"), "--exe", str(EXE), "--testmode", str(scenario),
                   "--game-dir", GAME_DIR, "--testmode-timeout", "120"]
            out = subprocess.run(cmd, capture_output=True, text=True).stdout
            logs = re.search(r"^logs and screenshots: (.+)/$", out, re.M)
            self.assertIsNotNone(logs, out)
            session = ROOT / logs[1]
            try:
                run = next(d for d in session.iterdir() if d.is_dir())
                status = json.loads((run / "result.json").read_text())["exit_codes"][0]
                return status, (run / "wine.log").read_text()
            finally:
                shutil.rmtree(session, ignore_errors=True)


@unittest.skipUnless(EXE.is_file() and shutil.which("wine"), "needs build/modern/TotalA.exe and wine")
class DecidedKeyErrorOrderTest(Plays):
    def check(self, lines: list[str], key: str, line_no: int) -> None:
        status, log = self.play(lines)
        self.assertEqual(status, 2)
        self.assertIn(f"testmode: scenario line {line_no}: {key} {LOAD_ERROR}", log)

    def test_numeric_key_with_a_bad_value(self):
        self.check(["ticks 100", "load save-midgame", "difficulty banana"], "difficulty", 3)

    def test_numeric_key_out_of_range(self):
        self.check(["ticks 100", "load save-midgame", "game_type 9"], "game_type", 3)

    def test_player_key_with_a_bad_value(self):
        self.check(["ticks 100", "load save-midgame", "player0.metal banana"], "player0.metal", 3)

    def test_decided_key_before_the_load_line(self):
        self.check(["ticks 100", "difficulty banana", "load save-midgame"], "difficulty", 2)


@unittest.skipUnless(EXE.is_file() and shutil.which("wine"), "needs build/modern/TotalA.exe and wine")
class ScreenKeyRefusalTest(Plays):
    """The harness refuses what docs/scenario-format.md, section 3.7, and section 4.4 refuse, with status 2."""

    BASE = ["ticks 10", "game_seed 1"]
    LOAD = ["ticks 10", "load save-midgame"]

    def refused(self, lines: list[str], what: str) -> None:
        status, log = self.play(lines)
        self.assertEqual(status, 2, log[-400:])
        self.assertIn(what, log)

    def test_a_size_3_1c_does_not_offer(self):
        self.refused([*self.BASE, "screen 1000 700"], "is not a display mode 3.1c offers")

    def test_a_second_screen_line(self):
        self.refused([*self.BASE, "screen 800 600", "screen 1024 768"], "is a second screen line")

    def test_screen_with_frontend_1(self):
        self.refused([*self.BASE, "frontend 1", "screen 800 600"], "needs frontend 0")

    def test_screen_with_a_load_line(self):
        self.refused([*self.LOAD, "screen 800 600"], "needs no load line")

    def test_a_mouse_outside_the_default_window(self):
        self.refused([*self.BASE, "input 5 mouse move 640 10"], "has a position outside the window")
        self.refused([*self.BASE, "input 5 mouse move 10 480"], "has a position outside the window")

    def test_a_mouse_outside_a_800_by_600_window(self):
        self.refused([*self.BASE, "screen 800 600", "input 5 mouse move 800 10"], "has a position outside the window")
        self.refused([*self.BASE, "screen 800 600", "input 5 mouse move 10 600"], "has a position outside the window")

    def test_a_mouse_outside_the_window_of_a_load_scenario(self):
        self.refused([*self.LOAD, "input 5 mouse move 700 10"], "has a position outside the window")
        self.refused([*self.LOAD, "input 5 mouse move 10 480"], "has a position outside the window")


if __name__ == "__main__":
    unittest.main()
