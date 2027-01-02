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
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coregate
import eventdigest
import oraclekit
import presentationgate
import reference
import test_oraclekit

BUILD = coregate.ROOT / "build" / "modern"
FILES_ADAPTER = Path(os.environ.get("BT_FILES_ADAPTER", BUILD / "files_adapter.exe"))
ENGINE = FILES_ADAPTER.exists() and all((BUILD / n).exists() for n in (
    "core_state_adapter.exe", "core_wasm_adapter.exe", "core_console_adapter.exe", "core_map_adapter.exe",
    "core_runtime_adapter.exe", "replay_native_test.exe", "core_presentation_adapter.exe", "wind_meteors.wasm"))
GAME_DIR = Path(os.environ["BT_GAME_DIR"]) if os.environ.get("BT_GAME_DIR") else None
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
if mode == "stderr":
    sys.stderr.write("cannot read\\n--game: no such file\\n")
    sys.exit(2)
if mode == "spew":
    for _ in range(4096):
        sys.stderr.write("x" * 1024)
    sys.exit(2)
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
        return coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, (group,), env=env,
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
            self.assertNotIn("play", result["groups"])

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

    def test_a_failed_run_names_what_the_core_wrote_to_stderr(self) -> None:
        result = self.run_fake("stderr")
        reasons = {v["reason"] for v in result["vectors"].values()}
        self.assertEqual(reasons, {"exit status 2: cannot read --game: no such file"})
        self.assertEqual(result["groups"]["commands"]["reason"], "all %d vectors failed, the first with: exit status 2: "
                         "cannot read --game: no such file" % len(result["vectors"]))

    def test_the_stderr_in_a_reason_is_cut(self) -> None:
        reason = next(iter(self.run_fake("spew", "rand")["vectors"].values()))["reason"]
        self.assertEqual(reason, "exit status 2: " + "x" * coregate.PLAY_SHOWN + "...")

    def test_a_child_that_keeps_stderr_open_does_not_hold_up_the_run(self) -> None:
        script = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)']); "
                  "sys.stderr.write('left a child'); sys.stderr.flush(); sys.exit(2)")
        done: list[tuple[int, str]] = []
        runner = threading.Thread(target=lambda: done.append(coregate.run_core([sys.executable, "-c", script], self.tmp, 10)),
                                  daemon=True)
        began = time.time()
        runner.start()
        runner.join(8)
        self.assertEqual(done, [(2, "left a child")])
        self.assertLess(time.time() - began, 8)

    def test_a_group_that_differs_has_no_reason(self) -> None:
        result = self.run_fake("wrong")
        self.assertNotIn("reason", result["groups"]["commands"])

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

    def test_the_sidecar_has_the_sandbox_start(self) -> None:
        """timings() carries the seconds the sandbox took to start after a sandboxed judge, which judge() does not clear."""

        class Box:
            def __init__(self, image, share, game_dir=None):
                self.core_game_dir = None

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
            coregate.judge_submitted(core, self.module, self.tmp / "image", ("commands",))
        phases = coregate.timings()["phases"]
        self.assertIn("sandbox_start", phases)
        self.assertIn("vectors", phases)

    def test_play_starts_the_longest_scenarios_first(self) -> None:
        """The scenarios of the play group are started by their ticks, longest first, whatever their order in the plan."""
        names = ["console-economy", "long-greenhaven-8p", "mission-radius"]
        self.assertEqual(sorted(names, key=lambda n: -coregate.play_ticks(n)), ["long-greenhaven-8p", "mission-radius", "console-economy"])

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


class EngineRequired(unittest.TestCase):
    """BT_REQUIRE_ENGINE=1 (CI) makes a missing adapter or wine a failure, not a skip of the Engine tests."""

    @unittest.skipUnless(os.environ.get("BT_REQUIRE_ENGINE"), "BT_REQUIRE_ENGINE is not set")
    def test_the_engine_tests_can_run(self) -> None:
        self.assertTrue(ENGINE, "the modern build's adapters, wind_meteors.wasm or files_adapter.exe (BT_FILES_ADAPTER) are missing")
        self.assertTrue(shutil.which("wine"), "wine is not installed")


@unittest.skipUnless(ENGINE and shutil.which("wine"), "needs the modern build's adapters and wine")
class Engine(unittest.TestCase):
    """The in-repo engine is equal, and each fault makes its group differ."""

    def judge(self, groups, fault: str = "", game_dir: Path | None = None) -> dict:
        env = {**os.environ, "BT_CORE_FAULT": fault, "WINEDEBUG": "-all"}
        return coregate.judge(coregate.trusted_core, coregate.TRUSTED_MODULE, groups, env=env, game_dir=game_dir, native=True)

    def test_equal(self) -> None:
        groups, left = coregate.plan_groups((), GAME_DIR, trusted=True)
        if left:
            print("test_equal leaves out %s: set BT_GAME_DIR to judge them" % ", ".join(left), file=sys.stderr)
        result = self.judge(groups, game_dir=GAME_DIR)
        bad = sorted("%s (%s)" % (k, v["status"]) for k, v in result["vectors"].items() if v["status"] != "equal")
        self.assertEqual(result["verdict"], "equal", "not equal: %s\n%s" % (", ".join(bad) or "no vector named", json.dumps(result["groups"])))

    def test_faults(self) -> None:
        faults = {"hash": "hash_step", "rand": "rand_skip", "events": "events_continuation",
                  "commands": "commands_swap", "loader": "loader_class", "fuel": "fuel_budget", "host": "host_write",
                  "console": "console_byte", "engine_setup": "setup_line", "map_setup": "map_bucket"}
        for group, fault in faults.items():
            if group == coregate.SETUP_GROUP and (GAME_DIR is None or not (BUILD / "TotalA.exe").exists()):
                print("test_faults leaves out %s: it needs BT_GAME_DIR and build/modern/TotalA.exe" % group, file=sys.stderr)
                continue
            result = self.judge((group,), fault)
            self.assertEqual(result["groups"][group]["status"], "differs", fault)
            self.assertTrue(any(v["status"] == "differs" and v["line"] >= 1 for v in result["vectors"].values()))

    def test_console_byte_names_the_vector(self) -> None:
        result = self.judge(("console",), "console_byte")
        bad = {k for k, v in result["vectors"].items() if v["status"] != "equal"}
        self.assertIn("console/give-numbers", bad)

    def test_a_core_that_skips_the_seal_check_differs_on_its_vector_alone(self) -> None:
        result = self.judge(("host",), "host_seal")
        bad = {k for k, v in result["vectors"].items() if v["status"] != "equal"}
        self.assertEqual(bad, {"host/load_data_written", "host/load_data_written_again"})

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


