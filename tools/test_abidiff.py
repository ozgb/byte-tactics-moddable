"""Tests for abidiff.py, on synthetic header pairs in a temporary directory.

    uv run tools/test_abidiff.py
"""

import tempfile
import unittest
from pathlib import Path

import abidiff

SLOT_A = "int (__stdcall* A)(Unit* unit);"
SLOT_B = "void (__stdcall* B)(void);"
SLOT_C = "short (__stdcall* C)(int x);"


def header(slots: list[str], major: int = 1, minor: int = 0, data: str = "int a; int b;") -> str:
    return """struct Unit;
struct Player;
struct Foo;
struct UnitDef;
#define T_VERSION_MAJOR %d
#define T_VERSION_MINOR %d
struct TSeam {
%s
};
struct Data { %s };
""" % (major, minor, "\n".join(slots), data)


def manifest(built: int | None = 1, adapters: tuple = (), other: dict | None = None) -> dict:
    """A module manifest with one module built against major `built` of t (none when built is None) and adapters for the named slots from major 1."""
    majors = dict(other or {})
    if built is not None:
        majors["t"] = built
    return {"modules": [{"name": "m", "majors": majors}],
            "adapters": [{"interface": "t", "from_major": 1, "name": name, "args": [], "result": "void"} for name in adapters]}


def verdict(old: str, new: str, tagged: bool = True, modules: dict | None = None, name: str = "t") -> abidiff.Result:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "old").mkdir()
        (root / "new").mkdir()
        (root / ("old/%s.h" % name)).write_text(old)
        (root / ("new/%s.h" % name)).write_text(new)
        (result,) = abidiff.diff_dirs(root / "old", root / "new", tagged, modules)
    return result


class MajorBumpTest(unittest.TestCase):
    old = header([SLOT_A, SLOT_B])
    new = header([SLOT_A], major=2)

    def test_no_module_built_against_the_old_major_passes(self):
        for modules in (None, {"modules": []}, manifest(built=None), manifest(built=2), manifest(built=None, other={"u": 1})):
            result = verdict(self.old, self.new, modules=modules)
            self.assertTrue(result.ok, result)
            self.assertEqual(result.summary, "ok (major 1->2, no module built against 1)")
            self.assertTrue(result.details)

    def test_a_module_built_against_the_old_major_needs_an_adapter(self):
        result = verdict(self.old, self.new, modules=manifest())
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (adapter required: B)")

    def test_an_adapter_for_the_removed_slot_passes(self):
        result = verdict(self.old, self.new, modules=manifest(adapters=("B",)))
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (major 1->2, adapters: B)")

    def test_every_changed_slot_needs_its_adapter(self):
        old = header([SLOT_A, SLOT_C, SLOT_B])
        new = header(["int (__stdcall* A)(Player* unit);", SLOT_C, "void (__fastcall* B)(void);"], major=2)
        partial = verdict(old, new, modules=manifest(adapters=("A",)))
        self.assertEqual(partial.summary, "FAIL (adapter required: B)")
        none = verdict(old, new, modules=manifest())
        self.assertEqual(none.summary, "FAIL (adapter required: A, B)")
        full = verdict(old, new, modules=manifest(adapters=("A", "B")))
        self.assertEqual(full.summary, "ok (major 1->2, adapters: A, B)")

    def test_an_adapter_from_another_major_does_not_count(self):
        modules = manifest(adapters=("B",))
        modules["adapters"][0]["from_major"] = 0
        self.assertEqual(verdict(self.old, self.new, modules=modules).summary, "FAIL (adapter required: B)")
        modules["adapters"][0].update(from_major=1, interface="other")
        self.assertEqual(verdict(self.old, self.new, modules=modules).summary, "FAIL (adapter required: B)")

    def test_a_reorder_needs_an_adapter_for_each_slot_it_moves(self):
        old, new = header([SLOT_A, SLOT_B, SLOT_C]), header([SLOT_C, SLOT_A, SLOT_B], major=2)
        self.assertEqual(verdict(old, new, modules=manifest()).summary, "FAIL (adapter required: A, B, C)")
        self.assertEqual(verdict(old, new, modules=manifest(adapters=("A", "B", "C"))).summary, "ok (major 1->2, adapters: A, B, C)")

    def test_a_removed_struct_needs_an_adapter_for_its_slots(self):
        old = header([SLOT_A]) + "struct Extra { void (__stdcall* X)(void); };\n"
        new = header([SLOT_A], major=2)
        self.assertEqual(verdict(old, new, modules=manifest()).summary, "FAIL (adapter required: X)")
        self.assertEqual(verdict(old, new, modules=manifest(adapters=("X",))).summary, "ok (major 1->2, adapters: X)")

    def test_a_major_bump_with_only_new_slots_needs_no_adapter(self):
        result = verdict(self.old, header([SLOT_A, SLOT_B, SLOT_C], major=2), modules=manifest())
        self.assertEqual(result.summary, "ok (major 1->2, no slot changed)")

    def test_a_layout_change_fails_whatever_the_adapters(self):
        result = verdict(self.old, header([SLOT_A], major=2, data="int b; int a;"), modules=manifest(adapters=("B",)))
        self.assertFalse(result.ok, result)
        self.assertIn("moved or changed size", result.summary)

    def test_a_renamed_field_is_breaking(self):
        renamed = header([SLOT_A], data="int a; int c;")
        self.assertFalse(verdict(self.old, renamed, modules=manifest(built=None)).ok)
        result = verdict(self.old, header([SLOT_A], major=2, data="int a; int c;"), modules=manifest(built=None))
        self.assertTrue(result.ok, result)
        self.assertIn("field renamed or retyped at the same offset and width in Data", result.details)

    def test_long_to_int_is_a_retype_not_a_move(self):
        old = header([SLOT_A], data="unsigned long a; long b;")
        result = verdict(old, header([SLOT_A], major=2, data="unsigned a; int b;"), modules=manifest(built=None))
        self.assertTrue(result.ok, result)

    def test_a_field_that_changes_width_fails_against_a_built_module(self):
        result = verdict(self.old, header([SLOT_A], major=2, data="int a; short b;"), modules=manifest())
        self.assertIn("moved or changed size", result.summary)

    def test_going_down_fails(self):
        result = verdict(header([SLOT_A], major=3), header([SLOT_A], major=2), modules=manifest())
        self.assertFalse(result.ok)

    def test_the_checked_in_manifest_has_majors_for_its_modules(self):
        game = abidiff.json.loads(abidiff.MODULES_JSON.read_text())
        self.assertTrue(game["modules"])
        for module in game["modules"]:
            self.assertTrue(set(module["majors"]) <= set(game["majors"]))


