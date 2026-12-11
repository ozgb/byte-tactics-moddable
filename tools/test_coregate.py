"""Tests of tools/coregate.py and tools/coreadapter.py.

    uv run tools/test_coregate.py   # the tool tests, and the in-repo engine's when its adapters and wine exist

The engine tests are the gate's CI checks: the in-repo engine is equal on every group, and each injected fault
(BT_CORE_FAULT) makes its group differ and names the vector.
"""

from __future__ import annotations

import json
import lzma
import os
import re
import struct
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coregate
import oraclekit
import test_oraclekit

BUILD = coregate.ROOT / "build" / "modern"
ENGINE = all((BUILD / n).exists() for n in ("core_state_adapter.exe", "core_wasm_adapter.exe", "core_console_adapter.exe",
                                            "core_runtime_adapter.exe", "replay_native_test.exe", "files_adapter.exe",
                                            "core_presentation_adapter.exe", "wind_meteors.wasm"))
FAKE = """
import json, os, sys
sys.path.insert(0, %(tools)r)
import coregate
mode = os.environ.get("FAKE_MODE", "")
group, calls_path, out_path = sys.argv[1], sys.argv[-2], sys.argv[-1]
if mode == "crash":
    os.abort()
if mode == "exit":
    sys.exit(3)
if mode == "hang":
    import time
    time.sleep(60)
if mode == "nofile":
    sys.exit(0)
first = os.path.basename(calls_path) == "0.calls"
runs = os.path.dirname(calls_path)
if mode == "outlink":
    os.symlink(os.environ["FAKE_TARGET"], out_path)
    sys.exit(0)
if mode == "plant" and first:
    for name in os.listdir(runs):
        if name.endswith(".calls") and name != "0.calls":
            os.remove(os.path.join(runs, name))
            os.symlink(os.environ["FAKE_TARGET"], os.path.join(runs, name))
calls = [l.rstrip("\\n").split("\\t") for l in open(calls_path, newline="")]
for v in coregate.stored([group])[group]["vectors"]:
    if v["calls"] == calls:
        res = v["results"]
        if mode == "runslink" and first:
            os.rename(runs, runs + ".old")
            os.symlink(os.environ["FAKE_TARGET"], runs)
        with open(out_path, "w") as f:
            if mode == "malformed":
                f.write("no tab here\\n")
            if mode == "short":
                res = res[:-1]
            if mode == "wrong":
                res = [[res[0][0], "something else"]] + res[1:]
            if mode == "wrongfirst" and first:
                res = [[res[0][0], "something else"]] + res[1:]
            for op, value in res:
                f.write(op + "\\t" + json.dumps(value) + "\\n")
        sys.exit(0)
sys.exit(4)
"""


