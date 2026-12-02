import tempfile
import unittest
from pathlib import Path

import btm_modules


class PrepareOutTests(unittest.TestCase):
    def test_a_directory_that_is_not_an_earlier_output_is_refused_and_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "keep.txt").write_text("x")
            with self.assertRaises(SystemExit):
                btm_modules.prepare_out(Path(tmp), ["ai"])
            self.assertTrue((Path(tmp) / "keep.txt").is_file())

    def test_an_earlier_output_loses_only_the_files_the_tool_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for name in ("btm.txt", "ai.wasm", "other.txt"):
                (out / name).write_text("x")
            btm_modules.prepare_out(out, ["ai"])
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["other.txt"])

    def test_a_new_directory_is_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new"
            btm_modules.prepare_out(out, ["ai"])
            self.assertTrue(out.is_dir())


if __name__ == "__main__":
    unittest.main()
