"""Tests for replayschema.py.

    uv run tools/test_replayschema.py
"""

import copy
import csv
import functools
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import coupling
import replayschema as rs

REAL_INTERFACES = rs.INTERFACES


def row(function, kind, target):
    return {"address": "", "function": function, "file": "", "kind": kind, "target": target}


@functools.cache
def stored_annotations():
    return rs.load_annotations(fixtures=True)


def annotations():
    return copy.deepcopy(stored_annotations())


@functools.cache
def stored_rows():
    return tuple(rs.read_rows())


def read_rows():
    return [dict(r) for r in stored_rows()]


@functools.cache
def stored_generated(fixtures: bool):
    return rs.generate(read_rows(), annotations() if fixtures else None)


def generate(ann=None, fixtures=True):
    """rs.generate on the stored rows: of `ann`, or of the stored annotations (with the fixture kinds unless `fixtures` is false) built once per run and copied."""
    if ann is None and rs.INTERFACES == REAL_INTERFACES:
        return copy.deepcopy(stored_generated(fixtures))
    return rs.generate(read_rows(), ann if ann is not None else annotations() if fixtures else None)


def build(rows, ann=None, assignment=None):
    return rs.build(ann or annotations(), rows, assignment or rs.read_assignment())



LEGACY_VECTOR_SLOT = (
    "    void (__stdcall* GetVisibleEnemiesInRadius)(int player, const Vec3* pos, int radius, int flags, std::vector<Unit*, std::allocator<Unit*> >* out);\n"
    "    int (__stdcall* GetVisibleEnemiesInRadiusList)(int player, const Vec3* pos, int radius, int flags, Ref<Unit>* out, int capacity);\n")


def rs_index(ann, name):
    return [x["name"] for x in ann["services"]].index(name)


class legacy_los_radar:
    """The los_radar interface as a vector slot and a buffer slot that plays as it, with their annotations: the form `playsAs` was made for."""

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        for header in rs.INTERFACES.glob("*.h"):
            (root / header.name).write_text(header.read_text())
        text = (root / "los_radar.h").read_text()
        text = re.sub(r"    int \(__stdcall\* GetVisibleEnemiesInRadius\)[^\n]*\n", lambda m: LEGACY_VECTOR_SLOT, text, count=1)
        (root / "los_radar.h").write_text(text)
        self.patch = mock.patch.object(rs, "INTERFACES", root)
        self.patch.start()
        ann = annotations()
        slots = ann["subsystems"]["los_radar"]["slots"]
        slots["GetVisibleEnemiesInRadius"].pop("record", None)
        slots["GetVisibleEnemiesInRadius"].pop("reason", None)
        slots["GetVisibleEnemiesInRadius"]["functions"] = ["GetVisibleEnemiesInRadius", "EntryOf", "Unit::Ready"]
        reach = slots["GetVisibleEnemiesInRadius"]["args"]["out"]["reach"]
        slots["GetVisibleEnemiesInRadius"]["args"]["out"] = {"mode": "units", "dir": "out", "kind": "Unit", "reach": reach, "depth": 2}
        vec = slots["GetVisibleEnemiesInRadius"]["args"]
        slots["GetVisibleEnemiesInRadiusList"] = {"playsAs": "GetVisibleEnemiesInRadius", "functions": ["GetVisibleEnemiesInRadius", "EntryOf", "Unit::Ready"], "args": {
            "pos": dict(vec["pos"]), "out": {"mode": "units-buffer", "dir": "out", "kind": "Unit", "capacity": "capacity"}}}
        return ann

    def __exit__(self, *exc):
        self.patch.stop()
        self.dir.cleanup()
        return False


class Interface(unittest.TestCase):
    def test_slots_come_from_the_header(self):
        iface = rs.parse_interface("wind_meteors", "WindMeteorsSeam")
        names = [s["name"] for s in iface["slots"]]
        self.assertEqual(names[0], "UpdateWind")
        self.assertEqual(len(names), 8)
        self.assertEqual(iface["version"], [3, 1])
        update = iface["slots"][0]
        self.assertEqual((update["conv"], update["ret"], update["params"]), ("__cdecl", "void", [{"type": "RandStream", "name": "stream"}]))

    def test_every_member_of_seams_parses(self):
        for sub, struct in rs.seam_members():
            iface = rs.parse_interface(sub, struct)
            self.assertTrue(iface["slots"], sub)
            for s in iface["slots"]:
                for p in s["params"]:
                    self.assertTrue(p["type"] and p["name"], (sub, s["name"]))

    def test_template_parameters_stay_whole(self):
        self.assertEqual(rs.split_params("int a, std::vector<Unit*, std::allocator<Unit*> >* out"),
                         ["int a", "std::vector<Unit*, std::allocator<Unit*> >* out"])


class Sets(unittest.TestCase):
    def slot(self, rows, name, sub="wind_meteors"):
        model, errors = build(rows)
        return model["subsystems"][sub]["slots"][name]

    def test_reads_and_writes_follow_the_row_kinds(self):
        rows = [row("EnableMeteors", "global_write", "g_meteorsEnabled"),
                row("SaveMeteors", "global_read", "g_meteorActive"),
                row("InitMeteors", "global_maybe_written", "g_meteorWeaponName")]
        self.assertEqual(self.slot(rows, "Apply")["writes"], ["SimGlobals.g_meteorsEnabled"])
        self.assertEqual(self.slot(rows, "SaveMeteors")["reads"], ["SimGlobals.g_meteorActive"])
        s = self.slot(rows, "InitMeteors")
        self.assertEqual((s["reads"], s["writes"]), (["SimGlobals.g_meteorWeaponName"],) * 2)

    def test_a_draw_adds_the_generator_words(self):
        s = self.slot([row("UpdateMeteors", "call", "GameRand")], "UpdateMeteors")
        self.assertEqual(s["reads"], rs.RNG_FIELDS)
        self.assertEqual(s["writes"], rs.RNG_FIELDS)

    def test_other_functions_do_not_count(self):
        s = self.slot([row("Elsewhere", "global_write", "g_meteorActive")], "Apply")
        self.assertEqual((s["reads"], s["writes"]), ([], []))

    def test_object_fields_join_the_object_sets(self):
        model, _ = build([row("UpdateUnitWeapons", "field_read", "Player::energy"), row("UpdateUnitWeapons", "field_write", "Unit::health")])
        s = model["subsystems"]["weapons"]["slots"]["UpdateUnitWeapons"]
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        self.assertEqual([names[i] for i in s["objectReads"]], ["Player.energy"])
        self.assertEqual([names[i] for i in s["objectWrites"]], ["Unit.health"])


class Accounting(unittest.TestCase):
    def test_an_untracked_game_member_is_an_error_for_a_complete_subsystem(self):
        _, errors = build([row("UpdateMeteors", "field_read", "Game::scrollSpeed")])
        self.assertTrue(any("wind_meteors is complete but has pending untracked" in e and "Game::scrollSpeed" in e for e in errors), errors)

    def test_an_exempt_target_is_not(self):
        _, errors = build([row("UpdateMeteors", "global_read", "g_game")])
        self.assertEqual([e for e in errors if "pending" in e], [])

    def test_a_pending_subsystem_lists_what_is_left(self):
        assignment = rs.read_assignment()
        sub, struct, slot = [(m, st, x["name"]) for m, st in rs.seam_members() if m not in ("wind_meteors", "targeting", "map", "weapons", "features", "ai", "orders", "economy", "units", "players", "mission", "los_radar", "scripts")
                             for x in rs.parse_interface(m, st)["slots"] if x["name"] in assignment.get(m, [])][0]
        model, errors = build([row(slot, "field_read", "Game::scrollSpeed"), row(slot, "field_escape", "Unit::unmatched")])
        pending = model["subsystems"][sub]["pending"]
        self.assertTrue(pending["untracked"] >= 1 and pending["ruleless"] >= 1)
        self.assertEqual([e for e in errors if e.startswith(sub)], [])

    def test_a_row_with_no_rule_is_an_error_for_a_complete_subsystem(self):
        _, errors = build([row("UpdateMeteors", "field_escape", "Game::unmatched")])
        self.assertTrue(any("pending rules" in e for e in errors), errors)

    def test_a_rule_that_matches_nothing_is_an_error(self):
        _, errors = build([])
        self.assertTrue(any("matches no row" in e for e in errors), errors)

    def test_a_pointer_argument_without_an_annotation_is_pending(self):
        ann = annotations()
        del ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["args"]
        _, errors = build([], ann)
        self.assertTrue(any("Apply(event)" in e for e in errors), errors)


class Unrecorded(unittest.TestCase):
    def unannotated(self):
        ann = annotations()
        del ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["args"]
        return ann

    def test_a_slot_with_pending_work_passes_only_when_it_is_not_recorded(self):
        ann = self.unannotated()
        _, errors = build([], ann)
        self.assertTrue(any("Apply(event)" in e for e in errors), errors)
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"].update({"record": False, "reason": "engine load: a fixture"})
        model, errors = build([], ann)
        self.assertEqual([e for e in errors if "matches no row" not in e and "no slot's closure calls" not in e and not e.startswith(("map", "players", "ai", "orders", "los_radar", "movement", "units.LoadUnitTypes", "weapons.UpdateUnitWeapons"))], [])
        spec = model["subsystems"]["wind_meteors"]
        self.assertNotIn("Apply", spec["slots"])
        self.assertEqual(spec["unrecorded"], {"Apply": {"reason": "engine load: a fixture", "native": "ApplySlot"}})
        self.assertNotIn(("wind_meteors", "Apply"), model["slot_list"])

    def test_the_native_table_keeps_the_slot_in_its_place(self):
        ann = self.unannotated()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"].update({"record": False, "reason": "#711"})
        model, _ = build([], ann)
        rs.attach_raw_params(model)
        text = rs.render_slots(ann, model)
        table = text.split("g_native_wind_meteors = {")[1].split("};")[0]
        order = [s["name"] for s in rs.parse_interface("wind_meteors", model["subsystems"]["wind_meteors"]["struct"])["slots"]]
        self.assertEqual([x.strip(" ,") for x in table.split("\n") if x.strip()], [annotations()["subsystems"]["wind_meteors"]["slots"].get(n, {}).get("native", n) for n in order])

    def test_a_slot_that_is_not_recorded_needs_a_reason(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["record"] = False
        _, errors = build([], ann)
        self.assertTrue(any("Apply is not recorded and has no `reason`" in e for e in errors), errors)

    def test_a_reason_on_a_recorded_slot_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["reason"] = "engine load: a fixture"
        _, errors = build([], ann)
        self.assertTrue(any("Apply has a reason and is recorded" in e for e in errors), errors)

    def test_a_load_mark_goes_with_a_recorded_slot(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["load"] = True
        model, errors = build([], ann)
        self.assertFalse([e for e in errors if "`load`" in e or "load mark" in e], errors)
        self.assertTrue(model["subsystems"]["wind_meteors"]["slots"]["Apply"]["load"])
        self.assertNotIn("load", model["subsystems"]["wind_meteors"]["slots"]["UpdateWind"])

    def test_a_load_mark_on_an_unrecorded_slot_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"].update({"record": False, "reason": "engine load: a fixture", "load": True})
        _, errors = build([], ann)
        self.assertTrue(any("Apply is not recorded and has `load`" in e for e in errors), errors)

    def test_a_load_mark_is_only_ever_true(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["load"] = False
        _, errors = build([], ann)
        self.assertTrue(any("Apply: `load` is only ever true" in e for e in errors), errors)

    def test_a_load_slot_is_always_recorded_and_hooks_the_files_seam(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"]["load"] = True
        model, _ = build([], ann)
        rs.attach_raw_params(model)
        text = rs.render_hooks(ann, model)
        self.assertIn("kReplaySlots[slot].load != 0", text)
        self.assertIn("HookLoadFiles(s_rec_files);", text)

    def test_a_root_needs_an_integer_argument_and_a_kind_with_a_table(self):
        ann = annotations()
        ann["subsystems"]["units"]["slots"]["CreateUnit"]["args"]["typeId"]["root"] = "Game"
        _, errors = build([], ann)
        self.assertTrue(any("CreateUnit(typeId): root Game needs an integer argument and a kind with a table" in e for e in errors), errors)

    def test_a_slot_frees_only_an_object_argument(self):
        ann = annotations()
        ann["subsystems"]["scripts"]["slots"]["DeleteScript"]["frees"] = "noSuchArgument"
        _, errors = build([], ann)
        self.assertTrue(any("DeleteScript: frees names noSuchArgument" in e for e in errors), errors)

    def test_an_event_table_names_an_int_member(self):
        ann = annotations()
        ann["subsystems"]["units"]["slots"]["Apply"]["args"]["event"]["tables"] = {"UnitsCreate.noSuchMember": "UnitDef"}
        _, errors = build([], ann)
        self.assertTrue(any("`tables` of" in e and "UnitsCreate.noSuchMember, which is no int member" in e for e in errors), errors)

    def test_an_event_group_names_an_array_of_unsigned_ints_and_a_unit_ref(self):
        for mask, first, want in (("OrdersGroupCommand.mode", "OrdersGroupCommand.unit", "no array of unsigned int"),
                                  ("OrdersGroupCommand.noSuchMember", "OrdersGroupCommand.unit", "no array of unsigned int"),
                                  ("OrdersGroupCommand.units", "OrdersGroupCommand.mode", "no unit ref of the same struct"),
                                  ("OrdersGroupCommand.units", "OrdersGroupBuild.unit", "no unit ref of the same struct")):
            ann = annotations()
            ann["subsystems"]["orders"]["slots"]["ExpandGroupCommand"]["args"]["command"]["groups"] = {mask: first}
            _, errors = build([], ann)
            self.assertTrue(any("`groups` of" in e and want in e for e in errors), (mask, first, errors))

    def test_an_event_group_marks_each_word_of_the_mask_with_the_first_unit(self):
        ann = rs.with_events(annotations())
        fields = {f["name"]: f for f in ann["objects"]["OrdersGroupCommand"]["fields"]}
        self.assertEqual([(fields["units%d" % i].get("group_first"), fields["units%d" % i].get("group_word")) for i in (0, 15)], [("unit", 0), ("unit", 15)])
        self.assertNotIn("group_first", fields["queue"])

    def imported(self):
        ann = annotations()
        ann["subsystems"]["weapons"]["slots"]["FindWeaponByName"].update({"record": False, "reason": "#711"})
        return ann

    def test_an_unrecorded_slot_that_a_complete_subsystem_imports_keeps_its_import_hook(self):
        ann = self.imported()
        files, errors, model = rs.generate(read_rows(), ann)
        self.assertEqual([e for e in errors if "matches no row" not in e and not e.startswith(("map", "players", "ai", "orders", "los_radar", "movement", "units.LoadUnitTypes", "weapons.UpdateUnitWeapons"))], [])
        weapons = model["subsystems"]["weapons"]
        self.assertNotIn("FindWeaponByName", weapons["slots"])
        kept = weapons["unrecorded"]["FindWeaponByName"]
        self.assertEqual([a["mode"] for a in kept["args"]], ["text"])
        self.assertEqual((kept["reads"], kept["writes"], kept["functions"]), ([], [], []))
        hooks = files[rs.HOOKS_H]
        self.assertIn("RecWeaponsFindWeaponByName", hooks)
        self.assertIn("SlotScope scope(RSL_WEAPONS_FINDWEAPONBYNAME, SUB_WEAPONS, roots, false);", hooks)
        self.assertIn('line.Add("  i weapons.FindWeaponByName");', hooks)
        self.assertIn("s_rec_weapons.FindWeaponByName = RecWeaponsFindWeaponByName;", hooks)
        self.assertNotIn("on[SUB_WEAPONS] ||", hooks.split("s_rec_weapons.FindWeaponByName")[0].rsplit("if (", 1)[1])

    def test_an_imported_slot_that_is_not_recorded_has_no_recording_slot(self):
        files, _, model = rs.generate(read_rows(), self.imported())
        spec = model["subsystems"]["weapons"]
        self.assertNotIn(("weapons", "FindWeaponByName"), model["slot_list"])
        self.assertEqual(spec["slots"].keys() & {"FindWeaponByName"}, set())
        schema = files[rs.SCHEMA_H]
        self.assertIn("RSL_WEAPONS_FINDWEAPONBYNAME,", schema)
        self.assertIn('{ "FindWeaponByName", SUB_WEAPONS, nullptr, 0, nullptr, 0, nullptr, 0, nullptr, 0, nullptr, 0, nullptr, 0, 0 },', schema)

    def test_a_missing_argument_annotation_on_an_imported_unrecorded_slot_is_reported(self):
        ann = self.unannotated()
        ann["subsystems"]["wind_meteors"]["slots"]["Apply"].update({"record": False, "reason": "#711"})
        _, errors = build([], ann)
        self.assertEqual([e for e in errors if "pending" in e], [])
        ann["subsystems"]["weapons"]["imports"].append("wind_meteors.Apply")
        _, errors = build([], ann)
        self.assertTrue(any("wind_meteors is complete but has pending args" in e and "Apply(event)" in e for e in errors), errors)


class RecordedImports(unittest.TestCase):
    GROUPS = {"map", "los_radar", "pathfinding"}

    def check(self, imports, called=(), recorded=(), reasons=None):
        spec = {"imports": imports}
        if reasons is not None:
            spec["unrecorded_imports"] = reasons
        return rs.uncalled_imports("map", spec, set(called), set(recorded), self.GROUPS)

    def test_a_recorded_or_called_import_passes(self):
        self.assertEqual(self.check(["los_radar.GetMapCell", "map.GetGroundHeight"], called=["map.GetGroundHeight"],
                                    recorded=["los_radar.GetMapCell"]), [])

    def test_an_import_neither_recorded_nor_called_needs_a_reason(self):
        errors = self.check(["los_radar.GetMapCell", "pathfinding.CellsChanged"], recorded=["los_radar.GetMapCell"])
        self.assertEqual(len(errors), 1)
        self.assertIn("pathfinding.CellsChanged", errors[0])
        self.assertEqual(self.check(["pathfinding.CellsChanged"], reasons={"pathfinding.CellsChanged": "a load slot calls it"}), [])

    def test_a_reason_must_name_an_import_that_no_recording_carries(self):
        self.assertEqual(len(self.check(["los_radar.GetMapCell"], recorded=["los_radar.GetMapCell"],
                                        reasons={"los_radar.GetMapCell": "why"})), 1)
        self.assertEqual(len(self.check([], reasons={"los_radar.GetMapCell": "why"})), 1)
        self.assertEqual(len(self.check(["los_radar.GetMapCell"], reasons={"los_radar.GetMapCell": ""})), 1)

    def test_a_recorded_import_must_be_listed(self):
        errors = self.check([], recorded=["los_radar.GetMapCell", "services.SchedPublish"])
        self.assertEqual(errors, ["map's recordings carry los_radar.GetMapCell, which it does not import"])

    def test_map_imports_what_its_recordings_carry(self):
        schema = json.loads((Path(__file__).resolve().parent.parent / "data/replay_schema.json").read_text())
        spec = schema["annotations"]["subsystems"]["map"]
        self.assertEqual(spec["imports"], ["los_radar.GetMapCell", "los_radar.GetMapCellAtPosition", "features.GetCellFeature"])
        self.assertNotIn("unrecorded_imports", spec)
        self.assertEqual(rs.recorded_imports("map") - {"services.Emit", "services.SimAlloc", "services.SimFree", "services.RandomInt"},
                         {"los_radar.GetMapCell", "los_radar.GetMapCellAtPosition", "features.GetCellFeature"})


class Rules(unittest.TestCase):
    def slot(self, rows, name="UpdateUnitWeapons", sub="weapons"):
        model, errors = build(rows)
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        s = model["subsystems"][sub]["slots"][name]
        return {"reads": [names[i] for i in s["objectReads"]], "writes": [names[i] for i in s["objectWrites"]], "allOf": s["allOf"], "errors": errors}

    def ruled(self, rows, name):
        ann = annotations()
        ann["rules"].append({"kind": "deref_write", "target": "*float", "rule": "fields", "functions": ["WeaponCanReachUnit"], "writes": ["Unit.workTime"], "note": "test"})
        ann["rules"].append({"kind": "deref_write", "target": "*float", "rule": "fields", "functions": ["GetWeaponRange"], "writes": ["Unit.health"], "note": "test"})
        model, errors = build(rows, ann)
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        s = model["subsystems"]["weapons"]["slots"][name]
        return {"reads": [names[i] for i in s["objectReads"]], "writes": [names[i] for i in s["objectWrites"]]}

    def test_a_write_through_a_float_pointer_lands_on_the_fields_of_its_rule(self):
        s = self.ruled([row("WeaponCanReachUnit", "deref_write", "*float")], "WeaponCanReachUnit")
        self.assertEqual(s["writes"], ["Unit.workTime"])
        self.assertEqual(s["reads"], [])

    def test_a_rule_of_functions_does_not_cover_the_others(self):
        s = self.ruled([row("WeaponCanReachUnit", "deref_write", "*float")], "WeaponCanReachUnit")
        self.assertEqual(s["writes"], ["Unit.workTime"])
        s = self.ruled([row("GetWeaponRange", "deref_write", "*float")], "GetWeaponRange")
        self.assertEqual(s["writes"], ["Unit.health"])

    def test_an_alias_names_the_field_that_records_a_bit_field(self):
        s = self.slot([row("UpdateUnitWeapons", "field_read", "Unit::cloakOn")])
        self.assertEqual(s["reads"], ["Unit.flags"])

    def test_a_plain_row_may_have_a_rule(self):
        s = self.slot([row("WeaponCanReachUnit", "field_read", "Point16::x")], "WeaponCanReachUnit")
        self.assertEqual(s["reads"], ["Unit.cell", "Unit.footprint"])

    def test_an_all_of_rule_makes_every_slot_of_the_table_a_root(self):
        s = self.slot([row("WeaponCanReachUnit", "field_escape", "Game::players")], "WeaponCanReachUnit")
        self.assertEqual(s["allOf"], ["Player"])

    def test_a_member_a_state_type_does_not_record_is_unaccounted_for(self):
        _, errors = build([row("UpdateUnitWeapons", "field_read", "Player::noSuchMember")])
        self.assertTrue(any("weapons is complete but has pending untracked" in e and "Player::noSuchMember" in e for e in errors), errors)

    def test_the_range_marks_both_fields_of_the_pair(self):
        files, _, _ = generate(fixtures=False)
        lines = files[rs.SCHEMA_H].split("\n")
        begin = [l for l in lines if l.startswith('    { "unitsBegin"')][0].rstrip(" },").split(", ")
        end = [l for l in lines if l.startswith('    { "unitsEnd"')][0].rstrip(" },").split(", ")
        self.assertTrue(int(begin[-5]) > 0 and int(begin[-4]) == 0, begin)
        self.assertTrue(int(end[-5]) == 0 and int(end[-4]) > 0, end)


class WritesThroughPointers(unittest.TestCase):
    """A slot note may add `writes` as well as `reads`, and a `fields` rule may name block fields."""

    def slot(self, ann, rows, name="UpdateWind"):
        model, errors = build(rows, ann)
        return model["subsystems"]["wind_meteors"]["slots"][name], errors

    def test_a_slot_note_adds_block_fields_to_the_write_set(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["UpdateWind"]["writes"] = ["Game.visibilityMask", "Game.width"]
        s, errors = self.slot(ann, [])
        self.assertEqual([e for e in errors if "UpdateWind" in e], [])
        self.assertIn("Game.visibilityMask", s["writes"])
        self.assertIn("Game.width", s["writes"])
        self.assertNotIn("Game.visibilityMask", s["reads"])

    def test_the_write_set_keeps_the_order_of_the_field_table(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["UpdateWind"]["writes"] = ["Game.visibilityMask", "Game.width"]
        s, _ = self.slot(ann, [])
        order = [f["name"] for f in build([], ann)[0]["fields"]]
        self.assertEqual(s["writes"], sorted(s["writes"], key=order.index))

    def test_a_slot_note_write_must_be_a_block_field(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["UpdateWind"]["writes"] = ["Game.nowhere"]
        _, errors = self.slot(ann, [])
        self.assertTrue(any("wind_meteors.UpdateWind: the extra write Game.nowhere is no block field" in e for e in errors), errors)

    def test_a_slot_note_read_is_still_checked(self):
        ann = annotations()
        ann["subsystems"]["wind_meteors"]["slots"]["UpdateWind"]["reads"] = ["Game.nowhere"]
        _, errors = self.slot(ann, [])
        self.assertTrue(any("wind_meteors.UpdateWind: the extra read Game.nowhere is no block field" in e for e in errors), errors)

    def test_a_fields_rule_names_block_fields_in_reads_and_writes(self):
        ann = annotations()
        ann["rules"].append({"kind": "deref_write", "target": "*short", "rule": "fields", "reads": ["Game.width"], "writes": ["Game.visibilityMask", "Player.energy"],
                             "functions": ["UpdateMeteors"], "note": "test"})
        s, errors = self.slot(ann, [row("UpdateMeteors", "deref_write", "*short")], "UpdateMeteors")
        self.assertEqual([e for e in errors if "unknown field" in e or "UpdateMeteors" in e], [])
        self.assertIn("Game.visibilityMask", s["writes"])
        self.assertIn("Game.width", s["reads"])
        model, _ = build([row("UpdateMeteors", "deref_write", "*short")], ann)
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        self.assertIn("Player.energy", [names[i] for i in s["objectWrites"]])

    def test_a_fields_rule_still_rejects_an_unknown_name(self):
        ann = annotations()
        ann["rules"].append({"kind": "deref_write", "target": "*short", "rule": "fields", "writes": ["Game.nowhere"], "functions": ["UpdateMeteors"], "note": "test"})
        _, errors = self.slot(ann, [row("UpdateMeteors", "deref_write", "*short")], "UpdateMeteors")
        self.assertTrue(any("the rule for deref_write *short names the unknown field Game.nowhere" in e for e in errors), errors)

    def test_the_committed_schema_is_unchanged_by_the_forms(self):
        files, errors, _ = generate(fixtures=False)
        self.assertEqual(errors, [])
        for path, text in files.items():
            self.assertEqual(path.read_text(), text, path)


class ServiceHeaders(unittest.TestCase):
    def test_a_declaration_the_header_lacks_is_an_error(self):
        ann = annotations()
        ann["services"][1]["declaration"] = "int __stdcall RandomInt(unsigned range);"
        with self.assertRaises(rs.Error):
            rs.generate(read_rows(), ann)

    def test_a_hook_that_gives_other_arguments_is_an_error(self):
        spec = copy.deepcopy(annotations()["services"])
        spec[1]["args"].append({"mode": "int", "param": "extra"})
        self.assertTrue(any("RI_RANDOM_INT" in e for e in rs.check_service_hooks(spec)))

    def test_a_hook_with_no_spec_is_an_error(self):
        spec = [s for s in annotations()["services"] if s["id"] != "RI_GET_INT_ARG"]
        self.assertTrue(any("RI_GET_INT_ARG" in e and "no service spec" in e for e in rs.check_service_hooks(spec)))

    def test_every_service_has_a_line_in_the_recorder_and_an_answer(self):
        files, _, _ = generate(fixtures=False)
        for s in annotations()["services"]:
            self.assertIn("case %s:" % s["id"], files[rs.SERVICES_INC])
            self.assertIn("StartImport(t, %s);" % s["id"], files[rs.SERVICES_SLOTS])


class TargetingForms(unittest.TestCase):
    """The forms #669 added: unit-id fields, raw byte pointers, in-out structs, vec3 out, unit vectors and reach lists."""

    def generated(self, ann=None):
        return generate(ann)

    def test_a_pos_the_call_writes_only_on_success_is_an_out_struct_with_a_condition(self):
        _, _, model = self.generated()
        slots = model["subsystems"]["targeting"]["slots"]
        pos = [a for a in slots["GetWeaponTargetPos"]["args"] if a["mode"] == "struct"][0]
        self.assertEqual((pos["dir"], pos["when"]), ("out", "result != 0"))

    def test_a_conditional_out_struct_is_recorded_only_when_the_result_is_nonzero(self):
        files, _, _ = self.generated()
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecTargetingGetWeaponTargetPos"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('if (result != 0) ArgStruct(s_tail, "o", "pos", ROK_VEC3, a1);', body)
        self.assertNotIn('ArgStruct(s_call, "a", "pos"', body)

    def test_a_conditional_out_struct_is_compared_only_when_the_result_is_nonzero(self):
        files, _, _ = self.generated()
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void After_targeting_GetWeaponTargetPos"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('if (g_result_targeting_GetWeaponTargetPos != 0) CompareStruct("pos", ROK_VEC3', body)

    def test_a_condition_on_anything_else_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["GetWeaponTargetPos"]["args"]["pos"]["when"] = "result == 0"
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("`when` is only `result != N`" in e for e in errors), errors)

    def test_an_import_may_print_only_the_axes_it_reads(self):
        files, _, _ = self.generated()
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecMapGetGroundHeight"):]
        self.assertIn('ImportVec3Xz(line, "pos", a0);', body[:body.index("\n}\n")])
        self.assertIn("AddVec3Xz(t, a0);", files[rs.SLOTS_H])

    def test_a_slot_records_only_the_axes_it_reads_of_its_own_argument(self):
        files, _, _ = self.generated()
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecMapGetGroundHeight"):]
        self.assertIn('ArgVec3Xz(s_call, "pos", a0);', body[:body.index("\n}\n")])
        self.assertNotIn('ArgVec3(s_call, "pos", a0);', body[:body.index("\n}\n")])

    def test_a_vec3_out_of_an_import_is_recorded_after_the_call_and_applied_by_the_stub(self):
        files, _, _ = self.generated()
        self.assertIn('ImportOutVec3(line, "out", a1);', files[rs.HOOKS_H])
        self.assertIn('ApplyVec3(a1, "out");', files[rs.SLOTS_H])

    def test_an_import_annotation_changes_only_the_import_side(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        shapes = files[rs.SHAPES_SLOTS]
        self.assertIn("ReplayAddObjectName(t, g_objects, ROK_FIXTUREGOALBASE, ReplayRefPtr(a0), true);", shapes)
        self.assertIn('ArgScalar<unsigned int>("goal")', shapes)
        hooks = files[rs.FIXTURE_HOOKS_INC]
        body = hooks[hooks.index("RecFixtureHandGoal"):]
        self.assertIn("ImportObject(line, ROK_FIXTUREGOALBASE, ReplayRefPtr(a0));", body)
        self.assertIn('ArgValue(s_call, "goal", a0);', body)

    def test_an_object_an_import_annotation_names_is_a_root_of_the_import_side_only(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        hooks = files[rs.FIXTURE_HOOKS_INC]
        body = hooks[hooks.index("RecFixtureHandGoal"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("ReplayRoots importRoots = roots;\n        importRoots.Add(ROK_FIXTUREGOALBASE, ReplayRefPtr(a0));\n        FinishImport(line, importRoots);", body)
        self.assertNotIn("    roots.Add(", body)

    def test_an_import_annotation_is_for_a_scalar_and_a_known_form(self):
        fixtures = json.loads(rs.FIXTURES_JSON.read_text())
        fixtures["fixtures"]["HandGoal"]["args"]["goal"]["import"] = {"mode": "object", "kind": "NoSuchKind"}
        errors = rs.generate(read_rows(), None, fixtures=fixtures)[1]
        self.assertTrue(any("`import` of the argument goal" in e for e in errors), errors)

    def test_a_unit_buffer_slot_without_playsas_records_itself_and_replays_itself(self):
        files, errors, model = self.generated()
        self.assertEqual([e for e in errors if "GetVisibleEnemiesInRadius" in e], [])
        slot = model["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]
        self.assertNotIn("playsAs", slot)
        self.assertEqual([a["mode"] for a in slot["args"]], ["scalar", "vec3", "scalar", "scalar", "units-buffer", "scalar"])
        out = slot["args"][4]
        self.assertEqual((out["reachCount"], out["depth"]), (7, 2))
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecLosRadarGetVisibleEnemiesInRadius"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('line.Add("  i los_radar.GetVisibleEnemiesInRadius");', body)
        self.assertIn('ImportOutUnitBuffer(line, "los_radar.GetVisibleEnemiesInRadius", "out", listed, result, a5, kReplayReachFields + %d, 7);' % out["reachFirst"], body)
        self.assertIn("bool repeatList = scope.Import() && ImportListRepeat(line, a5, (int)result);", body)
        self.assertIn("s_inner_los_radar->GetVisibleEnemiesInRadius(a0, a1, a2, a3, &all[0], (int)result);", body)
        self.assertNotIn("ImportValue(line, a5);", body)
        self.assertNotIn("ImportResult", body)
        stub = files[rs.SLOTS_H]
        body = stub[stub.index("Imp_los_radar_GetVisibleEnemiesInRadius("):]
        body = body[:body.index("\n}\n")]
        self.assertIn('StartImport(t, "los_radar.GetVisibleEnemiesInRadius");', body)
        self.assertIn("return EnterList(t, a4, a5);", body)
        self.assertNotIn("a5);\n    Space", body)
        self.assertIn("g_import_los_radar.GetVisibleEnemiesInRadius = Imp_los_radar_GetVisibleEnemiesInRadius;", stub)

    def test_a_recorded_unit_buffer_slot_writes_its_units_and_the_runner_compares_them(self):
        files, _, _ = self.generated()
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecLosRadarGetVisibleEnemiesInRadius"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('ArgOutUnitBuffer(s_tail, "los_radar.GetVisibleEnemiesInRadius", "out", a4, result, a5);', body)
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void Run_los_radar_GetVisibleEnemiesInRadius()"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("calloc(g_units_los_radar_GetVisibleEnemiesInRadius_4_capacity > 0", body)
        self.assertIn('SetClosing("out ", "result");', body)
        self.assertIn('CompareUnitBuffer("out", g_units_los_radar_GetVisibleEnemiesInRadius_4', runner)

    def test_an_import_with_a_text_result_returns_the_recorded_text(self):
        files, _, _ = self.generated()
        stub = files[rs.SLOTS_H]
        body = stub[stub.index("Imp_mission_GetNameSlot("):]
        body = body[:body.index("\n}\n")]
        self.assertIn("return (const char*)ParseTextResult(r);", body)

    def test_a_self_recording_unit_buffer_needs_a_reach_and_a_capacity(self):
        ann = annotations()
        del ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]["args"]["out"]["reach"]
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("needs a reach list" in e for e in errors), errors)
        ann = annotations()
        ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]["args"]["out"]["capacity"] = "pos"
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("needs a `capacity` that names an integer argument" in e for e in errors), errors)

    def test_a_unit_buffer_that_plays_as_another_slot_is_a_stub_of_that_slot(self):
        with legacy_los_radar() as ann:
            files, errors, model = self.generated(ann)
        self.assertEqual([e for e in errors if "GetVisibleEnemiesInRadius" in e], [])
        out = [a for a in model["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]["args"] if a["name"] == "out"][0]
        self.assertEqual((out["mode"], out["reachCount"], out["depth"]), ("units", 7, 2))
        self.assertIn("ImportOutUnits(line, \"out\", a4, kReplayReachFields + %d, 7);" % out["reachFirst"], files[rs.HOOKS_H])
        self.assertIn("ApplyUnits(a4, \"out\");", files[rs.SLOTS_H])
        slot = model["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadiusList"]
        self.assertEqual(slot["playsAs"], "GetVisibleEnemiesInRadius")
        stub = files[rs.SLOTS_H]
        body = stub[stub.index("Imp_los_radar_GetVisibleEnemiesInRadiusList"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('StartImport(t, "los_radar.GetVisibleEnemiesInRadius");', body)
        self.assertIn("return EnterList(t, a4, a5);", body)
        self.assertIn("g_import_los_radar.GetVisibleEnemiesInRadiusList = Imp_los_radar_GetVisibleEnemiesInRadiusList;", stub)

    def test_a_unit_buffer_that_plays_as_another_slot_needs_the_same_arguments_and_a_capacity(self):
        with legacy_los_radar() as ann:
            ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadiusList"]["playsAs"] = "GetMapCell"
            _, errors, _ = self.generated(ann)
        self.assertTrue(any("`playsAs` GetMapCell takes the arguments" in e for e in errors), errors)
        with legacy_los_radar() as ann:
            ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadiusList"]["args"]["out"]["capacity"] = "pos"
            _, errors, _ = self.generated(ann)
        self.assertTrue(any("needs a `capacity` that names an integer argument" in e for e in errors), errors)

    def test_a_reach_deeper_than_its_depth_is_an_error(self):
        ann = annotations()
        out = ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]["args"]["out"]
        out["reach"] = out["reach"] + ["UnitDef.flags1", "Unit.player", "Player.unitsBegin"]
        out["depth"] = 2
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("deep and its depth says" in e for e in errors), errors)

    def test_a_reach_that_names_no_field_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["los_radar"]["slots"]["GetVisibleEnemiesInRadius"]["args"]["out"]["reach"].append("Unit.noSuchField")
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("unknown field Unit.noSuchField" in e for e in errors), errors)

    def test_a_unit_id_field_may_name_the_value_that_makes_it_an_id(self):
        files, _, _ = self.generated()
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "weapon0TargetUnit"')][0]
        self.assertIn("RK_UNITID", row)
        self.assertIn("-32768", row)
        ann = annotations()
        del [f for f in ann["objects"]["Unit"]["fields"] if f["name"] == "weapon1TargetUnit"][0]["when"]
        _, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])

    def test_a_category_mask_is_a_ref_to_an_object_of_the_block(self):
        files, _, _ = self.generated()
        self.assertIn("UnitDef::categories has the size the schema says", files[rs.SCHEMA_H])
        self.assertTrue(any(l.startswith('    { "weaponCategories2"') and "RK_REF, ROK_UNITTYPESET" in l for l in files[rs.SCHEMA_H].split("\n")))
        self.assertTrue(any(l.startswith('    { "bits"') and "RK_BYTES" in l for l in files[rs.SCHEMA_H].split("\n")))

    def test_two_subsystems_importing_one_slot_get_one_stub(self):
        files, _, _ = self.generated()
        self.assertEqual(files[rs.SLOTS_H].count("int __stdcall Imp_map_GetGroundHeight("), 1)

    def test_an_object_result_is_compared_by_name(self):
        files, _, _ = self.generated()
        self.assertIn("CompareObjectResult(ROK_UNIT, g_result_targeting_FindWeaponTarget);", files[rs.SLOTS_H])


class UnannotatedTypes(unittest.TestCase):
    ROW = row("UpdateUnitWeapons", "field_read", "UnlistedType::count")

    def pending(self, rows, ann=None):
        _, errors = build(rows, ann)
        return [e for e in errors if "pending types" in e]

    def test_a_field_row_on_a_type_that_is_no_kind_is_an_error_naming_the_row(self):
        errors = self.pending([self.ROW])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("weapons is complete but has pending types", errors[0])
        self.assertIn("field_read UnlistedType::count", errors[0])

    def test_a_pending_subsystem_is_not_asked(self):
        assignment = rs.read_assignment()
        sub, slot = [(m, x["name"]) for m, st in rs.seam_members() if m not in ("wind_meteors", "targeting", "map", "weapons", "ai", "orders")
                     for x in rs.parse_interface(m, st)["slots"] if x["name"] in assignment.get(m, [])][0]
        _, errors = build([row(slot, "field_read", "UnlistedType::count")])
        self.assertEqual([e for e in errors if "UnlistedType" in e], [])

    def test_an_exempt_type_resolves_it(self):
        ann = annotations()
        ann["exempt_types"] = {"UnlistedType": "a local heap of the search"}
        self.assertEqual(self.pending([self.ROW], ann), [])

    def test_an_exempt_type_needs_a_reason(self):
        ann = annotations()
        ann["exempt_types"] = {"UnlistedType": ""}
        _, errors = build([self.ROW], ann)
        self.assertTrue(any("exempt_types: UnlistedType needs a reason" in e for e in errors), errors)

    def test_an_exempt_target_resolves_it(self):
        ann = annotations()
        ann["exempt"]["UnlistedType::count"] = "a local"
        self.assertEqual(self.pending([self.ROW], ann), [])

    def test_an_alias_of_a_kind_field_resolves_it(self):
        ann = annotations()
        ann["objects"]["Player"]["fields"][0].setdefault("aliases", []).append("UnlistedType::count")
        self.assertEqual(self.pending([self.ROW], ann), [])

    def test_a_hand_rule_resolves_it(self):
        ann = annotations()
        ann["rules"].append({"kind": "field_read", "target": "UnlistedType::count", "rule": "fields", "reads": ["Player.active"], "note": "x"})
        self.assertEqual(self.pending([self.ROW], ann), [])

    def test_a_type_of_a_kind_is_not_asked(self):
        self.assertEqual(self.pending([row("UpdateUnitWeapons", "field_read", "Player::active")]), [])

    def test_a_seam_table_is_not_asked(self):
        self.assertEqual(self.pending([row("UpdateUnitWeapons", "field_read", "Seams::units"), row("UpdateUnitWeapons", "field_read", "UnitsSeam::SetStateBits")]), [])

    def test_a_service_class_the_subsystem_lists_is_not_asked(self):
        self.assertEqual(self.pending([row("UpdateMeteors", "field_read", "TdfFile::current"), row("UpdateMeteors", "field_read", "TdfRecord::current")]), [])
        self.assertEqual(len(self.pending([row("UpdateUnitWeapons", "field_read", "TdfRecord::current")])), 1)


class PendingList(unittest.TestCase):
    def test_every_pending_item_is_printed_one_per_line(self):
        rows = [row("UpdateUnitWeapons", "field_read", "Cold%d::x" % i) for i in range(9)]
        _, errors = build(rows)
        message = [e for e in errors if "pending types" in e][0]
        lines = message.split("\n")
        self.assertEqual(len(lines), 10, message)
        self.assertEqual(sorted(l.strip() for l in lines[1:]), sorted("field_read Cold%d::x" % i for i in range(9)))


class IndirectCalls(unittest.TestCase):
    SEAM = "indirect via int (*)(CobScript *, char *, int *, int *, int *, int *) __attribute__((stdcall)) [ScriptsSeam::QueryScript]"
    OTHER = "indirect via void (*)(Unit *, int) __attribute__((stdcall)) [TargetingSeam::ClearWeaponTarget]"
    OWN = "indirect via void (*)(RandStream) __attribute__((cdecl)) [WindMeteorsSeam::UpdateWindOnStream]"
    TABLE = "indirect via int (*)(void *, Order *, unsigned int) __attribute__((stdcall)) [OrderTableEntry::notify]"
    VIRTUAL = "virtual OrderFx::GetType"
    CONCRETE = ["ApproachRadius::GetType", "RingApproach::GetType", "PathOrder::GetType"]

    def pending(self, rows, ann=None, slot_name="WeaponCanReachUnit"):
        model, errors = build(rows, ann)
        return [e for e in errors if ("pending indirect" in e or "through" in e) and not e.startswith(("map", "players", "ai", "orders", "los_radar", "movement", "units.LoadUnitTypes", "weapons.UpdateUnitWeapons"))], model["subsystems"]["weapons"]["slots"].get(slot_name)

    def economy(self, **changes):
        ann = annotations()
        ann["subsystems"]["weapons"]["slots"]["WeaponCanReachUnit"].update(changes)
        return ann

    def test_a_call_through_an_import_is_accounted_for(self):
        self.assertEqual(self.pending([row("WeaponCanReachUnit", "indirect_call", self.SEAM)])[0], [])

    def test_a_call_through_a_seam_it_does_not_import_is_an_error(self):
        errors, _ = self.pending([row("WeaponCanReachUnit", "indirect_call", self.OTHER)])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("weapons is complete but has pending indirect", errors[0])
        self.assertIn("ClearWeaponTarget", errors[0])

    def test_a_call_to_a_slot_of_its_own_seam_needs_the_functions_in_the_closure(self):
        model, errors = build([row("UpdateWind", "indirect_call", self.OWN)])
        self.assertEqual([e for e in errors if "pending indirect" in e], [])
        model, errors = build([row("UpdateMeteors", "indirect_call", self.OWN)])
        self.assertTrue(any("pending indirect" in e and "UpdateWindOnStream" in e for e in errors), errors)

    def test_a_code_pointer_is_an_error(self):
        errors, _ = self.pending([row("WeaponCanReachUnit", "indirect_call", self.TABLE)])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("OrderTableEntry::notify", errors[0])

    def test_a_vtable_dispatch_needs_the_concrete_functions_in_the_closure(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.VIRTUAL)] + [row(f, "function", "") for f in self.CONCRETE]
        errors, _ = self.pending(rows)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("ApproachRadius::GetType", errors[0])
        ann = self.economy()
        ann["subsystems"]["weapons"]["slots"]["WeaponCanReachUnit"]["functions"] += self.CONCRETE
        self.assertEqual(self.pending(rows, ann)[0], [])

    def test_one_concrete_function_out_of_the_closure_is_still_an_error(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.VIRTUAL)] + [row(f, "function", "") for f in self.CONCRETE]
        ann = self.economy()
        ann["subsystems"]["weapons"]["slots"]["WeaponCanReachUnit"]["functions"] += self.CONCRETE[:2]
        errors, _ = self.pending(rows, ann)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("PathOrder::GetType", errors[0])

    def test_a_dispatch_on_a_class_that_is_no_kind_is_an_error(self):
        errors, _ = self.pending([row("WeaponCanReachUnit", "indirect_call", "virtual DirectPlay::Close")])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("DirectPlay", errors[0])

    def test_through_adds_the_functions_to_the_closure(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE), row("StopOrder", "field_write", "Unit::health")]
        errors, slot = self.pending(rows, self.economy(through={self.TABLE: ["StopOrder"]}))
        self.assertEqual(errors, [])
        model, _ = build(rows, self.economy(through={self.TABLE: ["StopOrder"]}))
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        self.assertEqual([names[i] for i in model["subsystems"]["weapons"]["slots"]["WeaponCanReachUnit"]["objectWrites"]], ["Unit.health"])

    def test_through_may_be_named_by_the_field_in_brackets(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE), row("StopOrder", "function", "")]
        self.assertEqual(self.pending(rows, self.economy(through={"OrderTableEntry::notify": ["StopOrder"]}))[0], [])

    def test_the_functions_of_through_are_held_to_the_same_checks(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE), row("StopOrder", "function", ""), row("StopOrder", "indirect_call", self.OTHER)]
        errors, _ = self.pending(rows, self.economy(through={self.TABLE: ["StopOrder"]}))
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("ClearWeaponTarget", errors[0])

    def test_through_with_a_reason_is_a_call_that_does_nothing(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE)]
        self.assertEqual(self.pending(rows, self.economy(through={self.TABLE: {"reason": "the table is empty on the recorded paths"}}))[0], [])

    def test_through_with_nothing_and_no_reason_is_an_error(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE)]
        for entry in ([], {}):
            errors, _ = self.pending(rows, self.economy(through={self.TABLE: entry}))
            self.assertTrue(any("through" in e and "reason" in e for e in errors), errors)

    def test_through_that_names_no_function_is_an_error(self):
        rows = [row("WeaponCanReachUnit", "indirect_call", self.TABLE)]
        errors, _ = self.pending(rows, self.economy(through={self.TABLE: ["NoSuchFunction"]}))
        self.assertTrue(any("NoSuchFunction" in e and "no function" in e for e in errors), errors)

    def test_through_that_matches_no_row_is_an_error(self):
        errors, _ = self.pending([], self.economy(through={self.TABLE: {"reason": "x"}}))
        self.assertTrue(any("matches no indirect_call row" in e for e in errors), errors)