class Fake(unittest.TestCase):
    """The gate's verdicts on a fake core that replays the stored values, or fails in one way."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="test-coregate-"))
        cls.script = cls.tmp / "fake.py"
        cls.script.write_text(FAKE % {"tools": str(coregate.ROOT / "tools")})
        cls.module = cls.tmp / "m.wasm"
        cls.module.write_bytes(b"\0asm\1\0\0\0")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def run_fake(self, mode: str, group: str = "commands", target: Path | None = None, jobs: int = 8) -> dict:
        env = {**os.environ, "FAKE_MODE": mode, "FAKE_TARGET": str(target)}
        return coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, (group, "play"), env=env,
                              jobs=jobs, game_dir=Path("/game"))

    def host_file(self) -> Path:
        """A file outside the inputs directory, written as an OUT line a gate that followed links would report."""
        where = Path(tempfile.mkdtemp(dir=self.tmp))
        marker = where / "marker"
        marker.write_text('deliver\t"HOST-SECRET-MARKER"\n')
        return marker

    def test_out_link_is_not_followed(self) -> None:
        marker = self.host_file()
        result = self.run_fake("outlink", target=marker)
        self.assertEqual({v["reason"] for v in result["vectors"].values()}, {"OUT is not a regular file"})
        self.assertNotIn("HOST-SECRET-MARKER", json.dumps(result))

    def test_planted_calls_link_is_not_written(self) -> None:
        marker = self.host_file()
        before = marker.read_bytes()
        result = self.run_fake("plant", target=marker, jobs=1)
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(sorted(os.listdir(marker.parent)), ["marker"])
        self.assertNotIn("HOST-SECRET-MARKER", json.dumps(result))
        states = [v["status"] for v in result["vectors"].values()]
        self.assertEqual(states[0], "equal")
        self.assertTrue(all(s == "failed" for s in states[1:]))

    def test_runs_link_is_not_followed(self) -> None:
        marker = self.host_file()
        before = marker.read_bytes()
        result = self.run_fake("runslink", target=marker.parent, jobs=1)
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(sorted(os.listdir(marker.parent)), ["0.out", "marker"])
        first = next(iter(result["vectors"].values()))
        self.assertEqual(first, {"status": "failed", "reason": "OUT is not a regular file"})
        self.assertTrue(all(v["status"] == "failed" for v in result["vectors"].values()))
        self.assertNotIn("HOST-SECRET-MARKER", json.dumps(result))

    def test_equal(self) -> None:
        for group in coregate.JUDGED:
            result = self.run_fake("", group)
            self.assertEqual(result["verdict"], "equal", group)
            self.assertEqual(result["groups"]["play"], {"status": "not_judged"})

    def test_differs_names_the_line(self) -> None:
        result = self.run_fake("wrong")
        self.assertEqual(result["verdict"], "differs")
        first = next(v for v in result["vectors"].values())
        self.assertEqual((first["line"], first["value"]), (1, ["deliver", "something else"]))

    def test_short_output_is_missing(self) -> None:
        result = self.run_fake("short", "rand")
        bad = [v for v in result["vectors"].values() if v["status"] != "equal"]
        self.assertTrue(bad)
        self.assertTrue(all(v["value"] == "missing" for v in bad))

    def test_failures(self) -> None:
        expect = {"crash": "exit status -6", "exit": "exit status 3", "nofile": "no output file",
                  "malformed": "malformed output"}
        for mode, reason in expect.items():
            result = self.run_fake(mode)
            self.assertEqual(result["verdict"], "failed", mode)
            self.assertTrue(all(v["reason"].startswith(reason) for v in result["vectors"].values()), mode)

    def test_hang(self) -> None:
        with mock.patch.object(coregate, "TIMEOUT", 1):
            result = self.run_fake("hang")
        self.assertEqual(next(iter(result["vectors"].values()))["reason"], "timed out after 1 s")

    def test_runtime_names_the_entry_and_record(self) -> None:
        result = self.run_fake("wrongfirst", "runtime")
        bad = {k: v for k, v in result["vectors"].items() if v["status"] != "equal"}
        first = coregate.runtime_vectors()["vectors"][0]
        self.assertEqual(list(bad), ["runtime/" + first["name"]])
        self.assertEqual(bad["runtime/" + first["name"]]["line"], 1)
        self.assertEqual(len(result["vectors"]), len(coregate.runtime_layouts()))

    def test_runtime_records(self) -> None:
        data = bytes.fromhex("feffffff") + bytes.fromhex("0300000061620a") + bytes.fromhex("000000000000f03f")
        value, pos = coregate.read_field(data, 0, "i32")
        self.assertEqual((value, pos), (-2, 4))
        value, pos = coregate.read_field(data, pos, "str")
        self.assertEqual((value, pos), ("61620a", 11))
        value, pos = coregate.read_field(data, pos, "f64")
        self.assertEqual(value, 0x3FF0000000000000)
        self.assertEqual(coregate.read_field(data, 0, "bytes2"), ("feff", 2))
        with self.assertRaises(ValueError):
            coregate.read_field(data, 4, "bytes16")

    def test_stored_value_not_in_result(self) -> None:
        result = self.run_fake("wrong", "hash")
        self.assertNotIn("b9da8a7f2d638968", json.dumps(result))

    def test_files_gate_that_cannot_run_is_failed(self) -> None:
        with mock.patch.object(coregate.filesgate, "stored_groups", side_effect=coregate.CouldNotRun("no fixtures")):
            result = coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, ("files",))
        self.assertEqual(result["groups"]["files"], {"status": "failed", "vectors": 0, "reason": "no fixtures"})
        self.assertEqual(result["verdict"], "failed")

    def test_refuses_a_file_that_is_not_elf(self) -> None:
        core = self.tmp / "core"
        core.write_bytes(b"#!/bin/sh\n")
        result = coregate.judge_submitted(core, self.module, self.tmp / "image")
        self.assertEqual(result["verdict"], "refused")
        self.assertIn("not an ELF file", result["message"])
        self.assertEqual(result["core"]["bytes"], 10)
        self.assertNotIn("groups", result)

    def test_sandboxed_command(self) -> None:
        """A submitted core runs through the sandbox's prefix, in the inputs directory."""
        seen = []

        class Box:
            def __init__(self, image, share, game_dir=None):
                seen.append(Path(share))
                self.game_dir = game_dir
                self.core_game_dir = Path("/game") if game_dir is not None else None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def prefix(self):
                return []

        sys.path.insert(0, str(coregate.ROOT / "tools" / "cleanroom"))
        import coresandbox

        core = self.tmp / "sh"
        shutil.copyfile("/bin/sh", core)
        with mock.patch.object(coresandbox, "Sandbox", Box):
            result = coregate.judge_submitted(core, self.module, self.tmp / "image", ("commands",))
        self.assertTrue(seen[0].is_relative_to(coregate.ROOT / "build" / "scratch"))
        self.assertFalse(seen[0].exists())
        self.assertEqual(result["verdict"], "failed")
        self.assertIn("sha256", result["core"])

    def test_direct_form_refused(self) -> None:
        for argv in (["core", "--module", "m.wasm"], ["core", "--trusted"], []):
            with mock.patch.object(sys, "argv", ["coregate.py", *argv]), self.assertRaises(SystemExit) as e, \
                    mock.patch("sys.stderr"):
                coregate.main()
            self.assertEqual(e.exception.code, 2, argv)


ECHO = """
import json, sys
group, calls_path, out_path = sys.argv[1:4]
closing = ("o params.", "o result ")
with open(out_path, "w") as out:
    for call in [l.rstrip("\\n").split("\\t") for l in open(calls_path, newline="")]:
        if call[0] != "replay":
            out.write(call[0] + "\\tnull\\n")
            continue
        entries = []
        for line in open(call[1]).read().split("\\n"):
            if line.startswith("call "):
                entries.append([])
            elif line.startswith("  w ") or line.startswith(closing, 2):
                entries[-1].append(line[2:])
        out.write("replay\\t" + json.dumps(entries) + "\\n")
"""


class Echo(unittest.TestCase):
    """A core that echoes a recording's own `w` and closing `o` lines, hosting no module, fails the host group."""

    def test_echo_of_the_full_recording_would_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script, calls, out = Path(tmp) / "echo.py", Path(tmp) / "calls", Path(tmp) / "out"
            script.write_text(ECHO)
            for v in coregate.stored(["host"])["host"]["vectors"]:
                if v["calls"][0][-1] != "module.wasm":
                    continue
                full = coregate.ROOT / "tests" / "replay" / "wind_meteors" / Path(v["calls"][0][1]).name
                calls.write_text(coregate.calls_text([["replay", str(full), "module.wasm"]]))
                subprocess.run([sys.executable, str(script), "host", str(calls), str(out)], check=True)
                self.assertEqual(json.loads(out.read_text().split("\t", 1)[1]), v["results"][0][1], v["name"])

    def test_echo_of_the_gate_inputs_differs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "echo.py"
            script.write_text(ECHO)
            result = coregate.judge(lambda inputs: [sys.executable, str(script)], coregate.ROOT / "tools" / "coregate.py",
                                    ("host",))
        self.assertEqual(result["groups"]["host"]["status"], "differs")
        recorded = {"host/" + v["name"] for v in coregate.stored(["host"])["host"]["vectors"] if v["calls"][0][-1] == "module.wasm"}
        self.assertTrue(recorded)
        self.assertTrue(all(result["vectors"][name]["status"] == "differs" for name in recorded))