class NewSlotTest(unittest.TestCase):
    old = header([SLOT_A, SLOT_B])

    def test_minor_bump_passes(self):
        result = verdict(self.old, header([SLOT_A, SLOT_B, SLOT_C], minor=1))
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (additive, minor 0->1)")

    def test_no_bump_fails(self):
        result = verdict(self.old, header([SLOT_A, SLOT_B, SLOT_C]))
        self.assertFalse(result.ok)
        self.assertIn("needs a minor bump", result.summary)

    def test_slot_inserted_before_the_end_is_breaking(self):
        result = verdict(self.old, header([SLOT_A, SLOT_C, SLOT_B], minor=1))
        self.assertFalse(result.ok)
        self.assertIn("major bump", result.summary)


class RemovedSlotTest(unittest.TestCase):
    old = header([SLOT_A, SLOT_B])

    def test_major_bump_needs_an_adapter_when_a_module_uses_the_old_major(self):
        result = verdict(self.old, header([SLOT_A], major=2), modules=manifest())
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (adapter required: B)")

    def test_minor_bump_fails(self):
        result = verdict(self.old, header([SLOT_A], minor=1))
        self.assertFalse(result.ok)
        self.assertIn("needs a major bump", result.summary)

    def test_no_bump_fails(self):
        result = verdict(self.old, header([SLOT_A]))
        self.assertFalse(result.ok)
        self.assertIn("needs a major bump", result.summary)

    def test_reorder_is_breaking(self):
        result = verdict(self.old, header([SLOT_B, SLOT_A], minor=1))
        self.assertFalse(result.ok)
        self.assertIn("needs a major bump", result.summary)


