"""Tests for the import allowlist and window checks of wasm_modules.py.

    uv run tools/test_wasm_modules.py
"""

import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import wasm_modules as wm

SPEC = {
    "imports": {"weapons": ["SpawnProjectile"], "services": ["RandomInt"]},
    "exports": ["UpdateWind", "g_game"],
}
GOOD_IMPORTS = [("env", "memory"), ("env", "__indirect_function_table"), ("weapons", "SpawnProjectile"), ("services", "RandomInt")]
GOOD_EXPORTS = ["UpdateWind", "g_game"]
SPEC_KINDS = {
    "imports": {"weapons": {"SpawnProjectile": [["block", "linear"], "int"]}, "services": {"Scale": [["handle", "f64"], "f64"]}},
    "exports": ["UpdateWind", "g_game"],
    "slots": {"UpdateWind": [["int"], "void"]},
}
KIND_IMPORTS = [("env", "memory"), ("env", "__indirect_function_table"), ("weapons", "SpawnProjectile"), ("services", "Scale")]
DETAILS = {
    "globals": [],
    "imports": {("weapons", "SpawnProjectile"): (["i32", "i32"], "i32"), ("services", "Scale"): (["i32", "f64"], "f64")},
    "exports": {"UpdateWind": (["i32"], "void")},
}
PINS = {"window": 65536, "memory_pages": 4, "table_slots": 32, "table_size": 80}
ENTRY = {"name": "m", "data_base": 196608, "table_base": 48}


