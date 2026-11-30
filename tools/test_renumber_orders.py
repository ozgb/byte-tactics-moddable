"""Tests for renumber_orders.py, on a hand-written recording.

    uv run tools/test_renumber_orders.py
"""

import unittest

import renumber_orders

TABLE = """call 1 RunOrders
  r SimGlobals.g_missionOrderTableVec [3/3]
  r SimGlobals.g_missionOrderTableVec[0].name ""
  r SimGlobals.g_missionOrderTableVec[0].notify orderNotify[0]
  r SimGlobals.g_missionOrderTableVec[1].name "Activate"
  r SimGlobals.g_missionOrderTableVec[1].notify orderNotify[4]
  r SimGlobals.g_missionOrderTableVec[2].name "BuildingBuild"
  r SimGlobals.g_missionOrderTableVec[2].notify orderNotify[7]
  r Order#1.kind 2
  r UnitDef#3.defaultmissiontype 1
call 2 Apply
  w Order#1.kind 2
  r Order#1.ticks 2
"""


class RenumberTest(unittest.TestCase):
    def test_entries_are_added_where_their_names_sort(self):
        out = renumber_orders.renumber(TABLE)
        self.assertIn("  r SimGlobals.g_missionOrderTableVec [5/5]\n", out)
        self.assertIn('  r SimGlobals.g_missionOrderTableVec[1].name "Aa_Extra"\n  r SimGlobals.g_missionOrderTableVec[1].notify orderNotify[0]\n', out)
        self.assertIn('  r SimGlobals.g_missionOrderTableVec[2].name "Activate"\n  r SimGlobals.g_missionOrderTableVec[2].notify orderNotify[4]\n', out)
        self.assertIn('  r SimGlobals.g_missionOrderTableVec[3].name "Bu_Extra"\n', out)
        self.assertIn('  r SimGlobals.g_missionOrderTableVec[4].name "BuildingBuild"\n  r SimGlobals.g_missionOrderTableVec[4].notify orderNotify[7]\n', out)

    def test_kinds_move_with_their_entries(self):
        out = renumber_orders.renumber(TABLE)
        self.assertIn("  r Order#1.kind 4\n", out)
        self.assertIn("  w Order#1.kind 4\n", out)
        self.assertIn("  r UnitDef#3.defaultmissiontype 2\n", out)
        self.assertIn("  r Order#1.ticks 2\n", out)

    def test_a_table_out_of_name_order_is_refused(self):
        with self.assertRaises(SystemExit):
            renumber_orders.renumber(TABLE.replace('"Activate"', '"Zz"'))

    def test_a_kind_past_the_table_is_refused(self):
        with self.assertRaises(SystemExit):
            renumber_orders.renumber(TABLE.replace("r Order#1.ticks 2", "r Order#1.kind 9"))


if __name__ == "__main__":
    unittest.main()
