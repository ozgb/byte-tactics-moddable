"""Tests for verdictlint.py: a verdict in the spec's own words passing, and each refusal rule on a planted body.

    uv run tools/test_verdictlint.py
"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import speclint
import verdictlint

SOURCE = """\
#include "meteors.h"
// FUNCTION: 0x437de0
void UpdateMeteorShower(int tickCount)
{
    if (g_meteorNextStrike <= (unsigned int)tickCount) {
        localTargetZ = (int)((__int64)GameRand(RAND_STREAM_MAIN) * g_game->height / 0x8000);
    }
}
"""

KIT_DOC = """\
# Kit
The field `SimGlobals.g_meteorNextStrike`, the service `GameRand` and the stream `RAND_STREAM_MAIN` are documented here.
"""

PASSING = """\
Spec reviewer: phase 2, leakage.

- Section 4, meteor strikes: the target height is drawn once per strike, but the spec says it is drawn twice.
- Section 5: the divisor is 32768, as the recordings show; `g_meteorNextStrike` is compared as unsigned.
- The example in section 7 gives 0x8000 for the divisor and reproduces.

changes
"""


class Verdict(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "src" / "map").mkdir(parents=True)
        (root / "src" / "map" / "meteors.cpp").write_text(SOURCE)
        self.kit = root / "kit"
        (self.kit / "docs").mkdir(parents=True)
        (self.kit / "docs" / "kit.md").write_text(KIT_DOC)
        (self.kit / "MANIFEST.json").write_text(json.dumps({"files": []}))
        self.root = root
        self.ids = verdictlint.source_identifiers(root)
        self.kit_ids = speclint.identifiers(speclint.kit_text(self.kit))

    def tearDown(self):
        self.tmp.cleanup()

    def problems(self, body):
        return [m for _, m in verdictlint.lint(body, self.ids, self.kit_ids, self.kit)]

    def refused(self, body, word):
        found = self.problems(body)
        self.assertTrue(any(word in m for m in found), (word, found))

    def test_spec_words_pass(self):
        self.assertEqual(self.problems(PASSING), [])

    def test_source_function_refused(self):
        self.refused("The spec misses what UpdateMeteorShower does first.", "UpdateMeteorShower")

    def test_source_local_refused(self):
        self.refused("The z is kept in `localTargetZ` before the draw.", "localTargetZ")

    def test_kit_name_allowed(self):
        self.assertEqual(self.problems("`GameRand` is drawn from `RAND_STREAM_MAIN`."), [])

    def test_decompiler_names_refused(self):
        self.refused("FUN_00437de0 reads it", "FUN_00437de0")
        self.refused("DAT_004f1234 holds it", "DAT_004f1234")
        self.refused("param_3 is the tick", "param_3")
        self.refused("local_1c is the target", "local_1c")
        self.refused("iVar4 counts the strikes", "iVar4")

    def test_address_refused(self):
        self.refused("The function at 0x437de0 differs.", "0x437de0")

    def test_short_hex_value_allowed(self):
        self.assertEqual(self.problems("The divisor 0x8000 is exact."), [])

    def test_source_path_refused(self):
        self.refused("See src/map/meteors.cpp for the draw.", "src/map/meteors.cpp")
        self.refused("See include/meteors.h.", "include/meteors.h")

    def test_source_line_refused(self):
        self.refused("The draw is at meteors.cpp:929.", "meteors.cpp:929")

    def test_kit_path_allowed(self):
        (self.kit / "docs" / "sim-events.md").write_text("x")
        self.assertEqual(self.problems("Cite docs/sim-events.md."), [])
        (self.kit / "lib" / "bitexact").mkdir(parents=True)
        (self.kit / "lib" / "bitexact" / "README.md").write_text("x")
        self.assertEqual(self.problems("Cite lib/bitexact/README.md."), [])
        self.refused("Cite lib/bitexact/other.cpp.", "lib/bitexact/other.cpp")

    def test_no_kit_refuses_kit_names(self):
        found = verdictlint.lint("`GameRand` is drawn.", self.ids, set(), None)
        self.assertTrue(any("GameRand" in m for _, m in found))

    def test_line_numbers_reported(self):
        found = verdictlint.lint("fine\nbad FUN_00437de0\n", self.ids, self.kit_ids, self.kit)
        self.assertEqual([n for n, _ in found], [2])

    def run_main(self, body, *extra):
        path = self.root / "body.md"
        path.write_text(body)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = verdictlint.main([str(path), "--kit", str(self.kit), "--root", str(self.root), *extra])
        return code, out.getvalue()

    def test_main_exit_codes(self):
        self.assertEqual(self.run_main(PASSING)[0], 0)
        code, out = self.run_main("UpdateMeteorShower is at src/map/meteors.cpp:929\n")
        self.assertEqual(code, 1)
        self.assertIn("body.md:1:", out)

    def test_main_refuses_a_non_kit(self):
        (self.kit / "MANIFEST.json").unlink()
        self.assertEqual(self.run_main(PASSING)[0], 2)


if __name__ == "__main__":
    unittest.main()
