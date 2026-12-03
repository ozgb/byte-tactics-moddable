"""Tests of tools/presentationgate.py.

    uv run tools/test_presentationgate.py   # the comparison tests, and the native proof when the engine hosts a recording

The comparison tests need no engine: synthetic lists, and the stored data of reference/. The engine tests are the issue's
native proof: the host fed the native run's own output is equal in every scope, and an echo, a dropped draw and a reordered
draw each differ.
"""

from __future__ import annotations

import lzma
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import displaylog
import presentationgate as gate
import presentationrec
import tracediff

BUILD = gate.ROOT / "build" / "modern"
PLAYTEST = (gate.ROOT / "tools" / "playtest.py").read_text()
ENGINE = (BUILD / "TotalA.exe").exists() and bool(shutil.which("wine")) and "--testpresent" in PLAYTEST and "--testfeed" in PLAYTEST
GAME_DIR = os.environ.get("BT_GAME_DIR", str(Path.home() / ".ta"))
TINY = "display-tab-menu"
MENUS = "frontend-skirmish"
CHAT = "ui-click-select"

SYNTHETIC = "\n".join([
    "bt-display 1.2",
    "frame 1 0 0 aa",
    "clear screen 0 0 640 480 0",
    "cursor - - -",
    "frame 2 1 1 aa",
    "fill screen 200 100 300 200 5",
    "fill screen 250 150 350 250 6",
    "fill screen 0 40 100 80 7",
    "cursor - - -",
    "",
])
VIEWS = {1: False, 2: True}


def stored_list(name: str) -> str:
    return lzma.decompress((gate.DISPLAYLISTS / f"{name}.txt.xz").read_bytes()).decode("latin-1")


def stored_views(name: str) -> dict[int, bool]:
    return gate.view_flags(presentationrec.load(gate.PRESENTATIONS / name / "presentation.bin.xz"))


def first_frame_with(text: str, scope: str, views: dict[int, bool], minimum: int = 3) -> displaylog.Frame:
    for frame in displaylog.parse_layered(text):
        if frame.number > 1 and len(gate.split_scopes(frame, views[frame.number])[scope]) >= minimum:
            return frame
    raise AssertionError(f"no frame with {minimum} {scope} items")


class ScopeRule(unittest.TestCase):
    def test_synthetic_split(self) -> None:
        frames = displaylog.parse_layered(SYNTHETIC)
        self.assertEqual(len(gate.split_scopes(frames[0], False)["frontend"]), 1)
        scopes = gate.split_scopes(frames[1], True)
        self.assertEqual([i.line for i in scopes["battle"]], ["fill screen 200 100 300 200 5", "fill screen 250 150 350 250 6"])
        self.assertEqual([i.line for i in scopes["interface"]], ["fill screen 0 40 100 80 7"])
        self.assertEqual(scopes["frontend"], [])

    def test_version_1_recording_is_refused(self) -> None:
        old = b"BTPR" + bytes([1, 0, 0, 0]) + bytes(8)
        with self.assertRaisesRegex(gate.Error, "version 1, not 3"):
            gate.view_flags(old)

    def test_empty_scope_has_the_empty_digest(self) -> None:
        digests = gate.scope_digests(displaylog.parse_layered(SYNTHETIC)[1], True)
        self.assertEqual(digests["frontend"], ("0", gate.EMPTY_DIGEST, gate.EMPTY_DIGEST))
        self.assertEqual(digests["battle"][0], "2")

    def test_stored_scopes_are_made_from_stored_lists(self) -> None:
        for name in (TINY, CHAT):
            text = stored_list(name)
            made, _ = gate.parse_scopes(gate.scopes_from_list(text, stored_views(name)))
            stored, _ = gate.parse_scopes(gate.load_stored(name).scopes)
            by_number = {row.number: row for row in stored}
            self.assertTrue(made)
            for row in made:
                for scope in gate.DIGEST_SCOPES:
                    self.assertEqual(by_number[row.number].digests[scope], row.digests[scope], f"{name} frame {row.number} {scope}")


class CursorRestore(unittest.TestCase):
    LIST = "\n".join([
        "bt-display 1.2",
        "frame 3 0 0 aa",
        "pixels bitmaps\\a.PCX 0 0 4 4 @bitmaps\\a.PCX:4x4:11",
        "cursor anims/cursors.gaf:cursornormal 5 6",
        "frame 4 0 0 aa",
        "picture @screen:10x20:22 0 0 0 00",
        "pixels screen 5 6 15 26 @screen:10x20:22",
        "pixels bitmaps\\a.PCX 0 0 4 4 @bitmaps\\a.PCX:4x4:11",
        "fill screen 0 0 4 4 1",
        "pixels screen 0 0 4 4 @screen:4x4:33",
        "cursor anims/cursors.gaf:cursornormal 5 6",
        "frame 5 0 0 aa",
        "pixels screen 0 0 4 4 @screen:4x4:33",
        "pixels screen 5 6 15 26 @screen:10x20:22",
        "pixels screen 5 6 15 26 @screen:10x20:22",
        "cursor anims/cursors.gaf:cursornormal 5 6",
        "",
    ])

    def test_only_the_item_of_the_previous_cursor_box_is_dropped(self) -> None:
        text, dropped = gate.drop_cursor_restores(self.LIST)
        self.assertEqual(dropped, 2)
        lines = text.split("\n")
        self.assertEqual(lines.count("pixels screen 5 6 15 26 @screen:10x20:22"), 1)
        self.assertEqual(lines.count("pixels screen 0 0 4 4 @screen:4x4:33"), 2)
        self.assertEqual(len(lines), len(self.LIST.split("\n")) - 2)

    def test_a_leading_item_that_is_not_the_restore_stays(self) -> None:
        text, dropped = gate.drop_cursor_restores(self.LIST.replace("pixels screen 5 6 15 26", "pixels screen 5 7 15 27"))
        self.assertEqual(dropped, 0)
        self.assertEqual(text, self.LIST.replace("pixels screen 5 6 15 26", "pixels screen 5 7 15 27"))


