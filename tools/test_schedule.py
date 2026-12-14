"""Tests for schedule.py, on a hand-written program of three subsystems.

    uv run tools/test_schedule.py
"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import schedule as sc

TICK = """void RunTick() {
    HarnessBeforeStep();
    HarnessPhase(0);
    g_seams.units->UpdateAll();
    HarnessPhase(1);
    HarnessPhase(2);
    HarnessPhase(3);
    HarnessPhase(4);
    HarnessPhase(5);
    HarnessPhase(6);
    HarnessPhase(7);
    HarnessAfterStep();
}
"""
UNITS = """void UpdateAll() {
    AccessLogPassScope accessPass(ACCESS_PASS_UNITS);
    for (int i = 0; i < n; ++i) {
        AccessLogEntity();
        g_seams.economy->Spend(u);
        x = g_seams.economy->Query(u);
        g_seams.orders->Run(u);
    }
}
"""
SEAMS = """struct Seams {
    UnitsSeam* units;
    EconomySeam* economy;
    OrdersSeam* orders;
};
"""
NATIVE = """static UnitsSeam s_units;
static EconomySeam s_economy;
static OrdersSeam s_orders;
    s_units.UpdateAll = UpdateAll;
    s_economy.Spend = Spend;
    s_economy.Query = Query;
    s_orders.Run = Run;
"""


def seam(struct, slot):
    return "indirect via void (*)() [%s::%s]" % (struct, slot)


def fn(name, file, start, end, calls=(), items=(), branches=0, returns="void"):
    return {"function": name, "file": file, "start": start, "end": end, "calls": [list(c) for c in calls],
            "items": [list(i) for i in items], "branches": branches, "returns": returns}


def functions(query_writes=False, units_reads=False):
    return [
        fn("RunTick", "src/tick.cpp", 1, 13, [(4, "indirect_call", seam("UnitsSeam", "UpdateAll"), False)]),
        fn("UpdateAll", "src/units.cpp", 1, 9,
           [(5, "indirect_call", seam("EconomySeam", "Spend"), False),
            (6, "indirect_call", seam("EconomySeam", "Query"), True),
            (7, "indirect_call", seam("OrdersSeam", "Run"), False)]
           + ([(8, "field_read", "Player::energy", False)] if units_reads else []),
           [("field_read", "Player::energy")] if units_reads else []),
        fn("Spend", "src/economy.cpp", 1, 3, items=[("field_write", "Player::energy")]),
        fn("Query", "src/economy.cpp", 5, 7, returns="int",
           items=[("field_read", "Player::energy")] + ([("global_write", "g_count")] if query_writes else [])),
        fn("Run", "src/orders.cpp", 1, 4, [(2, "call", "RandomInt", True)], [("field_read", "Player::energy")]),
        fn("LoadAll", "src/load.cpp", 1, 4, [(2, "indirect_call", seam("EconomySeam", "Spend"), False),
                                             (3, "indirect_call", seam("UnitsSeam", "Apply"), False)]),
    ]


SUBSYSTEMS = [{"function": "RunTick", "file": "src/tick.cpp", "subsystem": "game"},
              {"function": "UpdateAll", "file": "src/units.cpp", "subsystem": "units"},
              {"function": "Spend", "file": "src/economy.cpp", "subsystem": "economy"},
              {"function": "Query", "file": "src/economy.cpp", "subsystem": "economy"},
              {"function": "Run", "file": "src/orders.cpp", "subsystem": "orders"},
              {"function": "LoadAll", "file": "src/load.cpp", "subsystem": "game"}]
SOURCES = {"src/tick.cpp": TICK, "src/units.cpp": UNITS, "src/economy.cpp": "\n" * 8, "src/orders.cpp": "\n" * 4,
           "src/load.cpp": "\n" * 4}
LOOPS = {("units", 1): "each unit."}
LOAD_STEPS = {"economy.Spend": "nothing."}
FIXED = {"LOOPS": LOOPS, "TICK_STEPS": {}, "SILENT_INTENTS": {}, "LOAD_FUNCTION": "LoadAll", "LOAD_STEPS": LOAD_STEPS}


def fixed(**names):
    """The page's description tables, set for the hand-written program (or as given)."""
    stack = contextlib.ExitStack()
    for name, value in dict(FIXED, **names).items():
        stack.enter_context(mock.patch.object(sc, name, value))
    return stack


def program(**kw):
    return sc.Program(functions(**kw), SUBSYSTEMS, [], SEAMS, NATIVE, SOURCES)


def dep(writer, reader, item="Player::energy", phase="units"):
    return {"writer": writer, "reader": reader, "item": item, "phase": phase, "class": "immediate", "runs": "3",
            "example": "s@1", "flags": ""}


def page(deps=(), pass_reads=(), **kw):
    return sc.Page(program(**kw), list(deps), list(pass_reads))


class Marks(unittest.TestCase):
    def test_pass_and_entity_extent(self):
        marks = sc.file_marks(UNITS)
        self.assertEqual([(m.kind, m.line, m.end, m.name) for m in marks],
                         [("pass", 2, 9, "units"), ("entity", 4, 8, "")])

    def test_comments_and_strings_hide_marks(self):
        text = 'void f() {\n    // AccessLogEntity();\n    g("AccessLogEntity()");\n}\n'
        self.assertEqual(sc.file_marks(text), [])

    def test_second_entity_in_one_block_ends_the_first(self):
        text = "void f() {\n  for (;;) {\n    AccessLogEntity();\n    a();\n    AccessLogEntity();\n    b();\n  }\n}\n"
        self.assertEqual([(m.line, m.end) for m in sc.file_marks(text)], [(3, 4), (5, 7)])