class RetypedSlotTest(unittest.TestCase):
    def check(self, old_slot: str, new_slot: str) -> None:
        old = header([old_slot, SLOT_B])
        major = verdict(old, header([new_slot, SLOT_B], major=2), modules=manifest())
        self.assertFalse(major.ok)
        self.assertEqual(major.summary, "FAIL (adapter required: A)")
        for new in (header([new_slot, SLOT_B], minor=1), header([new_slot, SLOT_B])):
            result = verdict(old, new)
            self.assertFalse(result.ok)
            self.assertIn("needs a major bump", result.summary)

    def test_unit_pointer_to_player_pointer_is_breaking_with_a_tag(self):
        self.check(SLOT_A, "int (__stdcall* A)(Player* unit);")

    def test_width_change(self):
        self.check("int (__stdcall* A)(int x);", "int (__stdcall* A)(short x);")

    def test_struct_pointer_to_another(self):
        self.check(SLOT_A, "int (__stdcall* A)(Player* unit);")

    def test_calling_convention(self):
        self.check(SLOT_A, "int (__fastcall* A)(Unit* unit);")

    def test_value_for_pointer(self):
        self.check("int (__stdcall* A)(int* x);", "int (__stdcall* A)(int x);")


class RetypeBeforeTagTest(unittest.TestCase):
    old = header(["int (__stdcall* A)(void* weapon);", SLOT_B])
    new = ["int (__stdcall* A)(Foo* weapon);", SLOT_B]

    def test_minor_bump_passes(self):
        result = verdict(self.old, header(self.new, minor=1), tagged=False)
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (additive, minor 0->1)")
        self.assertEqual(result.details, ["retype (before interfaces-v1), TSeam.A param 1: void * -> Foo *"])

    def test_no_bump_fails(self):
        self.assertFalse(verdict(self.old, header(self.new), tagged=False).ok)

    def test_major_bump_needs_an_adapter(self):
        result = verdict(self.old, header(self.new, major=2), tagged=False, modules=manifest())
        self.assertEqual(result.summary, "FAIL (adapter required: A)")

    def test_after_the_tag_it_is_breaking(self):
        result = verdict(self.old, header(self.new, minor=1))
        self.assertFalse(result.ok)
        self.assertIn("needs a major bump", result.summary)
        self.assertEqual(verdict(self.old, header(self.new, major=2), modules=manifest()).summary, "FAIL (adapter required: A)")

    def test_slot_keeping_retypes_pass(self):
        for a, b in (("Unit*", "Player*"), ("UnitDef*", "unsigned short"), ("int", "short"), ("char*", "int")):
            old = header(["int (__stdcall* A)(%s p);" % a])
            result = verdict(old, header(["int (__stdcall* A)(%s p);" % b], minor=1), tagged=False)
            self.assertTrue(result.ok, (a, b, result))

    def test_slot_changing_retypes_fail(self):
        for a, b in (("int", "double"), ("int", "Foo"), ("Foo*", "long long")):
            old = header(["int (__stdcall* A)(%s p);" % a])
            result = verdict(old, header(["int (__stdcall* A)(%s p);" % b], minor=1), tagged=False)
            self.assertFalse(result.ok, (a, b))
            self.assertIn("needs a major bump", result.summary)

    def test_calling_convention_and_return_type(self):
        old = header(["int (__stdcall* A)(Foo* p);"])
        self.assertFalse(verdict(old, header(["int (__fastcall* A)(Foo* p);"], minor=1), tagged=False).ok)
        self.assertFalse(verdict(old, header(["void (__stdcall* A)(Foo* p);"], minor=1), tagged=False).ok)
        self.assertTrue(verdict(old, header(["Foo* (__stdcall* A)(Foo* p);"], minor=1), tagged=False).ok)


