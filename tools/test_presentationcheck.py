"""Tests for tools/presentationcheck.py: the header and the docs agree, and a kind added to one side is found.

    python3 tools/test_presentationcheck.py
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import presentationcheck

FILES = ("interfaces/presentation.h", "docs/display-log.md", "docs/sound-log.md", "docs/ui-log.md", "docs/commands.md",
         "data/display_items.csv")


class PresentationCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name in FILES:
            (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(presentationcheck.ROOT / name, self.tmp / name)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def edit(self, name, old, new):
        path = self.tmp / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def test_repository_agrees(self):
        self.assertEqual(presentationcheck.check(), [])

    def test_display_kind_without_call(self):
        self.edit("docs/display-log.md", "| `gray` | |", "| `gray2` | |")
        found = presentationcheck.check(self.tmp)
        self.assertIn("display kinds: Gray is in the header and not in the docs", found)
        self.assertIn("display kinds: Gray2 is in the docs and not in the header", found)

    def test_call_without_kind(self):
        self.edit("interfaces/presentation.h", "void (__stdcall* Gray)", "void (__stdcall* Grey)")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_csv_item_not_in_docs(self):
        self.edit("data/display_items.csv", ",lens,", ",lens2,")
        self.assertIn("display_items.csv: lens2 is not a kind of docs/display-log.md", presentationcheck.check(self.tmp))

    def test_sound_kind(self):
        self.edit("docs/sound-log.md", "| `stop_all` |", "| `stop_some` |")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_input_kind(self):
        self.edit("interfaces/presentation.h", "PRESENTATION_INPUT_CHAR = 3", "PRESENTATION_INPUT_CHR = 3")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_command(self):
        self.edit("docs/commands.md", "| `PLAYERS_SET_STORE` |", "| `PLAYERS_SET_STORES` |")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)


if __name__ == "__main__":
    unittest.main()