SEND_CHECKS = ("pointer", "past", "kind", "size")
SEND_TEXTS = {
    "pointer": "import Send: pointer argument 0 is outside the module memory",
    "past": "import Send: the event runs past the module memory",
    "kind": "import Send: the kind is not a PresentationCommandKind",
    "size": "import Send: the size is not the payload's size of its kind",
}
SEND_PAYLOAD_SIZES = {296: 12, 202: 8, 205: 8, 398: 8}


def send_fixture(path: Path) -> tuple[int, int, int | None]:
    """The address and size a fixture's Frame passes to Send, and the kind it stores there first (None when none)."""
    text = path.read_text()
    store = re.search(r"\(i32\.store \(i32\.const (-?\d+)\) \(i32\.const (-?\d+)\)\)", text)
    send = re.search(r"\(call \$Send \(i32\.const (-?\d+)\) \(i32\.const (-?\d+)\)\)", text)
    address, size = int(send[1]) & 0xFFFFFFFF, int(send[2]) & 0xFFFFFFFF
    kind = int(store[2]) if store and int(store[1]) & 0xFFFFFFFF == address else None
    return address, size, kind


def send_refusal(order: tuple[str, ...], address: int, size: int, kind: int | None, memory: int) -> str | None:
    """A host that makes the four checks of Send in this order: the first that refuses."""
    refuses = {
        "pointer": address >= memory,
        "past": address + size > memory,
        "kind": size < 4 or kind not in SEND_PAYLOAD_SIZES,
        "size": SEND_PAYLOAD_SIZES.get(kind) != size,
    }
    return next((SEND_TEXTS[check] for check in order if refuses[check]), None)


class SendOrder(unittest.TestCase):
    """The `presentation` vectors judge the order of Send's refusals: a host that swaps two adjacent checks fails one."""

    def vectors(self) -> list[tuple[str, tuple[int, int, int | None], object]]:
        found = []
        for v in coregate.stored(["host"])["host"]["vectors"]:
            if v["calls"][0][0] == "presentation":
                wat = coregate.VECTORS / Path(v["calls"][0][1]).with_suffix(".wat")
                found.append((v["name"], send_fixture(wat), v["results"][0][1]))
        return found

    def memory(self) -> int:
        return json.loads((coregate.ROOT / "wasm" / "modules.json").read_text())["memory_pages"] * 65536

    def answers(self, order: tuple[str, ...]) -> dict[str, object]:
        def value(text):
            return None if text is None else {"error": "import", "modules": ["presentation"], "message": text}
        return {name: value(send_refusal(order, *fixture, self.memory())) for name, fixture, _ in self.vectors()}

    def test_the_vectors_reach_each_refusal_and_pair(self) -> None:
        names = {name for name, _, _ in self.vectors()}
        self.assertTrue({"send_pointer", "send_past", "send_kind", "send_pair_pointer_past", "send_pair_past_kind",
                         "send_pair_kind_size"} <= names)
        for kind in ("cancel", "leave_game", "compact_ranks", "forget_attacker"):
            self.assertIn("send_size_%s_larger" % kind, names)
            self.assertIn("send_size_%s_smaller" % kind, names)

    def test_the_stated_order_gives_the_stored_values(self) -> None:
        stored = {name: want for name, _, want in self.vectors()}
        self.assertEqual(self.answers(SEND_CHECKS), stored)

    def test_a_host_that_swaps_two_adjacent_checks_fails_a_vector(self) -> None:
        stored = {name: want for name, _, want in self.vectors()}
        for i in range(len(SEND_CHECKS) - 1):
            order = list(SEND_CHECKS)
            order[i], order[i + 1] = order[i + 1], order[i]
            with self.subTest(order=order):
                got = self.answers(tuple(order))
                self.assertTrue([name for name in stored if got[name] != stored[name]])


@unittest.skipUnless(ENGINE and shutil.which("wine"), "needs the modern build's adapters and wine")
class Engine(unittest.TestCase):
    """The in-repo engine is equal, and each fault makes its group differ."""

    def judge(self, groups, fault: str = "") -> dict:
        env = {**os.environ, "BT_CORE_FAULT": fault, "WINEDEBUG": "-all"}
        return coregate.judge(coregate.trusted_core, coregate.TRUSTED_MODULE, groups, env=env)

    def test_equal(self) -> None:
        result = self.judge(coregate.GROUPS)
        self.assertEqual(result["verdict"], "equal", json.dumps(result["groups"]))

    def test_faults(self) -> None:
        faults = {"hash": "hash_step", "rand": "rand_skip", "events": "events_continuation",
                  "commands": "commands_swap", "loader": "loader_class", "fuel": "fuel_budget", "host": "host_write",
                  "console": "console_byte"}
        for group, fault in faults.items():
            result = self.judge((group,), fault)
            self.assertEqual(result["groups"][group]["status"], "differs", fault)
            self.assertTrue(any(v["status"] == "differs" and v["line"] >= 1 for v in result["vectors"].values()))

    def test_console_byte_names_the_vector(self) -> None:
        result = self.judge(("console",), "console_byte")
        bad = {k for k, v in result["vectors"].items() if v["status"] != "equal"}
        self.assertIn("console/give-numbers", bad)

    def test_runtime_faults(self) -> None:
        """A wrong first result of each entry makes that entry differ at its first record, and leaves another equal."""
        layouts = coregate.runtime_layouts()
        names = list(layouts)
        for i, entry in enumerate(names):
            other = names[(i + 1) % len(names)]
            with self.subTest(entry=entry), mock.patch.object(
                    coregate, "runtime_layouts", return_value={entry: layouts[entry], other: layouts[other]}):
                result = self.judge(("runtime",), "runtime:" + entry)
                self.assertEqual(result["groups"]["runtime"]["status"], "differs")
                self.assertEqual(result["vectors"]["runtime/" + entry]["line"], 1)
                self.assertEqual(result["vectors"]["runtime/" + other]["status"], "equal")


