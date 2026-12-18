"""Tests of the error-dialog matching, the retry decision and the X server command: `uv run tools/test_playtest_dialogs.py`.

Pure functions only; no game, display or Wine is run.
"""

import argparse
import os
import tempfile
from pathlib import Path

import playtest
import reference
import tracediff

GAME = ("Total Annihilation", 640, 480)
BOX = ("Total Annihilation", 231, 77)


def test_classify() -> None:
    assert playtest.classify_dialog([GAME], False) is None
    assert playtest.classify_dialog([GAME, BOX], False) == ("dialog-directx", "Total Annihilation")
    assert playtest.classify_dialog([GAME, BOX], True) is None
    crt = ("Microsoft Visual C++ Runtime Library", 380, 150)
    assert playtest.classify_dialog([GAME, crt], True) == ("dialog-crt", crt[0])
    assert playtest.classify_dialog([GAME, crt], False)[0] == "dialog-crt"
    assert playtest.classify_dialog([("Cavedog", 300, 120)], True)[0] == "dialog-cavedog"
    assert playtest.classify_dialog([("tiny", 1, 1)], False) is None


def test_ticks_started() -> None:
    assert not playtest.ticks_started("bt-trace 1\ngame_seed 5\n")
    assert playtest.ticks_started("bt-trace 1\ngame_seed 5\n1 move 00ff12ab\n")


def test_retry() -> None:
    assert reference.should_retry("playtest.py failed: the game exited with code 1")
    assert reference.should_retry("the game shows an error dialog (dialog-directx, window title \"x\")")
    assert not reference.should_retry("the game shows an error dialog (dialog-crt, window title \"x\")")
    assert not reference.should_retry("the game shows an error dialog (dialog-cavedog, window title \"x\")")
    assert reference.should_retry("the game still runs after 1470s")


def test_ticks_per_second_reaches_the_timeout() -> None:
    import contextlib
    import io
    import sys
    from unittest import mock
    assert reference.run_timeout(600) == reference.RUN_SECONDS_BASE + 600 / 25
    seen = []
    with mock.patch.object(reference, "check_traces", lambda *a: seen.append(reference.run_timeout(600))), \
            mock.patch.object(sys, "argv", ["reference.py", "--check", "--exe", __file__, "--ticks-per-second", "10"]), \
            mock.patch.object(reference, "RUN_TICKS_PER_SECOND", reference.RUN_TICKS_PER_SECOND):
        reference.main()
    assert seen == [reference.RUN_SECONDS_BASE + 600 / 10], seen
    with mock.patch.object(sys, "argv", ["reference.py", "--check", "--exe", __file__, "--ticks-per-second", "0"]), \
            contextlib.redirect_stderr(io.StringIO()):
        try:
            reference.main()
        except SystemExit as e:
            assert e.code == 2
        else:
            raise AssertionError("--ticks-per-second 0 was accepted")


def test_a_timed_out_run_is_tried_once_more() -> None:
    from unittest import mock
    timeouts = []

    def fake_play(exe, scenario, game_dir, dump, timeout, poison, collect=()):
        timeouts.append(timeout)
        raise tracediff.Error("the game still runs after 144s")

    with mock.patch.object(reference, "scenario_ticks", lambda s: 600), \
            mock.patch.object(reference, "scenario_frames", lambda s: []), \
            mock.patch.object(reference, "scenario_saves", lambda s: False), \
            mock.patch.object(reference.tracediff, "play", fake_play):
        try:
            reference.play_scenario(Path("x.exe"), Path("s.txt"), None)
        except tracediff.Error:
            pass
    assert timeouts == [reference.run_timeout(600)] * reference.RUN_ATTEMPTS, timeouts



def test_tracediff_poisons_only_b() -> None:
    calls = []

    def fake_play(exe, scenario, game_dir, dump, timeout=None, poison=False):
        calls.append((exe.name, dump, poison))
        return Path(exe.name)

    saved = tracediff.play, tracediff.need, tracediff.parse_trace, tracediff.diff_dumps, tracediff.print_diff
    saved_load = tracediff.scenario_load
    tracediff.play = fake_play
    tracediff.scenario_load = lambda scenario: None
    tracediff.need = lambda run, name: run / name
    tracediff.parse_trace = lambda path: ({}, [(1, "units", "aa")] if path.parent.name == "a.exe" else [(1, "units", "bb")])
    tracediff.diff_dumps = lambda *a: []
    tracediff.print_diff = lambda diffs: None
    try:
        args = argparse.Namespace(exe=["a.exe", "b.exe"], scenario=["s.txt"], game_dir=None,
                                  ignore_view_seed=False, poison_b=True)
        assert tracediff.compare(args) == 1
    finally:
        tracediff.play, tracediff.need, tracediff.parse_trace, tracediff.diff_dumps, tracediff.print_diff = saved
        tracediff.scenario_load = saved_load
    assert calls == [("a.exe", None, False), ("b.exe", None, True), ("a.exe", 1, False), ("b.exe", 1, True)], calls


def fake_run(tmp: Path, put=None, collect=None) -> argparse.Namespace:
    exe = tmp / "TotalA.exe"
    exe.write_bytes(b"exe")
    scenario = tmp / "scenario.txt"
    scenario.write_text("ticks 1\n")
    return argparse.Namespace(work=tmp / "work", out=tmp / "out", exes=[exe], testmode=scenario, put=put or [],
                              collect=collect or [], notes=[])


