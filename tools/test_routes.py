"""Tests for routes.py.

    uv run tools/test_routes.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes

SOURCE = """
    {SCHED_MAP, LOS_RADAR_CELL_HEIGHTS, SCHED_LOS_RADAR, LosRadarInbox, 0},
    {SCHED_WIND_METEORS, WIND_METEORS_EFFECT_SPAWN, SCHED_ENGINE, EngineInbox, 1},
"""
VALUES = {"LOS_RADAR_CELL_HEIGHTS": 132, "WIND_METEORS_EFFECT_SPAWN": 80}


class RoutesTest(unittest.TestCase):
    def test_a_routes_source_parses_into_rows_in_order(self):
        self.assertEqual(routes.parse(SOURCE, VALUES), [
            ["map", "LOS_RADAR_CELL_HEIGHTS", "132", "los_radar", "queued"],
            ["wind_meteors", "WIND_METEORS_EFFECT_SPAWN", "80", "engine", "synchronous"]])

    def test_an_unknown_kind_fails_naming_it(self):
        with self.assertRaisesRegex(ValueError, "LOS_RADAR_CELL_HEIGHTS"):
            routes.parse(SOURCE, {"WIND_METEORS_EFFECT_SPAWN": 80})

    def test_the_csv_has_a_header_and_a_row_per_route(self):
        text = routes.render(routes.parse(SOURCE, VALUES))
        self.assertEqual(text.splitlines()[0], "publisher,kind,value,subscriber,delivery")
        self.assertEqual(len(text.splitlines()), 3)

    def test_enum_values_follow_c(self):
        values = routes.kind_values()
        self.assertEqual(values["LOS_RADAR_CELL_HEIGHTS"], 132)
        self.assertEqual(values["WIND_METEORS_EFFECT_SPAWN"], 80)


HANDLER = """
    if (size < sizeof(WeaponsHealth))
        return;
    const WeaponsHealth* effect = static_cast<const WeaponsHealth*>(event);
    UnitsSetHealth e;
    e.h = UnitsHeaderOf(UNITS_SET_HEALTH);
    e.h.unit = effect->h.unit;
    e.health = effect->health;
    e.dying = (unsigned int)(effect->dying & 1);
    UnitsInbox(&e, sizeof(e));
"""


REPAIR = """
    if (size < sizeof(OrdersRepair))
        return;
    const OrdersRepair* effect = static_cast<const OrdersRepair*>(event);
    UnitsRepair e;
    e.h = UnitsHeaderOf(UNITS_REPAIR);
    e.h.unit = effect->h.unit;
    e.builder = effect->builder;
    e.amount = %s;
    UnitsInbox(&e, sizeof(e));
"""

INBOX = """
    const EconomyEventHeader* e = static_cast<const EconomyEventHeader*>(event);
    HarnessEconomyEvent(e, size, g_seams.economy->Apply(e, size));
