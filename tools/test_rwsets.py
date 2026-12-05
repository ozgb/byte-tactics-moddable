"""Tests for rwsets.py, on hand-written functions compiled with clang-cl.

    uv run tools/test_rwsets.py
"""

import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import rwsets

SOURCE = """struct Game { int tick; int wind; short pad; int values[4]; };
struct Unit { int hp; Game* game; };
struct Flagged { struct { unsigned a : 1; } bits; };
extern Game* g_game;
extern int g_count;
extern int g_other;
typedef int (*Handler)(int);
extern Handler g_handlers[4];
struct Table { Handler fire; };
struct Counter { static int count; int n; int Get() const { return n; } void Bump() { n++; } };
extern Counter g_counter;
template <class T> struct Vec { T* b; T* begin() { return b; } const T* begin() const { return b; } };
struct Holder { Vec<int> v; };
template <class T> struct BlockVector { void Reserve(unsigned n); void Insert(T* p, unsigned n, const T& x); unsigned Size() const; };
void Reserve();
void Insert();
static int s_local;
int Helper(int);
void Fill(int* out);
void Look(const int* in);

// FUNCTION: 0x401000
int ReadGlobal() { return g_count; }

// FUNCTION: 0x401010
void WriteGlobal() { g_count = 1; }

// FUNCTION: 0x401020
void Compound() { g_count += 1; }

void Increment() { g_other++; }

// FUNCTION: 0x401030
void FieldThroughPointer(Unit* u) { u->hp = u->game->tick; g_game->values[2] = 3; }

void SetBit(Flagged* f) { f->bits.a = 1; }

// FUNCTION: 0x401040
int Indirect(Table* t, int x) { return g_handlers[x](x) + t->fire(x); }

// FUNCTION: 0x401050
void Calls() { int local = 0; Fill(&local); Look(&local); Fill(&g_count); Look(&g_other); Helper(g_count); }

void ConstCall() { g_counter.Get(); }

void NonConstCall() { g_counter.Bump(); }

int ConstObject(const Holder* h) { return *h->v.begin(); }

int MutableObject(Holder* h) { return *h->v.begin(); }

int ClassStatic() { return Counter::count; }

int FileStatic() { return s_local; }

void BlockVectorCalls(BlockVector<int>& v, const BlockVector<int>* c) { v.Reserve(1); v.Insert(0, 1, 2); c->Size(); }

typedef BlockVector<int> IntVector;
void TypedefCalls(IntVector* v) { v->Reserve(v->Size()); }

void FreeCalls() { Reserve(); Insert(); }

void Empty() {}

// FUNCTION: 0x401060
void Escapes() { int* p = &g_count; Handler h = Helper; *p = 1; (void)h; }

struct Plain { ~Plain(); int a; };
struct Virt { virtual ~Virt(); };
struct Sub : Virt { int b; };
struct Trivial { int a; };
typedef Plain PlainT;
Plain MakePlain();
void UsePlain(const Plain&);

void DeleteClass(Plain* p, PlainT* q) { delete p; delete q; }

void DeleteVirtual(Virt* v) { delete v; }

void DeleteInherited(Sub* s) { delete s; }

void DeleteArray(Plain* p) { delete[] p; }

void Temporary() { UsePlain(MakePlain()); }

void LocalAtScopeExit() { Plain x; Plain many[2]; Plain* ref = &x; Plain& alias = x; (void)ref; (void)alias; }

void TrivialType(Trivial* t) { Trivial local; delete t; (void)local; }
"""