class Comparison(unittest.TestCase):
    def scopes(self, text: str = SYNTHETIC) -> str:
        return gate.scopes_from_list(text, VIEWS)

    def test_equal(self) -> None:
        for scope in gate.SCOPES:
            self.assertIsNone(gate.compare_scopes(self.scopes(), self.scopes(), scope))

    def test_dropped_draw_is_a_battle_difference_at_its_frame(self) -> None:
        got = self.scopes(gate.drop_item(SYNTHETIC, 2, 0))
        diff = gate.compare_scopes(self.scopes(), got, "battle")
        assert diff is not None
        self.assertEqual((diff.frame, diff.tick, diff.item), (2, 1, "count"))
        self.assertIsNone(gate.compare_scopes(self.scopes(), got, "frontend"))
        self.assertIsNone(gate.compare_scopes(self.scopes(), got, "sound"))
        self.assertIn("frame 2, tick 1, item count", str(diff))

    def test_dropped_interface_draw(self) -> None:
        got = self.scopes(gate.drop_item(SYNTHETIC, 2, 2))
        self.assertIsNone(gate.compare_scopes(self.scopes(), got, "battle"))
        diff = gate.compare_scopes(self.scopes(), got, "interface")
        assert diff is not None
        self.assertEqual((diff.frame, diff.item), (2, "count"))

    def test_reordered_dependent_draws(self) -> None:
        frame = displaylog.parse_layered(SYNTHETIC)[1]
        pair = gate.dependent_pair(frame)
        self.assertEqual(pair, (0, 1))
        got = self.scopes(gate.swap_items(SYNTHETIC, 2, *pair))
        diff = gate.compare_scopes(self.scopes(), got, "battle")
        assert diff is not None
        self.assertEqual((diff.frame, diff.item), (2, "ordered"))
        self.assertIsNone(gate.compare_scopes(self.scopes(), got, "interface"))

    def test_independent_swap_changes_only_ordered(self) -> None:
        text = gate.swap_items(SYNTHETIC.replace("fill screen 250 150 350 250 6", "fill screen 400 300 500 400 6"), 2, 0, 1)
        base = SYNTHETIC.replace("fill screen 250 150 350 250 6", "fill screen 400 300 500 400 6")
        diff = gate.compare_scopes(self.scopes(base), self.scopes(text), "battle")
        assert diff is not None
        self.assertEqual(diff.item, "ordered")

    def test_missing_frame_and_tick(self) -> None:
        short = "\n".join(self.scopes().splitlines()[:2]) + "\n"
        diff = gate.compare_scopes(self.scopes(), short, "battle")
        assert diff is not None
        self.assertEqual((diff.frame, diff.item), (2, "frame"))
        moved = self.scopes().replace("2 1 ", "2 2 ", 1)
        diff = gate.compare_scopes(self.scopes(), moved, "interface")
        assert diff is not None
        self.assertEqual(diff.item, "frame")

    def test_sound_columns_and_tail(self) -> None:
        stored = gate.scopes_from_list(SYNTHETIC, VIEWS, {2: ("1", "00000000000000ff")})
        got = gate.scopes_from_list(SYNTHETIC, VIEWS, {2: ("1", "00000000000000fe")})
        diff = gate.compare_scopes(stored, got, "sound")
        assert diff is not None
        self.assertEqual((diff.frame, diff.item), (2, "digest"))
        self.assertIsNone(gate.compare_scopes(stored, got, "battle"))
        tail = gate.scopes_from_list(SYNTHETIC, VIEWS, tail=("1", "00000000000000ff"))
        diff = gate.compare_scopes(self.scopes(), tail, "sound")
        assert diff is not None
        self.assertEqual(diff.item, "tail")

    def test_text_logs_name_line_tick_and_frame(self) -> None:
        rows, _ = gate.parse_scopes(self.scopes())
        stored = "bt-ui 2\n1 view 1\n"
        self.assertIsNone(gate.compare_text_logs(stored, stored, "ui", rows))
        diff = gate.compare_text_logs(stored, "bt-ui 2\n1 view 2\n", "ui", rows)
        assert diff is not None
        self.assertEqual((diff.frame, diff.tick, diff.item), (2, 1, "line 2"))
        diff = gate.compare_text_logs(stored, stored + "5 select 1\n", "ui", rows)
        assert diff is not None
        self.assertIn("only the got log has it", diff.what)
        self.assertEqual(diff.tick, 5)

    def test_display_digest(self) -> None:
        a = displaylog.digest_text(SYNTHETIC)
        self.assertIsNone(gate.compare_display(a, a))
        diff = gate.compare_display(a, displaylog.digest_text(gate.drop_item(SYNTHETIC, 2, 0)))
        assert diff is not None
        self.assertEqual((diff.frame, diff.tick), (2, 1))

    def test_judge_reports_each_scope(self) -> None:
        stored = gate.Stored(self.scopes(), "bt-sound 1\n", "bt-ui 2\n", None, displaylog.digest_text(SYNTHETIC))
        got = {gate.SCOPES_FILE: self.scopes(), gate.SOUND_FILE: "bt-sound 1\n", gate.UI_FILE: "bt-ui 2\n",
               gate.DISPLAY_FILE: displaylog.digest_text(SYNTHETIC)}
        result = gate.judge(stored, got)
        self.assertEqual(set(result), {*gate.SCOPES, "display"})
        self.assertTrue(all(v is None for v in result.values()))
        got[gate.UI_FILE] = "bt-ui 2\n3 select 1\n"
        result = gate.judge(stored, got)
        self.assertIsInstance(result["interface"], gate.Difference)
        self.assertEqual(gate.render(result["battle"]), "equal")
        self.assertTrue(gate.render(result["interface"]).startswith("differs: "))