class Orders(unittest.TestCase):
    def test_phases_and_pass(self):
        built = sc.build(program())
        phases = dict(built["phases"])
        self.assertEqual([n.label for n in phases["units"]], ["units.UpdateAll"])
        self.assertEqual(phases["net"], [])
        unit_pass = next(p for p in built["passes"] if p.name == "units")
        self.assertEqual((unit_pass.phase, unit_pass.sub, unit_pass.holder), ("units", "units", "units.UpdateAll"))
        entity = next(part for part in unit_pass.parts if part.kind == "entity")
        self.assertEqual([n.label for n in entity.steps], ["economy.Spend", "economy.Query", "orders.Run"])

    def test_nested_effects(self):
        steps, _ = program().entry("OrdersSeam::Run")
        self.assertEqual([(n.kind, n.label) for n in steps], [("effect", "draw rng")])


class PhaseFunctions(unittest.TestCase):
    def labels(self, caller_calls):
        fns = functions() + [fn("SchedUnits", "src/sched.cpp", 1, 3)]
        fns[0]["calls"] = caller_calls
        subs = SUBSYSTEMS + [{"function": "SchedUnits", "file": "src/sched.cpp", "subsystem": "game", "rule": "phase:UpdateAll"}]
        p = sc.Program(fns, subs, [], SEAMS, NATIVE, dict(SOURCES, **{"src/sched.cpp": UNITS}))
        tick = p.fns["RunTick"][0]
        return [(n.kind, n.label, n.sub) for n in p.expand(tick, "game", lines=[(1, 13)])]

    def test_a_call_to_a_phase_function_is_the_slots_entry_point(self):
        slot = self.labels([(4, "indirect_call", seam("UnitsSeam", "UpdateAll"), False)])
        direct = self.labels([(4, "call", "SchedUnits", False)])
        self.assertEqual(direct, slot)
        self.assertEqual(direct, [("entry", "units.UpdateAll", "units")])

    def test_the_implementation_of_the_slot_is_inlined(self):
        fns = functions() + [fn("SchedUnits", "src/sched.cpp", 1, 3, [(2, "call", "Run2", False)])]
        fns[1]["calls"] = [(2, "call", "SchedUnits", False)]
        subs = SUBSYSTEMS + [{"function": "SchedUnits", "file": "src/sched.cpp", "subsystem": "game", "rule": "phase:UpdateAll"}]
        p = sc.Program(fns, subs, [], SEAMS, NATIVE, SOURCES)
        update_all = p.fns["UpdateAll"][0]
        self.assertEqual([n.kind for n in p.expand(update_all, "units")], [])


class Classes(unittest.TestCase):
    def classes(self, **kw):
        p = page(**kw)
        return {label: sorted(c) for (_, label), c in p.calls.items()}

    def test_classes(self):
        self.assertEqual(self.classes(), {"economy.Spend": ["intent"], "economy.Query": ["view read"],
                                          "orders.Run": ["intent"]})

    def test_used_and_writing_is_mixed(self):
        self.assertEqual(self.classes(query_writes=True)["economy.Query"], ["mixed"])

    def spend_class(self, args, writes=(), forwards=(), native=NATIVE, extra=()):
        fns = functions() + list(extra)
        fns[1]["calls"][0] = [5, "indirect_call", seam("EconomySeam", "Spend"), args]
        fns[2]["param_writes"] = list(writes)
        fns[2]["forwards"] = list(forwards)
        subs = SUBSYSTEMS + [{"function": f["function"], "file": f["file"], "subsystem": "economy"} for f in extra]
        page = sc.Page(sc.Program(fns, subs, [], SEAMS, native, SOURCES), [], [])
        return set(page.calls[("units", "economy.Spend")])

    def test_argument_written_through_is_a_used_value(self):
        self.assertEqual(self.spend_class([[0, False]], writes=[0]), {"mixed"})

    def test_state_field_passed_as_an_input_is_not(self):
        self.assertEqual(self.spend_class([[0, False]]), {"intent"})
        self.assertEqual(self.spend_class([[0, True]]), {"intent"})

    def test_write_through_a_callee_counts(self):
        fill = fn("Fill", "src/economy.cpp", 5, 7)
        fill["param_writes"] = [1]
        self.assertEqual(self.spend_class([[0, False]], forwards=[["call", "Fill", 1, 0]], extra=[fill]), {"mixed"})
        self.assertEqual(self.spend_class([[0, False]], forwards=[["call", "Fill", 0, 0]], extra=[fill]), {"intent"})

    def test_argument_handed_to_unknown_code_counts(self):
        self.assertEqual(self.spend_class([[0, False]], forwards=[["call", "push_back", -1, 0]]), {"mixed"})
        self.assertEqual(self.spend_class([[0, False]], forwards=[["call", "operator=", 1, 0]]), {"intent"})

    def test_forwarding_cycle(self):
        cyc_f = fn("CycF", "src/economy.cpp", 5, 7)
        cyc_g = fn("CycG", "src/economy.cpp", 5, 7)
        cyc_f["forwards"] = [["call", "CycG", 0, 0]]
        cyc_g["forwards"] = [["call", "CycF", 0, 0]]
        spend = [["call", "CycF", 0, 0]]
        self.assertEqual(self.spend_class([[0, False]], forwards=spend, extra=[cyc_f, cyc_g]), {"intent"})
        cyc_g["param_writes"] = [0]
        self.assertEqual(self.spend_class([[0, False]], forwards=spend, extra=[cyc_f, cyc_g]), {"mixed"})

    def test_record_a_method_works_on_is_not_a_used_value(self):
        native = NATIVE + "static void __stdcall Spend(Account* self, int amount)\n"
        self.assertEqual(self.spend_class([[0, False]], writes=[0], native=native), {"intent"})
        self.assertEqual(self.spend_class([[0, False], [1, False]], writes=[0, 1], native=native), {"mixed"})

    def test_branches_make_a_query(self):
        p = program()
        p.fns["Query"][0].branches = 1
        node = sc.Node("entry", "economy.Query", "economy", True, "UpdateAll", "EconomySeam::Query")
        self.assertEqual(sc.Effects(p).classify(node), "query")

    def test_tick_calls_are_not_listed(self):
        self.assertNotIn(("game", "units.UpdateAll"), page().calls)