def rows_of(source):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    path = root / "src/a.cpp"
    path.parent.mkdir()
    path.write_text(source)
    try:
        rows = rwsets.analyse_source(path, root)
    finally:
        tmp.cleanup()
    result = {}
    for address, function, file, kind, target in rows:
        result.setdefault(function, set())
        if kind != "function":
            result[function].add((kind, target))
    return rows, result


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class DuplicateMarkerTest(unittest.TestCase):
    def duplicates(self, source):
        rows, _ = rows_of(source)
        return rwsets.duplicate_markers(rows)

    def test_one_address_on_two_functions_is_reported(self):
        source = "// FUNCTION: 0x401000\nvoid A() {}\n\n// FUNCTION: 0x401000\nvoid B() {}\n"
        self.assertEqual(self.duplicates(source), {"0x401000": [("A", "src/a.cpp"), ("B", "src/a.cpp")]})

    def test_distinct_addresses_and_unmarked_functions_pass(self):
        source = "// FUNCTION: 0x401000\nvoid A() {}\n\n// FUNCTION: 0x401010\nvoid B() {}\n\nvoid C() {}\nvoid D() {}\n"
        self.assertEqual(self.duplicates(source), {})

    def test_overloads_with_distinct_addresses_pass(self):
        source = "// FUNCTION: 0x401000\nvoid A(int) {}\n\n// FUNCTION: 0x401010\nvoid A(char) {}\n"
        self.assertEqual(self.duplicates(source), {})


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class RwsetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.by_function = rows_of(SOURCE)

    def test_read(self):
        self.assertEqual(self.by_function["ReadGlobal"], {("global_read", "g_count")})

    def test_write(self):
        self.assertEqual(self.by_function["WriteGlobal"], {("global_write", "g_count")})

    def test_compound_assignment_reads_and_writes(self):
        self.assertEqual(self.by_function["Compound"], {("global_read", "g_count"), ("global_write", "g_count")})
        self.assertEqual(self.by_function["Increment"], {("global_read", "g_other"), ("global_write", "g_other")})

    def test_field_through_pointer(self):
        self.assertEqual(self.by_function["FieldThroughPointer"], {
            ("field_write", "Unit::hp"), ("field_read", "Unit::game"), ("field_read", "Game::tick"),
            ("global_read", "g_game"), ("field_write", "Game::values")})

    def test_a_bit_of_an_unnamed_struct_is_also_an_access_of_the_member_that_holds_it(self):
        self.assertEqual(self.by_function["SetBit"], {("field_write", "<anon>::a"), ("member_write", "Flagged::bits"),
                                                      ("mask_member", "Flagged::bits 0x1")})

    def test_a_lambda_capture_is_not_a_field(self):
        source = ("struct Unit { int hp; };\ntemplate <class F> void Each(F f) { f(0); }\n"
                  "int Sum(Unit* u) { int total = 0; Each([&](int i) { total += u[i].hp; }); return total; }\n")
        _, by_function = rows_of(source)
        self.assertEqual(by_function["Sum"], {("field_read", "Unit::hp"), ("call", "Each")})

    def test_indirect_call(self):
        self.assertEqual(self.by_function["Indirect"], {
            ("indirect_call", "indirect via int (*)(int) [g_handlers]"),
            ("indirect_call", "indirect via int (*)(int) [Table::fire]"),
            ("global_read", "g_handlers"), ("field_read", "Table::fire")})

    def test_call_arguments(self):
        self.assertEqual(self.by_function["Calls"], {
            ("call", "Fill"), ("call", "Look"), ("call", "Helper"),
            ("global_maybe_written", "g_count"), ("global_read", "g_other"), ("global_read", "g_count")})

    def test_const_method_on_a_global_reads_it(self):
        self.assertEqual(self.by_function["ConstCall"], {("call", "Counter::Get"), ("global_read", "g_counter")})
        self.assertEqual(self.by_function["NonConstCall"], {
            ("call", "Counter::Bump"), ("global_maybe_written", "g_counter")})

    def test_method_call_on_a_const_object_reads_it(self):
        self.assertIn(("field_read", "Holder::v"), self.by_function["ConstObject"])
        self.assertNotIn(("field_maybe_written", "Holder::v"), self.by_function["ConstObject"])
        self.assertIn(("field_maybe_written", "Holder::v"), self.by_function["MutableObject"])

    def test_block_vector_member_calls_are_qualified(self):
        self.assertEqual(self.by_function["BlockVectorCalls"], {
            ("call", "BlockVector::Reserve"), ("call", "BlockVector::Insert"), ("call", "BlockVector::Size")})
        self.assertEqual(self.by_function["TypedefCalls"], {
            ("call", "BlockVector::Reserve"), ("call", "BlockVector::Size")})
        self.assertEqual(self.by_function["FreeCalls"], {("call", "Reserve"), ("call", "Insert")})

    def test_class_static_is_a_global_of_the_class(self):
        self.assertEqual(self.by_function["ClassStatic"], {("global_read", "Counter::count")})

    def test_file_static_carries_the_repo_path(self):
        self.assertEqual(self.by_function["FileStatic"], {("global_read", "s_local@src/a.cpp")})

    def test_escapes_and_function_references(self):
        self.assertEqual(self.by_function["Escapes"], {
            ("global_escape", "g_count"), ("fn_ref", "Helper"), ("deref_write", "*int")})

    def test_delete_calls_the_destructor_and_operator_delete(self):
        self.assertEqual(self.by_function["DeleteClass"], {
            ("call", "operator delete"), ("call", "Plain::~Plain")})

    def test_delete_of_a_virtual_destructor_is_also_an_indirect_call(self):
        self.assertEqual(self.by_function["DeleteVirtual"], {
            ("call", "operator delete"), ("call", "Virt::~Virt"), ("indirect_call", "virtual Virt::~Virt")})
        self.assertEqual(self.by_function["DeleteInherited"], {
            ("call", "operator delete"), ("call", "Sub::~Sub"), ("indirect_call", "virtual Sub::~Sub")})

    def test_delete_array_is_a_direct_destructor_call(self):
        self.assertEqual(self.by_function["DeleteArray"], {
            ("call", "operator delete"), ("call", "Plain::~Plain")})

    def test_temporary_calls_the_destructor(self):
        self.assertEqual(self.by_function["Temporary"], {("call", "MakePlain"), ("call", "UsePlain"),
                                                         ("call", "Plain::~Plain")})

    def test_local_calls_the_destructor_at_scope_exit(self):
        self.assertEqual(self.by_function["LocalAtScopeExit"], {("call", "Plain::~Plain")})

    def test_trivial_destructor_has_no_row(self):
        self.assertEqual(self.by_function["TrivialType"], {("call", "operator delete")})

    def test_every_function_has_a_definition_row(self):
        defined = {row[1] for row in self.rows if row[3] == "function" and row[4] == ""}
        self.assertEqual(defined, set(self.by_function))
        self.assertEqual(self.by_function["Empty"], set())

    def test_rows_carry_the_marker_address_and_are_sorted(self):
        addresses = {row[1]: row[0] for row in self.rows}
        self.assertEqual(addresses["ReadGlobal"], "0x401000")
        self.assertEqual(addresses["Increment"], "")
        self.assertEqual(self.rows, sorted(self.rows, key=lambda r: (r[0] == "", int(r[0] or "0", 16), *r[1:])))