class Tables(unittest.TestCase):
    """N1: an object of a kind with a table is Kind#index, where the annotation names the table once."""

    def generated(self, ann=None):
        return generate(ann)

    def test_units_and_players_are_instances_of_the_table_form(self):
        _, errors, model = self.generated()
        self.assertEqual(errors, [])
        by_kind = {t["kind"]: t for t in model["tables"]}
        self.assertEqual((by_kind["Player"]["member"], by_kind["Player"]["ref"], by_kind["Player"]["alloc"]), ("players", False, 0))
        self.assertEqual((by_kind["Unit"]["member"], by_kind["Unit"]["ref"], by_kind["Unit"]["alloc"]), ("units", True, 5001))
        self.assertEqual([t["kind"] for t in model["tables"][:2]], ["Player", "Unit"])

    def test_a_table_of_the_game_and_one_of_the_sim_globals_are_in_the_schema(self):
        files, _, _ = self.generated()
        text = files[rs.SCHEMA_H]
        self.assertIn("offsetof(Game, projectiles)", text)
        self.assertIn("offsetof(SimGlobals, g_movementClasses.entries)", text)
        self.assertIn('#pragma push_macro("g_movementClasses")', text)
        self.assertIn('{ "Projectile", sizeof(Projectile), RS_STATE, 6,', text)
        self.assertIn('{ "UnitDef", sizeof(UnitDef), RS_STATE, 3,', text)

    def test_the_walker_holds_every_walkable_object_field(self):
        files, _, _ = self.generated()
        text = files[rs.SCHEMA_H]
        vectors = re.search(r"kReplayVectors\[\] = \{\n(.*?)\n\};", text, re.S).group(1).splitlines()
        fields = re.search(r"kReplayObjectFields\[\] = \{\n(.*?)\n\};", text, re.S).group(1).splitlines()
        walked = 0
        for line in fields:
            kind = re.search(r", RK_(\w+), ", line).group(1)
            if kind in ("REF", "EMBED", "UNITID", "WEAPON", "REFS", "EMBEDS"):
                walked += 1
            elif kind == "VECTOR" and "RV_OBJECT" in vectors[int(line.rstrip(" },").rsplit(", ", 1)[1]) - 1]:
                walked += 1
        self.assertGreater(walked, 0)
        self.assertIn("static const unsigned kReplayWalkableFieldCount = %d;" % walked, text)

    def test_the_size_of_an_inline_table_is_checked_against_its_count(self):
        files, _, _ = self.generated()
        self.assertIn("sizeof(((Game*)nullptr)->players) == 10 * sizeof(Player)", files[rs.SCHEMA_H])
        self.assertIn("sizeof(((SimGlobals*)nullptr)->g_movementClasses.entries) == 32 * sizeof(MovementClass)", files[rs.SCHEMA_H])

    def test_the_member_of_a_table_is_not_an_untracked_target(self):
        _, errors = build([row("UpdateMeteors", "field_read", "Game::projectiles"), row("UpdateMeteors", "global_read", "g_movementClasses")])
        self.assertEqual([e for e in errors if "pending" in e], [])

    def test_a_table_needs_a_base_and_a_member(self):
        ann = annotations()
        ann["objects"]["Projectile"]["table"] = {"member": "projectiles", "count": "projectileCount"}
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("Projectile table: needs a `base`" in e for e in errors), errors)

    def test_only_a_state_kind_has_a_table(self):
        ann = annotations()
        ann["objects"]["Vec3"]["table"] = {"base": "game", "member": "projectiles", "count": 4}
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("Vec3: only a state kind can have a table" in e for e in errors), errors)

    def test_a_count_is_an_integer_or_one_or_two_factors(self):
        errors = []
        self.assertEqual(rs.parse_length(7, "t", errors), [{"const": 7}, {"const": 1}])
        self.assertEqual(rs.parse_length("width*(height>>4)", "t", errors), [{"member": "width", "shift": 0}, {"member": "height", "shift": 4}])
        self.assertEqual(errors, [])
        rs.parse_length("a*b*c", "t", errors)
        rs.parse_length("a-1", "t", errors)
        self.assertEqual(len(errors), 2, errors)

    def test_a_factor_may_add_before_it_shifts(self):
        errors = []
        self.assertEqual(rs.parse_length("(count+255)>>8", "t", errors), [{"member": "count", "shift": 8, "add": 255}, {"const": 1}])
        self.assertEqual(rs.parse_length("count+0xff>>8", "t", errors)[0], {"member": "count", "shift": 8, "add": 255})
        self.assertEqual(rs.parse_length("(width+1)*height", "t", errors), [{"member": "width", "shift": 0, "add": 1}, {"member": "height", "shift": 0}])
        self.assertEqual(rs.parse_length("n+010", "t", errors)[0], {"member": "n", "shift": 0, "add": 10})
        self.assertEqual(rs.parse_length("width*(height+15>>4)", "t", errors), [{"member": "width", "shift": 0}, {"member": "height", "shift": 4, "add": 15}])
        self.assertEqual(errors, [])
        rs.parse_length("a+b", "t", errors)
        self.assertEqual(len(errors), 1, errors)

    def test_an_addend_is_rendered_after_the_shift_and_only_when_there_is_one(self):
        self.assertEqual(rs.render_factor({"member": "count", "shift": 8, "add": 255}, "Grid"),
                         "{ offsetof(Grid, count), (unsigned char)sizeof(((Grid*)nullptr)->count), 8, 255u }")
        self.assertEqual(rs.render_factor({"member": "count", "shift": 8}, "Grid"), "{ offsetof(Grid, count), (unsigned char)sizeof(((Grid*)nullptr)->count), 8 }")

    def test_an_array_length_with_an_addend_is_in_the_generated_table(self):
        ann = annotations()
        ann["game_fields"]["visibilityMask"]["length"] = "(width+0xff)>>8"
        files, errors, _ = rs.generate(read_rows(), ann)
        self.assertEqual(errors, [])
        self.assertIn("{ offsetof(Game, width), (unsigned char)sizeof(((Game*)nullptr)->width), 8, 255u }", files[rs.SCHEMA_H])

    def test_a_length_may_name_a_member_of_an_embedded_struct(self):
        ann = annotations()
        ann["game_fields"]["visibilityMask"]["length"] = "settings.field_471*2"
        files, errors, _ = rs.generate(read_rows(), ann)
        self.assertEqual(errors, [])
        self.assertIn("{ offsetof(Game, settings.field_471), (unsigned char)sizeof(((Game*)nullptr)->settings.field_471), 0 }", files[rs.SCHEMA_H])

    def test_a_dotted_length_member_must_exist(self):
        ann = annotations()
        ann["game_fields"]["visibilityMask"]["length"] = "settings.nothing*2"
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertTrue(any("settings.nothing, which is no member of Game" in e for e in errors), errors)


class Phase(unittest.TestCase):
    """A phase driver is recorded as one call over the slots it names, and only in a run that asks for it."""

    def test_the_driver_records_the_union_of_its_slots(self):
        files, errors, model = generate()
        self.assertEqual(errors, [])
        slots = model["subsystems"]["features"]["slots"]
        driver = slots["UpdateFeatures"]
        self.assertEqual(driver["phase"], ["FeatureTypeCount", "AnimateFeatureType", "ScanFeatureCell", "FirstFeatureSpot", "UpdateFeatureSpot"])
        for name in driver["phase"]:
            self.assertLessEqual(set(slots[name]["functions"]), set(driver["functions"]), name)
            self.assertLessEqual(set(slots[name]["reads"]), set(driver["reads"]), name)
        self.assertNotIn("UpdateFeatures", model["subsystems"]["features"]["unrecorded"])
        hooks = files[rs.HOOKS_H]
        self.assertIn("SlotScope scope(RSL_FEATURES_UPDATEFEATURES, SUB_FEATURES, roots, RecordsPhase(SUB_FEATURES));", hooks)
        self.assertIn("bool HasPhaseSlot(unsigned sub)\n{\n    return sub == SUB_FEATURES || sub == SUB_UNITS || sub == SUB_PLAYERS;\n}", hooks)

    def test_a_phase_names_other_recorded_slots(self):
        ann = annotations()
        slots = ann["subsystems"]["features"]["slots"]
        slots["UpdateFeatures"]["phase"] = ["UpdateFeatures", "NoSuchSlot", "SaveFeatures"]
        model, errors = build(read_rows(), ann)
        self.assertIn("features.UpdateFeatures: `phase` names UpdateFeatures, which is no other slot of the interface", errors)
        self.assertIn("features.UpdateFeatures: `phase` names NoSuchSlot, which is no other slot of the interface", errors)
        self.assertIn("features.UpdateFeatures: `phase` names SaveFeatures, which is no recorded slot", errors)
        slots["UpdateFeatures"]["phase"] = []
        _, errors = build(read_rows(), ann)
        self.assertIn("features.UpdateFeatures: `phase` lists the slots the phase driver calls", errors)

    def test_a_phase_driver_returns_nothing(self):
        slot = {"name": "Apply", "params": [{"name": "event"}], "ret": "int"}
        self.assertEqual(rs.check_phase("x.Apply", ["Update"], slot, ["Apply", "Update"], {}),
                         ["x.Apply: a phase driver returns nothing"])

    def test_a_phase_driver_may_take_an_argument(self):
        slot = {"name": "UpdateOnStream", "params": [{"name": "stream"}], "ret": "void"}
        self.assertEqual(rs.check_phase("x.UpdateOnStream", ["Update"], slot, ["UpdateOnStream", "Update"], {}), [])


class ProductCounts(unittest.TestCase):
    """A table counted by a product of block fields needs those fields in the read set of every slot that reaches it."""

    def test_cell_is_a_table_counted_by_width_times_height(self):
        _, errors, model = generate()
        self.assertEqual(errors, [])
        cell = {t["kind"]: t for t in model["tables"]}["Cell"]
        self.assertEqual((cell["member"], cell["ref"], cell["alloc"]), ("cells", True, 0))
        self.assertEqual([f["member"] for f in cell["count"]], ["width", "height"])

    def test_a_slot_that_reaches_the_table_must_read_both_factors(self):
        ann = annotations()
        del ann["subsystems"]["map"]["slots"]["GetCellMeanHeight"]
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertTrue(any("map.GetCellMeanHeight reaches Cell, whose count multiplies Game.width" in e for e in errors), errors)
        self.assertTrue(any("map.GetCellMeanHeight reaches Cell, whose count multiplies Game.height" in e for e in errors), errors)

    def without_factors(self):
        return [r for r in read_rows() if not (r["function"] in ("GetCellMeanHeight", "GetCellCachedWidth", "WholePart") and r["target"] in ("Game::width", "Game::height"))]

    def test_one_missing_factor_is_reported_alone(self):
        ann = annotations()
        ann["subsystems"]["map"]["slots"]["GetCellMeanHeight"]["reads"] = ["Game.width"]
        _, errors, _ = rs.generate(self.without_factors(), ann)
        found = [e for e in errors if "reaches Cell" in e]
        self.assertEqual(len(found), 1, found)
        self.assertIn("Game.height", found[0])

    def test_an_extra_read_must_be_a_block_field(self):
        ann = annotations()
        ann["subsystems"]["map"]["slots"]["GetCellMeanHeight"]["reads"] = ["Game.width", "Game.height", "Game.nothing"]
        _, errors, _ = rs.generate(self.without_factors(), ann)
        self.assertTrue(any("the extra read Game.nothing is no block field" in e for e in errors), errors)


class Arrays(unittest.TestCase):
    """N2: an array whose length is a field expression, written whole at first use and as element runs after it."""

    def generated(self, ann=None):
        return generate(ann)

    def test_an_array_of_an_object_is_a_field_with_a_length_expression(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        explored = [a for a in model["arrays"] if a["owner"] == "Player" and a["member"] == "explored"][0]
        self.assertEqual((explored["elem"], explored["ref"], explored["length"]), (1, True, [{"member": "exploredSize", "shift": 0}, {"const": 1}]))
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "explored"')][0]
        self.assertIn("RK_ARRAY", row)
        self.assertTrue(row.rstrip(" },").endswith(", %d" % (model["arrays"].index(explored) + 1)), row)

    def test_the_length_is_read_from_the_object_it_belongs_to(self):
        files, _, _ = self.generated()
        text = files[rs.SCHEMA_H]
        self.assertIn("{ 4, 1, 0, { { offsetof(PassMap, width), (unsigned char)sizeof(((PassMap*)nullptr)->width), 0 }, "
                      "{ offsetof(PassMap, height), (unsigned char)sizeof(((PassMap*)nullptr)->height), 4, 15u } } }", text)
        self.assertIn("{ 2, 1, 0, { { offsetof(Game, width), (unsigned char)sizeof(((Game*)nullptr)->width), 1 }, "
                      "{ offsetof(Game, height), (unsigned char)sizeof(((Game*)nullptr)->height), 1 } } }", text)

    def test_a_block_field_can_be_an_array(self):
        files, _, model = self.generated()
        field = [f for f in model["fields"] if f["name"] == "Game.visibilityMask"][0]
        self.assertEqual((field["kind"], field["size"]), ("array", 4))
        self.assertIn('{ "Game.visibilityMask",', files[rs.SCHEMA_H])
        self.assertIn("RF_GAME_VISIBILITYMASK,", files[rs.SCHEMA_H])

    def test_the_length_of_a_block_array_names_members_of_the_game(self):
        ann = annotations()
        ann["game_fields"]["visibilityMask"]["length"] = "noSuchMember"
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("noSuchMember, which is no member of Game" in e for e in errors), errors)

    def test_an_array_needs_an_element_and_a_length(self):
        ann = annotations()
        field = [f for f in ann["objects"]["Player"]["fields"] if f["name"] == "explored"][0]
        del field["elem"]
        del field["length"]
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("Player.explored: an array needs an `elem`" in e for e in errors), errors)
        self.assertTrue(any("Player.explored: an array needs a `length`" in e for e in errors), errors)

    def test_only_the_fields_of_a_state_kind_are_arrays(self):
        ann = annotations()
        ann["objects"]["Vec3"]["fields"].append({"name": "w", "kind": "array", "elem": "u8", "length": 4})
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("Vec3.w: only the fields of a state kind can be arrays" in e for e in errors), errors)

    def test_an_array_that_is_a_ref_is_checked_to_be_one(self):
        files, _, _ = self.generated()
        self.assertIn("sizeof(((Player*)nullptr)->explored) == sizeof(unsigned)", files[rs.SCHEMA_H])


class StructForms(unittest.TestCase):
    """N3, N4 and N10: a nullable struct in, an array of structs in, and structs by value as arguments and results."""

    def generated(self, ann):
        return rs.generate(read_rows(), ann)

    def targeting(self, **pos):
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["GetWeaponTargetPos"]["args"]["pos"] = dict({"mode": "struct", "kind": "Vec3", "dir": "in"}, **pos)
        return ann

    def test_a_nullable_struct_is_recorded_as_null_and_replayed_as_a_null_pointer(self):
        files, errors, _ = self.generated(self.targeting(nullable=True))
        self.assertEqual(errors, [])
        self.assertIn('ArgStruct(s_call, "a", "pos", ROK_VEC3, a1);', files[rs.HOOKS_H])
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void Run_targeting_GetWeaponTargetPos"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('Vec3* p1 = (Vec3*)ParseStructOpt("pos", ROK_VEC3, &p1_value);', body)
        self.assertIn("g_seams.targeting->GetWeaponTargetPos(p0, p1, p2)", body)

    def test_a_vec3_read_by_value_is_parsed_and_passed_by_address(self):
        files, _, _ = self.generated(annotations())
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void Run_map_GetGroundHeight"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('Vec3 p0 = ArgScalar<Vec3>("pos");', body)
        self.assertIn("g_seams.map->GetGroundHeight(&p0)", body)
        self.assertNotIn("ArgPending", body)

    def test_a_weapon_argument_is_a_root_and_is_resolved_by_the_runner(self):
        weapon = {"name": "weapon", "type": "WeaponDef*", "line": "weapon", "mode": "weapon"}
        slot = {"conv": "__stdcall", "ret": "void", "args": [weapon, {"name": "x", "type": "int", "line": "x", "mode": "scalar"}], "result": None}
        body = "\n".join(rs.runner("features", "Hit", slot))
        self.assertIn('WeaponDef* p0 = (WeaponDef*)ArgWeapon("weapon");', body)
        self.assertNotIn("ArgPending", body)
        self.assertIn("g_seams.features->Hit(p0, p1)", body)
        hook = "\n".join(rs.wrapper("features", {}, "Hit", slot, {}, False))
        self.assertIn("roots.Add(ROK_WEAPONDEF, a0);", hook)

    def test_a_struct_that_is_not_nullable_is_passed_by_address(self):
        files, _, _ = self.generated(self.targeting())
        self.assertIn("g_seams.targeting->GetWeaponTargetPos(p0, &p1, p2)", files[rs.SLOTS_H])

    def test_an_out_vec3_cannot_be_nullable(self):
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["GetWeaponTargetPos"]["args"]["pos"]["nullable"] = True
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("an out Vec3, which is `vec3` data and cannot be nullable" in e for e in errors), errors)

    def test_an_array_of_structs_is_a_pointer_and_a_count(self):
        files, errors, _ = self.generated(self.targeting(mode="structs", count="weapon"))
        self.assertEqual(errors, [])
        self.assertIn('ArgStructs(s_call, "pos", ROK_VEC3, a1, (int)a2);', files[rs.HOOKS_H])
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void Run_targeting_GetWeaponTargetPos"):]
        self.assertIn('StructsHolder p1;\n    p1.Parse("pos", ROK_VEC3, ArgScalar<int>("weapon"));', body)
        self.assertIn("g_seams.targeting->GetWeaponTargetPos(p0, (Vec3*)p1.data, p2)", body)

    def test_the_count_names_another_integer_argument(self):
        for count, want in (("nothing", "needs a `count` that names another argument"), ("pos", "needs a `count` that names another argument"), ("unit", "is no integer")):
            _, errors, _ = self.generated(self.targeting(mode="structs", count=count))
            self.assertTrue(any(want in e for e in errors), (count, errors))

    def test_only_an_array_in_is_recorded(self):
        _, errors, _ = self.generated(self.targeting(mode="structs", count="weapon", dir="out"))
        self.assertTrue(any("only an array in is recorded" in e for e in errors), errors)

    def test_the_kind_of_a_struct_form_is_a_value_kind_of_the_argument_type(self):
        _, errors, _ = self.generated(self.targeting(kind="Player"))
        self.assertTrue(any("needs a `kind` that is a value kind" in e for e in errors), errors)
        _, errors, _ = self.generated(self.targeting(kind="Point16"))
        self.assertTrue(any("the argument pos is Vec3*, and the kind Point16 is Point16*" in e for e in errors), errors)

    def test_a_struct_by_value_is_written_as_its_fields_in_one_line(self):
        ann = annotations()
        movement = ann["subsystems"]["movement"].setdefault("slots", {})
        movement.setdefault("NewPointMarker", {}).setdefault("args", {})["pos"] = {"mode": "value", "kind": "Point16", "byPointer": True}
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn('ArgValueStruct(s_call, "a", "pos", ROK_POINT16, a1);', files[rs.HOOKS_H])

    def test_a_value_out_is_recorded_as_the_result_in_the_import_line_and_the_closing_line(self):
        ann = annotations()
        ann["subsystems"]["targeting"]["imports"].append("scripts.GetPieceAngles")
        ann["subsystems"]["targeting"].setdefault("unrecorded_imports", {})["scripts.GetPieceAngles"] = "no recording carries it yet"
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsGetPieceAngles"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("ImportResultValue(line, ROK_ANGLES16, a2);", body)
        self.assertIn('ArgValueStruct(s_tail, "o", "result", ROK_ANGLES16, a2);', body)
        self.assertIn("*a2 = ParseValueText<Angles16>(ROK_ANGLES16, r);", files[rs.SLOTS_H])

    def test_a_value_out_of_another_type_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["scripts"]["slots"]["GetPieceAngles"] = {"args": {"out": {"mode": "value", "kind": "MissionType", "dir": "out"}}}
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("the argument out is Angles16*, and the kind MissionType is MissionType*" in e for e in errors), errors)

    def test_an_unknown_mode_is_an_error(self):
        _, errors, _ = self.generated(self.targeting(mode="nonsense"))
        self.assertTrue(any("unknown mode nonsense" in e for e in errors), errors)