class Stamps(unittest.TestCase):
    def setUp(self) -> None:
        self.scopes = gate.scopes_from_list(SYNTHETIC.replace("frame 2 1 1 aa", "frame 2 10 1 aa"), VIEWS)

    def got(self, ui_stamp: int | None = None, sound_stamp: int | None = None) -> dict[str, str]:
        ui = "bt-ui 2\n" + (f"{ui_stamp} input mouse move 1 2\n" if ui_stamp is not None else "")
        sound = "bt-sound 1\n" + (f"{sound_stamp} play A 0 - - -\n" if sound_stamp is not None else "")
        return {gate.SCOPES_FILE: self.scopes, gate.UI_FILE: ui, gate.SOUND_FILE: sound}

    def judged(self, stored_stamp: int, got_stamp: int, scope: str) -> gate.Difference | None | str:
        sounds = scope == "sound"
        scopes = gate.scopes_from_list(SYNTHETIC.replace("frame 2 1 1 aa", "frame 2 10 1 aa"), VIEWS,
                                       {2: ("1", "00000000000000ff" if stored_stamp else "00000000000000fe")} if sounds else None)
        stored = gate.Stored(scopes, f"bt-sound 1\n{stored_stamp} play A 0 - - -\n" if sounds else None,
                             f"bt-ui 2\n{stored_stamp} input mouse move 1 2\n" if not sounds else None, None, None)
        got = {gate.SCOPES_FILE: scopes}
        if sounds:
            got[gate.SOUND_FILE] = f"bt-sound 1\n{got_stamp} play A 0 - - -\n"
        else:
            got[gate.UI_FILE] = f"bt-ui 2\n{got_stamp} input mouse move 1 2\n"
        return gate.judge(stored, got, (scope,), display=False)[scope]

    def test_input_stamp_is_the_frame_tick_or_the_one_before(self) -> None:
        for stored, got in ((10, 10), (9, 10), (10, 9), (0, 0)):
            self.assertIsNone(self.judged(stored, got, "interface"), (stored, got))
        for stored, got in ((10, 60), (60, 10), (8, 10), (10, 11), (5, 6)):
            self.assertIsInstance(self.judged(stored, got, "interface"), gate.Difference, (stored, got))

    def test_sound_stamp_is_the_frame_tick_or_the_one_before_and_sh_is_not_compared(self) -> None:
        for stored, got in ((10, 10), (9, 10)):
            self.assertIsNone(self.judged(stored, got, "sound"), (stored, got))
        for stored, got in ((10, 60), (8, 10)):
            self.assertIsInstance(self.judged(stored, got, "sound"), gate.Difference, (stored, got))

    def test_sound_count_still_compared(self) -> None:
        stored = gate.scopes_from_list(SYNTHETIC, VIEWS, {2: ("1", "00000000000000ff")})
        got = gate.scopes_from_list(SYNTHETIC, VIEWS, {2: ("2", "00000000000000ff")})
        diff = gate.compare_scopes(stored, got, "sound", sound_digest=False)
        assert diff is not None
        self.assertEqual(diff.item, "count")

    def test_a_missing_stored_log_is_a_difference(self) -> None:
        got = self.got()
        for scope, stored in (("interface", gate.Stored(self.scopes, "bt-sound 1\n", None, None, None)),
                              ("sound", gate.Stored(self.scopes, None, "bt-ui 2\n", None, None))):
            result = gate.judge(stored, got, (scope,), display=False)[scope]
            self.assertIsInstance(result, gate.Difference, scope)

    def test_a_recording_with_no_frames_is_a_difference(self) -> None:
        empty = f"{gate.SCOPES_HEADER}\ntail 0 {gate.EMPTY_DIGEST}\n"
        stored = gate.Stored(empty, "bt-sound 1\n", "bt-ui 2\n1 view 1\n", None, None)
        got = {gate.SCOPES_FILE: empty, gate.UI_FILE: "bt-ui 2\n", gate.SOUND_FILE: "bt-sound 1\n"}
        result = gate.judge(stored, got, display=False)
        for scope in gate.SCOPES:
            self.assertIsInstance(result[scope], gate.Difference, scope)

    def test_an_empty_run_fails(self) -> None:
        ok, lines = gate.check(Path("TotalA.exe"), None, [], gate.SCOPES, True, None)
        self.assertFalse(ok)
        self.assertIn("no scenario was compared", lines[-1])


