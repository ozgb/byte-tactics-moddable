"""Tests for fullgate.py, on a temporary repository and fake issue comments, with no network.

    uv run tools/test_fullgate.py
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import fullgate

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args], check=True,
                          capture_output=True, text=True, env=ENV).stdout.strip()


def merge_pr(repo: Path, number: int, rel: str) -> str:
    git(repo, "checkout", "-q", "-b", f"pr{number}", "main")
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"{number}\n")
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", f"Update: {rel}")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", f"Merge pull request #{number} from ozgb/issue-{number}", f"pr{number}")
    return git(repo, "rev-parse", "HEAD")


def comment(body: str, when: str) -> dict:
    return {"body": body, "createdAt": when}


class FullGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "README").write_text("x\n")
        git(self.repo, "add", "README")
        git(self.repo, "commit", "-q", "-m", "Add: Start")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.saved = fullgate.ROOT
        fullgate.ROOT = self.repo
        self.addCleanup(setattr, fullgate, "ROOT", self.saved)

    def finish(self):
        git(self.repo, "update-ref", "refs/remotes/origin/moddable", "main")

    def run_main(self, comments, *args):
        path = Path(self.tmp.name) / "comments.json"
        path.write_text(json.dumps({"comments": comments}))
        out, err = io.StringIO(), io.StringIO()
        old = sys.argv
        sys.argv = ["fullgate.py", "--no-fetch", "--comments-json", str(path), *args]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = fullgate.main()
                except SystemExit as exit_:
                    code = exit_.code
        finally:
            sys.argv = old
        return code, out.getvalue(), err.getvalue()

    def merges(self, count, rel="src/game/a.cpp"):
        for number in range(100, 100 + count):
            merge_pr(self.repo, number, f"{rel[:-4]}{number}{rel[-4:]}")
        self.finish()

    def full_run(self):
        return [comment(f"Full gate on {self.base[:9]}: 65 of 65 equal, block pointers: ok", "2026-11-02T10:00:00Z")]

    def test_no_gated_merge_is_not_due(self):
        merge_pr(self.repo, 100, "docs/notes.md")
        self.finish()
        code, out, _ = self.run_main(self.full_run(), "due")
        self.assertEqual(code, 0)
        self.assertIn("0 merges since the full gate on", out)
        self.assertIn("not due", out)

    def test_one_gated_merge_is_due(self):
        self.merges(1)
        code, out, _ = self.run_main(self.full_run(), "due")
        self.assertEqual(code, 1)
        self.assertIn("1 merge since the full gate on", out)
        self.assertEqual(self.run_main(self.full_run())[0], 0)

    def test_every_gated_merge_is_named(self):
        self.merges(4)
        code, out, _ = self.run_main(self.full_run(), "due")
        self.assertEqual(code, 1)
        self.assertIn("4 merges since the full gate on", out)
        self.assertIn("#100, #101, #102, #103", out)

    def test_docs_only_merge_is_not_counted(self):
        merge_pr(self.repo, 100, "docs/notes.md")
        merge_pr(self.repo, 101, "src/game/b.cpp")
        merge_pr(self.repo, 102, "tools/other.py")
        self.finish()
        code, out, _ = self.run_main(self.full_run())
        self.assertEqual(code, 0)
        self.assertIn("1 merge since", out)
        self.assertIn(": #101", out)
        self.assertNotIn("#100", out)

    def test_newest_full_gate_comment_wins(self):
        comments = [
            comment("Full gate on aaaaaaa: 65 of 65 equal", "2026-11-01T10:00:00Z"),
            comment("Full gate on " + self.base + ": 65 of 65 equal", "2026-11-02T10:00:00Z"),
            comment("The full gate is overdue", "2026-11-03T10:00:00Z"),
        ]
        self.assertEqual(fullgate.last_full_run(comments), self.base)
        self.assertEqual(fullgate.last_full_run(list(reversed(comments))), self.base)

    def test_a_signed_full_gate_comment_counts(self):
        comments = [
            comment("Full gate on aaaaaaa: 65 of 65 equal", "2026-11-01T10:00:00Z"),
            comment("Lead: Full gate on " + self.base + ": 65 of 65 equal", "2026-11-02T10:00:00Z"),
        ]
        self.assertEqual(fullgate.last_full_run(comments), self.base)
        signed = [comment("Maintainer: Full gate on bbbbbbb\n\nCommit bbbbbbb", "2026-11-03T10:00:00Z")]
        self.assertEqual(fullgate.last_full_run(signed), "bbbbbbb")

    def test_a_quoted_full_gate_line_does_not_count(self):
        comments = [
            comment("Full gate on " + self.base + ": 65 of 65 equal", "2026-11-01T10:00:00Z"),
            comment("Lead: the run before was\n\nFull gate on aaaaaaa: 65 of 65 equal", "2026-11-02T10:00:00Z"),
            comment("Reviewer: Full gate on ccccccc", "2026-11-03T10:00:00Z"),
        ]
        self.assertEqual(fullgate.last_full_run(comments), self.base)

    def test_a_merge_before_the_full_run_is_not_counted(self):
        merge_pr(self.repo, 100, "src/game/c.cpp")
        before = git(self.repo, "rev-parse", "HEAD")
        merge_pr(self.repo, 101, "src/game/d.cpp")
        self.finish()
        code, out, _ = self.run_main([comment(f"Full gate on {before}: ok", "2026-11-02T10:00:00Z")])
        self.assertEqual(code, 0)
        self.assertIn("1 merge since", out)
        self.assertNotIn("#100", out)

    def test_no_comment_exits_2(self):
        self.merges(1)
        code, _, err = self.run_main([comment("hello", "2026-11-02T10:00:00Z")], "due")
        self.assertEqual(code, 2)
        self.assertIn("no full run is recorded", err)

    def test_no_comment_source_exits_2(self):
        env = {**os.environ, "FULLGATE_GH": "", "PATH": "/nonexistent"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stderr(io.StringIO()):
                    fullgate.read_comments(None)
        self.assertEqual(raised.exception.code, 2)


BOTH_MODES = """146 of 146 scenarios equal, total 5:34
[wasm] block pointers: all covered by data/block_pointers.csv (73 scenarios)
[native] block pointers: all covered by data/block_pointers.csv (73 scenarios)
"""
BOTH_MODES_BAD = """145 of 146 scenarios equal, total 5:34
[wasm] block pointers: all covered by data/block_pointers.csv (73 scenarios)
[native] 10 problems with the pointers out of the block; add them to data/block_pointers.csv
"""
COVERAGE = """profile: build/coverage-run/merged.profdata
excluded (harness, build, outside the repository): 880 functions
unassigned: 0 functions
coverage: no subsystem fell
"""
COVERAGE_FELL = """coverage fell:
ai functions: 80.0% (80/100) fell from 90.0% (90/100)
"""
ROUND_TRIP = """73 of 73 scenarios equal, total 3:02
block pointers: all covered by data/block_pointers.csv (73 scenarios)
"""
MATCH_SETUP = """ok   block-large: a 128 MiB block plays the stored trace of console-units
ok   net-setup: game_type 3 plays the block size and the limit from the host's PlayerInfo
15 of 15 ok
"""
LOADER = """test_the_exe_names_an_empty_manifest_empty (__main__.LoaderRefusalTests.test_the_exe_names_an_empty_manifest_empty) ... ok
test_the_exe_refuses_a_changed_manifest (__main__.LoaderRefusalTests.test_the_exe_refuses_a_changed_manifest) ... ok