def test_put_places_a_file_in_the_game_copy() -> None:
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        src = tmp / "harness.sav"
        src.write_bytes(b"save data")
        run = fake_run(tmp, put=[("savegame/harness.sav", src)])
        inst = playtest.Instance(run, 1)

        def fake_copy_game(src_dir, dst):
            dst.mkdir(parents=True, exist_ok=True)

        with mock.patch.object(playtest, "link_prefix"), mock.patch.object(playtest, "copy_game", fake_copy_game):
            inst.prepare(tmp / "template", tmp / "game_src", [], {})
        assert (inst.game / "savegame/harness.sav").read_bytes() == b"save data"


def test_prepare_removes_a_stale_put_and_collect_path() -> None:
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        src = tmp / "put.opt"
        src.write_bytes(b"put")
        run = fake_run(tmp, put=[("savegame/harness.opt", src)], collect=["savegame/harness.sav"])
        inst = playtest.Instance(run, 1)

        def stale_copy_game(src_dir, dst):
            (dst / "savegame").mkdir(parents=True, exist_ok=True)
            (dst / "savegame/harness.sav").write_bytes(b"stale save")
            (dst / "savegame/harness.opt").write_bytes(b"stale options")

        with mock.patch.object(playtest, "link_prefix"), mock.patch.object(playtest, "copy_game", stale_copy_game):
            inst.prepare(tmp / "template", tmp / "game_src", [], {})
        assert not (inst.game / "savegame/harness.sav").exists()
        assert (inst.game / "savegame/harness.opt").read_bytes() == b"put"


def test_put_does_not_write_through_a_symlink() -> None:
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        install = tmp / "install.opt"
        install.write_bytes(b"install file")
        src = tmp / "put.opt"
        src.write_bytes(b"put")
        run = fake_run(tmp, put=[("savegame/harness.opt", src)])
        inst = playtest.Instance(run, 1)

        def linking_copy_game(src_dir, dst):
            (dst / "savegame").mkdir(parents=True, exist_ok=True)
            (dst / "savegame/harness.opt").symlink_to(install)

        with mock.patch.object(playtest, "link_prefix"), mock.patch.object(playtest, "copy_game", linking_copy_game):
            inst.prepare(tmp / "template", tmp / "game_src", [], {})
        assert install.read_bytes() == b"install file"
        assert not (inst.game / "savegame/harness.opt").is_symlink()
        assert (inst.game / "savegame/harness.opt").read_bytes() == b"put"


def test_collect_keeps_a_file_of_the_game_copy() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        run = fake_run(tmp, collect=["savegame/harness.sav", "savegame/absent.sav"])
        inst = playtest.Instance(run, 1)
        (inst.game / "savegame").mkdir(parents=True)
        (inst.game / "savegame/harness.sav").write_bytes(b"written by the game")
        run.out.mkdir(parents=True)
        inst.collect_traces()
        assert (run.out / "savegame/harness.sav").read_bytes() == b"written by the game"
        assert not (run.out / "savegame/absent.sav").exists()


XVFB = ["Xvfb", "-displayfd", "7", "-screen", "0", "640x480x24", "-ac", "-br", "-noreset", "-nolisten", "tcp"]
XEPHYR = ["Xephyr", "-displayfd", "7", "-screen", "800x600x24", "-ac", "-br", "-noreset", "-title", "t"]


def read_only(d: Path) -> bool:
    d.chmod(0o555)
    return not os.access(d, os.W_OK)


def test_writable_socket_dir_is_unchanged() -> None:
    with tempfile.TemporaryDirectory() as d:
        assert playtest.x_command(None, 7, Path(d)) == XVFB
        assert playtest.x_command("t", 7, Path(d)) == XEPHYR


def test_x_screen_follows_the_scenarios_screen_line() -> None:
    with tempfile.TemporaryDirectory() as d:
        sizes = {"ticks 5\n": "640x480", "screen 640 480\nticks 5\n": "640x480", "screen 800 600\n": "800x600",
                 "screen 1600 1200\n": "1600x1200", "screen 1000 700\n": "640x480", "screen 800\n": "640x480",
                 "screen 800 600\nscreen 1024 768\n": "640x480", "frontend 1\nscreen 800 600\n": "640x480"}
        for text, size in sizes.items():
            scenario = Path(d) / "s.txt"
            scenario.write_text(text)
            assert playtest.x_screen_size(scenario) == size, text
        assert playtest.x_screen_size(Path(d) / "missing.txt") == "640x480"
        assert playtest.x_screen_size(None) == "640x480"
        assert playtest.x_command(None, 7, Path(d), "1024x768")[5] == "1024x768x24"


def test_a_game_at_another_size_runs_in_a_virtual_desktop() -> None:
    with tempfile.TemporaryDirectory() as d:
        scenario = Path(d) / "s.txt"
        scenario.write_text("screen 1024 768\n")
        assert playtest.wine_game_command("T.exe", ["-a"], scenario, ":2") == ["wine", "explorer", "/desktop=ta,1024x768", "T.exe", "-a"]
        assert playtest.wine_game_command("T.exe", ["-a"], scenario, "") == ["wine", "T.exe", "-a"]
        scenario.write_text("ticks 5\n")
        assert playtest.wine_game_command("T.exe", ["-a"], scenario, ":2") == ["wine", "T.exe", "-a"]


def test_missing_socket_dir_is_unchanged() -> None:
    with tempfile.TemporaryDirectory() as d:
        assert playtest.x_command(None, 7, Path(d) / "none") == XVFB


def test_read_only_socket_dir_drops_the_unix_socket() -> None:
    with tempfile.TemporaryDirectory() as d:
        sock = Path(d) / "x11"
        sock.mkdir()
        try:
            if not read_only(sock):
                print("skipped: running as root, a directory is never read-only")
                return
            assert playtest.x_command(None, 7, sock) == [*XVFB, "-nolisten", "unix"]
            assert playtest.x_command("t", 7, sock) == [*XEPHYR, "-nolisten", "unix"]
        finally:
            sock.chmod(0o755)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
