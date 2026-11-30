"""Tests for tools/wineserver.py with a fake wineserver.

    python3 tools/test_wineserver.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wineserver

FAKE = """import sys
from pathlib import Path
log = Path(sys.argv[1])
with log.open("a") as f:
    f.write(sys.argv[3] + "\\n")
sys.exit(int(sys.argv[2]) if sys.argv[3] == "-p" else 0)
"""


class Persistent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.fake = self.dir / "fake_wineserver.py"
        self.fake.write_text(FAKE)
        self.log = self.dir / "calls.log"
        self.prefix = self.dir / "prefix"
        env = mock.patch.dict(os.environ, {"WINEPREFIX": str(self.prefix)})
        env.start()
        self.addCleanup(env.stop)

    def calls(self) -> list[str]:
        return self.log.read_text().split() if self.log.exists() else []

    def persistent(self, argv, p_status):
        return wineserver.persistent(argv, [sys.executable, str(self.fake), str(self.log), str(p_status)])

    def test_a_server_it_starts_is_killed_and_waited_for(self):
        with self.persistent(["/usr/bin/wine", "x.exe"], 0) as started:
            self.assertTrue(started)
            self.assertEqual(self.calls(), ["-p"])
        self.assertEqual(self.calls(), ["-p", "-k", "-w"])
        self.assertTrue(self.prefix.is_dir())

    def test_a_server_already_up_is_left_alone(self):
        with self.persistent(["wine", "x.exe"], 2) as started:
            self.assertFalse(started)
        self.assertEqual(self.calls(), ["-p"])

    def test_a_loader_that_is_not_wine_starts_nothing(self):
        with self.persistent(["python3", "core.py"], 0) as started:
            self.assertFalse(started)
        with self.persistent([], 0) as started:
            self.assertFalse(started)
        self.assertEqual(self.calls(), [])

    def test_the_server_is_killed_when_the_body_raises(self):
        with self.assertRaises(SystemExit):
            with self.persistent(["wine"], 0):
                sys.exit(1)
        self.assertEqual(self.calls(), ["-p", "-k", "-w"])

    def test_a_missing_wineserver_is_not_an_error(self):
        with wineserver.persistent(["wine"], [str(self.dir / "no-such-wineserver")]) as started:
            self.assertFalse(started)

    def test_wineserver_names_the_server(self):
        with mock.patch.dict(os.environ, {"WINESERVER": "/opt/wine/bin/wineserver"}):
            self.assertEqual(wineserver.command(), ["/opt/wine/bin/wineserver"])


if __name__ == "__main__":
    unittest.main()