class Splits(unittest.TestCase):
    def test_split_by_item(self):
        (d, found), = page([dep("economy", "orders")]).placed
        self.assertEqual((found.kind, found.where, found.first, found.second, found.by_subsystem),
                         ("split", "units, each entity", "economy.Spend", "orders.Run", False))

    def test_unnamed_item_is_placed_by_subsystem(self):
        (d, found), = page([dep("economy", "orders", item="Game: region_1")]).placed
        self.assertEqual((found.kind, found.by_subsystem), ("split", True))

    def test_caller_reads_back(self):
        (d, found), = page([dep("economy", "units")], units_reads=True).placed
        self.assertEqual((found.kind, found.first), ("apply", "economy.Spend"))

    def test_reader_before_writer_is_not_placed(self):
        p = page([dep("orders", "economy")])
        self.assertEqual(p.placed[0][1], None)
        self.assertIn("no split point for the immediate row orders -> economy, Player::energy, phase units",
                      p.problems())

    def test_same_subsystem_and_other_classes_ignored(self):
        rows = [dep("economy", "economy"), dict(dep("economy", "orders"), **{"class": "ordered"}),
                dep("economy", "presentation")]
        self.assertEqual(page(rows).placed, [])

    def test_reader_reached_only_outside_its_interface(self):
        fns = functions()
        fns[1]["calls"][2] = [7, "call", "OnSpent", False]
        fns.append(fn("OnSpent", "src/orders.cpp", 1, 4, items=[("field_read", "Player::energy")]))
        subs = SUBSYSTEMS + [{"function": "OnSpent", "file": "src/orders.cpp", "subsystem": "orders"}]
        with fixed():
            p = sc.Page(sc.Program(fns, subs, [], SEAMS, NATIVE, SOURCES), [dep("economy", "orders")], [])
            (d, found), = p.placed
            self.assertEqual((found.kind, found.first, found.second, found.first_at, found.second_at),
                             ("split", "economy.Spend", "a call into orders outside its interface", 1, 3))
            self.assertIn("| economy | orders | units, each entity | split | `economy.Spend` (step 1) | a call into orders "
                          "outside its interface (step 3) |", sc.render(p))

    def test_a_route_handler_is_a_delivery_not_a_call_outside_an_interface(self):
        fns = functions()
        fns[1]["calls"][2] = [7, "call", "OnSpent", False]
        fns.append(fn("OnSpent", "src/orders.cpp", 1, 4, items=[("field_read", "Player::energy")]))
        subs = SUBSYSTEMS + [{"function": "OnSpent", "file": "src/orders.cpp", "subsystem": "orders"}]
        route = [{"caller": "Publish", "target": "OnSpent", "reason": "route table entry, s_routes (src/game/routes.cpp)"}]
        with fixed():
            p = sc.Page(sc.Program(fns, subs, route, SEAMS, NATIVE, SOURCES), [dep("economy", "orders")], [])
            (d, found), = p.placed
            self.assertEqual((found.kind, found.first, found.second, found.first_at, found.second_at),
                             ("split", "economy.Spend", "the delivery of a queued effect to a handler of orders", 1, 3))
            text = sc.render(p)
            self.assertIn("1. the delivery of a queued effect to a handler of orders", text)
            self.assertNotIn("a call into orders outside its interface (step", text)

    def test_across_entities(self):
        p = page([dep("economy", "orders")], [{"pass": "units", "item": "Player::energy", "reader": "orders"}])
        (key, rows, across), = p.groups()["units"]
        self.assertEqual((rows, across), (1, 1))


ROUTE_TABLE = """static const SchedRoute s_routes[] = {
    {SCHED_UNITS, ORDERS_RUN, SCHED_ORDERS, OnUnits, 1},
    {SCHED_ECONOMY, ORDERS_SPENT, SCHED_ORDERS, OnEconomy, 0},
};
"""


def routed(deliver=False, units_source=None):
    """UpdateAll publishes through the scheduler (or delivers its inboxes), whose route table holds a handler for
    units' event and one for economy's."""
    fns = functions()
    fns[1]["calls"][2] = [7, "call", "SchedDeliver" if deliver else "SchedPublish", False]
    fns += [fn("SchedPublish", "src/game/scheduler.cpp", 1, 3, [(2, "indirect_call", "route->handler", False)]),
            fn("SchedDeliver", "src/game/scheduler.cpp", 5, 7, [(6, "indirect_call", "entry.handler", False)]),
            fn("OnUnits", "src/orders.cpp", 1, 2, items=[("field_read", "Player::energy")]),
            fn("OnEconomy", "src/orders.cpp", 3, 4, items=[("field_read", "Player::energy")])]
    subs = SUBSYSTEMS + [{"function": f, "file": path, "subsystem": sub} for f, path, sub in (
        ("SchedPublish", "src/game/scheduler.cpp", "game"), ("SchedDeliver", "src/game/scheduler.cpp", "game"),
        ("OnUnits", "src/orders.cpp", "orders"), ("OnEconomy", "src/orders.cpp", "orders"))]
    edges = [{"caller": caller, "target": h, "reason": "route table entry, s_routes (src/game/routes.cpp)"}
             for caller in ("SchedPublish", "SchedDeliver") for h in ("OnUnits", "OnEconomy")]
    sources = dict(SOURCES, **{sc.ROUTES: ROUTE_TABLE, "src/game/scheduler.cpp": "\n" * 7})
    if units_source is not None:
        sources["src/units.cpp"] = units_source
    p = sc.Program(fns, subs, edges, SEAMS, NATIVE, sources)
    return [n.label for n in p.expand(p.lookup("UpdateAll")[0], "units") if n.kind == "direct" and n.delivery]


