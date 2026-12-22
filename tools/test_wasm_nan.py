"""Tests for the canonical-NaN pass of wasm_nan.py.

    uv run tools/test_wasm_nan.py

Runs under the pinned wasmtime package, which it fetches with uv, and the pinned wasm-tools of build/tools/bin. The
engine's own NaN canonicalisation is off in that package, so a NaN comes out as the hardware made it unless the module
wraps it.
"""

import json
import os
import struct
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import wasm_fuel
import wasm_nan as wn

GUARD = "TEST_WASM_NAN_UNDER_WASMTIME"
ROOT = os.path.dirname(HERE)
REPO_WASM_TOOLS = os.path.join(ROOT, "build", "tools", "bin", "wasm-tools")
CANONICAL32 = 0x7FC00000
CANONICAL64 = 0x7FF8000000000000
BINARY = ("add", "sub", "mul", "div", "min", "max")
UNARY = ("sqrt", "ceil", "floor", "trunc", "nearest")


def module_text():
    lines = ['(module', '  (memory (export "mem") 1)']
    for t, it in (("f32", "i32"), ("f64", "i64")):
        for op in BINARY:
            lines.append(f'  (func (export "{op}{t}") (param {it} {it}) (result {it})'
                         f' ({it}.reinterpret_{t} ({t}.{op} ({t}.reinterpret_{it} (local.get 0)) ({t}.reinterpret_{it} (local.get 1)))))')
        for op in UNARY:
            lines.append(f'  (func (export "{op}{t}") (param {it}) (result {it})'
                         f' ({it}.reinterpret_{t} ({t}.{op} ({t}.reinterpret_{it} (local.get 0)))))')
    lines.append('  (func (export "demote") (param i64) (result i32) (i32.reinterpret_f32 (f32.demote_f64 (f64.reinterpret_i64 (local.get 0)))))')
    lines.append('  (func (export "promote") (param i32) (result i64) (i64.reinterpret_f64 (f64.promote_f32 (f32.reinterpret_i32 (local.get 0)))))')
    lines.append('  (func (export "loop") (param $n i32) (param $x f32) (result f32) (local $i i32)'
                 ' loop $l local.get $x f32.const 0.5 f32.mul local.set $x local.get $i i32.const 1 i32.add local.tee $i'
                 ' local.get $n i32.lt_s br_if $l end local.get $x)')
    lines.append('  (func (export "bits") (param i32) (result i32)'
                 ' (i32.reinterpret_f32 (f32.copysign (f32.abs (f32.neg (f32.reinterpret_i32 (local.get 0)))) (f32.const -1))))')
    lines.append(')')
    return "\n".join(lines)


FREE = """
(module
  (func (export "f") (param i32) (result i32)
    (i32.reinterpret_f32 (f32.neg (f32.convert_i32_s (local.get 0)))))
  (func (export "c") (result i32) (i32.reinterpret_f32 (f32.const nan:0x1))))
"""

VECTOR = """
(module
  (func (export "v") (result i32)
    (i32.reinterpret_f32 (f32x4.extract_lane 0 (f32x4.add (v128.const f32x4 1 2 3 4) (v128.const f32x4 5 6 7 8))))))
"""

INTEGER_VECTOR = """
(module
  (func (export "v") (result i32)
    (i32x4.extract_lane 0 (i32x4.add (v128.const i32x4 1 2 3 4) (v128.const i32x4 5 6 7 8)))))
"""

RELAXED = {
    "i8x16.relaxed_swizzle": 2, "i32x4.relaxed_trunc_f32x4_s": 1, "i32x4.relaxed_trunc_f32x4_u": 1,
    "i32x4.relaxed_trunc_f64x2_s_zero": 1, "i32x4.relaxed_trunc_f64x2_u_zero": 1, "i8x16.relaxed_laneselect": 3,
    "i16x8.relaxed_laneselect": 3, "i32x4.relaxed_laneselect": 3, "i64x2.relaxed_laneselect": 3, "i16x8.relaxed_q15mulr_s": 2,
    "i16x8.relaxed_dot_i8x16_i7x16_s": 2, "i32x4.relaxed_dot_i8x16_i7x16_add_s": 3,
}
RELAXED_FLOAT = ("f32x4.relaxed_madd", "f32x4.relaxed_nmadd", "f64x2.relaxed_madd", "f64x2.relaxed_nmadd",
                 "f32x4.relaxed_min", "f32x4.relaxed_max", "f64x2.relaxed_min", "f64x2.relaxed_max")