"""


class MappingTest(unittest.TestCase):
    def rows(self):
        return [r for r in routes.full_rows()]

    def test_the_csv_is_what_the_handlers_give(self):
        text = routes.OUTPUT.read_text()
        self.assertEqual(routes.render(self.rows()), text)

    def test_the_rows_of_the_csv_have_no_problem(self):
        self.assertEqual(routes.problems(self.rows()), [])

    def test_every_handler_of_the_seams_is_in_a_route(self):
        source = (routes.ROOT / routes.schedule.ROUTES).read_text()
        self.assertEqual(routes.unlisted_handlers(source, routes.sources()), [])
        without = source.replace("UnitsOnWeaponsHit", "UnitsOnWeaponsBusy")
        self.assertEqual(routes.unlisted_handlers(without, routes.sources()), ["UnitsOnWeaponsHit"])

    def test_a_plain_handler_is_read_into_copies_and_constants(self):
        routes.RULES["(effect->dying&1)"] = "low_bit"
        try:
            (kind, struct, mapping, effect, zeroed, inbox, assigned), = routes.derive("h", HANDLER)
        finally:
            del routes.RULES["(effect->dying&1)"]
        self.assertEqual((kind, struct, effect, inbox), ("UNITS_SET_HEALTH", "UnitsSetHealth", "WeaponsHealth", "units"))
        self.assertEqual(mapping, "unit=unit; health=health; dying=@low_bit(dying)")

    def test_a_computed_expression_without_a_rule_is_refused(self):
        with self.assertRaisesRegex(routes.RouteError, "no rule of RULES"):
            routes.derive("h", HANDLER)

    def test_a_narrowing_cast_is_no_plain_copy(self):
        for cast in ("(short)", "(unsigned short)", "(char)"):
            with self.assertRaisesRegex(routes.RouteError, "no rule of RULES"):
                routes.derive("h", HANDLER.replace("effect->health", cast + "effect->health"))

    def test_a_cast_that_changes_no_bit_is_a_plain_copy(self):
        (_, _, mapping, *_rest), = routes.derive("h", HANDLER.replace("effect->health", "(unsigned int)effect->health")
                                                 .replace("(unsigned int)(effect->dying & 1)", "effect->dying"))
        self.assertEqual(mapping, "unit=unit; health=health; dying=dying")

    def test_a_cast_of_a_float_is_no_plain_copy(self):
        (_, _, mapping, *_rest), = routes.derive("h", REPAIR % "effect->amount")
        self.assertEqual(mapping, "unit=unit; builder=builder; amount=amount")
        for cast in ("(int)", "(unsigned int)", "(short)"):
            with self.assertRaisesRegex(routes.RouteError, "no rule of RULES"):
                routes.derive("h", REPAIR % (cast + "effect->amount"))

    def test_a_copy_between_an_integer_and_a_float_is_refused(self):
        with self.assertRaisesRegex(routes.RouteError, "converts builder"):
            routes.derive("h", REPAIR.replace("e.amount = %s", "e.amount = effect->builder") % ())

    def test_dropping_a_cast_of_a_named_rule_fails_the_check(self):
        funcs = dict(routes.sources())
        params, body = funcs["UnitsOnWeaponsNotice"]
        self.assertIn("(unsigned short)NoticeBit", body)
        funcs["UnitsOnWeaponsNotice"] = (params, body.replace("(unsigned short)NoticeBit", "NoticeBit"))
        with self.assertRaisesRegex(routes.RouteError, "no rule of RULES"):
            routes.full_rows(funcs=funcs)

    def test_a_handler_with_a_block_is_refused(self):
        with self.assertRaisesRegex(routes.RouteError, "HAND"):
            routes.derive("h", "if (size < 4) { return; }")

    def test_a_changed_handler_fails_its_hand_row(self):
        funcs = dict(routes.sources())
        params, body = funcs["PlayersOnEconomyShare"]
        funcs["PlayersOnEconomyShare"] = (params, body + " ")
        self.assertEqual(routes.digest(body), routes.digest(body + " "))
        funcs["PlayersOnEconomyShare"] = (params, body.replace("announce = 1", "announce = 0"))
        with self.assertRaisesRegex(routes.RouteError, "PlayersOnEconomyShare"):
            routes.full_rows(funcs=funcs)

    def test_a_plain_inbox_passes_and_one_that_does_more_is_refused(self):
        routes.check_inbox("EconomyInbox", INBOX, "economy")
        with self.assertRaisesRegex(routes.RouteError, "does more"):
            routes.check_inbox("EconomyInbox", INBOX + "    Extra();", "economy")
        with self.assertRaisesRegex(routes.RouteError, "does more"):
            routes.check_inbox("EconomyInbox", INBOX, "units")

    def test_the_inbox_that_does_more_is_pinned(self):
        funcs = dict(routes.sources())
        params, body = funcs["UnitsInbox"]
        funcs["UnitsInbox"] = (params, body.replace("LoadDataEnd();", ""))
        with self.assertRaisesRegex(routes.RouteError, "UnitsInbox"):
            routes.check_pins(funcs)

    def test_a_helper_that_changed_fails_its_pin(self):
        key = ("src/game/map_events.h", "MapPassMapsOf")
        original = routes.PINS[key]
        routes.PINS[key] = "0" * 12
        try:
            with self.assertRaisesRegex(routes.RouteError, "MapPassMapsOf"):
                routes.check_pins(routes.sources())
        finally:
            routes.PINS[key] = original

    def bad(self, kind, change):
        rows = [list(r) for r in self.rows() if r[1] == kind and r[5] != r[1]]
        row = rows[0]
        change(row)
        return routes.problems([row])

    def test_a_kind_of_another_header_is_a_problem(self):
        found = self.bad("WEAPONS_EFFECT_HIT", lambda r: r.__setitem__(5, "ORDERS_PARALYZE"))
        self.assertTrue(any("is no kind of the header" in line for line in found), found)

    def test_a_value_that_is_not_the_headers_is_a_problem(self):
        found = self.bad("WEAPONS_EFFECT_HIT", lambda r: r.__setitem__(6, "355"))
        self.assertTrue(any("is no kind of the header" in line for line in found), found)

    def test_a_field_the_payload_lacks_is_a_problem(self):
        found = self.bad("WEAPONS_EFFECT_HEALTH", lambda r: r.__setitem__(7, "unit=unit; hp=health"))
        self.assertTrue(any("hp is no field of the payload of UNITS_SET_HEALTH" in line for line in found), found)

    def test_a_source_the_publisher_lacks_is_a_problem(self):
        found = self.bad("WEAPONS_EFFECT_HEALTH", lambda r: r.__setitem__(7, "unit=unit; health=hp; dying=dying"))
        self.assertTrue(any("hp is no field of the payload of WEAPONS_EFFECT_HEALTH" in line for line in found), found)

    def test_a_slot_row_names_the_slots_parameters(self):
        found = self.bad("MAP_EFFECT_CELLS_CHANGED", lambda r: r.__setitem__(7, "left=rect[0]; top=rect[1]"))
        self.assertTrue(any("takes" in line for line in found), found)

    def test_a_rule_without_a_doc_is_a_problem(self):
        found = self.bad("WEAPONS_EFFECT_HIT", lambda r: r.__setitem__(7, "unit=unit; clear=0; set=@mystery(enemyDamage)"))
        self.assertTrue(any("mystery" in line for line in found), found)

    def test_as_published_names_the_kind_itself(self):
        row = [r for r in self.rows() if r[7] == routes.AS_PUBLISHED][0]
        row = list(row)
        row[5] = "ECONOMY_LOAD" if row[1] != "ECONOMY_LOAD" else "ECONOMY_RESET"
        self.assertTrue(any("as published" in line for line in routes.problems([row])))

    def test_the_translating_routes_name_what_the_issue_names(self):
        by = {(r[0], r[1], r[5]): r for r in self.rows()}
        self.assertEqual(by[("weapons", "WEAPONS_EFFECT_ATTACKED", "UNITS_ATTACKED_SPEECH")][6], "388")
        self.assertIn("hit_notice_bit(enemyDamage,friendlyDamage)", by[("weapons", "WEAPONS_EFFECT_HIT", "UNITS_SET_NET_DIRTY")][7])


if __name__ == "__main__":
    unittest.main()