class Routes(unittest.TestCase):
    def test_a_publish_runs_only_the_handlers_of_the_publishers_events(self):
        self.assertEqual(routed(), ["OnUnits"])

    def test_a_delivery_runs_the_queued_handlers_of_the_subscribers_published_to(self):
        self.assertEqual(routed(deliver=True), ["OnEconomy"])

    def test_an_outbox_passed_to_a_publish_is_published_from(self):
        source = UNITS.replace("g_seams.orders->Run(u);", "EconomyPublishSpent(SCHED_ECONOMY, u);")
        self.assertEqual(routed(units_source=source), ["OnUnits", "OnEconomy"])

    def test_an_outbox_passed_to_emit_from_is_published_from(self):
        source = UNITS.replace("g_seams.orders->Run(u);", "EmitFrom(SCHED_ECONOMY, &u, sizeof(u));")
        self.assertEqual(routed(units_source=source), ["OnUnits", "OnEconomy"])


DELIVER_TICK = """void RunTick() {
    HarnessBeforeStep();
    SchedDeliver(SCHED_WEAPONS);
    g_seams.units->UpdateAll();
    SchedPhaseBoundary();
    HarnessPhase(0);
    HarnessPhase(1);
    HarnessPhase(2);
    HarnessPhase(3);
    HarnessPhase(4);
    HarnessPhase(5);
    HarnessPhase(6);
    HarnessPhase(7);
    SchedEndTick();
    HarnessAfterStep();
}
"""
SCHEDULER = """void SchedDeliver(int module) {
}
void SchedPhaseBoundary() {
    SchedPassDeliver(module);
}
void SchedPassDeliver(int module) {
    SchedDeliver(module);
}
void SchedEndTick() {
    SchedPhaseBoundary();
}
"""


def delivering():
    """A tick that delivers the inbox of weapons before the units pass, every inbox after it, and ends with the end of the tick."""
    sched = "src/game/scheduler.cpp"
    fns = [fn("RunTick", "src/tick.cpp", 1, 16, [(3, "call", "SchedDeliver", False),
                                                  (4, "indirect_call", seam("UnitsSeam", "UpdateAll"), False),
                                                  (5, "call", "SchedPhaseBoundary", False),
                                                  (14, "call", "SchedEndTick", False)]),
           fn("UpdateAll", "src/units.cpp", 1, 9, [(5, "indirect_call", seam("EconomySeam", "Spend"), False)]),
           fn("Spend", "src/economy.cpp", 1, 3, items=[("field_write", "Player::energy")]),
           fn("SchedDeliver", sched, 1, 2), fn("SchedPhaseBoundary", sched, 3, 5, [(4, "call", "SchedPassDeliver", False)]),
           fn("SchedPassDeliver", sched, 6, 8, [(7, "call", "SchedDeliver", False)]),
           fn("SchedEndTick", sched, 9, 11, [(10, "call", "SchedPhaseBoundary", False)])]
    subs = [{"function": f, "file": path, "subsystem": sub} for f, path, sub in (
        ("RunTick", "src/tick.cpp", "game"), ("UpdateAll", "src/units.cpp", "units"), ("Spend", "src/economy.cpp", "economy"),
        ("SchedDeliver", sched, "game"), ("SchedPhaseBoundary", sched, "game"), ("SchedPassDeliver", sched, "game"),
        ("SchedEndTick", sched, "game"))]
    sources = {"src/tick.cpp": DELIVER_TICK, "src/units.cpp": UNITS, "src/economy.cpp": "\n" * 8, sched: SCHEDULER}
    return sc.Page(sc.Program(fns, subs, [], SEAMS, NATIVE, sources), [], [])


class Deliveries(unittest.TestCase):
    def test_the_tick_shows_each_delivery_where_it_is_made(self):
        with fixed():
            rows = delivering().tick_rows()
        self.assertEqual(rows[0][2], "the inbox of weapons is delivered; `units.UpdateAll` (the pass below); "
                                     "every inbox is delivered (Routes)")
        self.assertEqual(rows[-1][2], "every inbox is delivered, and the tick ends (Routes)")

    def test_a_delivery_stands_for_the_steps_it_runs(self):
        a, b, c, d = (sc.Node("entry", name, "x") for name in "abcd")
        steps = [a, sc.Node("deliver", "every", "game", span=2), b, c, d, sc.Node("deliver", "every", "game")]
        self.assertEqual([i for i, _ in sc.shown(steps)], [0, 1, 4, 5])
        self.assertEqual([n.label for n in sc.listing(steps)], ["a", "every", "d", "every"])
        self.assertEqual([sc.Splits.position(steps, i) for i in (0, 2, 3, 4)], [1, 2, 2, 3])
        self.assertEqual(sc.Splits.listed(steps, 4), 3)
        self.assertEqual(sc.deliver_text(steps[1]), "every inbox is delivered (Routes)")
        self.assertEqual(sc.deliver_text(sc.Node("deliver", "wind_meteors", "game")), "the inbox of wind_meteors is delivered")

    def test_the_section_states_one_order(self):
        text = " ".join("\n".join(sc.routes_section(Routes.SOURCE, Routes.MODULES)).split())
        self.assertEqual(text.count("engine, economy, units"), 1)
        self.assertIn("**Every inbox is delivered:**", text)
        self.assertIn("**The inbox of a subsystem is delivered:**", text)
        self.assertIn("is delivered before the queued network packets are sent", text)