class ReservedUseTest(unittest.TestCase):
    old = header([SLOT_A], data="int a; short reserved; short d;")

    def test_a_reserved_field_renamed_is_additive(self):
        new = "int a; short flags; short d;"
        result = verdict(self.old, header([SLOT_A], data=new, minor=1))
        self.assertTrue(result.ok, result)
        self.assertIn("reserved field put to use in Data: reserved -> flags", result.details)
        self.assertEqual(result.summary, "ok (additive, minor 0->1)")
        self.assertFalse(verdict(self.old, header([SLOT_A], data=new)).ok)

    def test_a_reserved_field_retyped_in_its_span_is_additive(self):
        old = header([SLOT_A], data="int a; int reserved;")
        for new in ("int a; unsigned short x; short y;", "int a; unsigned char x; char y; short z;", "int a; short x; short reserved2;"):
            result = verdict(old, header([SLOT_A], data=new, minor=1))
            self.assertTrue(result.ok, (new, result))
            self.assertTrue(any(d.startswith("reserved field put to use in Data") for d in result.details), result)

    def test_a_split_names_both_fields(self):
        result = verdict(header([SLOT_A], data="int a; int reserved;"), header([SLOT_A], data="int a; short x; short y;", minor=1))
        self.assertIn("reserved field put to use in Data: reserved -> x, y", result.details)

    def test_with_an_appended_field_too(self):
        result = verdict(self.old, header([SLOT_A], data="int a; short flags; short d; int e;", minor=1))
        self.assertTrue(result.ok, result)
        self.assertIn("field appended to Data", result.details)

    def test_a_field_spilling_past_the_span_is_a_layout_change(self):
        new = header([SLOT_A], data="int a; int flags;", minor=1)
        result = verdict(self.old, new)
        self.assertFalse(result.ok)
        self.assertIn("moved or changed size", result.summary)

    def test_a_size_change_without_appended_fields_fails(self):
        old = header([SLOT_A], data="int a; short reserved;")
        for new in ("int a; int flags;", "int a; short flags; short more;"):
            self.assertFalse(verdict(old, header([SLOT_A], data=new, minor=1)).ok, new)
        self.assertIn("moved or changed size", verdict(old, header([SLOT_A], data="int a; int flags;", minor=1)).summary)

    def test_another_field_changing_with_it_fails(self):
        self.assertFalse(verdict(self.old, header([SLOT_A], data="int b; short flags; short d;", minor=1)).ok)
        self.assertFalse(verdict(self.old, header([SLOT_A], data="int a; short flags; short e;", minor=1)).ok)

    def test_a_field_not_called_reserved_stays_breaking(self):
        old = header([SLOT_A], data="int a; short spare; short d;")
        result = verdict(old, header([SLOT_A], data="int a; short flags; short d;", minor=1))
        self.assertFalse(result.ok)
        self.assertIn("breaking change needs a major bump", result.summary)


class MovedFieldTest(unittest.TestCase):
    old = header([SLOT_A], data="int a; int b;")

    def test_moved_field_fails_with_a_minor_bump(self):
        result = verdict(self.old, header([SLOT_A], data="short pad; int a; int b;", minor=1))
        self.assertFalse(result.ok)
        self.assertIn("moved or changed size", result.summary)

    def test_moved_field_passes_a_major_bump_no_module_was_built_against(self):
        result = verdict(self.old, header([SLOT_A], data="short pad; int a; int b;", major=2))
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (major 1->2, no module built against 1)")

    def test_moved_field_fails_a_major_bump_a_module_was_built_against(self):
        result = verdict(self.old, header([SLOT_A], data="short pad; int a; int b;", major=2), modules=manifest())
        self.assertFalse(result.ok)
        self.assertIn("moved or changed size", result.summary)

    def test_resized_field_fails_with_a_bump(self):
        result = verdict(self.old, header([SLOT_A], data="short a; int b;", minor=1))
        self.assertFalse(result.ok)

    def test_appended_field_needs_a_minor_bump(self):
        new = "int a; int b; int c;"
        self.assertTrue(verdict(self.old, header([SLOT_A], data=new, minor=1)).ok)
        self.assertFalse(verdict(self.old, header([SLOT_A], data=new)).ok)


class VersionTest(unittest.TestCase):
    def test_no_change_passes_with_and_without_a_bump(self):
        old = header([SLOT_A])
        self.assertEqual(verdict(old, old).summary, "ok (no change)")
        self.assertEqual(verdict(old, header([SLOT_A], minor=1)).summary, "ok (no change, minor 0->1)")

    def test_version_going_down_fails(self):
        self.assertFalse(verdict(header([SLOT_A], minor=2), header([SLOT_A], minor=1)).ok)

    def test_virtual_methods_are_slots(self):
        base = "#define V_VERSION_MAJOR 1\n#define V_VERSION_MINOR %d\nclass V { public: virtual void A() = 0; %s };\n"
        old = base % (0, "")
        self.assertTrue(verdict(old, base % (1, "virtual void B() = 0;")).ok)
        self.assertFalse(verdict(old, base % (0, "virtual void B() = 0;")).ok)


def services(members: str, free: str = "", minor: int = 0, major: int = 1) -> str:
    return """#define SERVICES_VERSION_MAJOR %d
#define SERVICES_VERSION_MINOR %d
class Args { public: int count; %s };
%s
""" % (major, minor, members, free)


def judged(old: str, new: str) -> abidiff.Result:
    return verdict(old, new, name="services", modules=manifest(built=None))