def frame_file(tick: int, pixels: dict[tuple[int, int], int] | None = None, palette: dict[int, int] | None = None,
               size: tuple[int, int] = (640, 480)) -> bytes:
    """A frame file of a tick (640x480 unless `size`), black but for the given pixels and palette entries."""
    width, height = size
    body = bytearray(width * height)
    for (x, y), value in (pixels or {}).items():
        body[y * width + x] = value
    table = bytearray(1024)
    for entry, value in (palette or {}).items():
        table[4 * entry] = value
    return b"BTFR" + struct.pack("<HHHHI", 1, width, height, 0, tick) + bytes(table) + bytes(body)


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

    def test_a_scenario_at_another_size_gives_the_size_to_the_core(self) -> None:
        (self.scenarios / "delta.txt").write_text("map x\nscreen 1024 768\nframes 2\n")
        (self.lists / "delta.txt.xz").write_bytes(lzma.compress(LIST_TEXT.encode()))
        self.put(self.frames, "delta", 2, frame_file(2, size=(1024, 768)))
        body = coregate.raster_vectors(self.lists, self.frames, self.scenarios)
        by_name = {v["name"]: v for v in body["vectors"]}
        self.assertEqual(by_name["delta"]["calls"], [["draw", "raster/delta.txt", "2", "1024", "768"]])
        self.assertEqual(by_name["alpha"]["calls"], [["draw", "raster/alpha.txt", "2"], ["draw", "raster/alpha.txt", "5"]])
        self.put(self.frames, "delta", 2, frame_file(2))
        with self.assertRaisesRegex(ValueError, "not 1024x768"):
            coregate.raster_vectors(self.lists, self.frames, self.scenarios)

    def test_a_scenario_with_a_size_3_1c_does_not_offer_stops_the_record(self) -> None:
        (self.scenarios / "delta.txt").write_text("map x\nscreen 1000 700\nframes 2\n")
        (self.lists / "delta.txt.xz").write_bytes(lzma.compress(LIST_TEXT.encode()))
        with self.assertRaises(Exception):
            coregate.raster_vectors(self.lists, self.frames, self.scenarios)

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
        self.assertNotIn("play", groups)
        self.assertEqual(skip, ("raster", "play"))
        groups, skip = coregate.plan_groups(None, None, True)
        self.assertNotIn("engine_setup", groups)
        self.assertEqual(skip, ("raster", "play", "engine_setup"))
        self.assertEqual(coregate.plan_groups(None, Path("/g"), True), (coregate.GROUPS, ()))
        self.assertEqual(coregate.plan_groups(None, Path("/g")), (coregate.GROUPS, ()))
        self.assertEqual(coregate.plan_groups(["raster"], None), (("raster",), ()))

    def test_not_judged_does_not_count(self) -> None:
        with mock.patch.object(coregate, "VECTORS", self.vectors):
            result = coregate.judge(lambda inputs: ["false"], self.module, (), skip=("raster", "play"))
        self.assertEqual(result["groups"]["raster"], {"status": "not_judged"})
        self.assertEqual(result["groups"]["play"], {"status": "not_judged"})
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
            coregate.judge_submitted(core, self.module, self.where / "image", ("play",), game)
        self.assertEqual(mounts, [None, game, game])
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

    def test_a_stored_tdf_fixture_is_served_under_its_tdf_name(self) -> None:
        with mock.patch.object(coregate, "VECTORS", self.vectors):
            (self.vectors / "host" / "tdf").mkdir(parents=True)
            (self.vectors / "host" / "tdf" / "walk.tdf.txt").write_text("[A]\n{\n}\n")
            (self.vectors / "host" / "plain.txt").write_text("kept")
            where = self.where / "inputs"
            where.mkdir()
            coregate.make_inputs(where, self.module)
        self.assertEqual((where / "host" / "tdf" / "walk.tdf").read_text(), "[A]\n{\n}\n")
        self.assertFalse((where / "host" / "tdf" / "walk.tdf.txt").exists())
        self.assertEqual((where / "host" / "plain.txt").read_text(), "kept")
        for stored in coregate.VECTORS.rglob("*"):
            self.assertNotEqual(stored.suffix.lower(), ".tdf", stored)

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

    def test_the_lists_of_1735_tell_the_paths_apart(self) -> None:
        import rastermade
        lists = rastermade.lists()

        def items(name: str, kind: str, cache: str) -> list[list[str]]:
            return [w for w in (line.split(" ") for line in lists[name].splitlines()) if w[0] == kind and w[21] == cache]

        def live_and_moved(w: list[str]) -> bool:
            return any(int(f.split(",")[1]) & 3 == 1 and f.split(",")[5:] != ["0", "0", "0"] for f in w[23:])

        for w in items("model-k-path-live", "model", "k"):
            self.assertTrue(live_and_moved(w), w[20])
        for name in ("model-k-path-sea", "model-k-cargo-path"):
            self.assertTrue(any(int(w[11]) < 0 for w in items(name, "model", "k")), name)
        for w in items("model-k-path-sea", "model", "k"):
            self.assertLess(int(w[11]), 0, w[20])
        directions = {(n[22].replace("t", ""), k[22].replace("t", "")) for n in items("model-k-path-live", "model", "n")
                      for k in items("model-k-path-live", "model", "k") if n[20] == k[20]}
        self.assertEqual(directions, {("sz", "s"), ("s", "sz"), ("z", "-"), ("-", "z")})
        self.assertEqual({w[22] for w in items("model-k-cargo-path", "model", "k")}, {"z", "-", "sz", "s"})
        lines = [line.split(" ") for line in lists["model-cargo-drops-shadow"].splitlines() if line[:5] in ("model", "cargo")]
        for key in {w[20] for w in lines if w[0] == "cargo"}:
            order = [(w[0], w[21], w[22]) for w in lines if w[20] == key]
            self.assertEqual(order, [("model", "n", "s"), ("cargo", "n", "-"), ("model", "k", "s")], key)
        self.assertTrue(any(w[0] == "model" and w[21] == "k" and w[20] not in {c[20] for c in lines if c[0] == "cargo"} for w in lines))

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
    ("ui-exit-to-menu", "ui-unit-info-picture"),
    ("screen-hover-1600", "screen-options-1024", "screen-options-1600", "screen-panels-1024"),
    ("ui-chat-right-click",),
    ("screen-chat-1024",),
    ("frontend-music-orders", "frontend-music-undo", "ui-options-music-no-tracks"),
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