class Polymorphic(unittest.TestCase):
    """N5: a base kind lists its concrete kinds, each concrete kind names its vtable, a code pointer is an index in a table."""

    def generated(self, ann=None):
        return generate(ann)

    def errors(self, ann):
        return self.generated(ann)[1]

    def test_the_base_lists_its_kinds_and_each_kind_its_vtable(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        vtables = files[rs.VTABLES_CPP]
        self.assertIn("extern void (* const g_approachRadiusVtable[])();", vtables)
        self.assertIn('{ "ApproachRadius", sizeof(ApproachRadius), RS_STATE, RT_ORDER, 0, 0, 0, 0, 0, 0 },', text)
        self.assertIn("    case ROK_APPROACHRADIUS:\n        return g_approachRadiusVtable;", vtables)
        self.assertIn('    case ROK_APPROACHRADIUS:\n        return "g_approachRadiusVtable";', vtables)
        base = [l for l in text.split("\n") if l.startswith('    { "OrderFx",')][0]
        self.assertTrue(base.endswith('0, 0, 0, 6, 0, 0 },'), base)
        self.assertIn("kReplayPolyKinds[] = { ROK_APPROACHRADIUS, ROK_RINGAPPROACH, ROK_PATHORDER, ", text)
        self.assertIn("ROK_PLAINTIMER, ROK_ASSAULTTIMER, ", text)
        self.assertIn("ROK_FIXTURETIMER, ROK_FIXTUREASSAULT, ROK_FIXTUREGOALA, ROK_FIXTUREGOALB, ROK_FIXTURETWIN };", text)
        self.assertIn('static_assert(__is_base_of(OrderFx, PathOrder), "PathOrder is a kind of OrderFx");', text)
        self.assertIn('static_assert(__is_polymorphic(RingApproach), "RingApproach has a vtable");', text)

    def test_a_pointer_to_the_base_names_the_base_and_its_target_is_the_base(self):
        files, _, model = self.generated()
        field = [f for f in model["object_fields"] if (f["object"], f["name"]) == ("Order", "attached")][0]
        self.assertEqual((field["target"], field["poly"]), ("OrderFx", "OrderFx"))
        self.assertIn('{ "attached", offsetof(Order, attached), sizeof(((Order*)nullptr)->attached), ROK_ORDER, RK_REF, ROK_ORDERFX,', files[rs.SCHEMA_H])

    def test_an_argument_of_the_base_type_is_recorded_as_the_base(self):
        ann = annotations()
        ann["subsystems"]["units"]["status"] = "pending"
        ann["subsystems"]["units"]["slots"] = {"UnitRefSetValue": {"args": {"value": {"mode": "object", "kind": "OrderFx", "poly": "OrderFx"}}}}
        files, errors, model = self.generated(ann)
        self.assertEqual([e for e in errors if "matches no row" not in e], [])
        arg = model["subsystems"]["units"]["slots"]["UnitRefSetValue"]["args"][1]
        self.assertEqual((arg["mode"], arg["kind"], arg["poly"]), ("object", "OrderFx", "OrderFx"))
        self.assertIn("roots.Add(ROK_ORDERFX, a1);", files[rs.HOOKS_H])

    def test_an_argument_note_of_the_base_needs_poly(self):
        ann = annotations()
        ann["subsystems"]["units"]["slots"] = {"UnitRefSetValue": {"args": {"value": {"mode": "object", "kind": "OrderFx"}}}}
        self.assertTrue(any("the argument value points at the base kind OrderFx and needs" in e for e in self.errors(ann)))

    def test_poly_of_a_kind_that_is_no_base_is_an_error(self):
        ann = annotations()
        ann["subsystems"]["units"]["slots"] = {"UnitRefSetValue": {"args": {"value": {"mode": "object", "kind": "Order", "poly": "Order"}}}}
        self.assertTrue(any("`poly` of the argument value names the base kind" in e for e in self.errors(ann)))

    def test_a_ref_to_a_base_needs_poly(self):
        ann = annotations()
        del [f for f in ann["objects"]["Order"]["fields"] if f["name"] == "attached"][0]["poly"]
        self.assertTrue(any('Order.attached: points at the base kind OrderFx and needs "poly"' in e for e in self.errors(ann)))

    def test_poly_names_the_target(self):
        ann = annotations()
        [f for f in ann["objects"]["Order"]["fields"] if f["name"] == "next"][0]["poly"] = "OrderFx"
        self.assertTrue(any("Order.next: `poly` names the base kind" in e for e in self.errors(ann)))

    def test_a_base_has_no_fields_and_a_kind_has_a_vtable_and_one_base(self):
        ann = annotations()
        ann["objects"]["OrderFx"]["fields"].append({"name": "source", "kind": "ref", "target": "Order"})
        self.assertTrue(any("OrderFx (base): a base kind has no fields" in e for e in self.errors(ann)))
        ann = annotations()
        del ann["objects"]["PathOrder"]["vtable"]
        self.assertTrue(any("OrderFx (base): the kind PathOrder has no vtable" in e for e in self.errors(ann)))
        ann = annotations()
        ann["objects"]["Order"]["kinds"] = ["PathOrder"]
        ann["objects"]["Order"]["fields"] = []
        self.assertTrue(any("the kind PathOrder is also a kind of OrderFx" in e or "Order (base): the kind PathOrder" in e for e in self.errors(ann)))

    def test_two_kinds_cannot_share_a_vtable(self):
        ann = annotations()
        ann["objects"]["RingApproach"]["vtable"] = "g_approachRadiusVtable"
        self.assertTrue(any("RingApproach: the vtable g_approachRadiusVtable is also the vtable of ApproachRadius" in e for e in self.errors(ann)))

    def test_a_vtable_is_a_name_and_belongs_to_a_kind_of_a_base(self):
        ann = annotations()
        ann["objects"]["PathOrder"]["vtable"] = "0x4fd3b8"
        self.assertTrue(any("PathOrder: the vtable is the name of a global" in e for e in self.errors(ann)))
        ann = annotations()
        ann["objects"]["OrderFx"]["kinds"].remove("PathOrder")
        self.assertTrue(any("PathOrder: has a vtable and is a kind of no base" in e for e in self.errors(ann)))

    def test_a_vtable_symbol_names_the_compilers_vtable(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        self.assertIn('extern void (* const g_vtsym_FixtureGoalA[])() __asm__("??_7FixtureGoalA@@6B@");', files[rs.FIXTURE_VTABLES_CPP])
        self.assertIn("    case ROK_FIXTUREGOALA:\n        return g_vtsym_FixtureGoalA;", files[rs.FIXTURE_VTABLES_CPP])
        self.assertIn('static_assert(__is_polymorphic(FixtureGoalA), "FixtureGoalA has a vtable");', files[rs.FIXTURE_SCHEMA_H])

    def test_a_class_with_a_second_vtable_binds_it_by_its_base(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_VTABLES_CPP]
        self.assertIn('extern void (* const g_vtsym_FixtureTwin[])() __asm__("??_7FixtureTwin@@6BFixtureGoalBase@@@");', text)
        self.assertIn('extern void (* const g_vtsec_FixtureTwin_FixtureScanBase[])() __asm__("??_7FixtureTwin@@6BFixtureScanBase@@@");', text)
        self.assertIn("unsigned ReplayExtraVtables(unsigned kind, ReplayExtraVtable* out)", text)
        self.assertIn("static_cast<FixtureScanBase*>(reinterpret_cast<FixtureTwin*>(0x1000))", text)
        self.assertIn("        out[0].vtable = g_vtsec_FixtureTwin_FixtureScanBase;\n        return 1;", text)
        self.assertIn('static_assert(__is_base_of(FixtureScanBase, FixtureTwin) && __is_polymorphic(FixtureScanBase), "FixtureTwin has a vtable of its base FixtureScanBase");', files[rs.FIXTURE_SCHEMA_H])

    def test_a_second_vtable_is_a_list_of_bases_of_a_kind_with_a_vtable_symbol(self):
        for change in ({"vtable_secondary": "FixtureScanBase"}, {"vtable_secondary": []}, {"vtable_secondary": ["not a name"]}, {"vtable_secondary": ["FixtureScanBase", "FixtureScanBase"]}):
            ann = annotations()
            ann["objects"]["FixtureTwin"].update(change)
            self.assertTrue(any("FixtureTwin: `vtable_secondary` is a list of the base classes" in e for e in self.errors(ann)), (change, self.errors(ann)))

    def test_a_second_vtable_list_fits_the_array_of_replay_store_vtables(self):
        ann = annotations()
        ann["objects"]["FixtureTwin"]["vtable_secondary"] = ["FixtureScanBase", "B1", "B2", "B3", "B4"]
        self.assertIn("FixtureTwin: `vtable_secondary` lists 5 bases, more than the 4 that ReplayStoreVtables stores", self.errors(ann))
        source = (rs.ROOT / "src/harness/replay_objects.cpp").read_text()
        self.assertIn("ReplayExtraVtable extra[%d];" % rs.MAX_SECONDARY_VTABLES, source)

    def test_a_vtable_symbol_is_the_mangled_vtable_of_the_type_and_its_global_is_its_own(self):
        for change, message in (({"vtable_symbol": "g_goal"}, "FixtureGoalA: `vtable_symbol` is the mangled name"),
                                ({"vtable_symbol": "??_7FixtureGoalB@@6B@"}, "FixtureGoalA: `vtable_symbol` ??_7FixtureGoalB@@6B@ is not the vtable of the type FixtureGoalA"),
                                ({"vtable": "g_fixtureTimerVtable"}, "the vtable g_fixtureTimerVtable is also the vtable of")):
            ann = annotations()
            ann["objects"]["FixtureGoalA"].update(change)
            self.assertTrue(any(message in e for e in self.errors(ann)), (change, self.errors(ann)))
        ann = annotations()
        del ann["objects"]["FixtureGoalA"]["vtable_symbol"]
        self.assertTrue(any("FixtureGoalBase (base): the kind FixtureGoalA has no vtable" in e for e in self.errors(ann)))

    def test_a_code_field_is_an_index_in_its_table(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn("kReplayCodeOrderNotify[] = {", text)
        self.assertIn("    (const void*)StopOrder,", text)
        self.assertIn('{ "orderNotify", kReplayCodeOrderNotify, %d },' % len(model["code_tables"][0]["entries"]), text)
        self.assertIn('static_assert(__is_pointer(decltype(((OrderTableEntry*)nullptr)->notify)), "OrderTableEntry::notify is a code pointer");', text)
        row_ = [l for l in text.split("\n") if l.startswith('    { "notify",')][0]
        self.assertIn("RK_CODE, 0,", row_)

    def test_the_table_lists_each_function_once_in_the_order_of_registration(self):
        _, _, model = self.generated()
        entries = model["code_tables"][0]["entries"]
        self.assertEqual(len(entries), len(set(entries)))
        self.assertEqual(entries[0], "ReadyOrder")
        self.assertLess(entries.index("StandbyOrder"), entries.index("VtolStandbyOrder"))
        self.assertLess(entries.index("VtolStandbyOrder"), entries.index("StopOrder"))

    def test_a_function_that_no_header_declares_is_an_error(self):
        ann = annotations()
        ann["code_tables"]["orderNotify"]["entries"].append("NoSuchOrder")
        self.assertTrue(any("code table orderNotify: NoSuchOrder is declared in none of its headers" in e for e in self.errors(ann)))

    def test_a_header_of_the_table_is_one_of_the_includes(self):
        ann = annotations()
        ann["includes"].remove("../orders/vtol_orders.h")
        self.assertTrue(any("vtol_orders.h is not one of the schema's `includes`" in e for e in self.errors(ann)))

    def test_the_fill_is_a_slot_of_a_seam(self):
        for fill in ("RegisterAllOrderTypes", "orders.NoSuchSlot", "nowhere.RegisterAllOrderTypes"):
            ann = annotations()
            ann["code_tables"]["orderNotify"]["fill"] = fill
            self.assertTrue(any("`fill` names a slot of a seam" in e for e in self.errors(ann)), fill)

    def test_a_code_field_names_a_table(self):
        ann = annotations()
        [f for f in ann["objects"]["OrderTableEntry"]["fields"] if f["name"] == "notify"][0]["table"] = "nowhere"
        self.assertTrue(any("OrderTableEntry.notify: a code field names a table" in e for e in self.errors(ann)))


class ClassWords(unittest.TestCase):
    MODEL = {"objects": [{"name": "A", "type": "A", "vtable": "g_a"}, {"name": "B", "type": "B", "vtable": "g_b", "vtable_secondary": ["S"]},
                         {"name": "Plain", "type": "Plain"}]}

    def rows(self, *rows):
        return [{"index": r[0], "class": r[1], "base": r[2], "removed": r[3] if len(r) > 3 else ""} for r in rows]

    def test_a_table_that_lists_each_vtable_once_in_index_order_passes(self):
        self.assertEqual(rs.check_class_words(self.rows(("0", "A", ""), ("1", "B", ""), ("2", "B", "S")), self.MODEL), [])

    def test_a_missing_vtable_a_repeat_a_stray_row_and_a_wrong_index_are_errors(self):
        errors = rs.check_class_words(self.rows(("0", "A", ""), ("1", "A", ""), ("3", "Plain", "")), self.MODEL)
        self.assertEqual(len(errors), 5, errors)
        self.assertTrue(any("A is listed twice" in e for e in errors))
        self.assertTrue(any("Plain is no vtable" in e for e in errors))
        self.assertTrue(any("row 2 has the index 3" in e for e in errors))
        self.assertTrue(any("B has no row" in e for e in errors) and any("B (S) has no row" in e for e in errors))

    def test_the_generated_table_writes_each_word_at_its_index(self):
        lines = rs.render_class_words(self.rows(("0", "B", "S"), ("1", "A", "")), self.MODEL)
        self.assertIn("    out[0] = (unsigned)g_vtsec_B_S;", lines)
        self.assertIn("    out[1] = (unsigned)ReplayVtable(ROK_A);", lines)
        self.assertIn("    return 2;", lines)

    def test_a_removed_row_keeps_its_index_and_names_no_vtable(self):
        self.assertEqual(rs.check_class_words(self.rows(("0", "Gone", "", "yes"), ("1", "A", ""), ("2", "B", ""), ("3", "B", "S")), self.MODEL), [])
        errors = rs.check_class_words(self.rows(("0", "A", "", "yes"), ("1", "A", ""), ("2", "B", ""), ("3", "B", "S")), self.MODEL)
        self.assertTrue(any("A is removed but is a vtable" in e for e in errors), errors)
        self.assertIn("    out[0] = 0;", rs.render_class_words(self.rows(("0", "Gone", "", "yes"), ("1", "A", "")), self.MODEL))

    def test_two_swapped_rows_of_the_tagged_table_are_refused(self):
        tagged = self.rows(("0", "A", ""), ("1", "B", ""))
        swapped = self.rows(("0", "B", ""), ("1", "A", ""), ("2", "B", "S"))
        errors = rs.check_class_words_kept(swapped, tagged, "interfaces-v9")
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(all("an index never changes" in e for e in errors), errors)
        self.assertEqual(rs.check_class_words_kept(self.rows(("0", "A", ""), ("1", "B", ""), ("2", "B", "S")), tagged, "interfaces-v9"), [])

    def test_a_dropped_or_revived_row_of_the_tagged_table_is_refused(self):
        tagged = self.rows(("0", "Gone", "", "yes"), ("1", "A", ""))
        self.assertTrue(any("is gone" in e for e in rs.check_class_words_kept(self.rows(("0", "Gone", "", "yes")), tagged, "interfaces-v9")))
        self.assertTrue(any("stays removed" in e for e in rs.check_class_words_kept(self.rows(("0", "Gone", ""), ("1", "A", "")), tagged, "interfaces-v9")))

    def test_a_table_from_before_the_removed_column_reads(self):
        self.assertEqual(rs.parse_class_words("index,class,base\n0,A,\n"), self.rows(("0", "A", "")))

    def test_rendering_an_unknown_row_fails(self):
        with self.assertRaises(rs.Error):
            rs.render_class_words(self.rows(("0", "Plain", "")), self.MODEL)
        with self.assertRaises(rs.Error):
            rs.render_class_words(self.rows(("0", "A", "S")), self.MODEL)

    def test_a_kind_that_loses_its_vtable_is_an_error_of_the_schema(self):
        ann = annotations()
        del ann["objects"]["PathOrder"]["vtable"]
        self.assertTrue(any("class_words.csv: PathOrder is no vtable" in e for e in generate(ann)[1]))

    def test_the_real_table_keeps_the_newest_tagged_table(self):
        tag, tagged = rs.tagged_class_words()
        self.assertEqual(rs.check_class_words_kept(rs.read_class_words(), tagged, tag), [])

    def test_the_real_table_matches_the_schema(self):
        model = {"objects": json.loads((rs.ROOT / "data/replay_schema.json").read_text())["objects"]}
        self.assertEqual(rs.check_class_words(rs.read_class_words(), model), [])


class Callbacks(unittest.TestCase):
    """N6: an import that calls back into the subsystem records each call under its i line, and the stub makes them in order."""

    def generated(self, ann=None):
        return generate(ann)

    def with_import(self, mutate=None, slot="StartScriptWithArgsByIndex", importer="wind_meteors"):
        ann = annotations()
        modes = {"script": {"mode": "object", "kind": "CobScript"}, "name": {"mode": "text"}, "callback": {"mode": "callback", "callback": "Callback", "line": "callback"}}
        params = [x for x in rs.parse_interface("scripts", "ScriptsSeam")["slots"] if x["name"] == slot][0]["params"]
        args = {x["name"]: modes.get(x["name"], {"mode": "scalar"}) for x in params}
        ann["subsystems"]["scripts"]["slots"][slot] = {"args": args}
        ann["subsystems"][importer]["imports"].append("scripts." + slot)
        ann["subsystems"][importer].setdefault("unrecorded_imports", {})["scripts." + slot] = "no recording carries it yet"
        if mutate:
            mutate(ann)
        return ann

    def errors(self, ann):
        return self.generated(ann)[1]

    def test_the_interfaces_are_in_the_schema_with_their_methods(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn("RCB_UNITSCANVISITOR,", text)
        self.assertIn('static const char* const kReplayUnitScanVisitorMethods[] = { "VisitUnit" };', text)
        self.assertIn('{ "UnitScanVisitor", "scanner", 1, kReplayUnitScanVisitorMethods },', text)

    def test_the_recorder_gets_a_class_that_records_and_forwards_each_method(self):
        files, _, _ = self.generated()
        text = files[rs.CALLBACKS_H]
        self.assertIn("class ReplayThunkUnitScanVisitor : public UnitScanVisitor {", text)
        self.assertIn("inline int ReplayThunkUnitScanVisitor::VisitUnit(Unit* a0)", text)
        self.assertIn("ReplayAddObjectName(call.Text(), call.Table(), ROK_UNIT, a0, true);", text)
        self.assertIn("typedef int (__thiscall* Method)(void*, Unit*);", text)
        self.assertIn("int result = ((Method)call.Original(0))(this, a0);", text)
        self.assertIn("ReplayValue(call.Text(), result);", text)
        self.assertIn("ReplayValue(call.Text(), a0);", text)
        self.assertIn("case RCB_CALLBACK: {", text)

    def test_the_replayer_gets_a_player_that_calls_the_modules_object(self):
        files, _, _ = self.generated()
        text = files[rs.CALLBACKS_SLOTS]
        self.assertIn("void PlayCallbacks_UnitScanVisitor(void* object, unsigned handle, const char* import)", text)
        self.assertIn("int result = ((UnitScanVisitor*)object)->VisitUnit(a0);", text)
        self.assertIn("CallbackDone(import, k, args, have.Data());", text)
        self.assertIn("CallbackDone(import, k, args, nullptr);", text)

    def test_a_callback_argument_of_an_import_is_recorded_under_the_i_line(self):
        files, errors, _ = self.generated(self.with_import())
        self.assertEqual(errors, [])
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsStartScriptWithArgsByIndex("):]
        body = body[:body.index("\n}\n")]
        self.assertIn("ReplayCallbackScope cb2;", body)
        self.assertIn("ImportCallback(line, cb2, RCB_CALLBACK, a2);", body)
        self.assertLess(body.index("s_inner_scripts->StartScriptWithArgsByIndex"), body.index("cb2.Stop();"))
        self.assertLess(body.index("cb2.Stop();"), body.index("line.AddText(cb2.Lines());"))
        self.assertLess(body.index("line.AddText(cb2.Lines());"), body.index("FinishImport(line, roots);"))

    def test_the_stub_plays_the_calls_after_it_matches_the_i_line(self):
        files, _, _ = self.generated(self.with_import())
        slots = files[rs.SLOTS_H]
        body = slots[slots.index("Imp_scripts_StartScriptWithArgsByIndex("):]
        body = body[:body.index("\n}\n")]
        self.assertIn("AddObject(t, OBJ_CALLBACK + RCB_CALLBACK, a2);", body)
        self.assertLess(body.index("Enter(t)"), body.index('PlayCallbacks_Callback(a2, OBJ_CALLBACK + RCB_CALLBACK, "scripts.StartScriptWithArgsByIndex");'))

    def test_a_callback_argument_of_a_slot_no_subsystem_imports_is_recorded_as_an_a_line(self):
        def only_note(ann):
            ann["subsystems"]["wind_meteors"]["imports"].remove("scripts.StartScriptWithArgsByIndex")
        files, errors, _ = self.generated(self.with_import(only_note))
        self.assertFalse([e for e in errors if "callback argument" in e])
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsStartScriptWithArgsByIndex("):]
        body = body[:body.index("\n}\n")]
        self.assertIn("ReplayCallbackScope held2;", body)
        self.assertIn('ArgCallback(s_call, "callback", held2, RCB_CALLBACK, a2);', body)
        self.assertLess(body.index("s_inner_scripts->StartScriptWithArgsByIndex"), body.index("held2.Stop();"))
        self.assertLess(body.index("held2.Stop();"), body.index("ArgCallbackExit(s_tail, held2);"))
        self.assertNotIn("ImportCallback", body)

    def test_the_runner_of_a_slot_binds_its_callback_argument_by_the_line(self):
        files, _, _ = self.generated()
        shapes = files[rs.SHAPES_SLOTS]
        body = shapes[shapes.index("void Run_fixture_Notify()"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('Callback* p1 = (Callback*)ArgCallback("done", RCB_CALLBACK);', body)
        self.assertIn("Native_fixture_Notify(p0, p1, p2)", body)
        hooks = files[rs.FIXTURE_HOOKS_INC]
        wrapper = hooks[hooks.index("RecFixtureNotify("):]
        wrapper = wrapper[:wrapper.index("\n}\n")]
        self.assertIn('ArgCallback(s_call, "done", held1, RCB_CALLBACK, a1);', wrapper)
        self.assertIn("ArgCallbackExit(s_tail, held1);", wrapper)

    def test_the_replayer_gets_a_class_per_interface_that_records_the_calls_it_gets(self):
        files, _, _ = self.generated()
        text = files[rs.CALLBACKS_SLOTS]
        self.assertIn("class ReplayHeldUnitScanVisitor : public UnitScanVisitor {", text)
        self.assertIn('HeldCall call(RCB_UNITSCANVISITOR, (const UnitScanVisitor*)this, "VisitUnit");', text)
        self.assertIn("ReplayAddObjectName(call.Text(), g_objects, ROK_UNIT, a0, false);", text)
        self.assertIn("return ParseResult<int>(call.Finish());", text)
        self.assertIn('HeldCall call(RCB_CALLBACK, (const Callback*)this, "Complete");', text)
        self.assertIn("return (UnitScanVisitor*)new (memory) ReplayHeldUnitScanVisitor;", text)
        self.assertIn("return sizeof(ReplayHeldCallback);", text)

    def test_a_ref_or_ptr_field_that_holds_a_callback_is_a_field_kind_of_its_own(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('ROK_FIXTURENOTIFY, RK_CBPTR, RCB_CALLBACK,', text)
        self.assertIn('ROK_FIXTURENOTIFY, RK_CBREF, RCB_CALLBACK,', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNotify*)nullptr)->hook), Callback*), "FixtureNotify::hook holds a Callback*");', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNotify*)nullptr)->link), Ref<Callback>), "FixtureNotify::link holds a Ref<Callback>");', text)

    def test_the_callback_key_of_a_field_is_for_a_ref_or_ptr_and_names_an_entry(self):
        def field(ann, name):
            return [f for f in ann["objects"]["FixtureNotify"]["fields"] if f["name"] == name][0]
        ann = annotations()
        field(ann, "id")["callback"] = "Callback"
        self.assertTrue(any("FixtureNotify.id: the `callback` key is for a ref or ptr field, and this one is i32" in e for e in self.errors(ann)))
        ann = annotations()
        field(ann, "hook")["callback"] = "Nowhere"
        self.assertTrue(any("FixtureNotify.hook: the `callback` Nowhere is no entry of `callbacks`" in e for e in self.errors(ann)))
        ann = annotations()
        field(ann, "hook")["target"] = "Unit"
        self.assertTrue(any("FixtureNotify.hook: a field that holds a callback is" in e and "target" in e for e in self.errors(ann)))
        ann = annotations()
        ann["objects"]["FixtureNotify"]["scope"] = "value"
        self.assertTrue(any("FixtureNotify.hook: only the fields of a state kind hold callbacks" in e for e in self.errors(ann)))

    def fixture_errors(self, mutate):
        fixtures = json.loads(rs.FIXTURES_JSON.read_text())
        mutate(fixtures["fixtures"])
        return rs.generate(read_rows(), annotations(), fixtures=fixtures)[1]

    def test_the_callback_key_is_rejected_on_the_other_forms(self):
        ann = annotations()
        ann["game_fields"]["slowest"]["callback"] = "Callback"
        self.assertTrue(any("Game.slowest: a ref field of Game is" in e for e in self.errors(ann)))
        errors = self.fixture_errors(lambda f: f["Query"]["args"]["first"].update(callback="Callback"))
        self.assertTrue(any("fixtures.Query: the argument first has the mode struct and a `callback` key" in e for e in errors))
        errors = self.fixture_errors(lambda f: f["Notify"]["args"]["done"].update(callback="Nowhere"))
        self.assertTrue(any("fixtures.Notify: the argument done needs a `callback` that is an entry of `callbacks`" in e for e in errors))
        errors = self.fixture_errors(lambda f: f["FillGoals"]["args"]["goals"]["elem"].update(callback="Callback"))
        self.assertTrue(any("fixtures.FillGoals: the `callback` key is for the argument of a callback" in e for e in errors))
        errors = self.fixture_errors(lambda f: f["Query"]["result"].update(callback="Callback"))
        self.assertTrue(any("fixtures.Query: the result has a `callback` key" in e for e in errors))
        ann = annotations()
        ann["callbacks"]["Callback"]["methods"][0]["args"][0]["callback"] = "Callback"
        self.assertTrue(any("callback Callback.Complete: the argument result has a `callback` key" in e for e in self.errors(ann)))
        ann = annotations()
        ann["objects"]["FixtureNotify"]["fields"][0]["elem"] = {"mode": "object", "kind": "Unit", "callback": "Callback"}
        self.assertTrue(any("the `callback` key is for a ref or ptr field, and not for the elements" in e for e in self.errors(ann)))

    def test_a_condition_cannot_read_through_a_field_that_holds_a_callback(self):
        ann = annotations()
        ann["objects"]["FixtureNotify"]["fields"].append({"name": "late", "kind": "i32", "when": {"via": "hook", "field": "id", "equals": 1}})
        self.assertTrue(any("the `via` field hook holds a callback" in e for e in self.errors(ann)))

    def test_the_callback_names_an_entry_and_its_type(self):
        def unknown(ann):
            ann["subsystems"]["scripts"]["slots"]["StartScriptWithArgsByIndex"]["args"]["callback"]["callback"] = "Nowhere"
        self.assertTrue(any("needs a `callback` that is an entry of `callbacks`" in e for e in self.errors(self.with_import(unknown))))

        def wrong(ann):
            ann["subsystems"]["scripts"]["slots"]["StartScriptWithArgsByIndex"]["args"]["callback"]["callback"] = "UnitScanVisitor"
        self.assertTrue(any("the callback UnitScanVisitor is UnitScanVisitor*" in e for e in self.errors(self.with_import(wrong))))

    def test_the_methods_are_the_virtuals_of_the_class_in_order(self):
        ann = annotations()
        ann["callbacks"]["UnitScanVisitor"]["methods"][0]["name"] = "VisitAll"
        self.assertTrue(any("callback UnitScanVisitor: the methods are ['VisitAll'], and the class declares the virtuals ['VisitUnit']" in e for e in self.errors(ann)))
        ann = annotations()
        ann["callbacks"]["UnitScanVisitor"]["header"] = "interfaces/units.h"
        self.assertTrue(any("units.h declares no such class" in e for e in self.errors(ann)))

    def test_a_handle_is_a_name_no_other_handle_has(self):
        ann = annotations()
        ann["callbacks"]["Callback"]["handle"] = "scanner"
        self.assertTrue(any("callback Callback: the handle is a name that no other handle has" in e for e in self.errors(ann)))
        ann = annotations()
        ann["callbacks"]["Callback"]["handle"] = "bank"
        self.assertTrue(any("callback Callback: the handle is a name that no other handle has" in e for e in self.errors(ann)))

    def test_an_argument_has_a_mode_a_type_and_a_kind_that_fit(self):
        ann = annotations()
        ann["callbacks"]["UnitScanVisitor"]["methods"][0]["args"][0]["mode"] = "bytes-in"
        self.assertTrue(any("the argument unit has the mode bytes-in" in e for e in self.errors(ann)))
        ann = annotations()
        ann["callbacks"]["UnitScanVisitor"]["methods"][0]["args"][0]["type"] = "Player*"
        self.assertTrue(any("the argument unit is a pointer to a state kind of the schema" in e for e in self.errors(ann)))
        ann = annotations()
        ann["callbacks"]["Callback"]["methods"][0]["args"][0]["type"] = "Widget"
        self.assertTrue(any("the argument result is Widget, which is no scalar" in e for e in self.errors(ann)))
        ann = annotations()
        ann["callbacks"]["UnitScanVisitor"]["methods"][0]["ret"] = "Widget"
        self.assertTrue(any("the result Widget is void, a scalar or a pointer to a state kind" in e for e in self.errors(ann)))


class Vectors(unittest.TestCase):
    """N8: a BlockVector member is [length/capacity] and its elements, as handles, runs of bytes or lines of fields."""

    def generated(self, ann=None):
        return generate(ann)

    def errors(self, ann):
        return self.generated(ann)[1]

    def field(self, ann, name):
        return [f for f in ann["objects"]["PlayerAI"]["fields"] if f["name"] == name][0]

    def test_each_element_mode_has_a_spec_and_a_check_of_the_c_type(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        fixtures = files[rs.FIXTURE_SCHEMA_H]
        self.assertEqual([(v["mode"], v["kind"], v["ctype"]) for v in model["vectors"] if v["owner"] == "PlayerAI"][:2],
                         [("value", "KeyedCell", "KeyedCell"), ("scalar", "", "short")])
        self.assertEqual([(v["mode"], v["kind"], v["ctype"]) for v in model["vectors"] if v["owner"] == "FixtureSeen"],
                         [("object", "Unit", "Ref<Unit>")])
        self.assertIn("{ RV_OBJECT, ROK_UNIT, sizeof(Ref<Unit>) },", fixtures)
        self.assertIn("{ RV_VALUE, ROK_KEYEDCELL, sizeof(KeyedCell) },", text)
        self.assertIn("{ RV_SCALAR, 0, sizeof(short) },", text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureSeen*)nullptr)->units)::value_type, Ref<Unit>), "FixtureSeen::units holds Ref<Unit>");', fixtures)
        self.assertIn('static_assert(sizeof(decltype(((PlayerAI*)nullptr)->cells)) == 16, "PlayerAI::cells is a block vector");', text)

    def test_the_field_row_names_the_vector_and_the_element_kind_to_walk(self):
        files, _, _ = self.generated()
        row = [l for l in files[rs.FIXTURE_SCHEMA_H].split("\n") if l.startswith('    { "units", offsetof(FixtureSeen,')][0]
        self.assertIn("RK_VECTOR, ROK_UNIT,", row)

    def test_a_header_that_needs_the_packing_of_the_game_is_included_packed(self):
        files, _, _ = self.generated()
        self.assertIn('#pragma pack(push, 1)\n#include "../ai/player_ai.h"\n#pragma pack(pop)', files[rs.SCHEMA_H])

    def test_a_vector_needs_an_element_mode(self):
        ann = annotations()
        del self.field(ann, "counts")["elem"]
        self.assertTrue(any("PlayerAI.counts: a vector needs an `elem` with a mode of cstring, object, scalar, value" in e for e in self.errors(ann)))
        ann = annotations()
        self.field(ann, "counts")["elem"] = {"mode": "pointer"}
        self.assertTrue(any("PlayerAI.counts: a vector needs an `elem`" in e for e in self.errors(ann)))

    def test_an_element_names_a_type_or_a_kind_of_its_mode(self):
        ann = annotations()
        self.field(ann, "counts")["elem"] = {"mode": "scalar", "type": "Widget"}
        self.assertTrue(any("a scalar element needs a `type` of" in e for e in self.errors(ann)))
        ann = annotations()
        [f for f in ann["objects"]["FixtureSeen"]["fields"] if f["name"] == "units"][0]["elem"] = {"mode": "object", "kind": "KeyedCell"}
        self.assertTrue(any("FixtureSeen.units: an object element needs a `kind` that is a state kind" in e for e in self.errors(ann)))
        ann = annotations()
        self.field(ann, "cells")["elem"] = {"mode": "value", "kind": "Unit"}
        self.assertTrue(any("PlayerAI.cells: a value element needs a `kind` that is a value kind" in e for e in self.errors(ann)))

    def test_only_the_fields_of_a_state_or_value_kind_are_vectors(self):
        ann = annotations()
        ann["objects"]["weapondef"]["fields"].append({"name": "v", "kind": "vector", "elem": {"mode": "scalar", "type": "int"}})
        self.assertTrue(any("weapondef.v: only the fields of a state or value kind can be vectors" in e for e in self.errors(ann)))


class Snapshots(unittest.TestCase):
    """N9: an import that returns a buffer the slot fills is recorded by its size and a handle, and the bytes at slot exit."""

    def spec(self, **changes):
        out = {"name": "SimCaptureAlloc", "id": "RI_SIM_CAPTURE_ALLOC",
               "declaration": "void* SimCaptureAlloc(unsigned int bytes, unsigned int* offset);",
               "args": [{"mode": "int", "param": "bytes"}, {"mode": "skip", "param": "offset"}], "result": "snapshot", "bytes": "bytes", "offset": "offset"}
        out.update(changes)
        return out

    def test_the_recorder_writes_the_size_and_the_handle(self):
        text = rs.render_service_end([self.spec()])
        self.assertIn("case RI_SIM_CAPTURE_ALLOC:", text)
        self.assertIn("t.AddInt(a[0].v.i);", text)
        self.assertIn("AddSnapshot(t, (c.result.kind == 1 ? c.result.v.p : nullptr), (unsigned)a[0].v.i, a[1].v.p != nullptr && (c.result.kind == 1 ? c.result.v.p : nullptr) != nullptr ? *(const unsigned*)a[1].v.p : 0);", text)

    def test_the_offset_is_not_a_line(self):
        text = rs.render_service_end([self.spec()])
        self.assertNotIn("offset", text)

    def test_the_replayer_returns_a_buffer_of_its_own_with_its_own_offset(self):
        text = rs.render_service_answers([self.spec()])
        self.assertIn("void* SimCaptureAlloc(unsigned int bytes, unsigned int* offset)", text)
        self.assertIn("t.AddInt((int)bytes);", text)
        self.assertIn("return SnapshotAnswer(result, (unsigned)bytes, offset);", text)

    def test_a_snapshot_needs_a_size_an_offset_and_a_pointer(self):
        self.assertEqual(rs.check_service_snapshots([self.spec()]), [])
        self.assertTrue(rs.check_service_snapshots([self.spec(bytes="nowhere")]))
        self.assertTrue(rs.check_service_snapshots([self.spec(offset="bytes")]))
        self.assertTrue(rs.check_service_snapshots([self.spec(declaration="int SimCaptureAlloc(unsigned int bytes, unsigned int* offset);")]))

    def test_another_result_is_untouched(self):
        self.assertEqual(rs.check_service_snapshots([self.spec(result="int")]), [])


class Services(unittest.TestCase):
    """N7: the services of the files, commands, sim plumbing and load groups, through the services annotation."""

    def spec(self, name, ann=None):
        return [s for s in (ann or annotations())["services"] if s["name"] == name][0]

    def generated(self, ann=None):
        return generate(ann)

    def errors(self, ann):
        return self.generated(ann)[1]

    def test_every_new_service_is_hooked_and_declared(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        names = {s["name"] for s in annotations()["services"]}
        for name in ("FilePrintf", "TdfRecord_FindSubRecord", "TdfRecord_GetFieldFixed", "Translate", "CommandArgs_InitArgs", "ComputeChecksum",
                     "SimAlloc", "SimAllocTagged", "SimFree", "RecordSimEvent", "SimCaptureAlloc", "FindSlotByDpid", "GetSlotDpid"):
            self.assertIn(name, names)
            self.assertIn("RI_", files[rs.SERVICES_H])

    def test_bytes_and_words_are_written_with_their_lengths(self):
        text = rs.render_service_end([self.spec("ComputeChecksum"), self.spec("RecordSimEvent")])
        self.assertIn("ReplayBytes(t, a[0].v.p, a[1].v.i);", text)
        self.assertIn("ReplayAddWords(t, (const unsigned*)a[2].v.p, (unsigned)a[3].v.i);", text)

    def test_a_handle_result_is_a_record_the_replayer_parses(self):
        spec = self.spec("TdfRecord_FindSubRecord")
        self.assertIn("AddHandle(t, OBJ_RECORD, (c.result.kind == 1 ? c.result.v.p : nullptr));", rs.render_service_end([spec]))
        self.assertIn("return (TdfRecord*)ParseHandle(OBJ_RECORD, result);", rs.render_service_answers([spec]))

    def test_a_number_written_through_a_pointer_is_an_out_line(self):
        spec = self.spec("TdfRecord_GetFieldFixed")
        self.assertIn('t.Add("\\n  o dst ");\n        t.AddInt(*(const int*)a[1].v.p);', rs.render_service_end([spec]))
        answers = rs.render_service_answers([spec])
        self.assertIn('OutValue("dst")', answers)
        self.assertIn("*dst = atoi(dstText);", answers)
        self.assertIn("return dst;", answers)

    def test_a_text_result_that_is_null_is_null(self):
        self.assertIn('if (strcmp(result, "null") == 0)\n        return nullptr;', rs.render_service_answers([self.spec("Translate")]))

    def test_a_formatted_text_is_an_argument_the_definition_builds(self):
        answers = rs.render_service_answers([self.spec("FilePrintf")])
        self.assertIn("va_start(list, fmt);", answers)
        self.assertIn("t.AddString(formatted);", answers)

    def test_a_gaf_cursor_import_runs_on_a_modules_own_table(self):
        services = {s["name"]: s for s in annotations()["services"]}
        for name in ("InitGafSequence", "StepGafSequence"):
            answers = rs.render_service_answers([services[name]])
            self.assertIn("OwnCursor own = { 0, 0, 0, nullptr, 0 };", answers)
            self.assertIn("bool owned = OwnGafRecord(", answers)
            self.assertIn('CheckOwnCursor("services.%s", player,' % name, answers)
            self.assertIn("ApplyOwnCursor(player, own);", answers)
        self.assertIn("own = OwnGafInit((const unsigned char*)entry, index);", rs.render_service_answers([services["InitGafSequence"]]))
        self.assertIn("own = OwnGafStep(player);", rs.render_service_answers([services["StepGafSequence"]]))

    def test_a_service_in_a_source_the_replayer_links_is_answered_not_defined(self):
        services = annotations()["services"]
        linked = rs.linked_services(services)
        self.assertEqual({"SimAlloc", "SimAllocTagged", "SimFree"} - linked, set())
        answers = rs.render_service_answers(services, linked)
        self.assertNotIn("void* __cdecl SimAlloc(unsigned int size)\n{", answers)
        self.assertIn("bool ReplayAnswerImport(ReplayImport& c)", answers)
        self.assertIn("case RI_SIM_ALLOC: {", answers)
        self.assertIn("c.Return(AllocAnswer(result, (unsigned)c.args[0].v.i));", answers)

    def test_a_free_goes_on_into_the_real_function(self):
        answers = rs.render_service_answers(annotations()["services"], rs.linked_services(annotations()["services"]))
        body = answers[answers.index("case RI_SIM_FREE: {"):]
        body = body[:body.index("    }\n")]
        self.assertIn("AddFreeName(t, c.args[0].v.p, c.args[1].v.i);", body)
        self.assertIn("return false;", body)

    def test_an_alloc_is_named_by_its_tag_when_the_annotation_has_one(self):
        files, _, _ = self.generated()
        self.assertIn('{ "Player Info", ROK_PLAYERINFO, 185 },', files[rs.SCHEMA_H])
        self.assertIn("AddAlloc(t, (c.result.kind == 1 ? c.result.v.p : nullptr), (const char*)a[0].v.p);", files[rs.SERVICES_INC])

    def test_an_unknown_mode_or_result_is_an_error(self):
        ann = annotations()
        self.spec("Translate", ann)["result"] = "pointer"
        self.assertTrue(any("service Translate: the result pointer is none of" in e for e in self.errors(ann)))
        ann = annotations()
        self.spec("Translate", ann)["args"][0]["mode"] = "wide"
        self.assertTrue(any("the argument key has the unknown mode wide" in e for e in self.errors(ann)))

    def test_bytes_and_ints_name_an_int_argument(self):
        ann = annotations()
        self.spec("ComputeChecksum", ann)["args"][0]["length"] = "nowhere"
        self.assertTrue(any("service ComputeChecksum: the argument data needs a `length` that names an int argument" in e for e in self.errors(ann)))
        ann = annotations()
        self.spec("RecordSimEvent", ann)["args"][2]["count"] = "nowhere"
        self.assertTrue(any("service RecordSimEvent: the argument args needs a `count`" in e for e in self.errors(ann)))

    def test_a_loaded_script_is_named_as_its_holder_in_an_import_line(self):
        spec = self.spec("GetCobChecksum")
        self.assertIn("ReplayAddLoadName(t, Table(), RL_COB, a[0].v.p);", rs.render_service_end([spec]))
        answers = rs.render_service_answers(annotations()["services"], rs.linked_services(annotations()["services"]))
        body = answers[answers.index("case RI_GET_COB_CHECKSUM: {"):]
        body = body[:body.index("    }\n")]
        self.assertIn("ReplayAddLoadName(t, g_objects, RL_COB, c.args[0].v.p, false);", body)
        self.assertIn("c.Return(atoi(result));", body)

    def test_a_load_argument_names_a_load_of_the_schema(self):
        ann = annotations()
        self.spec("GetCobChecksum", ann)["args"][0]["load"] = "nowhere"
        self.assertTrue(any("service GetCobChecksum: the argument table needs a `load` that is an entry of `loads`" in e for e in self.errors(ann)))

    def test_a_quiet_service_writes_no_line_in_a_load_slot(self):
        ann = annotations()
        self.spec("GetGafFrame", ann)["load_quiet"] = True
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        end = files[rs.SERVICES_INC]
        self.assertIn("bool quiet = s_loadOpen && kReplayImportLoadQuiet[c.id];", end)
        self.assertIn("ImportServiceObjects(t, c);", end)
        header = files[rs.SERVICES_H]
        row = header[header.index("kReplayImportLoadQuiet"):]
        self.assertEqual(row.split("{")[1].split("}")[0].split(",")[rs_index(ann, "GetGafFrame")].strip(), "true")

    def test_load_quiet_is_only_ever_true(self):
        ann = annotations()
        self.spec("GetGafFrame", ann)["load_quiet"] = False
        self.assertTrue(any("service GetGafFrame: `load_quiet` is only ever true" in e for e in self.errors(ann)))

    def test_a_service_runs_for_real_in_a_load_slot_in_the_replayer(self):
        ann = annotations()
        answers = rs.render_service_answers(ann["services"], rs.linked_services(ann["services"]))
        self.assertIn("if (QuietInLoad(RI_GAME_RAND)) {\n        return bx_rand(SimRandStream(stream));", answers)
        self.assertIn('QuietMissing("services.TdfFile_LoadFile");', answers)

    def test_a_realloc_is_answered_by_a_real_reallocation_of_its_old_block(self):
        ann = annotations()
        self.assertFalse([e for e in self.errors(ann) if "service SimRealloc" in e])
        answers = rs.render_service_answers(ann["services"], rs.linked_services(ann["services"]))
        body = answers[answers.index("case RI_SIM_REALLOC: {"):]
        body = body[:body.index("    }\n")]
        self.assertIn("AddAllocName(t, c.args[0].v.p);", body)
        self.assertIn("c.Return(ReallocAnswer(result, c.args[0].v.p, (unsigned)c.args[1].v.i));", body)
        self.assertIn("AddRealloc(t, a[0].v.p, (c.result.kind == 1 ? c.result.v.p : nullptr));", rs.render_service_end(ann["services"]))

    def test_a_realloc_needs_an_allocated_old_and_an_int_size(self):
        ann = annotations()
        self.spec("SimRealloc", ann)["old"] = "size"
        self.assertTrue(any("service SimRealloc: a realloc result needs `old` that names an allocated argument" in e for e in self.errors(ann)))
        ann = annotations()
        del self.spec("SimRealloc", ann)["size"]
        self.assertTrue(any("service SimRealloc: a realloc result needs `size`" in e for e in self.errors(ann)))

    def test_an_alloc_needs_its_size_and_its_tags_a_kind_without_a_table(self):
        ann = annotations()
        del self.spec("SimAlloc", ann)["size"]
        self.assertTrue(any("service SimAlloc: an alloc result needs `size`" in e for e in self.errors(ann)))
        ann = annotations()
        ann["alloc_tags"]["Units"] = {"kind": "Unit", "size": 280}
        self.assertTrue(any("the alloc tag Units names a state kind with no table" in e for e in self.errors(ann)))

    def test_a_handle_needs_a_kind_of_file_rec_or_bank(self):
        ann = annotations()
        self.spec("TdfRecord_FindSubRecord", ann)["kind"] = "gaf"
        self.assertTrue(any("a handle result needs a `kind` of file, rec or bank" in e for e in self.errors(ann)))

    def test_a_hook_that_gives_other_arguments_is_an_error(self):
        errors = rs.check_service_hooks(annotations()["services"])
        self.assertEqual(errors, [])
        services = annotations()["services"]
        self.spec("Translate", {"services": services})["args"].append({"mode": "int", "param": "extra"})
        self.assertTrue(any("RI_TRANSLATE" in e for e in rs.check_service_hooks(services)))


class ReentrantServices(unittest.TestCase):
    """ExecuteCommandText: the commands it runs are c lines under its i line."""

    def generated(self, ann=None):
        return generate(ann)

    def spec(self):
        return [s for s in annotations()["services"] if s["name"] == "ExecuteCommandText"][0]

    def test_the_text_and_the_arguments_are_written_by_their_lengths_and_lists(self):
        text = rs.render_service_end([self.spec()])
        self.assertIn("ReplayAddTextN(t, (const char*)a[0].v.p, a[1].v.i);", text)
        self.assertIn("ReplayAddArgs(t, (const CommandArgs*)a[2].v.p);", text)
        self.assertIn("t.AddText(s_nested);\n        s_nested.Clear();", text)

    def emit(self):
        return [x for x in annotations()["services"] if x["name"] == "Emit"][0]

    def test_an_effect_argument_is_written_as_the_value_of_its_kind_in_both_directions(self):
        spec = self.emit()
        self.assertEqual(spec["args"][0], {"mode": "effect", "param": "effect", "size": "size"})
        self.assertIn("ReplayAddEffect(t, kReplaySubsystems[s_sub].events, a[0].v.p, (unsigned)a[1].v.i, Table());", rs.render_service_end([spec]))
        self.assertIn("ReplayAddEffect(t, ReplaySubsystemEvents(g_subsystem), effect, (unsigned int)size, g_objects);", rs.render_service_answers([spec]))

    def test_an_effect_argument_needs_a_size_that_names_an_int_argument(self):
        ann = annotations()
        emit = [s for s in ann["services"] if s["name"] == "Emit"][0]
        self.assertEqual(rs.check_service_specs(ann["services"], ann), [])
        emit["args"][0]["size"] = "effect"
        self.assertTrue(any("needs a `size` that names an int argument" in e for e in rs.check_service_specs(ann["services"], ann)))

    def test_a_value_argument_is_written_as_the_tuple_of_its_fields_in_both_directions(self):
        spec = self.emit()
        spec["args"][0] = {"mode": "value", "param": "effect", "kind": "WindMeteorsSpawn", "size": "size"}
        self.assertIn("ReplayAddValueSized(t, ROK_WINDMETEORSSPAWN, a[0].v.p, (unsigned)a[1].v.i, Table());", rs.render_service_end([spec]))
        self.assertIn("ReplayAddValueSized(t, ROK_WINDMETEORSSPAWN, effect, (unsigned int)size, g_objects);", rs.render_service_answers([spec]))
        del spec["args"][0]["size"]
        self.assertIn("ReplayAddValueOrNull(t, ROK_WINDMETEORSSPAWN, a[0].v.p, Table());", rs.render_service_end([spec]))
        self.assertIn("ReplayAddValueOrNull(t, ROK_WINDMETEORSSPAWN, effect, g_objects);", rs.render_service_answers([spec]))

    def test_a_value_argument_needs_a_value_kind(self):
        ann = annotations()
        wm = [s for s in ann["services"] if s["name"] == "Emit"][0]
        wm["args"][0] = {"mode": "value", "param": "effect", "kind": "WindMeteorsSpawn", "size": "size"}
        self.assertEqual(rs.check_service_specs(ann["services"], ann), [])
        wm["args"][0]["size"] = "effect"
        self.assertTrue(any("names no int argument" in e for e in rs.check_service_specs(ann["services"], ann)))
        wm["args"][0]["size"] = "size"
        wm["args"][0]["kind"] = "Unit"
        self.assertTrue(any("value kind" in e for e in rs.check_service_specs(ann["services"], ann)))

    def test_the_stub_finds_its_line_among_the_nested_imports_and_plays_the_commands(self):
        answers = rs.render_service_answers([self.spec()])
        self.assertIn("const char* result = EnterNested(t);", answers)
        self.assertIn('PlayNestedCalls("services.ExecuteCommandText");', answers)

    def nested_generated(self):
        """The generator's output with a command slot CmdPlan added to the orders seam, as the Cmd slots were before #964 took them out of the interfaces, and orders pending, as it was then."""
        ann = annotations()
        ann["subsystems"]["orders"].setdefault("slots", {})["CmdPlan"] = {"args": {"args": {"mode": "argv"}}}
        ann["subsystems"]["orders"]["status"] = "pending"
        with tempfile.TemporaryDirectory() as d:
            for h in rs.INTERFACES.glob("*.h"):
                (Path(d) / h.name).write_text(h.read_text())
            ai = Path(d) / "orders.h"
            text = ai.read_text()
            start = text.index("struct OrdersSeam {")
            end = text.index("\n};", start)
            ai.write_text(text[:end] + "\n    void (__stdcall* CmdPlan)(CommandArgs* args);" + text[end:])
            with mock.patch.object(rs, "INTERFACES", Path(d)):
                return self.generated(ann)

    def test_a_slot_annotated_nested_is_nestable_with_an_event_argument(self):
        slot = {"nested": True, "args": [{"mode": "event"}, {"mode": "scalar"}], "result": {"mode": "scalar"}}
        self.assertTrue(rs.nestable("Apply", slot))
        self.assertFalse(rs.nestable("Apply", dict(slot, nested=False)))
        self.assertFalse(rs.nestable("Apply", dict(slot, args=[{"mode": "struct"}])))

    def test_a_command_slot_is_nested_and_a_slot_that_is_not_a_command_is_not(self):
        files, errors, model = self.nested_generated()
        self.assertEqual(errors, [])
        slots = model["subsystems"]["orders"]["slots"]
        self.assertTrue(rs.nestable("CmdPlan", slots["CmdPlan"]))
        self.assertFalse(rs.nestable("UpdateWind", model["subsystems"]["wind_meteors"]["slots"]["UpdateWind"]))
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecOrdersCmdPlan("):]
        body = body[:body.index("\n}\n")]
        self.assertIn('line.Add("\\n    c orders.CmdPlan");', body)
        self.assertIn("ImportArgv(line, a0);", body)
        self.assertIn("FinishNested(line);", body)
        nested = hooks[hooks.index("bool IsNestedSlot(unsigned owner, unsigned slot)"):]
        self.assertIn("    case RSL_ORDERS_CMDPLAN:\n        return true;", nested[:nested.index("\n}\n")])
        self.assertIn("if (on[SUB_ORDERS] || any)\n        s_rec_orders.CmdPlan = RecOrdersCmdPlan;", hooks)

    def test_the_replayer_makes_the_nested_calls_through_the_seam_table(self):
        _, _, model = self.nested_generated()
        player = "\n".join(rs.nested_player({"orders": {"slots": {"CmdPlan": model["subsystems"]["orders"]["slots"]["CmdPlan"]}}}))
        self.assertIn("void PlayNestedCalls(const char* import)", player)
        self.assertIn('if (CallbackIs(name, "orders.CmdPlan")) {', player)
        self.assertIn("g_seams.orders->CmdPlan(&p0.args);", player)

    def test_a_length_for_the_text_names_an_int_argument(self):
        ann = annotations()
        [s for s in ann["services"] if s["name"] == "ExecuteCommandText"][0]["args"][0]["length"] = "nowhere"
        self.assertTrue(any("service ExecuteCommandText: the argument text needs a `length`" in e for e in self.generated(ann)[1]))

    def test_a_re_entrant_service_has_an_int_result(self):
        ann = annotations()
        [s for s in ann["services"] if s["name"] == "ExecuteCommandText"][0]["result"] = "text"
        self.assertTrue(any("a re-entrant service has an int or no result" in e for e in self.generated(ann)[1]))


class RawPointers(unittest.TestCase):
    """A ptr field is a raw pointer to a named object, and a service writes the fields of its object argument as o lines."""

    def generated(self, ann=None):
        return generate(ann)

    def spec(self, name, ann=None):
        return [s for s in (ann or annotations())["services"] if s["name"] == name][0]

    def field(self, ann):
        return [f for f in ann["objects"]["Handle"]["fields"] if f["name"] == "src"][0]

    def test_a_ptr_field_has_its_own_kind_and_a_target(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn('{ "src", offsetof(Handle, src), sizeof(void*), ROK_HANDLE, RK_PTR, ROK_FRAMETABLE,', text)
        self.assertIn('static_assert(__is_pointer(decltype(((Handle*)nullptr)->src)), "Handle::src is a raw pointer");', text)

    def test_a_ptr_is_not_walked(self):
        self.assertNotIn("ptr", rs.WALKABLE)

    def test_a_ptr_to_a_value_kind_is_an_error(self):
        ann = annotations()
        self.field(ann)["target"] = "Vec3"
        self.assertTrue(any("Handle.src: a ptr field points at a state kind of the schema" in e for e in self.generated(ann)[1]))

    def test_the_cursor_services_write_the_fields_of_the_handle(self):
        text = rs.render_service_end([self.spec("InitGafSequence"), self.spec("StepGafSequence")])
        out = 'ImportObjectOuts(t, ROK_HANDLE, a[0].v.p, 4, "index", "value", "kind", "src");'
        self.assertEqual(text.count(out), 2)
        self.assertIn("ReplayAddObjectName(t, Table(), ROK_FRAMETABLE, a[1].v.p, true);", text)
        answers = rs.render_service_answers([self.spec("InitGafSequence")])
        self.assertIn('ApplyReach((void*)player, ROK_HANDLE, ".src");', answers)

    def test_the_reach_of_an_argument_names_fields_of_its_kind(self):
        ann = annotations()
        self.spec("StepGafSequence", ann)["args"][0]["reach"] = ["nowhere"]
        self.assertTrue(any("service StepGafSequence: the reach of player names nowhere, which is no field of Handle" in e for e in self.generated(ann)[1]))
        ann = annotations()
        self.spec("InitGafSequence", ann)["args"][2]["reach"] = ["x"]
        self.assertTrue(any("service InitGafSequence: the argument index has a `reach` and is not an object" in e for e in self.generated(ann)[1]))


class Conditions(unittest.TestCase):
    """A `when` on any field: a mask, a value, and an optional `via` field that leads to the object the condition reads."""

    def generated(self, ann=None):
        return generate(ann)

    def field(self, ann, kind, name):
        return [f for f in ann["objects"][kind]["fields"] if f["name"] == name][0]

    def errors(self, ann, kind, name, when):
        self.field(ann, kind, name)["when"] = when
        return self.generated(ann)[1]

    def line(self, text, name, kind):
        return [l for l in text.split("\n") if l.startswith('    { "%s", offsetof(%s,' % (name, kind))][0]

    def test_a_masked_condition_is_in_the_field_table(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertRegex(self.line(text, "count", "FixtureView"), r"RK_I32, 0, 0, 0, \{ \d+, 0, ROK_FIXTUREVIEW, 1u, 0 \}, 0, 0 \},")
        self.assertRegex(self.line(text, "scale", "FixtureView"), r"\{ \d+, 0, ROK_FIXTUREVIEW, 1u, 1 \}")

    def test_a_condition_through_a_field_names_that_field_and_the_kind_it_reaches(self):
        files, _, model = self.generated()
        text = files[rs.SCHEMA_H]
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        moved = self.line(text, "moved", "FixtureSlave")
        self.assertRegex(moved, r"\{ (\d+), (\d+), ROK_PLAYER, 4u, 4 \}")
        read, via = [int(x) for x in re.search(r"\{ (\d+), (\d+), ROK_PLAYER", moved).groups()]
        self.assertEqual((names[read - 1], names[via - 1]), ("Player.flags", "FixtureSlave.player"))
        low = self.line(text, "low", "FixtureSlave")
        read, via = [int(x) for x in re.search(r"\{ (\d+), (\d+), ROK_FIXTUREVIEW, 2u, 0 \}", low).groups()]
        self.assertEqual((names[read - 1], names[via - 1]), ("FixtureView.flags", "FixtureSlave.master"))

    def test_a_condition_without_a_mask_reads_every_bit(self):
        files, _, _ = self.generated()
        self.assertRegex(self.line(files[rs.SCHEMA_H], "weapon0TargetUnit", "Unit"), r"RK_UNITID, ROK_UNIT, 0, 0, \{ \d+, 0, ROK_UNIT, 4294967295u, -32768 \}, 0, 5")

    def test_a_field_without_a_condition_has_an_empty_one(self):
        files, _, _ = self.generated()
        self.assertIn("ROK_FIXTUREVIEW, RK_U16, 0, 0, 0, {}, 0, 0 },", self.line(files[rs.SCHEMA_H], "flags", "FixtureView"))

    def test_a_mask_and_a_value_that_cannot_meet_are_errors(self):
        for when, message in (({"field": "flags", "mask": 0, "equals": 0}, "non-zero integer that fits the 2 bytes"),
                              ({"field": "flags", "mask": 65536, "equals": 0}, "non-zero integer that fits the 2 bytes"),
                              ({"field": "flags", "mask": 1, "equals": 2}, "can never hold"),
                              ({"field": "flags", "mask": 1, "equals": -1}, "can never hold"),
                              ({"field": "flags", "equals": 70000}, "outside the range of FixtureView.flags (0 to 65535)"),
                              ({"field": "flags", "equals": "1"}, "`equals` of a condition is an integer")):
            errors = self.errors(annotations(), "FixtureView", "count", when)
            self.assertTrue(any("FixtureView.count" in e and message in e for e in errors), (when, errors))

    def test_the_field_a_condition_reads_is_an_integer_without_a_condition(self):
        ann = annotations()
        errors = self.errors(ann, "FixtureView", "count", {"field": "scale", "equals": 0})
        self.assertTrue(any("only an integer or flags field can be read" in e for e in errors), errors)
        errors = self.errors(annotations(), "FixtureView", "count", {"field": "total", "equals": 0})
        self.assertTrue(any("FixtureView.total, which has a `when` of its own" in e for e in errors), errors)
        errors = self.errors(annotations(), "FixtureView", "count", {"field": "nowhere", "equals": 0})
        self.assertTrue(any("nowhere, which is no field of FixtureView" in e for e in errors), errors)

    def test_a_via_names_a_plain_field_that_leads_to_an_object(self):
        for when, message in (({"via": "nowhere", "field": "flags", "equals": 0}, "nowhere, which is no field of FixtureSlave"),
                              ({"via": "moved", "field": "flags", "equals": 0}, "the `via` field moved has a `when` of its own"),
                              ({"via": "player", "field": "flags", "equals": 0}, "the condition's `kind` names the table kind it indexes"),
                              ({"via": "player", "kind": "CobScript", "field": "flags1", "equals": 0}, "the condition's `kind` names the table kind it indexes"),
                              ({"via": "master", "kind": "FixtureView", "field": "flags", "equals": 0}, "leads to its target, and `kind` is for an integer"),
                              ({"kind": "Player", "field": "flags", "equals": 0}, "there is no `via`")):
            errors = self.errors(annotations(), "FixtureSlave", "speed", when)
            self.assertTrue(any("FixtureSlave.speed" in e and message in e for e in errors), (when, errors))

    def test_a_condition_is_a_dictionary_of_known_keys(self):
        for when in ({"field": "flags"}, {"equals": 1}, {"field": "flags", "equals": 0, "also": 1}, "flags == 0"):
            errors = self.errors(annotations(), "FixtureView", "count", when)
            self.assertTrue(any("FixtureView.count: a `when` is" in e for e in errors), (when, errors))

    def test_only_a_state_kind_has_a_condition(self):
        ann = annotations()
        self.field(ann, "Vec3", "y")["when"] = {"field": "x", "equals": 0}
        self.assertTrue(any("Vec3.y: only the field of a state kind has a `when`" in e for e in self.generated(ann)[1]))

    def test_a_unitid_field_needs_no_condition(self):
        ann = annotations()
        del self.field(ann, "Unit", "weapon0TargetUnit")["when"]
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "weapon0TargetUnit"')][0]
        self.assertIn("RK_UNITID, ROK_UNIT, 0, 0, {},", row)

    def test_a_unitid_field_without_a_condition_still_needs_its_reach(self):
        ann = annotations()
        del self.field(ann, "FixtureLane", "occupant")["reach"]
        self.assertTrue(any("FixtureLane.occupant needs a reach list" in e for e in self.generated(ann)[1]))

    def test_the_committed_lane_has_a_unitid_without_a_condition(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "occupant", offsetof(FixtureLane, unit)')][0]
        self.assertIn("RK_UNITID, ROK_UNIT, 0, 0, {},", row)


class InsideSites(unittest.TestCase):
    """`inside` lists every {kind, member} a kind is embedded at."""

    def generated(self, ann=None):
        return generate(ann)

    def test_each_site_is_a_row_of_the_site_table(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn('    { ROK_HANDLE, ROK_FEATURE, offsetof(Feature, anim), "anim", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_FEATURE, offsetof(Feature, shadowAnim), "shadowAnim", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_SPOT, offsetof(Spot, anim), "anim", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_SPOT, offsetof(Spot, shadow), "shadow", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_DEBRIS, offsetof(Debris, ref1), "ref1", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_DEBRIS, offsetof(Debris, ref2), "ref2", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_FIXTUREHOLDER, offsetof(FixtureHolder, anim), "anim", 0, 1, 0 },', text)
        self.assertIn('    { ROK_HANDLE, ROK_FIXTUREHOLDER, offsetof(FixtureHolder, shadow), "shadow", 0, 1, 0 },', text)
        self.assertIn('    { ROK_LOSUNITINDEXENTRY, ROK_LOSUNITINDEX, offsetof(LosUnitIndex, players[0]), "players[]", sizeof(((LosUnitIndex*)nullptr)->players[0]), 10, 0 },', text)
        self.assertIn('    { ROK_FACTORYINDEXENTRY, ROK_FACTORYINDEX, offsetof(FactoryIndex, players[0]), "players[]", sizeof(((FactoryIndex*)nullptr)->players[0]), 10, 0 },', text)
        self.assertIn("kReplayInsideSiteCount = 26;", text)

    def test_a_kind_points_at_its_sites(self):
        files, _, _ = self.generated()
        text = files[rs.SCHEMA_H]
        self.assertIn('{ "Handle", sizeof(Handle), RS_STATE, RT_ORDER, 0, 8, 0, 0, 0, 0 },', text)
        self.assertIn('{ "Player", sizeof(Player), RS_STATE, 1, 0, 0, 0, 0, 0, 0 },', text)

    def test_the_sites_of_a_kind_are_in_the_model(self):
        _, _, model = self.generated()
        handle = [o for o in model["objects"] if o["name"] == "Handle"][0]
        self.assertEqual(handle["inside"], [{"kind": "Feature", "member": "anim"}, {"kind": "Feature", "member": "shadowAnim"},
                                            {"kind": "Spot", "member": "anim"}, {"kind": "Spot", "member": "shadow"},
                                            {"kind": "Debris", "member": "ref1"}, {"kind": "Debris", "member": "ref2"},
                                            {"kind": "FixtureHolder", "member": "anim"}, {"kind": "FixtureHolder", "member": "shadow"}])
        self.assertIsNone([o for o in model["objects"] if o["name"] == "Unit"][0]["inside"])

    def test_the_single_site_form_is_an_error(self):
        ann = annotations()
        ann["objects"]["WeaponAimCobCb"]["inside"] = {"kind": "Unit", "member": "aimCob"}
        self.assertTrue(any("WeaponAimCobCb inside: `inside` lists the sites" in e for e in self.generated(ann)[1]))

    def test_a_site_is_an_embed_field_of_a_state_kind(self):
        ann = annotations()
        ann["objects"]["Handle"]["inside"].append({"kind": "FixtureHolder", "member": "id"})
        self.assertTrue(any("Handle inside: the site FixtureHolder.id is no embed field of FixtureHolder that leads to Handle" in e for e in self.generated(ann)[1]))
        ann = annotations()
        ann["objects"]["Handle"]["inside"].append({"kind": "Vec3", "member": "x"})
        self.assertTrue(any("Handle inside: the site Vec3.x is not in a state kind of the schema" in e for e in self.generated(ann)[1]))
        ann = annotations()
        ann["objects"]["Handle"]["inside"].append({"kind": "FixtureHolder", "member": "anim", "extra": 1})
        self.assertTrue(any("Handle inside: a site is" in e for e in self.generated(ann)[1]))

    def test_a_site_belongs_to_one_kind(self):
        ann = annotations()
        ann["objects"]["FrameTable"]["inside"] = [{"kind": "FixtureHolder", "member": "anim"}]
        errors = self.generated(ann)[1]
        self.assertTrue(any("Handle inside: the site FixtureHolder.anim is already the site of a kind" in e for e in errors), errors)

    def test_a_container_is_not_itself_inside_a_kind_and_a_table_is_not_inside_one(self):
        ann = annotations()
        ann["objects"]["FixtureHolder"]["inside"] = [{"kind": "Feature", "member": "anim"}]
        errors = self.generated(ann)[1]
        self.assertTrue(any("Handle inside: the container FixtureHolder is itself inside another kind" in e for e in errors), errors)
        ann = annotations()
        ann["objects"]["Cell"]["inside"] = [{"kind": "FixtureHolder", "member": "anim"}]
        errors = self.generated(ann)[1]
        self.assertTrue(any("Cell inside: a kind with a table is named by its index" in e for e in errors), errors)


class FeatureKinds(unittest.TestCase):
    """Feature, Spot and Pool, and the views they hold."""

    def field(self, kind, name):
        return [f for f in annotations()["objects"][kind]["fields"] if f["name"] == name][0]

    def test_the_tables_are_the_arrays_of_the_game(self):
        kinds = annotations()["objects"]
        self.assertEqual(kinds["Feature"]["table"], {"base": "game", "member": "features", "ref": True, "count": "featureCount", "alloc": 2048})
        self.assertEqual(kinds["Spot"]["table"], {"base": "game", "member": "spots", "ref": True, "count": 2048, "alloc": 2048})
        self.assertEqual(kinds["Pool"]["table"], {"base": "game", "member": "pool", "count": 1})
        self.assertEqual(kinds["ModelState"]["type"], "ModelState")
        self.assertEqual(self.field("Spot", "state")["target"], "ModelState")

    def test_the_two_sides_of_a_union_are_never_live_together(self):
        sprite = {"field": "flags16", "mask": 1, "equals": 1}
        model = {"field": "flags16", "mask": 1, "equals": 0}
        self.assertEqual(self.field("Feature", "filename")["when"], sprite)
        self.assertEqual(self.field("Feature", "object")["when"], model)
        via = {"via": "feature", "kind": "Feature", "field": "flags16", "mask": 1}
        for name in ("anim", "shadow"):
            self.assertEqual(self.field("Spot", name)["when"], dict(via, equals=1))
        for name in ("state", "posX", "posY", "posZ", "velX", "velY", "velZ"):
            self.assertEqual(self.field("Spot", name)["when"], dict(via, equals=0))

    def test_a_view_is_an_alias_of_the_field_it_is_recorded_as(self):
        ann = annotations()
        self.assertEqual(rs.object_targets("Feature::noobject", ann), [("Feature", "flags16")])
        self.assertEqual(rs.object_targets("Feature::footprintX", ann), [("Feature", "footprint")])
        self.assertEqual(rs.object_targets("Feature::animIds", ann), [("Feature", n) for n in ("seqburn", "seqburnshad", "seqdie", "seqdieshad", "seqreclamate", "seqreclamateshad")])
        self.assertEqual(rs.object_targets("Spot::pos2", ann), [("Spot", "posX"), ("Spot", "posY"), ("Spot", "posZ")])
        self.assertEqual(rs.object_targets("Spot::frame", ann), [("Handle", "index")])
        self.assertEqual(rs.object_targets("Spot::animIndex", ann), [("Handle", "src")])
        self.assertEqual(rs.object_targets("Spot::animHi", ann), [("Spot", "timer")])

    def test_every_row_of_the_features_functions_on_these_kinds_names_a_field(self):
        ann = annotations()
        kinds = {"Feature", "Spot", "Pool", "Handle"}
        functions = set(rs.read_assignment()["features"])
        left = sorted({"%s %s" % (r["function"], r["target"]) for r in read_rows()
                       if r["function"] in functions and r["kind"] in rs.OBJECT_KINDS and r["target"].split("::")[0] in kinds and not rs.object_targets(r["target"], ann)})
        self.assertEqual(left, [])

    def test_the_rows_that_need_a_rule_have_one(self):
        ann = annotations()
        have = {(r["kind"], r["target"]) for r in ann["rules"]}
        for want in (("field_escape", "Game::pool"), ("deref_read", "*int"), ("deref_write", "*int"), ("field_read", "Pool::entries"), ("field_read", "Game::cells")):
            self.assertIn(want, have)
        _, errors, model = rs.generate(read_rows(), ann)
        self.assertEqual([e for e in errors if e.startswith("features")], [])
        self.assertNotIn("pending", model["subsystems"]["features"])


class AllOfKinds(unittest.TestCase):
    """A slot names every all-of kind it reaches."""

    def rules(self, extra=()):
        ann = annotations()
        ann["rules"].append({"kind": "field_escape", "target": "Game::p1cd5", "rule": "all-of", "object": "FixtureLane", "note": "test"})
        ann["rules"].append({"kind": "field_escape", "target": "Game::p1b8a", "rule": "all-of", "object": "FixtureCell", "note": "test"})
        rows = [row("WeaponCanReachUnit", "field_escape", t) for t in ("Game::p1cd5", "Game::players", "Game::p1b8a")]
        model, errors = build(rows + list(extra), ann)
        return model["subsystems"]["weapons"]["slots"]["WeaponCanReachUnit"], errors

    def test_a_slot_lists_every_all_of_kind_in_kind_order(self):
        s, errors = self.rules()
        self.assertEqual([e for e in errors if "all-of" in e], [])
        self.assertEqual(s["allOf"], ["Player", "FixtureCell", "FixtureLane"])

    def test_a_kind_named_twice_is_listed_once(self):
        s, errors = self.rules([row("WeaponCanReachUnit", "field_escape", "Game::players")])
        self.assertEqual([e for e in errors if "all-of" in e], [])
        self.assertEqual(s["allOf"], ["Player", "FixtureCell", "FixtureLane"])

    def test_the_generated_slot_has_a_list_of_kinds(self):
        ann = annotations()
        ann["rules"].append({"kind": "field_escape", "target": "Game::p1cd5", "rule": "all-of", "object": "FixtureLane", "note": "test"})
        files, errors, _ = rs.generate(read_rows() + [row("WeaponCanReachUnit", "field_escape", "Game::p1cd5"), row("WeaponCanReachUnit", "field_escape", "Game::players")], ann)
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn("kReplayWeaponsWeaponCanReachUnitAllOf[] = { ROK_PLAYER, ROK_FIXTURELANE };", text)
        slot = [l for l in text.split("\n") if l.startswith('    { "WeaponCanReachUnit", SUB_WEAPONS')][0]
        self.assertTrue(slot.endswith("kReplayWeaponsWeaponCanReachUnitAllOf, 2, nullptr, 0, 0 },"), slot)

    def test_a_slot_with_one_kind_is_a_list_of_one(self):
        files, _, _ = generate(fixtures=False)
        text = files[rs.SCHEMA_H]
        self.assertIn("kReplayWeaponsFindTargetableProjectileAllOf[] = { ROK_PROJECTILE };", text)
        slot = [l for l in text.split("\n") if l.startswith('    { "FindTargetableProjectile", SUB_WEAPONS')][0]
        self.assertTrue(slot.endswith("kReplayWeaponsFindTargetableProjectileAllOf, 1, nullptr, 0, 0 },"), slot)

    def test_a_slot_with_none_has_no_list(self):
        files, _, _ = generate(fixtures=False)
        slot = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "GetWeaponRange", SUB_WEAPONS')][0]
        self.assertTrue(slot.endswith("nullptr, 0, nullptr, 0, 0 },"), slot)

    def test_a_kind_with_no_table_is_an_error(self):
        ann = annotations()
        ann["rules"].append({"kind": "field_escape", "target": "Game::p1cd5", "rule": "all-of", "object": "Vec3", "note": "test"})
        _, errors = build([row("WeaponCanReachUnit", "field_escape", "Game::p1cd5")], ann)
        self.assertTrue(any("the all-of rule names Vec3, which is no table kind of the schema" in e for e in errors), errors)


class DeltaKinds(unittest.TestCase):
    """`delta` on a table kind."""

    def generated(self, ann=None):
        return generate(ann)

    def test_the_kind_row_says_it_is_a_delta(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertTrue(any(l.startswith('    { "FixtureCell", sizeof(FixtureCell), RS_STATE,') and l.endswith(", 0, 0, 0, 0, 1, 0 },") for l in text.split("\n")))
        self.assertTrue(any(l.startswith('    { "FixtureLane", sizeof(FixtureLane), RS_STATE,') and l.endswith(", 0, 0, 0, 0, 0, 0 },") for l in text.split("\n")))
        self.assertTrue([o for o in model["objects"] if o["name"] == "FixtureCell"][0]["delta"])
        self.assertNotIn("delta", [o for o in model["objects"] if o["name"] == "Player"][0])

    def test_a_delta_kind_is_a_state_kind_with_a_table(self):
        ann = annotations()
        ann["objects"]["Handle"]["delta"] = True
        errors = self.generated(ann)[1]
        self.assertTrue(any("Handle delta: only a kind with a table of Game or SimGlobals can be a delta" in e for e in errors), errors)
        self.assertTrue(any("Handle delta: a delta kind is a state kind with no sites, kinds or vtable" in e for e in errors), errors)
        ann = annotations()
        ann["objects"]["Vec3"]["delta"] = True
        errors = self.generated(ann)[1]
        self.assertTrue(any("Vec3 delta: only a kind with a table of Game or SimGlobals can be a delta" in e for e in errors), errors)

    def test_delta_is_true_or_absent(self):
        ann = annotations()
        ann["objects"]["FixtureCell"]["delta"] = "yes"
        self.assertTrue(any("FixtureCell delta: `delta` is true, or absent" in e for e in self.generated(ann)[1]))


class GameRefs(unittest.TestCase):
    """A `ref` field of Game."""

    def generated(self, ann=None):
        return generate(ann)

    def test_the_field_has_a_target_in_the_field_table(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        row = [l for l in text.split("\n") if l.startswith('    { "Game.slowest"')][0]
        self.assertTrue(row.endswith("RK_REF, 0, ROK_FIXTUREVIEW },"), row)
        self.assertLess(text.index("ROK_FIXTUREVIEW,\n"), text.index("kReplayFields[] = {"))
        field = [f for f in model["fields"] if f["name"] == "Game.slowest"][0]
        self.assertEqual((field["kind"], field["target"], field["size"]), ("ref", "FixtureView", 4))

    def test_a_scalar_field_has_no_target(self):
        files, _, _ = self.generated()
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "Game.ticks"')][0]
        self.assertTrue(row.endswith("RK_I32 },"), row)

    def test_the_target_is_a_state_kind_named_at_first_sight(self):
        for target, message in (("Nowhere", "the target Nowhere is no state kind of the schema"),
                                ("Vec3", "the target Vec3 is no state kind of the schema"),
                                ("Handle", "the target Handle has a table behind a ref, sites or kinds"),
                                ("OrderFx", "the target OrderFx has a table behind a ref, sites or kinds")):
            ann = annotations()
            ann["game_fields"]["slowest"]["target"] = target
            errors = self.generated(ann)[1]
            self.assertTrue(any("Game.slowest: " + message in e for e in errors), (target, errors))

    def test_the_target_may_be_a_kind_of_a_table_of_the_block(self):
        ann = annotations()
        ann["game_fields"]["slowest"]["target"] = "Unit"
        self.assertEqual(self.generated(ann)[1], [])

    def test_a_ref_field_has_no_other_keys(self):
        ann = annotations()
        ann["game_fields"]["slowest"]["elem"] = "u8"
        self.assertTrue(any("Game.slowest: a ref field of Game is" in e for e in self.generated(ann)[1]))

    def test_a_ptr_field_of_game_is_a_pointer_row_with_a_target(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "Game.gaf_1480f"')][0]
        self.assertTrue(row.endswith("RK_PTR, 0, ROK_FIXTUREVIEW },"), row)
        field = [f for f in model["fields"] if f["name"] == "Game.gaf_1480f"][0]
        self.assertEqual((field["kind"], field["target"], field["size"]), ("ptr", "FixtureView", 4))

    def test_a_ptr_field_of_game_has_a_state_target_and_no_other_keys(self):
        ann = annotations()
        ann["game_fields"]["gaf_1480f"]["target"] = "Unit"
        self.assertTrue(any("Game.gaf_1480f: the target Unit has a table, sites or kinds" in e for e in self.generated(ann)[1]))
        ann = annotations()
        ann["game_fields"]["gaf_1480f"]["blob"] = {"length": "4"}
        self.assertTrue(any("Game.gaf_1480f: a ptr field of Game is" in e for e in self.generated(ann)[1]))

    def test_a_ptr_field_is_four_bytes(self):
        ann = annotations()
        ann["game_fields"]["flags_2a44"] = {"kind": "ptr", "target": "FixtureView"}
        with self.assertRaises(rs.Error):
            self.generated(ann)

    def test_a_ref_field_is_four_bytes(self):
        ann = annotations()
        ann["game_fields"]["flags_2a44"] = {"kind": "ref", "target": "FixtureView"}
        with self.assertRaises(rs.Error):
            self.generated(ann)


class ArgumentShapes(unittest.TestCase):
    """#765: an out vector of value structs, a cast on a void*, an array sized by a state path, and a nullable in/out value."""

    SPANS = "std::vector<FixtureSpan, std::allocator<FixtureSpan> >*"
    VECTOR = {"mode": "vector", "dir": "out", "elem": {"mode": "value", "kind": "FixtureSpan"}}
    INOUT = {"mode": "struct", "kind": "FixtureAmount", "dir": "inout", "nullable": True}
    SCALAR_INOUT = {"mode": "value", "dir": "inout", "nullable": True}

    def slot(self, params, notes, ret="void", result=None):
        ann = annotations()
        args = [rs.classify_arg({"type": t, "name": n}, notes.get(n), ann) for t, n in params]
        res = rs.classify_result(ret, result, ann)
        return {"args": args, "result": res, "ret": ret, "conv": "__stdcall", "params": [t for t, _ in params]}, ann

    def errors(self, params, notes, ret="void", result=None):
        s, ann = self.slot(params, notes, ret, result)
        return rs.check_forms("x.Y", s["args"], s["result"], ann)

    def generated(self, ann):
        return rs.generate(read_rows(), ann)

    def test_an_out_vector_is_recorded_after_the_import_line_and_pushed_by_the_stub(self):
        s, _ = self.slot([("int", "owner"), (self.SPANS, "goals")], {"goals": self.VECTOR})
        wrapper = "\n".join(rs.wrapper("orders", {}, "Fill", s, {}, True))
        self.assertIn('ImportOutValues(line, "goals", ROK_FIXTURESPAN, a1);', wrapper)
        self.assertNotIn("ImportPending", wrapper)
        stub = "\n".join(rs.import_stub("orders", "Fill", s))
        self.assertIn('ApplyValues(a1, "goals", ROK_FIXTURESPAN);', stub)
        self.assertNotIn('"?"', stub)

    def test_an_out_vector_is_in_no_argument_line_of_the_slot(self):
        s, _ = self.slot([(self.SPANS, "goals")], {"goals": self.VECTOR})
        for phase in "aio":
            self.assertEqual(rs.arg_out(s["args"][0], 0, phase, {}), [])

    def test_an_out_vector_is_an_out_vector_of_values_of_its_own_type(self):
        self.assertEqual(self.errors([(self.SPANS, "goals")], {"goals": self.VECTOR}), [])
        cases = [(dict(self.VECTOR, dir="in"), self.SPANS, "only a vector out is recorded"),
                 ({"mode": "vector", "dir": "out"}, self.SPANS, "needs an `elem` of mode value"),
                 (dict(self.VECTOR, elem={"mode": "object", "kind": "Unit"}), self.SPANS, "needs an `elem` of mode value"),
                 (dict(self.VECTOR, elem={"mode": "value", "kind": "Unit"}), self.SPANS, "needs a `kind` that is a value kind"),
                 (dict(self.VECTOR, elem={"mode": "value", "kind": "Point16"}), self.SPANS,
                  "is %s, and a vector of the kind Point16 is std::vector<Point16, std::allocator<Point16> >*" % self.SPANS)]
        for note, ctype, want in cases:
            errors = self.errors([(ctype, "goals")], {"goals": note})
            self.assertTrue(any(want in e for e in errors), (note, errors))

    def test_a_void_pointer_is_refused_without_a_cast_and_takes_the_modes_of_its_kind_with_one(self):
        note = {"mode": "struct", "kind": "Vec3", "dir": "in", "nullable": True}
        errors = self.errors([("void*", "pos")], {"pos": note})
        self.assertTrue(any("the argument pos is void*, and the kind Vec3 is Vec3*" in e for e in errors), errors)
        self.assertEqual(self.errors([("void*", "pos")], {"pos": dict(note, cast="Vec3*")}), [])

    def test_a_cast_is_applied_in_the_recorder_the_stub_and_the_runner(self):
        s, _ = self.slot([("void*", "pos")], {"pos": {"mode": "struct", "kind": "Vec3", "dir": "in", "nullable": True, "cast": "Vec3*"}})
        self.assertEqual(rs.arg_out(s["args"][0], 0, "a", {}), ['ArgStruct(s_call, "a", "pos", ROK_VEC3, ((Vec3*)a0));'])
        runner = "\n".join(rs.runner("orders", "NewOrder", s))
        self.assertIn('Vec3* p0 = (Vec3*)ParseStructOpt("pos", ROK_VEC3, &p0_value);', runner)
        v, _ = self.slot([("void*", "pos")], {"pos": {"mode": "vec3", "label": "pos", "cast": "Vec3*"}})
        self.assertIn("AddVec3(t, ((Vec3*)a0));", "\n".join(rs.import_stub("orders", "Place", v)))
        self.assertEqual(rs.arg_out(v["args"][0], 0, "i", {}), ['ImportVec3(line, "pos", ((Vec3*)a0));'])

    def test_a_cast_is_for_a_void_pointer_and_a_pointer_mode(self):
        note = {"mode": "struct", "kind": "Vec3", "dir": "in", "cast": "Vec3*"}
        errors = self.errors([("Vec3*", "pos")], {"pos": note})
        self.assertTrue(any("is Vec3*, and only a void* argument takes a `cast`" in e for e in errors), errors)
        errors = self.errors([("void*", "pos")], {"pos": dict(note, cast="Vec3")})
        self.assertTrue(any("the `cast` of the argument pos is a pointer type other than void*" in e for e in errors), errors)
        errors = self.errors([("void*", "pos")], {"pos": {"mode": "scalar", "cast": "Vec3*"}})
        self.assertTrue(any("has a `cast` and the mode scalar" in e for e in errors), errors)

    def test_a_cast_kind_that_does_not_fit_is_an_error(self):
        errors = self.errors([("void*", "pos")], {"pos": {"mode": "struct", "kind": "Point16", "dir": "in", "cast": "Vec3*"}})
        self.assertTrue(any("the argument pos is Vec3*, and the kind Point16 is Point16*" in e for e in errors), errors)

    def ids(self, mode, length, **extra):
        return self.slot([("void*", "ids")], {"ids": dict({"mode": mode, "length": length}, **extra)}, "int", {"mode": "scalar"})

    def test_a_length_that_is_a_state_path_is_read_from_the_state_at_the_call(self):
        s, _ = self.ids("bytes-in", "Game.net.unitCount", elem="i32")
        lines, expr = rs.length_parts(s["args"][0], 0)
        self.assertEqual(lines, ["const auto* l0_0 = ReplayStep(g_game);",
                                 "const auto* l0_1 = l0_0 != nullptr ? ReplayStep(l0_0->net) : nullptr;",
                                 "int len0 = l0_1 != nullptr ? (int)l0_1->unitCount : 0;"])
        self.assertEqual(expr, "(len0 * 4)")
        wrapper = "\n".join(rs.wrapper("units", {}, "Read", s, {}, True))
        self.assertIn("int len0 = l0_1 != nullptr ? (int)l0_1->unitCount : 0;", wrapper)
        self.assertLess(wrapper.index("int len0"), wrapper.index("ReplayText line;"))
        self.assertIn("ImportBytes(line, a0, (len0 * 4));", wrapper)
        stub = "\n".join(rs.import_stub("units", "Read", s))
        self.assertIn("AddBytes(t, a0, (len0 * 4));", stub)

    def test_a_state_path_without_elem_is_a_length_in_bytes(self):
        s, _ = self.ids("bytes-out", "Game.width")
        lines, expr = rs.length_parts(s["args"][0], 0)
        self.assertEqual((len(lines), expr), (2, "len0"))
        wrapper = "\n".join(rs.wrapper("units", {}, "Fill", s, {}, True))
        self.assertIn('ImportOutBytes(line, "ids", a0, (int)result, len0);', wrapper)
        self.assertIn('ApplyBytes(a0, len0, "ids");', "\n".join(rs.import_stub("units", "Fill", s)))

    def test_a_result_in_elements_is_scaled_to_bytes(self):
        params = [("void*", "ids"), ("int", "capacity")]
        args = {"ids": {"mode": "bytes-out", "length": "capacity", "elem": "u16", "resultElem": "u16"}}
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        self.assertEqual(self.errors(params, args, "int", {"mode": "scalar"}), [])
        wrapper = "\n".join(rs.wrapper("map", {}, "Fill", s, {}, True))
        self.assertIn('ImportOutBytes(line, "ids", a0, (int)result * 2, (a1 * 2));', wrapper)

    def test_an_element_may_be_a_number_of_bytes(self):
        params = [("void*", "out"), ("int", "capacity")]
        args = {"out": {"mode": "bytes-out", "length": "capacity", "elem": 16, "resultElem": 16}}
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        self.assertEqual(self.errors(params, args, "int", {"mode": "scalar"}), [])
        wrapper = "\n".join(rs.wrapper("units", {}, "Fill", s, {}, False))
        self.assertIn('ArgOutBytes(s_tail, "out", a0, (int)result * 16, (a1 * 16));', wrapper)
        for bad in (0, -4, True, 2.5):
            errors = self.errors(params, {"out": {"mode": "bytes-out", "length": "capacity", "elem": bad}}, "int", {"mode": "scalar"})
            self.assertTrue(any("the `elem` of" in e for e in errors), (bad, errors))

    def test_a_result_element_is_for_bytes_out_only(self):
        params = [("void*", "ids"), ("int", "capacity")]
        for mode in ("bytes-in",):
            errors = self.errors(params, {"ids": {"mode": mode, "length": "capacity", "resultElem": "u16"}}, "int", {"mode": "scalar"})
            self.assertTrue(any("`resultElem` of" in e for e in errors), errors)
        errors = self.errors(params, {"ids": {"mode": "bytes-out", "length": "capacity", "resultElem": "nope"}}, "int", {"mode": "scalar"})
        self.assertTrue(any("`resultElem` of" in e for e in errors), errors)

    def test_unit_ids_are_for_bytes_out_in_elements_with_an_importer(self):
        params = [("void*", "ids"), ("int", "capacity")]
        bad = [
            {"mode": "bytes-in", "length": "capacity", "idsOf": "Unit", "importer": "orders"},
            {"mode": "bytes-out", "length": "capacity", "idsOf": "Unit", "importer": "orders"},
            {"mode": "bytes-out", "length": "capacity", "resultElem": "u16", "idsOf": "Unit"},
            {"mode": "bytes-out", "length": "capacity", "resultElem": "u16", "idsOf": "Unit", "importer": "nowhere"},
        ]
        for note in bad:
            errors = self.errors(params, {"ids": note}, "int", {"mode": "scalar"})
            self.assertTrue(any("`idsOf` of" in e for e in errors), (note, errors))

    def test_a_slot_records_its_bytes_out_after_the_call(self):
        params = [("void*", "out"), ("unsigned int", "size")]
        args = {"out": {"mode": "bytes-out", "length": "size"}}
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        self.assertEqual(self.errors(params, args, "int", {"mode": "scalar"}), [])
        wrapper = "\n".join(rs.wrapper("pathfinding", {}, "Poll", s, {}, False))
        self.assertIn('ArgOutBytes(s_tail, "out", a0, (int)result, a1);', wrapper)
        self.assertNotIn("ArgPending", wrapper)
        runner = "\n".join(rs.runner("pathfinding", "Poll", s))
        self.assertIn('CompareBytes("out", g_bytes_pathfinding_Poll_0, (int)g_result_pathfinding_Poll, g_bytes_pathfinding_Poll_0_length);', runner)

    def test_a_scratch_buffer_is_passed_and_never_recorded(self):
        params = [("int*", "points"), ("int", "capacity")]
        args = {"points": {"mode": "scratch", "capacity": "capacity"}}
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        self.assertEqual(self.errors(params, args, "int", {"mode": "scalar"}), [])
        wrapper = "\n".join(rs.wrapper("pathfinding", {}, "Poll", s, {}, False))
        self.assertNotIn('"points"', wrapper)
        runner = "\n".join(rs.runner("pathfinding", "Poll", s))
        self.assertIn('ScratchHolder p0;', runner)
        self.assertIn('p0.Reserve(sizeof(int) * (size_t)ArgScalar<int>("capacity"));', runner)

    def test_a_scratch_buffer_needs_a_capacity_after_it(self):
        params = [("int", "capacity"), ("int*", "points")]
        errors = self.errors(params, {"points": {"mode": "scratch", "capacity": "capacity"}})
        self.assertTrue(any("needs a `capacity` that names an integer argument after it" in e for e in errors), errors)
        errors = self.errors([("int*", "points")], {"points": {"mode": "scratch"}})
        self.assertTrue(any("needs a `capacity`" in e for e in errors), errors)
        errors = self.errors([("void*", "points"), ("int", "capacity")], {"points": {"mode": "scratch", "capacity": "capacity"}})
        self.assertTrue(any("not void*" in e for e in errors), errors)

    COUNT = {"PATH_EVENT_PROGRESS": "PathfindingProgress.count", "PATH_EVENT_FINISHED": "PathfindingFinished.count"}
    POLL = [("PathfindingEventHeader*", "out"), ("unsigned int", "size"), ("PathPoint*", "points"), ("int", "capacity")]

    def array(self, **extra):
        out = {"mode": "array", "dir": "out", "interface": "pathfinding", "elem": "PathPoint", "from": "out", "size": "result",
               "capacity": "capacity", "kinds": "PathEventKind", "count": self.COUNT}
        out.update(extra)
        return out

    def poll_notes(self, **extra):
        return {"out": {"mode": "bytes-out", "length": "size"}, "points": {"mode": "scratch", "capacity": "capacity", "import": self.array(**extra)}}

    def test_an_array_import_is_the_points_that_follow_the_event_the_import_returned(self):
        notes = self.poll_notes()
        self.assertEqual(self.errors(self.POLL, notes, "int", {"mode": "scalar"}), [])
        s, _ = self.slot(self.POLL, notes, "int", {"mode": "scalar"})
        wrapper = "\n".join(rs.wrapper("pathfinding", {}, "Poll", s, {}, True))
        self.assertIn("static const ReplayCountRule rules[] = { { 1, 20 }, { 2, 24 } };", wrapper)
        self.assertIn('ImportOutBytes(line, "points", a2, ReplayArrayCount(a0, (unsigned)result, rules, 2, (int)a3) * 4, (int)a3 * 4);', wrapper)
        self.assertEqual(wrapper.count("ImportPending(line);"), 2)
        stub = "\n".join(rs.import_stub("pathfinding", "Poll", rs.import_view(s)))
        self.assertIn('ApplyBytes(a2, ReplayArrayCount(a0, (unsigned)ParseResult<int>(r), rules, 2, (int)a3) * 4, "points");', stub)

    def test_an_array_that_goes_in_is_the_bytes_of_as_many_elements_as_the_event_says(self):
        params = [("const PathfindingEventHeader*", "event"), ("unsigned int", "size"), ("const PathPoint*", "waypoints")]
        notes = {"event": {"mode": "bytes-in", "length": "size"}, "waypoints": self.array(dir="in", size="size", max=64, **{"from": "event"})}
        notes["waypoints"].pop("capacity")
        self.assertEqual(self.errors(params, notes), [])
        s, _ = self.slot(params, notes)
        wrapper = "\n".join(rs.wrapper("movement", {}, "ApplyPathEvent", s, {}, True))
        self.assertIn("ImportBytes(line, a2, ReplayArrayCount(a0, (unsigned)a1, rules, 2, 64) * 4);", wrapper)
        stub = "\n".join(rs.import_stub("movement", "ApplyPathEvent", s))
        self.assertIn("AddBytes(t, a2, ReplayArrayCount(a0, (unsigned)a1, rules, 2, 64) * 4);", stub)

    def test_an_array_names_its_event_its_elements_and_its_counts(self):
        notes = self.poll_notes(elem="Nowhere")
        self.assertTrue(any("`elem` of the argument points names a struct" in e for e in self.errors(self.POLL, notes, "int", {"mode": "scalar"})))
        notes = self.poll_notes(**{"from": "points"})
        self.assertTrue(any("`from` of the argument points names the argument that holds the event" in e for e in self.errors(self.POLL, notes, "int", {"mode": "scalar"})))
        notes = self.poll_notes(count={"PATH_EVENT_FINISHED": "PathfindingFinished.nowhere"})
        self.assertTrue(any("which is no member of a struct" in e for e in self.errors(self.POLL, notes, "int", {"mode": "scalar"})))
        notes = self.poll_notes(count={"PATH_EVENT_NOWHERE": "PathfindingFinished.count"})
        self.assertTrue(any("which is no enumerator of PathEventKind" in e for e in self.errors(self.POLL, notes, "int", {"mode": "scalar"})))
        notes = self.poll_notes(max=64)
        self.assertTrue(any("a `capacity` (an integer argument) or a `max`" in e for e in self.errors(self.POLL, notes, "int", {"mode": "scalar"})))

    def test_an_array_of_a_recorded_slot_is_refused(self):
        ann = annotations()
        ann["subsystems"]["pathworld"]["slots"]["SeenSize"] = {"args": {"width": {"mode": "array", "dir": "out", "interface": "pathfinding", "elem": "PathPoint", "from": "height",
                                                                                   "size": "result", "max": 4, "kinds": "PathEventKind", "count": self.COUNT},
                                                                          "height": {"mode": "scalar", "dir": "out"}}, "functions": ["WorldTick"]}
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("an array is for an import" in e for e in errors), errors)

    def test_the_layout_of_an_event_is_the_compilers(self):
        self.assertEqual(rs.struct_layout("pathfinding", "PathfindingFinished")[0], 28)
        self.assertEqual(rs.struct_layout("pathfinding", "PathfindingFinished")[2]["count"], 24)
        self.assertEqual(rs.struct_layout("pathfinding", "PathfindingProgress")[2]["count"], 20)
        self.assertEqual(rs.struct_layout("pathfinding", "PathPoint")[0], 4)

    def test_a_scalar_out_is_written_after_the_import_line_and_written_back_by_the_stub(self):
        params = [("int*", "width"), ("int*", "height")]
        args = {"width": {"mode": "scalar", "dir": "out"}, "height": {"mode": "scalar", "dir": "out"}}
        s, _ = self.slot(params, args)
        self.assertEqual(self.errors(params, args), [])
        wrapper = "\n".join(rs.wrapper("pathworld", {}, "SeenSize", s, {}, True))
        self.assertIn('ImportOutScalar(line, "width", a0);', wrapper)
        self.assertIn('ImportOutScalar(line, "height", a1);', wrapper)
        self.assertNotIn("ImportValue", wrapper)
        stub = "\n".join(rs.import_stub("pathworld", "SeenSize", s))
        self.assertIn('ApplyOutScalar(a0, "width");', stub)
        self.assertNotIn("ReplayValue", stub)

    def test_a_scalar_out_is_a_pointer_to_a_scalar_that_only_goes_out(self):
        errors = self.errors([("int", "width")], {"width": {"mode": "scalar", "dir": "out"}})
        self.assertTrue(any("is a pointer to one of" in e for e in errors), errors)
        errors = self.errors([("int*", "width")], {"width": {"mode": "scalar", "dir": "inout"}})
        self.assertTrue(any("only out is allowed on a scalar" in e for e in errors), errors)

    def test_a_scratch_buffer_is_refused_on_an_imported_slot(self):
        ann = annotations()
        ann["subsystems"]["pathworld"]["slots"]["SeenSize"] = {"record": False, "reason": "x", "args": {"width": {"mode": "scratch", "capacity": "height"}, "height": {"mode": "scalar", "dir": "out"}}}
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("a scratch buffer is for a recorded slot, and this slot is imported" in e for e in errors), errors)

    def test_a_float_scalar_out_of_a_slot_is_an_o_line_the_replayer_compares(self):
        params = [("float*", "amount")]
        args = {"amount": {"mode": "scalar", "dir": "out"}}
        self.assertEqual(self.errors(params, args), [])
        self.assertTrue(any("is a pointer to one of" in e for e in self.errors([("double*", "amount")], args)))
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        a = s["args"][0]
        self.assertEqual(rs.arg_out(a, 0, "a", {}, True), [])
        self.assertEqual(rs.arg_out(a, 0, "o", {}, True), ['if (a0 != nullptr) ArgValue(s_tail, "amount", *a0, "o");'])
        self.assertEqual(rs.arg_out(a, 0, "o", {}), [])
        runner = "\n".join(rs.runner("map", "Pick", s))
        self.assertIn('SetClosing("amount ", "result");', runner)
        self.assertIn('CompareOutScalar("amount", &g_out_map_Pick_0);', runner)
        self.assertIn("g_seams.map->Pick(&g_out_map_Pick_0)", runner)

    def test_a_pointer_to_a_pointer_out_is_null_or_the_value_the_caller_gave(self):
        params = [("Vec3**", "energy")]
        args = {"energy": {"mode": "outptr", "kind": "Vec3"}}
        self.assertEqual(self.errors(params, args), [])
        s, _ = self.slot(params, args, "int", {"mode": "scalar"})
        a = s["args"][0]
        self.assertEqual(rs.arg_out(a, 0, "a", {}, True), [])
        self.assertEqual(rs.arg_out(a, 0, "i", {}, True), [])
        self.assertEqual(rs.arg_out(a, 0, "o", {}, True), ['ArgOutPtr(s_tail, "energy", ROK_VEC3, (const void* const*)a0);'])
        runner = "\n".join(rs.runner("map", "Pick", s))
        self.assertIn("g_out_map_Pick_0_ptr = &g_out_map_Pick_0;", runner)
        self.assertIn('SetClosing("energy ", "result");', runner)
        self.assertIn('CompareOutPtr("energy", ROK_VEC3, g_out_map_Pick_0_ptr, &g_out_map_Pick_0);', runner)
        self.assertIn("g_seams.map->Pick(&g_out_map_Pick_0_ptr)", runner)

    def test_an_outptr_with_axes_xz_records_and_compares_x_and_z_only(self):
        args = {"energy": {"mode": "outptr", "kind": "Vec3", "axes": "xz"}}
        self.assertEqual(self.errors([("Vec3**", "energy")], args), [])
        s, _ = self.slot([("Vec3**", "energy")], args, "int", {"mode": "scalar"})
        self.assertEqual(rs.arg_out(s["args"][0], 0, "o", {}, True), ['ArgOutPtrXz(s_tail, "energy", (const Vec3* const*)a0);'])
        self.assertIn('CompareOutPtrXz("energy", g_out_map_Pick_0_ptr);', "\n".join(rs.runner("map", "Pick", s)))
        errors = self.errors([("Vec3**", "energy")], {"energy": {"mode": "outptr", "kind": "Vec3", "axes": "xy"}})
        self.assertTrue(any("`axes` of an outptr is xz" in e for e in errors), errors)

    def test_an_outptr_is_a_pointer_to_a_pointer_to_a_value_kind(self):
        for ctype, kind in (("Vec3*", "Vec3"), ("Vec3**", "Point16"), ("Vec3**", "Unit")):
            errors = self.errors([(ctype, "energy")], {"energy": {"mode": "outptr", "kind": kind}})
            self.assertTrue(errors, (ctype, kind))
        errors = self.errors([("Vec3**", "energy")], {"energy": {"mode": "outptr", "kind": "Vec3", "dir": "in"}})
        self.assertTrue(any("takes no `dir`, `nullable` or `when`" in e for e in errors), errors)

    def test_a_length_that_is_an_argument_is_what_it_was(self):
        s, _ = self.slot([("void*", "src"), ("int", "len")], {"src": {"mode": "bytes-in", "length": "len"}}, "int", {"mode": "scalar"})
        self.assertEqual(self.errors([("void*", "src"), ("int", "len")], {"src": {"mode": "bytes-in", "length": "len"}}, "int", {"mode": "scalar"}), [])
        wrapper = "\n".join(rs.wrapper("files", {}, "Write", s, {}, True))
        self.assertIn("ImportBytes(line, a0, a1);", wrapper)
        self.assertNotIn("ReplayStep", wrapper)

    def test_a_length_names_an_integer_argument_or_a_path_through_game(self):
        cases = [("nothing", "needs a `length` that names another argument or a path through Game"),
                 ("ids", "needs a `length` that names another argument or a path through Game"),
                 ("name", "is no integer"),
                 ("Other.net.unitCount", "needs a `length` that names another argument or a path through Game"),
                 ("Game.nowhere.unitCount", "starts at nowhere, which is no member of Game")]
        for length, want in cases:
            errors = self.errors([("void*", "ids"), ("char*", "name")], {"ids": {"mode": "bytes-in", "length": length}}, "int", {"mode": "scalar"})
            self.assertTrue(any(want in e for e in errors), (length, errors))
        errors = self.errors([("void*", "ids")], {"ids": {"mode": "bytes-in", "length": "Game.width", "elem": "i128"}}, "int", {"mode": "scalar"})
        self.assertTrue(any("the `elem` of the argument ids is one of" in e for e in errors), errors)

    def test_an_in_out_value_goes_in_as_a_value_and_comes_out_as_an_o_line(self):
        s, _ = self.slot([("FixtureAmount*", "count")], {"count": self.INOUT})
        a = s["args"][0]
        self.assertEqual(rs.arg_out(a, 0, "a", {}), ['ArgInOut(s_call, "count", ROK_FIXTUREAMOUNT, a0);'])
        self.assertEqual(rs.arg_out(a, 0, "i", {}), ["ImportInOut(line, ROK_FIXTUREAMOUNT, a0);"])
        self.assertEqual(rs.arg_out(a, 0, "o", {}), ['ArgInOutExit(s_tail, "count", ROK_FIXTUREAMOUNT, a0);'])
        wrapper = "\n".join(rs.wrapper("units", {}, "Query", s, {}, True))
        self.assertIn('ImportOutInOut(line, "count", ROK_FIXTUREAMOUNT, a0);', wrapper)
        stub = "\n".join(rs.import_stub("units", "Query", s))
        self.assertIn("AddInOut(t, ROK_FIXTUREAMOUNT, a0);", stub)
        self.assertIn('ApplyInOut(a0, "count", ROK_FIXTUREAMOUNT);', stub)

    def test_a_nullable_out_struct_writes_null_going_in_and_its_fields_only_when_it_is_set_and_the_condition_holds(self):
        s, _ = self.slot([("FixtureAmount*", "cell")], {"cell": self.OUTOPT}, "unsigned short", {"mode": "scalar"})
        a = s["args"][0]
        self.assertEqual(rs.arg_out(a, 0, "a", {}), ['ArgNullOut(s_call, "cell", a0);'])
        self.assertEqual(rs.arg_out(a, 0, "i", {}), [])
        self.assertEqual(rs.arg_out(a, 0, "o", {}), ['if (result != 65535 && a0 != nullptr) ArgStruct(s_tail, "o", "cell", ROK_FIXTUREAMOUNT, a0);'])
        wrapper = "\n".join(rs.wrapper("features", {}, "Find", s, {}, True))
        self.assertIn('if (result != 65535) ImportOutInOut(line, "cell", ROK_FIXTUREAMOUNT, a0);', wrapper)
        stub = "\n".join(rs.import_stub("features", "Find", s))
        self.assertNotIn("AddInOut", stub)
        self.assertIn('ApplyInOut(a0, "cell", ROK_FIXTUREAMOUNT);', stub)

    def test_the_replayer_passes_a_nullable_out_struct_as_null_when_the_recording_says_so_and_compares_it_when_set(self):
        s, _ = self.slot([("FixtureAmount*", "cell")], {"cell": self.OUTOPT}, "unsigned short", {"mode": "scalar"})
        runner = "\n".join(rs.runner("features", "Find", s))
        self.assertIn('g_out_features_Find_0_null = ParseNullOut("cell");', runner)
        self.assertIn("g_seams.features->Find(g_out_features_Find_0_null ? nullptr : &g_out_features_Find_0)", runner)
        self.assertIn('if (g_result_features_Find != 65535 && !g_out_features_Find_0_null) CompareStruct("cell", ROK_FIXTUREAMOUNT, &g_out_features_Find_0);', runner)

    def test_a_text_result_is_recorded_as_the_text_and_compared_as_the_text(self):
        s, _ = self.slot([], {}, "const char*", {"mode": "text"})
        self.assertEqual(rs.result_out(s["result"], {}, "o"), ['ArgValue(s_tail, "result", (const char*)result, "o");'])
        runner = "\n".join(rs.runner("units", "Label", s))
        self.assertIn("CompareResult((const char*)g_result_units_Label);", runner)

    def test_a_weapon_result_is_recorded_by_its_name_and_its_reach_and_compared_by_its_name(self):
        s, _ = self.slot([], {}, "WeaponDef*", {"mode": "weapon", "reach": ["flags"]})
        self.assertEqual(rs.result_out(s["result"], {}, "o"), ['ArgWeaponResult(s_tail, result, 1, "flags");'])
        runner = "\n".join(rs.runner("units", "Pick", s))
        self.assertIn("CompareWeaponResult(g_result_units_Pick);", runner)

    def test_an_all_of_rule_may_name_a_table_behind_a_ref_field_and_not_a_kind_with_no_table(self):
        _, errors, model = generate()
        self.assertEqual([e for e in errors if "all-of" in e], [])
        self.assertEqual(model["subsystems"]["mission"]["slots"]["CountStartPositions"]["allOf"], ["Mission", "MissionRule"])
        ann = annotations()
        for rule in ann["rules"]:
            if rule["target"] == "Mission::missionIndex":
                rule["object"] = "MissionType"
        errors = rs.generate(read_rows(), ann)[1]
        self.assertTrue(any("the all-of rule names MissionType, which is no table kind of the schema" in e for e in errors), errors)

    def test_a_condition_is_result_not_equal_to_a_number(self):
        for when, ok in (("result != 0", True), ("result != 65535", True), ("result != x", False)):
            ann = annotations()
            ann["subsystems"]["targeting"]["slots"]["GetWeaponTargetPos"]["args"]["pos"]["when"] = when
            errors = rs.generate(read_rows(), ann)[1]
            self.assertEqual(not any("`when` is only" in e for e in errors), ok, (when, errors))

    def test_the_replayer_passes_an_in_out_value_by_address_or_null_and_compares_it_after(self):
        s, _ = self.slot([("FixtureAmount*", "count")], {"count": self.INOUT}, "int", {"mode": "scalar"})
        runner = "\n".join(rs.runner("units", "Query", s))
        self.assertIn('FixtureAmount* p0 = (FixtureAmount*)ParseInOut("count", ROK_FIXTUREAMOUNT, &g_inout_units_Query_0);', runner)
        self.assertIn('SetClosing("count ", "result");', runner)
        self.assertIn('CompareInOut("count", ROK_FIXTUREAMOUNT, g_inout_units_Query_0_null ? nullptr : &g_inout_units_Query_0);', runner)
        self.assertIn("g_seams.units->Query(p0)", runner)

    OUTOPT = {"mode": "struct", "kind": "FixtureAmount", "dir": "out", "nullable": True, "when": "result != 65535"}

    def test_an_in_out_value_and_an_out_struct_can_be_nullable(self):
        self.assertEqual(self.errors([("FixtureAmount*", "count")], {"count": self.INOUT}), [])
        self.assertEqual(self.errors([("FixtureAmount*", "count")], {"count": dict(self.INOUT, nullable=False)}), [])
        self.assertEqual(self.errors([("FixtureAmount*", "count")], {"count": dict(self.OUTOPT)}, "int", {"mode": "scalar"}), [])
        errors = self.errors([("FixtureAmount*", "count")], {"count": dict(self.INOUT, dir="both")})
        self.assertTrue(any("has the direction both" in e for e in errors), errors)

    def test_an_in_out_value_is_of_a_value_kind_of_its_own_type(self):
        errors = self.errors([("FixtureAmount*", "count")], {"count": dict(self.INOUT, kind="Player")})
        self.assertTrue(any("needs a `kind` that is a value kind" in e for e in errors), errors)
        errors = self.errors([("int*", "count")], {"count": self.INOUT})
        self.assertTrue(any("the argument count is int*, and the kind FixtureAmount is FixtureAmount*" in e for e in errors), errors)

    def test_a_scalar_in_out_value_is_the_value_in_parentheses_and_an_o_line(self):
        s, _ = self.slot([("int*", "p2")], {"p2": self.SCALAR_INOUT})
        a = s["args"][0]
        self.assertEqual(rs.arg_out(a, 0, "a", {}), ['ArgInOutScalar(s_call, "p2", a0);'])
        self.assertEqual(rs.arg_out(a, 0, "i", {}), ["ImportInOutScalar(line, a0);"])
        self.assertEqual(rs.arg_out(a, 0, "o", {}), ['ArgInOutScalarExit(s_tail, "p2", a0);'])
        wrapper = "\n".join(rs.wrapper("units", {}, "Query", s, {}, True))
        self.assertIn('ImportOutInOutScalar(line, "p2", a0);', wrapper)
        stub = "\n".join(rs.import_stub("units", "Query", s))
        self.assertIn("AddInOutScalar(t, a0);", stub)
        self.assertIn('ApplyInOutScalar(a0, "p2");', stub)

    def test_the_replayer_passes_a_scalar_in_out_value_by_address_or_null_and_compares_it_after(self):
        s, _ = self.slot([("unsigned char*", "p4")], {"p4": self.SCALAR_INOUT}, "int", {"mode": "scalar"})
        runner = "\n".join(rs.runner("units", "Query", s))
        self.assertIn('unsigned char* p0 = ParseInOutScalar("p4", &g_inout_units_Query_0);', runner)
        self.assertIn('SetClosing("p4 ", "result");', runner)
        self.assertIn('CompareInOutScalar("p4", g_inout_units_Query_0_null ? nullptr : &g_inout_units_Query_0);', runner)
        self.assertIn("g_seams.units->Query(p0)", runner)

    def test_a_scalar_in_out_value_is_a_pointer_to_a_scalar_without_a_kind(self):
        for ctype in ("int*", "short*", "unsigned char*", "unsigned short*", "unsigned int*"):
            self.assertEqual(self.errors([(ctype, "p2")], {"p2": self.SCALAR_INOUT}), [], ctype)
        for ctype in ("long*", "char*", "float*", "int"):
            errors = self.errors([(ctype, "p2")], {"p2": self.SCALAR_INOUT})
            self.assertTrue(any("a scalar in/out value is a pointer to one of" in e for e in errors), (ctype, errors))
        errors = self.errors([("int*", "p2")], {"p2": dict(self.SCALAR_INOUT, kind="FixtureAmount")})
        self.assertTrue(any("a scalar in/out value, which takes no `kind`" in e for e in errors), errors)
        errors = self.errors([("FixtureAmount", "p2")], {"p2": {"mode": "value", "kind": "FixtureAmount", "dir": "both"}})
        self.assertTrue(any("only inout and out are allowed on a value" in e for e in errors), errors)

    VALUE_OUT = {"mode": "value", "kind": "FixtureAmount", "dir": "out"}

    def test_a_const_pointer_to_a_value_kind_is_recorded_as_the_value(self):
        s, _ = self.slot([("const Point16*", "amount")], {})
        a = s["args"][0]
        self.assertEqual((a["mode"], a["kind"], a["byPointer"]), ("value", "Point16", True))
        self.assertEqual(rs.arg_out(a, 0, "a", {}), ['ArgValueStruct(s_call, "a", "amount", ROK_POINT16, a0);'])
        self.assertEqual(rs.arg_out(a, 0, "i", {}), ["ImportValueStruct(line, ROK_POINT16, a0);"])
        self.assertIn("AddValueStruct(t, ROK_POINT16, a0);", "\n".join(rs.import_stub("units", "Query", s)))
        runner = "\n".join(rs.runner("units", "Query", s))
        self.assertIn('Point16 p0 = Point16();\n    ParseValueArg("amount", ROK_POINT16, &p0);', runner)
        self.assertIn("g_seams.units->Query(&p0)", runner)
        self.assertEqual(self.errors([("const Point16*", "amount")], {}), [])

    def test_a_pointer_to_a_value_kind_without_const_stays_pending(self):
        s, _ = self.slot([("Point16*", "amount")], {})
        self.assertEqual(s["args"][0]["mode"], "pending")

    def test_a_value_out_is_the_result_line_of_the_call(self):
        s, _ = self.slot([("int", "piece"), ("FixtureAmount*", "out")], {"out": self.VALUE_OUT})
        a = s["args"][1]
        self.assertEqual(rs.arg_out(a, 1, "a", {}), [])
        self.assertEqual(rs.arg_out(a, 1, "i", {}), [])
        self.assertEqual(rs.arg_out(a, 1, "o", {}), ['ArgValueStruct(s_tail, "o", "result", ROK_FIXTUREAMOUNT, a1);'])
        wrapper = "\n".join(rs.wrapper("units", {}, "Query", s, {}, True))
        self.assertIn("ImportResultValue(line, ROK_FIXTUREAMOUNT, a1);", wrapper)
        stub = "\n".join(rs.import_stub("units", "Query", s))
        self.assertIn("*a1 = ParseValueText<FixtureAmount>(ROK_FIXTUREAMOUNT, r);", stub)
        self.assertNotIn("AddValueStruct", stub)
        runner = "\n".join(rs.runner("units", "Query", s))
        self.assertIn('SetClosing("result");', runner)
        self.assertIn("g_seams.units->Query(p0, &g_out_units_Query_1)", runner)
        self.assertIn("CompareValueResult(ROK_FIXTUREAMOUNT, &g_out_units_Query_1);", runner)

    def test_a_value_out_is_a_pointer_to_its_kind_and_the_slot_has_no_other_result(self):
        self.assertEqual(self.errors([("FixtureAmount*", "out")], {"out": self.VALUE_OUT}), [])
        errors = self.errors([("FixtureAmount", "out")], {"out": self.VALUE_OUT})
        self.assertTrue(any("is FixtureAmount, and the kind FixtureAmount is FixtureAmount*" in e for e in errors), errors)
        errors = self.errors([("FixtureAmount*", "out")], {"out": self.VALUE_OUT}, "int", {"mode": "scalar"})
        self.assertTrue(any("is a value out, which is the result of the slot" in e for e in errors), errors)
        errors = self.errors([("const FixtureAmount*", "amount")], {"amount": {"mode": "value", "kind": "FixtureAmount", "byPointer": True, "dir": "out"}})
        self.assertTrue(any("takes no direction" in e for e in errors), errors)

    def test_query_script_takes_its_four_values_as_scalar_in_out(self):
        files, errors, model = self.generated(annotations())
        self.assertEqual(errors, [])
        args = model["subsystems"]["scripts"]["slots"]["QueryScript"]["args"]
        self.assertEqual([a["mode"] for a in args[2:]], ["value"] * 4)
        self.assertIn('ArgInOutScalar(s_call, "arg3", a5);', files[rs.HOOKS_H])

    def test_a_slot_with_an_in_out_value_gets_an_after_function(self):
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["GetWeaponTargetPos"]["args"]["pos"] = {"mode": "struct", "kind": "Vec3", "dir": "inout", "nullable": True}
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        slots = files[rs.SLOTS_H]
        self.assertIn("void After_targeting_GetWeaponTargetPos()", slots)
        self.assertIn('if (strcmp(subsystem, "targeting") == 0 && strcmp(slot, "GetWeaponTargetPos") == 0)\n        After_targeting_GetWeaponTargetPos();', slots)
        self.assertIn('ArgInOut(s_call, "pos", ROK_VEC3, a1);', files[rs.HOOKS_H])

    def test_the_fixture_slots_are_stubs_of_the_native_self_test(self):
        files, errors, _ = self.generated(annotations())
        self.assertEqual(errors, [])
        text = files[rs.SHAPES_SLOTS]
        for want in ('void __stdcall Imp_fixture_FillGoals(int a0, %s a1)' % self.SPANS, 'ApplyValues(a1, "goals", ROK_FIXTURESPAN);',
                     "int __stdcall Imp_fixture_PlaceAt(void* a0)", "AddVec3(t, ((Vec3*)a0));",
                     "int __stdcall Imp_fixture_Query(FixtureAmount* a0, FixtureAmount* a1)", 'ApplyInOut(a1, "second", ROK_FIXTUREAMOUNT);',
                     "int __stdcall Imp_fixture_ReadIds(void* a0)", "AddBytes(t, a0, (len0 * 4));",
                     "int __stdcall Imp_fixture_FillIds(void* a0)", 'ApplyBytes(a0, (len0 * 4), "ids");',
                     "int __stdcall Imp_fixture_Measure(int* a0, short* a1, unsigned char* a2)", 'ApplyInOutScalar(a2, "p4");'):
            self.assertIn(want, text)

    def test_a_fixture_slot_the_runner_can_pass_gets_a_runner_that_calls_a_native_function(self):
        files, errors, _ = self.generated(annotations())
        self.assertEqual(errors, [])
        text = files[rs.SHAPES_SLOTS]
        for want in ("void Run_fixture_Query()", "void After_fixture_Query()", "g_result_fixture_Query = Native_fixture_Query(p0, p1);",
                     "void Run_fixture_Measure()", "void After_fixture_Measure()", "g_result_fixture_Measure = Native_fixture_Measure(p0, p1, p2);"):
            self.assertIn(want, text)
        for slot in ("FillGoals", "PlaceAt", "ReadIds", "FillIds"):
            self.assertNotIn("Run_fixture_%s()" % slot, text)

    def test_the_fixture_recorder_wraps_every_fixture_slot_in_the_recorders_own_scope(self):
        files, errors, _ = self.generated(annotations())
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_HOOKS_INC]
        for want in ("SUB_FIXTURE = SUB_COUNT,", "RSL_FIXTURE_MEASURE = RSL_COUNT + 5", "int (__stdcall* Measure)(int*, short*, unsigned char*);",
                     "int __stdcall RecFixtureMeasure(int* a0, short* a1, unsigned char* a2)", "SlotScope scope(RSL_FIXTURE_MEASURE, SUB_FIXTURE, roots);",
                     'ArgInOutScalar(s_call, "p3", a1);', 'ImportOutInOutScalar(line, "p4", a2);', 'ArgInOutExit(s_tail, "second", ROK_FIXTUREAMOUNT, a1);',
                     "void __stdcall RecFixtureFillGoals(int a0, std::vector<FixtureSpan, std::allocator<FixtureSpan> >* a1)",
                     "FixtureSeam s_rec_fixture = {", "    RecFixtureFillIds,"):
            self.assertIn(want, text)

    def test_a_runner_calls_the_target_it_is_given(self):
        s, _ = self.slot([("int*", "p2")], {"p2": self.SCALAR_INOUT}, "int", {"mode": "scalar"})
        runner = "\n".join(rs.runner("fixture", "Measure", s, "Native_fixture_Measure"))
        self.assertIn("g_result_fixture_Measure = Native_fixture_Measure(p0);", runner)

    def test_a_fixture_slot_is_checked_like_a_slot(self):
        fixtures = json.loads(rs.FIXTURES_JSON.read_text())
        fixtures["fixtures"]["FillGoals"]["args"]["goals"]["dir"] = "in"
        fixtures["fixtures"]["Query"]["args"]["nowhere"] = {"mode": "scalar"}
        _, errors, _ = rs.generate(read_rows(), rs.load_annotations(), None, fixtures)
        self.assertTrue(any("fixtures.FillGoals: the argument goals is a vector, and only a vector out is recorded" in e for e in errors), errors)
        self.assertTrue(any("fixtures.Query: the note for nowhere names no parameter" in e for e in errors), errors)


class ElementForms(unittest.TestCase):
    """Arrays of refs, arrays of embeds, tables behind a ref field, sites in an array element, `vptr` and embedded polymorphic kinds."""

    def generated(self, ann=None):
        return generate(ann)

    def errors(self, ann):
        return self.generated(ann)[1]

    def has(self, ann, text):
        errors = self.errors(ann)
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def row(self, text, start):
        return [l for l in text.split("\n") if l.startswith(start)][0]

    def test_the_committed_fixtures_have_no_errors(self):
        self.assertEqual(self.errors(None), [])

    def test_an_array_of_refs_has_a_count_and_a_stride(self):
        files, _, model = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn("    { 4, sizeof(unsigned) },", text)
        self.assertRegex(self.row(text, '    { "timers", offsetof(FixtureManager, timers)'), r"RK_REFS, ROK_FIXTURETIMERBASE, 0, 0, \{\}, 0, 0, \d+ \},")
        self.assertIn("FixtureManager::timers holds Ref<FixtureTimerBase>", text)
        self.assertEqual([e["count"] for e in model["elems"] if e["kind"] == "refs" and e["owner"] == "FixtureManager"], [4])

    def test_an_array_of_refs_is_checked(self):
        for change, message in (({"count": 0}, "FixtureManager.timers: `count` is a positive integer"),
                                ({"count": "4"}, "FixtureManager.timers: `count` is a positive integer"),
                                ({"target": "Vec3"}, "the target Vec3 is no state kind")):
            ann = annotations()
            next(f for f in ann["objects"]["FixtureManager"]["fields"] if f["name"] == "timers").update(change)
            self.has(ann, message)

    def test_an_array_of_refs_to_a_base_needs_poly(self):
        ann = annotations()
        del next(f for f in ann["objects"]["FixtureManager"]["fields"] if f["name"] == "timers")["poly"]
        self.has(ann, "FixtureManager.timers: points at the base kind FixtureTimerBase and needs \"poly\"")
        ann = annotations()
        next(f for f in ann["objects"]["FixtureManager"]["fields"] if f["name"] == "timers").update({"target": "FixtureGroup", "poly": "FixtureGroup"})
        self.has(ann, "FixtureManager.timers: `poly` names the base kind that the ref points at")

    def test_an_array_of_embeds_is_a_site_with_a_stride(self):
        files, errors, model = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('    { ROK_FIXTURECHANNEL, ROK_FIXTURESCRIPT, offsetof(FixtureScript, channels[0]), "channels[]", sizeof(((FixtureScript*)nullptr)->channels[0]), 4, 0 },', text)
        self.assertIn("FixtureScript::channels holds 4 elements", text)
        self.assertEqual(model["sites"]["FixtureChannel"][0]["count"], 4)

    def test_a_site_in_an_array_element_names_the_member_of_each_element(self):
        files, _, _ = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('    { ROK_FIXTURECB, ROK_FIXTURERIG, offsetof(FixtureRig, slots[0].cb), "slots[].cb", sizeof(((FixtureRig*)nullptr)->slots[0]), 3, 0 },', text)
        self.assertIn("sizeof(((FixtureRig*)nullptr)->slots[0].cb) == sizeof(FixtureCb)", text)

    def test_a_site_in_an_array_needs_an_embeds_field(self):
        ann = annotations()
        ann["objects"]["FixtureCb"]["inside"] = [{"kind": "FixtureRig", "member": "slots[].nowhere"}]
        self.has(ann, "FixtureCb inside: the site FixtureRig.slots[].nowhere is no embeds field of FixtureRig that leads to FixtureCb")
        ann = annotations()
        ann["objects"]["FixtureChannel"]["inside"] = [{"kind": "FixtureScript", "member": "channels"}]
        self.has(ann, "FixtureChannel inside: the site FixtureScript.channels is no embed field of FixtureScript that leads to FixtureChannel")

    def test_an_array_of_embeds_is_checked(self):
        for change, message in (({"count": 0}, "FixtureScript.channels: `count` is a positive integer"),
                                ({"member": "channels"}, "the member of an array of embeds has one `[]`"),
                                ({"poly": "FixtureChannel"}, "an array of embeds names one kind, and has no `poly`")):
            ann = annotations()
            next(f for f in ann["objects"]["FixtureScript"]["fields"] if f["name"] == "channels").update(change)
            self.has(ann, message)

    def test_a_table_behind_a_ref_field_is_a_site_of_its_owner(self):
        files, errors, model = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('    { ROK_FIXTUREGROUP, ROK_FIXTUREOWNER, offsetof(FixtureOwner, groups), "groups[]", sizeof(FixtureGroup), 4, 1 },', text)
        self.assertTrue(self.row(text, '    { "FixtureGroup", sizeof(FixtureGroup), RS_STATE, RT_ORDER,'))
        self.assertEqual([t["kind"] for t in model["tables"] if t["kind"].startswith("Fixture")], ["FixtureCell", "FixtureLane", "FixtureEye", "FixtureTally"])

    def test_a_table_behind_a_ref_field_is_checked(self):
        cases = (({"base": {"object": "Nowhere", "field": "groups"}, "count": 4}, "the base Nowhere is no state kind"),
                 ({"base": {"object": "FixtureOwner", "field": "id"}, "count": 4}, "the base FixtureOwner.id is no ref field that leads to FixtureGroup"),
                 ({"base": {"object": "FixtureOwner", "field": "groups"}, "count": 0}, "the count is a positive integer"),
                 ({"base": {"object": "FixtureOwner", "field": "groups", "x": 1}, "count": 4}, "a table behind a ref field is"))
        for table, message in cases:
            ann = annotations()
            ann["objects"]["FixtureGroup"]["table"] = table
            self.has(ann, message)

    def test_a_table_behind_a_ref_field_is_no_delta_or_inside_kind_and_may_be_all_of(self):
        ann = annotations()
        ann["objects"]["FixtureGroup"]["delta"] = True
        self.has(ann, "FixtureGroup delta: only a kind with a table of Game or SimGlobals can be a delta")
        ann = annotations()
        ann["objects"]["FixtureGroup"]["inside"] = [{"kind": "FixtureOwner", "member": "id"}]
        self.has(ann, "a kind in a table behind a ref field is a state kind with no sites")
        ann = annotations()
        ann["rules"].append({"kind": "field_escape", "target": "Game::p1cd5", "rule": "all-of", "object": "FixtureGroup", "note": "test"})
        errors = rs.generate(read_rows() + [row("WeaponCanReachUnit", "field_escape", "Game::p1cd5"), row("WeaponCanReachUnit", "field_escape", "Game::players")], ann)[1]
        self.assertFalse(any("which is no table kind of the schema" in e for e in errors), errors)

    def test_a_vptr_kind_has_its_global_in_the_vtable_functions(self):
        files, _, _ = self.generated()
        text = files[rs.FIXTURE_VTABLES_CPP]
        self.assertIn("extern void (* const g_fixtureCbVtable[])();", text)
        self.assertIn("case ROK_FIXTURECB:\n        return g_fixtureCbVtable;", text)
        self.assertIn('return "g_fixtureCbVtable";', text)
        self.assertIn("FixtureCb has a vptr that the code sets by hand", files[rs.FIXTURE_SCHEMA_H])
        self.assertNotIn("FixtureCb", files[rs.VTABLES_CPP])

    def test_a_vptr_is_checked(self):
        for change, message in (({"vptr": "not a name"}, "FixtureCb: the vptr is the name of a global"),
                                ({"vptr": "g_fixtureAttachVtable"}, "FixtureCb: the vptr g_fixtureAttachVtable is also the vtable of FixtureAttach"),
                                ({"vtable": "g_other"}, "FixtureCb: a kind with a vptr is a state kind with no table, kinds or vtable")):
            ann = annotations()
            ann["objects"]["FixtureCb"].update(change)
            self.has(ann, message)

    def test_vptr_unset_is_a_reason_on_a_vptr_kind_and_reaches_its_row(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        self.assertRegex(files[rs.SCHEMA_H], r'\{ "WeaponAimCobCb", sizeof\(WeaponAimCobCb\), RS_STATE, RT_ORDER, \d+, 1, 0, 0, 0, 1 \},')
        self.assertRegex(files[rs.FIXTURE_SCHEMA_H], r'\{ "FixtureCb", sizeof\(FixtureCb\), RS_STATE, \w+, \d+, \d+, 0, 0, 0, 0 \},')
        for kind, value in (("FixtureCb", ""), ("FixtureCb", True), ("FixtureCell", "a reason")):
            ann = annotations()
            ann["objects"][kind]["vptr_unset"] = value
            self.has(ann, "%s: `vptr_unset` is the reason a kind with a vptr, or an embedded kind with a vtable, may hold 0 in it" % kind)

    def test_import_objects_is_a_reason_and_reaches_the_subsystem_row(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        self.assertRegex(files[rs.SCHEMA_H], r'\{ "movement", \d+, \d+, \d+, \d+, \d+, RET_MOVEMENT, 1, 1, nullptr \},')
        self.assertRegex(files[rs.SCHEMA_H], r'\{ "orders", \d+, \d+, \d+, \d+, \d+, RET_ORDERS, 1, 1, nullptr \},')
        self.assertRegex(files[rs.SCHEMA_H], r'\{ "weapons", \d+, \d+, \d+, \d+, \d+, RET_WEAPONS, 1, 0, "Unit.health " \},')
        self.assertRegex(files[rs.SCHEMA_H], r'\{ "ai", \d+, \d+, \d+, \d+, \d+, RET_AI, 0, 0, nullptr \},')
        for value in ("", True):
            ann = annotations()
            ann["subsystems"]["weapons"]["import_objects"] = value
            self.has(ann, "weapons: import_objects needs a reason")

    def test_fresh_allocations_is_a_reason_of_a_subsystem_with_import_objects(self):
        for value in ("", True):
            ann = annotations()
            ann["subsystems"]["orders"]["fresh_allocations"] = value
            self.has(ann, "orders: fresh_allocations needs a reason")
        ann = annotations()
        ann["subsystems"]["ai"]["fresh_allocations"] = "a reason"
        self.has(ann, "ai: fresh_allocations names the blocks of the import lines, and the subsystem has no import_objects")

    def test_module_imports_name_calls_a_module_makes_and_no_seam_import_repeats(self):
        for value in ([], "files.ReadAt", ["ReadAt"], [1]):
            ann = annotations()
            ann["subsystems"]["weapons"]["module_imports"] = value
            self.has(ann, "weapons: module_imports lists the imports")
        ann = annotations()
        ann["subsystems"]["weapons"]["module_imports"] = ["los_radar.GetMapCell"]
        self.has(ann, "weapons: module_imports names los_radar.GetMapCell, which it imports through the seam already")
        ann = annotations()
        ann["subsystems"]["weapons"]["module_imports"] = ["fils.ReadAt"]
        self.has(ann, "weapons: module_imports names fils.ReadAt, which is in no group of the interfaces")

    def test_optional_imports_name_calls_only_a_modded_module_makes(self):
        for value in ([], "mission.GetMissionParams", ["GetMissionParams"], [1]):
            ann = annotations()
            ann["subsystems"]["weapons"]["optional_imports"] = value
            self.has(ann, "weapons: optional_imports lists the imports")
        ann = annotations()
        ann["subsystems"]["weapons"]["optional_imports"] = ["los_radar.GetMapCell"]
        self.has(ann, "weapons: optional_imports names los_radar.GetMapCell, which it imports already")
        ann = annotations()
        ann["subsystems"]["weapons"]["optional_imports"] = ["mision.GetMissionParams"]
        self.has(ann, "weapons: optional_imports names mision.GetMissionParams, which is in no group of the interfaces")

    def test_an_embedded_polymorphic_kind_has_a_vtable_and_a_site(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        self.assertIn("static_assert(__is_polymorphic(FixtureAttach)", files[rs.FIXTURE_SCHEMA_H])
        self.assertIn('    { ROK_FIXTUREATTACH, ROK_FIXTUREORDER, offsetof(FixtureOrder, link), "link", 0, 1, 0 },', files[rs.FIXTURE_SCHEMA_H])
        ann = annotations()
        del ann["objects"]["FixtureAttach"]["inside"]
        self.has(ann, "FixtureAttach: has a vtable and is a kind of no base, and is embedded nowhere")

    def test_a_pointer_to_an_embedded_kind_is_an_object_argument_named_by_its_site(self):
        ann = annotations()
        ann["subsystems"]["weapons"]["slots"]["GetWeaponRange"]["args"] = {"unit": {"mode": "object", "kind": "FixtureCb", "line": "callback"}, "weapon": {"mode": "scalar"}}
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecWeaponsGetWeaponRange"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('ArgObject(s_call, "callback", ROK_FIXTURECB, a0);', body)
        self.assertIn("roots.Add(ROK_FIXTURECB, a0);", body)

    def test_an_import_takes_the_same_object_argument(self):
        ann = annotations()
        slot = ann["subsystems"]["scripts"]["slots"]["StartScriptWithArgsByIndex"] = {"args": {"callback": {"mode": "object", "kind": "FixtureCb", "line": "callback"}}}
        ann["subsystems"]["weapons"]["imports"] = ann["subsystems"]["weapons"].get("imports", []) + ["scripts.StartScriptWithArgsByIndex"]
        ann["subsystems"]["weapons"].setdefault("unrecorded_imports", {})["scripts.StartScriptWithArgsByIndex"] = "no recording carries it yet"
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsStartScriptWithArgsByIndex"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("ImportObject(line, ROK_FIXTURECB, a2);", body)
        del slot


class CapacityTables(unittest.TestCase):
    """A table with a live count and room for more: a `capacity`, and `"alloc": "module"` for memory the module frees."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def table(self, ann, **change):
        ann["objects"]["FixtureEye"]["table"].update(change)
        return ann

    def test_the_committed_fixtures_have_no_errors(self):
        self.assertEqual(self.generated()[1], [])

    def test_a_global_table_has_a_capacity_and_the_module_flag(self):
        files, _, model = self.generated()
        eyes = {t["kind"]: t for t in model["tables"]}["FixtureEye"]
        self.assertEqual((eyes["module"], eyes["alloc"], eyes["capacity"]), (True, 0, [{"const": 4}, {"const": 1}]))
        self.assertEqual(eyes["count"], [{"member": "hotRadarCount", "shift": 0}, {"const": 1}])
        text = files[rs.SCHEMA_H]
        self.assertIn("{ 0, 1, offsetof(Game, hotRadar), { { offsetof(Game, hotRadarCount), (unsigned char)sizeof(((Game*)nullptr)->hotRadarCount), 0 }, { 1, 0, 0 } }, 0, "
                      "{ { 4, 0, 0 }, { 1, 0, 0 } }, 1, 1 },", text)
        self.assertIn("{ 0, 1, offsetof(Game, p1b8a), { { 9000, 0, 0 }, { 1, 0, 0 } }, 9000 },", text)

    def test_a_capacity_may_be_a_member(self):
        ann = self.table(annotations(), capacity="hotRadarCount")
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn("0, { { offsetof(Game, hotRadarCount), (unsigned char)sizeof(((Game*)nullptr)->hotRadarCount), 0 }, { 1, 0, 0 } }, 1, 1 },", files[rs.SCHEMA_H])

    def test_a_table_without_a_capacity_has_the_old_row(self):
        ann = self.table(annotations(), alloc=3)
        del ann["objects"]["FixtureEye"]["table"]["capacity"]
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn("{ 0, 1, offsetof(Game, hotRadar), { { offsetof(Game, hotRadarCount), (unsigned char)sizeof(((Game*)nullptr)->hotRadarCount), 0 }, { 1, 0, 0 } }, 3 },", files[rs.SCHEMA_H])

    def test_a_global_table_with_a_capacity_is_checked(self):
        ann = annotations()
        del ann["objects"]["FixtureEye"]["table"]["capacity"]
        self.has(ann, "FixtureEye table: \"alloc\": \"module\" needs a capacity")
        self.has(self.table(annotations(), alloc=4), "a table with a capacity has no integer alloc")
        self.has(self.table(annotations(), alloc="elsewhere"), "FixtureEye table: a table with a capacity has no integer alloc")
        self.has(self.table(annotations(), ref=False), "only a ref table can be allocated by the module")
        self.has(self.table(annotations(), capacity=0), "the capacity is positive")
        self.has(self.table(annotations(), count=9, capacity=4), "the count 9 is more than the capacity 4")
        self.has(self.table(annotations(), capacity="a*b*c"), "the length `a*b*c`")

    def test_the_count_and_the_capacity_are_recorded_block_fields(self):
        ann = annotations()
        del ann["game_fields"]["hotRadarCount"]
        self.has(ann, "FixtureEye table: the count names hotRadarCount, which is no tracked field of Game")
        self.has(self.table(annotations(), capacity="autoFollowTicks"), "FixtureEye table: the capacity names autoFollowTicks, which is no tracked field of Game")

    def test_a_slot_that_reaches_the_table_reads_the_capacity_member(self):
        ann = self.table(annotations(), capacity="hotRadarCount")
        ann["rules"].append({"kind": "field_escape", "target": "Game::hotRadar", "rule": "all-of", "object": "FixtureEye", "note": "test"})
        errors = rs.generate(read_rows() + [row("WeaponCanReachUnit", "field_escape", "Game::hotRadar")], ann)[1]
        self.assertTrue(any("weapons.WeaponCanReachUnit reaches FixtureEye, whose capacity is Game.hotRadarCount" in e for e in errors), errors)
        ann["subsystems"]["weapons"]["slots"].setdefault("WeaponCanReachUnit", {})["reads"] = ["Game.hotRadarCount"]
        errors = rs.generate(read_rows() + [row("WeaponCanReachUnit", "field_escape", "Game::hotRadar")], ann)[1]
        self.assertEqual([e for e in errors if "reaches" in e], [])

    def test_a_table_behind_a_ref_field_has_a_capacity_that_is_a_member_of_the_owner(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        site = model["sites"]["FixtureNode"][0]
        self.assertEqual((site["capped"], site["module"], site["room"]), (True, True, [{"member": "capacity", "shift": 0}, {"const": 1}]))
        self.assertIn('    { ROK_FIXTURENODE, ROK_FIXTUREHEAP, offsetof(FixtureHeap, pool), "pool[]", sizeof(FixtureNode), 0, 1, 1, '
                      '{ { offsetof(FixtureHeap, capacity), (unsigned char)sizeof(((FixtureHeap*)nullptr)->capacity), 0 }, { 1, 0, 0 } }, 1 },', files[rs.SCHEMA_H])

    def test_a_table_behind_a_ref_field_may_have_a_constant_capacity(self):
        ann = annotations()
        ann["objects"]["FixtureNode"]["table"]["capacity"] = 6
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn('"pool[]", sizeof(FixtureNode), 6, 1, 1, { { 6, 0, 0 }, { 1, 0, 0 } }, 1 },', files[rs.SCHEMA_H])

    def test_a_table_behind_a_ref_field_with_a_capacity_is_checked(self):
        def table(**change):
            ann = annotations()
            ann["objects"]["FixtureNode"]["table"].update(change)
            return ann
        self.has(table(count="nowhere"), "the count nowhere is no integer field of FixtureHeap")
        self.has(table(capacity="nowhere"), "the capacity nowhere is no integer field of FixtureHeap")
        self.has(table(capacity="pool"), "the capacity pool is no integer field of FixtureHeap")
        self.has(table(capacity=0), "the capacity is a positive integer or a member of FixtureHeap")
        self.has(table(count=9, capacity=4), "the count 9 is more than the capacity 4")
        self.has(table(alloc="elsewhere"), "the alloc of a table with a capacity is \"module\", or absent")
        ann = annotations()
        del ann["objects"]["FixtureNode"]["table"]["capacity"]
        self.has(ann, "only a table with a capacity has an alloc")
        ann = annotations()
        del ann["objects"]["FixtureNode"]["table"]["count"]
        self.has(ann, "FixtureNode table: the count is an integer or the name of a member of FixtureHeap")

    def test_a_table_behind_a_ref_field_without_alloc_uses_the_replayers_allocator(self):
        ann = annotations()
        del ann["objects"]["FixtureNode"]["table"]["alloc"]
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn('"pool[]", sizeof(FixtureNode), 0, 1, 0, { { offsetof(FixtureHeap, capacity)', files[rs.SCHEMA_H])


class SelfPointers(unittest.TestCase):
    """A field that points into its own object: a member (never a line), or an element of the array a member holds (written as the index)."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, kind, name):
        return next(f for f in ann["objects"][kind]["fields"] if f["name"] == name)

    def test_a_self_pointer_is_a_row_of_the_self_table(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn("static const ReplaySelfSpec kReplaySelfs[] = {\n    { offsetof(Eye, screenPos), 0 },\n    { offsetof(Eye, flagB), 0 },\n    { offsetof(FixtureEye, pos), 0 },\n    { offsetof(FixtureEye, flag), 0 },\n"
                      "    { offsetof(FixtureHeap, pool), sizeof(FixtureNode) },\n};", text)
        row = [l for l in text.split("\n") if l.startswith('    { "screen", offsetof(FixtureEye, screen)')][0]
        self.assertTrue(row.endswith("RK_SELF, 0, 0, 0, {}, 0, 0, 3 },"), row)
        self.assertEqual([(x["name"], x["member"], x["index"]) for x in model["selfs"]],
                         [("screen", "screenPos", False), ("flagPtr", "flagB", False), ("screen", "pos", False), ("flagPtr", "flag", False), ("top", "pool", True)])

    def test_an_index_has_its_own_kind_and_a_target(self):
        files, _, _ = self.generated()
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "top", offsetof(FixtureHeap, top)')][0]
        self.assertTrue(row.endswith("RK_SELFINDEX, ROK_FIXTURENODE, 0, 0, {}, 0, 0, 5 },"), row)

    def test_the_header_checks_that_a_self_pointer_is_a_ref_to_a_member_that_exists(self):
        text = self.generated()[0][rs.SCHEMA_H]
        self.assertIn('static_assert(sizeof(((FixtureEye*)nullptr)->screen) == sizeof(unsigned), "FixtureEye::screen is a Ref");', text)
        self.assertIn('static_assert(sizeof(((FixtureEye*)nullptr)->pos) >= 1,', text)

    def test_the_real_schema_has_the_two_self_pointers_of_an_eye(self):
        files, _, _ = generate(fixtures=False)
        self.assertIn("static const ReplaySelfSpec kReplaySelfs[] = {\n    { offsetof(Eye, screenPos), 0 },\n    { offsetof(Eye, flagB), 0 },\n};", files[rs.SCHEMA_H])

    def test_a_self_pointer_is_never_walked(self):
        self.assertNotIn("self", rs.WALKABLE)
        self.assertNotIn("selfindex", rs.WALKABLE)

    def test_a_self_field_is_checked(self):
        ann = annotations()
        self.field(ann, "FixtureEye", "screen")["target"] = "FixtureNode"
        self.has(ann, "FixtureEye.screen: a self pointer to a member has no `target`")
        ann = annotations()
        self.field(ann, "FixtureEye", "screen")["extra"] = 1
        self.has(ann, "FixtureEye.screen: a self field is")
        ann = annotations()
        del self.field(ann, "FixtureEye", "screen")["member"]
        self.has(ann, "FixtureEye.screen: the `member` of a self field is the name of a member of FixtureEye")
        ann = annotations()
        self.field(ann, "FixtureEye", "screen")["member"] = "pos x"
        self.has(ann, "FixtureEye.screen: the `member` of a self field is the name of a member of FixtureEye")
        ann = annotations()
        self.field(ann, "FixtureEye", "screen")["index"] = "yes"
        self.has(ann, "FixtureEye.screen: `index` is true or false")

    def test_an_index_names_the_ref_field_that_holds_the_array(self):
        ann = annotations()
        del self.field(ann, "FixtureHeap", "top")["target"]
        self.has(ann, "FixtureHeap.top: the target of a self index is the state kind of the array's elements")
        ann = annotations()
        self.field(ann, "FixtureHeap", "top")["member"] = "used"
        self.has(ann, "FixtureHeap.top: the member used is no ref field of FixtureHeap that comes earlier and leads to FixtureNode")
        ann = annotations()
        self.field(ann, "FixtureHeap", "top")["member"] = "nowhere"
        self.has(ann, "FixtureHeap.top: the member nowhere is no ref field")
        ann = annotations()
        fields = ann["objects"]["FixtureHeap"]["fields"]
        fields.append(fields.pop(next(i for i, f in enumerate(fields) if f["name"] == "pool")))
        self.has(ann, "FixtureHeap.top: the member pool is no ref field of FixtureHeap that comes earlier")
        ann = annotations()
        self.field(ann, "FixtureHeap", "pool")["target"] = "FixtureEye"
        self.has(ann, "FixtureHeap.top: the member pool is no ref field of FixtureHeap that comes earlier and leads to FixtureNode")

    def test_only_a_state_kind_has_a_self_pointer(self):
        ann = annotations()
        ann["objects"]["Vec3"]["fields"].append({"name": "x", "kind": "self", "member": "y"})
        self.has(ann, "only the fields of a state kind are self pointers")

    def test_a_self_pointer_may_have_aliases(self):
        ann = annotations()
        self.field(ann, "FixtureEye", "screen")["aliases"] = ["FixtureEye::screenAlias"]
        self.assertEqual(self.generated(ann)[1], [])

    def test_a_row_on_a_self_pointer_is_an_object_field(self):
        model, errors = build([row("UpdateUnitWeapons", "field_read", "FixtureEye::screen")])
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        s = model["subsystems"]["weapons"]["slots"]["UpdateUnitWeapons"]
        self.assertIn("FixtureEye.screen", [names[i] for i in s["objectReads"]])


class RefCTypes(unittest.TestCase):
    """A ref whose C type differs from its target kind: `Ref<char>` to a state kind."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def owner(self, ann):
        return next(f for f in ann["objects"]["FixtureEye"]["fields"] if f["name"] == "owner")

    def test_the_header_checks_the_declared_type(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        self.assertIn('static_assert(__is_same(decltype(((FixtureEye*)nullptr)->owner), Ref<char>), "FixtureEye::owner is a Ref<char>");', files[rs.SCHEMA_H])

    def test_a_ref_without_a_ctype_is_not_checked_for_its_type(self):
        ann = annotations()
        del self.owner(ann)["ctype"]
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertNotIn("FixtureEye::owner is a Ref", files[rs.SCHEMA_H])

    def test_the_target_is_the_kind_whatever_the_ctype(self):
        files, _, model = self.generated()
        row = [l for l in files[rs.SCHEMA_H].split("\n") if l.startswith('    { "owner", offsetof(FixtureEye, owner)')][0]
        self.assertIn("RK_REF, ROK_FIXTUREVIEW,", row)

    def test_an_array_of_refs_checks_its_ctype_too(self):
        ann = annotations()
        next(f for f in ann["objects"]["FixtureManager"]["fields"] if f["name"] == "timers")["ctype"] = "FixtureTimerBase"
        files, errors, _ = self.generated(ann)
        self.assertEqual(errors, [])
        self.assertIn("FixtureManager::timers holds Ref<FixtureTimerBase>", files[rs.SCHEMA_H])

    def test_the_ctype_is_checked(self):
        ann = annotations()
        self.owner(ann)["ctype"] = "Ref<char>"
        self.has(ann, "FixtureEye.owner: the `ctype` is the C type that the Ref holds")
        ann = annotations()
        self.owner(ann)["kind"] = "ptr"
        self.has(ann, "FixtureEye.owner: only a ref or an array of refs has a `ctype`")


class CStrings(unittest.TestCase):
    """A pointer to a NUL-terminated string is a field kind, and the element kind of an array and a vector."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, name):
        return next(f for f in ann["objects"]["FixtureNamed"]["fields"] if f["name"] == name)

    def row(self, text, name):
        return [l for l in text.split("\n") if l.startswith('    { "%s", offsetof(FixtureNamed, %s)' % (name, name))][0]

    def test_a_char_pointer_and_a_ref_to_char_are_kinds_of_their_own(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn("RK_CSTRING, 0,", self.row(text, "name"))
        self.assertIn("RK_CSTRINGREF, 0,", self.row(text, "ident"))

    def test_the_header_checks_the_declared_types(self):
        text = self.generated()[0][rs.FIXTURE_SCHEMA_H]
        self.assertIn('__is_same(__remove_cv(__remove_pointer(decltype(((FixtureNamed*)nullptr)->name))), char), "FixtureNamed::name is a char pointer");', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNamed*)nullptr)->ident), Ref<char>), "FixtureNamed::ident is a Ref<char>");', text)

    def test_an_array_of_strings_is_one_field_with_its_storage_in_the_spec(self):
        files, _, model = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        for name, spec in (("words", "{ 4, 0, 0, "), ("refWords", "{ 4, 1, 0, "), ("fixed", "{ 4, 0, sizeof(((FixtureNamed*)nullptr)->fixed), ")):
            self.assertIn("RK_CSTRINGS,", self.row(text, name))
            self.assertTrue(any(l.startswith("    " + spec) and "FixtureNamed, count" in l for l in text.split("\n")), (name, spec))
        self.assertIn("{ 1, 0, 0 } }, 1, 1 },", text)
        self.assertIn("{ 1, 0, 0 } }, 0, 2 },", text)
        self.assertIn("{ 1, 0, 0 } }, 0, 1 },", text)
        self.assertEqual([(a["raw"], a["strings"], a["ref"]) for a in model["arrays"] if a["owner"] == "FixtureNamed" and a["strings"]], [(True, 1, False), (False, 2, True), (False, 1, False)])

    def test_the_header_checks_the_storage_and_the_element_type_of_an_array(self):
        text = self.generated()[0][rs.FIXTURE_SCHEMA_H]
        self.assertIn('static_assert(__is_same(decltype(&((FixtureNamed*)nullptr)->words[0]), char**), "FixtureNamed::words holds char*");', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNamed*)nullptr)->refWords), Ref<Ref<char>>), "FixtureNamed::refWords is a Ref<Ref<char>>");', text)
        self.assertIn('static_assert(sizeof(((FixtureNamed*)nullptr)->fixed) % 4 == 0, "FixtureNamed::fixed holds whole elements");', text)

    def test_a_vector_of_strings_has_a_mode_for_each_pointer_type(self):
        files, _, _ = self.generated()
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn("    { RV_CSTRING, 0, sizeof(char*) },\n    { RV_CSTRINGREF, 0, sizeof(Ref<char>) },", text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNamed*)nullptr)->list)::value_type, char*), "FixtureNamed::list holds char*");', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureNamed*)nullptr)->idents)::value_type, Ref<char>), "FixtureNamed::idents holds Ref<char>");', text)

    def test_the_real_schema_has_it_only_for_the_mission_names_the_order_table_and_damage_tables(self):
        real = json.loads(rs.JSON_OUT.read_text())["annotations"]["objects"]
        users = {k for k, v in real.items() if any(f["kind"] == "cstring" for f in v["fields"])}
        self.assertEqual(users, {"MissionUnit", "MissionUnitInfo", "MissionFeatureInfo", "OrderEntry", "DamageTableEntry"})

    def test_a_walk_never_follows_a_string(self):
        for kind in ("cstring", "cstringref", "cstrings"):
            self.assertNotIn(kind, rs.WALKABLE)

    def test_a_string_array_is_checked(self):
        ann = annotations()
        self.field(ann, "words")["raw"] = "yes"
        self.has(ann, "FixtureNamed.words: `raw` is true on an array of strings that has no `ref`")
        ann = annotations()
        self.field(ann, "refWords")["raw"] = True
        self.has(ann, "FixtureNamed.refWords: `raw` is true on an array of strings that has no `ref`")
        ann = annotations()
        del self.field(ann, "fixed")["length"]
        self.has(ann, "FixtureNamed.fixed: an array needs a `length`")
        ann = annotations()
        ann["game_fields"]["visibilityMask"]["elem"] = "cstring"
        self.has(ann, "Game.visibilityMask: only the field of an object is an array of strings")

    def test_raw_is_for_strings(self):
        ann = annotations()
        ann["objects"]["Player"]["fields"].append({"name": "explored", "kind": "array", "elem": "u8", "raw": True, "length": "exploredSize"})
        self.has(ann, "Player.explored: `raw` is true on an array of strings")

    def test_a_string_vector_element_is_checked(self):
        ann = annotations()
        self.field(ann, "list")["elem"] = {"mode": "cstring", "kind": "Unit"}
        self.has(ann, "FixtureNamed.list: a string element is")
        ann = annotations()
        self.field(ann, "idents")["elem"]["ref"] = "yes"
        self.has(ann, "FixtureNamed.idents: a string element is")


