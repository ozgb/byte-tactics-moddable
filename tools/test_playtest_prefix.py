"""Tests of the template Wine prefix build: `uv run tools/test_playtest_prefix.py`.

No Wine is run: fake wine, wineboot, wineserver and winetricks on PATH write a prefix of WINSXS entries slowly, and
wineboot leaves a child behind that holds its output open, as a wineserver does.
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

import playtest

TOOLS = Path(__file__).resolve().parent
WINSXS = 21
LINGER = 20
FAKES = {
    "wine": """
        if sys.argv[1:] == ["--version"]:
            print("wine-fake")
        elif sys.argv[1:3] == ["reg", "add"]:
            (prefix / "user.reg").write_text("ShowCrashDialog=0")
    """,
    "wineboot": """
        record("wineboot")
        if os.environ.get("FAKE_WINEBOOT") == "fail":
            sys.exit("wine: WINEARCH is not supported")
        record(f"linger {subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(%d)'], start_new_session=True).pid}")
        winsxs = prefix / "drive_c/windows/winsxs"
        winsxs.mkdir(parents=True)
        for i in range(%d):
            (winsxs / f"assembly{i}").write_text("x")
            time.sleep(0.05)
            while os.environ.get("FAKE_WINEBOOT") == "hang" and i == 3:
                time.sleep(1)
    """ % (LINGER, WINSXS),
    "wineserver": "",
    "winetricks": """
        (prefix / "winetricks.log").write_text("directplay\\n")
    """,
}
PREAMBLE = """
    import os, subprocess, sys, time
    from pathlib import Path
    prefix = Path(os.environ.get("WINEPREFIX", "."))
    def record(what):
        with open(os.environ["FAKE_CALLS"], "a") as f:
            f.write(f"{what} {os.getpid()}\\n")
"""


def winsxs(prefix: Path) -> int:
    return len(list((prefix / "drive_c/windows/winsxs").iterdir()))


class PrefixBuild(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="playtest-prefix-"))
        self.addCleanup(self.remove_tmp)
        self.out = self.tmp / "pt"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in FAKES.items():
            fake = self.bin / name
            fake.write_text(f"#!{sys.executable}\n" + textwrap.dedent(PREAMBLE) + textwrap.dedent(body))
            fake.chmod(0o755)
        self.calls = self.tmp / "calls.txt"
        self.calls.touch()
        self.env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", FAKE_CALLS=str(self.calls))
        self.addCleanup(self.stop_fakes)

    def remove_tmp(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stop_fakes(self) -> None:
        for line in self.calls.read_text().splitlines():
            if not line.startswith("linger "):
                continue
            try:
                os.killpg(int(line.split()[1]), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def wineboots(self) -> int:
        return sum(1 for line in self.calls.read_text().splitlines() if line.startswith("wineboot"))

    def start(self, index: int, what: str = "template_prefix", **env: str) -> subprocess.Popen:
        script = (f"import sys; sys.path.insert(0, {str(TOOLS)!r}); from pathlib import Path; import playtest; "
                  f"playtest.OUT = Path({str(self.out)!r}); print(playtest.{what}())")
        log = open(self.tmp / f"run{index}.log", "w")
        self.addCleanup(log.close)
        return subprocess.Popen([sys.executable, "-c", script], env={**self.env, **env}, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)

    def output(self, index: int) -> str:
        return (self.tmp / f"run{index}.log").read_text()

    def in_process(self, fn):
        with mock.patch.object(playtest, "OUT", self.out), mock.patch.dict(os.environ, self.env):
            return fn()

    def test_two_first_runs_together_build_one_whole_prefix(self) -> None:
        began = time.time()
        runs = [self.start(i) for i in range(2)]
        codes = [run.wait(timeout=LINGER - 5) for run in runs]
        self.assertLess(time.time() - began, LINGER - 5)
        self.assertEqual(codes, [0, 0], self.output(0) + self.output(1))
        prefix = self.out / "prefix"
        self.assertEqual({self.output(i).splitlines()[-1] for i in range(2)}, {str(prefix)})
        self.assertEqual(self.wineboots(), 1)
        self.assertEqual(winsxs(prefix), WINSXS)
        self.assertEqual((prefix / playtest.WINE_STAMP).read_text(), f"wine-fake (template {playtest.TEMPLATE_REVISION})")
        self.assertEqual((prefix / "user.reg").read_text(), "ShowCrashDialog=0")
        self.assertFalse((self.out / "prefix.building").exists())
        self.assertIn("waiting for another run", self.output(0) + self.output(1))

    def test_a_killed_build_leaves_no_prefix_and_the_next_run_builds_it(self) -> None:
        run = self.start(0, FAKE_WINEBOOT="hang")
        deadline = time.time() + 10
        while not (self.out / "prefix.building/drive_c/windows/winsxs/assembly3").exists():
            self.assertLess(time.time(), deadline, self.output(0))
            time.sleep(0.05)
        os.killpg(run.pid, signal.SIGKILL)
        run.wait(timeout=10)
        self.assertFalse((self.out / "prefix").exists())
        prefix = self.in_process(playtest.template_prefix)
        self.assertEqual(winsxs(prefix), WINSXS)
        self.assertTrue((prefix / playtest.WINE_STAMP).is_file())
        self.assertFalse((self.out / "prefix.building").exists())

    def test_an_interrupted_build_is_cleaned_up(self) -> None:
        def interrupted(path: Path, log) -> None:
            (path / "drive_c").mkdir(parents=True)
            raise KeyboardInterrupt

        with mock.patch.object(playtest, "make_template", interrupted), self.assertRaises(KeyboardInterrupt):
            self.in_process(playtest.template_prefix)
        self.assertFalse((self.out / "prefix").exists())
        self.assertFalse((self.out / "prefix.building").exists())

    def test_a_build_that_makes_no_prefix_fails_with_its_output(self) -> None:
        self.env["FAKE_WINEBOOT"] = "fail"
        with self.assertRaises(SystemExit) as failed:
            self.in_process(playtest.template_prefix)
        self.assertIn("made no prefix", str(failed.exception))
        self.assertIn("wine: WINEARCH is not supported", str(failed.exception))
        self.assertFalse((self.out / "prefix").exists())

    def test_a_prefix_without_its_marker_is_built_again(self) -> None:
        torn = self.out / "prefix/drive_c/windows/winsxs"
        torn.mkdir(parents=True)
        for i in range(WINSXS - 4):
            (torn / f"assembly{i}").write_text("x")
        prefix = self.in_process(playtest.template_prefix)
        self.assertEqual(self.wineboots(), 1)
        self.assertEqual(winsxs(prefix), WINSXS)

    def test_a_finished_prefix_is_used_as_it_is(self) -> None:
        self.in_process(playtest.template_prefix)
        self.in_process(playtest.template_prefix)
        self.assertEqual(self.wineboots(), 1)

    def test_the_directplay_prefix_is_built_from_the_template(self) -> None:
        runs = [self.start(i, "directplay_prefix") for i in range(2)]
        self.assertEqual([run.wait(timeout=LINGER - 5) for run in runs], [0, 0], self.output(0) + self.output(1))
        prefix = self.out / "prefix-directplay"
        self.assertEqual(self.wineboots(), 1)
        self.assertEqual(winsxs(prefix), WINSXS)
        self.assertEqual((prefix / playtest.DIRECTPLAY_STAMP).read_text(),
                         (self.out / "prefix" / playtest.WINE_STAMP).read_text())


if __name__ == "__main__":
    unittest.main()