MASKS = """struct Pair { unsigned short lo : 4; unsigned short hi : 4; };
struct Split { union { unsigned short raw; struct { unsigned short b0 : 1; unsigned short b1 : 3; }; }; };
struct Mixed { unsigned short word; struct { unsigned short a : 1; unsigned short : 2; unsigned short b : 2; } bits;
               Pair pair; Split split; struct { unsigned char c : 4; unsigned short d : 1; } sizes; };
extern Mixed* g_mixed;
extern unsigned short g_word;

void ClearBit() { g_mixed->word &= 0xfff7; }
void SetAndToggle() { g_mixed->word |= 0x3; g_mixed->word ^= (1 << 4); }
void CastConstant() { g_word &= (unsigned char)~1; }
void BoundedThenAssigned() { g_mixed->word |= 1; g_mixed->word = 2; }
void VariableMask(int k) { g_mixed->word |= k; }
void Incremented() { g_mixed->word++; }
void SetBitField() { g_mixed->bits.b = 1; }
void SetNamedBitField() { g_mixed->pair.hi = 2; }
void SetBitThroughUnnamedMembers() { g_mixed->split.b1 = 1; }
void SetBitAfterAnotherSize() { g_mixed->sizes.d = 1; }
"""


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class MaskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.by_function = rows_of(MASKS)

    def masks(self, function):
        return {(kind, target) for kind, target in self.by_function[function] if kind.startswith("mask_")}

    def test_a_bitwise_assignment_with_a_constant_can_change_only_its_bits(self):
        self.assertEqual(self.masks("ClearBit"), {("mask_field", "Mixed::word 0x8")})
        self.assertEqual(self.masks("SetAndToggle"), {("mask_field", "Mixed::word 0x13")})

    def test_a_cast_constant_is_cut_to_the_type_it_is_cast_to(self):
        self.assertEqual(self.masks("CastConstant"), {("mask_global", "g_word 0xff01")})

    def test_a_write_that_cannot_be_bounded_leaves_no_mask(self):
        for function in ("BoundedThenAssigned", "VariableMask", "Incremented"):
            self.assertIn(("field_write", "Mixed::word"), self.by_function[function], function)
            self.assertEqual(self.masks(function), set(), function)

    def test_a_bit_field_write_is_a_mask_of_the_member_that_holds_it(self):
        self.assertEqual(self.masks("SetBitField"), {("mask_member", "Mixed::bits 0x18")})

    def test_a_bit_field_of_a_named_record_is_an_access_of_the_member_that_holds_it(self):
        self.assertIn(("member_write", "Mixed::pair"), self.by_function["SetNamedBitField"])
        self.assertEqual(self.masks("SetNamedBitField"), {("mask_member", "Mixed::pair 0xf0")})

    def test_unnamed_members_are_skipped_to_the_named_one(self):
        self.assertIn(("member_write", "Mixed::split"), self.by_function["SetBitThroughUnnamedMembers"])
        self.assertEqual(self.masks("SetBitThroughUnnamedMembers"), {("mask_member", "Mixed::split 0xe")})

    def test_a_bit_field_after_a_unit_of_another_size_has_no_known_offset(self):
        self.assertIn(("member_write", "Mixed::sizes"), self.by_function["SetBitAfterAnotherSize"])
        self.assertEqual(self.masks("SetBitAfterAnotherSize"), set())