SCENARIO_TABLE = """# The commands

## 7. The scenarios of the core's verdict

| Scenario | Verdict | Reason |
| --- | --- | --- |
| alpha | judged | - |
| beta | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| gamma | left out | saves or loads a game: save and load are not in the core spec |
"""
KIND = next(iter(eventdigest.load_classes().values))
STATE = "00000000000000a1"
TRACE = "bt-trace 10\ncommit unknown\nscenario s\ngame_seed 1\ncrt_seed 1\nview_seed 1\nfpu_control_word 0x9001F\n" + "".join(
    "%d %s %s\n" % (tick, phase, STATE if phase == "tick" and tick == 1 else "00000000000000%02x" % (tick * 16 + n))
    for tick in (1, 2) for n, phase in enumerate(("units", "tick", "view")))
DIGEST = ("bt-digest 10\ntrace_format bt-trace 10\ncommit unknown\nscenario s\ngame_seed 1\ncrt_seed 1\nview_seed 1\n"
          "fpu_control_word 0x9001F\n1 %s %s %s\n2 %s %s %s\n" % (("1" * 16, STATE, "2" * 16, "3" * 16, "00000000000000" "21", "4" * 16)))
EVENTS = "bt-events 1\n1 units %s 0x0 1 2\n2 units %s 0x0 3\n" % (KIND, KIND)
DISPLAY = "bt-display-digest 1\nlog bt-display 1.2\n1 0 1 %s %s\n2 1 3 %s %s\n" % ("a" * 16, "b" * 16, "c" * 16, "d" * 16)
SOUND = "bt-sound 1\n0 stop_all - - - - -\n"
UI = "bt-ui 2\n1 scroll 3 4\n"
COMMANDS_RUN = "bt-commands 3\nunits 100 10\n1 interface - 1 KIND_999 0a0b\nend 1\n"
COMMANDS_NONE = "bt-commands 3\nunits 100 10\nend 1\n"
COMMANDS = "bt-interface 1\n1 KIND_999 payload 0a0b\n"
SETUP = "# bt-setup 1\nmap X\n"
CHANGES = {"trace": ("1 tick " + STATE, "1 tick 00000000000000a2"), "events": ("1 tick 1 ", "1 tick 2 "),
           "display": ("d" * 16, "e" * 16), "sound": ("stop_all", "stop_al1"), "ui": ("scroll 3 4", "scroll 3 5"),
           "commands": ("0a0b", "0a0c"), "setup": ("map X", "map Y")}
OUTPUTS = {"trace": TRACE, "events": eventdigest.digest_text(EVENTS), "display": DISPLAY, "sound": SOUND, "ui": UI, "commands": COMMANDS_RUN,
           "setup": SETUP}
def scopes_text(frames: list[tuple[int, int]], tail: int = 0) -> str:
    """A scopes.txt of frames given as (tick, the number of sound requests they count) and a tail of `tail` requests."""
    empty = presentationgate.EMPTY_DIGEST
    rows = ["%d %d %s %d %s" % (n, tick, " ".join(["0"] * 9), count, empty) for n, (tick, count) in enumerate(frames, 1)]
    return "\n".join([presentationgate.SCOPES_HEADER, *rows, "tail %d %s" % (tail, empty)]) + "\n"


PLAY_FAKE = """
import os, shutil, sys
mode, answers = os.environ.get("FAKE_MODE", ""), os.environ["FAKE_ANSWERS"]
assert sys.argv[1] == "play" and sys.argv[2] == "--game" and sys.argv[5] == "--out", sys.argv
name, out = os.path.basename(sys.argv[4])[:-4], sys.argv[6]
assert os.path.isfile(sys.argv[4]) and os.path.isdir(out) and os.listdir(out) == []
if mode == "crash":
    os.abort()
if mode == "exit":
    sys.exit(3)
if mode == "hang" or (mode.endswith("hang-beta") and name == "beta"):
    import time
    time.sleep(30)
for kind, file in %(files)r.items():
    src = os.path.join(answers, name, file)
    if not os.path.exists(src) or mode == "silent" or (mode in ("bare", "bare-hang-beta") and kind not in ("trace", "events")):
        continue
    if mode == "no-" + kind:
        continue
    text = open(src, newline="", encoding="latin-1").read()
    if mode == "change-" + kind:
        old, new = %(changes)r[kind]
        assert old in text
        text = text.replace(old, new, 1)
    if mode == "link-" + kind:
        os.symlink(os.environ["FAKE_TARGET"], os.path.join(out, file))
        continue
    if mode == "junk-" + kind:
        text = "junk\\n"
    if mode == "big-" + kind:
        text += "x" * 5000
    if mode == "badtick-" + kind:
        text += "\\n\xb2 1 2 3 4\\n" + "1" * 5000 + " 1 2 3 4\\n\xb2 tick 1 2 3\\n" + "1" * 5000 + " tick 1 2 3\\n"
    with open(os.path.join(out, file), "w", newline="", encoding="latin-1") as f:
        f.write(text)
if mode == "write-crash":
    sys.exit(3)
"""