class ServicesEntriesTest(unittest.TestCase):
    members = "int Get(int i); static int Sum(int a, int b); int Size() const;"
    free = "int __stdcall Roll(int range); void Fail(char* message);"

    def test_unchanged_in_any_order(self):
        old = services(self.members, self.free)
        self.assertEqual(judged(old, old).summary, "ok (no change, 5 entries)")
        reordered = services("int Size() const; static int Sum(int a, int b); int Get(int i);",
                             "void Fail(char* message); int __stdcall Roll(int range);")
        self.assertEqual(judged(old, reordered).summary, "ok (no change, 5 entries)")

    def test_an_added_member_needs_the_minor(self):
        old = services(self.members)
        new = self.members + " void Clear();"
        self.assertEqual(judged(old, services(new, minor=1)).summary, "ok (additive, minor 0->1, 4 entries)")
        result = judged(old, services(new))
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (additive change needs a minor bump, version is 1.0 -> 1.0, 4 entries)")
        self.assertIn("new entry: Args::Clear", result.details)

    def test_a_removed_member_is_breaking(self):
        old = services(self.members)
        new = "int Get(int i); int Size() const;"
        for bump in ({"minor": 1}, {}):
            result = judged(old, services(new, **bump))
            self.assertFalse(result.ok)
            self.assertIn("breaking change needs a major bump", result.summary)
            self.assertIn("entry removed: Args::Sum", result.details)
        self.assertTrue(judged(old, services(new, major=2)).ok)

    def test_a_retyped_member_is_breaking(self):
        old = services(self.members)
        for changed in ("int Get(unsigned i); static int Sum(int a, int b); int Size() const;",
                        "int Get(int i); static int Sum(int a, int b); int Size();",
                        "int Get(int i); int Sum(int a, int b); int Size() const;",
                        "int Get(int i); static int Sum(int a, int b); long Size() const;"):
            result = judged(old, services(changed, minor=1))
            self.assertFalse(result.ok, changed)
            self.assertIn("breaking change needs a major bump", result.summary)

    def test_a_free_function_is_added_removed_and_retyped(self):
        old = services(self.members, self.free)
        added = judged(old, services(self.members, self.free + " void Extra();", minor=1))
        self.assertEqual(added.summary, "ok (additive, minor 0->1, 6 entries)")
        self.assertFalse(judged(old, services(self.members, self.free + " void Extra();")).ok)
        removed = judged(old, services(self.members, "int __stdcall Roll(int range);", minor=1))
        self.assertFalse(removed.ok)
        self.assertIn("entry removed: Fail", removed.details)
        for changed in ("int __stdcall Roll(unsigned range); void Fail(char* message);",
                        "int Roll(int range); void Fail(char* message);",
                        "int __stdcall Roll(int range); void Fail(const char* message);"):
            self.assertFalse(judged(old, services(self.members, changed, minor=1)).ok, changed)

    def test_overloads_are_told_apart(self):
        old = services("void Put(int a); void Put(char* a);")
        self.assertEqual(judged(old, services("void Put(char* a); void Put(int a);")).summary, "ok (no change, 2 entries)")
        self.assertFalse(judged(old, services("void Put(int a);", minor=1)).ok)

    def test_an_added_overload_is_one_breaking_change(self):
        old = services("void Put(int a);")
        result = judged(old, services("void Put(int a); void Put(char* a);", minor=1))
        self.assertFalse(result.ok)
        self.assertIn("breaking change needs a major bump", result.summary)
        self.assertEqual(result.details, ["Args::Put: overloaded (2 signatures), one import name"])
        back = judged(services("void Put(int a); void Put(char* a);"), services("void Put(int a);", minor=1))
        self.assertFalse(back.ok)
        self.assertEqual(back.details, ["Args::Put: no longer overloaded (2 signatures -> 1)"])

    def test_other_headers_are_not_judged_by_entries(self):
        old = header([SLOT_A]) + "void Free(int a);\n"
        new = header([SLOT_A]) + "void Free(char a);\n"
        self.assertEqual(verdict(old, new).summary, "ok (no change)")


def host(functions: str, minor: int = 0, major: int = 1) -> str:
    return """#ifdef __cplusplus
extern "C" {
#endif
#define HOST_VERSION_MAJOR %d
#define HOST_VERSION_MINOR %d
struct host_thing { int a; int b; };
%s
#ifdef __cplusplus
}
#endif
""" % (major, minor, functions)


