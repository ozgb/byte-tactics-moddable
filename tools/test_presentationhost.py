"""Tests of the host that loads a presentation module (docs/presentation-gate.md, "Running a module").

    uv run tools/test_presentationhost.py   # the fixtures of tests/presentation, hosted on a small scenario's recording

Each fixture is a tiny hand-written module (tests/presentation/NAME.wat, built by tools/corefixtures.py): what it makes the host
write, or the refusal that ends the run with exit status 2, is asserted exactly. BT_PRESENT_BUILD names the build directory
(default build/modern). The engine tests need that build, its wasm runtime and wine.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import presentationgate as gate
import presentationrec
import presentationrefusal
import tracediff

BUILD = gate.ROOT / os.environ.get("BT_PRESENT_BUILD", "build/modern")
FIXTURES = gate.ROOT / "tests" / "presentation"
PLAYTEST = (gate.ROOT / "tools" / "playtest.py").read_text()
ENGINE = ((BUILD / "TotalA.exe").exists() and (BUILD / "wasmtime_host.dll").exists() and bool(shutil.which("wine"))
          and "--testmodule" in PLAYTEST)
GAME_DIR = os.environ.get("BT_GAME_DIR", str(Path.home() / ".ta"))
TINY = "display-tab-menu"

POINTER = "import Send: pointer argument 0 is outside the module memory"
PAST = "import Send: the event runs past the module memory"
KIND = "import Send: the kind is not a PresentationCommandKind"
SIZE = "import Send: the size is not the payload's size of its kind"

REFUSALS = {
    "send_pointer": POINTER,
    "send_past": PAST,
    "send_kind": KIND,
    "send_pair_pointer_past": POINTER,
    "send_pair_past_kind": PAST,
    "send_pair_kind_size": KIND,
    "refuse_target_pointer": "import Target: pointer argument 0 is outside the module memory",
    "refuse_targetcreate_size": "import TargetCreate: the size is outside 1 to 16384",
    "refuse_targetcreate_name": "import TargetCreate: the name is longer than 127 bytes",
    "refuse_targets_many": "import TargetCreate: too many targets",
    "refuse_model_names_long": "import Model: the type and model names are longer than the host's line allows",
    "refuse_cargo_without_model": "import Cargo: a cargo item without its model",
    "refuse_pixels_overflow": "import Pixels: a pixels item whose picture does not fit its target: p",
    "refuse_pixels_undefined": "import Pixels: a picture name without its frame: nope",
    "refuse_copy_source": "import Copy: a copy whose source rectangle is outside its source: src",
    "refuse_copy_destination": "import Copy: a copy whose destination is outside the clip: src",
    "refuse_findfirst_path": "import FindFirst: the path is longer than 255 bytes",
    "refuse_countdir_path": "import CountDirectoryEntries: the path is longer than 255 bytes",
    "refuse_gaf_name": "import Sprite: a picture file name is longer than 259 bytes",
    "refuse_findfirst_state": "import FindFirst: the state is below -1",
    "refuse_terrain_map": "import Terrain: the list draws another map: nomap",
    "refuse_deep": "import TargetCreate: the size is outside 1 to 16384",
    "refuse_sound_byte": "import Play: a sound name has a byte outside 0x20 to 0x7e",
    "refuse_sound_long": "import Wav: a sound name is longer than 255 bytes",
    "refuse_music_category": "import SetCategory: a music category is outside 0 to 4",
    "refuse_music_volume": "import SetMusicVolume: a music volume is outside 0 to 64",
    "refuse_music_track": "import PlayTrack: a music track is outside 1 to the track count",
    "refuse_music_track_in_match": "import PlayTrack: a music track is outside 1 to the track count",
    "refuse_picturefromtarget_unknown": "import PictureFromTarget: no surface of that name has been made",
    "refuse_picturefromtarget_rect": "import PictureFromTarget: a picture whose rectangle is outside its target: src",
    "refuse_picturefromtarget_name": "import PictureFromTarget: pointer argument 0 is outside the module memory",
}
RAW = ("raw/fuel_set_forged", "raw/fuel_get_calls", "raw/fuel_get_traps")
UNLISTED_IMPORTS = ("refuse_import_service", "refuse_import_start", "refuse_import_interface", "refuse_import_name",
                    "refuse_import_env", "refuse_import_kind")
for kind in ("cancel", "compact_ranks", "leave_game", "forget_attacker"):
    REFUSALS[f"send_size_{kind}_larger"] = SIZE
    REFUSALS[f"send_size_{kind}_smaller"] = SIZE


def module(name: str) -> Path:
    path = FIXTURES / f"{name}.wasm"
    if not path.is_file():
        raise AssertionError(f"{path} is not built: uv run tools/corefixtures.py build")
    return path


def with_a_large_radar_snapshot(data: bytes) -> bytes:
    """The recording with a radar snapshot in its first frame that is larger than the scratch area."""
    at = presentationrec.HEADER.size
    fields = list(presentationrec.FRAME.unpack_from(data, at))
    inputs, events = fields[7], fields[8]
    fields[9] += 1
    end = at + presentationrec.FRAME.size + inputs * presentationrec.INPUT_BYTES + events * presentationrec.EVENT_BYTES
    snapshot = presentationrec.RADAR.pack(fields[5], 0, 0, 400000) + bytes(400000)
    return data[:at] + presentationrec.FRAME.pack(*fields) + data[at + presentationrec.FRAME.size:end] + snapshot + data[end:]


def play(name: str, scenario: str = TINY, display: str | None = None, change=None) -> Path:
    """Host the fixture on the scenario's stored recording; the run's directory, or tracediff.Error."""
    with tempfile.TemporaryDirectory() as scratch:
        recording = gate.unpack_recording(scenario, Path(scratch))
        if change is not None:
            recording.write_bytes(change(recording.read_bytes()))
        files = gate.host_inputs(recording, module(name), gate.load_stored(scenario).setup)
        return tracediff.play(BUILD / "TotalA.exe", gate.SCENARIOS / f"{scenario}.txt", GAME_DIR, None, 600, put=files,
                              collect=gate.HOST_FILES, testpresent=gate.HOSTED, testmodule=gate.HOSTED_MODULE, testdisplay=display)


def failure(name: str, change=None, scenario: str = TINY) -> tuple[str, gate.FailedRun]:
    """Host a fixture that must end the run: the playtest's report and what the run left."""
    try:
        run = play(name, scenario, change=change)
    except tracediff.Error as error:
        report = str(error)
        left = gate.failed_run(error)
        assert left.log, report
        return report, left
    shutil.rmtree(run.parent, ignore_errors=True)
    raise AssertionError(f"{name} did not end the run")