def uleb(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def sleb(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        done = (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40)
        out.append(byte if done else byte | 0x80)
        if done:
            return bytes(out)


def section(number, body):
    return bytes([number]) + uleb(len(body)) + body


def build_module(stack_top, segments, elements):
    imports = uleb(2) + b"\x03env\x06memory\x02\x00\x04" + b"\x03env\x19__indirect_function_table\x01\x70\x00" + uleb(48 + elements)
    glob = uleb(1) + b"\x7f\x01\x41" + sleb(stack_top) + b"\x0b"
    elem = uleb(1) + b"\x00\x41" + sleb(48) + b"\x0b" + uleb(elements) + b"\x00" * elements
    data = uleb(len(segments))
    for offset, length in segments:
        data += b"\x00\x41" + sleb(offset) + b"\x0b" + uleb(length) + b"\x00" * length
    return b"\0asm\1\0\0\0" + section(2, imports) + section(6, glob) + section(9, elem) + section(11, data)


class InterfaceTests(unittest.TestCase):
    def test_listed_imports_and_exports_pass(self):
        self.assertEqual(wm.check_interface("m", GOOD_IMPORTS, GOOD_EXPORTS, SPEC), [])

    def test_wasi_clock_fails(self):
        imports = GOOD_IMPORTS + [("wasi_snapshot_preview1", "clock_time_get")]
        problems = wm.check_interface("m", imports, GOOD_EXPORTS, SPEC)
        self.assertEqual(len(problems), 1)
        self.assertIn("wasi_snapshot_preview1.clock_time_get", problems[0])

    def test_wasi_fails_even_when_the_manifest_lists_it(self):
        spec = dict(SPEC, imports={"wasi_snapshot_preview1": ["clock_time_get"]})
        imports = [("env", "memory"), ("env", "__indirect_function_table"), ("wasi_snapshot_preview1", "clock_time_get")]
        self.assertTrue(wm.check_interface("m", imports, GOOD_EXPORTS, spec))

    def test_any_imported_global_fails(self):
        imports = KIND_IMPORTS + [("env", "__sim_base")]
        details = dict(DETAILS, globals=[("env", "__sim_base")])
        problems = wm.check_interface("m", imports, GOOD_EXPORTS, SPEC_KINDS, details)
        self.assertTrue(any("imports the global env.__sim_base" in p for p in problems))
        self.assertEqual(wm.check_interface("m", KIND_IMPORTS, GOOD_EXPORTS, SPEC_KINDS, DETAILS), [])

    def test_unlisted_import_fails(self):
        problems = wm.check_interface("m", GOOD_IMPORTS + [("services", "ClockNow")], GOOD_EXPORTS, SPEC)
        self.assertEqual(len(problems), 1)
        self.assertIn("services.ClockNow", problems[0])

    def test_env_import_beyond_memory_and_table_fails(self):
        self.assertTrue(wm.check_interface("m", GOOD_IMPORTS + [("env", "emscripten_get_now")], GOOD_EXPORTS, SPEC))

    def test_an_import_printed_in_another_form_fails(self):
        text = ('(module\n  (import "env" "memory" (memory (;0;) 1))\n  (import "services"\n'
                '    (item "FatalError" (func (;0;) (type 0) (param i32)))\n  )\n'
                '  (import "services\\" \\"x" "RandomInt" (func (;1;) (type 0)))\n)\n')
        _, _, details = wm.interface_of(text)
        self.assertEqual(details["unread"], 2)
        problems = wm.check_interface("m", KIND_IMPORTS, GOOD_EXPORTS, SPEC_KINDS, dict(DETAILS, unread=2))
        self.assertTrue(any("2 imports in a form this check cannot read" in p for p in problems), problems)

    def test_a_compact_import_section_cannot_be_read(self):
        compact = uleb(1) + uleb(8) + b"services" + uleb(0) + b"\x7f" + uleb(1) + uleb(10) + b"FatalError" + b"\x00\x00"
        with self.assertRaisesRegex(ValueError, "compact import section"):
            wm.parse_module(b"\0asm\1\0\0\0" + section(2, compact))

    def test_missing_listed_import_fails(self):
        self.assertTrue(wm.check_interface("m", GOOD_IMPORTS[:3], GOOD_EXPORTS, SPEC))

    def test_extra_and_missing_exports_fail(self):
        self.assertTrue(wm.check_interface("m", GOOD_IMPORTS, GOOD_EXPORTS + ["memory"], SPEC))
        self.assertTrue(wm.check_interface("m", GOOD_IMPORTS, ["UpdateWind"], SPEC))


class KindTests(unittest.TestCase):
    def problems(self, spec=SPEC_KINDS, details=DETAILS):
        return wm.check_interface("m", KIND_IMPORTS, GOOD_EXPORTS, spec, details)

    def test_matching_kinds_pass(self):
        self.assertEqual(self.problems(), [])

    def test_wrong_parameter_count_fails(self):
        spec = dict(SPEC_KINDS, imports={"weapons": {"SpawnProjectile": [["block"], "int"]}, "services": SPEC_KINDS["imports"]["services"]})
        self.assertTrue(any("1 parameters, the wasm signature 2" in p for p in self.problems(spec)))

    def test_f64_must_match_the_wasm_type(self):
        spec = dict(SPEC_KINDS, imports={"weapons": SPEC_KINDS["imports"]["weapons"], "services": {"Scale": [["handle", "int"], "f64"]}})
        self.assertTrue(any("parameter 1 is 'int' in the manifest and f64" in p for p in self.problems(spec)))
        spec = dict(SPEC_KINDS, imports={"weapons": {"SpawnProjectile": [["f64", "linear"], "int"]}, "services": SPEC_KINDS["imports"]["services"]})
        self.assertTrue(self.problems(spec))

    def test_f32_must_match_the_wasm_type(self):
        def spec_of(params, result):
            return dict(SPEC_KINDS, imports={"weapons": SPEC_KINDS["imports"]["weapons"], "services": {"Scale": [params, result]}})

        def problems_of(params, result, wasm_params, wasm_result):
            imports = dict(DETAILS["imports"])
            imports[("services", "Scale")] = (wasm_params, wasm_result)
            return wm.check_kinds("m", spec_of(params, result), dict(DETAILS, imports=imports))

        self.assertEqual(problems_of(["handle", "f32"], "f32", ["i32", "f32"], "f32"), [])
        self.assertEqual(problems_of(["handle", "f64"], "f64", ["i32", "f64"], "f64"), [])
        self.assertTrue(problems_of(["handle", "f32"], "f32", ["i32", "f64"], "f64"))
        self.assertTrue(problems_of(["handle", "f64"], "f64", ["i32", "f32"], "f32"))
        self.assertTrue(problems_of(["handle", "f32"], "f32", ["i32", "i32"], "i32"))
        self.assertTrue(problems_of(["handle", "int"], "int", ["i32", "f32"], "f32"))
        self.assertTrue(any("parameter 1 is 'int' in the manifest and f32" in p for p in problems_of(["handle", "int"], "f32", ["i32", "f32"], "f32")))
        self.assertTrue(any("the result is 'int' in the manifest and f32" in p for p in problems_of(["handle", "f32"], "int", ["i32", "f32"], "f32")))
        self.assertTrue(any("the result is 'f32' in the manifest and f64" in p for p in problems_of(["handle", "f64"], "f32", ["i32", "f64"], "f64")))

    def test_result_kind_must_match(self):
        spec = dict(SPEC_KINDS, imports={"weapons": {"SpawnProjectile": [["block", "linear"], "void"]}, "services": SPEC_KINDS["imports"]["services"]})
        self.assertTrue(any("result is void" in p for p in self.problems(spec)))
        spec = dict(SPEC_KINDS, imports={"weapons": SPEC_KINDS["imports"]["weapons"], "services": {"Scale": [["handle", "f64"], "int"]}})
        self.assertTrue(self.problems(spec))

    def test_unknown_kind_fails(self):
        spec = dict(SPEC_KINDS, imports={"weapons": {"SpawnProjectile": [["pointer", "linear"], "int"]}, "services": SPEC_KINDS["imports"]["services"]})
        self.assertTrue(self.problems(spec))

    def test_slot_kinds_are_checked(self):
        spec = dict(SPEC_KINDS, slots={"UpdateWind": [[], "void"]})
        self.assertTrue(any("slot UpdateWind" in p for p in self.problems(spec)))
        spec = dict(SPEC_KINDS, slots={})
        self.assertTrue(any("only one of" in p for p in self.problems(spec)))

    def test_the_game_manifest_kinds_are_well_formed(self):
        game = wm.game_manifest()
        for entry in game["modules"]:
            self.assertEqual(sorted(entry["slots"]), sorted(entry["exports"]))
            for entries in entry["imports"].values():
                for params, result in entries.values():
                    self.assertTrue(set(params) <= wm.KINDS)
                    self.assertTrue(result == "void" or result in wm.KINDS)


class BuildFlagTests(unittest.TestCase):
    def test_the_manifest_carries_the_float_conversion_flag(self):
        self.assertIn("-mno-nontrapping-fptoint", wm.game_manifest()["build_flags"])
        self.assertNotIn("-mno-nontrapping-fptoint", wm.CXX_FLAGS + wm.C_FLAGS)


class WindowTests(unittest.TestCase):
    def test_parse_reads_stack_data_and_table(self):
        info = wm.parse_module(build_module(200000, [(196608, 100), (197000, 8)], 17))
        self.assertEqual(info["stack_top"], 200000)
        self.assertEqual(info["segments"], [(196608, 100), (197000, 8)])
        self.assertEqual(info["elements"], [(48, 17)])
        self.assertEqual((info["memory_min"], info["table_min"]), (4, 65))

    def check(self, stack_top, segments, elements, others=()):
        info = wm.parse_module(build_module(stack_top, segments, elements))
        return wm.check_window(ENTRY, PINS, info, list(others))

    def test_module_inside_its_window_passes(self):
        self.assertEqual(self.check(202688, [(196608, 1960)], 17), [])

    def test_stack_past_the_window_fails(self):
        self.assertTrue(self.check(262145, [(196608, 1960)], 17))

    def test_data_below_the_window_fails(self):
        self.assertTrue(self.check(202688, [(196000, 1960)], 17))

    def test_table_entries_past_the_range_fail(self):
        self.assertTrue(self.check(202688, [(196608, 1960)], 40))

    def test_overlap_with_another_module_fails(self):
        others = [("c", 131072, 196609, 32, 48)]
        problems = self.check(202688, [(196608, 1960)], 17, others)
        self.assertEqual(len(problems), 1)
        self.assertIn("overlaps c", problems[0])

    def test_table_overlap_with_another_module_fails(self):
        others = [("c", 131072, 196608, 32, 49)]
        self.assertTrue(self.check(202688, [(196608, 1960)], 17, others))

    def test_the_game_modules_are_disjoint(self):
        game = wm.game_manifest()
        for entry in game["modules"]:
            self.assertEqual(wm.check_window(entry, game, {"memory_min": 4, "stack_top": entry["data_base"] + 8,
                                                           "segments": [], "elements": []}, wm.game_ranges(game, entry["name"])), [])

    def test_the_fixtures_are_not_judged_against_the_game_modules(self):
        game = wm.game_manifest()
        engine = next(m for m in game["modules"] if m["name"] == "engine")
        self.assertTrue(all(name != "rust" and name != "c" for name, *_ in wm.game_ranges(game, "engine")))
        self.assertEqual(wm.check_window(engine, game, {"memory_min": 4, "stack_top": engine["data_base"] + 8, "segments": [],
                                                        "elements": [(engine["table_base"], game["table_slots"])]}, wm.game_ranges(game, "engine")), [])


class LayoutTests(unittest.TestCase):
    PINS = {"block_base": 1048576, "block_size": 33554432, "block_max": 268435456, "scratch": [983040, 65536], "memory_pages": 4112}
    RANGES = [("a", 65536, 131072), ("b", 196608, 202688)]

    def test_the_game_manifest_layout_passes(self):
        game = wm.game_manifest()
        self.assertEqual(wm.check_layout(game, [(n, lo, hi) for n, lo, hi, _, _ in wm.game_ranges(game, None)]), [])

    def test_disjoint_ranges_pass(self):
        self.assertEqual(wm.check_layout(self.PINS, self.RANGES), [])

    def test_module_overlapping_another_fails(self):
        problems = wm.check_layout(self.PINS, self.RANGES + [("c", 200000, 210000)])
        self.assertEqual(len(problems), 1)
        self.assertIn("overlaps c", problems[0])

    def test_module_overlapping_the_scratch_fails(self):
        problems = wm.check_layout(self.PINS, self.RANGES + [("c", 983040, 990000)])
        self.assertTrue(any("overlaps scratch" in p for p in problems))

    def test_module_reaching_the_scratch_base_fails(self):
        problems = wm.check_layout(self.PINS, self.RANGES + [("c", 900000, 983041)])
        self.assertTrue(any("c: " in p and "reaches the scratch base 0xf0000" in p for p in problems))

    def test_module_above_the_scratch_fails(self):
        problems = wm.check_layout(self.PINS, self.RANGES + [("c", 1000000, 1040000)])
        self.assertTrue(any("reaches the scratch base" in p for p in problems))

    def test_module_reaching_the_block_fails(self):
        problems = wm.check_layout(self.PINS, self.RANGES + [("c", 1040000, 1048577)])
        self.assertTrue(any("reaches the block base" in p for p in problems))

    def test_touching_ranges_pass(self):
        self.assertEqual(wm.check_layout(self.PINS, self.RANGES + [("c", 202688, 983040)]), [])

    def test_pages_must_hold_the_block(self):
        self.assertTrue(wm.check_layout(dict(self.PINS, memory_pages=527), self.RANGES))

    LOAD = dict(PINS, load_data=[269484032, 67108864], memory_pages=5136)

    def test_load_data_ending_the_memory_passes(self):
        self.assertEqual(wm.check_layout(self.LOAD, self.RANGES), [])

    def test_pages_must_end_at_the_load_data(self):
        self.assertTrue(any("does not end at the load data" in p for p in wm.check_layout(dict(self.LOAD, memory_pages=4112), self.RANGES)))

    def test_load_data_must_start_at_the_block_ceiling(self):
        problems = wm.check_layout(dict(self.LOAD, load_data=[269484033, 67108863]), self.RANGES)
        self.assertTrue(any("not at the block's ceiling" in p for p in problems))

    VIEWED = dict(LOAD, view=[336592896, 8585216], memory_pages=5267)

    def test_a_view_ending_the_memory_passes(self):
        self.assertEqual(wm.check_layout(self.VIEWED, self.RANGES), [])

    def test_pages_must_end_at_the_view(self):
        problems = wm.check_layout(dict(self.VIEWED, memory_pages=5136), self.RANGES)
        self.assertTrue(any("does not end at the view" in p for p in problems), problems)

    def test_the_view_must_start_where_the_load_data_ends(self):
        problems = wm.check_layout(dict(self.VIEWED, view=[336592897, 8585215]), self.RANGES)
        self.assertTrue(any("view starts at" in p for p in problems), problems)
        problems = wm.check_layout(dict(self.VIEWED, view=[336592896 + 65536, 8585216 - 65536]), self.RANGES)
        self.assertTrue(any("view starts at" in p for p in problems), problems)

    def test_a_view_above_the_block_with_no_load_data_ends_the_memory(self):
        pins = dict(self.PINS, memory_pages=4112 + 131, view=[269484032, 8585216])
        self.assertEqual(wm.check_layout(pins, self.RANGES), [])
        self.assertTrue(any("view starts at" in p for p in wm.check_layout(dict(pins, view=[269484032 + 65536, 8585216 - 65536]), self.RANGES)))

    def test_a_module_reaching_the_view_fails(self):
        problems = wm.check_layout(self.VIEWED, self.RANGES + [("c", 336592000, 336592897)])
        self.assertTrue(any("reaches the view at 0x14100000" in p for p in problems), problems)

    PRESENTED = dict(VIEWED, presentation_memory=[336592896 + 8585216, 67108864], memory_pages=5267 + 1024)

    def test_a_presentation_memory_ending_the_memory_passes(self):
        self.assertEqual(wm.check_layout(self.PRESENTED, self.RANGES), [])

    def test_pages_must_end_at_the_presentation_memory(self):
        problems = wm.check_layout(dict(self.PRESENTED, memory_pages=5267), self.RANGES)
        self.assertTrue(any("does not end at the presentation memory" in p for p in problems), problems)
        problems = wm.check_layout(dict(self.PRESENTED, memory_pages=5267 + 1025), self.RANGES)
        self.assertTrue(any("does not end at the presentation memory" in p for p in problems), problems)

    def test_the_presentation_memory_must_start_where_the_view_ends(self):
        start = 336592896 + 8585216
        gap = dict(self.PRESENTED, presentation_memory=[start + 65536, 67108864 - 65536])
        self.assertTrue(any("presentation_memory starts at" in p for p in wm.check_layout(gap, self.RANGES)))
        overlap = dict(self.PRESENTED, presentation_memory=[start - 65536, 67108864 + 65536])
        self.assertTrue(any("presentation_memory starts at" in p for p in wm.check_layout(overlap, self.RANGES)))

    def test_a_module_reaching_the_presentation_memory_fails(self):
        start = 336592896 + 8585216
        problems = wm.check_layout(self.PRESENTED, self.RANGES + [("c", start - 10, start + 1)])
        self.assertTrue(any("reaches the presentation memory" in p for p in problems), problems)

    def test_the_game_manifest_has_the_presentation_memory_above_the_view(self):
        pins = wm.game_manifest()
        self.assertEqual(pins["memory_pages"], 6426)
        self.assertEqual(wm.check_layout(pins, []), [])
        self.assertEqual(pins["presentation_memory"], [pins["view"][0] + pins["view"][1], 1024 * 65536])


class Budgets(unittest.TestCase):
    def test_a_module_over_its_size_budget_fails(self):
        entry = {"name": "m", "size_budget": 1000}
        self.assertEqual(wm.check_size(entry, 1000), [])
        self.assertTrue(any("over its size_budget 1000" in p for p in wm.check_size(entry, 1001)))

    def test_a_module_without_a_size_budget_fails(self):
        self.assertTrue(wm.check_size({"name": "m"}, 10))

    def test_a_blocked_entry_has_no_size_to_judge(self):
        self.assertEqual(wm.check_size({"name": "m", "blocked": "its default does not build"}, 10**9), [])

    def test_the_fuel_entry_must_be_the_passes_rule(self):
        pins = {"fuel": {"rule": wm.wasm_fuel.RULE, "version": wm.wasm_fuel.VERSION},
                "nan": {"rule": wm.wasm_nan.RULE, "version": wm.wasm_nan.VERSION}, "modules": [{"name": "m", "fuel_budget": 5}]}
        self.assertEqual(wm.check_fuel_manifest(pins), [])
        self.assertTrue(wm.check_fuel_manifest(dict(pins, fuel={"rule": "other", "version": 1})))
        self.assertTrue(wm.check_fuel_manifest({"modules": pins["modules"], "nan": pins["nan"]}))

    def test_the_nan_entry_must_be_the_passes_rule(self):
        pins = {"fuel": {"rule": wm.wasm_fuel.RULE, "version": wm.wasm_fuel.VERSION}, "modules": []}
        self.assertEqual(wm.check_fuel_manifest(dict(pins, nan={"rule": wm.wasm_nan.RULE, "version": wm.wasm_nan.VERSION})), [])
        self.assertTrue(wm.check_fuel_manifest(dict(pins, nan={"rule": wm.wasm_nan.RULE, "version": 2})))
        self.assertTrue(wm.check_fuel_manifest(pins))
        self.assertEqual(wm.check_fuel_manifest(wm.game_manifest()), [])

    def test_the_real_publishes_table_passes(self):
        game = wm.game_manifest()
        self.assertEqual(wm.check_publishes(game), [])
        self.assertEqual(next(m for m in game["modules"] if m["name"] == "wind_meteors")["publishes"], {"80": 36})

    def publishes_problems(self, publishes, interface=None):
        game = wm.game_manifest()
        entry = dict(next(m for m in game["modules"] if m["name"] == "wind_meteors"), publishes=publishes)
        if interface:
            entry["interface"] = interface
        return wm.check_publishes(dict(game, modules=[entry]))

    def test_publishes_refuses_a_kind_no_route_takes_from_the_outbox(self):
        self.assertTrue(any("no route takes from the wind_meteors outbox" in p for p in self.publishes_problems({"64": 4})))
        self.assertTrue(any("no route takes from the wind_meteors outbox" in p for p in self.publishes_problems({"132": 36})))
        self.assertTrue(any("no route takes" in p for p in self.publishes_problems({"999": 36})))

    def test_publishes_accepts_a_routed_inbox_kind(self):
        size = wm.routed_kinds("map")[132]
        self.assertEqual(self.publishes_problems({"132": size}, interface="map"), [])
        self.assertTrue(any("size 4" in p for p in self.publishes_problems({"132": 4}, interface="map")))

    def test_publishes_accepts_an_event_for_the_modules_own_inbox(self):
        game = wm.game_manifest()
        orders = next(m for m in game["modules"] if m["name"] == "orders")
        self.assertEqual(orders["publishes"]["295"], wm.routed_kinds("orders")[295])
        self.assertEqual(wm.check_publishes(dict(game, modules=[orders])), [])
        self.assertTrue(any("size 4" in p for p in wm.check_publishes(dict(game, modules=[dict(orders, publishes={"295": 4})]))))

    def test_routed_kinds_are_the_routes_of_an_outbox(self):
        self.assertEqual(wm.routed_kinds("wind_meteors"), {80: 36})
        self.assertEqual(wm.routed_kinds("no_such_outbox"), {})

    def test_publishes_refuses_a_wrong_size(self):
        self.assertTrue(any("size 32" in p for p in self.publishes_problems({"80": 32})))

    def test_effect_kinds_take_implicit_values_and_skip_a_trailing_comma(self):
        text = "enum XEffectKind {\n    X_A = 80,\n    X_B,\n    X_C = 0x60, // the next\n    X_D,\n};\nenum YEventKind { Y_A = 1 };"
        self.assertEqual(wm.effect_kinds(text), {80, 81, 96, 97})
        self.assertEqual(wm.effect_kinds("enum ZEffectKind { Z_A, Z_B };"), {0, 1})

    def test_effect_kinds_refuse_a_value_they_cannot_read(self):
        with self.assertRaises(ValueError):
            wm.effect_kinds("enum XEffectKind { X_A = OTHER + 1 };")

    def test_publishes_reports_an_unreadable_route_table_instead_of_crashing(self):
        import routes
        original = routes.rows

        def broken():
            raise ValueError("route kind X is not an enumerator of any interface")
        routes.rows = broken
        try:
            problems = self.publishes_problems({"80": 36})
        finally:
            routes.rows = original
        self.assertTrue(any("cannot read the routes" in p for p in problems))

    def test_publishes_refuses_a_malformed_table(self):
        self.assertTrue(self.publishes_problems([80]))
        self.assertTrue(self.publishes_problems({"eighty": 36}))
        self.assertTrue(self.publishes_problems({"80": "36"}))
        self.assertTrue(self.publishes_problems({"80": True}))

    def test_a_fuel_budget_is_a_positive_int_the_loader_can_read(self):
        base = {"fuel": {"rule": wm.wasm_fuel.RULE, "version": wm.wasm_fuel.VERSION}}
        for bad in (None, 0, -1, 1 << 31, "5"):
            self.assertTrue(wm.check_fuel_manifest(dict(base, modules=[{"name": "m", "fuel_budget": bad}])), bad)

    def test_the_fuel_functions_are_not_slots(self):
        details = dict(DETAILS, exports={"UpdateWind": (["i32"], "void"), "__fuel_set": (["i64"], "void"), "__fuel_get": ([], "i64")})
        self.assertEqual(wm.check_interface("m", KIND_IMPORTS, GOOD_EXPORTS + list(wm.wasm_fuel.EXPORTS),
                                            dict(SPEC_KINDS, exports=SPEC_KINDS["exports"] + list(wm.wasm_fuel.EXPORTS)), details), [])


MANIFEST = {
    "majors": {"weapons": 1, "services": 2, "wind_meteors": 1},
    "modules": [{"name": "m", "interface": "wind_meteors", "majors": {"wind_meteors": 1, "weapons": 1, "services": 2},
                 "slots": {}, "imports": {"weapons": {}, "services": {}}}],
}


class LayoutVersionTests(unittest.TestCase):
    def game(self, top=wm.LAYOUT_VERSION, *versions):
        return {"layout": top, "modules": [{"name": f"m{i}", "layout": v} for i, v in enumerate(versions)]}

    def test_the_repository_manifest_carries_the_layout_version_everywhere(self):
        self.assertEqual(wm.check_layout_version(wm.game_manifest()), [])
        self.assertEqual(wm.game_manifest()["layout"], wm.LAYOUT_VERSION)
        self.assertTrue(all(e["layout"] == wm.LAYOUT_VERSION for e in wm.game_manifest()["modules"]))

    def test_equal_versions_pass(self):
        self.assertEqual(wm.check_layout_version(self.game(wm.LAYOUT_VERSION, 1, 1)), [])

    def test_a_module_built_against_another_layout_is_named(self):
        problems = wm.check_layout_version(self.game(wm.LAYOUT_VERSION, 1, 2))
        self.assertEqual(len(problems), 1)
        self.assertIn("m1: layout is 2", problems[0])

    def test_a_missing_field_is_a_problem_at_the_top_and_in_an_entry(self):
        problems = wm.check_layout_version({"modules": [{"name": "m0"}]})
        self.assertEqual(len(problems), 2)
        self.assertIn("layout is None", problems[0])
        self.assertIn("m0: layout is None", problems[1])


class MajorsTests(unittest.TestCase):
    def test_matching_majors_pass(self):
        self.assertEqual(wm.check_majors(MANIFEST, MANIFEST["majors"]), [])

    def test_top_level_majors_must_match_the_headers(self):
        problems = wm.check_majors(MANIFEST, dict(MANIFEST["majors"], weapons=2))
        self.assertEqual(len(problems), 1)
        self.assertIn("differ from interfaces", problems[0])

    def test_module_missing_a_major_fails(self):
        entry = dict(MANIFEST["modules"][0], majors={"wind_meteors": 1, "weapons": 1})
        problems = wm.check_majors(dict(MANIFEST, modules=[entry]), MANIFEST["majors"])
        self.assertEqual(problems, ["m: no major for services, an interface it uses"])

    def test_module_major_ahead_of_the_headers_fails(self):
        entry = dict(MANIFEST["modules"][0], majors={"wind_meteors": 1, "weapons": 3, "services": 2})
        problems = wm.check_majors(dict(MANIFEST, modules=[entry]), MANIFEST["majors"])
        self.assertEqual(len(problems), 1)
        self.assertIn("built against weapons 3, the headers have 1", problems[0])

    def test_module_major_for_an_unused_interface_fails(self):
        entry = dict(MANIFEST["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 2, "map": 3})
        problems = wm.check_majors(dict(MANIFEST, modules=[entry]), dict(MANIFEST["majors"], map=3))
        self.assertTrue(any("map, which it neither exports slots for nor imports from" in p for p in problems))

    def test_older_module_major_passes_the_majors_check(self):
        entry = dict(MANIFEST["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 1})
        self.assertEqual(wm.check_majors(dict(MANIFEST, modules=[entry]), MANIFEST["majors"]), [])

    def test_with_majors_sets_every_module_to_the_headers(self):
        stale = dict(MANIFEST, majors={}, modules=[dict(MANIFEST["modules"][0], majors={"wind_meteors": 0, "weapons": 0, "services": 0})])
        fixed = wm.with_majors(stale, MANIFEST["majors"])
        self.assertEqual(fixed["majors"], MANIFEST["majors"])
        self.assertEqual(fixed["modules"][0]["majors"], {"wind_meteors": 1, "weapons": 1, "services": 2})

    def test_header_majors_read_every_interface(self):
        majors = wm.header_majors()
        self.assertEqual(majors["wind_meteors"], 3)
        self.assertIn("weapons", majors)
        self.assertIn("services", majors)

    def test_the_committed_manifest_is_what_build_writes(self):
        game = wm.game_manifest()
        with open(wm.GAME_MODULES) as f:
            self.assertEqual(f.read(), wm.manifest_text(wm.with_majors(game, wm.header_majors())))

    def test_manifest_text_round_trips(self):
        game = wm.game_manifest()
        self.assertEqual(json.loads(wm.manifest_text(game)), game)


SIGNATURES = {"weapons": {"Spawn": [["block", "int"], "int"]}, "services": {"Rand": [["int"], "int"], "Log": [["linear"], "void"]}}
ADAPTED = {
    "majors": {"weapons": 1, "services": 2, "wind_meteors": 1},
    "signatures": SIGNATURES,
    "adapters": [],
    "modules": [{"name": "m", "interface": "wind_meteors", "majors": {"wind_meteors": 1, "weapons": 1, "services": 1}, "slots": {},
                 "imports": {"weapons": {"Spawn": [["block", "int"], "int"]},
                             "services": {"Rand": [["int", "int"], "int"], "Log": [["linear"], "void"]}}}],
}
RAND_ADAPTER = {"interface": "services", "from_major": 1, "name": "Rand", "args": [0], "result": "pass"}


class AdapterManifestTests(unittest.TestCase):
    def test_a_changed_import_without_an_adapter_fails(self):
        problems = wm.check_majors(ADAPTED, ADAPTED["majors"])
        self.assertEqual(problems, ["m: services.Rand changed between major 1 and 2, and the manifest has no adapter for it"])

    def test_an_adapter_covers_the_change(self):
        self.assertEqual(wm.check_majors(dict(ADAPTED, adapters=[RAND_ADAPTER]), ADAPTED["majors"]), [])

    def test_an_adapter_from_another_major_does_not_cover_it(self):
        adapter = dict(RAND_ADAPTER, from_major=0)
        problems = wm.check_majors(dict(ADAPTED, adapters=[adapter]), ADAPTED["majors"])
        self.assertTrue(any("no adapter for it" in p for p in problems))
        self.assertTrue(any("from_major must be older" in p for p in problems))

    def test_an_adapter_for_an_unknown_name_fails(self):
        problems = wm.check_majors(dict(ADAPTED, adapters=[RAND_ADAPTER, dict(RAND_ADAPTER, name="Nope")]), ADAPTED["majors"])
        self.assertEqual(len(problems), 1)
        self.assertIn("no Nope for services", problems[0])

    def test_a_current_module_must_match_the_signatures(self):
        entry = dict(ADAPTED["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 2})
        problems = wm.check_majors(dict(ADAPTED, modules=[entry]), ADAPTED["majors"])
        self.assertEqual(len(problems), 1)
        self.assertIn("services.Rand is [['int', 'int'], 'int'] but the current signature is [['int'], 'int']", problems[0])

    def test_a_name_without_a_signature_fails(self):
        problems = wm.check_majors(dict(ADAPTED, signatures={"weapons": SIGNATURES["weapons"]}, adapters=[RAND_ADAPTER]), ADAPTED["majors"])
        self.assertTrue(any("the manifest's signatures have no Rand for services" in p for p in problems))

    def test_signatures_come_from_the_current_modules_over_the_old_ones(self):
        entry = dict(ADAPTED["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 2},
                     imports={"weapons": {"Spawn": [["block", "int", "int"], "int"]}, "services": {"Rand": [["int"], "int"]}})
        game = dict(ADAPTED, modules=[entry])
        found = wm.current_signatures(game, [entry], ADAPTED["majors"])
        self.assertEqual(found, {"services": {"Rand": [["int"], "int"], "Log": [["linear"], "void"]}, "weapons": {"Spawn": [["block", "int", "int"], "int"]}})

    def test_a_name_no_module_uses_is_dropped(self):
        game = dict(ADAPTED, signatures=dict(SIGNATURES, units={"GetSweetSpot": [["block", "linear"], "void"]}))
        found = wm.current_signatures(game, game["modules"], ADAPTED["majors"], lambda interface, name: True)
        self.assertNotIn("units", found)
        self.assertEqual(found, SIGNATURES)

    def test_a_service_no_module_imports_keeps_its_entry(self):
        services = dict(SIGNATURES["services"], SimFree=[["linear"], "void"])
        game = dict(ADAPTED, signatures=dict(SIGNATURES, services=services))
        found = wm.current_signatures(game, game["modules"], ADAPTED["majors"], lambda interface, name: True)
        self.assertEqual(found["services"], services)

    def test_a_name_only_an_older_module_uses_keeps_the_old_entry(self):
        found = wm.current_signatures(ADAPTED, ADAPTED["modules"], dict(ADAPTED["majors"], weapons=2), lambda interface, name: True)
        self.assertEqual(found["weapons"], {"Spawn": [["block", "int"], "int"]})
        self.assertEqual(found["services"], SIGNATURES["services"])

    def test_a_name_an_older_module_uses_that_the_header_no_longer_has_fails(self):
        majors = dict(ADAPTED["majors"], weapons=2)
        with self.assertRaises(SystemExit) as e:
            wm.current_signatures(ADAPTED, ADAPTED["modules"], majors, lambda interface, name: (interface, name) != ("weapons", "Spawn"))
        self.assertIn("m: uses weapons.Spawn, which interfaces/weapons.h no longer declares", str(e.exception))

    def test_a_current_module_keeps_a_name_the_header_check_would_refuse(self):
        entry = dict(ADAPTED["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 2})
        older = dict(entry, name="n", majors={"wind_meteors": 1, "weapons": 1, "services": 1})
        found = wm.current_signatures(ADAPTED, [entry, older], ADAPTED["majors"], lambda interface, name: False)
        self.assertEqual(found["services"]["Rand"], [["int", "int"], "int"])

    def test_the_headers_declare_their_slots_and_not_removed_ones(self):
        self.assertTrue(wm.header_declares("map", "GetGroundHeight"))
        self.assertFalse(wm.header_declares("units", "GetGroundHeight"))
        self.assertFalse(wm.header_declares("units", "GetSweetSpot"))
        self.assertFalse(wm.header_declares("nosuchinterface", "Apply"))
        self.assertTrue(wm.header_declares("services", "HapiBank_OpenAccount"))

    def test_every_committed_signature_is_used_by_a_module_or_a_service_and_declared(self):
        game = wm.game_manifest()
        used = {(interface, name) for entry in game["modules"] for interface in wm.module_interfaces(entry)
                for name in wm.module_table(entry, interface)}
        named = {(interface, name) for interface, names in game["signatures"].items() for name in names}
        self.assertEqual({item for item in named if item[0] not in wm.HOST_NAMED}, {item for item in used if item[0] not in wm.HOST_NAMED})
        self.assertLessEqual(used, named)
        self.assertEqual([item for item in sorted(named) if not wm.header_declares(*item)], [])

    def test_modules_that_disagree_on_a_current_signature_fail(self):
        first = dict(ADAPTED["modules"][0], majors={"wind_meteors": 1, "weapons": 1, "services": 2}, imports={"services": {"Rand": [["int"], "int"]}})
        second = dict(first, name="n", imports={"services": {"Rand": [["linear"], "int"]}})
        with self.assertRaises(SystemExit):
            wm.current_signatures(ADAPTED, [first, second], ADAPTED["majors"])

    def test_the_manifest_writer_keeps_adapters_one_per_line(self):
        text = wm.manifest_text(dict(ADAPTED, adapters=[RAND_ADAPTER, dict(RAND_ADAPTER, name="Log")]))
        self.assertIn('"adapters": [\n    {"interface": "services", "from_major": 1, "name": "Rand", "args": [0], "result": "pass"},\n', text)
        self.assertEqual(json.loads(text)["adapters"][1]["name"], "Log")


class BlockedFormsTests(unittest.TestCase):
    def test_a_reason_and_true_are_blocked_and_absent_is_not(self):
        self.assertTrue(wm.is_blocked({"name": "m", "blocked": "not yet"}))
        self.assertTrue(wm.is_blocked({"name": "m", "blocked": True}))
        self.assertFalse(wm.is_blocked({"name": "m"}))

    def test_any_other_value_is_a_manifest_fault(self):
        for value in (False, "", 1, None, ["x"]):
            with self.assertRaises(ValueError, msg=repr(value)):
                wm.is_blocked({"name": "m", "blocked": value})

    def test_a_true_entry_has_no_size_to_judge_and_no_copy(self):
        self.assertEqual(wm.check_size({"name": "m", "blocked": True}, 10**9), [])
        game = {"modules": [{"name": "alpha"}, {"name": "beta", "blocked": True}]}
        self.assertEqual([e["name"] for e in wm.built_modules(game)], ["alpha"])


class RuntimeCopyTests(unittest.TestCase):
    GAME = {"modules": [{"name": "alpha"}, {"name": "beta", "blocked": "not yet"}]}

    def test_copies_the_manifest_and_only_the_unblocked_modules(self):
        with tempfile.TemporaryDirectory() as built, tempfile.TemporaryDirectory() as dest:
            for name in ("alpha.wasm", "beta.wasm", "c.wasm"):
                with open(os.path.join(built, name), "wb") as f:
                    f.write(b"x")
            self.assertEqual(wm.copy_runtime(self.GAME, built, os.path.join(dest, "out")), [])
            self.assertEqual(sorted(os.listdir(os.path.join(dest, "out"))), ["alpha.wasm", "modules.json"])

    def test_a_missing_built_file_is_reported_and_nothing_copied(self):
        with tempfile.TemporaryDirectory() as built, tempfile.TemporaryDirectory() as dest:
            self.assertEqual(wm.copy_runtime(self.GAME, built, dest), ["alpha.wasm"])
            self.assertEqual(os.listdir(dest), [])


    def test_a_clean_room_directory_replaces_a_built_module_and_gives_a_blocked_entry_its_own(self):
        with tempfile.TemporaryDirectory() as built, tempfile.TemporaryDirectory() as clean, tempfile.TemporaryDirectory() as dest:
            for directory, name, text in ((built, "alpha.wasm", b"built"), (clean, "alpha.wasm", b"clean"), (clean, "beta.wasm", b"beta")):
                with open(os.path.join(directory, name), "wb") as f:
                    f.write(text)
            self.assertEqual(wm.copy_runtime(self.GAME, built, dest, clean), [])
            self.assertEqual(sorted(os.listdir(dest)), ["alpha.wasm", "beta.wasm", "cleanroom.txt", "modules.json"])
            with open(os.path.join(dest, "alpha.wasm"), "rb") as f:
                self.assertEqual(f.read(), b"clean")
            self.assertEqual([e["name"] for e in wm.loaded_modules(self.GAME, dest)], ["alpha", "beta"])
            self.assertEqual([e["name"] for e in wm.loaded_modules(self.GAME, built)], ["alpha"])

    def test_a_stale_blocked_module_is_removed_when_no_clean_room_directory_is_given(self):
        with tempfile.TemporaryDirectory() as built, tempfile.TemporaryDirectory() as clean, tempfile.TemporaryDirectory() as dest:
            for directory, name in ((built, "alpha.wasm"), (clean, "beta.wasm")):
                with open(os.path.join(directory, name), "wb") as f:
                    f.write(b"x")
            with open(os.path.join(clean, "btm.txt"), "w") as f:
                f.write("abc123\n")
            self.assertEqual(wm.copy_runtime(self.GAME, built, dest, clean), [])
            self.assertTrue(os.path.exists(os.path.join(dest, "beta.wasm")))
            self.assertEqual(wm.cleanroom_loaded(self.GAME, dest), ["beta"])
            with open(os.path.join(dest, "cleanroom.txt")) as f:
                self.assertEqual(f.read(), "beta\nabc123\n")
            self.assertEqual(wm.copy_runtime(self.GAME, built, dest), [])
            self.assertEqual(sorted(os.listdir(dest)), ["alpha.wasm", "modules.json"])
            self.assertEqual(wm.cleanroom_loaded(self.GAME, dest), [])

    def test_the_presentation_is_never_a_clean_room_module_of_the_runtime(self):
        game = {"modules": [{"name": "presentation", "blocked": "x"}]}
        with tempfile.TemporaryDirectory() as clean, tempfile.TemporaryDirectory() as dest:
            with open(os.path.join(clean, "presentation.wasm"), "wb") as f:
                f.write(b"x")
            self.assertEqual(wm.copy_runtime(game, clean, dest, clean), [])
            self.assertEqual(wm.loaded_modules(game, clean), [])

    def test_a_clean_room_module_that_imports_an_unlisted_call_is_a_problem(self):
        game = {"tools": {"wasm-tools": "0"}, "modules": [{"name": "alpha", "imports": {"services": ["RandomInt"]}},
                                                          {"name": "presentation", "imports": {}}]}
        listed = ([("env", "memory"), ("services", "RandomInt")], [], {"unread": 0})
        unlisted = ([("services", "FatalError")], [], {"unread": 0})
        with tempfile.TemporaryDirectory() as clean:
            self.assertEqual(wm.cleanroom_problems(game, clean), [])
            for name in ("alpha.wasm", "presentation.wasm"):
                with open(os.path.join(clean, name), "wb") as f:
                    f.write(b"x")
            for found, count in ((listed, 0), (unlisted, 1)):
                with mock.patch.object(wm, "find_wasm_tools", lambda pin: "wasm-tools"), \
                        mock.patch.object(wm, "module_interface", lambda tools, path: found):
                    problems = wm.cleanroom_problems(game, clean)
                self.assertEqual(len(problems), count, problems)

    def test_a_blocked_entry_with_a_size_budget_is_still_not_judged_by_size(self):
        self.assertEqual(wm.check_size({"name": "m", "blocked": True, "size_budget": 10}, 11), [])


BUILT = os.path.join(wm.OUT, "wind_meteors.wasm")
OBJECTS = os.path.join(wm.OUT, "wind_meteors")


def relink(entry, game, target):
    """The stock module's objects linked at the entry's bases, wrapped and metered, as the build does, without the build's checks."""
    objects = sorted(os.path.join(OBJECTS, name) for name in os.listdir(OBJECTS) if name.endswith(".o"))
    exports = [f"--export={data}" for data in entry["data"]]
    wm.run(["wasm-ld", *wm.link_flags(entry, game["stack_size"]), "--gc-sections", *exports, *objects, "-o", target])
    with open(target, "rb") as f:
        linked = f.read()
    with open(target, "wb") as f:
        wasm_tools = wm.find_wasm_tools(game["tools"]["wasm-tools"])
        f.write(wm.wasm_fuel.instrument(wm.wasm_nan.wrap(linked, wasm_tools), wasm_tools))


@unittest.skipUnless(os.path.exists(BUILT) and os.path.isdir(OBJECTS), "needs uv run tools/wasm_modules.py build first")
class ModuleFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = wm.game_manifest()
        cls.entry = next(m for m in cls.game["modules"] if m["name"] == "wind_meteors")
        cls.wasm_tools = wm.find_wasm_tools(cls.game["tools"]["wasm-tools"])
        cls.dir = tempfile.TemporaryDirectory()
        cls.moved = os.path.join(cls.dir.name, "moved.wasm")
        relink(dict(cls.entry, data_base=0x40000), cls.game, cls.moved)
        cls.extra = os.path.join(cls.dir.name, "extra.wasm")
        with open(BUILT, "rb") as f:
            text = subprocess.run([cls.wasm_tools, "print", "-"], input=f.read(), capture_output=True, check=True).stdout.decode()
        first = text.index("(import ")
        text = text[:first] + '(import "services" "ClockNow" (func (result i32)))\n  ' + text[first:]
        with open(cls.extra, "wb") as f:
            f.write(subprocess.run([cls.wasm_tools, "parse", "-"], input=text.encode(), capture_output=True, check=True).stdout)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def problems(self, path):
        return wm.check_module_file(self.game, self.entry, path, self.wasm_tools)

    def test_the_stock_module_passes(self):
        self.assertEqual(self.problems(BUILT), [])

    def test_a_module_relinked_inside_the_memory_but_outside_its_window_fails(self):
        problems = self.problems(self.moved)
        self.assertTrue(any("outside its window 0x30000..0x38000" in p for p in problems), problems)

    def test_an_import_off_the_allowlist_fails(self):
        problems = self.problems(self.extra)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("imports services.ClockNow, which its manifest does not list", problems[0])

    def test_a_file_that_is_not_a_module_fails(self):
        path = os.path.join(self.dir.name, "junk.wasm")
        with open(path, "wb") as f:
            f.write(b"not a module")
        self.assertIn("cannot read the module", self.problems(path)[0])

    def test_the_command_exits_by_the_verdict(self):
        def run(path):
            cmd = [sys.executable, os.path.join(wm.ROOT, "tools", "wasm_modules.py"), "check-module", path, "--name", "wind_meteors"]
            return subprocess.run(cmd, capture_output=True, text=True)
        stock, moved = run(BUILT), run(self.moved)
        self.assertEqual((stock.returncode, stock.stdout), (0, "wind_meteors: ok\n"))
        self.assertEqual(moved.returncode, 1)
        self.assertIn("outside its window", moved.stdout)

    def test_the_judge_refuses_a_bad_module_before_playing(self):
        import oraclegate

        out = os.path.join(self.dir.name, "oracle")
        for path, text in ((self.moved, "outside its window"), (self.extra, "services.ClockNow")):
            result = oraclegate.judge(oraclegate.Path(path), "wind_meteors", False, oraclegate.Path(self.dir.name) / "no-build",
                                      oraclegate.Path(out), None)
            self.assertEqual(result["verdict"], "refused")
            self.assertIn(text, result["message"])
            self.assertNotIn("scenarios", result)
            self.assertFalse(os.path.exists(os.path.join(out, "runtime")))

    def edited(self, name, change):
        text = subprocess.run([self.wasm_tools, "print", BUILT], capture_output=True, text=True, check=True).stdout
        changed = change(text)
        self.assertNotEqual(changed, text)
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(subprocess.run([self.wasm_tools, "parse", "-"], input=changed.encode(), capture_output=True, check=True).stdout)
        return path

    def test_an_export_of_an_imported_function_is_named(self):
        path = self.edited("imported-export.wasm", lambda t: t.replace('(export "UpdateWind" (func $export_UpdateWind))', '(export "UpdateWind" (func 0))'))
        problems = self.problems(path)
        self.assertTrue(any("exports UpdateWind as an imported function" in p for p in problems), problems)

    def test_a_module_without_names_passes(self):
        path = os.path.join(self.dir.name, "stripped.wasm")
        subprocess.run([self.wasm_tools, "strip", "-a", BUILT, "-o", path], check=True)
        self.assertNotIn(b"export_UpdateWind", open(path, "rb").read())
        self.assertEqual(self.problems(path), [])

    def test_a_module_without_an_element_segment_passes(self):
        with open(BUILT, "rb") as f:
            data = f.read()
        self.assertTrue(wm.parse_module(data)["elements"])
        text = subprocess.run([self.wasm_tools, "print", "-"], input=data, capture_output=True, check=True).stdout.decode()
        lines = [line for line in text.split("\n") if not line.lstrip().startswith("(elem ")]
        self.assertLess(len(lines), len(text.split("\n")))
        path = os.path.join(self.dir.name, "no-elem.wasm")
        with open(path, "wb") as f:
            f.write(subprocess.run([self.wasm_tools, "parse", "-"], input="\n".join(lines).encode(), capture_output=True, check=True).stdout)
        self.assertEqual(wm.parse_module(open(path, "rb").read())["elements"], [])
        self.assertEqual(self.problems(path), [])

    def unwrap(self, text, count):
        lines = text.split("\n")
        removed = 0
        i = 0
        while i < len(lines) and removed < count:
            if wm.wasm_nan.instruction(lines[i]) in wm.wasm_nan.WRAPPED:
                del lines[i + 1:i + 7]
                removed += 1
            i += 1
        return "\n".join(lines)

    def test_an_unwrapped_float_operation_is_refused_in_the_loaders_words(self):
        path = self.edited("unwrapped.wasm", lambda t: self.unwrap(t, 2))
        with open(path, "rb") as f:
            found = wm.wasm_nan.check(f.read(), self.wasm_tools)
        self.assertEqual(len(found), 2, found)
        self.assertRegex(found[0], r"^function \d+: f(32|64)\.\w+ is not wrapped$")
        self.assertEqual(self.problems(path), [f"wind_meteors: nan_unwrapped: {found[0]}"])

    def test_a_vector_float_operation_is_refused_in_the_loaders_words(self):
        vector = "(func (result v128) v128.const i32x4 0 0 0 0 v128.const i32x4 0 0 0 0 f32x4.mul)\n  (export "
        path = self.edited("vector.wasm", lambda t: t.replace("(export ", vector, 1))
        problems = self.problems(path)
        self.assertEqual(len(problems), 1, problems)
        self.assertRegex(problems[0], r"^wind_meteors: nan_unwrapped: function \d+: f32x4\.mul is a vector float operation$")

    def test_a_relaxed_simd_operation_is_refused_in_the_loaders_words(self):
        relaxed = "(func (result v128) v128.const i32x4 0 0 0 0 v128.const i32x4 0 0 0 0 i8x16.relaxed_swizzle)\n  (export "
        path = self.edited("relaxed.wasm", lambda t: t.replace("(export ", relaxed, 1))
        problems = self.problems(path)
        self.assertEqual(len(problems), 1, problems)
        self.assertRegex(problems[0], r"^wind_meteors: nan_unwrapped: function \d+: i8x16\.relaxed_swizzle is a relaxed SIMD operation$")

    def test_the_command_exits_1_on_an_unwrapped_module(self):
        path = self.edited("unwrapped-command.wasm", lambda t: self.unwrap(t, 1))
        cmd = [sys.executable, os.path.join(wm.ROOT, "tools", "wasm_modules.py"), "check-module", path, "--name", "wind_meteors"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"^wind_meteors: nan_unwrapped: function \d+: \S+ is not wrapped\n$")

    def test_exports_without_metering_are_refused(self):
        path = self.edited("unmetered.wasm", lambda t: t.replace("i64.sub", "i64.add"))
        problems = self.problems(path)
        self.assertTrue(any("metering surface: has no metering code" in p for p in problems), problems)


class ModuleWithoutPlaces(unittest.TestCase):
    GAME = wm.game_manifest()
    ENTRY = GAME["modules"][0]

    def info(self, **changes):
        return dict({"memory_min": 4, "table_min": 65, "stack_top": 0x30100, "elements": [], "segments": [(0x30000, 16)]}, **changes)

    def run_with(self, info):
        saved = wm.parse_module
        wm.parse_module = lambda data: info
        try:
            with tempfile.NamedTemporaryFile(suffix=".wasm") as f:
                return wm.check_module_file(self.GAME, self.ENTRY, f.name, "wasm-tools-is-not-reached")
        finally:
            wm.parse_module = saved

    def test_no_stack_pointer_has_its_own_message(self):
        problems = self.run_with(self.info(stack_top=None))
        self.assertEqual(len(problems), 1)
        self.assertIn("has no stack pointer", problems[0])

    def test_no_data_segment_has_its_own_message(self):
        problems = self.run_with(self.info(segments=[]))
        self.assertEqual(len(problems), 1)
        self.assertIn("has no data segment", problems[0])

    def test_a_section_past_the_end_is_named(self):
        with self.assertRaisesRegex(ValueError, "section 11 runs 6 bytes past the end"):
            wm.parse_module(b"\0asm\1\0\0\0" + bytes([11, 10, 0, 0, 0, 0]))


class CheckModuleExit(unittest.TestCase):
    def run_command(self, *args, env=None):
        cmd = [sys.executable, os.path.join(wm.ROOT, "tools", "wasm_modules.py"), "check-module", *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=env)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.module = os.path.join(self.dir.name, "m.wasm")
        with open(self.module, "wb") as f:
            f.write(b"\0asm\1\0\0\0")

    def tearDown(self):
        self.dir.cleanup()

    def test_an_unknown_subsystem_could_not_be_checked(self):
        r = self.run_command(self.module, "--name", "nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("the manifest has no module nope", r.stderr)

    def test_a_missing_wasm_tools_could_not_be_checked(self):
        r = self.run_command(self.module, "--name", "wind_meteors", env=dict(os.environ, WASM_TOOLS=os.path.join(self.dir.name, "none")))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")

    def test_a_missing_file_could_not_be_checked(self):
        self.assertEqual(self.run_command(os.path.join(self.dir.name, "none.wasm"), "--name", "wind_meteors").returncode, 2)

    def test_an_internal_exception_could_not_be_checked(self):
        def broken(*_args):
            raise RuntimeError("boom")
        saved = wm.check_module_file
        wm.check_module_file = broken
        try:
            code = wm.run_check_module(self.module, "wind_meteors")
        finally:
            wm.check_module_file = saved
        self.assertEqual(code, 2)


class GlueManifestTests(unittest.TestCase):
    """The manifest entry of every subsystem and the generic glue's tables (tools/wasm_glue.py)."""

    @classmethod
    def setUpClass(cls):
        import wasm_glue
        cls.glue = wasm_glue
        cls.game = wm.game_manifest()
        cls.schema = wasm_glue.Schema()
        cls.seams = wasm_glue.seams(cls.schema)
        cls.tables = open(wasm_glue.TABLES).read()

    def test_every_subsystem_has_an_entry(self):
        self.assertEqual([m["name"] for m in self.game["modules"]], [self.glue.ENGINE] + self.glue.MODULES + [self.glue.PRESENTATION])

    def test_every_load_data_slot_argument_is_annotated_or_listed(self):
        self.assertEqual(self.glue.load_data_mismatches(self.seams), [])

    def test_an_unannotated_load_data_slot_argument_is_refused(self):
        slot = next(s for s in self.seams["scripts"] if s.name == "CreateObjectState")
        saved = slot.schema_specs
        slot.schema_specs = [{"mode": "object", "kind": "Object3do"}]
        try:
            self.assertEqual(self.glue.load_data_mismatches(self.seams), [("scripts", "CreateObjectState", "model")])
        finally:
            slot.schema_specs = saved

    def test_a_listed_object_form_argument_is_passed_as_load_data(self):
        slot = next(s for s in self.seams["scripts"] if s.name == "ObjectStateSize")
        self.assertEqual(slot.specs[0], {"mode": "load", "load": "model"})
        self.assertIn("LoadAddress(model)", self.tables.split("GlueScriptsObjectStateSize(")[1].split("GlueCall")[0])

    def test_the_windows_and_table_ranges_do_not_meet(self):
        ranges = [(m["name"], m["data_base"], m["data_base"] + self.game["window"], m["table_base"], m["table_base"] + self.game["table_slots"])
                  for m in self.game["modules"]]
        self.assertEqual(wm.check_layout(self.game, [r[:3] for r in ranges]), [])
        tables = sorted(r[3:] for r in ranges)
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(tables, tables[1:])), tables)
        self.assertLessEqual(tables[-1][1], self.game["table_size"])

    def test_exports_and_engine_slots_are_the_header_in_order(self):
        for entry in self.game["modules"][1:-1]:
            header = [s.name for s in self.seams[entry["name"]]]
            self.assertEqual(entry["exports"], [n for n in header if n not in entry.get("engine", {})], entry["name"])
            self.assertTrue(set(entry.get("engine", {})) <= set(header), entry["name"])
            self.assertEqual(list(entry["slots"]), entry["exports"], entry["name"])

    def function_body(self, name):
        start = self.tables.index(name + "(")
        return self.tables[start:self.tables.index("\n}\n", start)]

    def test_hosted_init_and_shutdown_hand_the_region_to_the_engine_slots(self):
        for subsystem, (attach, detach) in self.glue.HOSTED_REGIONS.items():
            p = self.glue.pascal(subsystem)
            self.assertIn("    " + attach + ";", self.function_body(f"Glue{p}Init"), subsystem)
            body = self.function_body(f"Glue{p}Shutdown")
            self.assertIn("    " + detach + ";", body, subsystem)
            self.assertLess(body.index("GlueCall("), body.index("    " + detach), subsystem)

    def test_every_entry_with_engine_slots_and_a_region_hands_it_over_or_says_why_not(self):
        for entry in self.game["modules"][:-1]:
            if entry.get("engine") and self.glue.REGION_WORD in entry["data"]:
                name = entry["name"]
                self.assertTrue(name in self.glue.HOSTED_REGIONS or name in self.glue.REGION_NOT_STATIC, name)
                self.assertFalse(name in self.glue.HOSTED_REGIONS and name in self.glue.REGION_NOT_STATIC, name)

    def test_an_array_argument_is_copied_by_its_count_capped_at_its_max(self):
        found = 0
        for subsystem, slots in self.seams.items():
            for slot in slots:
                for (_, name), spec in zip(slot.params, slot.specs):
                    if spec.get("mode") != "array" or spec.get("dir") != "in":
                        continue
                    found += 1
                    body = self.function_body(f"Glue{self.glue.pascal(subsystem)}{slot.name}")
                    self.assertIn(f"if ({name}Count > {spec['max']}u)", body)
                    self.assertIn(f"{name}Count * sizeof({spec['elem']})", body)
                    self.assertNotIn(f"{name}, sizeof({spec['elem']}), 1)", body)
                    for member in spec["count"].values():
                        struct, field = member.split(".")
                        self.assertIn(f"((const {struct}*){spec['from']})->{field}", body)
        self.assertGreaterEqual(found, 1)

    def test_a_blocked_entry_names_its_reason_and_a_built_one_its_budgets(self):
        for entry in self.game["modules"]:
            if "blocked" in entry:
                self.assertTrue(entry["blocked"].strip(), entry["name"])
            else:
                self.assertIn("fuel_budget", entry)
                self.assertIn("size_budget", entry)
        self.assertEqual([m["name"] for m in wm.built_modules(self.game)], ["wind_meteors", "ai"])

    def test_the_region_modules_have_the_region_word(self):
        with_region = sorted(m["name"] for m in self.game["modules"] if "g_region" in m["data"])
        self.assertEqual(with_region, ["economy", "los_radar", "pathfinding", "players"])

    def test_the_host_routes_take_a_routed_kind_and_not_an_unrouted_one(self):
        self.assertIn("{SCHED_WIND_METEORS, 80},", self.tables)
        self.assertNotIn("{SCHED_WIND_METEORS, 132},", self.tables)
        self.assertIn("{SCHED_MAP, 132},", self.tables)

    def test_the_one_route_to_the_publishers_own_inbox_is_orders_command(self):
        import csv
        with open(os.path.join(wm.ROOT, "data", "routes.csv")) as f:
            own = [(r["publisher"], r["kind"]) for r in csv.DictReader(f) if r["publisher"] == r["subscriber"]]
        self.assertEqual(own, [("orders", "ORDERS_COMMAND")])

    def test_the_self_publish_fixtures_call_apply_inside_emit(self):
        for name, nested in (("orders_self_publish", False), ("orders_nested_refused", True)):
            wat = open(os.path.join(wm.ROOT, "tests", "wasm", "fixtures", name + ".wat")).read()
            recording = open(os.path.join(wm.ROOT, "tests", "wasm", "fixtures", name + ".txt")).read()
            self.assertIn('(import "services" "Emit"', wat)
            self.assertIn("i services.Emit (295,null,0,0,null,0,0,0,0,0,0) 44\n    c orders.Apply (295,", recording)
            self.assertEqual(wat.count("(call $publish)"), 2 if nested else 1, name)

    def test_the_pass_deliver_fixtures_call_apply_inside_the_import(self):
        for name, nested in (("units_pass_deliver", False), ("units_pass_nested_refused", True)):
            wat = open(os.path.join(wm.ROOT, "tests", "wasm", "fixtures", name + ".wat")).read()
            recording = open(os.path.join(wm.ROOT, "tests", "wasm", "fixtures", name + ".txt")).read()
            self.assertIn('(import "services" "SchedPassDeliver"', wat)
            self.assertIn("i services.SchedPassDeliver 2\n    c units.Apply (385,", recording)
            self.assertEqual(wat.count("(call $deliver (i32.const 2))"), 2 if nested else 1, name)

    def test_only_the_modules_whose_recordings_emit_publish_through_emit_from(self):
        emit_from = [m for m in self.glue.MODULES if f'{{"{m}", ' in self.tables
                     and re.search(r'k\w+Def = \{"%s",[^;]*, 0\};' % m, self.tables)]
        self.assertEqual(emit_from, ["wind_meteors", "features", "ai", "weapons", "targeting", "los_radar", "orders", "units", "players", "map", "scripts", "movement"])

    def test_the_scheduled_imports_call_the_wrappers(self):
        self.assertIn("ScheduleEconomyRequestGranted(unit, resources)", self.tables)
        self.assertIn("ScheduleMapCanBuildAt(unit, *cell, type, player)", self.tables)
        self.assertIn("ScheduleMapPickReclaimable(pos, range, energy, energyAmount, metal, metalAmount)", self.tables)

    def reclaim_pick_thunk(self):
        start = self.tables.index("const char* __cdecl GlueImportMapPickRandomReclaimableResourcesInRadius")
        return self.tables[start:self.tables.index("\n}\n", start)]

    def refusal(self, thunk, argument, what, size):
        return ('GlueRangeError("map.PickRandomReclaimableResourcesInRadius", "%s", %s, %s))\n        return error;'
                % (what, argument, size))

    def test_the_reclaim_pick_refuses_a_cell_address_that_is_zero_or_outside_memory(self):
        thunk = self.reclaim_pick_thunk()
        for slot in (2, 4):
            self.assertIn(self.refusal(thunk, "(unsigned)a[%d].i32" % slot, "argument %d is null or outside the module memory" % slot,
                                       "sizeof(unsigned)"), thunk)

    def test_the_reclaim_pick_refuses_a_cell_value_that_is_zero_or_leaves_no_room_for_a_vec3(self):
        thunk = self.reclaim_pick_thunk()
        for slot, name in ((2, "energy"), (4, "metal")):
            self.assertIn(self.refusal(thunk, "*%sCell" % name, "the cell of argument %d is null or points outside the module memory" % slot,
                                       "sizeof(Vec3)"), thunk)
            self.assertLess(thunk.index("*%sCell, sizeof(Vec3)" % name), thunk.index("%sTo = (Vec3*)GlueLinear" % name))
            self.assertNotIn("== 0 ? nullptr", thunk)

    def test_the_reclaim_pick_refuses_an_amount_address_that_is_zero_or_outside_memory(self):
        thunk = self.reclaim_pick_thunk()
        for slot in (3, 5):
            self.assertIn(self.refusal(thunk, "(unsigned)a[%d].i32" % slot, "argument %d is null or outside the module memory" % slot,
                                       "sizeof(float)"), thunk)

    def test_the_range_check_refuses_zero_and_an_address_whose_size_runs_past_the_memory(self):
        core = open(os.path.join(wm.ROOT, "src", "wasm", "module_glue.cpp")).read()
        start = core.index("const char* GlueRangeError(")
        body = core[start:core.index("\n}\n", start)]
        self.assertIn("if (address == 0)", body)
        self.assertIn("size > ModulesMemory()->size - address", body)

    def test_the_reclaim_pick_import_reads_its_out_pointers_as_cells_of_the_module(self):
        thunk = self.reclaim_pick_thunk()
        self.assertIn("Vec3* energyTo = (Vec3*)GlueLinear(*energyCell);", thunk)
        self.assertIn("Vec3** metal = &metalTo;", thunk)
        self.assertIn("*metalCell = address;", thunk)
        orders = next(m for m in self.game["modules"] if m["name"] == "orders")
        self.assertEqual(orders["imports"]["map"]["PickRandomReclaimableResourcesInRadius"],
                         [["linear", "int", "linear", "linear", "linear", "linear"], "int"])

    def test_a_module_whose_code_records_sim_events_imports_record_sim_event(self):
        callers = self.glue.sim_event_callers()
        self.assertTrue({"ai", "scripts", "economy", "features", "weapons"} <= callers, callers)
        for entry in self.game["modules"]:
            services = entry.get("imports", {}).get("services", {})
            self.assertEqual("RecordSimEvent" in services, entry["name"] in callers, entry["name"])

    def test_a_sim_effects_helper_alone_brings_the_import(self):
        args = (self.schema, self.seams, self.glue.service_names())
        self.assertIn("RecordSimEvent", self.glue.module_imports("pathfinding", *args, sim_events={"pathfinding"}).get("services", []))
        self.assertNotIn("RecordSimEvent", self.glue.module_imports("pathfinding", *args, sim_events=set()).get("services", []))

    def test_mission_setup_slots_may_call_the_tdf_services_of_the_three_files(self):
        tdf = {"TdfFile_Construct", "TdfFile_Destruct", "TdfFile_LoadFile", "TdfFile_SelectRecord", "TdfFile_SelectRecordAt", "TdfRecord_GetFieldString"}
        mission = next(m for m in self.game["modules"] if m["name"] == "mission")
        self.assertTrue(tdf <= set(mission["imports"]["services"]))
        self.assertEqual(set(self.glue.QUIET_IMPORTED["mission"]), tdf)
        self.assertTrue(tdf <= self.schema.quiet_services())
        args = (self.schema, self.seams, self.glue.service_names())
        self.assertTrue(tdf <= set(self.glue.module_imports("mission", *args).get("services", [])))

    def test_a_subsystem_with_a_load_slot_keeps_only_the_tdf_services_it_lists(self):
        args = (self.schema, self.seams, self.glue.service_names())
        saved = self.schema.data["annotations"]["subsystems"]["mission"]["slots"]["LoadCampaign"]
        self.schema.data["annotations"]["subsystems"]["mission"]["slots"]["LoadCampaign"] = dict(saved, load=True)
        try:
            kept = set(self.glue.module_imports("mission", *args).get("services", []))
        finally:
            self.schema.data["annotations"]["subsystems"]["mission"]["slots"]["LoadCampaign"] = saved
        self.assertIn("TdfFile_LoadFile", kept)
        self.assertIn("TdfRecord_GetFieldString", kept)
        players = set(self.glue.module_imports("players", *args).get("services", []))
        self.assertTrue({"TdfRecord_GetFieldInt", "TdfRecord_GetFieldString"} <= players)
        self.assertFalse(players & {"TdfFile_LoadFile", "TdfFile_SelectRecord"})

    def test_the_tables_and_manifest_are_current(self):
        manifest_text, tables_text = self.glue.build()
        self.assertEqual(manifest_text, open(wm.GAME_MODULES).read())
        self.assertEqual(tables_text, self.tables)

class ManifestDigestTests(unittest.TestCase):
    """The digest of the manifest the glue was generated from, which the loader and the gate compare with the runtime's (#1326)."""

    def test_the_digest_is_fnv1a_64_without_carriage_returns(self):
        self.assertEqual(wm.manifest_digest(b""), "cbf29ce484222325")
        self.assertEqual(wm.manifest_digest(b"a"), "af63dc4c8601ec8c")
        self.assertEqual(wm.manifest_digest(b"{\r\n}\r\n"), wm.manifest_digest(b"{\n}\n"))

    def test_the_glue_tables_embed_the_digest_of_the_game_manifest(self):
        import wasm_glue
        with open(wm.GAME_MODULES, "rb") as f:
            digest = wm.manifest_digest(f.read())
        with open(wasm_glue.TABLES, "rb") as f:
            self.assertEqual(wm.exe_manifest_digest(f.read()), digest)

    def runtime(self, directory, exe_digest, manifest):
        exe = os.path.join(directory, "TotalA.exe")
        with open(exe, "wb") as f:
            f.write(b"MZ\0" + (wm.MANIFEST_DIGEST_MARK + exe_digest.encode() if exe_digest else b"") + b"\0rest")
        if manifest is not None:
            with open(os.path.join(directory, "modules.json"), "wb") as f:
                f.write(manifest)
        return exe

    def test_an_empty_manifest_is_named_empty(self):
        with tempfile.TemporaryDirectory() as d:
            exe = self.runtime(d, wm.manifest_digest(b"{}\n"), b"")
            text = wm.runtime_mismatch(exe)
            self.assertIn("modules.json is empty", text)
            self.assertIn(wm.RUNTIME_FIX, text)

    def test_a_runtime_from_the_same_manifest_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(wm.runtime_mismatch(self.runtime(d, wm.manifest_digest(b"{}\n"), b"{}\n")))

    def test_a_changed_manifest_beside_the_exe_is_refused_with_the_fix(self):
        with tempfile.TemporaryDirectory() as d:
            exe = self.runtime(d, wm.manifest_digest(b"{}\n"), b'{"window": 1}\n')
            text = wm.runtime_mismatch(exe)
            self.assertIsNotNone(text)
            self.assertIn(os.path.join(d, "modules.json"), text)
            self.assertIn(exe, text)
            self.assertIn(wm.manifest_digest(b"{}\n"), text)
            self.assertIn(wm.RUNTIME_FIX, text)

    def test_an_exe_without_a_digest_or_a_build_without_a_manifest_is_not_judged(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(wm.runtime_mismatch(self.runtime(d, None, b"{}\n")))
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(wm.runtime_mismatch(self.runtime(d, wm.manifest_digest(b"{}\n"), None)))

    def test_the_gate_stops_before_it_plays_on_a_mismatched_runtime(self):
        with tempfile.TemporaryDirectory() as d:
            exe = self.runtime(d, wm.manifest_digest(b"{}\n"), b'{"window": 1}\n')
            r = subprocess.run([sys.executable, os.path.join(wm.ROOT, "tools", "reference.py"), "--check", "--tier", "--no-cache", "--no-lock", "--exe", exe],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("is not the manifest", r.stderr)
            self.assertIn(wm.RUNTIME_FIX, r.stderr)


MODERN_EXE = os.environ.get("BT_EXE") or os.path.join(wm.ROOT, "build", "modern", "TotalA.exe")
GAME_DIRS = [os.path.expanduser(p) for p in ("~/.ta", "~/.local/share/Steam/steamapps/common/Total Annihilation",
                                             "~/.steam/steam/steamapps/common/Total Annihilation")]
GAME_DIR = next((d for d in [os.environ.get("BT_GAME_DIR", "")] + GAME_DIRS if d and os.path.isdir(d)), None)
RESERVE_LAUNCHER = os.path.join(os.path.dirname(MODERN_EXE), "reserve_launcher.exe")


@unittest.skipUnless(os.path.isfile(MODERN_EXE) and shutil.which("wine") and GAME_DIR, "needs build/modern/TotalA.exe, wine and the game's DLLs (BT_GAME_DIR)")
class LoaderRefusalTests(unittest.TestCase):
    """The built exe stops with the message, before any module runs, when the modules.json beside it is not its manifest or the load data range is taken."""

    def play(self, manifest, launcher=()):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy2(MODERN_EXE, d)
            if launcher:
                shutil.copy2(RESERVE_LAUNCHER, d)
            for name in os.listdir(GAME_DIR):
                if name.lower().endswith(".dll"):
                    shutil.copy2(os.path.join(GAME_DIR, name), d)
            runtime = os.path.join(os.path.dirname(MODERN_EXE), "wasmtime_host.dll")
            if os.path.isfile(runtime):
                shutil.copy2(runtime, d)
            with open(os.path.join(d, "modules.json"), "wb") as f:
                f.write(manifest)
            env = dict(os.environ, WINEDEBUG="-all")
            return subprocess.run(["wine", *launcher, "TotalA.exe", "testmode"], cwd=d, capture_output=True, text=True, errors="replace",
                                  env=env, timeout=120)

    def test_the_exe_refuses_a_changed_manifest(self):
        with open(wm.GAME_MODULES, "rb") as f:
            manifest = f.read()
        r = self.play(manifest + b" ")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("is not the manifest", r.stderr)
        self.assertIn(wm.manifest_digest(manifest + b" "), r.stderr)
        self.assertIn(wm.RUNTIME_FIX, r.stderr)

    def test_the_exe_names_an_empty_manifest_empty(self):
        r = self.play(b"")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("modules.json is empty", r.stderr)
        self.assertIn(wm.RUNTIME_FIX, r.stderr)

    @unittest.skipUnless(os.path.isfile(RESERVE_LAUNCHER) and os.path.isfile(os.path.join(os.path.dirname(MODERN_EXE), "wasmtime_host.dll")),
                         "needs build/modern/reserve_launcher.exe and the WASM runtime (cmake --build build/modern, then --target wasm_runtime)")
    def test_the_exe_refuses_a_taken_load_data_range(self):
        with open(wm.GAME_MODULES, "rb") as f:
            manifest = f.read()
        low, size = json.loads(manifest)["load_data"]
        taken = low + size // 2
        r = self.play(manifest, ("reserve_launcher.exe", hex(taken), "0x10000"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(f"the load data range {low:#x} to {low + size:#x} is taken", r.stderr)


def entry_wat(entry, extra_imports="", extra_exports="", skip=None, optional=()):
    """The text of a module that imports and exports exactly what an entry lists, and the optional imports named, each function with the entry's signature."""
    def signature(kinds, result):
        params = "".join(f" (param {wm.kind_wasm(k)})" for k in kinds)
        return params + ("" if result == "void" else f" (result {wm.kind_wasm(result)})")

    lines = ["(module", '  (import "env" "memory" (memory 1))', '  (import "env" "__indirect_function_table" (table 0 funcref))']
    for group, calls in entry["imports"].items():
        for name, (kinds, result) in calls.items():
            if (group, name) != skip:
                lines.append(f'  (import "{group}" "{name}" (func{signature(kinds, result)}))')
    for group, name in optional:
        kinds, result = entry["optional_imports"][group][name]
        lines.append(f'  (import "{group}" "{name}" (func{signature(kinds, result)}))')
    lines.append(extra_imports)
    lines.append(f'  (global (mut i32) (i32.const {entry["data_base"] + 4096}))')
    lines.append(f'  (data (i32.const {entry["data_base"]}) "\\00")')
    for name, (kinds, result) in entry["slots"].items():
        body = "" if result == "void" else f" ({wm.kind_wasm(result)}.const 0)"
        lines.append(f'  (func (export "{name}"){signature(kinds, result)}{body})')
    for index, name in enumerate(entry["data"]):
        lines.append(f'  (global (export "{name}") i32 (i32.const {entry["data_base"] + 16 + 4 * index}))')
    lines.append(extra_exports)
    return "\n".join(lines) + "\n)\n"


class PresentationRowTests(unittest.TestCase):
    """The presentation entry of the game manifest (docs/module-abi.md, section 17) and what check-module judges against it."""

    @classmethod
    def setUpClass(cls):
        import wasm_glue
        cls.glue = wasm_glue
        cls.game = wm.game_manifest()
        cls.entry = next(m for m in cls.game["modules"] if m["name"] == "presentation")

    def test_the_row_is_the_sixteenth_window_and_table_range(self):
        self.assertEqual(self.entry["data_base"], 0x30000 + 15 * self.game["window"])
        self.assertEqual(self.entry["table_base"], 48 + 15 * self.game["table_slots"])
        self.assertEqual(self.game["table_size"], self.entry["table_base"] + self.game["table_slots"])

    def test_the_entry_exports_the_entries_of_the_header_with_their_kinds(self):
        self.assertEqual(self.entry["exports"], ["Load", "Frame", "Shutdown"])
        self.assertEqual(self.entry["slots"], {"Load": [["linear"], "int"], "Frame": [["linear"], "int"], "Shutdown": [[], "void"]})
        self.assertEqual(self.entry["data"], [])

    def test_the_entry_has_no_sim_seam_outbox_services_or_budgets(self):
        self.assertTrue(wm.is_blocked(self.entry))
        for key in ("publishes", "engine", "fuel_budget", "size_budget"):
            self.assertNotIn(key, self.entry)
        self.assertNotIn("services", self.entry["imports"])
        self.assertNotIn("presentation", [m["name"] for m in wm.built_modules(self.game)])
        tables = open(self.glue.TABLES).read()
        self.assertNotIn("Presentation", tables)
        self.assertNotIn("SCHED_PRESENTATION", tables)

    def test_the_imports_are_every_call_of_the_five_structs_and_the_read_calls_of_the_files_seam(self):
        imports = self.entry["imports"]
        self.assertEqual(list(imports), ["display", "sound", "interface", "commands", "music", "files"])
        for group, struct in self.glue.PRESENTATION_GROUPS.items():
            self.assertEqual(list(imports[group]), [s[0] for s in self.glue.seam_slots("presentation.h", struct)], group)
        self.assertEqual((len(imports["display"]), len(imports["sound"]), len(imports["interface"])), (41, 8, 12))
        self.assertEqual(imports["commands"], {"Send": [["linear", "int"], "void"]})
        self.assertEqual(imports["interface"]["StartMatch"], [["linear"], "int"])
        self.assertEqual(imports["interface"]["LeaveMatch"], [[], "void"])
        self.assertEqual(imports["interface"]["GraphicsRuntimeTooOld"], [[], "int"])
        self.assertEqual(imports["music"], {"TrackCount": [[], "int"], "Playing": [[], "int"], "SetCategory": [["int", "int"], "void"],
                                            "PlayTrack": [["int"], "void"], "StartNarration": [["linear"], "void"],
                                            "StopMusic": [[], "void"], "PauseMusic": [[], "void"], "ResumeMusic": [[], "void"],
                                            "SetMusicVolume": [["int"], "void"]})
        files = [s[0] for s in self.glue.seam_slots("files.h", "FilesSeam")]
        self.assertEqual(list(imports["files"]), [n for n in files if n in self.glue.PRESENTATION_FILES])
        self.assertEqual(len(imports["files"]), 13)
        for written in ("Create", "OpenAppend", "Write", "WriteBuffer", "Remove", "Rename", "Load", "LoadOpenFile", "AddArchive"):
            self.assertNotIn(written, imports["files"])
        self.assertEqual(imports["files"]["OpenRead"], [["linear"], "handle"])
        self.assertEqual(imports["files"]["Read"], [["handle", "linear", "int"], "int"])

    def test_the_majors_are_the_headers_and_name_the_view_it_reads(self):
        majors = wm.header_majors()
        self.assertEqual(self.entry["majors"], {name: majors[name] for name in
                                                ["presentation", "display", "sound", "interface", "commands", "music", "files", "view"]})
        self.assertEqual(wm.check_majors(self.game, majors), [])

    def imports_and_exports(self, entry):
        imports = [("env", "memory"), ("env", "__indirect_function_table")]
        imports += [(group, name) for group, calls in entry["imports"].items() for name in calls]
        return imports, entry["exports"] + entry["data"] + list(wm.wasm_fuel.EXPORTS)

    def test_exactly_the_listed_imports_and_exports_pass(self):
        imports, exports = self.imports_and_exports(self.entry)
        self.assertEqual(wm.check_interface("presentation", imports, exports, wm.interface_spec(self.entry)), [])

    def test_anything_else_is_refused(self):
        imports, exports = self.imports_and_exports(self.entry)
        spec = wm.interface_spec(self.entry)
        for extra in (("services", "Emit"), ("files", "Write"), ("files", "Load"), ("display", "Flip"), ("env", "now")):
            problems = wm.check_interface("presentation", imports + [extra], exports, spec)
            self.assertEqual(len(problems), 1, extra)
            self.assertIn("%s.%s, which its manifest does not list" % extra, problems[0])
        for gone in (("display", "Shard"), ("files", "OpenRead"), ("commands", "Send"), ("interface", "Console")):
            problems = wm.check_interface("presentation", [i for i in imports if i != gone], exports, spec)
            self.assertEqual(len(problems), 1, gone)
            self.assertIn("lists %s.%s, which the module does not import" % gone, problems[0])
        self.assertTrue(wm.check_interface("presentation", imports, exports + ["Update"], spec))
        self.assertTrue(wm.check_interface("presentation", imports, exports[1:], spec))

    def test_check_module_judges_a_built_module_against_the_row(self):
        try:
            wasm_tools = wm.find_wasm_tools(self.game["tools"]["wasm-tools"])
        except SystemExit:
            self.skipTest("needs wasm-tools")

        def judge(**kwargs):
            wat = entry_wat(self.entry, **kwargs)
            built = subprocess.run([wasm_tools, "parse", "-"], input=wat.encode(), capture_output=True, check=True).stdout
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "presentation.wasm")
                with open(path, "wb") as f:
                    f.write(wm.wasm_fuel.instrument(built, wasm_tools))
                return wm.check_module_file(self.game, self.entry, path, wasm_tools)

        self.assertEqual(judge(), [])
        problems = judge(extra_imports='  (import "services" "ClockNow" (func (result i32)))')
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("imports services.ClockNow, which its manifest does not list", problems[0])
        problems = judge(extra_imports='  (import "files" "Write" (func (param i32 i32 i32) (result i32)))')
        self.assertTrue(any("imports files.Write" in p for p in problems), problems)
        problems = judge(skip=("files", "Seek"))
        self.assertTrue(any("lists files.Seek, which the module does not import" in p for p in problems), problems)
        problems = judge(extra_exports='  (func (export "Update"))')
        self.assertTrue(any("exports differ from the manifest" in p for p in problems), problems)


class EngineRowTests(unittest.TestCase):
    """The engine entry of the game manifest (docs/module-abi.md, section 19) and what check-module judges against it."""

    @classmethod
    def setUpClass(cls):
        import wasm_glue
        cls.glue = wasm_glue
        cls.game = wm.game_manifest()
        cls.entry = cls.game["modules"][0]

    def test_the_row_is_the_first_below_wind_meteors(self):
        self.assertEqual(self.entry["name"], "engine")
        self.assertEqual((self.entry["data_base"], self.entry["table_base"]), (0x28000, 16))
        wind = next(m for m in self.game["modules"] if m["name"] == "wind_meteors")
        self.assertEqual((wind["data_base"], wind["table_base"]), (self.entry["data_base"] + self.game["window"], 16 + self.game["table_slots"]))
        self.assertEqual(self.game["table_size"], 560)

    def test_the_slots_fill_the_table_range_and_answer_the_imports_with_their_kinds(self):
        network = list(self.game["signatures"]["network"])
        ranged = self.entry["exports"][:self.game["table_slots"]]
        self.assertEqual(ranged, self.glue.ENGINE_SERVICES + [s[0] for s in self.glue.seam_slots("network.h", "NetworkSeam")]
                         + ["LoadBegin", "LoadEnd"])
        self.assertEqual(sorted(self.entry["exports"][8:30]), sorted(network))
        for name in self.glue.ENGINE_SERVICES:
            self.assertEqual(self.entry["slots"][name], self.game["signatures"]["services"][name], name)
        for name in network:
            self.assertEqual(self.entry["slots"][name], self.game["signatures"]["network"][name], name)
        self.assertNotIn("SimAllocTagged", self.entry["exports"])
        self.assertEqual(self.entry["slots"]["LoadBegin"], [["int"], "void"])
        self.assertEqual(self.entry["slots"]["LoadEnd"], [["int"], "void"])

    def test_it_imports_engine_host_and_two_files_calls_and_is_never_loaded(self):
        self.assertEqual(self.entry["imports"], {"engine_host": {"Fail": [["linear", "int"], "void"], "Log": [["linear", "int"], "void"],
                                                                 "TestMode": [[], "int"]},
                                                 "files": {"LengthByName": [["linear"], "int"], "ReadAt": [["linear", "linear", "int", "int"], "linear"]}})
        self.assertEqual(self.entry["data"], ["g_game", "g_simGlobals", "g_blockBase"])
        self.assertTrue(wm.is_blocked(self.entry))
        for key in ("publishes", "engine", "fuel_budget", "size_budget", "optional_imports"):
            self.assertNotIn(key, self.entry)
        with tempfile.TemporaryDirectory() as directory:
            open(os.path.join(directory, "engine.wasm"), "wb").close()
            self.assertNotIn("engine", [m["name"] for m in wm.loaded_modules(self.game, directory)])
            self.assertNotIn("engine", wm.cleanroom_loaded(self.game, directory))
        tables = open(self.glue.TABLES).read()
        self.assertNotIn("GlueEngine", tables)

    def test_the_majors_are_the_engine_header(self):
        majors = wm.header_majors()
        self.assertEqual(self.entry["majors"], {"engine": majors["engine"], "engine_host": majors["engine"], "files": majors["files"],
                                                "econworld": majors["economy"], "pathworld": majors["pathfinding"]})
        self.assertEqual(wm.check_majors(self.game, majors), [])

    def test_the_parser_slots_come_last_with_a_record_as_its_address(self):
        services = self.game["signatures"]["services"]
        parsers = self.entry["exports"][self.game["table_slots"] + 26:-2]
        self.assertEqual(parsers, self.glue.ENGINE_PARSERS)
        self.assertEqual(self.entry["exports"][-2:], self.glue.ENGINE_SETUP_SLOTS)
        self.assertEqual(self.entry["slots"]["Setup"], [["linear", "int", "int"], "int"])
        self.assertEqual(self.entry["slots"]["Next"], [["linear", "int"], "int"])
        self.assertEqual(len(self.entry["exports"]), 73)
        for name in parsers:
            args, result = services[name]
            self.assertEqual(self.entry["slots"][name], [["linear" if a == "handle" else a for a in args], result], name)
        for name in ("TdfRecord_GetFieldInt", "TdfRecord_GetFieldDouble", "TdfRecord_GetFieldString"):
            self.assertEqual(services[name][0][0], "handle", name)
            self.assertEqual(self.entry["slots"][name][0][0], "linear", name)
        for name in ("HapiBank_OpenAccount", "HapiBank_SetIntegerItem", "HapiBank_GetIntegerItem", "FatalError", "Emit"):
            self.assertNotIn(name, self.entry["exports"])

    def test_the_world_view_slots_follow_the_range_and_answer_both_groups(self):
        econ = self.game["signatures"]["econworld"]
        path = self.game["signatures"]["pathworld"]
        world = self.entry["exports"][self.game["table_slots"]:self.game["table_slots"] + 26]
        self.assertEqual(world, [n for n in econ if n != "Emit"] + [n for n in path if n not in econ and n not in ("BeginSearch", "EndSearch")])
        self.assertEqual(len(world), 26)
        for name in world:
            for group in (econ, path):
                if name in group:
                    self.assertEqual(self.entry["slots"][name], group[name], name)
        for name in ("Tick", "FirstUnit", "LastUnit", "NextUnit"):
            self.assertEqual(econ[name], path[name], name)
            self.assertEqual(world.count(name), 1, name)
        for name in ("Emit", "BeginSearch", "EndSearch"):
            self.assertNotIn(name, self.entry["exports"])

    def test_check_module_judges_a_built_module_against_the_row(self):
        try:
            wasm_tools = wm.find_wasm_tools(self.game["tools"]["wasm-tools"])
        except SystemExit:
            self.skipTest("needs wasm-tools")

        def judge(**kwargs):
            built = subprocess.run([wasm_tools, "parse", "-"], input=entry_wat(self.entry, **kwargs).encode(), capture_output=True, check=True).stdout
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "engine.wasm")
                with open(path, "wb") as f:
                    f.write(wm.wasm_fuel.instrument(built, wasm_tools))
                return wm.check_module_file(self.game, self.entry, path, wasm_tools)

        self.assertEqual(judge(), [])
        problems = judge(extra_imports='  (import "files" "FindFirst" (func (param i32 i32 i32 i32) (result i32)))')
        self.assertTrue(any("imports files.FindFirst, which its manifest does not list" in p for p in problems), problems)
        problems = judge(skip=("files", "ReadAt"))
        self.assertTrue(any("lists files.ReadAt, which the module does not import" in p for p in problems), problems)
        problems = judge(skip=("engine_host", "Log"))
        self.assertTrue(any("lists engine_host.Log, which the module does not import" in p for p in problems), problems)


OPTIONAL_SPEC = dict(SPEC, optional_imports={"mission": {"GetMissionParams": [["linear"], "void"]}})


class OptionalImportTests(unittest.TestCase):
    """An entry's optional_imports (docs/module-abi.md, 9.1): calls a module may import or not, and scripts' GetMissionParams (ozgb/btm#285)."""

    @classmethod
    def setUpClass(cls):
        cls.game = wm.game_manifest()
        cls.entry = next(m for m in cls.game["modules"] if m["name"] == "scripts")

    def test_a_module_passes_with_or_without_an_optional_import(self):
        self.assertEqual(wm.check_interface("m", GOOD_IMPORTS, GOOD_EXPORTS, OPTIONAL_SPEC), [])
        self.assertEqual(wm.check_interface("m", GOOD_IMPORTS + [("mission", "GetMissionParams")], GOOD_EXPORTS, OPTIONAL_SPEC), [])

    def test_an_import_neither_listed_nor_optional_still_fails(self):
        problems = wm.check_interface("m", GOOD_IMPORTS + [("mission", "GetMissionIndex")], GOOD_EXPORTS, OPTIONAL_SPEC)
        self.assertEqual(problems, ["m: imports mission.GetMissionIndex, which its manifest does not list"])
        self.assertTrue(wm.check_interface("m", GOOD_IMPORTS + [("mission", "GetMissionParams")], GOOD_EXPORTS, SPEC))

    def test_a_listed_import_is_still_required(self):
        problems = wm.check_interface("m", GOOD_IMPORTS[:3], GOOD_EXPORTS, OPTIONAL_SPEC)
        self.assertEqual(problems, ["m: the manifest lists services.RandomInt, which the module does not import"])

    def test_a_name_under_both_lists_fails(self):
        spec = dict(OPTIONAL_SPEC, optional_imports={"services": {"RandomInt": [[], "int"]}})
        problems = wm.check_interface("m", GOOD_IMPORTS, GOOD_EXPORTS, spec)
        self.assertIn("m: the manifest lists services.RandomInt under both imports and optional_imports", problems)

    def test_an_optional_import_has_its_kinds_checked_when_imported(self):
        spec = dict(SPEC_KINDS, optional_imports={"mission": {"GetMissionParams": [["f32"], "void"]}})
        details = dict(DETAILS, imports={**DETAILS["imports"], ("mission", "GetMissionParams"): (["i32"], "void")})
        imports = KIND_IMPORTS + [("mission", "GetMissionParams")]
        problems = wm.check_interface("m", imports, GOOD_EXPORTS, spec, details)
        self.assertEqual(problems, ["m: mission.GetMissionParams: parameter 0 is 'f32' in the manifest and i32 in wasm"])

    def test_an_optional_group_needs_a_major_and_a_signature(self):
        entry = {"name": "m", "interface": "scripts", "majors": {"scripts": 4}, "slots": {}, "imports": {},
                 "optional_imports": {"mission": {"GetMissionParams": [["linear"], "void"]}}}
        self.assertEqual(wm.module_interfaces(entry), ["scripts", "mission"])
        majors = {"scripts": 4, "mission": 2}
        game = {"majors": majors, "signatures": {"mission": {"GetMissionParams": [["linear"], "void"]}}, "modules": [entry]}
        self.assertEqual(wm.check_majors(game, majors), ["m: no major for mission, an interface it uses"])
        entry["majors"]["mission"] = 2
        self.assertEqual(wm.check_majors(game, majors), [])
        game["signatures"]["mission"]["GetMissionParams"] = [["int"], "void"]
        self.assertTrue(any("mission.GetMissionParams is" in p for p in wm.check_majors(game, majors)))

    def test_scripts_may_import_get_mission_params(self):
        self.assertEqual(self.entry["optional_imports"], {"mission": {"GetMissionParams": [["linear"], "void"]}})
        self.assertNotIn("mission", self.entry["imports"])
        self.assertEqual(self.entry["majors"]["mission"], wm.header_majors()["mission"])
        self.assertEqual([m["name"] for m in self.game["modules"] if "optional_imports" in m], ["scripts"])

    def test_check_module_accepts_scripts_with_or_without_get_mission_params(self):
        try:
            wasm_tools = wm.find_wasm_tools(self.game["tools"]["wasm-tools"])
        except SystemExit:
            self.skipTest("needs wasm-tools")

        def judge(**kwargs):
            built = subprocess.run([wasm_tools, "parse", "-"], input=entry_wat(self.entry, **kwargs).encode(), capture_output=True, check=True).stdout
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "scripts.wasm")
                with open(path, "wb") as f:
                    f.write(wm.wasm_fuel.instrument(built, wasm_tools))
                return wm.check_module_file(self.game, self.entry, path, wasm_tools)

        self.assertEqual(judge(), [])
        self.assertEqual(judge(optional=[("mission", "GetMissionParams")]), [])
        problems = judge(extra_imports='  (import "mission" "GetMissionIndex" (func (result i32)))')
        self.assertEqual(problems, ["scripts: imports mission.GetMissionIndex, which its manifest does not list"])


class CountedOutBufferTests(unittest.TestCase):
    """A slot that reports how much of an out buffer it wrote must not copy the rest back over the caller's bytes."""

    @classmethod
    def setUpClass(cls):
        import wasm_glue
        cls.tables = wasm_glue.build()[1]

    def thunk(self, name):
        start = self.tables.index(" " + name + "(")
        return self.tables[start:self.tables.index("\n}\n", start)]

    def test_unit_lists_copy_back_the_returned_count(self):
        for name in ("GlueLosRadarGetVisibleEnemiesInRadius", "GlueLosRadarGetSeenUnitsInRadius", "GlueUnitsGetFactoriesInRadius"):
            body = self.thunk(name)
            self.assertIn("GlueOut((void*)out, outAt, GlueCount(slotArgs[0].i32, capacity) * sizeof(Ref<Unit>));", body, name)
            self.assertNotIn("(unsigned)(capacity) * sizeof(Ref<Unit>));\n    GlueScratchRelease", body, name)

    def test_unit_ids_and_poll_payload_copy_back_the_result(self):
        self.assertIn("GlueOut((void*)ids, idsAt, GlueCount(slotArgs[0].i32, capacity) * 2);", self.thunk("GlueMapUnitsInRange"))
        self.assertIn("GlueOut((void*)out, outAt, GlueCount(slotArgs[0].i32, size));", self.thunk("GluePathfindingPoll"))

    def test_count_is_clamped(self):
        self.assertIn("return result < 0 ? 0u : result > limit ? (unsigned)limit : (unsigned)result;", self.tables)


class ModuleStoredLoadAddressTests(unittest.TestCase):
    """A save-class slot runs natively on state a clean-room module wrote, so it converts the load addresses the module stored."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(wm.ROOT, "src", "scripts", "cob.cpp")) as f:
            cls.source = f.read()

    def function(self, header):
        start = self.source.index(header)
        end = self.source.index("\n}\n", start)
        return self.source[start:end]

    def test_the_save_and_load_of_a_script_read_the_table_through_its_native_address(self):
        for header in ("void CobScript::SaveScriptState(", "int CobScript::LoadScriptState("):
            body = self.function(header)
            self.assertIn("LoadNativeIfLoadData((unsigned)table)", body, header)
            self.assertNotIn("table->", body, header)

    def test_the_native_readers_of_a_script_table_convert_its_load_address(self):
        for path, header, raw in (
            ("src/scripts/scripts_state.cpp", "static void WriteScript(", "script->table;"),
            ("src/harness/harness.cpp", "static void VisitScript(", "ReadU32At((unsigned)script, SCRIPT_TABLE);"),
            ("src/harness/view_fill.cpp", "static void FillPieces(", "R32(script, SCRIPT_TABLE);"),
        ):
            with open(os.path.join(wm.ROOT, *path.split("/"))) as f:
                source = f.read()
            start = source.index(header)
            body = source[start:source.index("\n}\n", start)]
            self.assertIn("LoadNativeIfLoadData(", body, path)
            self.assertNotIn("= " + raw, body, path)


if __name__ == "__main__":
    unittest.main()
