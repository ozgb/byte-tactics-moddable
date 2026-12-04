"""Tests for coverage.py, on a hand-written llvm-cov export and subsystems rows.

    uv run tools/test_coverage.py
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import coupling
import coverage as cov

ROOT = cov.ROOT


def path(rel: str) -> str:
    return str(ROOT / rel)


def region(first, col, last, end_col, count, file_id=0, kind=0):
    return [first, col, last, end_col, count, file_id, 0, kind]


def entry(name, rel, count, regions, branches=()):
    return {"name": name, "filenames": [path(rel)], "count": count, "regions": regions, "branches": list(branches)}


EXPORT = {"data": [{"functions": [
    entry("?Reset@UnitResources@@QAEXXZ", "src/game/economy.cpp", 4, [
        region(10, 1, 14, 2, 4), region(12, 5, 12, 20, 0)], [[11, 5, 11, 9, 3, 0, 0, 9, 4]]),
    entry("?Never@@YAXXZ", "src/game/economy.cpp", 0, [region(20, 1, 21, 2, 0)], [[20, 3, 20, 7, 0, 0, 0, 0, 4]]),
    entry("?Moved@@YAXXZ", "src/other/elsewhere.cpp", 2, [region(1, 1, 2, 2, 2)]),
    entry("?Lost@@YAXXZ", "src/other/lost.cpp", 1, [region(1, 1, 1, 9, 1)]),
    entry("?Host@@YAXXZ", "src/harness/run.cpp", 1, [region(1, 1, 1, 9, 1)]),
    {"name": "?Runtime@@YAXXZ", "filenames": ["/usr/lib/llvm/profile.c"], "count": 1, "regions": [], "branches": []},
    entry("?Move@Unit@@QAEXXZ", "src/units/unit.cpp", 0, [region(5, 1, 6, 2, 0)]),
    entry("?Move@Unit@@QAEXH@Z", "src/units/unit.cpp", 7, [region(8, 1, 9, 2, 7)]),
]}]}

KEY = {("src/game/economy.cpp", "UnitResources::Reset"): "economy",
       ("src/game/economy.cpp", "Never"): "economy",
       ("src/units/unit.cpp", "Unit::Move"): "units",
       ("src/units/other.cpp", "Moved"): "units"}
NAME = {"UnitResources::Reset": {"economy"}, "Never": {"economy"}, "Unit::Move": {"units"}, "Moved": {"units"}}


class Coverage(unittest.TestCase):
    def setUp(self):
        self.totals, self.excluded, self.unassigned = cov.summarize(EXPORT, KEY, NAME)

    def test_assignment_by_file_and_name(self):
        self.assertEqual(self.totals["economy"].functions, 2)
        self.assertEqual(self.totals["units"].functions, 3)

    def test_name_alone_when_the_file_has_no_row(self):
        self.assertIn("units", self.totals)
        fn = cov.parse_function(EXPORT["data"][0]["functions"][2])
        self.assertEqual(cov.subsystem_of(fn, KEY, NAME), "units")

    def test_unlisted_function_takes_the_rule_of_its_file(self):
        self.assertEqual(self.unassigned, 0)
        self.assertEqual(self.totals["game"].functions, 1)
        fn = cov.Function("Unlisted", "src/ai/pathfind.cpp", True, 0, 0, 0, 0)
        self.assertEqual(cov.subsystem_of(fn, KEY, NAME), "pathfinding")

    def test_state_files_without_a_row(self):
        for file in ("interfaces/ref.h", "src/state/sim_allocator.h", "src/state/block.cpp"):
            fn = cov.Function("Ref::operator?C", file, True, 0, 0, 0, 0)
            self.assertEqual(cov.subsystem_of(fn, KEY, NAME), "state")

    def test_plain_names_of_special_members(self):
        self.assertEqual(cov.plain_name("??0Pathfinder@@QAE@XZ"), "Pathfinder::Pathfinder")
        self.assertEqual(cov.plain_name("??1TdfRecord@@QAE@XZ"), "TdfRecord::~TdfRecord")
        self.assertEqual(cov.plain_name("??C?$Ref@VMission@@@@QBEPAVMission@@XZ"), "Ref::operator?C")
        self.assertEqual(cov.plain_name("??HVec3@@QBE?AV0@ABV0@@Z"), "Vec3::operator?H")
        self.assertEqual(cov.plain_name("?Reset@UnitResources@@QAEXXZ"), "UnitResources::Reset")

    def test_constructor_matched_after_renaming(self):
        export = {"data": [{"functions": [entry("??0Pathfinder@@QAE@XZ", "src/ai/pathfind.cpp", 1, [region(1, 1, 2, 2, 1)])]}]}
        key = {("src/ai/pathfind.cpp", "Pathfinder::Pathfinder"): "units"}
        totals, _, unassigned = cov.summarize(export, key, {})
        self.assertEqual(list(totals), ["units"])
        self.assertEqual(unassigned, 0)

    def test_exclusions(self):
        self.assertEqual(self.excluded, 2)
        self.assertIsNone(cov.repo_path("/usr/lib/llvm/profile.c"))
        self.assertIsNone(cov.repo_path(path("src/harness/run.cpp")))
        self.assertEqual(cov.repo_path(path("src/game/economy.cpp")), "src/game/economy.cpp")

    def test_sums(self):
        t = self.totals["economy"]
        self.assertEqual((t.functions, t.functions_entered), (2, 1))
        self.assertEqual((t.lines, t.lines_hit), (7, 5))
        self.assertEqual((t.branches, t.branches_covered), (4, 1))

    def test_branch_of_another_file_is_left_out(self):
        function = entry("?Reset@UnitResources@@QAEXXZ", "src/game/economy.cpp", 1, [region(1, 1, 2, 2, 1)],
                         [[1, 1, 1, 2, 1, 1, 3, 0, 4], [1, 3, 1, 4, 1, 0, 0, 3, 4]])
        self.assertEqual(cov.parse_function(function).branch_sides, {(1, 3, 1, 4): (True, False)})

    def test_line_counts_take_the_larger_count(self):
        counts = cov.region_lines([region(10, 1, 14, 2, 4), region(12, 5, 12, 20, 0)], {0})
        self.assertEqual(counts, {10: 4, 11: 4, 12: 4, 13: 4, 14: 4})

    def test_skipped_region_lines_are_not_code(self):
        regions = [region(1, 1, 9, 2, 4), region(3, 1, 5, 7, 0, kind=2)]
        self.assertEqual(cov.region_lines(regions, {0}), {1: 4, 2: 4, 6: 4, 7: 4, 8: 4, 9: 4})
        self.assertEqual(cov.region_lines(regions + [region(5, 8, 5, 12, 4)], {0}), {1: 4, 2: 4, 5: 4, 6: 4, 7: 4, 8: 4, 9: 4})
        self.assertEqual(cov.region_lines([region(1, 1, 9, 2, 4), region(3, 1, 5, 7, 0, 1, 2)], {0}), cov.region_lines([region(1, 1, 9, 2, 4)], {0}))

    def test_rare_branch_on_one_line_of_an_executed_body(self):
        counts = cov.region_lines([region(1, 1, 5, 2, 4), region(3, 5, 3, 20, 0)], {0})
        self.assertEqual(counts[3], 4)
        counts = cov.region_lines([region(1, 1, 5, 2, 0), region(3, 5, 3, 20, 2)], {0})
        self.assertEqual(counts[3], 2)

    def test_never_entered(self):
        self.assertEqual(self.totals["economy"].never_entered, [("Never", "src/game/economy.cpp", "?Never@@YAXXZ")])
        self.assertEqual(self.totals["units"].never_entered,
                         [("Unit::Move", "src/units/unit.cpp", "?Move@Unit@@QAEXXZ")])

    def test_overloads_count_separately(self):
        self.assertEqual(self.totals["units"].functions_entered, 2)
        self.assertEqual(self.totals["units"].functions, 3)

    def test_csv_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv(self.totals, out)
            lines = out.read_text().splitlines()
            self.assertEqual(lines[0], ",".join(cov.COLUMNS))
            self.assertEqual(lines[1], "economy,*,,2,1,7,5,4,1,,0,")
            self.assertEqual(lines[2], "economy,Never,src/game/economy.cpp,1,0,0,0,0,0,?Never@@YAXXZ,0,")
            back = cov.read_csv(out)
        self.assertEqual(back.keys(), self.totals.keys())
        for name, t in self.totals.items():
            self.assertEqual(back[name], t)

    def test_check_detects_a_fall(self):
        worse = cov.summarize(EXPORT, KEY, NAME)[0]
        worse["economy"].lines_hit -= 1
        worse["units"].functions_entered -= 1
        worse["economy"].branches += 2
        falls, notes = cov.compare(self.totals, worse)
        self.assertEqual(len(falls), 3)
        self.assertTrue(any(f.startswith("economy lines") for f in falls))
        self.assertTrue(any(f.startswith("units functions") for f in falls))
        self.assertTrue(any(f.startswith("economy branches") for f in falls))
        self.assertEqual(notes, [])

    def test_check_allows_a_rise_and_new_subsystems(self):
        better = cov.summarize(EXPORT, KEY, NAME)[0]
        better["economy"].lines_hit += 1
        better["extra"] = cov.Totals(functions=1)
        falls, notes = cov.compare(self.totals, better)
        self.assertEqual(falls, [])
        self.assertEqual(len(notes), 2)

    def test_check_fails_a_vanished_subsystem(self):
        falls, _ = cov.compare(self.totals, {})
        self.assertTrue(falls)

    def test_table(self):
        text = cov.table(self.totals)
        self.assertIn("economy", text)
        self.assertIn("50.0%", text)


def static_copy(tu, count, regions, branches=()):
    name = "%s:?HAPI_Length@@YGJPAX@Z" % tu
    return entry(name, "src/files/files_api.h", count, regions, branches)


class ReasonTest(unittest.TestCase):
    NEVER = ("Never", "src/game/economy.cpp", "?Never@@YAXXZ")

    def totals(self):
        return cov.summarize(EXPORT, KEY, NAME)[0]

    def written(self, totals):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv(totals, out)
            return out.read_text().splitlines(), cov.read_csv(out)

    def test_reason_is_carried_over_a_write(self):
        _, old = self.written({"economy": self.totals()["economy"]})
        old["economy"].reasons[self.NEVER] = "menu"
        with tempfile.TemporaryDirectory() as d:
            before = Path(d) / "old.csv"
            cov.write_csv(old, before)
            new = self.totals()
            cov.carry_reasons(new, cov.read_csv(before))
        lines, back = self.written(new)
        self.assertEqual(lines[2], "economy,Never,src/game/economy.cpp,1,0,0,0,0,0,?Never@@YAXXZ,0,menu")
        self.assertEqual(back["economy"].reasons, {self.NEVER: "menu"})

    def test_new_row_has_an_empty_reason(self):
        new = self.totals()
        cov.carry_reasons(new, {"economy": cov.Totals()})
        lines, back = self.written(new)
        self.assertEqual(lines[2], "economy,Never,src/game/economy.cpp,1,0,0,0,0,0,?Never@@YAXXZ,0,")
        self.assertEqual(back["economy"].reasons, {})

    def test_totals_and_dead_rows_have_no_reason(self):
        lines, _ = self.written(self.totals())
        self.assertTrue(lines[1].endswith(",0,"))

    def test_sorted_subsystem_row_without_a_reason_fails(self):
        t = cov.Totals(functions=1, never_entered=[("Send", "src/network/net.cpp", "?Send@@YAXXZ")])
        text = cov.unreasoned({"network": t})
        self.assertEqual(text, "coverage: 1 never-entered functions of %s and %s have no reason "
                               "in data/coverage.csv:\nnetwork Send (src/network/net.cpp)"
                         % (", ".join(cov.SORTED[:-1]), cov.SORTED[-1]))
        t.reasons[t.never_entered[0]] = "network"
        self.assertEqual(cov.unreasoned({"network": t}), "")

    def test_unsorted_subsystem_without_a_reason_passes(self):
        t = cov.Totals(functions=1, never_entered=[("Draw", "src/graphics/draw.cpp", "?Draw@@YAXXZ")])
        self.assertEqual(cov.unreasoned({"presentation": t, "platform": t, "seams": t}), "")

    def test_every_simulation_subsystem_is_sorted(self):
        for name in [*coupling.SIM_SUBSYSTEMS, "state", "files", "game", "network"]:
            self.assertIn(name, cov.SORTED)
        for name in ("presentation", "platform", "seams"):
            self.assertNotIn(name, cov.SORTED)

    def test_a_newly_sorted_subsystem_row_without_a_reason_fails(self):
        t = cov.Totals(functions=1, never_entered=[("GetOrderName", "src/orders/order_list.cpp", "?GetOrderName@@YAXXZ")])
        text = cov.unreasoned({"orders": t})
        self.assertIn("orders GetOrderName (src/orders/order_list.cpp)", text)
        t.reasons[t.never_entered[0]] = "info-panel"
        self.assertEqual(cov.unreasoned({"orders": t}), "")

    def test_check_fails_for_a_newly_sorted_row_without_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "TotalA.exe"
            exe.write_bytes(b"")
            live = Path(d) / cov.LIVE_COUNTERS
            live.write_text("?Reset@UnitResources@@QAEXXZ\n?Never@@YAXXZ\n")
            saved = (cov.export, cov.read_subsystems, cov.OUT, sys.argv)
            cov.export = lambda exe, profdata: EXPORT
            cov.read_subsystems = lambda: (KEY, NAME)
            cov.OUT = Path(d) / "coverage.csv"
            totals = self.totals()
            cov.write_csv(totals, cov.OUT)
            sys.argv = ["coverage.py", "--exe", str(exe), "--from", "x.profdata", "--check"]
            try:
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
                    cov.main()
                self.assertIn("economy Never (src/game/economy.cpp)", str(raised.exception))
                totals["economy"].reasons[self.NEVER] = "menu"
                cov.write_csv(totals, cov.OUT)
                with contextlib.redirect_stdout(io.StringIO()):
                    cov.main()
            finally:
                cov.export, cov.read_subsystems, cov.OUT, sys.argv = saved

    def test_reading_a_file_without_the_reason_column(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            out.write_text("subsystem,function,file,functions,functions_entered,lines,lines_hit,branches,"
                           "branches_covered,decorated,dead\ngame,*,,1,0,0,0,0,0,,0\n"
                           "game,F,src/game/a.cpp,1,0,0,0,0,0,?F@@YAXXZ,0\n")
            t = cov.read_csv(out)["game"]
        self.assertEqual(t.never_entered, [("F", "src/game/a.cpp", "?F@@YAXXZ")])
        self.assertEqual(t.reasons, {})


class MergeTest(unittest.TestCase):
    def merged(self, functions):
        key = {("src/files/files_api.h", "HAPI_Length"): "files"}
        return cov.summarize({"data": [{"functions": functions}]}, key, {})[0]["files"]

    def test_two_copies_of_a_static_function_are_one(self):
        t = self.merged([
            static_copy("a.cpp", 0, [region(1, 1, 3, 2, 0), region(2, 1, 2, 9, 4)], [[2, 3, 2, 7, 0, 0, 0, 0, 4], [3, 3, 3, 7, 0, 0, 0, 0, 4]]),
            static_copy("b.cpp", 5, [region(1, 1, 3, 2, 5), region(2, 1, 2, 9, 0)],
                        [[2, 3, 2, 7, 5, 0, 0, 0, 4]])])
        self.assertEqual((t.functions, t.functions_entered), (1, 1))
        self.assertEqual((t.lines, t.lines_hit), (3, 3))
        self.assertEqual((t.branches, t.branches_covered), (4, 1))
        self.assertEqual(t.never_entered, [])

    def test_branch_sides_merge_by_position(self):
        t = self.merged([
            static_copy("a.cpp", 1, [region(1, 1, 1, 9, 1)], [[2, 3, 2, 7, 1, 0, 0, 0, 4]]),
            static_copy("b.cpp", 1, [region(1, 1, 1, 9, 1)], [[2, 3, 2, 7, 0, 2, 0, 0, 4]])])
        self.assertEqual((t.branches, t.branches_covered), (2, 2))

    def test_copies_never_entered_give_one_row(self):
        t = self.merged([static_copy("a.cpp", 0, [region(1, 1, 1, 9, 0)]),
                         static_copy("b.cpp", 0, [region(1, 1, 1, 9, 0)])])
        self.assertEqual((t.functions, t.functions_entered), (1, 0))
        self.assertEqual(t.never_entered, [("HAPI_Length", "src/files/files_api.h", "?HAPI_Length@@YGJPAX@Z")])

    def test_overloads_stay_separate(self):
        t = self.merged([
            entry("a.cpp:?HAPI_Length@@YGJPAX@Z", "src/files/files_api.h", 1, [region(1, 1, 1, 9, 1)]),
            entry("a.cpp:?HAPI_Length@@YGJPAUFileHandle@@@Z", "src/files/files_api.h", 0, [region(5, 1, 5, 9, 0)])])
        self.assertEqual((t.functions, t.functions_entered), (2, 1))
        self.assertEqual(len(t.never_entered), 1)

    def test_never_entered_overloads_give_two_distinguishable_rows(self):
        t = self.merged([
            entry("a.cpp:?HAPI_Length@@YGJPAX@Z", "src/files/files_api.h", 0, [region(1, 1, 1, 9, 0)]),
            entry("a.cpp:?HAPI_Length@@YGJPAUFileHandle@@@Z", "src/files/files_api.h", 0, [region(5, 1, 5, 9, 0)])])
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"files": t}, out)
            rows = out.read_text().splitlines()[2:]
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(set(rows)), 2)
            self.assertEqual(cov.read_csv(out)["files"], t)

    def test_anonymous_namespace_hash_is_left_out_of_the_csv(self):
        t = self.merged([
            entry("a.cpp:?Reset@?A0xFF389A01@@YAXXZ", "src/files/files_api.h", 0, [region(1, 1, 1, 9, 0)])])
        self.assertEqual(t.never_entered[0][2], "?Reset@?A0xFF389A01@@YAXXZ")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"files": t}, out)
            text = out.read_text()
        self.assertIn("?Reset@?A0x@@YAXXZ", text)
        self.assertNotIn("FF389A01", text)

    def test_short_anonymous_namespace_hash_is_left_out_of_the_csv(self):
        t = self.merged([
            entry("a.cpp:?Reset@?A0xF0F62@@YAXXZ", "src/files/files_api.h", 0, [region(1, 1, 1, 9, 0)])])
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"files": t}, out)
            text = out.read_text()
        self.assertIn("?Reset@?A0x@@YAXXZ", text)
        self.assertNotIn("F0F62", text)

    def test_functions_less_entered_is_the_never_entered_rows(self):
        totals = cov.summarize(EXPORT, KEY, NAME)[0]
        totals["files"] = self.merged([static_copy("a.cpp", 0, [region(1, 1, 1, 9, 0)]),
                                       static_copy("b.cpp", 3, [region(1, 1, 1, 9, 3)])])
        for t in totals.values():
            self.assertEqual(t.functions - t.functions_entered, len(t.never_entered))


def inlined_export():
    return {"data": [{"functions": [
        entry("?Caller@@YAXXZ", "src/game/dead.cpp", 0, [region(1, 1, 3, 2, 0)], [[2, 3, 2, 7, 0, 0, 0, 0, 4]]),
        entry("?Inlined@@YAXXZ", "src/game/dead.cpp", 0, [region(5, 1, 6, 2, 0)], [[5, 3, 5, 7, 0, 0, 0, 0, 4]]),
        entry("?Orphan@@YAXXZ", "src/game/dead.cpp", 0, [region(8, 1, 9, 2, 0), region(9, 1, 9, 5, 0)],
              [[8, 3, 8, 7, 0, 0, 0, 0, 4]]),
        entry("dead.cpp:?Static@@YAXXZ", "src/game/dead.cpp", 0, [region(11, 1, 12, 2, 0)]),
        entry("?Ran@@YAXXZ", "src/game/dead.cpp", 3, [region(14, 1, 15, 2, 3)]),
    ]}]}


class DeadTest(unittest.TestCase):
    KEY = {("src/game/dead.cpp", name): "game" for name in ("Caller", "Inlined", "Orphan", "Static", "Ran")}
    LIVE = {"?Caller@@YAXXZ", "?Inlined@@YAXXZ", "dead.cpp_?Static@@YAXXZ"}

    def totals(self, live):
        return cov.summarize(inlined_export(), self.KEY, {}, live)[0]["game"]

    def test_counter_names(self):
        self.assertEqual(cov.counter_name("?Inlined@@YAXXZ"), "?Inlined@@YAXXZ")
        self.assertEqual(cov.counter_name("dead.cpp:?Static@@YAXXZ"), "dead.cpp_?Static@@YAXXZ")
        self.assertEqual(cov.counter_name("host_exit"), "host_exit")

    def test_function_inlined_into_a_live_one_is_live(self):
        t = self.totals({"?Caller@@YAXXZ", "?Inlined@@YAXXZ"})
        names = [n for n, _, _ in t.never_entered]
        self.assertIn("Inlined", names)
        self.assertNotIn("Inlined", [n for n, _, _ in t.dead_functions])

    def test_function_neither_linked_nor_inlined_is_dead(self):
        t = self.totals({"?Caller@@YAXXZ", "?Inlined@@YAXXZ"})
        self.assertEqual([n for n, _, _ in t.dead_functions], ["Orphan", "Static"])
        self.assertEqual(t.dead, 2)

    def test_static_copy_is_live_by_its_prefixed_counter(self):
        t = self.totals(self.LIVE)
        self.assertEqual([n for n, _, _ in t.dead_functions], ["Orphan"])
        self.assertIn("Static", [n for n, _, _ in t.never_entered])

    def test_entered_function_is_never_dead(self):
        t = self.totals(set())
        self.assertNotIn("Ran", [n for n, _, _ in t.dead_functions])
        self.assertEqual((t.functions, t.functions_entered), (1, 1))

    def test_dead_functions_are_left_out_of_the_totals(self):
        t = self.totals({"?Caller@@YAXXZ", "?Inlined@@YAXXZ"})
        self.assertEqual((t.functions, t.functions_entered), (3, 1))
        self.assertEqual((t.lines, t.lines_hit), (7, 2))
        self.assertEqual((t.branches, t.branches_covered), (4, 0))

    def test_without_live_counters_nothing_is_dead(self):
        t = cov.summarize(inlined_export(), self.KEY, {})[0]["game"]
        self.assertEqual((t.dead, t.functions), (0, 5))

    def test_copies_are_dead_only_when_all_are(self):
        export = {"data": [{"functions": [
            entry("a.cpp:?F@@YAXXZ", "src/game/dead.cpp", 0, [region(1, 1, 1, 9, 0)]),
            entry("b.cpp:?F@@YAXXZ", "src/game/dead.cpp", 0, [region(1, 1, 1, 9, 0)])]}]}
        key = {("src/game/dead.cpp", "F"): "game"}
        self.assertEqual(cov.summarize(export, key, {}, {"b.cpp_?F@@YAXXZ"})[0]["game"].dead, 0)
        self.assertEqual(cov.summarize(export, key, {}, set())[0]["game"].dead, 1)

    def test_csv_round_trip_with_dead_rows(self):
        totals = {"game": self.totals({"?Caller@@YAXXZ", "?Inlined@@YAXXZ"})}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv(totals, out)
            lines = out.read_text().splitlines()
            self.assertEqual(lines[1], "game,*,,3,1,7,2,4,0,,2,")
            self.assertEqual(lines[-2], "game,Orphan,src/game/dead.cpp,0,0,0,0,0,0,?Orphan@@YAXXZ,1,")
            self.assertEqual(lines[-1], "game,Static,src/game/dead.cpp,0,0,0,0,0,0,?Static@@YAXXZ,1,")
            self.assertEqual(cov.read_csv(out), totals)

    def test_reading_a_file_without_the_dead_column(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            out.write_text("subsystem,function,file,functions,functions_entered,lines,lines_hit,branches,"
                           "branches_covered,decorated\ngame,*,,1,0,0,0,0,0,\n")
            self.assertEqual(cov.read_csv(out)["game"].dead, 0)

    def test_table_has_a_dead_column(self):
        text = cov.table({"game": self.totals({"?Caller@@YAXXZ"})})
        self.assertEqual(text.splitlines()[0].split()[-1], "dead")

    def test_live_counters_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / cov.LIVE_COUNTERS
            out.write_text("?A@@YAXXZ\nfile.cpp_?B@@YAXXZ\n")
            self.assertEqual(cov.read_live_counters(out), {"?A@@YAXXZ", "file.cpp_?B@@YAXXZ"})


class SaturatedTest(unittest.TestCase):
    def test_saturated_branch_count_is_not_covered(self):
        saturated = (1 << 63) - 1
        export = {"data": [{"functions": [entry("?Reset@UnitResources@@QAEXXZ", "src/game/economy.cpp", 4,
                                                [region(10, 1, 14, 2, 4)],
                                                [[11, 5, 11, 9, 3, saturated, 0, 9, 4]])]}]}
        t = cov.summarize(export, KEY, NAME)[0]["economy"]
        self.assertEqual((t.branches, t.branches_covered), (2, 1))


class UnstableTest(unittest.TestCase):
    RESET = ("UnitResources::Reset", "src/game/economy.cpp", "?Reset@UnitResources@@QAEXXZ")
    REASON = "unstable: branches follow wall-clock sampling"

    def totals(self, marked=True):
        unstable = {("economy", *self.RESET): self.REASON} if marked else None
        return cov.summarize(EXPORT, KEY, NAME, None, unstable)[0]

    def test_marked_function_is_left_out_of_the_totals(self):
        plain, marked = self.totals(False)["economy"], self.totals()["economy"]
        self.assertEqual((plain.lines, plain.lines_hit, plain.branches, plain.branches_covered), (7, 5, 4, 1))
        self.assertEqual((marked.lines, marked.lines_hit, marked.branches, marked.branches_covered), (2, 0, 2, 0))
        self.assertEqual((plain.functions, plain.functions_entered), (2, 1))
        self.assertEqual((marked.functions, marked.functions_entered), (1, 0))
        self.assertEqual(marked.unstable, [self.RESET])
        self.assertEqual(self.totals()["units"], self.totals(False)["units"])

    def test_csv_round_trip_keeps_the_marker(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv(self.totals(), out)
            lines = out.read_text().splitlines()
            back = cov.read_csv(out)
        row = "economy,UnitResources::Reset,src/game/economy.cpp,0,0,0,0,0,0,?Reset@UnitResources@@QAEXXZ,0," + self.REASON
        self.assertIn(row, lines)
        self.assertEqual(back["economy"].unstable, [self.RESET])
        self.assertEqual(back["economy"].never_entered, self.totals()["economy"].never_entered)
        self.assertEqual(cov.unstable_keys(back), {("economy", *self.RESET): self.REASON})

    def test_a_marked_function_changes_no_count_whether_or_not_a_run_enters_it(self):
        key = ("economy", "Never", "src/game/economy.cpp", "?Never@@YAXXZ")
        entered = {"data": [{"functions": [dict(f, count=3) if f["name"] == key[3] else f
                                           for f in EXPORT["data"][0]["functions"]]}]}
        marks = {key: self.REASON}
        without = cov.summarize(EXPORT, KEY, NAME, None, marks)[0]["economy"]
        with_it = cov.summarize(entered, KEY, NAME, None, marks)[0]["economy"]
        self.assertEqual(cov.compare({"economy": with_it}, {"economy": without}), ([], []))
        self.assertEqual(without.never_entered, [])
        self.assertEqual(cov.unmatched_unstable(marks, {"economy": without}), "")

    def test_the_cd_fade_timer_callbacks_are_marked_unstable_in_the_baseline(self):
        keys = cov.unstable_keys(cov.read_csv(cov.OUT))
        for name in ("OnCdFadeTimer", "OnNextTrackTimer"):
            self.assertIn("timer", keys[("presentation", name, "src/sound/cd_audio.cpp", f"?{name}@@YGXPAX@Z")])

    def test_unmatched_marker_is_an_error(self):
        want = {("economy", *self.RESET): self.REASON}
        self.assertEqual(cov.unmatched_unstable(want, self.totals()), "")
        gone = {("economy", "Gone", "src/game/economy.cpp", "?Gone@@YAXXZ"): self.REASON}
        text = cov.unmatched_unstable(gone, self.totals())
        self.assertIn("1 unstable rows", text)
        self.assertIn("economy Gone (src/game/economy.cpp) ?Gone@@YAXXZ", text)
        self.assertTrue(cov.unmatched_unstable(want, self.totals(False)))

    def test_mouse_thread_proc_is_marked_unstable_in_the_baseline(self):
        rows = cov.read_csv(cov.OUT)["presentation"]
        self.assertIn(("MouseThreadProc", "src/gui/mouse.cpp", "?MouseThreadProc@@YAXH@Z"), rows.unstable)
        reason = cov.unstable_keys(cov.read_csv(cov.OUT))[("presentation", "MouseThreadProc", "src/gui/mouse.cpp",
                                                           "?MouseThreadProc@@YAXH@Z")]
        self.assertIn("wall-clock", reason)

    def test_every_main_thread_blit_lock_wait_is_marked_unstable_in_the_baseline(self):
        keys = cov.unstable_keys(cov.read_csv(cov.OUT))
        for name, file in (("Lock", "src/graphics/palette.cpp"), ("Lock", "src/graphics/pcx.cpp"),
                           ("Lock", "src/graphics/surface.cpp"), ("LockMain", "src/gui/mouse.cpp")):
            self.assertIn("another thread holds it", keys[("presentation", name, file, f"?{name}@@YGJXZ")])

    def test_gui_message_functions_are_marked_unstable_in_the_baseline(self):
        keys = cov.unstable_keys(cov.read_csv(cov.OUT))
        for name, file, decorated in (("IsMouseButtonMessage", "src/gui/dialogs.cpp", "?IsMouseButtonMessage@@YGHPAUGui@@E@Z"),
                                      ("HandleLabelInput", "src/gui/gui.cpp", "?HandleLabelInput@@YGHPAUGui@@HD@Z")):
            self.assertIn("order Wine delivers GUI messages in", keys[("presentation", name, file, decorated)])

    def test_inlined_branch_of_a_marked_presentation_function_is_left_out(self):
        proc = ("MouseThreadProc", "src/gui/mouse.cpp", "?MouseThreadProc@@YAXH@Z")
        export = {"data": [{"functions": [entry(proc[2], proc[1], 1, [region(5, 1, 9, 2, 1)],
                                                [[6, 5, 6, 9, 3, 0, 0, 0, 4], [28, 20, 28, 31, 0, 6, 0, 1, 4]])]}]}
        key, name = {(proc[1], proc[0]): "presentation"}, {proc[0]: {"presentation"}}
        plain = cov.summarize(export, key, name)[0]["presentation"]
        marked = cov.summarize(export, key, name, None, {("presentation", *proc): "unstable: x"})[0]["presentation"]
        self.assertEqual((plain.branches, plain.branches_covered), (4, 2))
        self.assertEqual((marked.branches, marked.branches_covered), (0, 0))
        self.assertEqual(marked.unstable, [proc])


class KitTest(unittest.TestCase):
    NEVER = ("Never", "src/game/economy.cpp", "?Never@@YAXXZ")
    RESET = ("UnitResources::Reset", "src/game/economy.cpp", "?Reset@UnitResources@@QAEXXZ")
    REASON = "kit: ai.Never, added for the oracle kit (#823); no 3.1c code calls the slot"

    def totals(self, key):
        return cov.summarize(EXPORT, KEY, NAME, None, None, {("economy", *key): self.REASON})[0]["economy"]

    def test_a_kit_row_is_counted_apart(self):
        plain = cov.summarize(EXPORT, KEY, NAME)[0]["economy"]
        kit = self.totals(self.NEVER)
        self.assertEqual((plain.functions, kit.functions), (2, 1))
        self.assertEqual(kit.apart, [self.NEVER])
        self.assertEqual(kit.never_entered, [])
        self.assertEqual(kit.reasons, {self.NEVER: self.REASON})
        self.assertIn("kit functions (no 3.1c code calls them, left out of the sums):\neconomy Never (src/game/economy.cpp)",
                      cov.apart_list({"economy": kit}))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"economy": kit}, out)
            back = cov.read_csv(out)
        self.assertEqual(back["economy"].apart, [self.NEVER])
        self.assertEqual(cov.apart_keys(back), {("economy", *self.NEVER): self.REASON})

    def test_a_kit_row_outside_seams_or_on_a_non_native_is_rejected(self):
        natives = {"GetNative"}

        def rows(sub, name):
            key = (name, "src/seams/native.cpp", "?F@@YAXXZ")
            return {sub: cov.Totals(apart=[key], reasons={key: self.REASON})}
        self.assertEqual(cov.misplaced_apart(rows("seams", "GetNative"), natives), "")
        self.assertIn("economy Never", cov.misplaced_apart(rows("economy", "Never"), natives))
        self.assertIn("seams Other", cov.misplaced_apart(rows("seams", "Other"), natives))
        self.assertIn("seams GetNative", cov.misplaced_apart(rows("seams", "GetNative"), set()))

    def test_an_entered_kit_row_fails_the_check(self):
        entered = self.totals(self.RESET)
        self.assertEqual(entered.apart, [])
        self.assertEqual(entered.functions, 2)
        self.assertIn("the reason is wrong and the function counts again", cov.entered_apart({"economy": entered}))
        self.assertEqual(cov.entered_apart({"economy": self.totals(self.NEVER)}), "")


WASM_EXPORT = {"data": [{"functions": [
    entry("?Search@@YAXXZ", "src/ai/pathfind.cpp", 5, [region(1, 1, 4, 2, 5)], [[2, 5, 2, 9, 5, 0, 0, 0, 4]]),
    entry("?Glue@@YAXXZ", "src/wasm/module_glue.cpp", 0, [region(10, 1, 19, 2, 0)], [[12, 5, 12, 9, 0, 0, 0, 0, 4]]),
    entry("?Bound@@YAXXZ", "src/wasm/module_glue.cpp", 3, [region(30, 1, 32, 2, 3)]),
]}]}
WASM_KEY = {("src/ai/pathfind.cpp", "Search"): "pathfinding", ("src/wasm/module_glue.cpp", "Glue"): "pathfinding",
            ("src/wasm/module_glue.cpp", "Bound"): "pathfinding"}
WASM_NAME = {"Search": {"pathfinding"}, "Glue": {"pathfinding"}, "Bound": {"pathfinding"}}


class WasmTest(unittest.TestCase):
    GLUE = ("Glue", "src/wasm/module_glue.cpp", "?Glue@@YAXXZ")

    def totals(self):
        return cov.summarize(WASM_EXPORT, WASM_KEY, WASM_NAME)[0]["pathfinding"]

    def test_a_never_entered_wasm_function_changes_no_total(self):
        t = self.totals()
        self.assertEqual((t.functions, t.functions_entered, t.lines, t.branches), (2, 2, 7, 2))
        self.assertEqual(t.never_entered, [])
        self.assertEqual(t.apart, [self.GLUE])
        self.assertEqual(t.reasons[self.GLUE], cov.WASM_REASON)
        self.assertEqual(t.apart_entered, [])

    def test_an_entered_wasm_function_still_counts(self):
        t = self.totals()
        self.assertEqual(t.functions_entered, 2)
        self.assertNotIn(("Bound", "src/wasm/module_glue.cpp", "?Bound@@YAXXZ"), t.apart)

    def test_a_wasm_row_is_listed_apart_and_not_read_back_as_a_key(self):
        t = self.totals()
        self.assertIn("wasm functions", cov.apart_list({"pathfinding": t}))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"pathfinding": t}, out)
            back = cov.read_csv(out)
        self.assertEqual(back["pathfinding"].apart, [self.GLUE])
        self.assertEqual(cov.apart_keys(back), {})
        self.assertEqual(cov.misplaced_apart(back, set()), "")
        again = cov.summarize(WASM_EXPORT, WASM_KEY, WASM_NAME, None, None, cov.apart_keys(back))[0]["pathfinding"]
        self.assertEqual(cov.entered_apart({"pathfinding": again}), "")


DEMO_EXPORT = {"data": [{"functions": [
    entry("?Search@@YAXXZ", "src/ai/pathfind.cpp", 5, [region(1, 1, 4, 2, 5)], [[2, 5, 2, 9, 5, 0, 0, 0, 4]]),
    entry("?RunBuild@?A0x1234abcd@@YAXXZ", cov.DEMO_FILES[0], 0, [region(10, 1, 19, 2, 0)], [[12, 5, 12, 9, 0, 0, 0, 0, 4]]),
    entry("?Touch@?A0x1234abcd@@YAXXZ", cov.DEMO_FILES[0], 3, [region(30, 1, 32, 2, 3)]),
]}]}
DEMO_KEY = {("src/ai/pathfind.cpp", "Search"): "pathfinding", (cov.DEMO_FILES[0], "RunBuild"): "pathfinding",
            (cov.DEMO_FILES[0], "Touch"): "pathfinding"}
DEMO_NAME = {"Search": {"pathfinding"}, "RunBuild": {"pathfinding"}, "Touch": {"pathfinding"}}


class DemoTest(unittest.TestCase):
    BUILD = ("RunBuild", cov.DEMO_FILES[0], "?RunBuild@?A0x@@YAXXZ")
    TOUCH = ("Touch", cov.DEMO_FILES[0], "?Touch@?A0x@@YAXXZ")
    REASON = "demo: hpa"

    def totals(self, *keys):
        apart = {("pathfinding", *key): self.REASON for key in keys}
        return cov.summarize(DEMO_EXPORT, DEMO_KEY, DEMO_NAME, None, None, apart)[0]["pathfinding"]

    def test_a_demo_row_is_left_out_of_the_sums(self):
        plain = cov.summarize(DEMO_EXPORT, DEMO_KEY, DEMO_NAME)[0]["pathfinding"]
        demo = self.totals(self.BUILD)
        self.assertEqual((plain.functions, plain.functions_entered, plain.lines, plain.branches), (3, 2, 17, 4))
        self.assertEqual((demo.functions, demo.functions_entered, demo.lines, demo.branches), (2, 2, 7, 2))
        self.assertEqual(demo.never_entered, [])
        self.assertEqual(demo.apart, [self.BUILD])
        self.assertEqual(cov.unreasoned({"pathfinding": demo}), "")

    def test_a_demo_row_round_trips_and_is_listed_apart(self):
        demo = self.totals(self.BUILD)
        listed = cov.apart_list({"pathfinding": demo})
        self.assertIn("demo functions", listed)
        self.assertIn("pathfinding RunBuild (src/ai/pathfind_hpa.cpp)", listed)
        self.assertNotIn("kit functions", listed)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "coverage.csv"
            cov.write_csv({"pathfinding": demo}, out)
            text = out.read_text()
            back = cov.read_csv(out)
        self.assertIn("pathfinding,RunBuild,src/ai/pathfind_hpa.cpp,1,0,0,0,0,0,?RunBuild@?A0x@@YAXXZ,0,demo: hpa", text)
        self.assertIn("pathfinding,*,,2,2,7,7,2,", text)
        self.assertEqual(back["pathfinding"].apart, [self.BUILD])
        self.assertEqual(back["pathfinding"].never_entered, [])
        self.assertEqual(cov.apart_keys(back), {("pathfinding", *self.BUILD): self.REASON})
        self.assertEqual(cov.misplaced_apart(back, set()), "")

    def test_a_demo_row_outside_the_demo_file_is_rejected(self):
        key = ("Search", "src/ai/pathfind.cpp", "?Search@@YAXXZ")
        rows = {"pathfinding": cov.Totals(apart=[key], reasons={key: self.REASON})}
        self.assertIn("have a `demo:` reason but are not defined in src/ai/pathfind_hpa.cpp or src/ai/ai_idle.cpp:\npathfinding Search",
                      cov.misplaced_apart(rows, set()))

    def test_a_demo_row_in_the_idle_ai_file_is_accepted(self):
        key = ("UpdateSquadsIdle", "src/ai/ai_idle.cpp", "?UpdateSquadsIdle@?A0x@@YAXH@Z")
        rows = {"ai": cov.Totals(apart=[key], reasons={key: "demo: idle ai"})}
        self.assertEqual(cov.misplaced_apart(rows, set()), "")

    def test_a_demo_row_does_not_pass_as_a_kit_row(self):
        key = ("GetNative", "src/seams/native.cpp", "?GetNative@@YAXXZ")
        rows = {"seams": cov.Totals(apart=[key], reasons={key: self.REASON})}
        self.assertIn("seams GetNative", cov.misplaced_apart(rows, {"GetNative"}))

    def test_an_entered_demo_row_fails_the_check(self):
        entered = self.totals(self.BUILD, self.TOUCH)
        self.assertEqual(entered.apart_entered, [("Touch", cov.DEMO_FILES[0], "?Touch@?A0x@@YAXXZ")])
        self.assertEqual(entered.functions, 2)
        self.assertIn("pathfinding Touch (src/ai/pathfind_hpa.cpp)", cov.entered_apart({"pathfinding": entered}))


class PlaySuiteTest(unittest.TestCase):
    def test_attempt_clears_the_scenarios_old_profiles(self):
        seen = []

        def fake_play(exe, scenario, game_dir, dump, timeout=None, poison=False, blockscan=0, env=None):
            seen.append(sorted(p.name for p in (run_dir / scenario.stem).glob("*.profraw")))
            (run_dir / scenario.stem / ("cov-%d.profraw" % len(seen))).write_bytes(b"x")
            return Path()

        def fake_play_all(exe, scenarios, game_dir, parallel, failed=None, retry_any=False):
            for name, path in scenarios.items():
                cov.reference.play_scenario(exe, path, game_dir)
                cov.tracediff.play(exe, path, game_dir, None)

        merged = []
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            saved = (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                     cov.reference.scenario_files, cov.subprocess.run)
            cov.RUN_DIR = run_dir
            cov.tracediff.play = fake_play
            cov.reference.play_all = fake_play_all
            cov.reference.scenario_files = lambda: {"alpha": Path("alpha.txt")}
            cov.subprocess.run = lambda cmd, **k: merged.append(cmd)
            try:
                cov.reference.play_scenario = lambda exe, scenario, *a, **k: cov.tracediff.play(exe, scenario, None, None)
                cov.play_suite(Path("TotalA.exe"), None, 1, None)
            finally:
                (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                 cov.reference.scenario_files, cov.subprocess.run) = saved
        self.assertEqual(seen, [[], []])
        self.assertEqual([Path(p).name for p in merged[0][5:]], ["cov-2.profraw"])

    def test_profile_path_reaches_tracediff_play(self):
        seen = {}

        def fake_play(exe, scenario, game_dir, dump, timeout=None, poison=False, blockscan=0, env=None):
            seen[scenario.stem] = env
            (run_dir / scenario.stem / "cov-1.profraw").write_bytes(b"x")
            return Path()

        def fake_play_all(exe, scenarios, game_dir, parallel, failed=None, retry_any=False):
            for name, path in scenarios.items():
                cov.reference.play_scenario(exe, path, game_dir)

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            saved = (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                     cov.reference.scenario_files, cov.subprocess.run)
            cov.RUN_DIR = run_dir
            cov.tracediff.play = fake_play
            cov.reference.play_all = fake_play_all
            cov.reference.scenario_files = lambda: {"alpha": Path("alpha.txt")}
            cov.subprocess.run = lambda *a, **k: None
            original_play_scenario = cov.reference.play_scenario
            try:
                cov.reference.play_scenario = lambda exe, scenario, *a, **k: cov.tracediff.play(exe, scenario, None, None)
                wrapped_target = cov.reference.play_scenario
                cov.play_suite(Path("TotalA.exe"), None, 1, None)
                self.assertIs(cov.reference.play_scenario, wrapped_target)
                self.assertIs(cov.tracediff.play, fake_play)
            finally:
                (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                 cov.reference.scenario_files, cov.subprocess.run) = saved
                cov.reference.play_scenario = original_play_scenario
        self.assertEqual(seen["alpha"]["LLVM_PROFILE_FILE"], cov.windows_path(run_dir / "alpha") + "\\cov-%p.profraw")
        self.assertEqual(seen["alpha"]["BT_NATIVE_MODULES"], "1")


class RetryTimeoutTest(unittest.TestCase):
    def test_only_a_scenario_that_timed_out_is_retried_at_the_retry_rate(self):
        seen = []

        def fake_play(exe, scenario, game_dir, dump, timeout=None, poison=False, blockscan=0, env=None):
            seen.append((scenario.stem, timeout))
            if scenario.stem == "slow" and len([s for s, _ in seen if s == "slow"]) == 1:
                raise cov.tracediff.Error("line 2 (waitexit 220): the game still runs after 220s")
            (run_dir / scenario.stem / "cov-1.profraw").write_bytes(b"x")
            return Path()

        def fake_play_all(exe, scenarios, game_dir, parallel, failed=None, retry_any=False):
            for path in scenarios.values():
                for attempt in range(2):
                    try:
                        cov.reference.play_scenario(exe, path, game_dir)
                        break
                    except cov.tracediff.Error:
                        pass

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            files = {}
            for name in ("fast", "slow"):
                files[name] = Path(tmp) / f"{name}.txt"
                files[name].write_text("ticks 600\n")
            saved = (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                     cov.reference.scenario_files, cov.subprocess.run)
            cov.RUN_DIR = run_dir
            cov.tracediff.play = fake_play
            cov.reference.play_all = fake_play_all
            cov.reference.scenario_files = lambda: files
            cov.subprocess.run = lambda *a, **k: None
            try:
                cov.reference.play_scenario = lambda exe, scenario, *a, **k: cov.tracediff.play(exe, scenario, None, None, 220)
                cov.play_suite(Path("TotalA.exe"), None, 1, None)
            finally:
                (cov.RUN_DIR, cov.tracediff.play, cov.reference.play_scenario, cov.reference.play_all,
                 cov.reference.scenario_files, cov.subprocess.run) = saved
        retry = cov.reference.RUN_SECONDS_BASE + 600 / cov.RETRY_TICKS_PER_SECOND
        self.assertEqual(seen, [("fast", 220), ("slow", 220), ("slow", retry)])


class PlaySuiteRateTest(unittest.TestCase):
    def test_runs_time_out_at_the_coverage_rate_and_the_gate_rate_comes_back(self):
        seen = []
        before = cov.reference.RUN_TICKS_PER_SECOND

        def fake_play_all(exe, scenarios, game_dir, parallel, failed=None, retry_any=False):
            seen.append(cov.reference.RUN_TICKS_PER_SECOND)
            raise RuntimeError("stop")

        with tempfile.TemporaryDirectory() as tmp:
            saved = (cov.RUN_DIR, cov.reference.play_all, cov.reference.scenario_files)
            cov.RUN_DIR = Path(tmp) / "run"
            cov.reference.play_all = fake_play_all
            cov.reference.scenario_files = lambda: {"alpha": Path("alpha.txt")}
            try:
                with self.assertRaises(RuntimeError):
                    cov.play_suite(Path("TotalA.exe"), None, 1, None)
            finally:
                cov.RUN_DIR, cov.reference.play_all, cov.reference.scenario_files = saved
        self.assertEqual(seen, [cov.TICKS_PER_SECOND])
        self.assertLess(cov.TICKS_PER_SECOND, before)
        self.assertEqual(cov.reference.RUN_TICKS_PER_SECOND, before)


class PlaySuiteSaverTest(unittest.TestCase):
    def test_a_named_loader_is_played_with_its_saver(self):
        played = {}

        def fake_play_all(exe, scenarios, game_dir, parallel, failed=None, retry_any=False):
            played.update(scenarios)

        with tempfile.TemporaryDirectory() as tmp:
            every = {n: Path(tmp) / f"{n}.txt" for n in ("plain", "saver", "loader")}
            every["plain"].write_text("ticks 5\n")
            every["saver"].write_text("ticks 5\nsave 2\n")
            every["loader"].write_text("ticks 5\nload saver\n")
            saved = (cov.RUN_DIR, cov.reference.play_all, cov.reference.scenario_files, cov.subprocess.run)
            cov.RUN_DIR = Path(tmp) / "run"
            cov.reference.play_all = fake_play_all
            cov.reference.scenario_files = lambda: every
            cov.subprocess.run = lambda *a, **k: None
            try:
                with self.assertRaises(SystemExit):
                    cov.play_suite(Path("TotalA.exe"), None, 1, ["loader"])
            finally:
                cov.RUN_DIR, cov.reference.play_all, cov.reference.scenario_files, cov.subprocess.run = saved
        self.assertEqual(sorted(played), ["loader", "saver"])


class TierTest(unittest.TestCase):
    def totals(self, **hits):
        out = {}
        for subsystem, (lines_hit, entered) in hits.items():
            out[subsystem] = cov.Totals(functions=entered + 5, functions_entered=entered, lines=lines_hit + 50, lines_hit=lines_hit)
        return out

    def test_share_sums_the_subsystems(self):
        full = self.totals(units=(600, 40), orders=(400, 60))
        tier = self.totals(units=(580, 38), orders=(380, 58))
        self.assertEqual(cov.tier_share(tier, full), (960, 1000, 96, 100))
        text, reached = cov.tier_report(tier, full)
        self.assertIn("tier lines: 96.0% of the full suite's (960/1000)", text)
        self.assertIn("tier functions: 96.0% of the full suite's (96/100)", text)
        self.assertTrue(reached)

    def test_floor_is_the_line_share(self):
        full = self.totals(units=(1000, 100))
        self.assertTrue(cov.tier_report(self.totals(units=(960, 10)), full)[1])
        text, reached = cov.tier_report(self.totals(units=(959, 100)), full)
        self.assertFalse(reached)
        self.assertIn("95.9%", text)

    def test_a_subsystem_the_tier_misses_counts_against_it(self):
        full = self.totals(units=(500, 50), orders=(500, 50))
        text, reached = cov.tier_report(self.totals(units=(500, 50)), full)
        self.assertIn("50.0%", text)
        self.assertFalse(reached)


class WriteNothingTest(unittest.TestCase):
    def test_write_refuses_an_export_without_game_functions(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "TotalA.exe"
            exe.write_bytes(b"")
            (Path(d) / cov.LIVE_COUNTERS).write_text("")
            saved = (cov.export, cov.read_subsystems, cov.OUT, sys.argv)
            cov.export = lambda exe, profdata: {"data": [{"functions": []}]}
            cov.read_subsystems = lambda: ({}, {})
            cov.OUT = Path(d) / "coverage.csv"
            sys.argv = ["coverage.py", "--exe", str(exe), "--from", "x.profdata", "--write"]
            try:
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
                    cov.main()
            finally:
                cov.export, cov.read_subsystems, cov.OUT, sys.argv = saved
            self.assertIn("empty baseline", str(raised.exception))
            self.assertFalse((Path(d) / "coverage.csv").exists())


NATIVE_CPP = """
static void __stdcall ResetNative(UnitResources* self, unsigned char playerIndex) {}
void InstallNativeSeams() {
    s_economy.Reset = ResetNative;
    s_economy.Spend = (int (__stdcall *)(int))SpendEnergy;
    s_economy.Dead = DeadNative;
}
"""

SHOW = """Counters:
  native.cpp:?ResetNative@@YGXPAVUnitResources@@E@Z:
    Hash: 0x00f19ca346a2446e
    Counters: 1
    Function count: %d
    Block counts: []
  ?SpendEnergy@@YGHH@Z:
    Hash: 0x0000000000000018
    Counters: 1
    Function count: %d
    Block counts: []
  ?Other@@YGXXZ:
    Hash: 0x0000000000000018
    Counters: 1
    Function count: 9
    Block counts: []