class ConstantTest(unittest.TestCase):
    @staticmethod
    def literal(value):
        return {"kind": "IntegerLiteral", "value": str(value), "type": {"qualType": "int"}}

    def test_operators_on_literals_are_evaluated(self):
        node = {"kind": "BinaryOperator", "opcode": "|", "inner": [
            {"kind": "UnaryOperator", "opcode": "~", "inner": [self.literal(2)]},
            {"kind": "ParenExpr", "inner": [self.literal(1)]}]}
        self.assertEqual(rwsets.constant_value(node), ~2 | 1)

    def test_a_name_is_no_constant(self):
        self.assertIsNone(rwsets.constant_value({"kind": "DeclRefExpr", "referencedDecl": {"name": "k"}}))

    def test_an_and_assignment_changes_the_bits_its_constant_clears(self):
        node = {"kind": "CompoundAssignOperator", "opcode": "&=",
                "inner": [{"kind": "MemberExpr", "type": {"qualType": "unsigned short"}}, self.literal(0xfffe)]}
        self.assertEqual(rwsets.assigned_bits(node), 0x1)
        self.assertIsNone(rwsets.assigned_bits(dict(node, opcode="+=")))



SIM_COMMON = """struct Counter { int n; int Get() const { return n; } void Bump() { n++; } };
typedef int (*Handler)(int);
void Fill(int* out);
void FillU(unsigned* out);
void Look(const int* in);
void Put(char* out);
void Peek(const char* in);
int Fmt(char* out, const char* fmt, ...);
"""

PLAIN_DECLS = """extern int g_count;
extern int g_arr[4];
extern Counter g_counter;
extern unsigned g_viewed[4];
extern unsigned g_scalar;
extern int g_inner;
extern Handler g_handlers[4];
static int g_st;
extern char g_sep[];
extern char g_buf[];
"""

SIM_DECLS = """struct SimGlobals {
    int g_count;
    int g_arr[4];
    Counter g_counter;
    int g_viewed[4];
    int g_scalar;
    char g_container[16];
    Handler g_handlers[4];
    int g_st_a;
    char g_buf[8];
};
extern char g_sep[];
SimGlobals& Sim();
static SimGlobals* g_simGlobals;
SimGlobals& Sim() { return *g_simGlobals; }
#define g_count (Sim().g_count)
#define g_arr (Sim().g_arr)
#define g_counter (Sim().g_counter)
#define g_handlers (Sim().g_handlers)
#define g_st (Sim().g_st_a)
#define g_buf (Sim().g_buf)
typedef unsigned SimView_g_viewed[4];
#define g_viewed (*reinterpret_cast<SimView_g_viewed*>(&Sim().g_viewed))
#define g_scalar (*reinterpret_cast<unsigned*>(&Sim().g_scalar))
#define g_inner (*reinterpret_cast<int*>(reinterpret_cast<char*>(&Sim().g_container) + 8))
"""

