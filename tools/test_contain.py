import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contain

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ["/usr/bin/python3", "-I", "-c"]
CAP = 8 << 20
SMALL = contain.Caps(work=CAP, inodes=200, tasks=24, output=64 << 10, kept=1 << 20)


@contextlib.contextmanager
def work_dir():
    """A work directory in a directory of its own, so that what the holder leaves beside it goes too."""
    with tempfile.TemporaryDirectory() as top:
        work = Path(top) / "work"
        work.mkdir()
        yield work


def run_in(code: str, work: Path, **kw) -> subprocess.CompletedProcess:
    cmd, env = contain.command([*PYTHON, code], work=work, **kw)
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def usable() -> bool:
    try:
        contain._checked = False
        contain.check(probe=["/usr/bin/true"])
        return True
    except contain.Refused as e:
        print(f"test_contain: no container can be made here, so its tests are skipped: {e}", file=sys.stderr)
        return False


CONTAINER = usable()


class FailClosed(unittest.TestCase):
    def setUp(self):
        contain._checked = False

    def test_no_bwrap_is_refused(self):
        with mock.patch("contain.shutil.which", return_value=None):
            with self.assertRaises(contain.Refused):
                contain.check()
            with self.assertRaises(contain.Refused):
                contain.require()
        self.assertNotEqual(os.environ.get(contain.FLAG), "1")

    def test_broken_bwrap_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "bwrap"
            fake.write_text("#!/bin/sh\nexit 1\n")
            fake.chmod(0o755)
            with mock.patch("contain.shutil.which", return_value=str(fake)):
                with self.assertRaises(contain.Refused):
                    contain.check()


