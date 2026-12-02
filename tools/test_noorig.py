"""Tests for the BT_NO_ORIG stamp and the refusal to play a stamped exe (issue #1479).

    uv run tools/test_noorig.py
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import noorig

TOOLS = Path(__file__).resolve().parent


class StampTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.exe = self.dir / "TotalA.exe"
        self.exe.write_bytes(b"MZ")

    def tearDown(self):
        self.tmp.cleanup()

    def test_plain_exe_is_played(self):
        self.assertIsNone(noorig.problem(self.exe))
        noorig.refuse(self.exe)

    def test_stamped_exe_is_refused_with_the_message(self):
        noorig.write_stamp(self.dir, True)
        with self.assertRaises(SystemExit) as raised:
            noorig.refuse(self.exe)
        self.assertIn("BT_NO_ORIG", str(raised.exception))
        self.assertIn("Rebuild without BT_NO_ORIG", str(raised.exception))

    def test_a_normal_link_removes_the_stamp(self):
        noorig.write_stamp(self.dir, True)
        noorig.write_stamp(self.dir, False)
        self.assertIsNone(noorig.problem(self.exe))

    def test_reference_check_refuses_before_playing(self):
        noorig.write_stamp(self.dir, True)
        run = subprocess.run([sys.executable, str(TOOLS / "reference.py"), "--check", "--tier", "--exe", str(self.exe)],
                             capture_output=True, text=True, cwd=TOOLS)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("BT_NO_ORIG", run.stderr)


    def refused_by(self, *argv):
        noorig.write_stamp(self.dir, True)
        run = subprocess.run([sys.executable, *argv, "--exe", str(self.exe)], capture_output=True, text=True, cwd=TOOLS)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("BT_NO_ORIG", run.stderr)

    def test_coverage_check_refuses(self):
        self.refused_by(str(TOOLS / "coverage.py"), "--check")

    def test_replay_check_refuses(self):
        self.refused_by(str(TOOLS / "replay.py"), "--check")

    def test_displayreplay_check_refuses(self):
        self.refused_by(str(TOOLS / "displayreplay.py"), "--check")


if __name__ == "__main__":
    unittest.main()