class Blobs(unittest.TestCase):
    """A ptr with a blob records the bytes it leads to, as the array of a companion field named `<field>[]`."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, name):
        return next(f for f in ann["objects"]["FixtureProgram"]["fields"] if f["name"] == name)

    def test_a_blob_is_a_companion_field_right_after_its_pointer(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        names = [f["name"] for f in model["object_fields"] if f["object"] == "FixtureProgram"]
        self.assertEqual(names, ["count", "entries", "entries[]", "bits", "bits[]", "plain"])
        text = files[rs.FIXTURE_SCHEMA_H]
        row = [l for l in text.split("\n") if l.startswith('    { "entries[]", offsetof(FixtureProgram, entries)')][0]
        self.assertIn("RK_BLOB, ROK_ALLOC,", row)
        self.assertRegex(row, r", \d+ \},$")

    def test_the_bytes_are_a_raw_array_with_the_length_expression(self):
        text = self.generated()[0][rs.FIXTURE_SCHEMA_H]
        self.assertIn("(unsigned char)sizeof(((FixtureProgram*)nullptr)->count), 0 }, { 4, 0, 0 } }, 1, 0 },", text)
        self.assertIn("(unsigned char)sizeof(((FixtureProgram*)nullptr)->count), 3, 7u }, { 1, 0, 0 } }, 1, 0 },", text)

    def test_a_ptr_without_a_blob_has_no_companion(self):
        _, _, model = self.generated()
        self.assertNotIn("plain[]", [f["name"] for f in model["object_fields"]])

    def test_a_row_that_names_the_pointer_brings_the_bytes_into_the_set(self):
        model, _ = build([row("UpdateUnitWeapons", "field_read", "FixtureProgram::entries")])
        names = ["%s.%s" % (f["object"], f["name"]) for f in model["object_fields"]]
        s = model["subsystems"]["weapons"]["slots"]["UpdateUnitWeapons"]
        self.assertEqual([names[i] for i in s["objectReads"]], ["FixtureProgram.entries", "FixtureProgram.entries[]"])

    def test_the_real_schema_has_only_the_pixels_of_a_gaf_frame(self):
        files, _, _ = generate(fixtures=False)
        blobs = [line for line in files[rs.SCHEMA_H].split("\n") if "RK_BLOB," in line]
        self.assertEqual(len(blobs), 1)
        self.assertIn('"pixelsOrLayers[]", offsetof(GafFrame, pixelsOrLayers)', blobs[0])

    def test_a_blob_is_checked(self):
        ann = annotations()
        self.field(ann, "count")["blob"] = {"length": "count"}
        self.has(ann, "FixtureProgram.count: only a ptr has a `blob`")
        ann = annotations()
        self.field(ann, "entries")["blob"] = {"size": 4}
        self.has(ann, "FixtureProgram.entries: a blob is {\"length\": EXPRESSION}")
        ann = annotations()
        self.field(ann, "entries")["blob"] = {"length": "count*count*2"}
        self.has(ann, "FixtureProgram.entries: the length `count*count*2` is not one or two factors")
        ann = annotations()
        self.field(ann, "entries")["target"] = "Unit"
        self.has(ann, "FixtureProgram.entries: the target Unit of a blob has a table")


class LoadForms(unittest.TestCase):
    """Load-time data a recording carries as the inputs of its load: the `loads` annotation, the pointer modes and the field kind that name a load."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, name):
        return next(f for f in ann["objects"]["FixtureLane"]["fields"] if f["name"] == name)

    def test_the_real_loads_have_holders_and_ids(self):
        files, errors, model = generate(fixtures=False)
        self.assertEqual(errors, [])
        self.assertEqual([(l["name"], [h["kind"] for h in l["holders"]]) for l in model["loads"]], [("cob", ["UnitDef"]), ("model", ["UnitDef"])])
        text = files[rs.SCHEMA_H]
        self.assertIn("{ RL_COB, ROK_UNITDEF, RLH_MEMBER, offsetof(UnitDef, data) },", text)
        self.assertRegex(text, r"\{ RL_MODEL, ROK_UNITDEF, RLH_GAME, \d+ \},")
        self.assertIn('{ "cob", 0, 1 },\n    { "model", 1, 1 },', text)
        self.assertIn('static_assert(__is_pointer(decltype(((UnitDef*)nullptr)->data)), "UnitDef::data holds the pointer of a cob load");', text)
        self.assertIn("enum ReplayLoadId {\n    RL_COB,\n    RL_MODEL,\n    RL_COUNT\n};", files[rs.SERVICES_H])

    def test_a_load_kind_of_the_tests_comes_after_the_real_ones(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        self.assertEqual([l["name"] for l in model["loads"]], ["cob", "model", "fixture_script", "fixture_shape"])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn("    RL_FIXTURE_SCRIPT = 2,\n    RL_FIXTURE_SHAPE = 3,", text)
        self.assertIn("{ RL_FIXTURE_SCRIPT, ROK_FIXTURELANE, RLH_MEMBER, offsetof(FixtureLane, script) },", text)
        self.assertIn("RL_FIXTURE_SHAPE, ROK_FIXTURELANE, RLH_GAME,", text)

    def test_a_load_field_is_a_pointer_that_names_its_load(self):
        files, _, _ = self.generated()
        row = [l for l in files[rs.FIXTURE_SCHEMA_H].split("\n") if l.startswith('    { "script", offsetof(FixtureLane, script)')][0]
        self.assertIn("sizeof(void*), ROK_FIXTURELANE, RK_LOAD, RL_FIXTURE_SCRIPT,", row)
        self.assertIn('static_assert(__is_pointer(decltype(((FixtureLane*)nullptr)->script)), "FixtureLane::script is a raw pointer");', files[rs.FIXTURE_SCHEMA_H])

    def test_a_load_argument_and_result_are_recorded_and_replayed_by_their_name(self):
        files, _, _ = self.generated()
        hooks = files[rs.FIXTURE_HOOKS_INC]
        self.assertIn('ArgLoad(s_call, "script", RL_FIXTURE_SCRIPT, a0);', hooks)
        self.assertIn("ImportLoad(line, RL_FIXTURE_SHAPE, a1);", hooks)
        self.assertIn("ArgLoadResult(s_tail, RL_FIXTURE_SCRIPT, result);", hooks)
        self.assertIn("ImportResultLoad(line, RL_FIXTURE_SCRIPT, result);", hooks)
        shapes = files[rs.SHAPES_SLOTS]
        self.assertIn("ReplayAddLoadName(t, g_objects, RL_FIXTURE_SCRIPT, a0, false);", shapes)
        self.assertIn("return (void*)ParseLoadResult(RL_FIXTURE_SCRIPT, r);", shapes)
        self.assertIn('void* p0 = (void*)ArgLoad("script", RL_FIXTURE_SCRIPT);', shapes)
        self.assertIn("CompareLoadResult(RL_FIXTURE_SCRIPT, g_result_fixture_Lookup);", shapes)

    def test_the_types_of_a_load_kind_need_no_rule(self):
        model, errors = build([row("UpdateUnitWeapons", "field_read", "ScriptTable::count"), row("UpdateUnitWeapons", "field_read", "Object3do::sibling")])
        self.assertEqual([e for e in errors if "ScriptTable" in e or "Object3do" in e], [])
        ann = annotations()
        ann["loads"] = {}
        model, errors = build([row("UpdateUnitWeapons", "field_read", "ScriptTable::count"), row("UpdateUnitWeapons", "field_read", "Object3do::sibling")], ann)
        self.assertTrue(any("field_read ScriptTable::count" in e for e in errors), errors)
        self.assertTrue(any("Object3do::sibling" in e for e in errors), errors)

    def test_a_load_kind_is_checked(self):
        ann = annotations()
        ann["loads"]["cob"]["loader"] = ["LoadCobScript", "NoSuchLoader"]
        self.has(ann, "load cob: the loader NoSuchLoader is no function")
        ann = annotations()
        ann["loads"]["cob"]["holders"] = []
        self.has(ann, "load cob: `holders` lists at least one holder")
        ann = annotations()
        ann["loads"]["cob"]["holders"] = [{"kind": "Handle", "member": "data"}]
        self.has(ann, "load cob: the holder kind Handle is no state kind with a table")
        ann = annotations()
        ann["loads"]["cob"]["holders"] = [{"kind": "FixtureView", "member": "data"}]
        self.has(ann, "load cob: the holder kind FixtureView is no state kind with a table")
        ann = annotations()
        ann["loads"]["model"]["holders"] = [{"kind": "UnitDef", "game": "unitDefCount"}]
        errors = self.generated(ann)[1]
        self.assertEqual(errors, [])
        ann["loads"]["model"]["holders"] = [{"kind": "UnitDef", "game": "noSuchMember"}]
        self.has(ann, "load model: the holder's `game` noSuchMember is no Ref member of Game")
        ann = annotations()
        ann["loads"]["cob"]["holders"] = [{"kind": "UnitDef", "member": "data", "game": "types"}]
        self.has(ann, "load cob: a holder is {\"kind\", \"member\"} or {\"kind\", \"game\"}")
        ann = annotations()
        ann["loads"]["cob"]["unit"] = 1
        self.has(ann, "load cob: a load kind is {\"type\", \"loader\", \"holders\"}")
        ann = annotations()
        ann["loads"]["Cob"] = ann["loads"].pop("cob")
        self.has(ann, "load Cob: the name of a load kind is lower case")

    def test_a_load_field_is_checked(self):
        ann = annotations()
        self.field(ann, "script")["load"] = "nowhere"
        self.has(ann, "FixtureLane.script: the `load` nowhere is no entry of `loads`")
        ann = annotations()
        self.field(ann, "script")["target"] = "Unit"
        self.has(ann, "FixtureLane.script: a load field is {\"name\", \"kind\", \"load\"}")
        ann = annotations()
        self.field(ann, "level")["load"] = "cob"
        self.has(ann, "FixtureLane.level: only a field of kind load has a `load`")

    def test_a_load_argument_is_checked(self):
        def has(change, text):
            fixtures = json.loads(rs.FIXTURES_JSON.read_text())
            change(fixtures["fixtures"])
            errors = rs.generate(read_rows(), annotations(), fixtures=fixtures)[1]
            self.assertTrue(any(text in e for e in errors), (text, errors))

        has(lambda f: f["Attach"]["args"]["script"].update(load="nowhere"), "names the load nowhere, which is no entry of `loads`")
        has(lambda f: f["Attach"]["params"][0].update(type="int"), "is int, and a load is a pointer")
        has(lambda f: f["Lookup"]["result"].update(load="nowhere"), "the result names the load nowhere")
        has(lambda f: f["Lookup"]["args"].update(lane={"mode": "scalar", "load": "cob"}), "has the mode scalar and a `load` key, which only the mode load takes")


class CountedForms(unittest.TestCase):
    """An array of embedded structs counted by a member of its owner, and an array whose length follows a load field to the loaded file."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, kind, name):
        return next(f for f in ann["objects"][kind]["fields"] if f["name"] == name)

    def test_the_real_schema_counts_the_pieces_of_a_model_state(self):
        files, errors, model = generate(fixtures=False)
        self.assertEqual(errors, [])
        text = files[rs.SCHEMA_H]
        self.assertIn("REPLAY_MAX_SIZE(sizeof(ModelState), offsetof(ModelState, pieces[0]) + 128 * sizeof(((ModelState*)nullptr)->pieces[0]))", text)
        self.assertIn("{ 128, sizeof(((ModelState*)nullptr)->pieces[0]), 1, { { offsetof(ModelState, count),", text)
        self.assertIn('"pieces[]", sizeof(((ModelState*)nullptr)->pieces[0]), 128, 0 },', text)
        self.assertIn("offsetof(ScriptTable, pieceCount), (unsigned char)sizeof(((ScriptTable*)nullptr)->pieceCount), 0, 0u, 1, offsetof(UnitScript, table) }, { 76, 0, 0 }", text)
        self.assertIn("offsetof(Object3do, vertexCount), (unsigned char)sizeof(((Object3do*)nullptr)->vertexCount), 0, 0u, 1, offsetof(ModelPiece, object) }, { 12, 0, 0 }", text)

    def test_a_counted_array_is_sized_for_its_capacity(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('{ "FixtureTrack", REPLAY_MAX_SIZE(sizeof(FixtureTrack), offsetof(FixtureTrack, laps[0]) + 5 * sizeof(((FixtureTrack*)nullptr)->laps[0])),', text)
        self.assertIn('    { ROK_FIXTURELAP, ROK_FIXTURETRACK, offsetof(FixtureTrack, laps[0]), "laps[]", sizeof(((FixtureTrack*)nullptr)->laps[0]), 5, 0 },', text)
        self.assertIn("FixtureTrack::laps[]: count is a byte, a short or an int", text)
        self.assertIn("FixtureTrack::laps holds one element of its kind and room for the rest after it", text)

    def test_a_counted_array_is_checked(self):
        ann = annotations()
        del self.field(ann, "FixtureTrack", "laps")["capacity"]
        self.has(ann, "FixtureTrack.laps: an array of embeds with a counted length has a `capacity`")
        ann = annotations()
        self.field(ann, "FixtureTrack", "laps")["capacity"] = 0
        self.has(ann, "FixtureTrack.laps: an array of embeds with a counted length has a `capacity`")
        ann = annotations()
        self.field(ann, "FixtureScript", "channels")["capacity"] = 8
        self.has(ann, "FixtureScript.channels: only an array of embeds whose `count` is a length expression has a `capacity`")
        ann = annotations()
        self.field(ann, "FixtureTrack", "laps")["count"] = "count*count*count"
        self.has(ann, "FixtureTrack.laps: the length `count*count*count` is not one or two factors joined by *")

    def test_a_length_that_follows_a_pointer_names_a_load_field(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn("offsetof(FixtureFile, lapCount), (unsigned char)sizeof(((FixtureFile*)nullptr)->lapCount), 0, 0u, 1, offsetof(FixtureTrack, table) }, { 2, 0, 0 }", text)
        self.assertIn("FixtureTrack::marks: table is a pointer", text)
        ann = annotations()
        self.field(ann, "FixtureTrack", "marks")["length"] = "count->lapCount*2"
        self.has(ann, "FixtureTrack.marks: the length follows `count`, which is no field of kind load of the kind")
        ann = annotations()
        self.field(ann, "FixtureTrack", "marks")["length"] = "nowhere->lapCount*2"
        self.has(ann, "FixtureTrack.marks: the length follows `nowhere`, which is no field of kind load of the kind")

    def test_only_the_length_of_an_array_of_an_object_follows_a_pointer(self):
        ann = annotations()
        self.field(ann, "FixtureTrack", "laps")["count"] = "table->lapCount"
        self.has(ann, "the factor `table->lapCount` follows a pointer, which only the length of an array of an object may do")


class NestedVectors(unittest.TestCase):
    """A value kind may have vector fields, so a vector holds vectors to any depth; a kind that derives from BlockVector is its own vector."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def field(self, ann, kind, name):
        return next(f for f in ann["objects"][kind]["fields"] if f["name"] == name)

    def test_a_value_kind_has_vector_rows_like_a_state_kind(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('{ "leaves", offsetof(FixtureMid, leaves), sizeof(((FixtureMid*)nullptr)->leaves), ROK_FIXTUREMID, RK_VECTOR,', text)
        self.assertIn('{ "steps", offsetof(FixtureLeaf, steps),', text)
        self.assertIn('static_assert(__is_same(decltype(((FixtureMid*)nullptr)->leaves)::value_type, FixtureLeaf), "FixtureMid::leaves holds FixtureLeaf");', text)

    def test_the_kind_that_is_a_vector_has_its_field_at_offset_zero(self):
        text = self.generated()[0][rs.FIXTURE_SCHEMA_H]
        self.assertIn('{ "cells", 0, sizeof(FixtureRow), ROK_FIXTUREROW, RK_VECTOR,', text)
        self.assertIn('static_assert(sizeof(FixtureRow) == 16, "FixtureRow::cells is a block vector");', text)
        self.assertIn('static_assert(__is_same(FixtureRow::value_type, short), "FixtureRow::cells holds short");', text)

    def test_the_real_schema_has_vectors_in_the_value_kinds_of_the_los_tables_only(self):
        _, _, model = generate(fixtures=False)
        scopes = {o["name"]: o["scope"] for o in model["objects"]}
        self.assertEqual([(f["object"], f["name"]) for f in model["object_fields"] if f["kind"] == "vector" and scopes[f["object"]] == "value"],
                         [("LosLine", "steps"), ("LosTable", "lines")])

    def test_an_object_vector_in_a_value_kind_is_refused(self):
        ann = annotations()
        self.assertEqual(ann["objects"]["FixtureMid"]["scope"], "value")
        self.field(ann, "FixtureMid", "leaves")["elem"] = {"mode": "object", "kind": "FixtureProgram"}
        self.has(ann, "FixtureMid.leaves: a vector of objects in a value kind is not followed by the walker")

    def test_base_is_checked(self):
        ann = annotations()
        self.field(ann, "FixtureRow", "cells")["member"] = "cells"
        self.has(ann, "FixtureRow.cells: a vector that is the base class of its kind has no `member`")
        ann = annotations()
        self.field(ann, "FixtureRow", "cells")["base"] = "yes"
        self.has(ann, "FixtureRow.cells: `base` is true")


class SimVectors(unittest.TestCase):
    """A BlockVector member of SimGlobals is a field of kind vector, written as an object's vector field is."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), (text, errors))

    def test_the_field_row_names_the_vector_spec(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        text = files[rs.FIXTURE_SCHEMA_H]
        self.assertIn('{ "SimGlobals.g_missionOrderTableVec", offsetof(SimGlobals, g_missionOrderTableVec), 16, RB_SIM, RK_VECTOR, 1 },', text)
        self.assertIn('{ "SimGlobals.g_losTables", offsetof(SimGlobals, g_losTables), 16, RB_SIM, RK_VECTOR, 2 },', text)
        self.assertEqual([(v["mode"], v["kind"], v["ctype"]) for v in model["vectors"][:2]], [("value", "OrderEntry", "OrderTableEntry"), ("value", "LosTable", "LosTable")])

    def test_the_header_checks_the_member_type(self):
        text = self.generated()[0][rs.FIXTURE_SCHEMA_H]
        self.assertIn('static_assert(sizeof(decltype(((SimGlobals*)nullptr)->g_losTables)) == 16, "SimGlobals.g_losTables is a block vector");', text)
        self.assertIn('static_assert(__is_same(decltype(((SimGlobals*)nullptr)->g_losTables)::value_type, LosTable), "SimGlobals.g_losTables holds LosTable");', text)
        self.assertIn('static_assert(__is_same(decltype(((SimGlobals*)nullptr)->g_missionOrderTableVec)::value_type, OrderTableEntry)', text)

    def test_the_real_schema_has_the_order_and_los_tables_as_its_vectors_in_the_block(self):
        files, _, model = generate(fixtures=False)
        self.assertEqual(sorted(f["name"] for f in model["fields"] if f["kind"] == "vector"), ["SimGlobals.g_losTables", "SimGlobals.g_missionOrderTableVec"])

    def test_a_test_only_global_is_in_no_slot_set(self):
        real, _ = rs.build(rs.load_annotations(), read_rows(), rs.read_assignment())
        both, _ = rs.build(rs.load_annotations(fixtures=True), read_rows(), rs.read_assignment())
        for sub, spec in both["subsystems"].items():
            for slot, s in spec["slots"].items():
                self.assertEqual(s["reads"], real["subsystems"][sub]["slots"][slot]["reads"], (sub, slot))
                self.assertEqual(s["writes"], real["subsystems"][sub]["slots"][slot]["writes"], (sub, slot))

    def test_a_vector_field_of_the_block_is_checked(self):
        ann = annotations()
        ann["sim_fields"]["g_losTables"]["extra"] = 1
        self.has(ann, "SimGlobals.g_losTables: a vector field of the block is")
        ann = annotations()
        del ann["sim_fields"]["g_losTables"]["elem"]
        self.has(ann, "SimGlobals.g_losTables: a vector needs an `elem`")
        ann = annotations()
        ann["sim_fields"]["g_losTables"]["elem"]["kind"] = "Unit"
        self.has(ann, "SimGlobals.g_losTables: a value element needs a `kind` that is a value kind")

    def test_a_game_member_is_not_a_vector(self):
        ann = annotations()
        ann["game_fields"]["tidal"] = {"kind": "vector", "elem": {"mode": "scalar", "type": "int"}}
        self.has(ann, "Game.tidal: a vector is a member of SimGlobals, not of Game")


class EventForms(unittest.TestCase):
    def test_every_kind_of_a_header_is_in_the_table_and_each_table_kind_is_in_the_header(self):
        ann = rs.with_events(annotations())
        for sub, spec in rs.EVENTS.items():
            rs.check_event_kinds(sub, spec["kinds"])
            self.assertEqual(set(ann["events"][sub]["kinds"]), {str(k) for k in spec["kinds"]})

    def test_the_table_of_kinds_is_the_trace_schemas(self):
        for sub in rs.EVENT_SUBSYSTEMS:
            module = rs.traceschema.module_of_header(sub + ".h")
            kinds = rs.traceschema.event_kinds(module)
            self.assertEqual(rs.EVENTS[sub]["header"], module.header)
            self.assertEqual(set(rs.EVENTS[sub]["kinds"]), set(kinds))
            for value, (_, struct, _, _) in kinds.items():
                self.assertEqual(rs.EVENTS[sub]["kinds"][value] or module.header, struct, (sub, value))

    def test_both_schemas_record_the_same_payload_fields_as_unit_refs(self):
        for module in rs.traceschema.EVENT_MODULES:
            sub = module.header_file[:-len(".h")]
            structs = rs.interface_structs(sub)
            for value, (_, struct, _, fields) in rs.traceschema.event_kinds(module).items():
                trace = {name for name, _, kind, _, _ in fields if kind == "ref"}
                replay = {f["name"] for f in rs.flatten_event_fields(structs, struct, handles=module.handles) if f["kind"] == "ref"}
                self.assertEqual(replay, trace, (sub, value))

    def test_every_weapons_field_that_holds_a_unit_is_a_ref(self):
        structs = rs.interface_structs("weapons")
        refs = lambda name: {f["name"]: f.get("target") for f in rs.flatten_event_fields(structs, name) if f["kind"] == "ref"}
        self.assertEqual(refs("WeaponsDamage"), {"unit": "Unit", "source": "Unit"})
        self.assertEqual(refs("WeaponsAttacked"), {"unit": "Unit", "attacker": "Unit"})
        self.assertEqual(refs("WeaponsDamageRecord"), {"unit": "Unit", "attacker": "Unit"})

    def test_a_handle_member_may_lead_to_a_poly_kind_by_its_refs(self):
        structs = rs.interface_structs("movement")
        refs = {"MovementTarget.target": {"kind": "OrderFx", "poly": "OrderFx"}}
        fields = {f["name"]: f for f in rs.flatten_event_fields(structs, "MovementTarget", refs=refs, handles=("target",))}
        self.assertEqual((fields["target"]["kind"], fields["target"]["target"], fields["target"]["poly"]), ("ref", "OrderFx", "OrderFx"))
        self.assertEqual(fields["unit"]["target"], "Unit")
        plain = {f["name"]: f for f in rs.flatten_event_fields(structs, "MovementTarget", handles=("target",))}
        self.assertNotEqual(plain["target"]["kind"], "ref")

    def test_the_poly_form_of_refs_is_checked(self):
        ann = annotations()
        ann["subsystems"]["movement"]["slots"]["Apply"]["args"]["event"]["refs"]["MovementTarget.target"] = {"kind": "OrderFx", "poly": "Order"}
        errors = rs.generate(read_rows(), ann)[1]
        self.assertTrue(any("with the same kind in both" in e for e in errors), errors)

    def test_a_kind_missing_from_the_table_is_an_error(self):
        kinds = dict(rs.EVENTS["targeting"]["kinds"])
        del kinds[100]
        with self.assertRaises(rs.Error):
            rs.check_event_kinds("targeting", kinds)

    def test_a_kind_in_two_tables_is_refused(self):
        ann = rs.without_events(annotations())
        events = copy.deepcopy(rs.EVENTS)
        events["features"]["kinds"][100] = None
        with mock.patch.object(rs, "EVENTS", events), mock.patch.object(rs, "check_event_kinds", lambda sub, kinds: None):
            with self.assertRaisesRegex(rs.Error, r"the event kind 100 is a kind of both (targeting and features|features and targeting): an effect is written by the table that holds its kind"):
                rs.with_events(ann)

    def test_the_kinds_of_the_tables_are_unique(self):
        kinds = [k for spec in rs.EVENTS.values() for k in spec["kinds"]]
        self.assertEqual(len(kinds), len(set(kinds)))

    def test_a_payload_is_a_value_kind_of_the_header_fields_then_its_own(self):
        objects = rs.with_events(annotations())["objects"]
        names = [f["name"] for f in objects["TargetingSetPos"]["fields"]]
        self.assertEqual(names, ["kind", "unit", "weapon", "pos0", "pos1", "pos2"])
        self.assertEqual(objects["TargetingSetPos"]["scope"], "value")
        fields = {f["name"]: f for f in objects["TargetingSetUnit"]["fields"]}
        self.assertEqual((fields["unit"]["kind"], fields["unit"]["target"], fields["unit"]["member"]), ("ref", "Unit", "h.unit"))
        self.assertEqual((fields["target"]["kind"], fields["target"]["target"]), ("ref", "Unit"))
        params = {f["name"]: f for f in objects["WindMeteorsParams"]["fields"]}
        self.assertEqual((params["weapon"]["kind"], params["weapon"]["size"], params["weapon"]["member"]), ("string", 32, "params.weapon"))

    def test_a_kind_without_a_payload_is_the_header(self):
        table = rs.with_events(annotations())["events"]["targeting"]["kinds"]
        self.assertEqual(table["98"], "TargetingEventHeader")
        self.assertEqual(table["97"], "TargetingSetPos")

    def test_the_events_are_not_written_into_the_annotations(self):
        ann = rs.without_events(rs.with_events(annotations()))
        self.assertNotIn("events", ann)
        self.assertNotIn("TargetingSetPos", ann["objects"])

    def test_an_event_is_recorded_with_its_size_and_replayed_into_a_zeroed_buffer(self):
        files, _, _ = generate(fixtures=False)
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecTargetingApply"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("EventRoots(roots, RET_TARGETING, a0, a1);", body)
        self.assertIn('ArgEvent(s_call, "event", RET_TARGETING, a0, a1);', body)
        self.assertIn('ArgValue(s_call, "size", a1);', body)
        runner = files[rs.SLOTS_H]
        body = runner[runner.index("void Run_targeting_Apply"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('ParseEvent("event", RET_TARGETING, p0);', body)
        self.assertIn("Apply((TargetingEventHeader*)p0, p1)", body)

    def test_an_event_needs_a_table_and_a_size(self):
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["Apply"]["args"]["event"] = {"mode": "event", "events": "nothing", "size": "size"}
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertTrue(any("needs `events`" in e for e in errors))
        ann = annotations()
        ann["subsystems"]["targeting"]["slots"]["Apply"]["args"]["event"] = {"mode": "event", "events": "targeting", "size": "event"}
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertTrue(any("needs a `size`" in e for e in errors))

    def test_a_kind_left_unrecorded_is_passed_through_before_any_line(self):
        files, _, _ = generate(fixtures=False)
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsApply"):]
        body = body[:body.index("\n}\n")]
        unrecorded = rs.load_annotations()["subsystems"]["scripts"]["slots"]["Apply"]["args"]["event"]["unrecorded"]
        self.assertEqual(set(unrecorded), {"SCRIPTS_FREE_STATE", "SCRIPTS_INIT_STATE"})
        guard = body.index("if (a0 != nullptr && a1 >= sizeof(*a0) && (")
        self.assertLess(guard, body.index("ReplayRoots roots;"))
        for name in unrecorded:
            self.assertIn("a0->kind == %s" % name, body[guard:body.index("ReplayRoots roots;")])
        self.assertIn("return s_inner_scripts->Apply(a0, a1);", body)
        self.assertIn('ArgEvent(s_call, "event", RET_SCRIPTS, a0, a1);', body)

    def test_refs_name_a_member_of_one_struct(self):
        structs = rs.interface_structs("weapons")
        refs = {"WeaponsAimDone.callback": "WeaponAimCobCb"}
        aim = {f["name"]: f for f in rs.flatten_event_fields(structs, "WeaponsAimDone", refs=refs)}
        script = {f["name"]: f for f in rs.flatten_event_fields(structs, "WeaponsStartScript", refs=refs)}
        self.assertEqual(aim["callback"]["kind"], "ref")
        self.assertEqual(script["callback"]["kind"], "u32")

    def test_a_payload_member_that_refs_names_is_a_ref_to_that_kind(self):
        objects = rs.load_annotations()["objects"]
        fields = {f["name"]: f for f in objects["WeaponsAimDone"]["fields"]}
        self.assertEqual((fields["callback"]["kind"], fields["callback"]["target"]), ("ref", "WeaponAimCobCb"))
        fields = {f["name"]: f for f in objects["WeaponsStartScript"]["fields"]}
        self.assertEqual((fields["callback"]["kind"], fields["callback"]["target"]), ("ref", "WeaponAimCobCb"))

    def test_unrecorded_names_a_kind_of_the_table_with_a_reason(self):
        for unrecorded, want in (({"WEAPONS_NOTHING": "#711"}, "which is no kind of the events of weapons"),
                                 ({"WEAPONS_DETONATE": ""}, "unrecorded with no reason"),
                                 (["WEAPONS_DETONATE"], "maps the name of a kind")):
            ann = annotations()
            ann["subsystems"]["weapons"]["slots"]["Apply"]["args"]["event"]["unrecorded"] = unrecorded
            _, errors, _ = rs.generate(read_rows(), ann)
            self.assertTrue(any(want in e for e in errors), (unrecorded, errors))

    def test_kind_writes_name_a_recorded_kind_and_object_fields(self):
        for kind_writes, want in (({"PLAYERS_NOTHING": ["Player.metal"]}, "which is no kind of the events of players"),
                                  ({"PLAYERS_SET_STORE": []}, "no list of object fields"),
                                  ({"PLAYERS_SET_STORE": ["Player.nothing"]}, "which is no object field"),
                                  ({"PLAYERS_SET_STORE": ["GafFrame.width"]}, "which is not among the slot's reads"),
                                  (["PLAYERS_SET_STORE"], "maps the name of a kind")):
            ann = annotations()
            ann["subsystems"]["players"]["slots"]["Apply"]["args"]["event"]["kindWrites"] = kind_writes
            _, errors, _ = rs.generate(read_rows(), ann)
            self.assertTrue(any(want in e for e in errors), (kind_writes, errors))

    def test_kind_writes_add_to_the_writes_of_that_kind_alone(self):
        files, errors, model = generate()
        self.assertEqual(errors, [])
        slot = model["subsystems"]["players"]["slots"]["Apply"]
        self.assertEqual([k["kind"] for k in slot["kindWrites"]], ["PLAYERS_SET_STORE", "PLAYERS_SET_WATCHING"])
        self.assertIn("kReplayPlayersApplyObjWrites197", files[rs.SCHEMA_H])
        self.assertIn("{ RSL_PLAYERS_APPLY, 197, &kReplayKindSlots[0] }", files[rs.SCHEMA_H])
        self.assertIn("SlotScope scope(RSL_PLAYERS_APPLY, SUB_PLAYERS, roots, true, a0 != nullptr && a1 >= sizeof(*a0) ? (int)a0->kind : -1);", files[rs.HOOKS_H])

    def test_refs_names_a_payload_member_and_a_state_kind(self):
        for refs, want in (({"WeaponsAimDone.callback": "Nothing"}, "which is no state kind"),
                           ({"WeaponsAimDone.result": "WeaponAimCobCb"}, "no unsigned int member of a struct of interfaces/weapons.h"),
                           ({"callback": "WeaponAimCobCb"}, "no unsigned int member of a struct of interfaces/weapons.h"),
                           ({"WeaponsDamage.source": "Unit"}, "WeaponsDamage.source, which is a unit ref already"),
                           ({"WeaponsDamage.source": "WeaponAimCobCb"}, "WeaponsDamage.source, which is a unit ref already")):
            ann = annotations()
            ann["subsystems"]["weapons"]["slots"]["Apply"]["args"]["event"]["refs"] = refs
            _, errors, _ = rs.generate(read_rows(), ann)
            self.assertTrue(any(want in e for e in errors), (refs, errors))


class Committed(unittest.TestCase):
    def test_the_data_is_current_and_complete(self):
        files, errors, model = generate(fixtures=False)
        self.assertEqual(errors, [])
        for path, want in files.items():
            self.assertEqual(path.read_text(), want, path)

    def test_no_test_kind_is_in_the_committed_schema(self):
        files, _, _ = generate(fixtures=False)
        for path in (rs.JSON_OUT, rs.SCHEMA_H, rs.VTABLES_CPP):
            self.assertNotIn("Fixture", files[path], path)
        self.assertIn("FixtureView", files[rs.FIXTURE_SCHEMA_H])
        self.assertIn('Game.slowest', files[rs.FIXTURE_SCHEMA_H])
        self.assertIn("BT_REPLAY_FIXTURES", files[rs.SCHEMA_H])

    def test_the_test_schema_adds_its_kinds_after_the_real_ones(self):
        real, _ = rs.build(rs.load_annotations(), read_rows(), rs.read_assignment())
        both, _ = rs.build(rs.load_annotations(fixtures=True), read_rows(), rs.read_assignment())
        names = [o["name"] for o in both["objects"]]
        self.assertEqual(names[:len(real["objects"])], [o["name"] for o in real["objects"]])
        self.assertTrue(all(n.startswith("Fixture") for n in names[len(real["objects"]):]))
        self.assertEqual([f["name"] for f in both["object_fields"][:len(real["object_fields"])]], [f["name"] for f in real["object_fields"]])

    def test_the_test_kinds_are_checked_too(self):
        ann = annotations()
        ann["objects"]["FixtureCell"]["delta"] = "yes"
        files, errors, _ = rs.generate(read_rows(), rs.load_annotations(), None, {"objects": {"FixtureCell": ann["objects"]["FixtureCell"]}, "includes": ["../../tests/replay_fixtures.h"]})
        self.assertTrue(any("FixtureCell delta" in e for e in errors), errors)

    def test_every_simulation_subsystem_is_covered(self):
        files, _, model = generate(fixtures=False)
        written = json.loads(files[rs.JSON_OUT])
        self.assertEqual(sorted(written["subsystems"]), sorted(m[0] for m in rs.seam_members() + rs.world_members()))
        self.assertEqual(set(written["subsystems"]), set(coupling.SIM_SUBSYSTEMS) | {"files", "network", "econworld", "pathworld"})

    def test_every_manifest_slot_has_sets(self):
        manifest = json.loads((rs.ROOT / "wasm/modules.json").read_text())
        exports = [m for m in manifest["modules"] if m["name"] == "wind_meteors"][0]["exports"]
        _, _, model = generate(fixtures=False)
        self.assertEqual(sorted(exports), sorted(model["subsystems"]["wind_meteors"]["slots"]))


class EventWeapons(unittest.TestCase):
    """The payload members of an event that hold the number of a weapon (`weapons`)."""

    def event(self, ann):
        return ann["subsystems"]["weapons"]["slots"]["Apply"]["args"]["event"]

    def test_a_listed_member_leads_to_the_weapon(self):
        files, errors, _ = generate()
        self.assertEqual([e for e in errors if "`weapons`" in e], [])
        schema = files[rs.SCHEMA_H]
        self.assertIn("ROK_WEAPONSSPAWN, RK_I32, ROK_WEAPONDEF,", schema)
        self.assertIn("ROK_WEAPONSAREADAMAGE, RK_I32, ROK_WEAPONDEF,", schema)

    def test_a_member_that_is_no_int_is_an_error(self):
        ann = annotations()
        self.event(ann)["weapons"] = ["WeaponsSpawn.announce", "WeaponsSpawn.weapon", "WeaponsSpawn.weapon"]
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertFalse(any("names WeaponsSpawn.announce" in e for e in errors), errors)
        self.assertTrue(any("names WeaponsSpawn.weapon twice" in e for e in errors), errors)
        self.event(ann)["weapons"] = ["WeaponsSpawn.pos", "WeaponsSpawn.nothing"]
        _, errors, _ = rs.generate(read_rows(), ann)
        self.assertTrue(any("names WeaponsSpawn.pos, which is no int member" in e for e in errors), errors)
        self.assertTrue(any("names WeaponsSpawn.nothing, which is no int member" in e for e in errors), errors)


class UnitsById(unittest.TestCase):
    """A slot's own reach for the units it reaches by their id (`by_id`)."""

    def generated(self, ann=None):
        return generate(ann)

    def by_id(self, ann):
        return ann["subsystems"]["weapons"]["slots"]["UpdateProjectiles"]["by_id"]

    def test_the_slot_names_its_reach_and_the_field_keeps_its_own(self):
        files, errors, model = self.generated()
        self.assertEqual([e for e in errors if "by_id" in e], [])
        slot = model["subsystems"]["weapons"]["slots"]["UpdateProjectiles"]
        self.assertEqual([b["field"] for b in slot["byId"]], ["Cell.occupant", "Cell.occupant2"])
        self.assertNotIn("Unit.aimCob", slot["byId"][0]["reach"])
        self.assertEqual([b["fields"] for b in rs.json_slot(slot, model)["byId"]], [["Cell.occupant", "Cell.occupant2"]])
        schema = files[rs.SCHEMA_H]
        self.assertIn("static const ReplayIdReach kReplayWeaponsUpdateProjectilesIdReach[] = {", schema)
        self.assertIn("kReplayWeaponsUpdateProjectilesIdReach, 2, 0 },", schema)
        self.assertNotIn("kReplayWeaponsUpdateExplosionsIdReach", schema)

    def test_a_field_that_is_no_unit_id_is_an_error(self):
        ann = annotations()
        self.by_id(ann)[0]["fields"] = ["Cell.feature"]
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("the `by_id` field Cell.feature is no unitid field" in e for e in errors), errors)

    def test_a_field_named_twice_is_an_error(self):
        ann = annotations()
        self.by_id(ann).append(dict(self.by_id(ann)[0], fields=["Cell.occupant"]))
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("the `by_id` field Cell.occupant is listed twice" in e for e in errors), errors)

    def test_an_entry_needs_its_fields_and_no_other_keys(self):
        ann = annotations()
        self.by_id(ann)[0].pop("fields")
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("a `by_id` entry needs its `fields`" in e for e in errors), errors)
        ann = annotations()
        self.by_id(ann)[0]["limit"] = 3
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("a `by_id` entry has the unknown keys limit" in e for e in errors), errors)

    def test_the_reach_is_checked_as_a_fields_is(self):
        ann = annotations()
        self.by_id(ann)[0]["depth"] = 1
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("by_id Cell.occupant" in e and "its depth says 1" in e for e in errors), errors)
        ann = annotations()
        self.by_id(ann)[0]["reach"] = ["Unit.nothing"]
        _, errors, _ = self.generated(ann)
        self.assertTrue(any("the reach names the unknown field Unit.nothing" in e for e in errors), errors)


