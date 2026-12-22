"""Unit tests for the check that rejects references the carve link would misbind
(tools/carve.py: original_refs, reference_problem, target_problem).

    uv run tools/test_carve.py
"""

import struct
import tempfile
import unittest

from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from carve import (Positional, changed_functions, marker_address, marker_table, member_name, original_refs,
                   reference_problem, target_problem, unconfirmed_functions, using_functions)
from place import CODE, REL_DIR32, REL_REL32, Obj, Sec, Sym

BASE = 0x400000
LO, HI = BASE + 0x1000, BASE + 0x200000
VA = 0x401000


def call(target_field: int) -> bytes:
    return b"\xe8" + struct.pack("<i", target_field)


def push_addr(addr: int) -> bytes:
    return b"\x68" + struct.pack("<I", addr)


ORIGINAL = push_addr(0x450000) + call(0x1000) + b"\x56" + call(0x2000) + b"\xc3"
SHIFTED = call(0x3000) + ORIGINAL


def relocs_of(refs):
    return list(refs)


class ReferenceCheck(unittest.TestCase):
    def test_original_refs(self):
        self.assertEqual(original_refs(ORIGINAL, VA, LO, HI), [(1, "abs"), (6, "rel"), (12, "rel")])

    def test_unshifted_passes(self):
        refs = original_refs(ORIGINAL, VA, LO, HI)
        for off, _ in refs:
            self.assertIsNone(reference_problem(refs, relocs_of(refs), off))

    def test_inserted_call_fails(self):
        refs = original_refs(ORIGINAL, VA, LO, HI)
        ours = original_refs(SHIFTED, VA, LO, HI)
        found = [reference_problem(refs, ours, off) for off, _ in ours]
        self.assertTrue(all(found))
        self.assertEqual(found[0][1], 1)

    def test_kind_mismatch_fails(self):
        refs = [(1, "abs")]
        self.assertIsNotNone(reference_problem(refs, [(1, "rel")], 1))

    def test_branch_inside_function_is_no_reference(self):
        code = b"\x90" + call(0) + b"\xc3"
        self.assertEqual(original_refs(code, VA, LO, HI), [])

    def test_target_kinds(self):
        text, slots = (0x401000, 0x1000), {0x4a0000}
        self.assertIsNone(target_problem(REL_REL32, "_f", 0x401800, text, slots))
        self.assertIsNotNone(target_problem(REL_REL32, "_f", 0x4a1000, text, slots))
        self.assertIsNone(target_problem(REL_DIR32, "__imp__Sleep@4", 0x4a0000, text, slots))
        self.assertIsNotNone(target_problem(REL_DIR32, "__imp__Sleep@4", 0x4a0004, text, slots))
        self.assertIsNotNone(target_problem(REL_DIR32, "?g@@3HA", 0x4a0000, text, slots))
        self.assertIsNotNone(target_problem(REL_DIR32, "?g@@3HA", 0x401800, text, slots))
        self.assertIsNone(target_problem(REL_DIR32, "?g@@3HA", 0x4b0000, text, slots))