class Play(unittest.TestCase):
    """The play group on a fake core, over a small reference tree made here."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="test-coregate-play-"))
        ref = cls.tmp / "reference"
        for sub in ("traces", "events", "display", "sounds", "ui", "commands", "setup", "scenarios", "presentation"):
            (ref / sub).mkdir(parents=True)
        for name, extra in (("alpha", "ticks 2\n"), ("beta", "ticks 2\ninput 1 key down 65\n"), ("gamma", "load alpha\n")):
            (ref / "scenarios" / (name + ".txt")).write_text(extra)
        for name in ("alpha", "beta"):
            (ref / "traces" / (name + ".txt")).write_text(DIGEST)
            (ref / "events" / (name + ".txt")).write_text(eventdigest.digest_text(EVENTS))
            (ref / "display" / (name + ".txt")).write_text(DISPLAY)
            (ref / "sounds" / (name + ".txt")).write_text(SOUND)
            (ref / "presentation" / name).mkdir()
            (ref / "presentation" / name / "scopes.txt.xz").write_bytes(lzma.compress(scopes_text([(0, 1), (1, 0)]).encode()))
            (ref / "ui" / (name + ".txt")).write_text(UI)
        (ref / "commands" / "beta.txt").write_text(COMMANDS)
        (ref / "setup" / "beta.txt").write_text(SETUP)
        cls.reference = ref
        cls.table = cls.tmp / "commands.md"
        cls.table.write_text(SCENARIO_TABLE)
        cls.answers = cls.tmp / "answers"
        for name in ("alpha", "beta"):
            (cls.answers / name).mkdir(parents=True)
            for kind, file in coregate.PLAY_FILE.items():
                if name == "alpha" and kind == "setup":
                    continue
                text = COMMANDS_NONE if name == "alpha" and kind == "commands" else OUTPUTS[kind]
                (cls.answers / name / file).write_text(text)
        cls.script = cls.tmp / "play.py"
        cls.script.write_text(PLAY_FAKE % {"files": coregate.PLAY_FILE, "changes": CHANGES})
        cls.module = cls.tmp / "m.wasm"
        cls.module.write_bytes(b"\0asm\1\0\0\0")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def play(self, mode: str = "", scenarios: tuple[str, ...] = (), required: tuple[str, ...] = ("play",),
             target: Path | None = None, jobs: int = 8, **limits) -> dict:
        env = {**os.environ, "FAKE_MODE": mode, "FAKE_ANSWERS": str(self.answers), "FAKE_TARGET": str(target)}
        with mock.patch.object(coregate, "REFERENCE", self.reference), mock.patch.object(coregate, "COMMANDS_DOC", self.table), \
                mock.patch.object(coregate, "SCENARIOS", self.reference / "scenarios"), \
                mock.patch.object(coregate, "PLAYMADE", self.tmp / "playmade"), \
                mock.patch.object(presentationgate, "PRESENTATIONS", self.reference / "presentation"), \
                mock.patch.multiple(coregate, **{"PLAY_SHOWN": coregate.PLAY_SHOWN, **limits}):
            return coregate.judge(lambda inputs: [sys.executable, str(self.script)], self.module, ("play",), env=env,
                                  game_dir=Path("/game"), scenarios=scenarios, required=required, jobs=jobs)

    def test_the_stored_outputs_are_equal(self) -> None:
        result = self.play()
        self.assertEqual(result["verdict"], "equal")
        play = result["groups"]["play"]
        self.assertEqual(play["status"], "equal")
        self.assertEqual(play["vectors"], 2)
        self.assertEqual({k: v["status"] for k, v in play["kinds"].items()}, {k: "equal" for k in coregate.PLAY_KINDS})
        self.assertEqual(play["kinds"]["setup"]["vectors"], 1)
        self.assertEqual(play["kinds"]["trace"]["vectors"], 2)
        self.assertNotIn("play/beta/events", [k for k, v in result["vectors"].items() if v["status"] != "equal"])

    def test_each_kind_that_changes_differs_on_that_kind_alone(self) -> None:
        for kind in coregate.PLAY_KINDS:
            result = self.play("change-" + kind, ("beta",))
            play = result["groups"]["play"]
            self.assertEqual(result["verdict"], "differs", kind)
            self.assertEqual({k: v["status"] for k, v in play["kinds"].items() if k != kind},
                             {k: "equal" for k in coregate.PLAY_KINDS if k != kind}, kind)
            self.assertEqual(play["kinds"][kind]["status"], "differs", kind)
            self.assertEqual(result["vectors"]["play/beta/" + kind]["status"], "differs", kind)

    def test_an_interface_record_in_a_scenario_with_no_input_differs(self) -> None:
        with mock.patch.object(coregate, "REFERENCE", self.reference):
            found = coregate.play_compare("commands", "alpha", COMMANDS_RUN)
            self.assertEqual(found["status"], "differs")
            self.assertEqual(found["line"], 2)
            self.assertEqual(coregate.play_compare("commands", "alpha", COMMANDS_NONE), {"status": "equal"})

    def test_the_kind_that_commands_left_out_names_is_left_out_of_the_commands(self) -> None:
        run = COMMANDS_RUN.replace("end 1\n", "2 interface - 1 KIND_998 0c0d\nend 2\n")
        with mock.patch.object(coregate, "REFERENCE", self.reference):
            self.assertEqual(coregate.play_compare("commands", "beta", run)["status"], "differs")
            with mock.patch.dict(reference.COMMANDS_LEFT_OUT, {"beta": ("KIND_998", "a test")}):
                self.assertEqual(coregate.play_compare("commands", "beta", run),
                                 {"status": "equal", "left_out": "1 KIND_998 command(s) left out"})
                self.assertEqual(coregate.play_compare("commands", "beta", COMMANDS_RUN), {"status": "equal"})
            with mock.patch.dict(reference.COMMANDS_LEFT_OUT, {"beta": ("KIND_999", "a test")}):
                self.assertEqual(coregate.play_compare("commands", "beta", run)["status"], "differs")

    def test_the_first_difference_is_named(self) -> None:
        def first(kind: str) -> dict:
            return self.play("change-" + kind, ("beta",))["vectors"]["play/beta/" + kind]

        self.assertEqual(first("trace"), {"status": "differs", "tick": 1, "field": "state", "value": "00000000000000a2"})
        self.assertEqual(first("events")["tick"], 1)
        self.assertEqual(first("events")["field"], "count")
        self.assertEqual(first("events")["value"], "2")
        self.assertEqual(first("display"), {"status": "differs", "line": 4, "field": "set", "value": "e" * 16, "tick": 1})
        self.assertEqual(first("sound"), {"status": "differs", "line": 2, "field": "line", "value": "0 stop_al1 - - - - -",
                                          "tick": 0})
        self.assertEqual(first("ui")["line"], 2)
        self.assertEqual(first("commands")["line"], 2)
        self.assertEqual(first("setup"), {"status": "differs", "line": 2, "field": "line", "value": "map Y"})

    def test_a_core_with_traces_and_events_only_is_judged_on_them(self) -> None:
        result = self.play("bare")
        play = result["groups"]["play"]
        self.assertEqual(result["verdict"], "equal")
        self.assertEqual(play["vectors"], 1)
        self.assertEqual({k: v["status"] for k, v in play["kinds"].items()},
                         {"trace": "equal", "events": "equal", **{k: "not_judged" for k in coregate.PLAY_KINDS[2:]}})
        self.assertEqual(sorted(result["vectors"]), ["play/alpha/events", "play/alpha/trace"])

    def test_a_kind_is_not_judged_when_one_file_is_missing(self) -> None:
        result = self.play("no-sound")
        self.assertEqual(result["verdict"], "equal")
        self.assertEqual(result["groups"]["play"]["kinds"]["sound"], {"status": "not_judged"})
        self.assertEqual(result["groups"]["play"]["kinds"]["ui"]["vectors"], 2)

    def test_a_missing_trace_or_event_log_fails(self) -> None:
        for kind, file in (("trace", "trace.txt"), ("events", "events.txt")):
            result = self.play("no-" + kind)
            self.assertEqual(result["vectors"]["play/alpha/" + kind], {"status": "failed", "reason": "no " + file})
            self.assertEqual(result["verdict"], "failed")

    def test_a_malformed_file_fails_its_kind(self) -> None:
        for kind in ("trace", "events", "commands"):
            result = self.play("junk-" + kind, ("beta",))
            self.assertEqual(result["vectors"]["play/beta/" + kind]["status"], "failed", kind)
            self.assertIn("malformed", result["vectors"]["play/beta/" + kind]["reason"])

    def test_a_run_that_fails_fails_the_scenario(self) -> None:
        for mode, reason in (("exit", "exit status 3"), ("crash", "exit status -6")):
            result = self.play(mode, ("alpha",))
            self.assertEqual(result["vectors"]["play/alpha"], {"status": "failed", "reason": reason})
            self.assertEqual(result["groups"]["play"]["kinds"]["trace"], {"status": "failed", "vectors": 1})
            self.assertEqual(result["verdict"], "failed")

    def test_a_core_with_no_scenario_mode_is_not_judged_unless_asked(self) -> None:
        for mode in ("silent", "exit"):
            result = self.play(mode, required=())
            self.assertEqual(result["groups"]["play"]["status"], "not_judged", mode)
            self.assertEqual(result["vectors"], {})
            self.assertEqual(result["verdict"], "not_judged")
            self.assertEqual(self.play(mode)["verdict"], "failed", mode)

    def test_a_file_over_the_limit_fails_its_kind(self) -> None:
        for kind in ("trace", "events", "sound"):
            result = self.play("big-" + kind, ("alpha",), PLAY_LIMIT=1000)
            self.assertEqual(result["vectors"]["play/alpha/" + kind],
                             {"status": "failed", "reason": "%s is larger than 1000 bytes" % coregate.PLAY_FILE[kind]})
            self.assertEqual(result["vectors"]["play/alpha/ui"]["status"], "equal")
        result = self.play("badtick-ui", ("alpha",), PLAY_LINES=2)
        self.assertEqual(result["vectors"]["play/alpha/ui"],
                         {"status": "failed", "reason": "ui.txt has more than 2 lines"})

    def test_a_run_that_times_out_fails_and_is_not_read(self) -> None:
        result = self.play("hang", ("alpha",), PLAY_TIMEOUT=1)
        self.assertEqual(result["vectors"], {"play/alpha": {"status": "failed", "reason": "timed out after 1 s"}})
        self.assertEqual(result["verdict"], "failed")

    def test_the_group_stops_after_a_few_timeouts(self) -> None:
        result = self.play("hang", ("alpha", "beta"), jobs=1, PLAY_TIMEOUT=1, PLAY_MAX_TIMEOUTS=1)
        self.assertEqual(result["vectors"]["play/alpha"]["reason"], "timed out after 1 s")
        self.assertEqual(result["vectors"]["play/beta"], {"status": "failed", "reason": "not run: 1 runs timed out"})
        self.assertEqual(result["groups"]["play"]["status"], "failed")

    def test_a_presentation_scenario_that_times_out_does_not_stop_the_judged_ones(self) -> None:
        """beta needs the presentation. With PLAY_MAX_TIMEOUTS=1 its unread timeout must not turn a judged scenario into `not run`."""
        with mock.patch.object(coregate, "play_ticks", side_effect=lambda n: 10 if n == "beta" else 1):
            result = self.play("bare-hang-beta", jobs=1, PLAY_TIMEOUT=1, PLAY_MAX_TIMEOUTS=1)
        self.assertEqual(result["vectors"]["play/alpha/trace"]["status"], "equal")
        self.assertEqual(result["groups"]["play"]["vectors"], 1)
        self.assertNotIn("play/beta", result["vectors"])
        shown = self.play("hang-beta", jobs=1, PLAY_TIMEOUT=1, PLAY_MAX_TIMEOUTS=1)
        self.assertEqual(shown["vectors"]["play/alpha/trace"]["status"], "equal")
        self.assertEqual(shown["vectors"]["play/beta"], {"status": "failed", "reason": "timed out after 1 s"})

    def test_a_core_that_writes_and_then_crashes_is_judged(self) -> None:
        result = self.play("write-crash", required=())
        self.assertEqual(result["groups"]["play"]["status"], "failed")
        self.assertEqual(result["vectors"]["play/alpha"], {"status": "failed", "reason": "exit status 3"})
        self.assertEqual(result["verdict"], "failed")

    def test_a_tick_word_that_is_no_number_does_not_crash_the_gate(self) -> None:
        extra = coregate.line_items("a\n\n\xb2")
        self.assertEqual(coregate.play_difference(coregate.line_items("a\n"), extra),
                         {"status": "differs", "line": 3, "field": "line", "value": "\xb2"})
        long = coregate.play_difference(coregate.line_items("a\n"), coregate.line_items("a\n\n" + "1" * 5000))
        self.assertEqual(long["status"], "differs")
        self.assertNotIn("tick", long)
        self.assertLess(len(long["value"]), 300)
        for kind in ("events", "display", "sound", "ui", "commands", "trace"):
            result = self.play("badtick-" + kind, ("beta",))
            self.assertIn(result["vectors"]["play/beta/" + kind]["status"], ("differs", "failed"), kind)
            self.assertLess(len(json.dumps(result["vectors"]["play/beta/" + kind])), 1000, kind)

    def test_a_differing_tick_names_the_cores_kinds_lines_when_it_wrote_them(self) -> None:
        a, b = self.ordered_kinds()
        text = eventdigest.digest_text(EVENTS).replace("1 tick 1 ", "1 tick 2 ")
        with mock.patch.object(coregate, "REFERENCE", self.reference):
            self.assertNotIn("kinds", coregate.play_compare("events", "beta", text).keys())
            got = coregate.play_compare("events", "beta", text + "1 kinds %d %d %s\n" % (a, b, "5" * 16))
        self.assertEqual(got["kinds"], [[a, b, "5" * 16]])
        self.assertEqual(got["status"], "differs")

    def ordered_kinds(self) -> tuple[int, int]:
        return next((a, b) for a, b in eventdigest.load_classes().pairs if a != b)

    def explained(self, found: dict) -> str:
        a, b = self.ordered_kinds()
        names = {v: k for k, v in eventdigest.load_classes().values.items()}
        log = "bt-events 1\n" + "".join("3 units %s 0x0 %d\n" % (names[kind], n) for kind, n in ((a, 1), (a, 2), (b, 1)))
        _, records = eventdigest.parse_log(log)
        return coregate.explain_text("alpha", {"tick": 3, "field": "ordered", "value": "f" * 16, **found}, records,
                                     eventdigest.tick_line("3", records))

    def test_the_explanation_without_the_cores_lines_names_the_reference_kinds(self) -> None:
        a, b = self.ordered_kinds()
        text = self.explained({})
        self.assertIn("events of alpha differ at tick 3, field ordered", text)
        self.assertIn("its tick line equals the stored one", text)
        self.assertIn("module side has no per-kind digests", text)
        self.assertIn("reference kinds whose order can have moved", text)
        self.assertIn(coregate.kind_name(a), text.splitlines()[-1])

    def test_the_explanation_with_the_cores_lines_names_both_sides(self) -> None:
        a, b = self.ordered_kinds()
        names = {v: k for k, v in eventdigest.load_classes().values.items()}
        log = "bt-events 1\n" + "".join("3 units %s 0x0 %d\n" % (names[kind], n) for kind, n in ((a, 1), (a, 2), (b, 1)))
        _, records = eventdigest.parse_log(log)
        theirs = [[x, y, "%016x" % h if (x, y) != (a, b) else "0" * 16] for x, y, h in eventdigest.projection_hashes(records)]
        text = self.explained({"kinds": theirs})
        self.assertNotIn("no per-kind digests", text)
        self.assertIn("<- differs", text)
        self.assertIn("first differing projection: " + " / ".join((coregate.kind_name(a), coregate.kind_name(b))), text)
        self.assertIn("0" * 16, text)
        equal = self.explained({"kinds": [[x, y, "%016x" % h] for x, y, h in eventdigest.projection_hashes(records)]})
        self.assertIn("every projection of the core equals the reference's", equal)

    def test_the_full_log_is_not_the_digest(self) -> None:
        with mock.patch.object(coregate, "REFERENCE", self.reference):
            found = coregate.play_compare("events", "alpha", EVENTS)
        self.assertEqual(found, {"status": "failed", "reason": "malformed events.txt: the first line is not `bt-event-digest 2`"})

    def test_the_trusted_adapter_writes_the_digest_of_the_log(self) -> None:
        import coreadapter
        import tracediff
        run = self.tmp / "adapter" / "run"
        run.mkdir(parents=True)
        (run / "trace.txt").write_text(TRACE)
        (run / "events.txt").write_text(EVENTS)
        (run / "sound.txt").write_text(SOUND)
        out = self.tmp / "adapter-out"
        out.mkdir()
        with mock.patch.object(tracediff, "play", return_value=run) as played:
            self.assertEqual(coreadapter.answer_play(["--game", "/game", "scenarios/alpha.txt", "--out", str(out)]), 0)
        self.assertEqual(played.call_args.args[4], coregate.PLAY_TIMEOUT - 60)
        self.assertEqual((out / "events.txt").read_text(), eventdigest.digest_text(EVENTS))
        self.assertEqual((out / "trace.txt").read_text(), TRACE)
        self.assertEqual(sorted(os.listdir(out)), ["events.txt", "sound.txt", "trace.txt"])
        self.assertFalse(run.parent.exists())

    def test_a_header_line_that_differs_has_no_tick(self) -> None:
        with mock.patch.object(coregate, "REFERENCE", self.reference):
            found = coregate.play_compare("display", "alpha", DISPLAY.replace("bt-display-digest 1", "bt-display-digest 2"))
        self.assertEqual(found, {"status": "differs", "line": 1, "field": "header", "value": "bt-display-digest 2"})

    def test_a_link_is_not_followed(self) -> None:
        marker = Path(tempfile.mkdtemp(dir=self.tmp)) / "marker"
        marker.write_text("HOST-SECRET-MARKER\n")
        for kind in ("trace", "sound"):
            result = self.play("link-" + kind, ("alpha",), target=marker)
            self.assertEqual(result["vectors"]["play/alpha/" + kind]["reason"], "%s is not a regular file" % coregate.PLAY_FILE[kind])
            self.assertNotIn("HOST-SECRET-MARKER", json.dumps(result))

    def test_the_stored_values_are_not_in_the_result(self) -> None:
        text = json.dumps(self.play("change-display", ("beta",)))
        self.assertNotIn("c" * 16, text)
        self.assertNotIn("d" * 16, text)

    def test_scenarios_name_what_is_played(self) -> None:
        self.assertEqual(self.play("", ("alpha",))["groups"]["play"]["vectors"], 1)
        self.assertEqual(self.play("", ("beta",))["groups"]["play"]["kinds"]["commands"]["vectors"], 1)
        with mock.patch.object(coregate, "COMMANDS_DOC", self.table), mock.patch.object(coregate, "SCENARIOS", self.reference / "scenarios"), \
                mock.patch.object(coregate, "PLAYMADE", self.tmp / "playmade"):
            with self.assertRaises(coregate.CouldNotRun):
                coregate.play_plan(("gamma",))
            self.assertEqual(coregate.play_plan(), (["alpha"], ["beta"]))

    def test_without_a_game_directory(self) -> None:
        result = coregate.judge(lambda inputs: ["false"], self.module, ("play",))
        self.assertEqual(result["groups"]["play"]["status"], "failed")
        self.assertIn("--game-dir", result["groups"]["play"]["reason"])

    def test_the_inputs_hold_the_scenario_and_an_empty_directory(self) -> None:
        with mock.patch.object(coregate, "SCENARIOS", self.reference / "scenarios"):
            where = Path(tempfile.mkdtemp(dir=self.tmp))
            fds = coregate.prepare_play(where, ["alpha", "beta"])
            try:
                self.assertEqual(sorted(p.name for p in (where / "scenarios").iterdir()), ["alpha.txt", "beta.txt"])
                self.assertEqual(sorted(p.name for p in (where / "play").iterdir()), ["alpha", "beta"])
                self.assertEqual(os.listdir(fds["alpha"]), [])
            finally:
                for fd in fds.values():
                    os.close(fd)


class PlaySound(unittest.TestCase):
    """A core's sound.txt is judged as the presentation gate judges a module's: stamps by frame, the tail left out."""

    FRAMES = [(0, 0), (3, 1), (6, 1), (9, 0)]

    @staticmethod
    def log(*lines: str) -> str:
        return "".join(line + "\n" for line in ("bt-sound 1", *lines))

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-coregate-sound-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "scenarios").mkdir()
        self.patches = [mock.patch.object(coregate, "SCENARIOS", self.tmp / "scenarios"),
                        mock.patch.object(presentationgate, "PRESENTATIONS", self.tmp / "presentation")]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def judged(self, stored: str, got: str, frames=None, tail: int = 0, scenario: str = "ticks 9\n", native: bool = False) -> dict:
        (self.tmp / "scenarios" / "s.txt").write_text(scenario)
        (self.tmp / "presentation" / "s").mkdir(parents=True, exist_ok=True)
        (self.tmp / "presentation" / "s" / "scopes.txt.xz").write_bytes(
            lzma.compress(scopes_text(frames or self.FRAMES, tail).encode()))
        return coregate.sound_compare("s", got, stored, native)

    def test_a_stamp_at_its_frames_tick_the_tick_before_and_the_next_frames_tick_pass(self) -> None:
        stored = self.log("3 play A", "6 play B")
        for first, second in (("3", "6"), ("2", "5"), ("3", "5")):
            got = self.log("%s play A" % first, "%s play B" % second)
            self.assertEqual(self.judged(stored, got), {"status": "equal"}, (first, second))
        carried = self.log("2 play A", "5 play B")
        self.assertEqual(self.judged(carried, self.log("3 play A", "6 play B")), {"status": "equal"})
        self.assertEqual(self.judged(self.log("4 play A", "5 play B"), self.log("6 play A", "6 play B")), {"status": "equal"})

    def test_another_stamp_differs(self) -> None:
        stored = self.log("3 play A", "6 play B")
        for got in (self.log("4 play A", "6 play B"), self.log("3 play A", "8 play B"), self.log("0 play A", "6 play B")):
            found = self.judged(stored, got)
            self.assertEqual(found["status"], "differs", got)
        found = self.judged(stored, self.log("3 play A", "7 play B"))
        self.assertEqual((found["status"], found["line"], found["field"], found["value"]), ("differs", 3, "line", "7 play B"))

    def test_a_missing_and_an_extra_request_differ(self) -> None:
        stored = self.log("3 play A", "6 play B")
        missing = self.judged(stored, self.log("3 play A"))
        self.assertEqual((missing["status"], missing["line"], missing["value"]), ("differs", 3, ""))
        extra = self.judged(stored, self.log("3 play A", "6 play B", "6 play C"))
        self.assertEqual((extra["status"], extra["line"], extra["value"]), ("differs", 4, "6 play C"))
        other = self.judged(stored, self.log("3 play A", "6 play C"))
        self.assertEqual(other["status"], "differs")

    def test_a_tail_request_is_left_out_and_counted(self) -> None:
        stored = self.log("3 play A", "6 play B", "10 play C", "10 play D")
        found = self.judged(stored, self.log("3 play A", "6 play B"), self.FRAMES, tail=2)
        self.assertEqual(found, {"status": "equal", "left_out": "2 tail requests left out"})
        self.assertEqual(self.judged(self.log("3 play A", "6 play B", "10 play C"), self.log("3 play A", "6 play B"), tail=1),
                         {"status": "equal", "left_out": "1 tail request left out"})
        wrong = self.judged(stored, self.log("3 play A", "6 play X"), tail=2)
        self.assertEqual(wrong["status"], "differs")
        self.assertEqual(wrong["left_out"], "2 tail requests left out")

    def test_a_request_of_a_frame_is_not_a_tail_request(self) -> None:
        stored = self.log("3 play A", "6 play B", "10 play C")
        found = self.judged(stored, self.log("3 play A"), tail=1)
        self.assertEqual(found["status"], "differs")
        self.assertEqual(found["line"], 3)

    def test_a_core_line_after_the_last_frame_is_left_out_too(self) -> None:
        stored = self.log("3 play A", "6 play B")
        self.assertEqual(self.judged(stored, self.log("3 play A", "6 play B", "10 play C")), {"status": "equal"})

    def test_requests_that_no_frame_counts_are_the_tail_of_a_run_that_quits(self) -> None:
        stored = self.log("3 play A", "6 play B", "6 play C", "6 play D")
        self.assertEqual(self.judged(stored, self.log("3 play A", "6 play B")),
                         {"status": "equal", "left_out": "2 tail requests left out"})
        self.assertEqual(self.judged(stored, self.log("3 play A", "6 play B", "6 play C"))["status"], "differs")

    def test_a_scripted_qbuild_sound_is_left_out_and_the_viewers_is_not(self) -> None:
        scenario = "local_player 0\norder 6 0:ARMLAB:1 qbuild ARMCK\norder 6 1:CORLAB:1 qbuild CORCK\n"
        stored = self.log("3 play A", "6 play ADDBUILD -585", "6 play ADDBUILD -585")
        frames = [(0, 0), (3, 1), (6, 2)]
        found = self.judged(stored, self.log("3 play A", "6 play ADDBUILD -585"), frames, scenario=scenario)
        self.assertEqual(found, {"status": "equal", "left_out": "1 scripted qbuild request left out"})
        self.assertEqual(self.judged(stored, self.log("3 play A"), frames, scenario=scenario)["status"], "differs")
        extra = self.judged(stored, self.log("3 play A", "6 play ADDBUILD -585", "6 play ADDBUILD -585"), frames, scenario=scenario)
        self.assertEqual(extra["status"], "differs")

    def test_the_in_repo_engine_plays_the_script_and_the_tail(self) -> None:
        scenario = "order 6 0:ARMSILO:1 qbuild MAKENUKE 1\n"
        stored = self.log("3 play A", "6 play ADDBUILD -585", "10 play C")
        frames = [(0, 0), (3, 1), (6, 1)]
        found = self.judged(stored, stored, frames, tail=1, scenario=scenario, native=True)
        self.assertEqual(found, {"status": "equal", "left_out": "1 tail request left out"})
        missing = self.judged(stored, self.log("3 play A", "10 play C"), frames, tail=1, scenario=scenario, native=True)
        self.assertEqual(missing["status"], "differs")

    def test_a_native_file_shorter_than_the_tail_differs(self) -> None:
        tail = ["10 play %s" % c for c in "CDEFG"]
        stored = self.log("3 play A", "6 play B", *tail)
        frames = [(0, 0), (3, 1), (6, 1)]
        self.assertEqual(self.judged(stored, stored, frames, tail=5, native=True),
                         {"status": "equal", "left_out": "5 tail requests left out"})
        for got in (self.log("3 play A"), self.log("3 play A", "6 play B"), self.log("3 play A", "6 play B", "10 play C")):
            self.assertEqual(self.judged(stored, got, frames, tail=5, native=True)["status"], "differs", got)

    def test_a_stamp_in_a_digit_that_is_not_ascii_differs_without_a_crash(self) -> None:
        stored = self.log("3 play A")
        for stamp in ("\xb2", "\xb3", "\xb9", "\u0663"):
            found = self.judged(stored, self.log("%s play A" % stamp), [(0, 0), (3, 1)])
            self.assertEqual(found["status"], "differs", repr(stamp))
            self.assertIsNone(presentationgate.stamp_of(stamp))

    def test_the_harness_stop_all_is_not_left_out(self) -> None:
        stored = self.log("0 loop BGM", "0 stop_all - - - - -")
        frames = [(0, 0), (0, 0), (0, 2)]
        scenario = "frontend 1\n"
        self.assertEqual(self.judged(stored, stored, frames, scenario=scenario), {"status": "equal"})
        extra = self.judged(stored, self.log("0 stop_all - - - - -", "0 loop BGM", "0 stop_all - - - - -"), frames, scenario=scenario)
        self.assertEqual(extra["status"], "differs")

    def test_a_scenario_without_its_recording_cannot_be_judged(self) -> None:
        with mock.patch.object(presentationgate, "PRESENTATIONS", self.tmp / "none"):
            with self.assertRaises(coregate.CouldNotRun):
                coregate.stored_scopes("alpha")

    def test_a_stamp_that_is_no_tick_differs_without_a_crash(self) -> None:
        stored = self.log("3 play A")
        found = self.judged(stored, self.log("%s play A" % ("1" * 5000)), [(0, 0), (3, 1)])
        self.assertEqual(found["status"], "differs")
        self.assertLess(len(json.dumps(found)), 1000)

    def test_a_verdict_names_what_it_left_out(self) -> None:
        found = self.judged(self.log("3 play A", "10 play C"), self.log("3 play A"), [(0, 0), (3, 1)], tail=1)
        out = self.tmp / "out"
        result = {"verdict": "equal", "groups": {}, "vectors": {"play/s/sound": found}}
        with mock.patch("sys.stdout") as printed:
            coregate.report(result, out)
        text = "".join(call.args[0] for call in printed.write.call_args_list)
        self.assertIn("play/s/sound: equal  (1 tail request left out)", text)


@unittest.skipUnless((presentationgate.PRESENTATIONS / "ai-react" / "scopes.txt.xz").is_file(),
                     "the presentation recordings are release assets: uv run tools/recordings.py fetch")
class PlaySoundStored(unittest.TestCase):
    """The sound verdict on the repository's own stored sounds."""

    def judged_stored(self, name: str, native: bool = False, drop: bool = True) -> dict:
        """The verdict on the stored sounds of a scenario stamped by frame as a module makes them (no tail, no scripted
        qbuild request), or, with `native`, on the stored file itself."""
        stored = coregate.stored_play(name, "sound")
        scopes = coregate.stored_scopes(name)
        scenario = (coregate.SCENARIOS / (name + ".txt")).read_text(encoding="latin-1")
        if native:
            return coregate.sound_compare(name, stored, stored, True)
        rows, _ = presentationgate.parse_scopes(scopes)
        groups, _ = presentationgate.sound_groups(scopes, presentationgate.accounted_sounds(stored, scopes)) or ([], [])
        left = dict(presentationgate.scripted_qbuild(scenario))
        lines = []
        for row, group in zip(rows, groups):
            for line in group:
                tick, rest = line.split(" ", 1)
                if drop and left.get(int(tick), 0) and rest.startswith("play ADDBUILD "):
                    left[int(tick)] -= 1
                    continue
                lines.append("%d %s\n" % (row.tick, rest))
        return coregate.sound_compare(name, stored.splitlines()[0] + "\n" + "".join(lines), stored, False)

    def test_a_module_stamped_by_frame_is_equal_where_the_engine_stamps_the_tail(self) -> None:
        for name, left_out in (("ai-react", "2 tail requests left out"), ("view-steps", "3 tail requests left out"),
                               ("console-iwin", "1 tail request left out")):
            found = self.judged_stored(name)
            self.assertEqual(found, {"status": "equal", "left_out": left_out}, name)

    def test_every_scenario_of_the_group_is_equal_stamped_by_frame_and_as_the_engine(self) -> None:
        judged, presentation = coregate.play_plan()
        for name in (*(n for n in judged if not coregate.is_made(n)), *presentation):
            self.assertEqual(self.judged_stored(name)["status"], "equal", name)
            self.assertEqual(self.judged_stored(name, native=True)["status"], "equal", name)

    def test_the_stored_scenarios_that_script_a_qbuild_leave_out_only_what_a_module_cannot_see(self) -> None:
        self.assertEqual(self.judged_stored("orders-factory").get("left_out"), None)
        self.assertEqual(self.judged_stored("orders-weapon-build").get("left_out"), "1 scripted qbuild request left out")
        self.assertEqual(self.judged_stored("orders-factory", drop=False)["status"], "equal")