class LinkSources(unittest.TestCase):
    def test_reads_the_subsystems_from_the_json_list(self):
        import replay_subsystems

        listed = set(replay_subsystems.load())
        with rs.SUBSYSTEMS.open(newline="") as f:
            rows = list(csv.DictReader(f))
        linked = rs.replay_link_sources()
        other = next(r for r in rows if r["subsystem"] not in listed and r["file"] not in linked)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "replay_subsystems.json"
            path.write_text(json.dumps({other["subsystem"]: {}}))
            real = replay_subsystems.load
            with mock.patch.object(replay_subsystems, "load", lambda: real(path)):
                self.assertIn(other["file"], rs.replay_link_sources())


class CompleteImports(unittest.TestCase):
    """A complete subsystem that imports a slot of another complete one is replayed against the import stubs, not the other module."""

    def generated(self):
        files, errors, _ = generate()
        self.assertEqual(errors, [])
        return files

    def test_the_importer_binds_the_stubs_of_a_complete_seam(self):
        text = self.generated()[rs.SLOTS_H]
        body = text[text.index('if (strcmp(g_subsystem, "targeting") == 0) {'):]
        body = body[:body.index("    }\n")]
        self.assertIn("g_seams.weapons = &g_import_weapons;", body)
        self.assertIn("g_import_weapons.GetWeaponRange = Imp_weapons_GetWeaponRange;", body)

    def test_a_subsystem_with_no_complete_import_binds_nothing_more(self):
        text = self.generated()[rs.SLOTS_H]
        self.assertNotIn('strcmp(g_subsystem, "economy") == 0) {', text)

    def test_a_vec3_the_slot_fills_is_an_out_line_of_the_import(self):
        files = self.generated()
        hooks = files[rs.HOOKS_H]
        body = hooks[hooks.index("RecScriptsGetSweetSpot"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('ImportOutVec3(line, "out", a1);', body)
        slots = files[rs.SLOTS_H]
        stub = slots[slots.index("Imp_scripts_GetSweetSpot("):]
        stub = stub[:stub.index("\n}\n")]
        self.assertIn('ApplyVec3(a1, "out");', stub)
        self.assertNotIn('t.Add("?")', stub)


class Regions(unittest.TestCase):
    def model(self, ann=None):
        return rs.build(ann or annotations(), read_rows(), rs.read_assignment())

    def test_the_region_is_a_block_field_of_its_own_base(self):
        model, errors = self.model()
        self.assertEqual(errors, [])
        field = [f for f in model["fields"] if f["name"] == "region"][0]
        self.assertEqual((field["base"], field["kind"], field["size"]), ("region", "array", 4))
        array = model["arrays"][field["array"] - 1]
        self.assertEqual((array["elem"], array["ref"], array["owner"], array["member"]), (1, True, "ReplayRegionView", "data"))
        self.assertEqual(array["length"][0], {"member": "size", "shift": 0})

    def test_the_region_is_in_the_sets_of_every_slot_but_its_own_two(self):
        model, _ = self.model()
        slots = model["subsystems"]["economy"]["slots"]
        self.assertEqual((slots["RegionSize"]["reads"], slots["RegionSize"]["writes"]), ([], []))
        self.assertNotIn("region", slots["Init"]["reads"])
        self.assertIn("region", slots["Init"]["writes"])
        self.assertIn("region", slots["Shutdown"]["reads"])
        self.assertNotIn("region", slots["Shutdown"]["writes"])
        for name in ("Apply", "Spend", "UpdatePlayerEconomy", "UnitAccount", "RequestGranted"):
            self.assertIn("region", slots[name]["reads"], name)
            self.assertIn("region", slots[name]["writes"], name)

    def test_init_takes_the_region_and_the_world_and_shutdown_returns_it(self):
        model, _ = self.model()
        economy = model["subsystems"]["economy"]
        init = {a["name"]: a for a in economy["slots"]["Init"]["args"]}
        self.assertEqual(init["map"]["mode"], "value")
        self.assertEqual((init["world"]["mode"], init["world"]["seam"]), ("world", "econworld"))
        self.assertEqual(init["region"]["mode"], "region")
        self.assertEqual(init["size"]["mode"], "scalar")
        self.assertEqual(economy["slots"]["Shutdown"]["result"]["mode"], "region")
        self.assertEqual(economy["region"], {"size": "RegionSize", "init": "Init", "shutdown": "Shutdown", "world": "econworld"})

    def test_a_world_view_is_a_subsystem_that_is_never_recorded(self):
        model, _ = self.model()
        world = model["subsystems"]["econworld"]
        self.assertTrue(world["world"])
        self.assertEqual(world["slots"], {})
        self.assertIn("UnitInfo", world["unrecorded"])
        unit_info = {a["name"]: a for a in world["unrecorded"]["UnitInfo"]["args"]}
        self.assertEqual((unit_info["out"]["mode"], unit_info["out"]["dir"], unit_info["out"]["named"]), ("value", "out", True))
        emit = {a["name"]: a for a in world["unrecorded"]["Emit"]["args"]}
        self.assertEqual((emit["effect"]["mode"], emit["effect"]["events"], emit["effect"]["size"]), ("effect", "economy", "size"))

    def test_the_hooks_wrap_the_world_and_record_init_whatever_the_window(self):
        files, errors, _ = generate(fixtures=False)
        self.assertEqual(errors, [])
        hooks = files[rs.HOOKS_H]
        self.assertIn("a1 = WrapWorldEconworld(a1);", hooks)
        self.assertIn("RegionBind(SUB_ECONOMY, a2, a3);", hooks)
        self.assertIn("if (slot == RSL_ECONOMY_REGIONSIZE || slot == RSL_ECONOMY_INIT)", hooks)

    def test_a_region_names_its_slots(self):
        ann = annotations()
        ann["subsystems"]["economy"]["region"]["init"] = "Create"
        _, errors = self.model(ann)
        self.assertTrue(any("the region's init is Create" in e for e in errors), errors)
        ann = annotations()
        ann["subsystems"]["economy"]["region"]["world"] = "nowhere"
        _, errors = self.model(ann)
        self.assertTrue(any("no world view" in e for e in errors), errors)
        ann = annotations()
        del ann["subsystems"]["economy"]["region"]["shutdown"]
        _, errors = self.model(ann)
        self.assertTrue(any("size, init and shutdown" in e for e in errors), errors)


class CompilerVtablesAndRefArrays(unittest.TestCase):
    """A vtable the compiler emits is named by its symbol, and an array of refs in the sim globals is one ref field per element."""

    def generated(self, ann=None):
        return generate(ann)

    def has(self, ann, text):
        errors = self.generated(ann)[1]
        self.assertTrue(any(text in e for e in errors), errors)

    def test_a_kind_with_a_vtable_symbol_declares_it_with_an_asm_label(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        self.assertIn('extern void (* const g_assaultTimerVtable[])() __asm__("??_7AssaultTimer@@6B@");', files[rs.VTABLES_CPP])
        self.assertIn("extern void (* const g_approachRadiusVtable[])();", files[rs.VTABLES_CPP])

    def test_the_vtable_symbol_is_a_decorated_vtable_name(self):
        ann = annotations()
        ann["objects"]["AssaultTimer"]["vtable_symbol"] = "g_assaultTimerVtable"
        self.has(ann, "AssaultTimer: `vtable_symbol` is the mangled name")

    def test_a_ref_array_of_the_sim_globals_is_one_field_per_element(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        fields = [f for f in model["fields"] if f["name"].startswith("SimGlobals.g_playerAI[")]
        self.assertEqual([f["name"] for f in fields], ["SimGlobals.g_playerAI[%d]" % i for i in range(10)])
        self.assertEqual({(f["kind"], f["target"], f["size"]) for f in fields}, {("ref", "PlayerAI", 4)})
        self.assertIn('{ "SimGlobals.g_playerAI[3]", offsetof(SimGlobals, g_playerAI[3]), 4, RB_SIM, RK_REF, 0, ROK_PLAYERAI },', files[rs.SCHEMA_H])

    def test_a_slot_that_reads_the_array_reads_every_element(self):
        _, _, model = self.generated()
        reads = set(model["subsystems"]["ai"]["slots"]["UpdatePlayerAI"]["reads"])
        self.assertEqual({"SimGlobals.g_playerAI[%d]" % i for i in range(10)}, {n for n in reads if n.startswith("SimGlobals.g_playerAI[")})

    def test_a_ref_array_has_a_count_and_a_state_kind_as_target(self):
        ann = annotations()
        ann["sim_fields"]["g_playerAI"]["count"] = 0
        self.has(ann, "SimGlobals.g_playerAI: a ref array of the block is")
        ann = annotations()
        ann["sim_fields"]["g_playerAI"]["target"] = "Player"
        self.has(ann, "SimGlobals.g_playerAI: the target Player is no state kind")

    def test_a_whole_struct_write_writes_every_field_of_the_kind(self):
        _, errors, model = self.generated()
        self.assertEqual(errors, [])
        of = model["object_fields"]
        writes = {"%s.%s" % (of[i]["object"], of[i]["name"]) for i in model["subsystems"]["weapons"]["slots"]["UpdateExplosions"]["objectWrites"]}
        debris = {"Debris." + f["name"] for f in annotations()["objects"]["Debris"]["fields"]}
        self.assertLessEqual(debris, writes)
        self.assertIn("Debris.sizeX", writes)

    def test_a_whole_struct_write_matches_the_type_or_a_view_of_a_kind(self):
        ann = {"objects": {
            "Box": {"type": "Box", "scope": "state", "fields": [{"name": "a", "kind": "i32"}]},
            "Seen": {"type": "Seen", "scope": "state", "fields": [{"name": "b", "kind": "i32", "aliases": ["SeenView::b"]}]},
            "Arg": {"type": "Arg", "scope": "value", "fields": [{"name": "c", "kind": "i32"}]}}}
        self.assertEqual(rs.whole_struct_kinds("deref_write", "*Box", ann), ["Box"])
        self.assertEqual(rs.whole_struct_kinds("deref_write", "*SeenView", ann), ["Seen"])
        self.assertEqual(rs.whole_struct_kinds("deref_write", "*Arg", ann), [])
        self.assertEqual(rs.whole_struct_kinds("deref_read", "*Box", ann), [])
        self.assertEqual(rs.whole_struct_kinds("deref_write", "*int", ann), [])

    def test_the_build_site_services_record_the_def_the_cell_and_the_player(self):
        files, errors, _ = self.generated()
        self.assertEqual(errors, [])
        inc = files[rs.SERVICES_INC]
        at = inc.index("case RI_SCHEDULE_MAP_CAN_BUILD_AT:")
        case = inc[at:inc.index("break;", at)]
        self.assertIn("ReplayAddObjectName(t, Table(), ROK_UNITDEF, a[0].v.p, true);", case)
        self.assertIn("ReplayAddValueOrNull(t, ROK_POINT16, a[1].v.p, Table());", case)
        self.assertIn("ReplayAddObjectName(t, Table(), ROK_PLAYER, a[3].v.p, true);", case)
        self.assertEqual(files[rs.SERVICES_SLOTS].count("ReplayAddValueOrNull(t, ROK_POINT16, &cell, g_objects);"), 2)

    def test_a_value_argument_passed_by_value_is_taken_by_address(self):
        s = {"declaration": "int __stdcall F(UnitDef* unit, Point16 cell, const Vec3* pos, Vec3& at);"}
        self.assertTrue(rs.service_param_by_value(s, "cell"))
        self.assertFalse(rs.service_param_by_value(s, "unit"))
        self.assertFalse(rs.service_param_by_value(s, "pos"))
        self.assertFalse(rs.service_param_by_value(s, "at"))

    def test_a_ref_of_the_sim_globals_is_one_field(self):
        files, errors, model = self.generated()
        self.assertEqual(errors, [])
        fields = [f for f in model["fields"] if f["name"].startswith("SimGlobals.g_losUnitIndex")]
        self.assertEqual([(f["name"], f["kind"], f["target"], f["size"]) for f in fields], [("SimGlobals.g_losUnitIndex", "ref", "LosUnitIndex", 4)])
        self.assertIn('{ "SimGlobals.g_losUnitIndex", offsetof(SimGlobals, g_losUnitIndex), 4, RB_SIM, RK_REF, 0, ROK_LOSUNITINDEX },', files[rs.SCHEMA_H])
        self.assertIn("SimGlobals.g_losUnitIndex", model["subsystems"]["los_radar"]["slots"]["RefreshUnitIndex"]["reads"])

    def test_a_ref_of_the_sim_globals_has_only_a_target(self):
        ann = annotations()
        ann["sim_fields"]["g_losUnitIndex"]["count"] = 1
        self.has(ann, "SimGlobals.g_losUnitIndex: a ref of the block is")
        ann = annotations()
        ann["sim_fields"]["g_losUnitIndex"]["target"] = "Player"
        self.has(ann, "SimGlobals.g_losUnitIndex: the target Player is no state kind")


if __name__ == "__main__":
    unittest.main()
