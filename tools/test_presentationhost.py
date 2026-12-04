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
}
for kind in ("cancel", "compact_ranks", "leave_game", "forget_attacker"):
    REFUSALS[f"send_size_{kind}_larger"] = SIZE
    REFUSALS[f"send_size_{kind}_smaller"] = SIZE


def module(name: str) -> Path:
    path = FIXTURES / f"{name}.wasm"
    if not path.is_file():
        raise AssertionError(f"{path} is not built: uv run tools/corefixtures.py build")
    return path


def play(name: str, scenario: str = TINY, display: str | None = None) -> Path:
    """Host the fixture on the scenario's stored recording; the run's directory, or tracediff.Error."""
    with tempfile.TemporaryDirectory() as scratch:
        recording = gate.unpack_recording(scenario, Path(scratch))
        files = gate.host_inputs(recording, module(name), gate.load_stored(scenario).setup)
        return tracediff.play(BUILD / "TotalA.exe", gate.SCENARIOS / f"{scenario}.txt", GAME_DIR, None, 600, put=files,
                              collect=gate.HOST_FILES, testpresent=gate.HOSTED, testmodule=f"{name}.wasm", testdisplay=display)


def refusal(name: str) -> tuple[str, str]:
    """Host a fixture that must end the run: the playtest's report and the text of the run's log."""
    try:
        run = play(name)
    except tracediff.Error as error:
        report = str(error)
        found = re.search(r"logs and screenshots: (.+)/", report)
        assert found, report
        directory = gate.ROOT / found[1]
        log = "".join(path.read_text(errors="replace") for path in directory.glob("*/wine.log"))
        shutil.rmtree(directory, ignore_errors=True)
        return report, log
    shutil.rmtree(run.parent, ignore_errors=True)
    raise AssertionError(f"{name} did not end the run")


@unittest.skipUnless(ENGINE, "needs the build, its wasm runtime, wine and a host with -testmodule")
class Hosted(unittest.TestCase):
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
        report, log = refusal(name)
        self.assertIn("exited with code 2", report)
        self.assertIn(f"presentation trapped", log)
        self.assertIn(f"Caused by:\\n    {text}\\n", log, name)

    def test_refusals_and_their_order(self):
        for name, text in REFUSALS.items():
            with self.subTest(name):
                self.refuses(name, text)

    def test_a_trap_ends_the_run(self):
        report, log = refusal("trap_unreachable")
        self.assertIn("exited with code 2", report)
        self.assertIn("presentation trapped at tick", log)
        self.assertIn("unreachable", log)

    def test_fuel_runs_out(self):
        report, log = refusal("fuel_loop")
        self.assertIn("exited with code 2", report)
        self.assertIn("presentation ran out of fuel at tick", log)
        self.assertIn("fuel_budget of 2147483647", log)
        self.assertEqual(gate.refusal_of(log), "fuel: the module ran out of fuel")


class Fixtures(unittest.TestCase):
    def test_every_refusal_has_a_fixture(self):
        for name in list(REFUSALS) + ["calls", "clip_past_target", "clip_past_target_blit_text", "trap_unreachable", "fuel_loop"]:
            self.assertTrue((FIXTURES / f"{name}.wat").is_file(), name)
            self.assertTrue((FIXTURES / f"{name}.wasm").is_file(), name)


if __name__ == "__main__":
    unittest.main()