class UncheckedSites(unittest.TestCase):
    def positional(self, code: bytes):
        img = SimpleNamespace(pristine=bytearray(b"\0" * 0x1000 + code), base=VA - 0x1000, size=0x200000)
        check = Positional.__new__(Positional)
        check.img, check.text, check.slots, check.absolutes, check.cache, check.problems = (
            img, (VA, 0x1000), set(), set(), {}, {})
        check.markers = {}
        return check

    def test_reference_after_the_jump_table_cut_fails(self):
        code = call(0x1000) + b"\x90" * 3 + b"\xc3"
        own = Sym(0, "$L1", 0, 1, 3, False)
        far = Sym(1, "?F@@YAXXZ", 0, 0, 2, False)
        sec = Sec(1, ".text", 0x60000020, code, [(0, 0, REL_DIR32), (4, 0, REL_DIR32), (1, 1, REL_REL32)])
        obj = SimpleNamespace(syms={0: own, 1: far}, path=SimpleNamespace(name="x.obj"))
        check = self.positional(code)
        found = check.problem("F", obj, sec, 0, len(code), VA, 1, REL_REL32, far, VA + 0x100)
        self.assertIn("jump table", found)

    def test_reference_before_any_table_passes(self):
        code = call(0x1000) + b"\xc3"
        far = Sym(1, "?F@@YAXXZ", 0, 0, 2, False)
        sec = Sec(1, ".text", 0x60000020, code, [(1, 1, REL_REL32)])
        obj = SimpleNamespace(syms={1: far}, path=SimpleNamespace(name="x.obj"))
        check = self.positional(code)
        self.assertIsNone(check.problem("F", obj, sec, 0, len(code), VA, 1, REL_REL32, far, VA + 0x100))

    def shifted(self, symbols):
        original = call(0x1000) + b"\xc3"
        ours = b"\x90" * 5 + call(0x1000) + b"\xc3"
        func = Sym(1, "?F@@YGXXZ", 0, 0, 2, False)
        sec = Sec(1, ".text", 0x60000020, ours, [(6, 1, REL_REL32)])
        obj = SimpleNamespace(syms={1: func}, path=SimpleNamespace(name="x.obj"))
        check = self.positional(original)
        check.markers = symbols
        return check, obj, sec, func, len(ours)

    def test_misaligned_site_of_an_unmarked_name_fails(self):
        check, obj, sec, func, size = self.shifted({})
        self.assertIsNotNone(check.problem("F", obj, sec, 0, size, VA, 6, REL_REL32, func, VA + 0x100))

    def test_misaligned_site_of_a_marked_name_passes(self):
        check, obj, sec, func, size = self.shifted({"?F@@YGXXZ": VA + 0x100})
        self.assertIsNone(check.problem("F", obj, sec, 0, size, VA, 6, REL_REL32, func, VA + 0x900))

    def test_marker_names_only_plain_functions(self):
        placer = SimpleNamespace(pieces=[], symbols={"F": 0x401100, "C::F": 0x401200})
        table = marker_table(placer, {"?F@@YGXXZ", "?F@C@@QAEXXZ", "?F@?$T@H@std@@YGXXZ"})
        self.assertEqual(table, {"?F@@YGXXZ": 0x401100})
        self.assertEqual(marker_address("?F@@YGXXZ", table), 0x401100)
        self.assertIsNone(marker_address("?F@C@@QAEXXZ", table))

    def test_overloads_without_placed_pieces_have_no_marker(self):
        placer = SimpleNamespace(pieces=[], symbols={"F": 0x401100})
        self.assertEqual(marker_table(placer, {"?F@@YGXPAD@Z", "?F@@YAXPBD@Z"}), {})

    def test_placed_overloads_each_get_their_own_address(self):
        def piece(name, va):
            sym = Sym(1, name, 0, 1, 2, False)
            sec = SimpleNamespace(index=1)
            return SimpleNamespace(source=CODE, obj=SimpleNamespace(library=False, syms={1: sym}),
                                   sec=sec, lo=0, hi=8, va=va)
        placer = SimpleNamespace(pieces=[piece("?F@@YGXPAD@Z", 0x401000), piece("?F@@YAXPBD@Z", 0x402000)],
                                 symbols={"F": 0x401000})
        table = marker_table(placer, set())
        self.assertEqual(table, {"?F@@YGXPAD@Z": 0x401000, "?F@@YAXPBD@Z": 0x402000})


class MarkerBinding(unittest.TestCase):
    NAME = "?F@@YGXXZ"

    def setup(self, votes):
        check = Positional.__new__(Positional)
        check.markers, check.problems = {self.NAME: VA + 0x200}, {}
        placer = SimpleNamespace(ref_targets=defaultdict(Counter, votes), learned={})
        return check, placer

    def test_marked_callee_without_a_reference_binds_to_its_marker(self):
        check, placer = self.setup({})
        check.bind_markers(placer, {self.NAME})
        self.assertEqual(placer.learned, {self.NAME: VA + 0x200})
        self.assertEqual(placer.ref_targets[self.NAME].most_common(1)[0][0], VA + 0x200)
        self.assertEqual(check.problems, {})

    def test_overloads_bind_each_to_its_own_marker(self):
        stdcall, cdecl = "?F@@YGXPAD@Z", "?F@@YAXPBD@Z"
        check, placer = self.setup({stdcall: Counter({VA + 0x200: 1})})
        check.markers = {stdcall: VA + 0x200, cdecl: VA + 0x900}
        check.bind_markers(placer, {stdcall, cdecl})
        self.assertEqual(check.problems, {})
        self.assertEqual(placer.learned, {cdecl: VA + 0x900})

    def test_shifted_call_to_an_overload_never_takes_the_other_marker(self):
        stdcall, cdecl = "?F@@YGXPAD@Z", "?F@@YAXPBD@Z"
        check, placer = self.setup({cdecl: Counter({VA + 0x200: 1})})
        check.markers = {stdcall: VA + 0x200, cdecl: VA + 0x900}
        check.bind_markers(placer, {stdcall, cdecl})
        (message,) = check.problems
        self.assertIn(cdecl, message)
        self.assertIn(hex(VA + 0x900), message)
        self.assertNotIn(cdecl, placer.learned)

    def test_marker_that_disagrees_with_the_positional_vote_fails(self):
        check, placer = self.setup({self.NAME: Counter({VA + 0x300: 2})})
        check.bind_markers(placer, {self.NAME})
        (message,) = check.problems
        self.assertIn(self.NAME, message)
        self.assertIn(hex(VA + 0x200), message)
        self.assertIn(hex(VA + 0x300), message)
        self.assertEqual(placer.learned, {})