SIM_BODIES = """
int Read() { return g_count; }
void Write() { g_count = 1; }
void Compound() { g_count += 2; g_scalar += 2; g_inner++; }
void ArrayWrite(int i) { g_arr[i] = 3; g_viewed[i] = 4; }
int ArrayRead(int i) { return g_arr[i] + g_viewed[i]; }
void Escape() { int* p = &g_count; unsigned* q = &g_scalar; int* r = &g_inner; *p = 1; *q = 2; *r = 3; }
void Args() { Fill(&g_count); Fill(g_arr); Look(&g_count); FillU(&g_scalar); FillU(g_viewed); Fill(&g_inner); }
void Views() { g_scalar = 5; g_viewed[1] = g_scalar; }
void Interior() { g_inner = 7; Look(&g_inner); }
int Method() { g_counter.Bump(); return g_counter.Get() + g_counter.n; }
int Indirect(int x) { return g_handlers[x](x); }
void PickWrite(int f) { Put(f ? g_sep : g_buf); }
void PickPeek(int f) { Peek(f ? g_sep : g_buf); }
void PickFormat(char* o, int f) { Fmt(o, "%s", f ? g_sep : g_buf); }
int Static() { g_st = 1; return g_st; }
const char* Pick(int f) { return f ? g_sep : g_buf; }
void Mixed() { Counter local; local.Bump(); Sim(); }
"""

SIM_MAP_TEXT = (
    "field,name,container,offset\n"
    "g_st_a,g_st@src/a.cpp,,\n"
    "g_inner,g_inner,g_container,0x8\n"
)


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class SimGlobalsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sim_globals.csv"
            path.write_text(SIM_MAP_TEXT)
            cls.patch = mock.patch.object(rwsets, "SIM", rwsets.load_sim_map(path))
        cls.patch.start()
        _, cls.plain = rows_of(SIM_COMMON + PLAIN_DECLS + SIM_BODIES.replace("Sim();", ""))
        _, cls.sim = rows_of(SIM_COMMON + SIM_DECLS + SIM_BODIES)

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    def same(self, name):
        self.assertEqual(self.sim[name], self.plain[name])
        return self.sim[name]

    def test_read(self):
        self.assertEqual(self.same("Read"), {("global_read", "g_count")})

    def test_write(self):
        self.assertEqual(self.same("Write"), {("global_write", "g_count")})

    def test_compound_assignment(self):
        self.assertIn(("global_write", "g_count"), self.same("Compound"))

    def test_array_element(self):
        self.same("ArrayWrite")
        self.same("ArrayRead")

    def test_escape(self):
        self.assertIn(("global_escape", "g_count"), self.same("Escape"))

    def test_non_const_pointer_argument(self):
        rows = self.same("Args")
        self.assertIn(("global_maybe_written", "g_count"), rows)

    def test_per_file_view(self):
        rows = self.same("Views")
        self.assertIn(("global_write", "g_scalar"), rows)
        self.assertIn(("global_read", "g_scalar"), rows)

    def test_interior_offset(self):
        rows = self.same("Interior")
        self.assertEqual(rows, {("global_write", "g_inner"), ("global_read", "g_inner"), ("call", "Look")})

    def test_methods_and_indirect_calls(self):
        self.same("Method")
        self.assertIn(("indirect_call", "indirect via int (*)(int) [g_handlers]"), self.same("Indirect"))

    def test_static_is_named_by_its_row(self):
        self.assertEqual(self.same("Static"), {("global_write", "g_st@src/a.cpp"),
                                               ("global_read", "g_st@src/a.cpp")})

    def test_arrays_chosen_by_a_conditional_stay_reads(self):
        self.assertEqual(self.same("Pick"), {("global_read", "g_sep"), ("global_read", "g_buf")})

    def test_arrays_chosen_by_a_conditional_take_the_mode_of_the_context(self):
        self.assertEqual(self.sim["PickWrite"], {("global_maybe_written", "g_sep"), ("global_maybe_written", "g_buf"),
                                                 ("call", "Put")})
        self.assertEqual(self.sim["PickPeek"], {("global_read", "g_sep"), ("global_read", "g_buf"), ("call", "Peek")})
        self.assertEqual(self.sim["PickFormat"], {("global_read", "g_sep"), ("global_read", "g_buf"), ("call", "Fmt")})

    def test_sim_calls_and_the_pointer_add_no_rows(self):
        rows = self.sim["Mixed"]
        self.assertEqual(rows, self.plain["Mixed"])
        self.assertFalse([r for r in rows if "Sim" in r[1] or "g_simGlobals" in r[1]])
        self.assertFalse([r for fn in self.sim.values() for r in fn if "g_simGlobals" in r[1]])


