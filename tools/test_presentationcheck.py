"""Tests for tools/presentationcheck.py: the header and the docs agree, and a kind added to one side is found.

    python3 tools/test_presentationcheck.py
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import presentationcheck

FILES = ("interfaces/presentation.h", "docs/display-log.md", "docs/sound-log.md", "docs/ui-log.md", "docs/commands.md",
         "docs/scenario-format.md", "data/display_items.csv")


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
        found = presentationcheck.check(self.tmp)
        self.assertIn("display kinds: Grey is in the header and not in the docs", found)
        self.assertIn("display_items.csv: gray has no call in the header", found)

    def test_csv_item_not_in_docs(self):
        self.edit("data/display_items.csv", ",lens,", ",lens2,")
        self.assertIn("display_items.csv: lens2 is not a kind of docs/display-log.md", presentationcheck.check(self.tmp))

    def test_csv_item_without_call(self):
        self.edit("interfaces/presentation.h", "void (__stdcall* Pixel)(", "void (__stdcall* Dot)(")
        found = presentationcheck.check(self.tmp)
        self.assertIn("display_items.csv: pixel has no call in the header", found)

    def test_kind_no_csv_row_draws(self):
        text = (self.tmp / "data/display_items.csv").read_text()
        rows = [r for r in text.splitlines() if ",pixel," not in r]
        (self.tmp / "data/display_items.csv").write_text("\n".join(rows) + "\n")
        self.assertIn("display kinds: pixel is in the docs and no row of display_items.csv draws it", presentationcheck.check(self.tmp))

    def test_frame_call_missing(self):
        self.edit("interfaces/presentation.h", "void (__stdcall* Palette)(", "void (__stdcall* Colours)(")
        found = presentationcheck.check(self.tmp)
        self.assertIn("frame calls: Palette is not in the header", found)
        self.assertIn("display kinds: Colours is in the header and not in the docs", found)

    def test_ui_record_without_call(self):
        self.edit("interfaces/presentation.h", "void (__stdcall* Groupsel)(", "void (__stdcall* Recall)(")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_pause_and_console_are_required(self):
        self.edit("interfaces/presentation.h", "void (__stdcall* Console)(", "void (__stdcall* Chat)(")
        self.assertIn("interface calls: Console is not in the header", presentationcheck.check(self.tmp))

    def test_draw_letter_without_constant(self):
        self.edit("docs/display-log.md", "`v` no outline shadow", "`v` no outline shadow, `w` wet")
        self.assertIn("model draw: w is in the docs and not in the header", presentationcheck.check(self.tmp))

    def test_draw_constant_without_letter(self):
        self.edit("interfaces/presentation.h", "DISPLAY_MODEL_DRAW_NO_ANTI_ALIAS = 2048\n", "DISPLAY_MODEL_DRAW_NO_ANTI_ALIAS = 2048,\n    DISPLAY_MODEL_DRAW_WET = 4096\n")
        self.assertIn("model draw constants: WET is in the header and not in the docs", presentationcheck.check(self.tmp))

    def test_draw_bit_moved(self):
        self.edit("interfaces/presentation.h", "DISPLAY_MODEL_DRAW_MOVING = 2", "DISPLAY_MODEL_DRAW_MOVING = 4")
        self.assertIn("model draw: MOVING is not bit 1", presentationcheck.check(self.tmp))

    def test_cache_letter_and_constant(self):
        self.edit("docs/display-log.md", "`n` the picture is drawn", "`n` the picture is drawn")
        self.edit("interfaces/presentation.h", "DISPLAY_MODEL_CACHE_KEPT = 2", "DISPLAY_MODEL_CACHE_OLD = 2")
        found = presentationcheck.check(self.tmp)
        self.assertIn("model cache constants: KEPT is in the docs and not in the header", found)
        self.assertIn("model cache constants: OLD is in the header and not in the docs", found)

    def test_cache_letter_in_docs(self):
        self.edit("docs/display-log.md", "`-` there is no kept picture", "`-` there is no kept picture, `x` more")
        self.assertIn("model cache: x is in the docs and not in the header", presentationcheck.check(self.tmp))

    def test_formats_of_the_log(self):
        f = presentationcheck
        self.assertEqual([f.format_cache(v) for v in (0, 1, 2)], ["-", "n", "k"])
        self.assertEqual(f.format_draw(0), "-")
        self.assertEqual(f.format_draw(4 | 2 | 8), "mtz")
        self.assertEqual(f.format_draw(1 | 32), "sn")
        self.assertEqual(f.format_draw(255), "smtzunhv")
        self.assertEqual(f.format_draw(256 | 1), "sr")
        self.assertEqual(f.format_draw(1024 | 2048 | 1), "sla")
        self.assertEqual((f.format_key(0, 12), f.format_key(1, 345)), ("12", "f345"))
        self.assertEqual((f.format_units([5, 2, 9]), f.format_units([])), ("2,5,9", "-"))

    def test_sound_kind(self):
        self.edit("docs/sound-log.md", "| `stop_all` |", "| `stop_some` |")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_input_kind(self):
        self.edit("interfaces/presentation.h", "PRESENTATION_INPUT_CHAR = 3", "PRESENTATION_INPUT_CHR = 3")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_command(self):
        self.edit("docs/commands.md", "| `PLAYERS_SET_STORE` |", "| `PLAYERS_SET_STORES` |")
        self.assertEqual(len(presentationcheck.check(self.tmp)), 2)

    def test_setup_key_without_field(self):
        self.edit("docs/scenario-format.md", "`local_player`, then", "`local_player`, `fog`, then")
        self.assertIn("setup log keys: fog is in the docs and not in the header", presentationcheck.check(self.tmp))

    def test_field_without_setup_key(self):
        self.edit("interfaces/presentation.h", "    int losType;\n", "    int losType;\n    int fog;\n")
        self.assertIn("setup log keys: fog is in the header and not in the docs", presentationcheck.check(self.tmp))

    def test_slot_key_without_field(self):
        self.edit("interfaces/presentation.h", "    int energy;\n", "")
        self.assertIn("setup log slot keys: energy is in the docs and not in the header", presentationcheck.check(self.tmp))

    def test_slot_field_without_key(self):
        self.edit("interfaces/presentation.h", "    int team;\n", "    int team;\n    int handicap;\n")
        self.assertIn("setup log slot keys: handicap is in the header and not in the docs", presentationcheck.check(self.tmp))

    def test_controller_value(self):
        self.edit("docs/scenario-format.md", "| `ai` or `human` |", "| `ai`, `human` or `remote` |")
        self.assertIn("controllers: REMOTE is in the docs and not in the header", presentationcheck.check(self.tmp))

    def test_start_positions_constant(self):
        self.edit("interfaces/presentation.h", "PRESENTATION_START_POSITIONS_RANDOM = 1", "PRESENTATION_START_POSITIONS_SHUFFLED = 1")
        found = presentationcheck.check(self.tmp)
        self.assertIn("start positions: RANDOM is in the docs and not in the header", found)

    def test_game_type_value(self):
        self.edit("interfaces/presentation.h", "PRESENTATION_GAME_TYPE_SKIRMISH = 2", "PRESENTATION_GAME_TYPE_SKIRMISH = 4")
        self.assertIn("game types: SKIRMISH is not 2", presentationcheck.check(self.tmp))

    def test_start_match_is_required(self):
        self.edit("interfaces/presentation.h", "int (__stdcall* StartMatch)(", "int (__stdcall* Begin)(")
        self.assertIn("interface calls: StartMatch is not in the header", presentationcheck.check(self.tmp))

    def test_match_event_value(self):
        self.edit("interfaces/presentation.h", "PRESENTATION_MATCH_ENDED = 2", "PRESENTATION_MATCH_ENDED = 3")
        self.assertIn("match events: ENDED is not 2", presentationcheck.check(self.tmp))


if __name__ == "__main__":
    unittest.main()