Instrumentation level: Front-end
"""


class SlotsTest(unittest.TestCase):
    runs = {"short": cov.read_entry_counts(SHOW % (3, 0)), "long": cov.read_entry_counts(SHOW % (5, 70)),
            "other": cov.read_entry_counts(SHOW % (0, 2))}
    ticks = {"short": 100, "long": 900, "other": 400}

    def table(self, runs=None, slots=("Reset", "Spend", "Dead")):
        return cov.slot_table("economy", list(slots), cov.parse_bindings(NATIVE_CPP), runs or self.runs, self.ticks,
                              {"DeadNative": "network"})

    def test_bindings_take_the_function_after_a_cast(self):
        self.assertEqual(cov.parse_bindings(NATIVE_CPP), {("economy", "Reset"): "ResetNative", ("economy", "Spend"): "SpendEnergy",
                                                          ("economy", "Dead"): "DeadNative"})

    def test_entry_counts(self):
        self.assertEqual(self.runs["long"], {("native.cpp", "ResetNative"): 5, ("", "SpendEnergy"): 70, ("", "Other"): 9})

    def test_wrapper_slot_lists_its_scenarios_fewest_ticks_first(self):
        row = self.table()["slots"][0]
        self.assertEqual((row["binding"], row["function"]), ("wrapper", "ResetNative"))
        self.assertEqual([(e["scenario"], e["count"], e["ticks"]) for e in row["scenarios"]], [("short", 3, 100), ("long", 5, 900)])

    def test_direct_slot_is_marked_an_upper_bound(self):
        t = self.table()
        row = t["slots"][1]
        self.assertEqual(row["binding"], "direct")
        self.assertEqual([e["scenario"] for e in row["scenarios"]], ["other", "long"])
        self.assertIn("(direct, upper bound)", cov.render_slots(t))
        self.assertIn("(wrapper)", cov.render_slots(t))

    def test_a_slot_no_scenario_enters_is_never_with_its_reason(self):
        row = self.table()["slots"][2]
        self.assertTrue(row["never"])
        self.assertEqual(row["reason"], "network")
        self.assertIn("    never: network", cov.render_slots(self.table()))

    def test_greedy_set_takes_the_most_new_slots_then_the_fewest_ticks(self):
        self.assertEqual(self.table()["greedy"], ["long"])
        self.assertEqual(self.table({"short": self.runs["short"], "other": self.runs["other"]})["greedy"], ["short", "other"])

    def test_greedy_set_breaks_a_tie_by_ticks(self):
        runs = {"long": self.runs["long"], "short": cov.read_entry_counts(SHOW % (1, 1))}
        self.assertEqual(self.table(runs)["greedy"], ["short"])

    def test_a_wrapper_is_not_matched_by_a_function_of_another_file(self):
        counts = {("elsewhere.cpp", "ResetNative"): 4}
        self.assertIsNone(cov.function_count(counts, "ResetNative", True))
        self.assertEqual(cov.function_count(counts, "ResetNative", False), 4)


class ChooseTier(unittest.TestCase):
    def sets(self, **spans):
        return {name: {("f.cpp", "fn", n) for n in range(a, b)} for name, (a, b) in spans.items()}

    def choose(self, lines, ticks, players=None, savers=None, **kw):
        players = players or {n: 8 for n in lines}
        return [n for n, _ in cov.choose_tier(lines, ticks, players, savers or {}, **kw)]

    def test_the_most_new_lines_per_tick_goes_first(self):
        lines = self.sets(big=(0, 100), dense=(100, 160), slow=(200, 260))
        ticks = {"big": 1000, "dense": 600, "slow": 6000}
        self.assertEqual(self.choose(lines, ticks, players={"big": 8, "dense": 2, "slow": 2}), ["dense", "big", "slow"])

    def test_a_scenario_counts_for_at_least_the_floor(self):
        lines = self.sets(tiny=(0, 50), wide=(100, 200))
        self.assertEqual(self.choose(lines, {"tiny": 10, "wide": 700}), ["wide", "tiny"])
        lines = self.sets(tiny=(0, 50), wide=(100, 140))
        self.assertEqual(self.choose(lines, {"tiny": 10, "wide": 700}), ["tiny", "wide"])

    def test_new_lines_are_those_not_yet_covered(self):
        lines = self.sets(a=(0, 100), b=(80, 130))
        chosen = cov.choose_tier(lines, {"a": 1000, "b": 1000}, {"a": 8, "b": 2}, {})
        self.assertEqual(chosen, [("a", 100), ("b", 30)])

    def test_it_stops_when_the_best_adds_fewer_than_twenty(self):
        lines = {"a": {("f", "x", n) for n in range(100)}, "b": {("f", "x", n) for n in range(100, 119)},
                 "c": {("f", "x", n) for n in range(200, 220)}}
        ticks = {"a": 600, "b": 600, "c": 600}
        self.assertEqual(self.choose(lines, ticks), ["a", "c"])

    def test_a_game_of_eight_players_is_added_when_the_cover_has_none(self):
        lines = self.sets(a=(0, 100), e1=(10, 40), e2=(10, 60))
        ticks = {"a": 600, "e1": 600, "e2": 1200}
        players = {"a": 2, "e1": 8, "e2": 8}
        self.assertEqual(self.choose(lines, ticks, players), ["a", "e1"])

    def test_it_adds_no_game_of_eight_players_when_the_cover_has_one(self):
        lines = self.sets(a=(0, 100), e1=(100, 160), e2=(0, 5))
        players = {"a": 2, "e1": 8, "e2": 8}
        self.assertEqual(self.choose(lines, {"a": 600, "e1": 600, "e2": 600}, players), ["a", "e1"])

    def test_the_named_game_of_eight_players_goes_first(self):
        lines = self.sets(a=(0, 100), e1=(10, 40), e2=(10, 60))
        ticks = {"a": 600, "e1": 600, "e2": 1200}
        players = {"a": 2, "e1": 8, "e2": 8}
        self.assertEqual(self.choose(lines, ticks, players, eight="e2"), ["e2", "a"])

    def test_the_named_game_is_the_only_one_of_eight_players(self):
        lines = self.sets(a=(0, 100), e1=(200, 300), e2=(10, 60))
        players = {"a": 2, "e1": 8, "e2": 8}
        self.assertEqual(self.choose(lines, {"a": 600, "e1": 600, "e2": 600}, players, eight="e2"), ["e2", "a"])

    def test_the_named_game_must_have_eight_players(self):
        lines = self.sets(a=(0, 100), e1=(10, 40))
        with self.assertRaises(SystemExit):
            self.choose(lines, {"a": 600, "e1": 600}, {"a": 2, "e1": 8}, eight="a")

    def test_max_ticks_leaves_out_the_longer_scenarios(self):
        lines = self.sets(a=(0, 100), long=(100, 300), e1=(10, 40), e2=(10, 60))
        ticks = {"a": 600, "long": 5000, "e1": 6000, "e2": 5000}
        players = {"a": 2, "long": 2, "e1": 8, "e2": 8}
        self.assertEqual(self.choose(lines, ticks, players, max_ticks=5000), ["a", "long", "e2"])

    def test_the_named_game_may_not_be_longer_than_max_ticks(self):
        lines = self.sets(a=(0, 100), e1=(10, 40))
        with self.assertRaises(SystemExit):
            self.choose(lines, {"a": 600, "e1": 6000}, {"a": 2, "e1": 8}, eight="e1", max_ticks=5000)

    def test_a_loader_brings_its_saver(self):
        lines = self.sets(load=(0, 100), save=(0, 10), other=(200, 260))
        chosen = self.choose(lines, {"load": 600, "save": 600, "other": 600}, savers={"load": "save"})
        self.assertEqual(chosen, ["load", "save", "other"])

    def test_the_report_names_the_scenarios_and_the_shares(self):
        lines = self.sets(a=(0, 100), b=(100, 110))
        functions = {"a": {("f", "x")}, "b": {("f", "y")}}
        ticks = {"a": 600, "b": 600}
        text = cov.render_tier(cov.choose_tier(lines, ticks, {"a": 8, "b": 2}, {}), lines, functions, ticks, {"a": 8, "b": 2})
        self.assertIn("1 scenarios, 600 of 1200 ticks", text)
        self.assertIn("lines: 90.9% of the full suite's (100/110)", text)
        self.assertIn("functions: 50.0% of the full suite's (1/2)", text)

    def test_the_sets_of_an_export(self):
        lines, functions = cov.scenario_sets(EXPORT)
        self.assertIn((cov.repo_path(path("src/game/economy.cpp")), cov.decorated_name("?Reset@UnitResources@@QAEXXZ"), 10), lines)
        self.assertNotIn(("src/harness/run.cpp", "Host", 1), lines)
        self.assertEqual(len(functions), 4)

    def test_the_players_of_a_scenario(self):
        with tempfile.TemporaryDirectory() as d:
            scenario = Path(d) / "s.txt"
            scenario.write_text("player0.side core\nplayer1.side arm\nplayer1.name x\n")
            self.assertEqual(cov.scenario_players(scenario), 2)


class FallReportTest(unittest.TestCase):
    KEY = {("src/game/a.cpp", n): "game" for n in ("F", "G", "H")}
    NAME = {n: {"game"} for n in ("F", "G", "H")}

    def totals(self, functions):
        return cov.summarize({"data": [{"functions": functions}]}, self.KEY, self.NAME)[0]

    def function(self, name, start, unhit=None, count=1, size=6, taken=(1, 1)):
        regions = [region(start, 1, start + size - 1, 2, count)]
        if unhit:
            regions.append(region(start + unhit[0] - 1, 20, start + unhit[1], 9, 0))
        branches = [[start + 1, 5, start + 1, 9, taken[0], taken[1], 0, 0, 4]] if count else \
            [[start + 1, 5, start + 1, 9, 0, 0, 0, 0, 4]]
        return entry(f"?{name}@@YAXXZ", "src/game/a.cpp", count, regions, branches)

    def report(self, before, after):
        with tempfile.TemporaryDirectory() as d:
            out, functions = Path(d) / "coverage.csv", Path(d) / "coverage_functions.csv"
            old = self.totals(before)
            cov.write_csv(old, out)
            cov.write_functions(old, functions)
            old = cov.read_csv(out)
            new = self.totals(after)
            falls = cov.compare(old, new)[0]
            return falls, cov.fallen_functions(falls, old, new, functions)

    def test_spans_round_trip(self):
        self.assertEqual(cov.spans([0, 2, 3, 4, 9]), "0 2-4 9")
        self.assertEqual(cov.read_spans("0 2-4 9"), (0, 2, 3, 4, 9))
        self.assertEqual(cov.read_spans(""), ())

    def test_lost_lines_and_sides_are_named_where_the_function_now_stands(self):
        falls, text = self.report([self.function("F", 10)], [self.function("F", 40, unhit=(2, 4), taken=(1, 0))])
        self.assertEqual(len(falls), 2)
        self.assertIn("F (src/game/a.cpp): lines 6/6 -> 3/6, branch sides 2/2 -> 1/2", text)
        self.assertIn("lines no longer hit: 42-44", text)
        self.assertIn("sides no longer taken: 41:5 false", text)

    def test_a_function_that_only_moved_is_not_named(self):
        _, text = self.report([self.function("F", 10), self.function("G", 20)],
                              [self.function("F", 90), self.function("G", 20, unhit=(2, 5))])
        self.assertNotIn("F (src/game/a.cpp)", text)
        self.assertIn("G (src/game/a.cpp)", text)

    def test_a_function_no_longer_entered_is_named(self):
        _, text = self.report([self.function("F", 10), self.function("G", 20)],
                              [self.function("F", 10), self.function("G", 20, count=0)])
        self.assertIn("G (src/game/a.cpp): no longer entered, had 6 lines hit and 2 branch sides taken", text)

    def test_resized_and_new_functions_are_named(self):
        _, text = self.report([self.function("F", 10)],
                              [self.function("F", 10, size=8, unhit=(2, 7)), self.function("G", 30, unhit=(1, 5)),
                               self.function("H", 50, count=0)])
        self.assertIn("F (src/game/a.cpp): changed size, more unhit or a lower share hit: lines 6/6 -> 2/8", text)
        self.assertIn("G (src/game/a.cpp): new, lines 1/6", text)
        self.assertIn("H (src/game/a.cpp): new and never entered", text)

    def test_a_shrunk_function_with_a_lower_share_hit_is_named(self):
        falls, text = self.report([self.function("F", 10, size=20, unhit=(2, 6))],
                                  [self.function("F", 10, size=12, unhit=(2, 6))])
        self.assertEqual([f.split()[:2] for f in falls], [["game", "lines:"]])
        self.assertIn("F (src/game/a.cpp): changed size, more unhit or a lower share hit: lines 15/20 -> 7/12", text)

    def test_a_shrunk_function_that_lost_nothing_by_share_is_not_named(self):
        _, text = self.report([self.function("F", 10, size=20, unhit=(2, 6)), self.function("G", 40)],
                              [self.function("F", 10, size=10, unhit=(2, 3)), self.function("G", 40, unhit=(2, 5))])
        self.assertNotIn("F (src/game/a.cpp)", text)

    def test_a_per_function_file_of_another_measurement_is_said(self):
        with tempfile.TemporaryDirectory() as d:
            out, functions = Path(d) / "coverage.csv", Path(d) / "coverage_functions.csv"
            cov.write_functions(self.totals([self.function("F", 10, unhit=(1, 5))]), functions)
            cov.write_csv(self.totals([self.function("F", 10)]), out)
            old, new = cov.read_csv(out), self.totals([self.function("F", 10, unhit=(1, 5))])
            text = cov.fallen_functions(cov.compare(old, new)[0], old, new, functions)
        self.assertIn("not of the same measurement", text)

    def test_unstable_functions_are_not_in_the_per_function_file(self):
        key = ("game", "F", "src/game/a.cpp", "?F@@YAXXZ")
        totals = cov.summarize({"data": [{"functions": [self.function("F", 10)]}]}, self.KEY, self.NAME,
                               unstable={key: "unstable: test"})[0]
        self.assertEqual(totals["game"].details, {})

    def test_check_writes_the_file_and_prints_the_lost_lines(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "TotalA.exe"
            exe.write_bytes(b"")
            (Path(d) / cov.LIVE_COUNTERS).write_text("?F@@YAXXZ\n")
            export = {"data": [{"functions": [self.function("F", 10)]}]}
            saved = (cov.export, cov.read_subsystems, cov.OUT, cov.FUNCTIONS, sys.argv)
            cov.export = lambda exe, profdata: export
            cov.read_subsystems = lambda: (self.KEY, self.NAME)
            cov.OUT, cov.FUNCTIONS = Path(d) / "coverage.csv", Path(d) / "coverage_functions.csv"
            base = ["coverage.py", "--exe", str(exe), "--from", "x.profdata"]
            try:
                sys.argv = base + ["--write"]
                with contextlib.redirect_stdout(io.StringIO()):
                    cov.main()
                self.assertTrue(cov.FUNCTIONS.is_file())
                export["data"][0]["functions"] = [self.function("F", 10, unhit=(2, 5))]
                sys.argv = base + ["--check"]
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
                    cov.main()
                self.assertIn("coverage fell:", str(raised.exception))
                self.assertIn("lines no longer hit: 12-15", str(raised.exception))
            finally:
                cov.export, cov.read_subsystems, cov.OUT, cov.FUNCTIONS, sys.argv = saved


if __name__ == "__main__":
    unittest.main()