class LeftOut(unittest.TestCase):
    """The requests a frame-driven module cannot make are left out by rule, and counted."""

    @staticmethod
    def scopes(counts: list[tuple[int, int]], tail: int = 0) -> str:
        rows = [f"{n} {tick} " + " ".join(["0"] * 9) + f" {count} {gate.EMPTY_DIGEST}" for n, (tick, count) in enumerate(counts, 1)]
        return "\n".join([gate.SCOPES_HEADER, *rows, f"tail {tail} {gate.EMPTY_DIGEST}"]) + "\n"

    @staticmethod
    def sound(*lines: str) -> str:
        return "\n".join(["bt-sound 1", *lines]) + "\n"

    def judged(self, stored: gate.Stored, got_scopes: str, got_sound: str) -> gate.Difference | None | str:
        got = {gate.SCOPES_FILE: got_scopes, gate.SOUND_FILE: got_sound}
        return gate.judge(stored, got, ("sound",), display=False)["sound"]

    def test_the_tail_is_left_out_and_counted(self) -> None:
        stored = gate.Stored(self.scopes([(0, 0), (5, 1)], tail=2), self.sound("5 play A", "6 play B", "6 play C"), None, None, None)
        got_scopes, got_sound = self.scopes([(0, 0), (5, 1)]), self.sound("5 play A")
        self.assertEqual(self.judged(stored, got_scopes, got_sound), "2 tail requests left out")
        self.assertIsInstance(self.judged(stored, got_scopes, self.sound("5 play X")), gate.Difference)

    def test_a_request_of_a_frame_is_not_a_tail_request(self) -> None:
        stored = gate.Stored(self.scopes([(0, 0), (5, 1)], tail=1), self.sound("5 play A", "6 play B"), None, None, None)
        got_scopes = self.scopes([(0, 0), (5, 0)])
        self.assertIsInstance(self.judged(stored, got_scopes, self.sound()), gate.Difference)

    def test_a_scripted_stockpile_qbuild_sound_is_left_out(self) -> None:
        scenario = "order 20 0:ARMSILO:1 qbuild MAKENUKE 1\n"
        stored = gate.Stored(self.scopes([(0, 0), (20, 2)]), self.sound("20 play ADDBUILD -585", "20 play OTHER"), None, None, None,
                             scenario=scenario)
        result = self.judged(stored, self.scopes([(0, 0), (20, 1)]), self.sound("20 play OTHER"))
        self.assertEqual(result, "1 scripted qbuild request left out")

    def test_a_qbuild_of_another_player_is_left_out_and_the_viewers_is_not(self) -> None:
        scenario = "local_player 0\norder 20 0:ARMLAB:1 qbuild ARMCK\norder 20 1:CORLAB:1 qbuild CORCK\n"
        stored = gate.Stored(self.scopes([(0, 0), (20, 2)]), self.sound("20 play ADDBUILD -585", "20 play ADDBUILD -585"), None, None,
                             None, scenario=scenario)
        self.assertEqual(self.judged(stored, self.scopes([(0, 0), (20, 1)]), self.sound("20 play ADDBUILD -585")),
                         "1 scripted qbuild request left out")
        self.assertIsInstance(self.judged(stored, self.scopes([(0, 0), (20, 0)]), self.sound()), gate.Difference)

    def test_a_host_sound_at_a_left_out_qbuild_tick_differs(self) -> None:
        scenario = "order 20 0:ARMSILO:1 qbuild MAKENUKE 1\n"
        stored = gate.Stored(self.scopes([(0, 0), (20, 1)]), self.sound("20 play ADDBUILD -585"), None, None, None, scenario=scenario)
        self.assertEqual(self.judged(stored, self.scopes([(0, 0), (20, 0)]), self.sound()), "1 scripted qbuild request left out")
        extra = self.judged(stored, self.scopes([(0, 0), (20, 1)]), self.sound("20 play ADDBUILD -585"))
        self.assertIsInstance(extra, gate.Difference)

    def test_a_native_feed_compares_the_scripted_qbuild_sounds(self) -> None:
        scenario = "order 20 0:ARMSILO:1 qbuild MAKENUKE 1\n"
        stored = gate.Stored(self.scopes([(0, 0), (20, 1)]), self.sound("20 play ADDBUILD -585"), None, None, None, scenario=scenario)
        got = {gate.SCOPES_FILE: stored.scopes, gate.SOUND_FILE: stored.sound or ""}
        self.assertIsNone(gate.judge(stored, got, ("sound",), display=False, native=True)["sound"])
        missing = {gate.SCOPES_FILE: self.scopes([(0, 0), (20, 0)]), gate.SOUND_FILE: self.sound()}
        self.assertIsInstance(gate.judge(stored, missing, ("sound",), display=False, native=True)["sound"], gate.Difference)

    def test_only_as_many_as_the_orders_and_only_the_ordered_tick(self) -> None:
        scenario = "order 20 0:ARMSILO:1 qbuild MAKENUKE 1\n"
        stored = gate.Stored(self.scopes([(0, 0), (20, 2), (30, 1)]), self.sound(
            "20 play ADDBUILD -585", "20 play ADDBUILD -585", "30 play ADDBUILD -585"), None, None, None, scenario=scenario)
        two = self.judged(stored, self.scopes([(0, 0), (20, 0), (30, 0)]), self.sound())
        assert isinstance(two, gate.Difference)
        self.assertEqual(two.tick, 20)

    def test_a_viewers_unit_qbuild_sound_missing_from_the_host_differs(self) -> None:
        scenario = "order 610 0:ARMLAB:1 qbuild ARMPW 2\n"
        lines = self.sound("610 play ADDBUILD -585")
        stored = gate.Stored(self.scopes([(0, 0), (610, 1)]), lines, None, None, None, scenario=scenario)
        self.assertIsNone(self.judged(stored, stored.scopes, lines))
        self.assertIsInstance(self.judged(stored, self.scopes([(0, 0), (610, 0)]), self.sound()), gate.Difference)

    def test_orders_factory_without_its_add_build_differs(self) -> None:
        stored = gate.load_stored("orders-factory")
        rows, _ = gate.parse_scopes(stored.scopes)
        groups, _ = gate.sound_groups(stored.scopes, gate.accounted_sounds(stored.sound or "", stored.scopes)) or ([], [])
        groups = [[line for line in group if not line.startswith("610 play ADDBUILD")] for group in groups]
        scopes, sound = gate.regroup(stored.scopes, stored.sound or "", groups)
        self.assertEqual(len(rows), len(groups))
        result = gate.judge(stored, {gate.SCOPES_FILE: scopes, gate.SOUND_FILE: sound}, ("sound",), display=False)["sound"]
        self.assertIsInstance(result, gate.Difference)

    def test_the_harness_stop_all_of_a_menus_run_is_left_out(self) -> None:
        stored = gate.Stored(self.scopes([(0, 0), (0, 0), (0, 0)]), self.sound(), None, None, None, scenario="frontend 1\n")
        got_scopes, got_sound = self.scopes([(0, 0), (0, 1), (0, 0)]), self.sound("0 stop_all - - - - -")
        self.assertEqual(self.judged(stored, got_scopes, got_sound), "1 harness-made request left out")
        scenario_run = gate.Stored(stored.scopes, stored.sound, None, None, None, scenario="ticks 5\n")
        self.assertIsInstance(self.judged(scenario_run, got_scopes, got_sound), gate.Difference)

    def test_a_scenario_run_stop_all_is_compared(self) -> None:
        stored = gate.Stored(self.scopes([(0, 0), (0, 1)]), self.sound("0 stop_all - - - - -"), None, None, None, scenario="ticks 5\n")
        self.assertIsNone(self.judged(stored, stored.scopes, stored.sound or ""))
        self.assertIsInstance(self.judged(stored, self.scopes([(0, 0), (0, 0)]), self.sound()), gate.Difference)

    def test_every_stored_scenario_is_equal_with_itself_but_for_the_tail(self) -> None:
        for name in ("orders-factory", "orders-air", "units-transport", "frontend-skirmish", "console-iwin"):
            stored = gate.load_stored(name)
            result = gate.judge(stored, {gate.SCOPES_FILE: stored.scopes, gate.SOUND_FILE: stored.sound or ""}, ("sound",), display=False)
            self.assertIn(result["sound"], (None, "1 tail request left out"), name)