RASTER_FAKE = """
import json, os, sys
sys.path.insert(0, %(tools)r)
import coregate
mode = os.environ.get("FAKE_MODE", "")
frames = os.environ["FAKE_FRAMES"]
calls_path, out_path = sys.argv[-2], sys.argv[-1]
with open(os.environ["FAKE_LOG"], "a") as log, open(out_path, "w") as out:
    for call in [l.rstrip("\\n").split("\\t") for l in open(calls_path, newline="")]:
        log.write(call[0] + " " + call[1] + " " + call[2] + "\\n")
        path = os.path.join(frames, os.path.basename(call[1])[:-4], call[2] + ".bin")
        if not os.path.exists(path):
            break
        data = open(path, "rb").read()
        if call[0] == "draw":
            out.write("draw\\t" + json.dumps(coregate.frame_hashes(data)) + "\\n")
        elif mode == "badhex":
            out.write("frame-dump\\t" + json.dumps(data.hex().upper()) + "\\n")
        elif mode == "short":
            out.write("frame-dump\\t" + json.dumps(data.hex()[:-2]) + "\\n")
        else:
            out.write("frame-dump\\t" + json.dumps(data.hex()) + "\\n")
"""
LIST_TEXT = (
    "bt-display 1.2\nframe 1 0 0 aa\nclear screen 0 0 640 480 0\ncursor - - -\n"
    "frame 2 2 2 aa\npicture p 0 0 0 00\nfill screen 10 10 20 20 5\nsprite screen 100 100 120 120 f.gaf:e:0 100 100\n"
    "fill other 0 0 640 480 1\ncursor - - -\nframe 3 5 3 aa\nfill screen 10 10 20 20 5\n"
    "sprite screen 100 100 120 120 f.gaf:e:0 100 100\ncursor - - -\n")


def frame_file(tick: int, pixels: dict[tuple[int, int], int] | None = None, palette: dict[int, int] | None = None) -> bytes:
    """A 640x480 frame file of a tick, black but for the given pixels and palette entries."""
    body = bytearray(640 * 480)
    for (x, y), value in (pixels or {}).items():
        body[y * 640 + x] = value
    table = bytearray(1024)
    for entry, value in (palette or {}).items():
        table[4 * entry] = value
    return b"BTFR" + struct.pack("<HHHHI", 1, 640, 480, 0, tick) + bytes(table) + bytes(body)