class Problems(unittest.TestCase):
    def test_loops_must_match_the_marks(self):
        with fixed(LOOPS={("units", 1): "x", ("ghost", 1): "y"}):
            self.assertEqual(page().problems(), ["LOOPS describes pass ghost, loop 1, which the marks do not hold"])
        with fixed(LOOPS={}):
            self.assertEqual(page().problems(), ["pass units, loop 1 has no description in LOOPS"])

    def test_tick_steps_must_be_called(self):
        with fixed(TICK_STEPS={"Gone": "x"}):
            self.assertEqual(page().problems(), ["TICK_STEPS describes Gone, which the tick does not call"])

    def test_load_steps_must_match_the_load(self):
        with fixed(LOAD_STEPS={"economy.Spend": "x", "units.Gone": "y"}):
            self.assertEqual(page().problems(), ["LOAD_STEPS describes units.Gone, which the load does not call"])
        with fixed(LOAD_STEPS={}):
            self.assertEqual(page().problems(), ["the load calls economy.Spend, which LOAD_STEPS does not describe"])

    def test_intent_with_no_write_is_reported(self):
        p = program()
        p.fns["Spend"][0].items = set()
        with fixed():
            self.assertEqual(sc.Page(p, [], []).problems(),
                             ["economy.Spend is called as an intent but no write is found in it: it may hand back a value "
                              "the caller uses; class it, or give the reason in SILENT_INTENTS"])
        with fixed(SILENT_INTENTS={"economy.Spend": "a notification."}):
            self.assertEqual(sc.Page(p, [], []).problems(), [])
            self.assertIn("| `economy.Spend` | a notification. |", sc.render(sc.Page(p, [], [])))

    def test_listed_intent_that_writes_is_reported(self):
        with fixed(SILENT_INTENTS={"economy.Spend": "x"}):
            self.assertEqual(page().problems(), ["SILENT_INTENTS lists economy.Spend, which is no intent without a write"])


class Render(unittest.TestCase):
    def render(self):
        with fixed():
            return sc.render(page([dep("economy", "orders")]))

    def test_content(self):
        text = self.render()
        self.assertIn("| 1 | units | `units.UpdateAll` (the pass below) |", text)
        self.assertIn("Phase units, through `units.UpdateAll`. It visits each unit.", text)
        self.assertIn("1. `economy.Spend`: intent\n1. `economy.Query`: view read\n1. `orders.Run`: intent\n", text)
        self.assertIn("| units | `orders.Run` | intent |", text)
        self.assertIn("| economy | orders | units, each entity | split | `economy.Spend` (step 1) | `orders.Run` (step 3) |  "
                      "| by item | 1 | 0 |", text)
        self.assertIn("### `orders.Run`\n\n1. a draw from the Park-Miller generator (`rng`)\n", text)
        self.assertIn("| economy | 0 / 1 | 0 / 0 | 0 / 1 | 0 / 0 | 1 | 0 | 1 |", text)
        self.assertIn("## The load\n", text)
        self.assertIn("|---|---|---|\n| 1 | `economy.Spend` | nothing. |\n\n### Draws from the load stream", text)

    def test_names_no_function_outside_an_interface(self):
        text = self.render()
        for name in ("RunTick", "UpdateAll()", "Player::energy", "src/", "LoadAll"):
            self.assertNotIn(name, text)


NESTED = """void UpdateAll() {
    AccessLogPassScope outer(ACCESS_PASS_UNITS_PLAYERS);
    for (int p = 0; p < 2; ++p) {
        AccessLogEntity();
        g_seams.economy->Spend(u);
        {
        AccessLogPassScope inner(ACCESS_PASS_UNITS);
        for (int i = 0; i < n; ++i) {
            AccessLogEntity();
            g_seams.orders->Run(u);
        }
        }
        x = g_seams.economy->Query(u);
    }
}
"""


def labels(steps):
    return [n.label for n in steps]


class Cycles(unittest.TestCase):
    def test_a_cut_order_is_not_kept(self):
        extra = [fn("CycA", "src/units.cpp", 20, 23, [(21, "call", "CycB", False),
                                                      (22, "indirect_call", seam("OrdersSeam", "Run"), False)]),
                 fn("CycB", "src/units.cpp", 25, 28, [(26, "call", "CycA", False),
                                                      (27, "indirect_call", seam("EconomySeam", "Spend"), False)])]
        subs = SUBSYSTEMS + [{"function": f["function"], "file": f["file"], "subsystem": "units"} for f in extra]
        p = sc.Program(functions() + extra, subs, [], SEAMS, NATIVE, SOURCES)
        self.assertEqual(labels(p.expand(p.fns["CycA"][0], "units")), ["economy.Spend", "orders.Run"])
        self.assertEqual(labels(p.expand(p.fns["CycB"][0], "units")), ["economy.Spend", "orders.Run", "economy.Spend"])


class NestedPasses(unittest.TestCase):
    def program(self):
        fns = functions()
        fns[1] = fn("UpdateAll", "src/units.cpp", 1, 15,
                    [(5, "indirect_call", seam("EconomySeam", "Spend"), False),
                     (10, "indirect_call", seam("OrdersSeam", "Run"), False),
                     (13, "indirect_call", seam("EconomySeam", "Query"), True)])
        return sc.Program(fns, SUBSYSTEMS, [], SEAMS, NATIVE, dict(SOURCES, **{"src/units.cpp": NESTED}))

    def test_inner_pass_is_a_step_of_its_parent(self):
        passes = {p.name: p for p in sc.build(self.program())["passes"]}
        outer, inner = passes["units.players"], passes["units"]
        self.assertEqual((inner.parent, inner.depth, outer.parent), ("units.players", 1, ""))
        entity = next(part for part in outer.parts if part.kind == "entity")
        self.assertEqual([(n.kind, n.label) for n in entity.steps],
                         [("entry", "economy.Spend"), ("pass", "units"), ("entry", "economy.Query")])
        self.assertEqual(labels(next(part for part in inner.parts if part.kind == "entity").steps), ["orders.Run"])

    def test_loops_name_both_passes(self):
        loops = {("units.players", 1): "each player.", ("units", 1): "each unit."}
        with fixed(LOOPS=loops):
            p = sc.Page(self.program(), [], [])
            self.assertEqual(p.problems(), [])
            self.assertIn("Nested in the pass `units.players`, where its lists name it.", sc.render(p))