----------------------------------------------------------------------
Ran 2 tests in 9.1s

OK
"""
LOADER_SKIPPED = LOADER.replace("... ok", "... skipped 'needs build/modern/TotalA.exe'").replace("\nOK\n", "\nOK (skipped=2)\n")
LOADER_FAILED = LOADER.replace("refuses_a_changed_manifest) ... ok", "refuses_a_changed_manifest) ... FAIL").replace("\nOK\n", "\nFAILED (failures=1)\n")
HOST = LOADER.replace("LoaderRefusalTests", "Hosted")
HOST_SKIPPED = LOADER_SKIPPED.replace("LoaderRefusalTests", "Hosted")
HOST_FAILED = LOADER_FAILED.replace("LoaderRefusalTests", "Hosted")
PRESENTATION = """tiny battle: equal
tiny interface: equal
tiny sound: equal (1 tail request left out)
tiny display: equal
"""
PRESENTATION_BAD = """ai-antinuke-pair battle: equal
ai-antinuke-pair sound: differs: frame 23, tick 20, item count: stored 0, got 6
load-midgame: left out (the host's run of a scenario that loads a save is not part of the native proof yet)
"""
REPLAY = "".join(f"economy/r{i}.txt: equal\n" for i in range(92))
REPLAY_BAD = """economy/console-economy.txt: differs, line 1201: 'call 30 UnitAccount' / 'call 30 Apply'
economy/load-midgame.txt: equal
replay: playtest.py failed for x.exe (exit 1):
"""


class CommentTextTest(unittest.TestCase):
    def test_all_equal(self):
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP), (0, REPLAY))
        self.assertEqual(text, "Full gate on abc1234: 146 of 146 equal (both modes), block pointers: "
                               "all covered by data/block_pointers.csv in both modes, round trip: 73 of 73 equal, "
                               "coverage: no subsystem fell, match setup: 15 of 15 ok, replay: 92 of 92 equal")
        self.assertEqual(fullgate.last_full_run([comment(text, "2026-11-04T10:00:00Z")]), "abc1234")

    def test_pointer_problems_name_the_mode(self):
        self.assertEqual(fullgate.pointer_result(BOTH_MODES_BAD),
                         "[wasm] all covered by data/block_pointers.csv; [native] 10 block pointer problems")

    def test_round_trip_divergence_and_exit_status(self):
        trip = "70 of 73 scenarios equal, total 3:02\n"
        text = fullgate.comment_text("abc1234", (1, BOTH_MODES_BAD), (1, trip), (0, COVERAGE), (0, MATCH_SETUP), (0, REPLAY))
        self.assertIn("145 of 146 equal (both modes)", text)
        self.assertTrue(text.endswith("round trip: 70 of 73 equal, coverage: no subsystem fell, match setup: 15 of 15 ok, replay: 92 of 92 equal, both modes exit 1, round trip exit 1"))

    def test_a_run_that_did_not_finish(self):
        text = fullgate.comment_text("abc1234", (1, ""), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP), (0, REPLAY))
        self.assertIn("not finished equal (both modes), block pointers: not reported", text)

    def test_round_trip_pointer_problems_are_named(self):
        trip = "73 of 73 scenarios equal, total 3:02\n2 problems with the pointers out of the block; add them\n"
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (1, trip), (0, COVERAGE), (0, MATCH_SETUP), (0, REPLAY))
        self.assertTrue(text.endswith("round trip: 73 of 73 equal, coverage: no subsystem fell (block pointers: 2 block pointer problems), match setup: 15 of 15 ok, replay: 92 of 92 equal, round trip exit 1"))

    def test_coverage_fall_names_the_status(self):
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (1, COVERAGE_FELL), (0, MATCH_SETUP), (0, REPLAY))
        self.assertTrue(text.endswith("round trip: 73 of 73 equal, coverage: failed, match setup: 15 of 15 ok, replay: 92 of 92 equal, coverage exit 1"))

    def test_coverage_build_failure_and_no_output(self):
        self.assertEqual(fullgate.coverage_result(fullgate.BUILD_FAILED, "FAILED: link\n"), "build failed")
        self.assertEqual(fullgate.coverage_result(1, ""), "not finished")
        self.assertEqual(fullgate.coverage_result(0, COVERAGE), "no subsystem fell")
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (fullgate.BUILD_FAILED, "x"), (0, MATCH_SETUP), (0, REPLAY))
        self.assertTrue(text.endswith("coverage: build failed, match setup: 15 of 15 ok, replay: 92 of 92 equal, coverage exit 1"))

    def test_match_setup_failure_and_no_output(self):
        failed = "ok   block-large: ...\nFAIL the two limits play differently (first differing tick None)\n14 of 15 ok\n"
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (1, failed), (0, REPLAY))
        self.assertTrue(text.endswith("coverage: no subsystem fell, match setup: 14 of 15 ok, replay: 92 of 92 equal, match setup exit 1"))
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (1, "steps-low: the run failed\n"), (0, REPLAY))
        self.assertTrue(text.endswith("match setup: not finished, replay: 92 of 92 equal, match setup exit 1"))

    def test_coverage_check_builds_then_plays(self):
        calls = []

        def fake_stream(command, log, what):
            calls.append(command)
            return (0, COVERAGE) if command[:3] == ["uv", "run", "tools/coverage.py"] else (0, "")

        with unittest.mock.patch.object(fullgate, "stream", fake_stream), unittest.mock.patch.object(
                fullgate.shutil, "rmtree"):
            self.assertEqual(fullgate.coverage_check("g", None), (0, COVERAGE), (0, MATCH_SETUP))
        self.assertEqual(calls[:-1], list(fullgate.COVERAGE_BUILD))
        self.assertEqual(calls[-1][-3:], ["--check", "--game-dir", "g"])
        calls.clear()

        def failing_build(command, log, what):
            calls.append(command)
            return 1, "link failed\n"

        with unittest.mock.patch.object(fullgate, "stream", failing_build):
            self.assertEqual(fullgate.coverage_check("g", None), (fullgate.BUILD_FAILED, "link failed\n"))
        self.assertEqual(len(calls), 1)

    def test_single_mode_pointers(self):
        out = "73 of 73 scenarios equal, total 1:00\nblock pointers: all covered by data/block_pointers.csv (73 scenarios)\n"
        self.assertEqual(fullgate.pointer_result(out), "all covered by data/block_pointers.csv")

    def test_run_plays_every_check_and_prints_the_comment(self):
        played = []
        setup = []
        loader = []
        presented = []
        hosted = []
        replayed = []

        def fake_play(args, log, what):
            played.append((what, args))
            return (0, BOTH_MODES) if what == "both modes" else (0, ROUND_TRIP)

        out = io.StringIO()
        old = sys.argv
        sys.argv = ["fullgate.py", "run", "--replay", "--sha", "abc1234", "--exe", "x.exe", "--game-dir", ""]
        try:
            with unittest.mock.patch.object(fullgate, "play", fake_play), unittest.mock.patch.object(
                    fullgate, "coverage_check", lambda game_dir, log: (0, COVERAGE)), unittest.mock.patch.object(
                    fullgate, "match_setup", lambda exe, log: setup.append(exe) or (0, MATCH_SETUP)), unittest.mock.patch.object(
                    fullgate, "loader_refusal", lambda exe, game_dir, log: loader.append(exe) or (0, LOADER)), unittest.mock.patch.object(
                    fullgate, "presentation_check", lambda exe, log: presented.append(exe) or (0, PRESENTATION)), unittest.mock.patch.object(
                    fullgate, "presentation_host", lambda exe, game_dir, log: hosted.append(exe) or (0, HOST)), unittest.mock.patch.object(
                    fullgate, "replay_check", lambda exe, log: replayed.append(exe) or (0, REPLAY)), unittest.mock.patch.object(
                    fullgate.shutil, "rmtree"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = fullgate.main()
        finally:
            sys.argv = old
        self.assertEqual(code, 0)
        self.assertEqual([what for what, _ in played], ["both modes", "round trip"])
        self.assertEqual(played[0][1], ["--exe", "x.exe", "--both-modes"])
        self.assertEqual(played[1][1], ["--exe", "x.exe", "--roundtrip", "auto"])
        self.assertEqual(setup, [["--exe", "x.exe"]])
        self.assertEqual(loader, ["x.exe"])
        self.assertEqual(presented, [["--exe", "x.exe"]])
        self.assertEqual(hosted, ["x.exe"])
        self.assertEqual(replayed, [["--exe", "x.exe"]])
        self.assertIn("round trip: 73 of 73 equal, coverage: no subsystem fell, match setup: 15 of 15 ok, loader refusal: ok, "
                      "presentation: 4 of 4 equal, presentation host: ok, replay: 92 of 92 equal",
                      out.getvalue())

    def test_match_setup_plays_the_test_on_the_exe(self):
        calls = []
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what: calls.append(command) or (0, MATCH_SETUP)):
            self.assertEqual(fullgate.match_setup(["--exe", "x.exe", "--game-dir", "g"], None), (0, MATCH_SETUP))
        self.assertEqual(calls, [["uv", "run", "tools/test_matchsetup.py", "--exe", "x.exe", "--game-dir", "g"]])

    def test_run_without_replay_leaves_it_out(self):
        replayed = []
        out = io.StringIO()
        old = sys.argv
        sys.argv = ["fullgate.py", "run", "--sha", "abc1234", "--exe", "x.exe", "--game-dir", ""]
        try:
            with unittest.mock.patch.object(fullgate, "play", lambda args, log, what: (0, BOTH_MODES)), unittest.mock.patch.object(
                    fullgate, "coverage_check", lambda game_dir, log: (0, COVERAGE)), unittest.mock.patch.object(
                    fullgate, "match_setup", lambda exe, log: (0, MATCH_SETUP)), unittest.mock.patch.object(
                    fullgate, "loader_refusal", lambda exe, game_dir, log: (0, LOADER)), unittest.mock.patch.object(
                    fullgate, "presentation_check", lambda exe, log: (0, PRESENTATION)), unittest.mock.patch.object(
                    fullgate, "presentation_host", lambda exe, game_dir, log: (0, HOST)), unittest.mock.patch.object(
                    fullgate, "replay_check", lambda exe, log: replayed.append(exe) or (1, REPLAY_BAD)), unittest.mock.patch.object(
                    fullgate.shutil, "rmtree"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = fullgate.main()
        finally:
            sys.argv = old
        self.assertEqual(code, 0)
        self.assertEqual(replayed, [])
        self.assertTrue(out.getvalue().rstrip().endswith("match setup: 15 of 15 ok, loader refusal: ok, presentation: 4 of 4 equal, presentation host: ok"))

    def test_loader_refusal_plays_the_tests_on_the_exe(self):
        calls = []
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what, env: calls.append((command, env)) or (0, LOADER)):
            self.assertEqual(fullgate.loader_refusal("x.exe", "g", None), (0, LOADER))
        self.assertEqual(calls, [(["uv", "run", "tools/test_wasm_modules.py", "-v", "LoaderRefusalTests"],
                                  {"BT_EXE": str(fullgate.ROOT / "x.exe"), "BT_GAME_DIR": "g"})])

    def test_a_skipped_loader_refusal_fails(self):
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what, env: (0, LOADER_SKIPPED)):
            code, output = fullgate.loader_refusal("x.exe", None, None)
        self.assertEqual(code, 1)
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP), loader=(code, output))
        self.assertTrue(text.endswith("match setup: 15 of 15 ok, loader refusal: skipped, loader refusal exit 1"))

    def test_loader_refusal_failure_and_no_output(self):
        self.assertEqual(fullgate.loader_refusal_result(1, LOADER_FAILED), "failed")
        self.assertEqual(fullgate.loader_refusal_result(1, ""), "not finished")

    def test_presentation_check_plays_the_native_gate_on_the_exe(self):
        calls = []
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what: calls.append(command) or (0, PRESENTATION)):
            self.assertEqual(fullgate.presentation_check(["--exe", "x.exe", "--game-dir", "g"], None), (0, PRESENTATION))
        self.assertEqual(calls, [["uv", "run", "tools/presentationgate.py", "--check", "--native", "--exe", "x.exe", "--game-dir", "g"]])

    def test_presentation_host_plays_the_tests_on_the_exe(self):
        calls = []
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what, env: calls.append((command, env)) or (0, HOST)):
            self.assertEqual(fullgate.presentation_host("build/modern/TotalA.exe", "g", None), (0, HOST))
        self.assertEqual(calls, [(["uv", "run", "tools/test_presentationhost.py", "-v"],
                                  {"BT_PRESENT_BUILD": "build/modern", "BT_GAME_DIR": "g"})])

    def test_a_skipped_or_failed_presentation_host_fails(self):
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what, env: (0, HOST_SKIPPED)):
            code, output = fullgate.presentation_host("x.exe", None, None)
        self.assertEqual(code, 1)
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     presentation_host=(code, output))
        self.assertTrue(text.endswith("match setup: 15 of 15 ok, presentation host: skipped, presentation host exit 1"))
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     presentation_host=(1, HOST_FAILED))
        self.assertTrue(text.endswith("presentation host: failed, presentation host exit 1"))
        self.assertEqual(fullgate.presentation_host_result(1, ""), "not finished")

    def test_presentation_differences_and_a_run_that_did_not_finish(self):
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     presentation=(1, PRESENTATION_BAD))
        self.assertTrue(text.endswith("match setup: 15 of 15 ok, presentation: 1 of 2 equal, presentation exit 1"))
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     presentation=(2, "presentationgate: no exe x.exe\n"))
        self.assertTrue(text.endswith("presentation: not finished, presentation exit 2"))
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     presentation=(2, PRESENTATION_BAD + "console-burnall-big-map: error (testpresent: frame 2: too big)\n"))
        self.assertTrue(text.endswith("presentation: 1 of 2 equal, 1 failed to run, presentation exit 2"))

    def test_replay_check_plays_replay_on_the_exe(self):
        calls = []
        with unittest.mock.patch.object(fullgate, "stream", lambda command, log, what: calls.append(command) or (0, REPLAY)):
            self.assertEqual(fullgate.replay_check(["--exe", "x.exe", "--game-dir", "g"], None), (0, REPLAY))
        self.assertEqual(calls, [["uv", "run", "tools/replay.py", "--check", "--exe", "x.exe", "--game-dir", "g"]])

    def test_replay_differences_and_a_run_that_did_not_finish(self):
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP), (1, REPLAY_BAD))
        self.assertTrue(text.endswith("match setup: 15 of 15 ok, replay: 1 of 2 equal, replay exit 1"))
        long = "mission/console-ilose.txt: equal\nmission/long/mission-build-unit.txt: differs, line 9: 'a' / 'b'\n"
        self.assertEqual(fullgate.replay_result(long), "1 of 2 equal")
        text = fullgate.comment_text("abc1234", (0, BOTH_MODES), (0, ROUND_TRIP), (0, COVERAGE), (0, MATCH_SETUP),
                                     (1, "replay: playtest.py failed for x.exe (exit 1):\n"))
        self.assertTrue(text.endswith("replay: not finished, replay exit 1"))


class GatePathsTest(unittest.TestCase):
    def test_paths_match_the_readme(self):
        text = (fullgate.ROOT / "reference/README.md").read_text()
        section = text.split("\n## Gate\n", 1)[1].split("\n## ", 1)[0]
        paragraph = next((p for p in section.split("\n\n") if p.startswith("The gate applies when")), None)
        self.assertIsNotNone(paragraph, "reference/README.md, Gate, lost its `The gate applies when` paragraph")
        named = re.findall(r"`([^`\s]+)`", paragraph)
        self.assertTrue(named)
        self.assertEqual(sorted(named), sorted(fullgate.GATE_PATHS))


if __name__ == "__main__":
    unittest.main()