def refusal(name: str, scenario: str = TINY) -> tuple[str, str, str]:
    """Host a fixture that must end the run: the playtest's report, the text of the run's log and the host's refusal file."""
    report, left = failure(name, scenario=scenario)
    return report, left.log, left.refusal


@unittest.skipUnless(ENGINE, "needs the build, its wasm runtime, wine and a host with -testmodule")
class Hosted(unittest.TestCase):
    def test_music_calls_write_the_sound_log(self):
        run = play("music_calls", "frontend-skirmish")
        try:
            lines = (run / "sound.txt").read_text().splitlines()
            self.assertEqual(lines, ["bt-sound 1"] + ["0 music_category 4 0 - - -", "0 music_track 16 - - - -", "0 narration arm01.WAV - - - -", "0 music_volume 32 - - - -", "0 music_pause - - - - -", "0 music_resume - - - - -", "0 music_stop - - - - -"] * 2)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_the_end_of_a_fade_comes_38_frames_after_it(self):
        run = play("music_fade_end", "frontend-skirmish")
        try:
            lines = (run / "sound.txt").read_text().splitlines()
            self.assertEqual(lines, ["bt-sound 1", "0 music_category 1 1 - - -", "0 music_volume 39 - - - -"])
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_session_that_starts_in_a_match_has_no_tracks(self):
        run = play("music_calls")
        try:
            lines = (run / "sound.txt").read_text().splitlines()
            self.assertEqual(lines, ["bt-sound 1"] + ["0 music_category 4 0 - - -", "0 narration arm01.WAV - - - -", "0 music_volume 32 - - - -", "0 music_pause - - - - -", "0 music_resume - - - - -", "0 music_stop - - - - -"] * 2)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_track_above_16_is_refused_at_the_menus(self):
        report, log, refused = refusal("refuse_music_track", "frontend-skirmish")
        self.assertIn("exited with code 2", report)
        self.assertEqual(refused, REFUSALS["refuse_music_track"])

    def test_calls_write_the_logs(self):
        run = play("calls")
        try:
            self.assertEqual((run / "sound.txt").read_text().splitlines(), ["bt-sound 1", "0 play boom -100 1 2 3", "0 play boom -100 1 2 3"])
            self.assertEqual((run / "ui.txt").read_text().splitlines(), ["bt-ui 2", "0 scroll 5 6", "0 scroll 5 6"])
            commands = (run / "commands.txt").read_text().splitlines()
            self.assertEqual([line for line in commands if "interface" in line],
                             ["1 interface - 1 ORDERS_CANCEL 280100000000000007000000"] * 2)
            rows = [line.split() for line in (run / "display.txt").read_text().splitlines()[2:]]
            self.assertEqual([(row[0], row[2]) for row in rows], [("1", "2"), ("2", "2")])
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_speed_outside_1_to_20_is_logged_clamped(self):
        run = play("speed_out_of_range")
        try:
            lines = (run / "ui.txt").read_text().splitlines()
            self.assertEqual(lines[0], "bt-ui 2")
            self.assertEqual(lines[1:], ["0 speed %d" % speed for speed in (20, 20, 1, 1, 1, 20, 10)] * 2)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_the_units_line_is_the_same_in_every_run(self):
        for scenario in (TINY, "frontend-skirmish"):
            run = play("calls", scenario)
            try:
                self.assertEqual((run / "commands.txt").read_text().splitlines()[:2], ["bt-commands 3", "units 3315584 280"], scenario)
            finally:
                shutil.rmtree(run.parent, ignore_errors=True)

    def answers(self, name: str, scenario: str) -> tuple[list[str], str | None]:
        """The sound names a start_match fixture played (accepted for an answer of 0, refused for 1), and the setup log the host wrote."""
        run = play(name, scenario)
        try:
            sounds = [line.split()[2] for line in (run / "sound.txt").read_text().splitlines()[1:] if " play " in line]
            return sounds, (run / "startmatch.txt").read_text() if (run / "startmatch.txt").is_file() else None
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_start_match_of_the_menus_answers_0_once(self):
        sounds, setup = self.answers("start_match", "frontend-skirmish")
        self.assertEqual(sounds, ["accepted", "refused"])
        self.assertEqual(setup, gate.load_stored("frontend-skirmish").setup)

    def test_a_start_match_that_differs_from_the_scenarios_setup_is_refused(self):
        sounds, setup = self.answers("start_match_differs", "frontend-skirmish")
        self.assertEqual(sounds, ["refused", "refused"])
        difference = gate.setup_difference(gate.load_stored("frontend-skirmish").setup, setup)
        self.assertIsNotNone(difference)
        self.assertEqual(difference.item, "setup line 3")
        self.assertIn("los_type", difference.what)

    def test_start_match_of_a_scenario_that_starts_no_match_in_the_menus_is_refused(self):
        sounds, setup = self.answers("start_match", TINY)
        self.assertEqual(sounds, ["refused", "refused"])
        self.assertIsNone(setup)

    def test_two_live_surfaces_of_a_name_are_logged_as_the_game_names_them(self):
        run = play("save_under_twice", TINY, display="all")
        try:
            lines = (run / "displaylist.txt").read_text().splitlines()
            fills = [line.split()[1] for line in lines if line.startswith("fill ")]
            self.assertIn("SAVE%20UNDER#2", fills)
            self.assertIn("SAVE%20UNDER", fills)
            self.assertLess(fills.index("SAVE%20UNDER#2"), fills.index("SAVE%20UNDER"))
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_blit_of_a_name_with_two_live_surfaces_reads_the_newest(self):
        run = play("blit_second_surface", TINY, display="all")
        try:
            lines = (run / "displaylist.txt").read_text().splitlines()
            blits = [line.split() for line in lines if line.startswith("blit ")]
            self.assertIn("SAVE%20UNDER#2", [fields[6] for fields in blits if len(fields) > 6])
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_name_freed_in_a_frame_stays_taken_to_the_frames_end(self):
        run = play("free_then_same_name", TINY, display="all")
        try:
            frames: list[list[str]] = []
            for line in (run / "displaylist.txt").read_text().splitlines():
                fields = line.split()
                if fields[0] == "frame":
                    frames.append([])
                elif fields[0] == "fill":
                    frames[-1].append(fields[1])
                elif fields[0] == "blit":
                    frames[-1].append(fields[6])
            under = "SAVE%20UNDER"
            names = [under, f"{under}#3", f"{under}#2", f"{under}#4", f"{under}#5", f"{under}#6"]
            self.assertEqual(frames, [names, names])
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def drawn(self, name: str, *kinds: str) -> list[list[str]]:
        """The fields of the list items of these kinds that the fixture drew."""
        run = play(name, TINY, display="all")
        try:
            lines = (run / "displaylist.txt").read_text().splitlines()
            return [line.split() for line in lines if line.split()[0] in kinds]
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_freeing_a_surface_leaves_the_others_as_they_were(self):
        items = self.drawn("free_then_create", "fill", "pixels")
        self.assertEqual([" ".join(fields[:6]) for fields in items], [
            "fill ta 0 0 64 64", "fill tb 0 0 64 64", "fill tc 0 0 64 64", "fill tb 0 0 8 8", "fill td 0 0 64 64",
            "pixels tc 10 10 14 14", "fill te 0 0 64 64", "fill xb 0 0 64 64", "fill xb 0 0 8 8", "fill xc 0 0 64 64",
            "pixels xc 10 10 14 14", "pixels screen 128 32 192 96", "pixels screen 192 32 256 96",
            "pixels screen 256 32 320 96", "pixels screen 320 32 384 96", "fill ?64x66 0 0 64 64", "fill ?66x64 0 0 8 8"])
        tb, like_tb, tc, like_tc = [fields[6].rsplit(":", 1)[1] for fields in items if fields[:2] == ["pixels", "screen"]]
        self.assertEqual(tb, like_tb)
        self.assertEqual(tc, like_tc)
        self.assertNotEqual(tb, tc)

    def test_two_surfaces_of_the_longest_name(self):
        name = "n" * 127
        self.assertEqual([fields[1] for fields in self.drawn("long_surface_name_twice", "fill")], [f"{name}#2", name])

    def test_a_surface_of_a_long_picture_name_is_freed(self):
        name = "target:" + "n" * 159
        self.assertEqual([fields[6] for fields in self.drawn("long_target_picture", "sprite")], [name, f"{name}#2"])

    def test_a_surface_name_too_long_to_keep_is_refused(self):
        for fixture in ("refuse_surface_name_long", "refuse_surface_name_freed"):
            with self.subTest(fixture):
                report, log, refused = refusal(fixture)
                self.assertIn("exited with code 2", report)
                self.assertEqual(refused, "import Sprite: the name is longer than 159 bytes")
                self.assertEqual(presentationrefusal.of_host(refused), refused)

    def test_a_picture_may_take_the_name_of_a_file_frame(self):
        names = [fields[6] for fields in self.drawn("picture_over_file_frame", "sprite")]
        self.assertEqual([names[0], names[2]], ["anims/trees.gaf:leaf1:0", "anims/trees.gaf:leaf2:0"])
        self.assertRegex(names[1], r"^\?4x4:")

    def test_a_picture_from_a_target_copies_its_rectangle_and_draws(self):
        run = play("picture_from_target", TINY, display="all")
        try:
            lines = (run / "displaylist.txt").read_text().splitlines()
            pictures = [line.split() for line in lines if line.startswith("picture ")]
            self.assertTrue(pictures, "no picture line")
            self.assertTrue(pictures[0][1].startswith("@screen:6x4:"), pictures[0][1])
            self.assertEqual(pictures[0][2:], ["0", "0", "0", "030909090303" * 3 + "030303030303"])
            pixels = [line.split() for line in lines if line.startswith("pixels screen ")]
            self.assertTrue(pixels, "no pixels item")
            self.assertEqual(pixels[0][2:6], ["20", "30", "26", "34"])
            self.assertEqual(pixels[0][6], pictures[0][1])
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def scoped(self, name: str) -> tuple[set[tuple[str, ...]], set[str]]:
        """The (battle, interface, frontend) item counts of the fixture's frames, and the kind and area of its fill and text items."""
        run = play(name, TINY, display="all")
        try:
            rows, _ = gate.parse_scopes((run / "scopes.txt").read_text())
            counts = {tuple(row.digests[scope][0] for scope in gate.DIGEST_SCOPES) for row in rows}
            lines = [line.split() for line in (run / "displaylist.txt").read_text().splitlines()]
            return counts, {" ".join(fields[:6]) for fields in lines if fields[0] in ("fill", "text")}
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_a_text_under_the_battle_view_clip_is_a_battle_item(self):
        counts, items = self.scoped("text_under_battle_clip")
        self.assertEqual(counts, {("3", "0", "0"), ("0", "0", "3")})
        self.assertEqual(items, {"fill screen 200 100 210 110", "text screen 300 200 306 211", "text screen 300 220 306 231"})

    def test_a_text_flush_with_the_clips_right_or_bottom_edge_is_no_item(self):
        counts, items = self.scoped("text_at_clip_edge")
        self.assertEqual(counts, {("2", "2", "0"), ("0", "0", "4")})
        self.assertEqual(items, {"text screen 633 120 639 131", "text screen 320 436 326 447", "text screen 633 220 639 231",
                                 "text screen 40 468 46 479"})

    def test_a_clip_past_the_target_draws_inside_it(self):
        for name in ("clip_past_target", "clip_past_target_blit_text"):
            run = play(name)
            try:
                self.assertTrue((run / "display.txt").is_file(), name)
            finally:
                shutil.rmtree(run.parent, ignore_errors=True)

    def test_frame_returning_one_ends_the_run(self):
        run = play("calls")
        try:
            self.assertEqual(len((run / "scopes.txt").read_text().splitlines()), 4)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def refuses(self, name: str, text: str):
        report, log, refused = refusal(name)
        self.assertIn("exited with code 2", report)
        self.assertIn(f"presentation trapped", log)
        self.assertEqual(refused, text, name)
        self.assertIsNotNone(presentationrefusal.canonical(refused), name)

    def test_the_module_reaches_no_entry_of_another_modules_range(self):
        run = play("reach_shared_table")
        try:
            self.assertEqual(len((run / "scopes.txt").read_text().splitlines()), 3)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def test_refusals_and_their_order(self):
        for name, text in REFUSALS.items():
            with self.subTest(name):
                self.refuses(name, text)

    def test_an_import_outside_the_list_is_refused_before_any_code_runs(self):
        for name in UNLISTED_IMPORTS:
            with self.subTest(name):
                report, left = failure(name)
                self.assertIn("exited with code 2", report)
                self.assertIn("an import outside the list", left.log)
                self.assertNotIn("a refused import ran", left.log)
                self.assertNotIn("SECRET", left.log)
                self.assertEqual(left.refusal, presentationrefusal.IMPORTED)
                self.assertEqual(presentationrefusal.of_host(left.refusal), presentationrefusal.IMPORTED)

    def test_a_trap_ends_the_run(self):
        report, log, refused = refusal("trap_unreachable")
        self.assertIn("exited with code 2", report)
        self.assertIn("presentation trapped at tick", log)
        self.assertIn("unreachable", log)
        self.assertEqual(refused, presentationrefusal.TRAP)

    def test_a_refusal_after_a_long_backtrace_is_the_hosts(self):
        report, log, refused = refusal("refuse_deep")
        self.assertNotIn("Caused by", log)
        self.assertEqual(presentationrefusal.of_host(refused), REFUSALS["refuse_deep"])

    def test_the_modules_strings_in_the_log_are_not_its_refusal(self):
        report, log, refused = refusal("forged_refusal")
        self.assertIn("forged by the module", log)
        self.assertIn("forged by a name", log)
        self.assertNotIn("\n    import Send: forged by the module", log)
        self.assertEqual(refused, presentationrefusal.TRAP)

    def test_a_frame_too_big_for_the_scratch_area_is_in_the_hosts_file(self):
        report, left = failure("calls", with_a_large_radar_snapshot)
        self.assertEqual(left.refusal, "")
        self.assertIsNotNone(presentationrefusal.TOO_BIG.fullmatch(left.failure), left.failure)
        self.assertTrue(left.failure.startswith("testpresent: frame 1: presentation: frame 1: "), left.failure)
        self.assertEqual(gate.module_failure(left), left.failure)

    def test_a_trap_in_fuel_set_is_the_modules_and_its_name_is_not_read(self):
        report, left = failure("raw/fuel_set_forged")
        self.assertEqual(left.refusal, presentationrefusal.TRAP)
        self.assertIn("frame 123456789", left.log)
        self.assertNotRegex(left.log, re.compile(r"^testpresent: frame 123456789", re.M))
        self.assertEqual(gate.module_failure(left), "the game exited with code 2")

    def test_fuel_get_after_a_trap_can_neither_call_out_nor_trap_the_host_again(self):
        for name in ("raw/fuel_get_calls", "raw/fuel_get_traps"):
            with self.subTest(name):
                report, left = failure(name)
                self.assertEqual(left.refusal, presentationrefusal.TRAP)
                self.assertEqual(left.exited, 2)

    def test_fuel_runs_out(self):
        report, log, refused = refusal("fuel_loop")
        self.assertIn("exited with code 2", report)
        self.assertIn("presentation ran out of fuel at tick", log)
        self.assertIn("fuel_budget of 2147483647", log)
        self.assertEqual(refused, presentationrefusal.FUEL)