class NewFunctionNames(unittest.TestCase):
    LOGGED = "?SetAuxVolumeLogged@Sound@@QAEHHH@Z"
    ORIGINAL = "?SetAuxVolume@Sound@@QAEHHH@Z"
    COPY = "?insert@List_004737c0@@QAEXPAUTeleportParticle@@IABU2@@Z"
    VECTOR = ("?insert@?$vector@UTeleportParticle@@V?$allocator@UTeleportParticle@@@@@@"
              "QAEXPAUTeleportParticle@@IABU2@@Z")
    CHANGED_FUNC, UNCHANGED_FUNC = 0x45c820, 0x401000

    def placer(self, uses: dict[int, list[str]]):
        pieces = []
        for va, names in uses.items():
            syms = {i: Sym(i, name, 0, 0, 2, False) for i, name in enumerate(names)}
            code = b"".join(call(0) for _ in names)
            sec = Sec(1, ".text", 0x60000020, code, [(5 * i + 1, i, REL_REL32) for i in syms])
            obj = SimpleNamespace(syms=syms, library=False)
            pieces.append(SimpleNamespace(obj=obj, sec=sec, lo=0, hi=len(code), va=va, source=CODE))
        return SimpleNamespace(pieces=pieces)

    def refused(self, truth, uses, symbols=None, data_refs=frozenset()):
        users = using_functions(self.placer(uses), [])
        return unconfirmed_functions(truth, set(data_refs), symbols or {}, users, {self.CHANGED_FUNC})

    def test_new_method_at_an_original_call_in_a_changed_function_is_refused(self):
        truth = {self.LOGGED: (self.ORIGINAL, 0)}
        found = self.refused(truth, {self.CHANGED_FUNC: [self.LOGGED]})
        self.assertEqual(list(found), [self.LOGGED])
        self.assertIn(self.ORIGINAL, found[self.LOGGED])
        self.assertIn("0x45c820", found[self.LOGGED])

    def test_respelled_insert_copy_still_binds(self):
        self.assertEqual(self.refused({self.COPY: (self.VECTOR, 0)}, {self.CHANGED_FUNC: [self.COPY]}), {})

    def test_name_an_unchanged_function_uses_binds(self):
        truth = {self.LOGGED: (self.ORIGINAL, 0)}
        uses = {self.CHANGED_FUNC: [self.LOGGED], self.UNCHANGED_FUNC: [self.LOGGED]}
        self.assertEqual(self.refused(truth, uses), {})

    def test_known_or_data_names_bind(self):
        truth = {self.LOGGED: (self.ORIGINAL, 0)}
        uses = {self.CHANGED_FUNC: [self.LOGGED]}
        self.assertEqual(self.refused(truth, uses, symbols={"Sound::SetAuxVolumeLogged": 0x4b0000}), {})
        self.assertEqual(self.refused(truth, uses, data_refs={self.LOGGED}), {})
        self.assertEqual(self.refused({self.LOGGED: 0x4f0000}, uses), {})

    def test_member_names(self):
        self.assertEqual(member_name(self.LOGGED), "SetAuxVolumeLogged")
        self.assertEqual(member_name(self.VECTOR), "insert")
        self.assertEqual(member_name("??0Class_0044e2d0@@QAE@XZ"), member_name("??0PathOrder@@QAE@XZ"))
        self.assertEqual(member_name("??_GPathOrder@@UAEPAXI@Z"), "??_G")
        self.assertEqual(member_name("??$max@H@std@@YAABHABH0@Z"), "max")
        self.assertEqual(member_name("__imp__SmackWait@4"), "SmackWait")
        self.assertEqual(member_name("_memset"), "memset")

    def test_changed_functions_reads_the_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "changed.txt"
            path.write_text("# comment\n0x45c820 HandleMusicOptionsClick\n\n0x406f80 ReactToAttack\n")
            self.assertEqual(changed_functions(path), {0x45c820, 0x406f80})


if __name__ == "__main__":
    unittest.main()