def relaxed_module(op, operands):
    args = " ".join("(v128.const i32x4 1 2 3 4)" for _ in range(operands))
    return f'(module (func (export "v") (result i32) (i32x4.extract_lane 0 ({op} {args}))))'


NAMED = """
(module
  (func $f (export "f") (param $a f32) (param $b f32) (result f32) (local $x i32) (local f64 i32)
    local.get $a
    local.get $b
    f32.div))
"""


def wrapped_by_hand(between="", constant="nan", select="select", second="2"):
    return f"""
(module
  (func (export "f") (param f32 f32) (result f32) (local f32 f32)
    local.get 0
    local.get 1
    f32.add
    local.tee 2
    f32.const {constant}
    local.get {second}
    {between}
    local.get {second}
    f32.eq
    {select}))
"""


def wasm_tools():
    return wn.find_wasm_tools(REPO_WASM_TOOLS if os.path.exists(REPO_WASM_TOOLS) else None)


def assemble(text):
    return wn.tool(wasm_tools(), ["parse", "-"], text.encode())


def f32(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def f64(value):
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def signed(bits, width):
    return bits - (1 << width) if bits >> (width - 1) else bits


class Wrap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import wasmtime
        cls.wasmtime = wasmtime
        cls.original = assemble(module_text())
        cls.wrapped = wn.wrap(cls.original, wasm_tools())

    def exports(self, wasm):
        wt = self.wasmtime
        store = wt.Store()
        instance = wt.Instance(store, wt.Module(store.engine, wasm), [])
        return store, instance.exports(store)

    def call(self, name, *args, wasm=None):
        store, exports = self.exports(self.wrapped if wasm is None else wasm)
        return exports[name](store, *args)

    def test_every_nan_is_canonical(self):
        nan32 = [signed(0x7FA00001, 32), signed(0xFFC00123, 32)]
        nan64 = [signed(0x7FF4000000000001, 64), signed(0xFFF8000000000001, 64)]
        for nan in nan32:
            for op in BINARY:
                self.assertEqual(self.call(op + "f32", nan, f32(1.0)) & 0xFFFFFFFF, CANONICAL32, op)
                self.assertEqual(self.call(op + "f32", f32(1.0), nan) & 0xFFFFFFFF, CANONICAL32, op)
            for op in UNARY:
                self.assertEqual(self.call(op + "f32", nan) & 0xFFFFFFFF, CANONICAL32, op)
            self.assertEqual(self.call("promote", nan) & (1 << 64) - 1, CANONICAL64)
        for nan in nan64:
            for op in BINARY:
                self.assertEqual(self.call(op + "f64", nan, f64(1.0)) & (1 << 64) - 1, CANONICAL64, op)
            for op in UNARY:
                self.assertEqual(self.call(op + "f64", nan) & (1 << 64) - 1, CANONICAL64, op)
            self.assertEqual(self.call("demote", nan) & 0xFFFFFFFF, CANONICAL32)
        self.assertEqual(self.call("divf32", 0, 0) & 0xFFFFFFFF, CANONICAL32)
        self.assertEqual(self.call("sqrtf32", f32(-1.0)) & 0xFFFFFFFF, CANONICAL32)
        self.assertEqual(self.call("divf64", 0, 0) & (1 << 64) - 1, CANONICAL64)

    def test_other_results_are_unchanged(self):
        for value in (1.5, 2.25, -2.75, 1e30):
            for op in BINARY:
                self.assertEqual(self.call(op + "f32", f32(value), f32(3.0)), self.call(op + "f32", f32(value), f32(3.0), wasm=self.original))
                self.assertEqual(self.call(op + "f64", f64(value), f64(3.0)), self.call(op + "f64", f64(value), f64(3.0), wasm=self.original))
            for op in UNARY:
                if op == "sqrt" and value < 0:
                    continue
                self.assertEqual(self.call(op + "f32", f32(value)), self.call(op + "f32", f32(value), wasm=self.original))
                self.assertEqual(self.call(op + "f64", f64(value)), self.call(op + "f64", f64(value), wasm=self.original))
        self.assertEqual(self.call("loop", 3, 8.0), 1.0)

    def test_bitwise_operations_keep_the_payload(self):
        self.assertEqual(self.call("bits", signed(0x7FA00001, 32)) & 0xFFFFFFFF, 0xFFA00001)

    def test_the_wrapped_module_keeps_the_rule(self):
        self.assertEqual(wn.check(self.original, wasm_tools())[:1], ["function 0: f32.add is not wrapped"])
        self.assertEqual(len(wn.check(self.original, wasm_tools())), 2 * (len(BINARY) + len(UNARY)) + 3)
        self.assertEqual(wn.check(self.wrapped, wasm_tools()), [])

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(wn.wrap(self.wrapped, wasm_tools()), self.wrapped)

    def test_a_module_with_nothing_to_wrap_comes_back_byte_for_byte(self):
        free = assemble(FREE)
        self.assertEqual(wn.wrap(free, wasm_tools()), free)
        self.assertEqual(wn.check(free, wasm_tools()), [])
        self.assertEqual(self.call("c", wasm=free) & 0xFFFFFFFF, 0x7F800001)

    def test_the_fuel_pass_commutes_and_burns_the_same(self):
        tools = wasm_tools()
        one = wasm_fuel.instrument(wn.wrap(self.original, tools), tools)
        other = wn.wrap(wasm_fuel.instrument(self.original, tools), tools)
        self.assertEqual(one, other)
        for wasm in (wasm_fuel.instrument(self.original, tools), one):
            store, exports = self.exports(wasm)
            exports["__fuel_set"](store, 1000)
            exports["loop"](store, 5, 1.0)
            self.assertEqual(1000 - exports["__fuel_get"](store), 6)

    def test_no_index_moves_and_locals_come_last(self):
        tools = wasm_tools()
        named = wn.wrap(assemble(NAMED), tools)
        text = wn.tool(tools, ["print", "-"], named).decode()
        self.assertIn("(local $x i32) (local f64 i32 f32)", text)
        self.assertIn("local.tee 5", text)
        self.assertEqual(wn.check(named, tools), [])

    def test_a_vector_float_operation_is_refused(self):
        vector = assemble(VECTOR)
        with self.assertRaises(wn.NanError):
            wn.wrap(vector, wasm_tools())
        self.assertEqual(wn.check(vector, wasm_tools()), ["function 0: f32x4.add is a vector float operation"])
        integer = assemble(INTEGER_VECTOR)
        self.assertEqual(wn.check(integer, wasm_tools()), [])

    def test_every_relaxed_simd_operation_is_refused(self):
        tools = wasm_tools()
        for op, operands in RELAXED.items():
            with self.subTest(op=op):
                module = assemble(relaxed_module(op, operands))
                with self.assertRaises(wn.NanError):
                    wn.wrap(module, tools)
                self.assertEqual(wn.check(module, tools), [f"function 0: {op} is a relaxed SIMD operation"])
        for op in RELAXED_FLOAT:
            with self.subTest(op=op):
                module = assemble(relaxed_module(op, 2 if op.endswith(("min", "max")) else 3))
                self.assertEqual(wn.check(module, tools), [f"function 0: {op} is a vector float operation"])

    def test_a_wrap_by_hand_is_accepted_only_in_its_one_form(self):
        tools = wasm_tools()
        self.assertEqual(wn.check(assemble(wrapped_by_hand()), tools), [])
        for broken in (wrapped_by_hand(constant="-nan"), wrapped_by_hand(constant="nan:0x1"),
                       wrapped_by_hand(select="select (result f32)"), wrapped_by_hand(between="nop"),
                       wrapped_by_hand(second="3")):
            self.assertEqual(wn.check(assemble(broken), tools), ["function 0: f32.add is not wrapped"])
            wrapped = wn.wrap(assemble(broken), tools)
            self.assertEqual(wn.check(wrapped, tools), [])

    def test_an_overlong_local_index_is_the_same_local(self):
        tools = wasm_tools()
        data = assemble(wrapped_by_hand())
        at = data.index(b"\x0a\x18\x01\x16")
        code = data[at + 4:].replace(b"\x22\x02", b"\x22\x82\x00").replace(b"\x20\x02", b"\x20\x82\x00")
        overlong = data[:at] + b"\x0a\x1b\x01\x19" + code
        self.assertEqual(len(code), 0x19)
        self.assertEqual(wn.check(overlong, tools), [])
        self.assertEqual(wn.wrap(overlong, tools), overlong)

    def test_the_manifest_records_the_rule(self):
        with open(os.path.join(ROOT, "wasm", "modules.json")) as f:
            nan = json.load(f)["nan"]
        self.assertEqual(nan, {"rule": wn.RULE, "version": wn.VERSION})


class Command(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.tools = wasm_tools()
        cls.files = {}
        for name, data in (("unwrapped", assemble(wrapped_by_hand(between="nop"))), ("wrapped", assemble(wrapped_by_hand())),
                           ("vector", assemble(VECTOR)), ("relaxed", assemble(relaxed_module("i8x16.relaxed_swizzle", 2))),
                           ("junk", b"not a module")):
            cls.files[name] = os.path.join(cls.dir.name, name + ".wasm")
            with open(cls.files[name], "wb") as f:
                f.write(data)

    def run_pass(self, *args, tools=None):
        cmd = [sys.executable, os.path.join(HERE, "wasm_nan.py"), *args, "--wasm-tools", tools or self.tools]
        return subprocess.run(cmd, capture_output=True, text=True)

    def assert_could_not_run(self, result, words):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(words, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_check_passes_a_wrapped_module(self):
        result = self.run_pass(self.files["wrapped"], "--check")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_check_prints_each_problem_on_standard_output(self):
        result = self.run_pass(self.files["unwrapped"], "--check")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "FAIL function 0: f32.add is not wrapped\n", ""))

    def test_a_module_that_cannot_be_read_is_not_a_verdict(self):
        missing = os.path.join(self.dir.name, "missing.wasm")
        self.assert_could_not_run(self.run_pass(missing, "--check"), f"cannot read {missing}")
        self.assert_could_not_run(self.run_pass(missing, "-o", os.path.join(self.dir.name, "out.wasm")), "cannot read")

    def test_no_wasm_tools_is_not_a_verdict(self):
        missing = os.path.join(self.dir.name, "no-wasm-tools")
        self.assert_could_not_run(self.run_pass(self.files["unwrapped"], "--check", tools=missing), f"cannot run {missing}")

    def test_a_failing_wasm_tools_is_not_a_verdict(self):
        self.assert_could_not_run(self.run_pass(self.files["junk"], "--check"), "wasm-tools print - failed")

    def test_wrapping_a_vector_float_operation_is_refused(self):
        result = self.run_pass(self.files["vector"], "-o", os.path.join(self.dir.name, "out.wasm"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("f32x4.add is a vector float operation", result.stderr)

    def test_wrapping_a_relaxed_simd_operation_is_refused(self):
        result = self.run_pass(self.files["relaxed"], "-o", os.path.join(self.dir.name, "out.wasm"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("i8x16.relaxed_swizzle is a relaxed SIMD operation", result.stderr)
        result = self.run_pass(self.files["relaxed"], "--check")
        self.assertEqual((result.returncode, result.stdout), (1, "FAIL function 0: i8x16.relaxed_swizzle is a relaxed SIMD operation\n"))

    def test_wrapping_writes_a_module_that_keeps_the_rule(self):
        out = os.path.join(self.dir.name, "wrapped_out.wasm")
        result = self.run_pass(self.files["unwrapped"], "-o", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_pass(out, "--check").returncode, 0)


def main():
    try:
        import wasmtime
    except ImportError:
        if os.environ.get(GUARD):
            raise
        with open(os.path.join(ROOT, "tests", "wasm", "modules", "modules.json")) as f:
            pin = json.load(f)["tools"]["wasmtime"]
        cmd = ["uv", "run", "--no-project", "--with", f"wasmtime=={pin}", "python", "-I", os.path.abspath(__file__), *sys.argv[1:]]
        return subprocess.run(cmd, env=dict(os.environ, **{GUARD: "1"}), cwd=HERE).returncode
    unittest.main(argv=sys.argv[:1] + sys.argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