@unittest.skipUnless(CONTAINER, "bubblewrap cannot make a container here")
class Confined(unittest.TestCase):
    def test_stand_in_sees_none_of_the_host(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        secret = ROOT / "AGENTS.md"
        code = (
            "import os, socket, sys\n"
            "out = []\n"
            f"for p in ({str(secret)!r}, {str(Path.home())!r}, {str(Path.home() / '.ssh')!r}):\n"
            "    try:\n"
            "        os.listdir(p) if os.path.isdir(p) else open(p).read()\n"
            "        if os.path.isdir(p) and not os.listdir(p):\n"
            "            continue\n"
            "        out.append('opened ' + p)\n"
            "    except OSError:\n"
            "        pass\n"
            "for addr in (('127.0.0.1', %d), ('1.1.1.1', 53)):\n"
            "    s = socket.socket(); s.settimeout(2)\n"
            "    try:\n"
            "        s.connect(addr)\n"
            "        out.append('connected %%s' %% (addr,))\n"
            "    except OSError:\n"
            "        pass\n"
            "print('\\n'.join(out) or 'nothing')\n" % port
        )
        try:
            with work_dir() as work:
                r = run_in(code, work)
        finally:
            server.close()
        self.assertEqual(r.stdout.strip(), "nothing", r.stderr)

    def test_environment_is_empty(self):
        with mock.patch.dict(os.environ, {"BT_SECRET": "x"}):
            with work_dir() as work:
                r = run_in("import os; print(sorted(os.environ))", work, env={"WINEPREFIX": "/p"})
        self.assertNotIn("BT_SECRET", r.stdout)
        self.assertIn("WINEPREFIX", r.stdout)

    def test_only_the_tmpfs_is_writable(self):
        with work_dir() as work, tempfile.TemporaryDirectory() as ro:
            code = (
                "out = []\n"
                f"for d in ('/', '/dev', '/usr', {contain.STAGE!r}, {ro!r}):\n"
                "    try:\n"
                "        open(d.rstrip('/') + '/x-1585', 'w')\n"
                "        out.append(d)\n"
                "    except OSError:\n"
                "        pass\n"
                f"for d in ({str(work)!r}, '/tmp', '/dev/shm'):\n"
                "    open(d + '/y-1585', 'w').write('x')\n"
                "print(out)\n"
            )
            r = run_in(code, work, read_only=[Path(ro)])
            self.assertEqual(r.stdout.strip(), "[]", r.stderr)
            self.assertIsNone(contain.outcome(work))

    def test_paths_through_a_link_are_the_paths_inside(self):
        with tempfile.TemporaryDirectory() as top:
            (Path(top) / "disk/work").mkdir(parents=True)
            (Path(top) / "disk/data").mkdir()
            (Path(top) / "disk/data/a").write_text("data")
            (Path(top) / "via").symlink_to(Path(top) / "disk")
            work, data = Path(top) / "via/work", Path(top) / "via/data"
            code = (
                "import os\n"
                f"print(open({str(data / 'a')!r}).read(), open({str(Path(top) / 'disk/data/a')!r}).read())\n"
                f"open({str(work / 'kept')!r}, 'w').write(os.getcwd())\n"
            )
            r = run_in(code, work, read_only=[data], cwd=work, keep=["kept"])
            self.assertEqual(r.stdout, "data data\n", r.stderr)
            self.assertEqual((work / "kept").read_text(), str(work))

    def test_only_what_is_kept_comes_back(self):
        with work_dir() as work:
            (work / "stale").write_text("host")
            code = (
                f"import os\nos.chdir({str(work)!r})\n"
                "os.makedirs('views/a')\n"
                "for name in ('kept', 'dropped', 'views/a/v'):\n"
                "    open(name, 'w').write(name)\n"
                "os.unlink('stale')\n"
                "os.symlink('/etc/passwd', 'planted')\n"
                "print('out')\n"
                "raise SystemExit(3)\n"
            )
            r = run_in(code, work, keep=["kept", "views", "stale", "planted", "never"])
            self.assertEqual((r.returncode, r.stdout), (3, "out\n"), r.stderr)
            self.assertIsNone(contain.outcome(work))
            found = sorted(p.relative_to(work).as_posix() for p in work.rglob("*"))
            self.assertEqual(found, [contain.REPORT, "kept", "views", "views/a", "views/a/v"])

    def test_the_hosts_files_are_never_written(self):
        with work_dir() as work, tempfile.TemporaryDirectory() as template:
            (Path(template) / "dll").write_text("template")
            (work / "prefix/drive_c").mkdir(parents=True)
            os.link(Path(template) / "dll", work / "prefix/drive_c/dll")
            (work / "prefix/system.reg").write_text("reg")
            (work / "small").write_text("small")
            with (work / "big").open("wb") as f:
                f.truncate(contain.LINK_SIZE)
            code = (
                f"import os\nos.chdir({str(work)!r})\n"
                "out = [open('prefix/drive_c/dll').read(), str(os.path.getsize('big'))]\n"
                "for name in ('prefix/drive_c/dll', 'big'):\n"
                "    try:\n"
                "        open(name, 'r+').write('changed')\n"
                "        out.append('wrote ' + name)\n"
                "    except OSError:\n"
                "        pass\n"
                "for name in ('prefix/system.reg', 'small', 'prefix/drive_c/new'):\n"
                "    open(name, 'w').write('changed')\n"
                "print(out)\n"
            )
            r = run_in(code, work, link=["prefix/drive_c"], writable=["prefix/system.reg"])
            self.assertEqual(r.stdout.strip(), str(["template", str(contain.LINK_SIZE)]), r.stderr)
            self.assertEqual((Path(template) / "dll").read_text(), "template")
            self.assertEqual((work / "prefix/system.reg").read_text(), "reg")
            self.assertEqual((work / "small").read_text(), "small")
            self.assertFalse((work / "prefix/drive_c/new").exists())


@unittest.skipUnless(CONTAINER, "bubblewrap cannot make a container here")
class Capped(unittest.TestCase):
    """Stand-ins that go past a small cap. Each has a bound of its own, a few times the cap, so a cap that failed could not harm the host."""

    def assertHit(self, r: subprocess.CompletedProcess, work: Path, word: str):
        self.assertEqual(r.returncode, contain.CAP_EXIT, r.stdout[-500:] + r.stderr[-2000:])
        problem = contain.outcome(work)
        self.assertIsNotNone(problem)
        self.assertIn(contain.CAP_REASON, problem)
        self.assertIn(word, problem)

    def filler(self, then: str) -> str:
        """Write 1 MiB files in turn to the work directory, /tmp and /dev/shm until one fails, 32 of them at most."""
        return (
            "import os, time\n"
            "made = 0\n"
            "for i in range(32):\n"
            "    d = (os.environ['HOME'], '/tmp', '/dev/shm')[i % 3]\n"
            "    try:\n"
            "        with open(f'{d}/f{i}', 'wb') as f:\n"
            "            f.write(bytes(1 << 20))\n"
            "    except OSError:\n"
            "        break\n"
            "    made += 1\n"
            "print(made, flush=True)\n" + then
        )

    def test_writing_past_the_cap_ends_the_run(self):
        self.assertLessEqual(32 << 20, 4 * SMALL.work)
        for then in ("time.sleep(20)\n", ""):
            with work_dir() as work:
                started = time.monotonic()
                r = run_in(self.filler(then), work, keep=["f0"], caps=SMALL)
                self.assertHit(r, work, "work directory and /tmp")
                self.assertLess(time.monotonic() - started, 15)
                self.assertLessEqual(contain.usage(work)["peak"]["bytes"], SMALL.work)
                self.assertFalse((work / "f0").exists())

    def test_a_staged_work_directory_over_the_cap_runs_nothing(self):
        with work_dir() as work:
            for i in range(4):
                (work / f"f{i}").write_bytes(bytes(3 << 20))
            r = run_in("print('ran')", work, caps=SMALL)
            self.assertHit(r, work, "work directory and /tmp")
            self.assertNotIn("ran\n", r.stdout)

    def test_making_too_many_files_ends_the_run(self):
        code = (
            "import time\n"
            "for i in range(800):\n"
            "    try:\n"
            "        open(f'/tmp/e{i}', 'w').close()\n"
            "    except OSError:\n"
            "        break\n"
            "time.sleep(20)\n"
        )
        with work_dir() as work:
            self.assertHit(run_in(code, work, caps=SMALL), work, "files")

    def test_starting_too_many_processes_ends_the_run(self):
        code = (
            "import os, time\n"
            "made = 0\n"
            "for i in range(72):\n"
            "    try:\n"
            "        pid = os.fork()\n"
            "    except OSError:\n"
            "        break\n"
            "    if pid == 0:\n"
            "        time.sleep(5)\n"
            "        os._exit(0)\n"
            "    made += 1\n"
            "print(made, flush=True)\n"
            "time.sleep(5)\n"
        )
        self.assertLessEqual(72, 3 * SMALL.tasks)
        for _ in range(5):
            with work_dir() as work:
                r = run_in(code, work, caps=SMALL)
                self.assertHit(r, work, "processes and threads")
                self.assertLessEqual(contain.usage(work)["peak"]["tasks"], SMALL.tasks)
            made = r.stdout.partition("\n")[0]
            if made.isdigit():
                break
        self.assertTrue(made.isdigit(), "the watcher ended every run before it said what the kernel let it start: " + r.stdout[-500:])
        self.assertTrue(SMALL.tasks // 2 < int(made) < SMALL.tasks, made)

    def test_writing_too_much_output_ends_the_run(self):
        code = (
            "import sys, time\n"
            "for i in range(64):\n"
            "    sys.stdout.write('x' * 4096)\n"
            "sys.stdout.flush()\n"
            "time.sleep(20)\n"
        )
        with work_dir() as work:
            r = run_in(code, work, caps=SMALL)
            self.assertHit(r, work, "stdout and stderr")
            self.assertEqual(r.stdout.split("contain:")[0], "x" * SMALL.output)

    def test_keeping_too_much_ends_the_run(self):
        code = (
            "import os\n"
            "os.chdir(os.environ['HOME'])\n"
            "open('trace.txt', 'w').write('x' * 100)\n"
            "with open('sparse', 'wb') as f:\n"
            "    f.truncate(4 << 20)\n"
        )
        tree = (
            "import os\n"
            "os.chdir(os.environ['HOME'])\n"
            "os.mkdir('views')\n"
            "for i in range(4):\n"
            "    open(f'views/{i}', 'wb').write(bytes(1 << 19))\n"
        )
        for stand_in, keep in ((code, ["trace.txt", "sparse"]), (tree, ["views"])):
            with work_dir() as work:
                r = run_in(stand_in, work, keep=keep, caps=SMALL)
                self.assertHit(r, work, "copy back")
                self.assertEqual(sorted(p.name for p in work.iterdir()), [contain.REPORT])

    def test_a_cut_off_run_leaves_no_clean_report(self):
        with work_dir() as work:
            contain.report_path(work).write_text('{"hit": []}')
            cmd, env = contain.command([*PYTHON, "import time; print(1, flush=True); time.sleep(20)"], work=work)
            proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            self.assertEqual(proc.stdout.readline(), b"1\n")
            proc.kill()
            proc.wait(20)
            proc.stdout.close()
            self.assertIn(contain.CAP_REASON, contain.outcome(work))

    def test_a_live_file_is_followed_and_a_stopped_run_keeps_its_files(self):
        code = (
            "import os, time\n"
            "os.chdir(os.environ['HOME'])\n"
            "t = open('trace.txt', 'w')\n"
            "t.write('a\\n'); t.flush()\n"
            "time.sleep(2)\n"
            "t.write('b\\n'); t.flush()\n"
            "open('sound.txt', 'w').write('s')\n"
            "print(1, flush=True)\n"
            "time.sleep(30)\n"
        )
        with work_dir() as work:
            cmd, env = contain.command([*PYTHON, code], work=work, keep=["sound.txt"], live=["trace.txt"], stoppable=True)
            proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 20
                while not ((work / "trace.txt").is_file() and (work / "trace.txt").read_text()) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(contain.read_range(work.parent, "work/trace.txt", 0), b"a\n")
                self.assertEqual(proc.stdout.readline(), b"1\n")
                contain.stop(proc)
                proc.wait(20)
            finally:
                proc.kill()
                proc.stdout.close()
            self.assertEqual(((work / "trace.txt").read_text(), (work / "sound.txt").read_text()), ("a\nb\n", "s"))
            self.assertIsNone(contain.outcome(work))

    def test_a_capped_game_fails_its_run_and_is_not_tried_again(self):
        import playtest
        import reference
        with tempfile.TemporaryDirectory() as top:
            run = types.SimpleNamespace(work=Path(top), contained=True, netns=None, testmode=Path("t"), collect=[], recordings=lambda: [],
                                        result="PASS", reason="", kind="", notes=[])
            inst = playtest.Instance(run, 1)
            inst.game.mkdir(parents=True)
            inst.game_src = Path(top)
            run.instances = [inst]
            with mock.patch.object(contain, "CAPS", SMALL):
                cmd, env = inst.confine([*PYTHON, self.filler("")], {"WINEPREFIX": str(inst.prefix)})
            inst.wine = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
            inst.wine.wait(30)
            contain.stop(inst.wine)
            playtest.Run.check_caps(run)
            self.assertEqual((run.result, run.kind), ("FAIL", "cap"))
            self.assertIn(contain.CAP_REASON, run.reason)
            self.assertFalse(reference.should_retry(f"FAIL  allied-victory (0:01) {run.reason}"))



def template_state(template: Path) -> dict:
    """Every entry of `template`: its mode, time of change, and bytes or link target."""
    found = {}
    for path in [template, *sorted(template.rglob("*"))]:
        info = path.lstat()
        body = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        found[path.relative_to(template).as_posix()] = (info.st_mode, info.st_mtime_ns, body)
    return found


@contextlib.contextmanager
def replayer_route():
    """The replayer route's contained directory, as tools/oraclegate.py makes it, with a stand-in for the template Wine prefix."""
    import oraclegate
    with tempfile.TemporaryDirectory() as top, tempfile.TemporaryDirectory() as made:
        template = Path(made) / "prefix"
        (template / "drive_c").mkdir(parents=True)
        (template / "dosdevices").mkdir()
        (template / "dosdevices/c:").symlink_to("../drive_c")
        (template / "drive_c/dll").write_text("dll")
        (template / "system.reg").write_text("reg")
        (template / "small").write_text("small")
        with (template / "big").open("wb") as f:
            f.truncate(contain.LINK_SIZE)
        with mock.patch.dict(os.environ, {contain.FLAG: "1"}), mock.patch.object(oraclegate.playtest, "template_prefix", return_value=template):
            yield oraclegate, oraclegate.contained_work(Path(top) / "contain"), template


class ReplayerRoute(unittest.TestCase):
    def test_nothing_of_the_prefix_is_copied_on_the_host(self):
        with replayer_route() as (oraclegate, work, template), mock.patch.object(contain, "program", return_value="bwrap"), \
                mock.patch.object(contain.subprocess, "run") as run:
            cmd, _ = oraclegate.confined_wine(["wine", "x"], work)
            self.assertEqual(list(work.iterdir()), [])
            self.assertEqual(run.call_count, 0)
            spec = json.loads(cmd[-1])
            self.assertEqual((spec["trees"], spec["read_only"]), ({"prefix": str(template)}, []))

    @unittest.skipUnless(CONTAINER, "bubblewrap cannot make a container here")
    def test_each_run_gets_a_fresh_prefix_and_cannot_write_the_template(self):
        with replayer_route() as (oraclegate, work, template):
            mounted = f"{contain.TREES}/prefix"
            code = (
                "import os\n"
                "os.chdir(os.environ['WINEPREFIX'])\n"
                "print(*(open(n).read() for n in ('system.reg', 'small', 'drive_c/dll', 'dosdevices/c:/dll')), os.path.getsize('big'))\n"
                "for name in ('system.reg', 'small', 'drive_c/new'):\n"
                "    open(name, 'w').write('changed')\n"
                "def tried(what, action, *args):\n"
                "    try:\n"
                "        action(*args)\n"
                "        print('did', what, args[0])\n"
                "    except OSError:\n"
                "        pass\n"
                "def write(path, mode='r+'):\n"
                "    with open(path, mode) as f:\n"
                "        f.write('changed')\n"
                f"for path in ('drive_c/dll', 'big', 'dosdevices/c:/dll', {mounted + '/system.reg'!r}, {mounted + '/drive_c/dll'!r}, {str(template / 'system.reg')!r}):\n"
                "    tried('write', write, path)\n"
                "    tried('chmod', os.chmod, path, 0o777)\n"
                "    tried('touch', os.utime, path)\n"
                f"for path in ({mounted + '/system.reg'!r}, {mounted + '/drive_c/dll'!r}):\n"
                "    tried('unlink', os.unlink, path)\n"
                "    tried('rename', os.rename, path, path + '.old')\n"
                f"tried('create', write, {mounted + '/new'!r}, 'w')\n"
                f"tried('create', write, {str(template / 'new')!r}, 'w')\n"
            )
            before = template_state(template)
            for _ in range(2):
                cmd, env = oraclegate.confined_wine([*PYTHON, code], work)
                r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
                self.assertEqual(r.stdout, f"reg small dll dll {contain.LINK_SIZE}\n", r.stderr)
                self.assertIsNone(contain.outcome(work))
            self.assertEqual(template_state(template), before)
            self.assertEqual(sorted(p.name for p in work.iterdir()), [contain.REPORT])


class Faults(unittest.TestCase):
    def test_no_report_is_a_fault(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn(contain.CAP_REASON, contain.outcome(Path(d)))

    def test_a_capped_run_is_never_retried(self):
        import reference
        import tracediff
        scenario = reference.scenario_files()["allied-victory"]
        error = tracediff.Error(f"playtest.py failed: FAIL  allied-victory (0:01) {contain.CAP_REASON}: it filled its work directory")
        for retry_any in (False, True):
            with mock.patch.object(reference, "has_recording", return_value=False), \
                    mock.patch.object(tracediff, "play", side_effect=error) as play:
                with self.assertRaises(tracediff.Error):
                    reference.play_scenario(Path("TotalA.exe"), scenario, None, retry_any=retry_any)
            self.assertEqual(play.call_count, 1)


class ReadBack(unittest.TestCase):
    def test_links_and_size(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as outside:
            root = Path(d)
            (root / "a.txt").write_text("hello")
            (Path(outside) / "secret").write_text("secret")
            (root / "link").symlink_to(Path(outside) / "secret")
            (root / "dirlink").symlink_to(outside)
            (root / "sub").mkdir()
            (root / "sub" / "b").write_text("b")
            (root / "sub" / "c").symlink_to(Path(outside) / "secret")
            self.assertEqual(contain.read_file(root, "a.txt"), b"hello")
            self.assertIsNone(contain.read_file(root, "link"))
            self.assertIsNone(contain.read_file(root, "dirlink/secret"))
            self.assertIsNone(contain.read_file(root, "../x"))
            self.assertIsNone(contain.read_file(root, "missing"))
            with self.assertRaises(contain.TooBig):
                contain.read_file(root, "a.txt", cap=2)
            dest = Path(d) / "out"
            self.assertFalse(contain.copy_file(root, "link", dest / "x"))
            self.assertTrue(contain.copy_file(root, "a.txt", dest / "a"))
            with self.assertRaises(contain.TooBig):
                contain.copy_file(root, "a.txt", dest / "small", cap=2)
            self.assertFalse((dest / "small").exists())
            tree = Path(d) / "tree"
            self.assertTrue(contain.copy_tree(root, "sub", tree))
            self.assertEqual(sorted(p.name for p in tree.iterdir()), ["b"])
            self.assertFalse(contain.copy_tree(root, "dirlink", Path(d) / "t2"))

    def test_range_reads_skip_links_and_fifos(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as outside:
            game = Path(d) / "game"
            game.mkdir()
            (game / "trace.txt").write_text("abcdef")
            self.assertEqual(contain.read_range(Path(d), "game/trace.txt", 2), b"cdef")
            (game / "trace.txt").unlink()
            (Path(outside) / "secret").write_text("secret")
            (game / "trace.txt").symlink_to(Path(outside) / "secret")
            self.assertIsNone(contain.read_range(Path(d), "game/trace.txt", 0))
            (game / "trace.txt").unlink()
            os.mkfifo(game / "trace.txt")
            self.assertIsNone(contain.read_range(Path(d), "game/trace.txt", 0))
            (game / "trace.txt").unlink()
            (game / "trace.txt").write_text("x" * 10)
            with self.assertRaises(contain.TooBig):
                contain.read_range(Path(d), "game/trace.txt", 0, cap=5)

    def test_keep_run_and_the_watch_read_no_links(self):
        import reference
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as outside:
            game = Path(d) / "i1" / "game"
            game.mkdir(parents=True)
            (Path(outside) / "secret").write_text("secret")
            (game / "sound.txt").symlink_to(Path(outside) / "secret")
            os.mkfifo(game / "trace.txt")
            kept = reference.keep_run(game, "t-1574")
            try:
                self.assertEqual(list(kept.iterdir()), [])
            finally:
                shutil.rmtree(kept, ignore_errors=True)
            run = reference.LiveRun(mock.Mock(pid=1), "t")
            run.path = game / "trace.txt"
            watch = reference.Watch({"t": ((), [])})
            watch.check("t", run)
            self.assertEqual(run.read, b"")

    def test_fifo_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkfifo(Path(d) / "f")
            self.assertIsNone(contain.read_file(Path(d), "f"))


if __name__ == "__main__":
    unittest.main()
