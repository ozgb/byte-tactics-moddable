"""Tests of tools/fastset.py and of the --fast flags of the core gate and the oracle gate."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coregate
import fastset
import oraclegate


class FastSets(unittest.TestCase):
    def test_scenarios_are_cut_by_ticks_in_order(self) -> None:
        ticks = {"a": 3000, "b": 3001, "c": 10, "d": 54000}
        self.assertEqual(fastset.fast_scenarios(["d", "c", "b", "a"], ticks.__getitem__), ["c", "a"])

    def test_recordings_are_cut_by_stored_seconds_and_unknown_ones_stay(self) -> None:
        seconds = {"x/a": 30, "x/b": 31, "x/c": 2.5}
        self.assertEqual(fastset.fast_recordings(["x/a", "x/b", "x/c", "x/new"], seconds), ["x/a", "x/c", "x/new"])

    def test_the_ticks_line_of_a_scenario_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.txt"
            path.write_text("map The Pass\nticks 4600\n")
            self.assertEqual(fastset.scenario_ticks(path), 4600)
            path.write_text("map The Pass\n")
            self.assertEqual(fastset.scenario_ticks(path), 0)

    def test_the_stored_scenarios_have_a_fast_set_that_leaves_the_long_ones_out(self) -> None:
        names = sorted(p.stem for p in coregate.SCENARIOS.glob("*.txt"))
        kept = fastset.fast_scenarios(names, coregate.play_ticks)
        self.assertIn("console-economy", kept)
        self.assertNotIn("long-greenhaven-8p", kept)

    def test_record_keeps_the_larger_seconds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for n, took in (("one", 5), ("two", 9)):
                (tmp / n / "logs").mkdir(parents=True)
                (tmp / n / "logs" / "timings.json").write_text(json.dumps({"m/a": took}))
            out = tmp / "seconds.json"
            fastset.record([tmp / "one", tmp / "two"], out)
            self.assertEqual(json.loads(out.read_text()), {"m/a": 9})

    def test_the_stored_seconds_name_stored_recordings(self) -> None:
        stored = {oraclegate.replay.recording_name(p, oraclegate.RECORDINGS) for p in oraclegate.RECORDINGS.rglob("*.txt")}
        self.assertLessEqual(set(fastset.stored_seconds()), stored)


class FastResults(unittest.TestCase):
    def test_a_fast_recordings_result_says_fast(self) -> None:
        result = oraclegate.build_recordings_result("map", Path(__file__), {}, {}, None, 1.0, True, True)
        self.assertIs(result["fast"], True)
        self.assertNotIn("fast", oraclegate.build_recordings_result("map", Path(__file__), {}, {}, None, 1.0, True))
        self.assertIn("FAST", oraclegate.summary(result))

    def test_a_fast_oracle_run_replays_fewer_recordings(self) -> None:
        build = Path(tempfile.mkdtemp())
        for name in ("wasmtime_host.dll", oraclegate.REPLAYER):
            (build / name).write_text("x")
        module = build / "m.wasm"
        module.write_bytes(b"\0asm\1\0\0\0")
        replayed = []

        def run(cmd, **kw):
            if cmd[0] == "wine" and len(cmd) > 2:
                replayed.append(cmd[-1])
                kw["stdout"].write(f"{cmd[-1]}: 10 calls, 3 imports, identical on a second run\nreplay_native_test: all passed\n")
                return subprocess.CompletedProcess(cmd, 0)
            if cmd[0] == "wine":
                return subprocess.CompletedProcess(cmd, 2, "usage: replay_native_test\n", "")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        slow = {"mission/long/mission-build-unit": 99}
        for fast, expect in ((False, True), (True, False)):
            replayed.clear()
            with mock.patch.object(oraclegate.subprocess, "run", side_effect=run), mock.patch.object(fastset, "stored_seconds", return_value=slow):
                result = oraclegate.judge_recordings(module, "mission", build, build / f"out{fast}", fast=fast)
            self.assertEqual(any("mission-build-unit" in r for r in replayed), expect)
            self.assertEqual(result.get("fast", False), fast)


    def test_a_fast_core_gate_plays_the_short_scenarios_and_says_fast(self) -> None:
        seen = []

        def play_group(argv, inputs, fds, judged, presentation, *rest):
            seen.append((list(judged), list(presentation)))
            return {}, {"status": "equal", "vectors": 0}

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            module = tmp / "m.wasm"
            module.write_bytes(b"\0asm\1\0\0\0")
            for fast in (False, True):
                with mock.patch.object(coregate, "play_plan", return_value=(["console-economy", "long-greenhaven-8p"], ["ui-share-chat"])), \
                        mock.patch.object(coregate, "stored_play", return_value=None), mock.patch.object(coregate, "stored_scopes", return_value=""), \
                        mock.patch.object(coregate, "play_group", side_effect=play_group):
                    result = coregate.judge(lambda inputs: ["true"], module, ("play",), scratch=tmp, game_dir=tmp, fast=fast)
                self.assertEqual(result.get("fast", False), fast)
        self.assertEqual(seen[0], (["console-economy", "long-greenhaven-8p"], ["ui-share-chat"]))
        self.assertEqual(seen[1], (["console-economy"], ["ui-share-chat"]))

    def test_a_named_scenario_runs_in_a_fast_run_and_the_result_is_not_fast(self) -> None:
        seen = []

        def play_group(argv, inputs, fds, judged, presentation, *rest):
            seen.append(list(judged))
            return {}, {"status": "equal", "vectors": 0}

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            module = tmp / "m.wasm"
            module.write_bytes(b"\0asm\1\0\0\0")
            with mock.patch.object(coregate, "play_plan", return_value=(["long-greenhaven-8p"], [])), \
                    mock.patch.object(coregate, "stored_play", return_value=None), mock.patch.object(coregate, "stored_scopes", return_value=""), \
                    mock.patch.object(coregate, "play_group", side_effect=play_group):
                result = coregate.judge(lambda inputs: ["true"], module, ("play",), scratch=tmp, game_dir=tmp, scenarios=("long-greenhaven-8p",), fast=True)
        self.assertEqual(seen, [["long-greenhaven-8p"]])
        self.assertNotIn("fast", result)


if __name__ == "__main__":
    unittest.main()