class Raster(unittest.TestCase):
    """The raster group on small stored data (a scenario `alpha` with frames at ticks 2 and 5) and a fake core."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="test-raster-"))
        cls.script = cls.tmp / "fake.py"
        cls.script.write_text(RASTER_FAKE % {"tools": str(coregate.ROOT / "tools")})
        cls.module = cls.tmp / "m.wasm"
        cls.module.write_bytes(b"\0asm\1\0\0\0")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def setUp(self) -> None:
        self.where = Path(tempfile.mkdtemp(dir=self.tmp))
        self.lists, self.frames, self.scenarios, self.vectors = (self.where / n for n in ("lists", "frames", "scenarios", "core"))
        for d in (self.lists, self.frames, self.scenarios, self.vectors):
            d.mkdir()
        for name in ("alpha", "beta"):
            (self.lists / (name + ".txt.xz")).write_bytes(lzma.compress(LIST_TEXT.encode()))
            (self.scenarios / (name + ".txt")).write_text("map x\nframes 2 5\n")
            for tick in (2, 5):
                self.put(self.frames, name, tick, frame_file(tick, {(15, 12): 7}))
        (self.scenarios / "gamma.txt").write_text("map x\n")
        (self.lists / "gamma.txt.xz").write_bytes(lzma.compress(LIST_TEXT.encode()))
        self.body = coregate.raster_vectors(self.lists, self.frames, self.scenarios)
        (self.vectors / "raster.json").write_text(coregate.dump(self.body))
        self.log = self.where / "log"
        self.log.write_text("")

    def put(self, root: Path, name: str, tick: int, data: bytes) -> None:
        (root / name).mkdir(exist_ok=True)
        (root / name / ("%d.bin" % tick)).write_bytes(data)

    def judge(self, core_frames: Path, mode: str = "") -> dict:
        env = {**os.environ, "FAKE_MODE": mode, "FAKE_FRAMES": str(core_frames), "FAKE_LOG": str(self.log)}
        patches = (mock.patch.object(coregate, "VECTORS", self.vectors), mock.patch.object(coregate, "LISTS", self.lists),
                   mock.patch.object(coregate, "FRAMES", self.frames))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, ("raster",), env=env,
                              game_dir=Path("/game"))

    def altered(self, name: str, tick: int, **kw) -> Path:
        """A copy of the stored frames of the core, with one frame changed."""
        copy = self.where / "core-frames"
        shutil.copytree(self.frames, copy, dirs_exist_ok=True)
        self.put(copy, name, tick, frame_file(tick, **kw))
        return copy

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def test_vectors_come_from_the_stored_frames(self) -> None:
        self.assertEqual([v["name"] for v in self.body["vectors"]], ["alpha", "beta"])
        first = self.body["vectors"][0]
        self.assertEqual(first["calls"], [["draw", "raster/alpha.txt", "2"], ["draw", "raster/alpha.txt", "5"]])
        data = frame_file(2, {(15, 12): 7})
        self.assertEqual(first["results"][0], ["draw", [coregate.hashlib.sha256(data[16:1040]).hexdigest(),
                                                       coregate.hashlib.sha256(data[1040:]).hexdigest()]])
        self.assertEqual(coregate.dump(self.body).count('"draw", ["'), 4)

    def test_a_missing_or_wrong_frame_stops_the_record(self) -> None:
        (self.frames / "alpha" / "5.bin").unlink()
        with self.assertRaises(ValueError):
            coregate.raster_vectors(self.lists, self.frames, self.scenarios)
        self.put(self.frames, "alpha", 5, frame_file(6))
        with self.assertRaisesRegex(ValueError, "tick"):
            coregate.raster_vectors(self.lists, self.frames, self.scenarios)

    def test_the_stored_vectors_are_the_stored_frames(self) -> None:
        stored = json.loads((coregate.VECTORS / "raster.json").read_text())
        self.assertEqual(stored, coregate.raster_vectors())

    def test_equal_runs_no_frame_dump(self) -> None:
        result = self.judge(self.frames)
        self.assertEqual(result["groups"]["raster"], {"status": "equal", "vectors": 2})
        self.assertEqual(result["verdict"], "equal")
        self.assertFalse([c for c in self.calls() if c.startswith("frame-dump")])

    def test_a_pixel_names_the_item_and_the_position_only(self) -> None:
        core = self.altered("alpha", 5, pixels={(15, 12): 9, (105, 101): 3})
        result = self.judge(core)
        got = result["vectors"]["raster/alpha"]
        self.assertEqual((got["status"], got["line"]), ("differs", 2))
        self.assertEqual(got["where"], {"part": "pixels", "item": 1, "kind": "fill", "x": 15, "y": 12})
        self.assertEqual(result["vectors"]["raster/beta"], {"status": "equal"})
        self.assertEqual([c for c in self.calls() if c.startswith("frame-dump")], ["frame-dump raster/alpha.txt 5"])
        text = json.dumps(result)
        for forbidden in (frame_file(5, {(15, 12): 7}).hex()[:40], "stored"):
            self.assertNotIn(forbidden, text)
        self.assertEqual(set(got), {"status", "line", "call", "value", "where"})

    def test_only_the_first_differing_tick_of_a_vector_is_dumped(self) -> None:
        core = self.altered("alpha", 2, pixels={(15, 12): 7, (105, 101): 3})
        self.put(core, "alpha", 5, frame_file(5, {(15, 12): 8}))
        result = self.judge(core)
        self.assertEqual(result["vectors"]["raster/alpha"]["line"], 1)
        self.assertEqual(result["vectors"]["raster/alpha"]["where"]["item"], 2)
        self.assertEqual(result["vectors"]["raster/alpha"]["where"]["kind"], "sprite")
        self.assertEqual([c for c in self.calls() if c.startswith("frame-dump")], ["frame-dump raster/alpha.txt 2"])

    def test_a_pixel_outside_every_screen_item_has_no_item(self) -> None:
        core = self.altered("alpha", 5, pixels={(15, 12): 7, (300, 300): 1})
        where = self.judge(core)["vectors"]["raster/alpha"]["where"]
        self.assertEqual(where, {"part": "pixels", "item": None, "kind": None, "x": 300, "y": 300})

    def test_a_palette_or_header_difference(self) -> None:
        core = self.altered("alpha", 5, pixels={(15, 12): 9}, palette={3: 1, 9: 1})
        self.assertEqual(self.judge(core)["vectors"]["raster/alpha"]["where"], {"part": "palette", "entry": 3})
        self.put(core, "alpha", 5, frame_file(4, {(15, 12): 9}))
        self.assertEqual(self.judge(core)["vectors"]["raster/alpha"]["where"], {"part": "header"})

    def test_a_malformed_frame_dump_fails_the_vector_without_data(self) -> None:
        core = self.altered("alpha", 5, pixels={(1, 1): 1})
        for mode in ("badhex", "short"):
            result = self.judge(core, mode)
            got = result["vectors"]["raster/alpha"]
            self.assertEqual(set(got), {"status", "reason"}, mode)
            self.assertEqual(got["status"], "failed")
            self.assertEqual(result["verdict"], "failed")
            self.assertNotIn(frame_file(5, {(1, 1): 1}).hex()[:64], json.dumps(result))

    def test_a_core_with_only_the_kit_frames_fails_the_held_out_scenario(self) -> None:
        """A core that answers from the kit's frames has none of the held-out scenario's: it can't answer, only miss."""
        kit = self.where / "kit-frames"
        shutil.copytree(self.frames, kit)
        shutil.rmtree(kit / "beta")
        result = self.judge(kit)
        self.assertEqual(result["vectors"]["raster/alpha"], {"status": "equal"})
        beta = result["vectors"]["raster/beta"]
        self.assertEqual((beta["status"], beta["line"], beta["value"]), ("differs", 1, "missing"))
        self.assertNotIn("where", beta)
        self.assertEqual(result["verdict"], "differs")

    def test_the_lists_are_in_the_inputs_and_the_frames_are_not(self) -> None:
        with mock.patch.object(coregate, "LISTS", self.lists), mock.patch.object(coregate, "VECTORS", self.vectors):
            where = self.where / "inputs"
            where.mkdir()
            coregate.make_inputs(where, self.module, True)
        self.assertEqual((where / "raster" / "alpha.txt").read_text(), LIST_TEXT)
        self.assertEqual(sorted(p.name for p in where.rglob("*.bin")), [])
        self.assertFalse((where / "raster.json").exists())

    def test_without_a_game_directory(self) -> None:
        with mock.patch.object(coregate, "VECTORS", self.vectors):
            asked = coregate.judge(lambda inputs: ["false"], self.module, ("raster",))
        self.assertEqual(asked["groups"]["raster"]["status"], "failed")
        self.assertIn("--game-dir", asked["groups"]["raster"]["reason"])
        self.assertEqual(asked["verdict"], "failed")
        groups, skip = coregate.plan_groups(None, None)
        self.assertNotIn("raster", groups)
        self.assertEqual(skip, ("raster",))
        self.assertEqual(coregate.plan_groups(None, Path("/g")), (coregate.GROUPS, ()))
        self.assertEqual(coregate.plan_groups(["raster"], None), (("raster",), ()))

    def test_not_judged_does_not_count(self) -> None:
        with mock.patch.object(coregate, "VECTORS", self.vectors):
            result = coregate.judge(lambda inputs: ["false"], self.module, ("play",), skip=("raster",))
        self.assertEqual(result["groups"]["raster"], {"status": "not_judged"})
        self.assertEqual(result["verdict"], "not_judged")

    def test_a_group_judged_equal_beside_a_group_not_judged_is_equal(self) -> None:
        self.assertEqual(coregate.verdict_of({"a": {"status": "equal"}, "raster": {"status": "not_judged"}}), "equal")
        self.assertEqual(coregate.verdict_of({"raster": {"status": "not_judged"}, "play": {"status": "not_judged"}}),
                         "not_judged")
        self.assertEqual(coregate.verdict_of({}), "not_judged")
        self.assertEqual(coregate.verdict_of({"a": {"status": "differs"}, "b": {"status": "not_judged"}}), "differs")

    def test_the_game_directory_is_mounted_only_when_raster_is_judged(self) -> None:
        mounts = []

        class Box:
            def __init__(self, image, share, game_dir=None):
                mounts.append(game_dir)
                self.game_dir = game_dir
                self.core_game_dir = Path("/game") if game_dir is not None else None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def prefix(self):
                return []

        sys.path.insert(0, str(coregate.ROOT / "tools" / "cleanroom"))
        import coresandbox

        core = self.where / "sh"
        shutil.copyfile("/bin/sh", core)
        game = self.where / "game"
        game.mkdir()
        with mock.patch.object(coresandbox, "Sandbox", Box), mock.patch.object(coregate, "VECTORS", self.vectors), \
                mock.patch.object(coregate, "judge", return_value={"verdict": "equal"}) as judged:
            coregate.judge_submitted(core, self.module, self.where / "image", ("hash",), game)
            coregate.judge_submitted(core, self.module, self.where / "image", ("hash", "raster"), game)
        self.assertEqual(mounts, [None, game])
        self.assertIsNone(judged.call_args_list[0].kwargs["game_dir"])
        self.assertEqual(judged.call_args_list[1].kwargs["game_dir"], Path("/game"))

    def test_the_trusted_adapter_answers_from_the_stored_frames(self) -> None:
        import coreadapter
        calls, out = self.where / "calls", self.where / "out"
        calls.write_text(coregate.calls_text([["draw", "raster/alpha.txt", "2"], ["frame-dump", "raster/alpha.txt", "5"]]))
        with mock.patch.object(coregate, "FRAMES", self.frames):
            self.assertEqual(coreadapter.answer_raster(str(calls), str(out)), 0)
        draw, dump = out.read_text().splitlines()
        self.assertEqual(json.loads(draw.split("\t")[1]), self.body["vectors"][0]["results"][0][1])
        self.assertEqual(bytes.fromhex(json.loads(dump.split("\t")[1])), frame_file(5, {(15, 12): 7}))

    def test_first_difference_on_a_small_frame(self) -> None:
        def small(pixels: bytes) -> bytes:
            return b"BTFR" + struct.pack("<HHHHI", 1, 4, 2, 0, 1) + bytes(1024) + pixels

        items = ["fill other 0 0 4 2 1", "fill screen 2 0 4 1 1", "fill screen 0 1 4 2 1"]
        want = small(bytes(8))
        found = coregate.first_difference(want, small(bytes([0, 0, 0, 0, 0, 5, 0, 5])), items)
        self.assertEqual(found, {"part": "pixels", "item": 3, "kind": "fill", "x": 1, "y": 1})
        found = coregate.first_difference(want, small(bytes([0, 0, 0, 5, 0, 5, 0, 0])), items)
        self.assertEqual((found["item"], found["x"], found["y"]), (2, 3, 0))
        found = coregate.first_difference(want, small(bytes([5, 0, 0, 0, 0, 0, 0, 0])), items)
        self.assertEqual(found, {"part": "pixels", "item": None, "kind": None, "x": 0, "y": 0})


