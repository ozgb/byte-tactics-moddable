import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contain

ROOT = Path(__file__).resolve().parent.parent


def usable() -> bool:
    try:
        contain._checked = False
        contain.check(probe=["/usr/bin/true"])
        return True
    except contain.Refused:
        return False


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


@unittest.skipUnless(usable(), "bubblewrap cannot make a container here")
class Confined(unittest.TestCase):
    def run_in(self, code: str, work: Path, **kw) -> subprocess.CompletedProcess:
        cmd, env = contain.command(["/usr/bin/python3", "-I", "-c", code], work=work, **kw)
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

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
            with tempfile.TemporaryDirectory() as work:
                r = self.run_in(code, Path(work))
        finally:
            server.close()
        self.assertEqual(r.stdout.strip(), "nothing", r.stderr)

    def test_environment_is_empty(self):
        with mock.patch.dict(os.environ, {"BT_SECRET": "x"}):
            with tempfile.TemporaryDirectory() as work:
                r = self.run_in("import os; print(sorted(os.environ))", Path(work), env={"WINEPREFIX": "/p"})
        self.assertNotIn("BT_SECRET", r.stdout)
        self.assertIn("WINEPREFIX", r.stdout)

    def test_only_work_is_writable(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as ro:
            code = (
                f"open({str(Path(work) / 'a')!r}, 'w').write('x')\n"
                "try:\n"
                f"    open({str(Path(ro) / 'b')!r}, 'w')\n"
                "    print('wrote input')\n"
                "except OSError:\n"
                "    print('ok')\n"
            )
            cmd, env = contain.command(["/usr/bin/python3", "-I", "-c", code], work=Path(work), read_only=[Path(ro)])
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.stdout.strip(), "ok", r.stderr)
            self.assertTrue((Path(work) / "a").is_file())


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