class HostEntriesTest(unittest.TestCase):
    functions = "int __cdecl host_open(const char* path); void __cdecl host_close(int handle);"

    def judged(self, new: str) -> abidiff.Result:
        return verdict(host(self.functions), new, name="host", modules=manifest(built=None))

    def test_unchanged_reports_its_entries(self):
        self.assertEqual(self.judged(host(self.functions)).summary, "ok (no change, 2 entries)")

    def test_a_changed_parameter_type_is_breaking(self):
        result = self.judged(host("int __cdecl host_open(char* path); void __cdecl host_close(int handle);", minor=1))
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (breaking change needs a major bump, version is 1.0 -> 1.1, 2 entries)")
        self.assertEqual(result.details, ["host_open: int (const char *) cdecl -> int (char *) cdecl"])

    def test_an_added_function_needs_the_minor(self):
        added = self.functions + " int __cdecl host_size(int handle);"
        self.assertEqual(self.judged(host(added, minor=1)).summary, "ok (additive, minor 0->1, 3 entries)")
        result = self.judged(host(added))
        self.assertFalse(result.ok)
        self.assertIn("new entry: host_size", result.details)

    def test_a_removed_function_is_breaking(self):
        result = self.judged(host("int __cdecl host_open(const char* path);", minor=1))
        self.assertFalse(result.ok)
        self.assertIn("entry removed: host_close", result.details)

    def test_a_record_inside_extern_c_keeps_its_layout(self):
        moved = host(self.functions, minor=1).replace("int a; int b;", "int b; int a;")
        self.assertIn("moved or changed size", self.judged(moved).summary)

    def test_the_modules_do_not_import_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "host.h").write_text(host(self.functions))
            self.assertEqual(abidiff.imports_results(Path(tmp), {"modules": []}), [])


class IncludedRecordsTest(unittest.TestCase):
    def test_a_record_of_an_included_header_is_judged_there_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for side, include in (("old", '#include "other.h"\n'), ("new", "")):
                (root / side).mkdir()
                (root / side / "t.h").write_text(include + header([SLOT_A]))
            (root / "old" / "other.h").write_text("struct Moved { int a; };\n")
            (root / "new" / "other.h").write_text("struct Kept { int a; };\n")
            verdicts = {r.name: r for r in abidiff.diff_dirs(root / "old", root / "new", True)}
        self.assertEqual(verdicts["t"].summary, "ok (no change)")
        self.assertEqual(verdicts["other"].summary, "skipped (no version macros)")


KINDS = {"Roll": [["int"], "int"], "Fail": [["linear"], "void"], "Args_Get": [["int"], "int"], "Extra": [[], "void"]}


def imports_verdict(text: str, imports: list[list[str]], kinds: dict | None = None, signed: list[str] | None = None) -> list[abidiff.Result]:
    """The import check of a services header against modules importing the given names of services, with the manifest's
    signatures for the names of signed (every name a module imports, when None) and their kinds."""
    signatures = dict(KINDS, **(kinds or {}))
    names = sorted({n for group in imports for n in group}) if signed is None else signed
    modules = {"modules": [{"name": "m%d" % i, "imports": {"services": {n: signatures[n] for n in group}}}
                           for i, group in enumerate(imports)],
               "signatures": {"services": {n: signatures[n] for n in names}}}
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "services.h").write_text(text)
        return abidiff.imports_results(Path(tmp), modules)