SPLICE_HOLDER = """void UpdateAll() {
    AccessLogPassScope accessPass(ACCESS_PASS_UNITS_PLAYERS);
    for (int i = 0; i < n; ++i) {
        g_seams.units->Head(i);
        g_seams.economy->Query(i);
    }
}
"""
SPLICE_HEAD = """void Head(int i) {
    AccessLogEntity();
    g_seams.economy->Spend(i);
    {
        AccessLogPassScope inner(ACCESS_PASS_UNITS);
        while (more) {
            AccessLogEntity();
            g_seams.orders->Run(i);
        }
    }
    g_seams.economy->Spend(i);
}
"""


class Splices(unittest.TestCase):
    def program(self):
        fns = functions()
        fns[1] = fn("UpdateAll", "src/units.cpp", 1, 7, [(4, "indirect_call", seam("UnitsSeam", "Head"), False),
                                                         (5, "indirect_call", seam("EconomySeam", "Query"), True)])
        fns.append(fn("Head", "src/head.cpp", 1, 12, [(3, "indirect_call", seam("EconomySeam", "Spend"), False),
                                                      (8, "indirect_call", seam("OrdersSeam", "Run"), False),
                                                      (11, "indirect_call", seam("EconomySeam", "Spend"), False)]))
        subs = SUBSYSTEMS + [{"function": "Head", "file": "src/head.cpp", "subsystem": "units"}]
        native = NATIVE + "    s_units.Head = Head;\n"
        sources = dict(SOURCES, **{"src/units.cpp": SPLICE_HOLDER, "src/head.cpp": SPLICE_HEAD})
        return sc.Program(fns, subs, [], SEAMS, native, sources)

    def test_the_marks_behind_a_seam_call_are_those_of_the_loop(self):
        passes = {p.name: p for p in sc.build(self.program())["passes"]}
        outer, inner = passes["units.players"], passes["units"]
        self.assertEqual((inner.parent, inner.depth), ("units.players", 1))
        entity = next(part for part in outer.parts if part.kind == "entity")
        self.assertEqual([(n.kind, n.label) for n in entity.steps],
                         [("entry", "economy.Spend"), ("pass", "units"), ("entry", "economy.Spend"), ("entry", "economy.Query")])
        self.assertEqual(labels(next(part for part in inner.parts if part.kind == "entity").steps), ["orders.Run"])

    def test_the_callee_is_among_the_functions_a_part_runs(self):
        outer = next(p for p in sc.build(self.program())["passes"] if p.name == "units.players")
        entity = next(part for part in outer.parts if part.kind == "entity")
        self.assertIn(("Head", "src/head.cpp", 1), entity.own)


class Placements(unittest.TestCase):
    def placed(self, p, row):
        (_, found), = sc.Page(p, [row], []).placed
        return found

    def test_writer_step_that_reaches_the_read_is_named(self):
        p = program()
        p.fns["Spend"][0].calls = [[2, "field_write", "Player::energy", False],
                                   [3, "indirect_call", seam("OrdersSeam", "Run"), False]]
        found = self.placed(p, dep("economy", "orders"))
        self.assertEqual((found.kind, found.first, found.second, found.inside),
                         ("split", "economy.Spend", "orders.Run", "economy.Spend"))
        with fixed():
            self.assertIn("| `orders.Run` (step 3) | `economy.Spend` | by item |",
                          sc.render(sc.Page(p, [dep("economy", "orders")], [])))

    def nested(self, calls):
        p = program()
        p.fns["UpdateAll"][0].calls = [[5, "indirect_call", seam("EconomySeam", "Spend"), False]]
        p.fns["Spend"][0].calls = calls
        return self.placed(p, dep("economy", "orders"))

    def test_write_before_a_nested_call_in_source_order(self):
        write = [2, "field_write", "Player::energy", False]
        run = [3, "indirect_call", seam("OrdersSeam", "Run"), False]
        found = self.nested([write, run])
        self.assertEqual((found.kind, found.where, found.second), ("before", "units, each entity, in `economy.Spend`",
                                                                   "orders.Run"))
        found = self.nested([run, write])
        self.assertEqual((found.kind, found.where, found.first, found.second),
                         ("across", "units, each entity", "economy.Spend", "economy.Spend"))

    def test_caller_write_before_a_later_call_of_a_listed_step(self):
        p = program()
        p.fns["UpdateAll"][0].calls = [[5, "indirect_call", seam("OrdersSeam", "Run"), False],
                                       [6, "field_write", "Player::energy", False],
                                       [7, "indirect_call", seam("OrdersSeam", "Run"), False]]
        found = self.placed(p, dep("units", "orders"))
        self.assertEqual((found.kind, found.first, found.second, found.second_at, found.first_after),
                         ("before", "", "orders.Run", 1, 1))
        with fixed():
            self.assertIn("| write before calling | the caller, after step 1 | `orders.Run` again, after the write |",
                          sc.render(sc.Page(p, [dep("units", "orders")], [])))

    def test_reader_before_writer_is_across_entities(self):
        p = program()
        p.fns["Run"][0].items = {("field_write", "Player::energy")}
        found = self.placed(p, dep("orders", "economy"))
        self.assertEqual((found.kind, found.first, found.second), ("across", "orders.Run", "economy.Query"))