class StoredData(unittest.TestCase):
    def test_every_recording_has_scopes_and_lists_its_scopes(self) -> None:
        names = gate.recorded()
        self.assertGreater(len(names), 100)
        lines = gate.list_scopes([TINY, "frontend-skirmish"])
        self.assertTrue(lines[0].startswith(f"{TINY}: "))
        self.assertRegex(lines[1], r"frontend [1-9]")

    def test_stored_outputs_compare_equal_with_themselves(self) -> None:
        stored = gate.load_stored(CHAT)
        got = {gate.SCOPES_FILE: stored.scopes, gate.SOUND_FILE: stored.sound or "", gate.UI_FILE: stored.ui or "",
               gate.DISPLAY_FILE: stored.display or ""}
        for scope, value in gate.judge(stored, got, ("battle", "frontend", "sound")).items():
            self.assertIsNone(value, scope)


    def test_every_stored_sh_is_the_bytewise_fnv_of_its_frames_sound_lines(self) -> None:
        checked = 0
        for name in gate.recorded():
            sounds = gate.SOUNDS / f"{name}.txt"
            if not sounds.is_file():
                continue
            rows, tail = gate.parse_scopes(gate.load_stored(name).scopes)
            lines = sounds.read_text().splitlines()[1:]
            at = 0
            for row in rows:
                count = int(row.sound[0])
                self.assertEqual(gate.sound_hash(lines[at:at + count]), row.sound[1], f"{name} frame {row.number}")
                at += count
            if tail is not None:
                self.assertEqual(gate.sound_hash(lines[at:at + int(tail[0])]), tail[1], f"{name} tail")
            checked += 1
        self.assertGreater(checked, 100)

    def test_sh_is_not_hb(self) -> None:
        lines = ["0 stop_all - - - - -"]
        self.assertEqual(gate.sound_hash(lines), "aafd3a456b96f7b4")
        self.assertEqual(gate.sound_hash([]), gate.EMPTY_DIGEST)
        self.assertNotEqual(gate.sound_hash(lines), gate.hash_lines(lines))

    def test_the_setup_digest_and_its_difference(self) -> None:
        setup = gate.load_stored("frontend-skirmish").setup
        assert setup is not None
        self.assertEqual(len(gate.setup_digest(setup)), 8)
        self.assertEqual(gate.setup_digest(setup), gate.setup_digest(setup.replace("\n", "\r\n")))
        self.assertIsNone(gate.setup_difference(setup, setup))
        self.assertIsNone(gate.setup_difference(setup, None))
        difference = gate.setup_difference(setup, setup.replace("los_type 0", "los_type 1"))
        assert difference is not None
        self.assertEqual(difference.item, "setup line 3")
        stored = gate.load_stored("frontend-skirmish")
        got = {gate.SCOPES_FILE: stored.scopes, gate.SETUP_FILE: setup.replace("player_slots 4", "player_slots 3")}
        result = gate.judge(stored, got, ("frontend",), display=False)
        self.assertIsInstance(result["frontend"], gate.Difference)

    def test_the_host_is_given_the_setup_digest_and_not_the_setup(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            recording = gate.unpack_recording("frontend-skirmish", Path(scratch))
            setup = gate.load_stored("frontend-skirmish").setup
            files = gate.host_inputs(recording, None, setup)
            self.assertEqual(sorted(files), [gate.HOSTED, gate.HOSTED_SETUP])
            self.assertEqual(files[gate.HOSTED_SETUP].read_text(), gate.setup_digest(setup or "") + "\n")
            self.assertEqual(gate.forbidden_inputs(files), [])


class Echo(unittest.TestCase):
    def test_echo_of_the_stored_outputs_differs(self) -> None:
        stored = gate.load_stored(CHAT)
        text = stored_list(CHAT)
        rows, _ = gate.parse_scopes(stored.scopes)
        listed = len(displaylog.parse_list(text))
        self.assertLess(listed, len(rows))
        echoed = gate.scopes_from_list(text, stored_views(CHAT))
        diff = gate.compare_scopes(stored.scopes, echoed, "battle")
        assert diff is not None
        self.assertEqual(diff.item, "frame")
        self.assertEqual(diff.frame, listed + 1)
        digest = gate.compare_display(stored.display or "", displaylog.digest_text(text))
        assert digest is not None

    def test_stored_outputs_are_never_put_in_the_host_copy(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            where = Path(scratch)
            recording = gate.unpack_recording(CHAT, where)
            self.assertEqual(gate.host_inputs(recording), {gate.HOSTED: recording})
            self.assertEqual(gate.forbidden_inputs(gate.host_inputs(recording)), [])
            for stored in (gate.SOUNDS / f"{CHAT}.txt", gate.UI / f"{CHAT}.txt", gate.DISPLAY / f"{CHAT}.txt"):
                self.assertEqual(gate.forbidden_inputs({"x.txt": stored}), ["x.txt"])
                copy = where / "copy.txt"
                copy.write_bytes(stored.read_bytes())
                self.assertEqual(gate.forbidden_inputs({"x.txt": copy}), ["x.txt"])
                crlf = where / "crlf.txt"
                crlf.write_bytes(stored.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                self.assertEqual(gate.forbidden_inputs({"x.txt": crlf}), ["x.txt"])
            unpacked = where / "list.txt"
            unpacked.write_bytes(stored_list(CHAT).encode("latin-1"))
            self.assertEqual(gate.forbidden_inputs({gate.LIST_FILE: unpacked}), [gate.LIST_FILE])
            with self.assertRaises(gate.Error):
                gate.assert_clean(gate.host_inputs(recording), [unpacked])

    def test_a_scenario_that_loads_a_save_gets_its_save_in_the_host_copy(self) -> None:
        put: dict[str, Path] = {}

        def played(exe, scenario, game_dir, dump, timeout=None, **kw):
            if kw.get("collect") == tracediff.SAVE_FILES:
                run = Path(tempfile.mkdtemp(prefix="saver-", dir=gate.scratch_root())) / "run"
                for name in tracediff.SAVE_FILES:
                    (run / name).parent.mkdir(parents=True, exist_ok=True)
                    (run / name).write_bytes(b"save " + name.encode())
                return run
            raise AssertionError("the host run is replaced")

        def host(exe, scenario, game_dir, files, feed=None, module=None):
            put.update({name: path.read_bytes() for name, path in files.items() if name.startswith("savegame/")})
            gate.assert_clean(files)
            return {}

        def unpacked(name, where):
            (where / gate.RECORDING).write_bytes(b"recording")
            return where / gate.RECORDING

        stored = gate.Stored(scopes="", sound=None, ui=None, commands=None, display=None)
        with mock.patch.object(tracediff, "play", played), mock.patch.object(gate, "host_run", host), \
                mock.patch.object(gate, "load_stored", lambda name: stored), \
                mock.patch.object(gate, "judge", lambda *args, **kw: {}), \
                mock.patch.object(gate, "unpack_recording", unpacked), tempfile.TemporaryDirectory() as scratch:
            module = Path(scratch) / "m.wasm"
            module.write_bytes(b"\0asm module")
            gate.check_scenario(Path("TotalA.exe"), "load-midgame", None, gate.SCOPES, False, module)
        self.assertEqual(sorted(put), sorted(tracediff.SAVE_FILES))

    def test_a_saver_failure_keeps_its_exit_reason_and_logs_line(self) -> None:
        error = gate.SaverError("load-midgame: load save-midgame: save-midgame failed: playtest.py failed for TotalA.exe (exit 1):\n"
                                "1 run(s), 1 at a time, in build/playtest/x\n"
                                "FAIL  save-midgame-modern (0:04) line 2 (waitexit 900): the game exited with code 2\n"
                                "\n| run | scenario |\n\nlogs and screenshots: build/playtest/x/\n")
        self.assertEqual(gate.saver_text(error),
                         "load-midgame: load save-midgame: save-midgame failed: playtest.py failed for TotalA.exe (exit 1):; "
                         "FAIL  save-midgame-modern (0:04) line 2 (waitexit 900): the game exited with code 2; "
                         "logs and screenshots: build/playtest/x/")
        self.assertEqual(gate.saver_text(gate.SaverError("one line")), "one line")
        self.assertEqual(gate.saver_text(gate.SaverError("x failed:\nERROR save-midgame-modern (0:00) OSError: no exe\n")),
                         "x failed:; ERROR save-midgame-modern (0:00) OSError: no exe")

    def test_a_failing_saver_fails_its_scenario_and_not_the_request(self) -> None:
        def played(exe, scenario, game_dir, dump, timeout=None, **kw):
            raise tracediff.Error("the saver crashed")

        def host(exe, scenario, game_dir, files, feed=None, module=None):
            return {}

        stored = gate.Stored(scopes="", sound=None, ui=None, commands=None, display=None)

        def unpacked(name, where):
            (where / gate.RECORDING).write_bytes(b"recording")
            return where / gate.RECORDING

        with mock.patch.object(tracediff, "play", played), mock.patch.object(gate, "host_run", host), \
                mock.patch.object(gate, "load_stored", lambda name: stored), \
                mock.patch.object(gate, "judge", lambda *args, **kw: {"battle": None}), \
                mock.patch.object(gate, "unpack_recording", unpacked), tempfile.TemporaryDirectory() as scratch:
            module = Path(scratch) / "m.wasm"
            module.write_bytes(b"\0asm module")
            results = gate.check_results(Path("TotalA.exe"), None, ["load-midgame", "combat-deaths"], ("battle",), False, module)
            ok, lines = gate.report(["load-midgame", "combat-deaths"], results)
            alone = gate.check_results(Path("TotalA.exe"), None, ["load-midgame"], ("battle",), False, module)
        self.assertEqual(results["combat-deaths"], {"battle": None})
        failed = results["load-midgame"]
        assert isinstance(failed, gate.RunError)
        self.assertIsNone(failed.refusal)
        for part in ("load-midgame", "save-midgame", "the saver crashed"):
            self.assertIn(part, failed.text)
        self.assertFalse(ok)
        self.assertTrue(lines[0].startswith("load-midgame: error (load-midgame: load save-midgame: "))
        got = gate.result_json(["load-midgame", "combat-deaths"], results)
        self.assertEqual((got["verdict"], got["scopes"], [f["scenario"] for f in got["failed"]]),
                         ("differs", {"battle": "equal"}, ["load-midgame"]))
        self.assertEqual(gate.result_json(["load-midgame"], alone),
                         {"format": 1, "error": "no scenario ran to its end", "reason": "no-run"})


class StoredFaults(unittest.TestCase):
    def test_dropped_and_reordered_draw_on_stored_data(self) -> None:
        views = stored_views(TINY)
        text = stored_list(TINY)
        want = gate.scopes_from_list(text, views)
        frame = first_frame_with(text, "battle", views)
        number = frame.number
        index = frame.items.index(gate.split_scopes(frame, views[number])["battle"][0])
        dropped = gate.scopes_from_list(gate.drop_item(text, number, index), views)
        diff = gate.compare_scopes(want, dropped, "battle")
        assert diff is not None
        self.assertEqual(diff.frame, number)
        pair = gate.dependent_pair(frame)
        assert pair is not None
        swapped = gate.scopes_from_list(gate.swap_items(text, number, *pair), views)
        found = [gate.compare_scopes(want, swapped, scope) for scope in gate.DIGEST_SCOPES]
        diffs = [d for d in found if d is not None]
        self.assertTrue(diffs)
        self.assertTrue(all(d.frame == number and d.item in ("ordered", "set") for d in diffs))


@unittest.skipUnless(ENGINE, "needs the modern build, wine and a host with -testpresent and -testfeed")
class NativeProof(unittest.TestCase):
    def run_scenario(self, scopes: tuple[str, ...] = gate.SCOPES, mutate=None) -> dict:
        return gate.check_scenario(BUILD / "TotalA.exe", TINY, GAME_DIR, scopes, True, None, mutate)

    def test_native_output_is_equal_in_every_scope(self) -> None:
        result = self.run_scenario()
        self.assertEqual(set(result), {*gate.SCOPES, "display"})
        for scope, value in result.items():
            self.assertIsNone(value if not isinstance(value, str) else None, f"{scope}: {value}")

    def test_a_list_without_the_cursor_restore_is_equal_on_the_menus(self) -> None:
        dropped: list[int] = []

        def mutate(feed: Path) -> None:
            path = feed / gate.LIST_FILE
            text, count = gate.drop_cursor_restores(path.read_text(encoding="latin-1"))
            dropped.append(count)
            path.write_text(text, encoding="latin-1", newline="\n")

        result = gate.check_scenario(BUILD / "TotalA.exe", MENUS, GAME_DIR, gate.SCOPES, True, None, mutate)
        self.assertGreater(dropped[0], 500)
        for scope, value in result.items():
            self.assertIsNone(value if not isinstance(value, str) else None, f"{scope}: {value}")

    def test_dropped_draw_differs(self) -> None:
        def mutate(feed: Path) -> None:
            path = feed / gate.LIST_FILE
            text = path.read_text(encoding="latin-1")
            views = stored_views(TINY)
            frame = first_frame_with(text, "battle", views)
            path.write_text(gate.drop_item(text, frame.number, frame.items.index(gate.split_scopes(frame, views[frame.number])["battle"][0])), encoding="latin-1", newline="\n")

        result = self.run_scenario(mutate=mutate)
        self.assertIsInstance(result["battle"], gate.Difference)
        self.assertIsInstance(result["display"], gate.Difference)

    def test_reordered_draw_differs(self) -> None:
        def mutate(feed: Path) -> None:
            path = feed / gate.LIST_FILE
            text = path.read_text(encoding="latin-1")
            for frame in displaylog.parse_layered(text):
                pair = gate.dependent_pair(frame)
                if pair:
                    path.write_text(gate.swap_items(text, frame.number, *pair), encoding="latin-1", newline="\n")
                    return
            raise AssertionError("no dependent pair")

        result = self.run_scenario(mutate=mutate)
        self.assertTrue(any(isinstance(result[s], gate.Difference) for s in gate.DIGEST_SCOPES))
        self.assertIsInstance(result["display"], gate.Difference)

    def test_echo_differs(self) -> None:
        def mutate(feed: Path) -> None:
            for name in feed.iterdir():
                name.unlink()
            (feed / "commands.txt").write_text("bt-commands 3\n", newline="\n")
            (feed / "scopes.txt").write_text("bt-presentation-scopes 1\n", newline="\n")
            (feed / gate.LIST_FILE).write_text(stored_list(TINY), encoding="latin-1", newline="\n")
            (feed / gate.SOUND_FILE).write_text(gate.load_stored(TINY).sound or "", newline="\n")
            (feed / gate.UI_FILE).write_text(gate.load_stored(TINY).ui or "", newline="\n")

        try:
            result = self.run_scenario(mutate=mutate)
        except tracediff.Error:
            return
        self.assertTrue(any(isinstance(v, gate.Difference) for v in result.values()))


class ResultJson(unittest.TestCase):
    def test_the_first_difference_of_each_scope_without_the_stored_value(self) -> None:
        results = {
            "a": {"battle": None, "sound": gate.Difference(3, 9, "line 2", "stored X, got Y"), "display": "no stored display digest"},
            "b": {"battle": gate.Difference(1, 1, "count", "stored 1, got 2"), "sound": gate.Difference(1, 1, "line 1", "z")},
            "c": "left out",
        }
        got = gate.result_json(["a", "b", "c"], results)
        self.assertEqual(got["verdict"], "differs")
        self.assertEqual(got["scopes"]["battle"], {"scenario": "b", "frame": 1, "tick": 1, "scope": "battle", "item": "count"})
        self.assertEqual(got["scopes"]["sound"], {"scenario": "a", "frame": 3, "tick": 9, "scope": "sound", "item": "line 2"})
        self.assertEqual(got["scopes"]["display"], "equal")
        self.assertNotIn("stored", str(got))

    def test_every_scope_equal_is_equal(self) -> None:
        got = gate.result_json(["a"], {"a": {"battle": None, "display": "no stored display digest"}})
        self.assertEqual(got, {"format": 1, "verdict": "equal", "scopes": {"battle": "equal", "display": "equal"}})


class RefusalLine(unittest.TestCase):
    def test_fuel_trap_and_import_refusals(self) -> None:
        self.assertEqual(gate.refusal_of("x presentation ran out of fuel at tick 3: more than its fuel_budget of 2147483647\n"),
                         "fuel: the module ran out of fuel")
        self.assertEqual(gate.refusal_of("presentation trapped at tick 2: unreachable\n"), "trap: the module trapped")
        self.assertEqual(gate.refusal_of("presentation trapped at tick 2\nCaused by:\\n    import Send: the kind is not a PresentationCommandKind\\n"),
                         "import Send: the kind is not a PresentationCommandKind")
        self.assertIsNone(gate.refusal_of("wine: something else\n"))


class RunErrors(unittest.TestCase):
    LOG = ("0024:warn:seh:dispatch_exception \"testpresent: frame 2: x\\n\"\n"
           "testmode: allocations are filled with 0x00000000\n"
           "testpresent: frame 2: presentation: frame 2: the input arrays take 194016 bytes and the scratch area holds 65536\n")

    def setUp(self) -> None:
        self.made: list[Path] = []

    def tearDown(self) -> None:
        for run in self.made:
            shutil.rmtree(run, ignore_errors=True)

    def run_gate(self, logs: dict[str, str], module: bool, runs: list[str] = ["zz-runs"]) -> tuple[dict, bool, list[str]]:
        """check_results and report over `logs`' scenarios and `runs`: each in `logs` fails with that wine.log; each run
        directory a failure makes is in self.made, and removed after the test."""
        def scenario(exe, name, game_dir, scopes, native, module):
            if name not in logs:
                return {"sound": None}
            run = Path(tempfile.mkdtemp(prefix="run-error-", dir=gate.scratch_root()))
            self.made.append(run)
            (run / name).mkdir()
            (run / name / "wine.log").write_text(logs[name])
            raise tracediff.Error(f"playtest.py failed (exit 1):\nline 2 (waitexit 900): the game exited with code 2\n"
                                  f"logs and screenshots: {run.relative_to(gate.ROOT)}/\n")

        names = sorted(logs) + runs
        with mock.patch.object(gate, "check_scenario", scenario):
            results = gate.check_results(Path("TotalA.exe"), None, names, ("sound",), False, Path("m.wasm") if module else None)
        ok, lines = gate.report(names, results)
        return results, ok, lines

    def test_a_host_error_is_its_scenarios_line_and_the_others_still_run(self) -> None:
        results, ok, lines = self.run_gate({"big-map": self.LOG}, module=True)
        self.assertEqual(lines, ["big-map: error (testpresent: frame 2: presentation: frame 2: the input arrays take 194016 bytes "
                                 "and the scratch area holds 65536)", "zz-runs sound: equal"])
        self.assertFalse(ok)
        self.assertEqual(gate.result_json(["big-map", "zz-runs"], results),
                         {"format": 1, "verdict": "differs", "scopes": {"sound": "equal"}, "failed": [
                             {"scenario": "big-map", "error": "testpresent: frame 2: presentation: frame 2: the input arrays take "
                                                              "194016 bytes and the scratch area holds 65536"}]})

    def test_a_refusal_is_its_scenarios_line_and_the_verdict(self) -> None:
        trap = "presentation trapped at tick 2\nCaused by:\\n    import Send: the kind is not a PresentationCommandKind\\n\n"
        results, ok, lines = self.run_gate({"a": trap, "b": self.LOG}, module=True)
        self.assertEqual(lines[0], "a: refused (import Send: the kind is not a PresentationCommandKind)")
        self.assertTrue(lines[1].startswith("b: error (testpresent: frame 2: "))
        self.assertEqual(lines[2], "zz-runs sound: equal")
        self.assertFalse(ok)
        self.assertEqual(gate.result_json(["a", "b", "zz-runs"], results),
                         {"format": 1, "verdict": "refused", "refusal": "import Send: the kind is not a PresentationCommandKind"})

    def test_a_run_with_no_host_message_names_the_exit(self) -> None:
        results, ok, lines = self.run_gate({"a": "wine: nothing of the host\n"}, module=False)
        self.assertEqual(lines[0], "a: error (the game exited with code 2)")
        self.assertFalse(ok)

    def test_no_scenario_run_to_its_end_is_an_error_not_a_verdict(self) -> None:
        results, ok, lines = self.run_gate({"a": self.LOG, "b": "wine: nothing\n"}, module=True, runs=[])
        self.assertFalse(ok)
        self.assertEqual(lines[-1], "presentationgate: no scenario was compared")
        self.assertEqual(gate.result_json(["a", "b"], results),
                         {"format": 1, "error": "no scenario ran to its end", "reason": "no-run"})

    def test_a_native_run_keeps_its_logs_and_a_module_run_does_not(self) -> None:
        self.run_gate({"a": self.LOG}, module=False)
        self.assertTrue((self.made[0] / "a" / "wine.log").is_file())
        self.run_gate({"a": self.LOG}, module=True)
        self.assertFalse(self.made[1].exists())

    def test_a_line_the_host_logs_and_goes_on_is_not_the_cause(self) -> None:
        log = ("testpresent: frame 9: presentation: frame 9: the input arrays take 9 bytes and the scratch area holds 8\n"
               "testpresent: Console(x) ignored\ntestpresent: Pause(1) ignored\n"
               "testpresent: StartMatch refused, a recording holds one match\n")
        self.assertEqual(gate.host_line(log), "testpresent: frame 9: presentation: frame 9: the input arrays take 9 bytes and "
                                              "the scratch area holds 8")
        self.assertIsNone(gate.host_line("testpresent: Console(x) ignored\n"))

    def test_every_scenario_failing_compares_none(self) -> None:
        ok, lines = gate.report(["a"], {"a": gate.RunError("testmode: x")})
        self.assertEqual(lines, ["a: error (testmode: x)", "presentationgate: no scenario was compared"])
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