class PlayStored(unittest.TestCase):
    """The play group on the repository's own scenarios and stored files."""

    def test_the_scenarios_are_those_the_page_marks(self) -> None:
        judged, presentation = coregate.play_plan()
        names = {p.stem for p in coregate.SCENARIOS.glob("*.txt")} | set(coregate.made_scenarios())
        self.assertTrue(set(judged) | set(presentation) <= names)
        self.assertFalse(set(judged) & set(presentation))
        self.assertIn("skirmish2", judged)
        for name in ("frontend-skirmish", "ui-keys", "ai-squads"):
            self.assertIn(name, presentation)
        for name in ("ai-react", "load-input", "save-midgame", "load-midgame"):
            self.assertNotIn(name, judged + presentation)

    def test_every_scenario_has_the_stored_files_its_kinds_read(self) -> None:
        judged, presentation = coregate.play_plan()
        judged = [n for n in judged if not coregate.is_made(n)]
        for name in (*judged, *presentation):
            for kind in ("trace", "events", "display", "sound", "ui"):
                self.assertIsNotNone(coregate.stored_play(name, kind), (name, kind))
        self.assertTrue(all(coregate.stored_play(n, "commands") is None for n in judged))
        self.assertTrue(all(coregate.stored_play(n, "commands") is not None for n in presentation))
        self.assertEqual([n for n in (*judged, *presentation) if coregate.stored_play(n, "setup") is not None],
                         sorted(p.stem for p in (coregate.REFERENCE / "setup").glob("*.txt")))

    def test_the_made_scenarios_have_a_trace_and_events_and_a_parse_vector_of_the_same_bytes(self) -> None:
        judged, presentation = coregate.play_plan()
        made = coregate.made_scenarios()
        self.assertTrue(made)
        self.assertTrue(set(made) <= set(judged) and not set(made) & set(presentation))
        vector = {v["name"]: v for v in json.loads((coregate.VECTORS / "engine_setup.json").read_text())["vectors"]}["parse_reader"]
        self.assertEqual(sorted(c[1] for c in vector["calls"]), sorted("engine_setup/%s.txt" % n for n in made if n.startswith("reader_")))
        for name in made:
            text = coregate.scenario_path(name).read_bytes()
            if name.startswith("reader_"):
                self.assertEqual((coregate.VECTORS / "engine_setup" / (name + ".txt")).read_bytes(), text, name)
            for kind in coregate.PLAY_REQUIRED:
                self.assertIsNotNone(coregate.stored_play(name, kind), (name, kind))
            self.assertEqual(coregate.play_ticks(name), 12 if name.startswith("reader_") else 420, name)

    def test_the_kit_carries_what_the_group_reads(self) -> None:
        kit = {path for _, path, _ in oraclekit.CONTENTS}
        self.assertIn("reference/playmade", kit)
        for kind, directory in coregate.PLAY_STORED.items():
            self.assertIn("reference/" + directory, kit, kind)
        for path in ("reference/scenarios", "docs/commands.md", "docs/trace-format.md", "docs/events-log.md",
                     "docs/display-log.md", "docs/sound-log.md", "docs/ui-log.md", "docs/scenario-format.md",
                     "data/trace_schema.json", "tools/eventdigest.py", "tools/displaylog.py", "docs/core-gate.md",
                     "reference/presentation", "docs/presentation-gate.md"):
            self.assertIn(path, kit)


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