SNIPPET = """struct A { short pitch; short bank; };
struct O { A angles; int n; };
struct Seam { void (*Fill)(int* out); void (*Peek)(const int* in); void (*Take)(O* o); int (*Count)();
               void (*Name)(char* name); void (*Pos)(int* pos); };
struct Seams { Seam* s; };
Seams g_seams;
A Get(O* o) { A p; p.pitch = o->angles.pitch; p.bank = 1; o->n = 2; return p; }
struct B { int k; B() { this->k = 0; } };
void Caller(O* o) {
    int v;
    g_seams.s->Fill(&v);
    g_seams.s->Peek(&v);
    g_seams.s->Take(o);
    g_seams.s->Count();
    o->n = g_seams.s->Count();
    g_seams.s->Name("RockUnit");
    g_seams.s->Pos(&o->n);
}
void Set(O* o, int* in, int* out) { *out = *in; o->n = 1; }
void Forward(O* o, int* p) { Set(o, 0, p); }
int strcmp(const char* a, const char* b);
int Less(float a, float b);
void Fill(int* out);
void Bump(int& r);
int Find(O* o, const char* name) { return strcmp(name, "x"); }
void Hops(O* o, char* name, float* f, int* p) { Find(o, name); Less(*f, o->n); Fill(p); Bump(o->n); }
"""


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class SyntaxTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"BT_NO_ASTCACHE": "1"}):
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src/a.cpp").write_text(SNIPPET)
            argv = ["clang-cl", "--target=i686-pc-windows-msvc", "/nologo", "-TP", "-fms-compatibility",
                    "-fms-extensions", "-fsyntax-only", "-Xclang", "-ast-dump=json", "--", str(root / "src/a.cpp")]
            cls.functions = {f["function"]: f for f in sc.analyse((root, argv, str(root)))}

    def test_used_and_out_arguments(self):
        calls = [(line, target.split("[")[-1].rstrip("]"), used) for line, kind, target, used
                 in self.functions["Caller"]["calls"] if kind == "indirect_call"]
        self.assertEqual(calls, [(11, "Seam::Fill", [[0, True]]), (12, "Seam::Peek", []), (13, "Seam::Take", []),
                                 (14, "Seam::Count", []), (15, "Seam::Count", True), (16, "Seam::Name", []),
                                 (17, "Seam::Pos", [[0, False]])])

    def test_writes_through_and_forwarded_parameters(self):
        self.assertEqual(self.functions["Set"]["param_writes"], [0, 2])
        self.assertEqual(self.functions["Forward"]["param_writes"], [])
        self.assertEqual(self.functions["Forward"]["forwards"], [["call", "Set", 0, 0], ["call", "Set", 2, 1]])

    def test_only_pointers_and_references_to_write_are_forwarded(self):
        self.assertEqual(self.functions["Find"]["forwards"], [])
        self.assertEqual(self.functions["Hops"]["forwards"],
                         [["call", "Find", 0, 0], ["call", "Fill", 0, 3], ["call", "Bump", 0, 0]])

    def test_write_is_ordered_after_the_value_it_stores(self):
        steps = [(kind, target) for line, kind, target, _ in self.functions["Caller"]["calls"] if line == 15]
        self.assertEqual(steps[-2:], [("indirect_call", "indirect via int (*)() [Seam::Count]"), ("field_write", "O::n")])

    def test_local_and_constructed_objects_are_not_written(self):
        self.assertEqual(sorted(self.functions["Get"]["items"]), [("field_read", "A::pitch"), ("field_write", "O::n")])
        self.assertEqual(self.functions["B::B"]["items"], [])


class Visitors(unittest.TestCase):
    def labels(self, sweep, sub, edges=None, sweeps=("EconSweep", "OrdersSweep")):
        fns = [fn("Walk", "src/walk.cpp", 1, 4, [(2, "indirect_call", "virtual Visitor::Visit", False)]),
               fn("AVisitor::Visit", "src/a.cpp", 1, 3, [(2, "call", "RandomInt", True)]),
               fn("BVisitor::Visit", "src/b.cpp", 1, 3, [(2, "call", "Spend", False)]),
               fn("EconSweep", "src/e.cpp", 1, 3, [(2, "call", "Walk", False)]),
               fn("OrdersSweep", "src/o.cpp", 1, 3, [(2, "call", "Walk", False)]),
               fn("Spend", "src/economy.cpp", 1, 3, items=[("field_write", "Player::energy")])]
        subs = [{"function": "Walk", "file": "src/walk.cpp", "subsystem": "game"},
                {"function": "AVisitor::Visit", "file": "src/a.cpp", "subsystem": "economy"},
                {"function": "BVisitor::Visit", "file": "src/b.cpp", "subsystem": "orders"},
                {"function": "EconSweep", "file": "src/e.cpp", "subsystem": "economy"},
                {"function": "OrdersSweep", "file": "src/o.cpp", "subsystem": "orders"},
                {"function": "Spend", "file": "src/economy.cpp", "subsystem": "economy"}]
        reasons = edges or [("AVisitor::Visit", "EconSweep (src/e.cpp)"), ("BVisitor::Visit", "OrdersSweep (src/o.cpp)")]
        rows = [{"caller": "Walk", "target": t, "reason": "visitor passed at " + r} for t, r in reasons]
        sources = dict(SOURCES, **{f: "\n" * 10 for f in ("src/walk.cpp", "src/a.cpp", "src/b.cpp", "src/e.cpp", "src/o.cpp")})
        p = sc.Program(fns, subs, rows, SEAMS, NATIVE, sources)
        return [(n.kind, n.label) for n in p.expand(p.fns[sweep][0], sub)]

    def test_each_sweep_sees_only_its_own_visitor(self):
        self.assertEqual(self.labels("EconSweep", "economy"), [("effect", "draw rng")])
        self.assertEqual(self.labels("OrdersSweep", "orders"), [("direct", "Spend")])

    def test_a_visitor_of_the_other_sweep_is_not_followed(self):
        self.assertNotIn(("direct", "BVisitor::Visit"), self.labels("EconSweep", "economy"))
        self.assertNotIn(("direct", "AVisitor::Visit"), self.labels("OrdersSweep", "orders"))

    def test_a_row_naming_the_visitor_itself_keeps_every_caller(self):
        edges = [("AVisitor::Visit", "AVisitor::Visit (src/a.cpp)")]
        self.assertEqual(self.labels("OrdersSweep", "orders", edges), [("direct", "AVisitor::Visit")])