class Fixtures(unittest.TestCase):
    def test_the_game_glue_names_nothing_of_the_presentation_glue(self):
        glue = (gate.ROOT / "src" / "wasm" / "module_glue.cpp").read_text()
        self.assertNotIn("presentation_glue", glue)
        self.assertNotIn("PresentationGlue", glue)

    def test_every_refusal_has_a_fixture(self):
        for name in list(REFUSALS) + ["calls", "music_calls", "music_fade_end", "picture_from_target", "clip_past_target", "clip_past_target_blit_text", "forged_refusal", "trap_unreachable",
                                      "fuel_loop", "reach_shared_table", "free_then_create", "free_then_same_name", "long_surface_name_twice",
                                      "picture_over_file_frame", "long_target_picture", "refuse_surface_name_long",
                                      "refuse_surface_name_freed", "text_under_battle_clip", "text_at_clip_edge", *RAW,
                                      *UNLISTED_IMPORTS]:
            self.assertTrue((FIXTURES / f"{name}.wat").is_file(), name)
            self.assertTrue((FIXTURES / f"{name}.wasm").is_file(), name)

    def test_only_the_import_fixtures_import_outside_the_hosts_table(self):
        glue = (gate.ROOT / "src/wasm/presentation_glue.cpp").read_text()
        table = glue[glue.index("const GlueImport kImports[] = {"):glue.index("const unsigned kImportCount")]
        listed = {(group, name, "func") for group, name in re.findall(r'\{"(\w+)", "(\w+)", ', table)}
        listed |= {("env", "memory", "memory"), ("env", "__indirect_function_table", "table")}
        for path in sorted(FIXTURES.rglob("*.wat")):
            text = path.read_text()
            found = re.findall(r'\(import\s+"([^"]*)"\s+"([^"]*)"\s+\((\w+)', text)
            self.assertEqual(len(found), text.count("(import "), path.name)
            self.assertEqual(bool(set(found) - listed), path.stem in UNLISTED_IMPORTS, path.name)


if __name__ == "__main__":
    unittest.main()