MADE_FAKE = RASTER_FAKE.replace('call[2] + ".bin")', 'call[2] + ".bin.xz")').replace(
    'data = open(path, "rb").read()', 'import lzma\n        data = lzma.decompress(open(path, "rb").read())')


class Made(unittest.TestCase):
    """The raster-made group on small stored data and a fake core, and the stored group against its tool."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="test-made-"))
        cls.script = cls.tmp / "fake.py"
        cls.script.write_text(MADE_FAKE % {"tools": str(coregate.ROOT / "tools")})
        cls.module = cls.tmp / "m.wasm"
        cls.module.write_bytes(b"\0asm\1\0\0\0")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def setUp(self) -> None:
        self.where = Path(tempfile.mkdtemp(dir=self.tmp))
        self.lists, self.frames, self.vectors = (self.where / n for n in ("lists", "frames", "core"))
        for d in (self.lists, self.frames, self.vectors):
            d.mkdir()
        (self.lists / "alpha.txt").write_text(LIST_TEXT)
        for tick in (0, 2, 5):
            self.put(self.frames, "alpha", tick, frame_file(tick, {(15, 12): 7}))
        self.log = self.where / "log"
        self.log.write_text("")

    def put(self, root: Path, name: str, tick: int, data: bytes) -> None:
        (root / name).mkdir(exist_ok=True)
        (root / name / ("%d.bin.xz" % tick)).write_bytes(lzma.compress(data))

    def judge(self, core_frames: Path, mode: str = "") -> dict:
        (self.vectors / "raster-made.json").write_text(coregate.dump(coregate.made_vectors(self.lists, self.frames)))
        env = {**os.environ, "FAKE_MODE": mode, "FAKE_FRAMES": str(core_frames), "FAKE_LOG": str(self.log)}

        def fixture(where: Path) -> list[str]:
            where.mkdir()
            return []

        patches = (mock.patch.object(coregate, "VECTORS", self.vectors), mock.patch.object(coregate, "MADE_LISTS", self.lists),
                   mock.patch.object(coregate, "MADE_FRAMES", self.frames),
                   mock.patch.object(coregate, "build_made_fixture", fixture))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, ("raster-made",), env=env)

    def test_it_needs_no_game_directory(self) -> None:
        groups, skip = coregate.plan_groups(None, None)
        self.assertIn("raster-made", groups)
        self.assertNotIn("raster-made", skip)

    def test_equal_and_the_vector_has_a_draw_for_each_tick(self) -> None:
        result = self.judge(self.frames)
        self.assertEqual(result["groups"]["raster-made"], {"status": "equal", "vectors": 1})
        self.assertEqual(coregate.made_vectors(self.lists, self.frames)["vectors"][0]["calls"],
                         [["draw", "raster-made/alpha.txt", t] for t in ("0", "2", "5")])
        self.assertFalse([c for c in self.calls() if c.startswith("frame-dump")])

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def test_a_pixel_names_the_item_and_the_position_only(self) -> None:
        core = self.where / "core-frames"
        shutil.copytree(self.frames, core)
        self.put(core, "alpha", 5, frame_file(5, {(15, 12): 9}))
        result = self.judge(core)
        got = result["vectors"]["raster-made/alpha"]
        self.assertEqual((got["status"], got["line"]), ("differs", 3))
        self.assertEqual(got["where"], {"part": "pixels", "item": 1, "kind": "fill", "x": 15, "y": 12})
        self.assertEqual([c for c in self.calls() if c.startswith("frame-dump")], ["frame-dump raster-made/alpha.txt 5"])

    def test_the_lists_are_in_the_inputs(self) -> None:
        with mock.patch.object(coregate, "VECTORS", self.vectors):
            (self.vectors / "raster-made").mkdir()
            (self.vectors / "raster-made" / "alpha.txt").write_text(LIST_TEXT)
            where = self.where / "inputs"
            where.mkdir()
            coregate.make_inputs(where, self.module)
        self.assertEqual((where / "raster-made" / "alpha.txt").read_text(), LIST_TEXT)

    def test_the_trusted_adapter_answers_from_the_stored_frames(self) -> None:
        import coreadapter
        calls, out = self.where / "calls", self.where / "out"
        calls.write_text(coregate.calls_text([["draw", "raster-made/alpha.txt", "2"]]))
        with mock.patch.object(coregate, "MADE_FRAMES", self.frames):
            self.assertEqual(coreadapter.answer_raster(str(calls), str(out), True), 0)
        self.assertEqual(json.loads(out.read_text().split("\t")[1]), coregate.frame_hashes(frame_file(2, {(15, 12): 7})))

    def test_the_stored_group_is_what_the_tool_and_the_frames_make(self) -> None:
        import rastermade
        stored = {p.stem: p.read_text() for p in coregate.MADE_LISTS.glob("*.txt")}
        self.assertEqual(stored, rastermade.lists())
        self.assertEqual(json.loads((coregate.VECTORS / "raster-made.json").read_text()), coregate.made_vectors())
        self.assertEqual(json.loads((coregate.MADE_DIR / "fixture.json").read_text()), rastermade.digests())
        for name in stored:
            frame = coregate.stored_frame(coregate.MADE, name, rastermade.TICK)
            self.assertIsNone(coregate.check_frame(frame), name)
            self.assertNotEqual(set(frame[16 + 1024:]), {3}, "%s draws nothing" % name)

    def test_the_lists_of_1342_reach_what_they_name(self) -> None:
        import rastermade
        from collections import Counter

        def colours(name: str) -> Counter:
            return Counter(coregate.stored_frame(coregate.MADE, name, rastermade.TICK)[16 + 1024:])

        self.assertEqual(set(colours("wrap-polygon-outside")) - {3}, {150})
        self.assertNotIn(160, colours("model-archive-order"))
        self.assertIn(90, colours("model-archive-order"))
        self.assertEqual(set(colours("dither-wide")), {0, 3})
        lists = rastermade.lists()
        for name in ("model-noz-structure-hv", "model-noz-lit-rows", "dither-wide"):
            self.assertIn(name, lists)
        self.assertEqual({line.split(" ")[22] for line in lists["model-noz-structure-hv"].splitlines() if line.startswith("model ")},
                         {"shv", "sh", "sv", "s", "hv", "h", "v", "-"})

    def test_the_fixture_rebuilds_as_stored(self) -> None:
        self.assertEqual(coregate.build_made_fixture(self.where / "fixture"), [])

    def test_the_tables_are_the_specs_for_the_retail_palette(self) -> None:
        import hashlib
        import rastermade
        data = (coregate.FRAMES / "display-tab-menu" / "20.bin").read_bytes()[16:16 + 1024]
        blend, shade, light, none = rastermade.tables([tuple(data[4 * i:4 * i + 3]) for i in range(256)])
        self.assertEqual(none, 0)
        self.assertEqual([hashlib.sha256(t).hexdigest() for t in (blend, shade, light)], [
            "93ec860f8a5cc85789c3d4b349f1c8f653eca7528a861594da073f9caa17f874",
            "0fb5eca91b7d339b39760f901ac8f071253fbfebefe84e6653647f8ab379db1c",
            "54ab5e151e3f44d73316c05b3155b2d8bdd16e74f3e00c9fd5abbb0242804cb7"])
        self.assertEqual(rastermade.hash_bytes(data), int("28d82e7e3b99a38e", 16))


FRAMES_FIRST_STORED = (
    ("combat-deaths", "commander-death", "display-chat-dither", "display-debug-overlay", "display-tab-menu",
     "orders-air-fights", "orders-factory", "ui-antinuke-range", "ui-build-menu", "ui-click-select", "ui-debug-keys",
     "ui-dialogs", "ui-scroll-groups", "ui-share-chat"),
    ("load-camera", "view-acid-plants", "view-defeat", "view-fleet", "view-fog-edges", "view-follow-structure",
     "view-mars-burn", "view-overlays", "view-steps", "view-victory"),
    ("view-bars-builds", "view-los-off-shots", "view-pause-pieces", "view-speed", "view-steps-pieces"),
    ("view-shadow-again",),
    ("ui-build-place", "ui-message-keys", "ui-score-panel", "ui-view-place"),
    ("ui-held-timers",),
    ("view-picture-again", "view-shadows-off"),
    ("view-anti-alias-off", "view-shading-off"),
    ("view-follow-held-shot",),
    ("load-input", "ui-big-selection", "ui-big-selection-b", "ui-download-pages",
     "ui-options-music-page", "ui-options-sound-pages", "ui-options-speed-undo", "ui-options-visual-restore",
     "ui-restart-dialog", "ui-share-flag", "ui-unit-info", "ui-watch-notice", "ui-watch-prompt"),
    ("ui-watch-speed",),
)


class HeldOut(unittest.TestCase):
    """The kit leaves out the held-out frames and their hashes, and nothing else."""

    def test_the_stored_file_is_what_dump_writes(self) -> None:
        """The kit's copy of raster.json is written with dump(), so it differs from the repository's only by its vectors."""
        text = (coregate.VECTORS / "raster.json").read_text()
        self.assertEqual(coregate.dump(json.loads(text)), text)

    def test_the_kit_copy_is_in_the_form_the_repository_has(self) -> None:
        """With no scenario left out, the kit's raster.json is the repository's file, byte for byte."""
        text = (coregate.VECTORS / "raster.json").read_text()
        kept = oraclekit.without_held_out({oraclekit.RASTER_VECTORS: text.encode()}, [])
        self.assertEqual(kept[oraclekit.RASTER_VECTORS].decode(), text)

    FILES = {"reference/frames/a/1.bin": "A1", "reference/frames/b/1.bin": "B1", "reference/frames/b/2.bin": "B2",
             "reference/views/b/1.bin": "V", "docs/a.md": "alpha\n"}
    VECTORS = json.dumps({"format": 1, "group": "raster", "vectors": [
        {"name": "a", "calls": [["draw", "raster/a.txt", "1"]], "results": [["draw", ["h", "p"]]]},
        {"name": "b", "calls": [["draw", "raster/b.txt", "1"]], "results": [["draw", ["h", "q"]]]}]})
    CONTENTS = test_oraclekit.CONTENTS + [("dir", "reference/frames", ""), ("dir", "reference/views", ""),
                                          ("file", oraclekit.RASTER_VECTORS, "")]

    def kit(self, held: str) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            extra = {**self.FILES, oraclekit.RASTER_VECTORS: self.VECTORS, oraclekit.HELD_OUT: held}
            root = test_oraclekit.repo(str(Path(tmp) / "r"), extra)
            out = Path(tmp) / "kit"
            oraclekit.export(root, out, True, {"records": {}}, self.CONTENTS, leaks=lambda files, root: [])
            return {p.relative_to(out).as_posix(): p.read_text() for p in out.rglob("*") if p.is_file()}

    def test_only_the_held_out_frames_and_vectors_are_missing(self) -> None:
        everything = self.kit("scenario\n")
        kit = self.kit("scenario\nb\n")
        self.assertEqual(sorted(set(everything) - set(kit)), ["reference/frames/b/1.bin", "reference/frames/b/2.bin"])
        self.assertEqual(set(kit) - set(everything), set())
        changed = sorted(p for p in kit if kit[p] != everything[p] and p != "MANIFEST.json")
        self.assertEqual(changed, [oraclekit.RASTER_VECTORS])
        self.assertEqual([v["name"] for v in json.loads(kit[oraclekit.RASTER_VECTORS])["vectors"]], ["a"])
        self.assertIn("reference/views/b/1.bin", kit)

    def test_a_name_with_no_frame_or_a_bad_list_is_refused(self) -> None:
        with self.assertRaises(oraclekit.Refusal):
            self.kit("scenario\nzzz\n")
        with self.assertRaises(oraclekit.Refusal):
            self.kit("b\n")

    def test_the_real_list_names_stored_scenarios(self) -> None:
        names = oraclekit.held_out((coregate.ROOT / oraclekit.HELD_OUT).read_text())
        stored = {p.name for p in coregate.FRAMES.iterdir()}
        self.assertTrue(names)
        self.assertEqual(sorted(n for batch in FRAMES_FIRST_STORED for n in batch), sorted(stored))
        self.assertEqual(names, sorted(n for batch in FRAMES_FIRST_STORED for n in sorted(batch)[1::2]))


def group_file(*vectors: tuple[str, list]) -> bytes:
    return coregate.dump({"format": 1, "group": "commands", "vectors": [
        {"name": n, "calls": [["c"]], "results": r} for n, r in vectors]}).encode()


class Frozen(unittest.TestCase):
    path = "reference/core/commands.json"
    base = {path: group_file(("a", ["1"]), ("b", ["2"])), "reference/core/commands/a.txt": b"x"}

    def failures(self, head: dict, unfrozen: set = frozenset()) -> list[str]:
        return coregate.frozen_failures(self.base, {**self.base, **head}, unfrozen)

    def test_a_changed_vector_fails(self):
        self.assertEqual(self.failures({self.path: group_file(("a", ["1"]), ("b", ["3"]))}),
                         ["reference/core/commands.json: vector b changed"])

    def test_a_removed_vector_or_group_fails(self):
        self.assertEqual(self.failures({self.path: group_file(("a", ["1"]))}),
                         ["reference/core/commands.json: vector b removed"])
        self.assertEqual(len(self.failures({self.path: None})), 2)

    def test_an_added_vector_passes(self):
        self.assertEqual(self.failures({self.path: group_file(("a", ["1"]), ("b", ["2"]), ("c", ["4"]))}), [])

    def test_a_changed_input_file_fails(self):
        self.assertEqual(self.failures({"reference/core/commands/a.txt": b"y"}),
                         ["reference/core/commands/a.txt: changed"])
        self.assertEqual(self.failures({"reference/core/commands/a.txt": None}),
                         ["reference/core/commands/a.txt: removed"])

    def test_a_group_with_a_new_row_may_change(self):
        head = {self.path: group_file(("a", ["9"])), "reference/core/commands/a.txt": b"y"}
        self.assertEqual(self.failures(head, {"commands"}), [])
        self.assertEqual(len(self.failures(head, {"hash"})), 3)

    def test_only_an_added_or_edited_row_unfreezes(self):
        row = {self.path: {"header": self.path, "major": "", "decision": "#1"}}
        edited = {self.path: {"header": self.path, "major": "", "decision": "#2"}}
        empty = {self.path: {"header": self.path, "major": "", "decision": ""}}
        self.assertEqual(coregate.unfrozen_groups({}, row), {"commands"})
        self.assertEqual(coregate.unfrozen_groups(row, edited), {"commands"})
        self.assertEqual(coregate.unfrozen_groups(row, row), set())
        self.assertEqual(coregate.unfrozen_groups({}, empty), set())


if __name__ == "__main__":
    unittest.main()