class Main(unittest.TestCase):
    def run_main(self, args, doc):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sc, "load", lambda build_dir, jobs: page([dep("economy", "orders")])), fixed(), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sc.main(args + ["--doc", str(doc)])
        return code, out.getvalue() + err.getvalue()

    def test_write_then_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "schedule.md"
            self.assertEqual(self.run_main(["--write"], doc)[0], 0)
            self.assertEqual(self.run_main(["--check"], doc), (0, "schedule: %s is current\n" % doc))

    def test_check_fails_on_stale_doc(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "schedule.md"
            doc.write_text("old\n")
            code, out = self.run_main(["--check"], doc)
            self.assertEqual(code, 1)
            self.assertIn("is stale", out)

    def test_check_fails_on_missing_doc(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_main(["--check"], Path(tmp) / "none.md")[0], 1)


HELPER = """struct Seam { int (__stdcall* Near)(int skip); };
struct Seams { Seam* seam; };
extern Seams g_seams;
template <class F> inline void ForEach(F visit) { for (int i = g_seams.seam->Near(0); i > 0; i--) visit(i); }
"""

OTHER = """template <class F> inline void Elsewhere(F visit) { visit(g_seams.seam->Near(1)); }
"""


@unittest.skipUnless(shutil.which("clang-cl"), "clang-cl is not installed")
class SeamHelperTemplates(unittest.TestCase):
    def test_a_template_under_src_seams_is_walked_and_others_are_not(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"BT_NO_ASTCACHE": "1"}):
            root = Path(tmp)
            (root / "src/seams").mkdir(parents=True)
            (root / "src/seams/each.h").write_text(HELPER)
            (root / "src/other.h").write_text(OTHER)
            (root / "src/a.cpp").write_text('#include "seams/each.h"\n#include "other.h"\n'
                                            "void Caller() { ForEach([](int) {}); Elsewhere([](int) {}); }\n")
            argv = ["clang-cl", "--target=i686-pc-windows-msvc", "/nologo", "-TP", "-fms-compatibility",
                    "-fms-extensions", "-fsyntax-only", "-Xclang", "-ast-dump=json", "--", str(root / "src/a.cpp")]
            functions = {f["function"]: f for f in sc.analyse((root, argv, str(root)))}
        self.assertEqual([t.split("[")[-1].rstrip("]") for _, kind, t, _ in functions["ForEach"]["calls"] if kind == "indirect_call"],
                         ["Seam::Near"])
        self.assertNotIn("Elsewhere", functions)
        self.assertIn("ForEach", [t for _, kind, t, _ in functions["Caller"]["calls"] if kind == "call"])


class Routes(unittest.TestCase):
    """The Routes section lists the route table in its order, by subsystem and kind, never by handler."""

    SOURCE = """static const SchedRoute s_routes[] = {
    {SCHED_UNITS, ECONOMY_RESET, SCHED_ECONOMY, EconomyInbox, 0},
    {SCHED_LOS_RADAR, MAP_EFFECT_X, SCHED_WIND_METEORS, WindOnX, 1},
};"""
    MODULES = "SCHED_ECONOMY = 1,\n    SCHED_ENGINE = 0,\n    SCHED_UNITS = 2,"

    def test_rows(self) -> None:
        self.assertEqual(sc.route_rows(self.SOURCE), [["units", "`ECONOMY_RESET`", "economy", "queued"],
                                                      ["los_radar", "`MAP_EFFECT_X`", "wind_meteors", "synchronous"]])

    def test_section(self) -> None:
        text = "\n".join(sc.routes_section(self.SOURCE, self.MODULES))
        self.assertIn("| los_radar | `MAP_EFFECT_X` | wind_meteors | synchronous |", text)
        self.assertIn("this page gives: engine, economy, units.", " ".join(text.split()))
        self.assertNotIn("Inbox", text.replace("inbox", ""))
        self.assertNotIn("WindOnX", text)

    def test_section_with_events(self) -> None:
        events = [["units", "ECONOMY_RESET", "0", "economy", "queued", "ECONOMY_RESET", "0", "as published"],
                  ["weapons", "WEAPONS_EFFECT_HIT", "273", "units", "synchronous", "UNITS_SET_NET_DIRTY", "354",
                   "unit=unit; set=@hit_notice_bit(enemyDamage,friendlyDamage); fields=A|B"]]
        text = "\n".join(sc.routes_section(self.SOURCE, self.MODULES, events, {"hit_notice_bit": "0x4000 or 0x2000."}))
        self.assertIn("| units | `ECONOMY_RESET` | economy | queued | ECONOMY_RESET | as published |", text)
        self.assertIn("| weapons | `WEAPONS_EFFECT_HIT` | units | synchronous | `UNITS_SET_NET_DIRTY` | "
                      "`unit=unit; set=@hit_notice_bit(enemyDamage,friendlyDamage); fields=A\\|B` |", text)
        self.assertIn("- `@hit_notice_bit`: 0x4000 or 0x2000.", text)
        self.assertIn("What a delivery hands the subscriber", text)


if __name__ == "__main__":
    unittest.main()