class ServicesImportsTest(unittest.TestCase):
    text = services("int Get(int i);", "int __stdcall Roll(int range); void Fail(char* message);")

    def test_declared_exactly_the_signatures_passes(self):
        (result,) = imports_verdict(self.text, [["Roll", "Args_Get"], ["Fail", "Roll"]])
        self.assertTrue(result.ok, result)
        self.assertEqual((result.name, result.summary), ("services (imports)", "ok (3 entries, each with its kinds; 3 imported)"))

    def test_an_entry_no_module_imports_passes_with_its_signature(self):
        (result,) = imports_verdict(self.text, [["Roll", "Fail"]], signed=["Args_Get", "Fail", "Roll"])
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (3 entries, each with its kinds; 2 imported)")

    def test_an_entry_without_a_signature_fails(self):
        (result,) = imports_verdict(self.text, [["Roll", "Fail"]])
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (the entries differ from the manifest's signatures)")
        self.assertEqual(result.details, ["declared but without a signature in the manifest: Args_Get"])

    def test_a_signature_the_header_does_not_declare_fails(self):
        (result,) = imports_verdict(self.text, [["Roll"]], signed=["Args_Get", "Extra", "Fail", "Roll"])
        self.assertFalse(result.ok)
        self.assertEqual(result.details, ["a signature in the manifest but not declared: Extra"])

    def test_an_import_the_header_does_not_declare_fails(self):
        (result,) = imports_verdict(self.text, [["Roll", "Fail", "Args_Get", "Extra"]], signed=["Args_Get", "Fail", "Roll"])
        self.assertFalse(result.ok)
        self.assertEqual(result.details, ["imported but not declared: Extra"])

    def test_one_parameter_of_another_kind_fails(self):
        (result,) = imports_verdict(self.text, [["Roll", "Fail", "Args_Get"]], {"Fail": [["int"], "void"]})
        self.assertFalse(result.ok)
        self.assertEqual(result.details, ["Fail: the header declares (linear) -> void, the manifest has (int) -> void"])

    def test_a_result_of_another_kind_fails(self):
        (result,) = imports_verdict(self.text, [["Roll", "Fail", "Args_Get"]], {"Roll": [["int"], "void"]})
        self.assertFalse(result.ok)
        self.assertEqual(result.details, ["Roll: the header declares (int) -> int, the manifest has (int) -> void"])

    def test_a_class_declared_for_handles_is_a_handle_and_other_pointers_are_linear(self):
        text = services("", "// A thing, which a module holds only as a handle.\nclass Thing;\nstruct Other;\n"
                            "double Use(Thing* t, Other* o, const char* s, float f, unsigned char c, bool b);")
        kinds = {"Use": [["handle", "linear", "linear", "f32", "int", "int"], "f64"]}
        (result,) = imports_verdict(text, [["Use"]], kinds)
        self.assertTrue(result.ok, result)
        (bad,) = imports_verdict(text, [["Use"]], {"Use": [["linear", "linear", "linear", "f32", "int", "int"], "f64"]})
        self.assertFalse(bad.ok)

    def test_no_signature_means_nothing_may_be_declared(self):
        (result,) = imports_verdict(self.text, [])
        self.assertFalse(result.ok)
        self.assertEqual(result.details, ["declared but without a signature in the manifest: Args_Get, Fail, Roll"])

    def test_only_named_entry_headers_are_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "t.h").write_text(header([SLOT_A]) + "void Free(int a);\n")
            self.assertEqual(abidiff.imports_results(Path(tmp), {"modules": []}), [])


def frozen(text: str, rows: str) -> abidiff.Result:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "interfaces").mkdir()
        (root / "interfaces/t.h").write_text(text)
        (result,) = abidiff.check_frozen(abidiff.frozen_rows("header,major,decision\n" + rows), root)
    return result


class FrozenTest(unittest.TestCase):
    row = "interfaces/t.h,1,#1042\n"

    def test_a_frozen_major_bump_fails(self):
        result = frozen(header([SLOT_A], major=2), self.row)
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAIL (frozen at major 1 by #1042, header is at major 2)")

    def test_a_bump_that_moves_the_row_passes(self):
        result = frozen(header([SLOT_A], major=2), "interfaces/t.h,2,https://example.invalid/decision\n")
        self.assertTrue(result.ok, result)
        self.assertEqual(result.summary, "ok (frozen at major 2 by https://example.invalid/decision)")

    def test_a_minor_bump_passes(self):
        self.assertTrue(frozen(header([SLOT_A, SLOT_B], minor=1), self.row).ok)

    def test_a_removed_header_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            (result,) = abidiff.check_frozen(abidiff.frozen_rows("header,major,decision\n" + self.row), Path(tmp))
        self.assertFalse(result.ok)

    def test_vector_rows_are_not_headers(self):
        rows = abidiff.frozen_rows("header,major,decision\nreference/core/commands.json,,#1091\n")
        self.assertEqual(abidiff.check_frozen(rows, Path("/nonexistent")), [])

    def test_the_stored_rows_hold(self):
        results = abidiff.check_frozen(abidiff.frozen_rows(abidiff.FROZEN.read_text()), abidiff.ROOT)
        self.assertEqual(len(results), 5)
        self.assertTrue(all(r.ok for r in results), results)


if __name__ == "__main__":
    unittest.main()