class FixedParametersTest(unittest.TestCase):
    def test_variadic_types_count_the_declared_parameters(self):
        self.assertEqual(rwsets.fixed_parameters("int (char *, const char *, ...)"), 2)
        self.assertEqual(rwsets.fixed_parameters("int (void (*)(int, int), ...) __attribute__((cdecl))"), 1)
        self.assertEqual(rwsets.fixed_parameters("int (...)"), 0)

    def test_other_types_have_no_count(self):
        self.assertIsNone(rwsets.fixed_parameters("int (char *, int)"))
        self.assertIsNone(rwsets.fixed_parameters("int"))


class ProjectFileTest(unittest.TestCase):
    def test_the_interface_headers_with_called_classes_are_project_files(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for name in ("interfaces/map.h", "interfaces/services.h", "interfaces/ref.h", "src/a.cpp", "other/b.h"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("")
        unit = rwsets.Analyzer(root)
        relative = {name: unit.relative(str(root / name)) for name in
                    ("interfaces/map.h", "interfaces/services.h", "interfaces/ref.h", "src/a.cpp", "other/b.h")}
        self.assertEqual(relative["interfaces/map.h"], "interfaces/map.h")
        self.assertEqual(relative["interfaces/services.h"], "interfaces/services.h")
        self.assertEqual(relative["src/a.cpp"], "src/a.cpp")
        self.assertIsNone(relative["interfaces/ref.h"])
        self.assertIsNone(relative["other/b.h"])


class ConfigureTest(unittest.TestCase):
    """configure() on a CMake project of its own, with no compiler."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)\n"
            "project(configured NONE)\n"
            'option(BT_COMPILE_ONLY "" OFF)\n'
            'message(STATUS "${CMAKE_EXPORT_COMPILE_COMMANDS} ${CMAKE_TOOLCHAIN_FILE}")\n')
        (self.root / "cmake").mkdir()
        (self.root / "cmake" / "clang-cl-i686.cmake").write_text("")
        patch = mock.patch.object(rwsets, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("BT_NO_ORIG", "BT_NO_GHIDRA", "BT_NO_ZLIB"):
            os.environ.pop(name, None)
        messages = mock.patch("sys.stderr", new_callable=io.StringIO)
        self.stderr = messages.start()
        self.addCleanup(messages.stop)

    def original(self):
        (self.root / "orig").mkdir()
        (self.root / "orig" / "TotalA.exe").write_bytes(b"MZ")

    def configured(self, name, compile_only):
        build = self.root / name
        subprocess.run(["cmake", "-S", str(self.root), "-B", str(build), "-G", "Ninja",
                        "-DBT_COMPILE_ONLY=" + compile_only], check=True, stdout=subprocess.DEVNULL)
        return build

    def cache(self, build):
        entries = {}
        for line in (build / "CMakeCache.txt").read_text().splitlines():
            found = re.match(r"([A-Za-z_][\w-]*):(\w+)=(.*)$", line)
            if found and found[2] != "INTERNAL":
                entries[found[1]] = found[3]
        return entries

    def test_a_configured_directory_only_gains_the_database_option(self):
        for value in ("OFF", "ON"):
            build = self.configured("build-" + value, value)
            before = self.cache(build)
            rwsets.configure(build)
            after = self.cache(build)
            self.assertEqual(after["BT_COMPILE_ONLY"], value)
            self.assertEqual(after.pop("CMAKE_EXPORT_COMPILE_COMMANDS"), "ON")
            before.pop("CMAKE_EXPORT_COMPILE_COMMANDS", None)
            self.assertEqual(after, before)

    def test_a_relative_directory_is_the_one_under_the_root(self):
        build = self.configured("relative", "OFF")
        rwsets.configure(Path("relative"))
        self.assertEqual(self.cache(build)["BT_COMPILE_ONLY"], "OFF")

    def configure_recording(self, build):
        with mock.patch.object(rwsets.subprocess, "run", wraps=subprocess.run) as run:
            rwsets.configure(build)
        return run.call_args.args[0], run.call_args.kwargs["env"]

    def test_a_new_directory_without_the_original_is_compile_only(self):
        build = self.root / "new"
        _, env = self.configure_recording(build)
        cache = self.cache(build)
        self.assertEqual(cache["BT_COMPILE_ONLY"], "ON")
        self.assertEqual(cache["CMAKE_EXPORT_COMPILE_COMMANDS"], "ON")
        self.assertEqual([env[n] for n in ("BT_NO_ORIG", "BT_NO_GHIDRA", "BT_NO_ZLIB")], ["1", "1", "1"])
        self.assertEqual(self.stderr.getvalue(), "")

    def test_a_link_to_a_missing_original_is_no_original(self):
        (self.root / "orig").mkdir()
        (self.root / "orig" / "TotalA.exe").symlink_to(self.root / "nowhere")
        build = self.root / "new"
        rwsets.configure(build)
        self.assertEqual(self.cache(build)["BT_COMPILE_ONLY"], "ON")

    def test_a_new_directory_beside_the_original_is_a_game_build(self):
        self.original()
        build = self.root / "new"
        command, env = self.configure_recording(build)
        cache = self.cache(build)
        self.assertEqual(cache["BT_COMPILE_ONLY"], "OFF")
        self.assertEqual(cache["CMAKE_EXPORT_COMPILE_COMMANDS"], "ON")
        self.assertIn("CMAKE_TOOLCHAIN_FILE", cache)
        self.assertIn("build.ninja", [p.name for p in build.iterdir()])
        self.assertIsNone(env)
        self.assertFalse([a for a in command if "BT_" in a])
        self.assertEqual(self.stderr.getvalue(), "")

    def test_a_compile_only_directory_beside_the_original_is_reported_and_kept(self):
        self.original()
        build = self.configured("stale", "ON")
        rwsets.configure(build)
        self.assertEqual(self.cache(build)["BT_COMPILE_ONLY"], "ON")
        self.assertIn("compile-only", self.stderr.getvalue())
        self.assertIn("-DBT_COMPILE_ONLY=OFF", self.stderr.getvalue())

    def test_a_compile_only_directory_with_a_database_is_reported_once(self):
        self.original()
        build = self.configured("stale", "1")
        (build / "compile_commands.json").write_text("[]")
        before = (build / "CMakeCache.txt").read_text()
        with mock.patch.object(rwsets.subprocess, "run") as run:
            rwsets.compile_commands(build, [])
            rwsets.compile_commands(build, [])
        run.assert_not_called()
        self.assertEqual((build / "CMakeCache.txt").read_text(), before)
        self.assertEqual(self.stderr.getvalue().count("compile-only"), 1)

    def test_a_game_directory_is_not_reported(self):
        self.original()
        build = self.configured("game", "OFF")
        rwsets.configure(build)
        rwsets.database(build)
        self.assertEqual(self.stderr.getvalue(), "")


class SimMapTest(unittest.TestCase):
    TEXT = (
        "field,name,container,offset\n"
        "g_dup,g_dup,,\n"
        "g_dup,g_dup@src/a.cpp,,\n"
        "g_bare,g_bare,,\n"
        "g_bare,g_bare,,\n"
        "g_only,g_only@src/b.cpp,,\n"
        "g_in,g_in,g_dup,0x8\n"
    )

    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sim_globals.csv"
            path.write_text(text)
            return rwsets.load_sim_map(path)

    def test_static_row_is_used_only_in_its_own_file(self):
        sim = self.load(self.TEXT)
        sim.current_file = "src/a.cpp"
        self.assertEqual(sim.name("g_dup"), "g_dup@src/a.cpp")
        sim.current_file = "src/other.cpp"
        self.assertEqual(sim.name("g_dup"), "g_dup")

    def test_file_column_names_the_file_of_a_bare_static_row(self):
        sim = self.load("field,name,container,offset,file\ng_t,T::g_t,,,\ng_t,g_t,,,src/m.cpp\n")
        sim.current_file = "src/m.cpp"
        self.assertEqual(sim.name("g_t"), "g_t")
        sim.current_file = "src/u.cpp"
        self.assertEqual(sim.name("g_t"), "T::g_t")

    def test_lone_static_and_unlisted_fields(self):
        sim = self.load(self.TEXT)
        sim.current_file = "src/a.cpp"
        self.assertEqual(sim.name("g_only"), "g_only@src/b.cpp")
        self.assertEqual(sim.name("g_unlisted"), "g_unlisted")

    def test_every_name_maps_to_its_field_and_interiors_hang_on_the_field(self):
        sim = self.load(self.TEXT)
        self.assertEqual(sim.names["g_dup@src/a.cpp"], "g_dup")
        self.assertEqual(sim.names["g_dup"], "g_dup")
        self.assertEqual(sim.interiors[("g_dup", 8)], "g_in")


if __name__ == "__main__":
    unittest.main()
