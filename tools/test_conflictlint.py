"""Tests for conflictlint.py, on throwaway files.

    uv run tools/test_conflictlint.py
"""

import tempfile
import unittest
from pathlib import Path

import conflictlint

OPEN = "<" * 7 + " HEAD"
MID = "=" * 7
CLOSE = ">" * 7 + " other"


class ConflictLintTest(unittest.TestCase):
    def test_all_three_markers_are_found_with_their_lines(self):
        text = "a\n%s\nb\n%s\nc\n%s\n" % (OPEN, MID, CLOSE)
        self.assertEqual(conflictlint.markers(text), [(2, OPEN), (4, MID), (6, CLOSE)])

    def test_lookalikes_are_not_markers(self):
        text = " %s\n%s \n%s\n%s\n" % (OPEN, MID, "=" * 8, "<" * 7)
        self.assertEqual(conflictlint.markers(text), [])

    def test_scan_names_the_file_and_line_and_skips_binaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bad.md").write_text("x\n%s\n" % OPEN)
            (root / "ok.md").write_text("fine\n")
            (root / "blob.bin").write_bytes(b"\0\n" + OPEN.encode() + b"\n")
            out = conflictlint.scan(root, ["bad.md", "ok.md", "blob.bin", "gone.md"])
            self.assertEqual(out, ["bad.md:2: conflict marker %r" % OPEN])

    def test_refuse_markers_exits_on_a_marked_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad, ok = Path(tmp) / "bad.md", Path(tmp) / "ok.md"
            bad.write_text("%s\n" % MID)
            ok.write_text("fine\n")
            with self.assertRaises(SystemExit) as cm:
                conflictlint.refuse_markers(bad)
            self.assertIn("bad.md:1", str(cm.exception))
            conflictlint.refuse_markers(ok)

    def test_the_tree_holds_no_markers(self):
        self.assertEqual(conflictlint.scan(), [])


if __name__ == "__main__":
    unittest.main()
