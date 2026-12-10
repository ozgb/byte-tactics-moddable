"""Generate src/harness/trace_schema.h and data/trace_schema.json, the field tables the test harness hashes and dumps.

    uv run tools/traceschema.py          # rewrite the files; a second run leaves them unchanged
    uv run tools/traceschema.py --check  # exit 1 when a committed file is out of date

The JSON is the same tables as data, for a re-implementation that has no use for the header:
per table the fields in hash order and the plan the hash walks, the masks with their reasons,
and the fields left out of the hash with their reasons. Its "results" entry is the record a dump
holds for each path event the host delivers (section 32), in dump order; its "packets" entry
is the record for each resource share packet the step sends (section 35). The event sections (economy 33,
features 36, windMeteors 37, targeting 38, los_radar 39, map 40, playersEvents 41, aiEvents 42, weaponsEvents 47, ordersEvents 48, movementEvents 49)
each have "kinds": per kind value its enum name, the size of its payload and its own field list (the header's
fields, then the payload's, then the outcome, which windMeteors has not), generated from the structs and enums
of interfaces/ with the table EVENT_MODULES. The generated header holds the same lists with each field's offset
from offsetof. No row hashes any of them.

EVENT_MODULES is the one table of each kind's payload: the size function of a module whose Apply checks a payload's
size (src/game/<module>_event_size.h, `<Module>EventSize`) and the replay schema's table of event kinds
(tools/replayschema.py) are made from it, and EVENT_REF_NAMES is the one list of the payload fields that hold a unit,
which both schemas record as a ref.

Layouts are read from the headers under src/ (packed, so a struct's fields follow each other
with no padding), checked against the "+0x" offsets and the "0x.. bytes" size in its
comments, then flattened to leaf fields {name, offset, size, kind}. The headers are ROOTS,
the homes of the structs the tables name, and every header under src/ they include,
transitively. Hand-written overrides (names, int fields that hold pointers, pointer targets,
exclusions with their reasons, structs no header has a single view of) are the data at the top.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from rwsets import load_sim_map
from simglobals import REF_FIELDS

ROOT = Path(__file__).resolve().parent.parent
TRACE_FORMAT = 10
ROOTS = [ROOT / p for p in [
    "src/units/unit.h", "src/game/game.h", "src/network/player.h", "src/network/settings.h",
    "src/weapons/projectile.h", "src/weapons/debris.h", "src/util/rot16.h",
]]


def followed_headers(root_file, seen=None):
    """Headers under src/ that root_file includes, transitively, in include order."""
    seen = [] if seen is None else seen
    for m in re.finditer(r'^#include "([^"]+)"', root_file.read_text(encoding="latin-1"), re.M):
        path = (root_file.parent / m.group(1)).resolve()
        if path.is_file() and (ROOT / "src") in path.parents and path not in seen:
            seen.append(path)
            followed_headers(path, seen)
    return seen


def layout_headers(roots=None):
    """The roots, then every header under src/ they include, each once."""
    found = []
    for root_file in roots or ROOTS:
        for path in [root_file, *followed_headers(root_file)]:
            if path not in found:
                found.append(path)
    return found


LAYOUT_HEADERS = layout_headers()
OUT = ROOT / "src/harness/trace_schema.h"
JSON_OUT = ROOT / "data/trace_schema.json"
TARGET_NAMES = ["", "heap", "unit", "player", "unitdef", "weapondef", "projectile", "feature", "piece", "rec",
                "node", "moveclass", "order", "orderfx", "link"]
GAME_MASK_REASONS: dict[str, str] = {
    "mapFlags": "bit 3 is cleared by the camera, which is presentation",
    "endGameFlags": "bits 0 and 1, the debug display and debug mode, are view state: presentation sets them and reads them",
    "uiOptionFlags": "only bits 3 and 7 to 10, the treedeath and cheat toggles the simulation reads, are kept",
}

BASE_SIZES: dict[str, int] = {
    "char": 1, "signed char": 1, "unsigned char": 1, "short": 2, "unsigned short": 2,
    "int": 4, "unsigned int": 4, "unsigned": 4, "long": 4, "unsigned long": 4,
    "float": 4, "double": 8, "__int64": 8, "unsigned __int64": 8,
}

POINTER_TARGETS: dict[str, str] = {
    "Unit": "UNIT", "Player": "PLAYER", "UnitDef": "UNITDEF", "WeaponDef": "WEAPONDEF",
    "UnitMotion": "WEAPONDEF", "Projectile": "PROJECTILE",
    "Feature": "FEATURE", "Object3do": "PIECE", "Object3D": "PIECE",
    "Rec": "REC", "Node": "NODE", "MovementClass": "MOVECLASS",
    "OrderRef": "ORDER", "OrderFxRef": "ORDERFX", "LinkRef": "LINK",
}

NAMES: dict[str, dict[int, str]] = {
    "Unit": {0xA6: "unitDefIndex"},
    "Debris": {0x0: "obj"},
}

POINTERS: dict[str, dict[int, str]] = {
    "Unit": {0x0: "HEAP", 0x4: "HEAP", 0x8: "HEAP", 0xC: "WEAPONDEF", 0x10: "HEAP", 0x24: "HEAP", 0x2C: "HEAP",
             0x40: "HEAP", 0x48: "HEAP", 0x82: "REC", 0x86: "UNIT"},
    "Projectile": {0x4E: "HEAP", 0x56: "PROJECTILE"},
    "Debris": {0x0: "PIECE"},
}

REFS: dict[str, set[int]] = {
    "MoveClass": {0x18},
    "Projectile": {0x4E, 0x56},
}

POINTER_NAMES: dict[tuple[str, int], str] = {
    ("Unit", 0x4): "current", ("Unit", 0xC): "type", ("Unit", 0x10): "weapon",
    ("Unit", 0x2C): "f2c", ("Unit", 0x48): "f48",
}

EXCLUSIONS: list[tuple[str, str, str]] = [
    ("Unit", "+0xbc..+0xeb", "the resource account, private to economy: the hash judges it by what it feeds in the Player and Unit tables"),
    ("Unit", "unusedLosCache", "los_radar's sight cache, in its private region: reported by losRadarState"),
    ("Unit", "unusedLosSightFrame", "los_radar's sight cache, in its private region: reported by losRadarState"),
    ("Unit", "+0x8..+0xf", "read only by weapons: reported by weaponsState"),
    ("Unit", "+0x14..+0x1d", "read only by weapons: reported by weaponsState"),
    ("Unit", "+0x24..+0x2b", "read only by weapons: reported by weaponsState"),
    ("Unit", "+0x30..+0x39", "read only by weapons: reported by weaponsState"),
    ("Unit", "+0x40..+0x47", "read only by weapons: reported by weaponsState"),
    ("Unit", "+0x4c..+0x55", "read only by weapons: reported by weaponsState"),
    ("Unit", "head", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "hoverBobPhase", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "healthPercent", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "prevHealthPercent", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "unfinishedInitZero", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "+0x10a", "units' own state, read by nothing else: reported by unitsState"),
    ("Unit", "zBufferFlag", "units' own state, read by nothing else: reported by unitsState"),
    ("Projectile", "start", "read only by weapons: reported by weaponsState"),
    ("Projectile", "direction", "read only by weapons: reported by weaponsState"),
    ("Projectile", "angles", "read only by weapons: reported by weaponsState"),
    ("Projectile", "speed", "read only by weapons: reported by weaponsState"),
    ("Projectile", "range", "read only by weapons: reported by weaponsState"),
    ("Projectile", "spawnTick", "read only by weapons: reported by weaponsState"),
    ("Projectile", "time", "read only by weapons: reported by weaponsState"),
    ("Projectile", "nextSmokeTick", "read only by weapons: reported by weaponsState"),
    ("Projectile", "+0x4e", "read only by weapons: reported by weaponsState"),
    ("Projectile", "+0x56", "read only by weapons: reported by weaponsState"),
    ("Projectile", "cellX", "read only by weapons: reported by weaponsState"),
    ("Projectile", "cellZ", "read only by weapons: reported by weaponsState"),
    ("Projectile", "radius", "read only by weapons: reported by weaponsState"),
    ("Projectile", "active", "read only by weapons: reported by weaponsState"),
    ("Projectile", "piece", "read only by weapons: reported by weaponsState"),
    ("Projectile", "propellerSpin", "read only by weapons: reported by weaponsState"),
    ("Projectile", "compactIndex", "read only by weapons: reported by weaponsState"),
    ("Projectile", "flags", "read only by weapons: reported by weaponsState"),
    ("Order", "kind", "read only by orders: reported by ordersState"),
    ("Order", "state", "read only by orders: reported by ordersState"),
    ("Order", "flags6", "read only by orders: reported by ordersState"),
    ("Order", "wakeFrame", "read only by orders: reported by ordersState"),
    ("Order", "start", "read only by orders: reported by ordersState"),
    ("Order", "arg0", "read only by orders: reported by ordersState"),
    ("Order", "arg1", "read only by orders: reported by ordersState"),
    ("Order", "arg2", "read only by orders: reported by ordersState"),
    ("Order", "created", "read only by orders: reported by ordersState"),
    ("Order", "subFlags", "read only by orders: reported by ordersState"),
    ("Order", "attached", "read only by orders: reported by ordersState"),
    ("UnitMotion", "p2", "read only by movement: reported by movementState"),
    ("UnitMotion", "turn", "read only by movement: reported by movementState"),
    ("Rec", "a", "read only by map: reported by mapState"),
    ("Rec", "flags", "read only by map: reported by mapState"),
    ("Rec", "first", "read only by map: reported by mapState"),
    ("Player", "unusedUpdateTime", "players' private region: reported by playersState"),
    ("Player", "unusedWinLoseTime", "players' private region: reported by playersState"),
    ("Eye", "screen", "points at the record's own screenPos"),
    ("Eye", "flagPtr", "points at the record's own flagB"),
    ("Node", "penalty", "NodeData(x, y, g, f, steps) leaves it unset for the start node; the visit hashes it when g is not 0"),
    ("Pathfinder", "capacity", "an allocation size, not behaviour: nothing reads it but the growth of the pool"),
    ("Pathfinder", "found_x", "written only when a search reaches its goal, read right after"),
    ("Pathfinder", "found_y", "written only when a search reaches its goal, read right after"),
    ("Order", "vptr", "the vtable, the same for every order"),
    ("Order", "linkVptr", "the vtable of the embedded PathOrderAttach"),
    ("Order", "cached", "written only by the drawing of the weapon coverage of a selected unit and read only there"),
    ("Order", "next", "the chain: the visit walks it, so the order of the records carries it"),
    ("ApproachRadius", "vptr", "the class is hashed as a tag"),
    ("RingApproach", "vptr", "the class is hashed as a tag"),
    ("PointMarker", "vptr", "the class is hashed as a tag"),
    ("PathOrder", "vptr", "the class is hashed as a tag"),
    ("PathOrder", "refVptr", "the vtable of the embedded PathOrderAttach"),
    ("AirManeuverOrder", "vptr", "the class is hashed as a tag"),
    ("AirManeuverOrder", "saveOnly22", "set to 0 by the constructor and read only when the game is saved"),
    ("AirManeuverOrder", "value26", "set only by the loading constructors and read only when the game is saved"),
    ("UnitMotion", "obj", "the goal object: the visit hashes its class and fields"),
    ("PatrolGoal", "vptr", "the class is hashed as a tag"),
    ("PatrolGoal", "points", "only the first count points are live: the visit hashes those"),
    ("AiSearchGoal", "vptr", "the class is hashed as a tag"),
    ("AiSearchGoal", "points", "only the first count points are live: the visit hashes those"),
    ("PackedGoal", "vptr", "the class is hashed as a tag"),
    ("PackedGoal", "field26", "padding byte no constructor or method writes or reads"),
    ("ScriptState", "vptr", "the vtable of UnitScript"),
    ("ScriptState", "statics", "the visit hashes the staticCount ints it points at"),
    ("ScriptState", "pieces", "the visit hashes the pieceCount records it points at"),
    ("ScriptState", "channels", "the visit hashes the channels that are not idle"),
    ("ScriptState", "state", "the visit hashes the piece transforms it points at"),
    ("ScriptChannel", "stack", "only the words up to sp are live: the visit hashes those"),
    ("PieceTransform", "object", "the model piece, fixed when the state is built"),
    ("PieceTransform", "pos", "the world position UpdateObjectState derives from the transforms"),
    ("PieceTransform", "sfxOffset", "points at constant model data"),
    ("PieceTransform", "value", "a cache cleared when the piece changes"),
    ("PieceTransform", "rest", "bytes 0x2a to 0x35, which nothing in the script or the sim writes"),
    ("PlayerAI", "visible", "ai's WriteState does not write it: record 43 holds no size or unit IDs for it"),
    ("PlayerAI", "known", "ai's WriteState does not write it: record 43 holds no size or unit IDs for it"),
    ("PlayerAI", "factories", "ai's WriteState does not write it: record 43 holds no size or unit IDs for it"),
    ("PlayerAI", "cells", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed, never the begin and end pointers"),
    ("PlayerAI", "vec_65", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "counts", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "vec_8d", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "weights", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "vec_ad", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "vec_bd", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "values", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("PlayerAI", "locked", "ai's WriteState dumps the size and the raw elements it holds in record 43, which is not hashed"),
    ("SquadManager", "timers", "the visit hashes the class and the fields of each timer"),
    ("SquadTimer", "vptr", "the class is hashed as a tag"),
    ("SquadTimer", "manager", "points back at the SquadManager that owns the timer"),
    ("SquadTimer", "group", "points into the Player's own groups, which the Player table hashes"),
    ("AssaultTimer", "vptr", "the class is hashed as a tag"),
    ("AssaultTimer", "manager", "points back at the SquadManager that owns the timer"),
    ("AssaultTimer", "group", "points into the Player's own groups, which the Player table hashes"),
    ("EscortTimer", "vptr", "the class is hashed as a tag"),
    ("EscortTimer", "manager", "points back at the SquadManager that owns the timer"),
    ("EscortTimer", "group", "points into the Player's own groups, which the Player table hashes"),
    ("SpatialTimer", "vptr", "the class is hashed as a tag"),
    ("SpatialTimer", "manager", "points back at the SquadManager that owns the timer"),
    ("SpatialTimer", "group", "points into the Player's own groups, which the Player table hashes"),
    ("Squad", "items", "the visit hashes the size and the unit IDs it holds, never the begin and end pointers"),
    ("MissionConditions", "victory", "the visit walks the condition objects"),
    ("MissionConditions", "defeat", "the visit walks the condition objects"),
    ("MissionCondition", "vptr", "the class is hashed as a tag"),
    ("ConditionNumUnits", "head", "the MissionCondition table hashes these bytes"),
    ("ConditionNumLeft", "head", "the MissionCondition table hashes these bytes"),
    ("MissionData", "text", "campaign, map names, descriptions and file names: nothing in a phase reads them"),
    ("MissionData", "minWindSpeed", "Game.windSpeedMin is the traced copy"),
    ("MissionData", "maxWindSpeed", "Game.windSpeedMax is the traced copy"),
    ("MissionData", "units", "the visit hashes the unit records and their names"),
    ("MissionData", "rules", "the visit hashes the rule records"),
    ("MissionData", "features", "the visit hashes the feature records and their names"),
    ("MissionData", "tail", "the memory and player count strings of the lobby: nothing in a phase reads them"),
    ("WeaponDefData", "description", "text shown to the player"),
    ("WeaponDefData", "fire", "derived from the flags when the weapon types load"),
    ("WeaponDefData", "table", "the visit hashes the damage entries it points at"),
    ("WeaponDefData", "model", "render asset pointer"),
    ("WeaponDefData", "explosionSeq", "render asset pointer"),
    ("WeaponDefData", "splash", "render asset pointer"),
    ("WeaponDefData", "modelName", "name of the render model"),
    ("WeaponDefData", "shakeMagnitude", "screen shake, read only by drawing"),
    ("WeaponDefData", "shakeDuration", "screen shake, read only by drawing"),
    ("WeaponDefData", "sound", "sound index, read only by sound playback"),
    ("WeaponDefData", "soundHit", "sound index, read only by sound playback"),
    ("WeaponDefData", "soundWater", "sound index, read only by sound playback"),
    ("WeaponDefData", "pad100", "unnamed bytes no code reads or writes"),
    ("WeaponDefData", "shotKind", "how the shot is drawn"),
    ("WeaponDefData", "colour", "palette index of the line"),
    ("WeaponDefData", "colour2", "palette index of the second line"),
    ("WeaponDefData", "pad10f", "unnamed bytes no code reads or writes"),
    ("UnitDefData", "description", "text shown to the player"),
    ("UnitDefData", "data", "the loaded COB script: constant, read from the files"),
    ("UnitDefData", "soundcategory", "sound selection, read only by sound playback"),
    ("UnitDefData", "yardmap", "the visit hashes the footprint it points at"),
    ("UnitDefData", "ids", "the visit hashes the build list it points at"),
    ("UnitDefData", "weaponCategories", "the visit hashes the masks they point at"),
    ("UnitDefData", "categories", "the visit hashes the mask it points at"),
]

PATHFINDER_SEARCH_FIELDS = {
    "start_x", "start_y", "goalX", "goalY", "probe", "range", "path", "target", "owner", "turnCost", "stepCost",
}

SPLITS: dict[str, list[tuple[str, set[str]]]] = {
    "Pathfinder": [("PathfinderSearch", PATHFINDER_SEARCH_FIELDS)],
    "PathOrder": [("PathOrderHeading", {"heading"}), ("PathOrderPiece", {"piece"}),
                  ("PathOrderFollow", {"followOffset"}), ("PathOrderPosY", {"pos.y"}),
                  ("PathOrderRef", {"refOwner", "refNext", "refValue"})],
    "AirManeuverOrder": [("AirManeuverOrderHeading", {"heading"})],
    "Order": [("OrderPosY", {"pos.y"})],
    "PackedGoal": [("LiteGoalState", {"netDirty"})],
    "MissionData": [("MissionStartRest", {"startMetalRest", "startEnergyRest"})],
    "ScriptChannel": [("ScriptChannelDelay", {"delay"}), ("ScriptChannelWait", {"waiting"}),
                      ("ScriptChannelPiece", {"piece", "axis"})],
}

HEAP_TYPES: list[tuple[str, str]] = [
    ("Order", "Order"),
    ("ApproachRadius", "ApproachRadius"),
    ("RingApproach", "RingApproach"),
    ("PointMarker", "PointMarker"),
    ("PathOrder", "PathOrder"),
    ("AirManeuverOrder", "AirManeuverOrder"),
    ("UnitMotion", "UnitMotion"),
    ("PatrolGoal", "PatrolGoal"),
    ("AiSearchGoal", "AiSearchGoal"),
    ("PackedGoal", "PackedGoal"),
    ("ScriptState", "ScriptState"),
    ("ScriptChannel", "ScriptChannel"),
    ("ScriptPiece", "ScriptPiece"),
    ("PieceTransform", "PieceTransform"),
    ("PlayerAI", "PlayerAI"),
    ("SquadManager", "SquadManager"),
    ("SquadTimer", "SquadTimer"),
    ("AssaultTimer", "AssaultTimer"),
    ("EscortTimer", "EscortTimer"),
    ("SpatialTimer", "SpatialTimer"),
    ("Squad", "Squad"),
    ("UnitResources", "UnitResources"),
    ("MissionConditions", "MissionConditions"),
    ("MissionCondition", "MissionCondition"),
    ("ConditionNumUnits", "ConditionNumUnits"),
    ("ConditionNumLeft", "ConditionNumLeft"),
    ("MissionData", "MissionData"),
    ("WeaponDefData", "WeaponDefData"),
    ("UnitDefData", "UnitDefData"),
]

MASKS: dict[tuple[str, int], tuple[int, str]] = {
    ("ExplodedPiece", 0x28): (0x3F, "bits 6 to 31 are never written; the explosion of a piece copies them from an uninitialised stack header"),
    ("Unit", 0x110): (0xFC3FFF2F, "bit 0x10 is the selection and bits 6 and 7 (selectState) its visit mark, and bit 22 (the build menu rather than the orders) and bits 23 to 25 (its page) the build menu, view state: presentation sets and reads them, and the tick only clears the selection"),
    ("Order", 0x42): (0xFFDFFFFF, "bit 0x200000 is set by the drawing of the weapon coverage of a selected unit and read only there"),
    ("UnitMotion", 0x2E): (0x07, "bits 3 to 7 are never written; the constructor sets mode and flag"),
    ("AiSearchGoal", 0x64): (0x0B, "bits 4 to 7 are never written; bit 2 is unset by the constructor and read only after the unit state sent over the network writes it"),
    ("PackedGoal", 0x27): (0x07, "bits 3 to 7 are never written"),
    ("PieceTransform", 0x28): (0x07, "bits 3 to 15 are never written; the save of the script state saves visible, cached and shaded"),
}

SYNTHETIC: dict[str, str] = {
    "ExplodedPiece": """
        Ref<Unit> unit;
        int index;
        int angVelZ;
        int angVelX;
        int angVelY;
        int vel_x;
        int vel_y;
        int vel_z;
        int ticks;
        int scale;
        unsigned int flags;
        Ref<void> rec;
    """,
    "PieceRec": """
        Object3do* desc;
        char unknown_4[12];
        short angle_10;
        short angle_12;
        short angle_14;
        Vec3 pos;
        Ref<void> verts;
        char unknown_26[2];
        unsigned short flags;
        void* link0;
        void* link1;
        void* link2;
    """,
    "Face": """
        int color;
        int nverts;
        int unknown_8;
        void* vindex;
        void* texFrame;
        unsigned char texKind;
        char unknown_15[3];
        void* texSrc;
        unsigned int flags;
    """,
    "SpotObject": """
        short prev;
        short next;
        void* state;
        Vec3 pos;
        Vec3 vel;
        Rot16 rot;
        unsigned short damage;
        short x;
        short z;
        unsigned short feature;
        unsigned char timer;
        unsigned char flags;
    """,
    "SpotAnim": """
        short prev;
        short next;
        Handle anim;
        Handle shadow;
        char unknown_1c[4];
        Rot16 rot;
        unsigned short damage;
        short x;
        short z;
        unsigned short feature;
        unsigned char timer;
        unsigned char flags;
    """,
}
SYNTHETIC.update({
    "Rec": """
        unsigned char a;
        unsigned char b;
        int flags;
        Ref<Unit> first;
    """,
    "Eye": """
        Ref<Player> player;
        Ref<void> screen;
        short x;
        unsigned char flagA;
        char flagB;
        Ref<char> flagPtr;
        Vec3 pos;
        unsigned int expires;
        int screenPos;
    """,
    "Node": """
        int index;
        short pos_x;
        short pos_y;
        int g;
        int f;
        short penalty;
        short steps;
    """,
    "MovementClass": """
        void* name;
        short footprintX;
        short footprintZ;
        short maxWaterDepth;
        short minWaterDepth;
        unsigned char maxSlope;
        unsigned char badSlope;
        unsigned char maxWaterSlope;
        unsigned char badWaterSlope;
        unsigned int width;
        unsigned int height;
        void* cells;
        unsigned int lastTick;
    """,
    "Pathfinder": """
        Ref<void> pool;
        Ref<void> items;
        int freeHead;
        int used;
        int capacity;
        int count;
        int topPopped;
        void* cells;
        unsigned int width;
        unsigned int height;
        int cellCount;
        void* dirty;
        short start_x;
        short start_y;
        short found_x;
        short found_y;
        int goalX;
        int goalY;
        int probe;
        int range;
        int stepsPerTick;
        int steps;
        int costScale;
        int baseScale;
        Ref<Unit> object;
        Ref<void> path;
        Ref<void> target;
        Ref<MovementClass> owner;
        unsigned char turnCost[8];
        unsigned char stepCost[8];
        unsigned char player;
        Ref<Unit> cursor[10];
        int budget[10];
    """,
})
SYNTHETIC.update({
    "Order": """
        char vptr[4];                 // +0x0
        unsigned char kind;           // +0x4
        unsigned char state;          // +0x5
        unsigned int flags6;          // +0x6
        unsigned int wakeFrame;       // +0xa
        Ref<Unit> unit;                   // +0xe
        char linkVptr[4];             // +0x12
        Ref<Unit> linkOwner;              // +0x16
        Ref<LinkRef> linkNext;            // +0x1a
        Ref<OrderRef> linkValue;          // +0x1e
        Vec3 pos;                     // +0x22
        Point16 start;                // +0x2e
        Point16 cached;               // +0x32
        int arg0;                     // +0x36
        int arg1;                     // +0x3a
        int arg2;                     // +0x3e
        unsigned int flags;           // +0x42
        unsigned int created;         // +0x46
        Ref<OrderRef> next;           // +0x4a
        unsigned int subFlags;        // +0x4e
        Ref<OrderFxRef> attached;        // +0x52
    """,
    "ApproachRadius": """
        char vptr[4];                 // +0x0
        Ref<OrderRef> source;             // +0x4
        Point16 pos;                  // +0x8
        int radius;                   // +0xc
        int radiusSq;                 // +0x10
    """,
    "RingApproach": """
        char vptr[4];                 // +0x0
        Ref<OrderRef> source;             // +0x4
        Point16 pos;                  // +0x8
        int radius2;                  // +0xc
        int radius1;                  // +0x10
        int radius2Sq;                // +0x14
        int radius1Sq;                // +0x18
    """,
    "PointMarker": """
        char vptr[4];                 // +0x0
        Ref<OrderRef> source;             // +0x4
        int x1;                       // +0x8
        int x2;                       // +0xc
        int y1;                       // +0x10
        int y2;                       // +0x14
    """,
    "PathOrder": """
        char vptr[4];                 // +0x0
        Ref<OrderRef> source;             // +0x4
        unsigned short flags;         // +0x8
        short approachRadius;         // +0xa
        short altitude;               // +0xc
        short heading;                // +0xe
        short piece;                  // +0x10
        Ref<Unit> unit;               // +0x12
        char refVptr[4];              // +0x16
        Ref<Unit> refOwner;               // +0x1a
        Ref<LinkRef> refNext;             // +0x1e
        Ref<OrderRef> refValue;           // +0x22
        Vec3 pos;                     // +0x26
        int followOffset;             // +0x32
    """,
    "AirManeuverOrder": """
        char vptr[4];                 // +0x0
        Ref<OrderRef> source;             // +0x4
        unsigned short flags;         // +0x8
        Vec3 target;                  // +0xa
        Vec3 other;                   // +0x16
        short saveOnly22;             // +0x22
        unsigned short heading;       // +0x24
        unsigned short value26;       // +0x26
        Ref<Unit> self;                   // +0x28
    """,
    "UnitMotion": """
        Ref<Iface_0043dd20> obj;     // +0x0
        Ref<MovementClass> movementClass; // +0x4
        Vec3 velocity;                // +0x8
        Vec3 p2;                      // +0x14
        int speed;                    // +0x20
        short turn;                   // +0x24
        int pathLockStamp;            // +0x26
        int lastMoveTick;             // +0x2a
        unsigned char flags;          // +0x2e
    """,
    "PatrolGoal": """
        char vptr[4];                 // +0x0
        Ref<OrderFxRef> target;           // +0x4
        Ref<Unit> owner;                  // +0x8
        char points[12];              // +0xc
        int count;                    // +0x18
    """,
    "AiSearchGoal": """
        char vptr[4];                 // +0x0
        Ref<OrderFxRef> target;           // +0x4
        Ref<Unit> owner;                  // +0x8
        char points[80];              // +0xc
        int count;                    // +0x5c
        unsigned int repathClaimTick; // +0x60
        unsigned char flags;          // +0x64
    """,
    "PackedGoal": """
        char vptr[4];                 // +0x0
        Ref<OrderFxRef> target;           // +0x4
        Ref<Unit> owner;                  // +0x8
        Vec3 pos;                     // +0xc
        Vec3 vel;                     // +0x18
        short heading;                // +0x24
        char field26;                 // +0x26
        unsigned char netDirty;       // +0x27
    """,
    "ScriptState": """
        char vptr[4];                 // +0x0
        int scale;                    // +0x4
        char* table;                  // +0x8
        int checksum;                 // +0xc
        char* statics;                // +0x10
        char* pieces;                 // +0x14
        int changed;                  // +0x18
        char channels[0x520];         // +0x1c
        int activeCount;              // +0x53c
        char* state;                  // +0x540
    """,
    "ScriptChannel": """
        unsigned int state;           // +0x0
        int pc;                       // +0x4
        int sp;                       // +0x8
        int delay;                    // +0xc
        int piece;                    // +0x10
        int axis;                     // +0x14
        int waiting;                  // +0x18
        int signal;                   // +0x1c
        Ref<char> callback;               // +0x20
        char stack[0x80];             // +0x24
    """,
    "ScriptPiece": """
        int active;                   // +0x0
        int move[3];                  // +0x4
        int moveSpeed[3];             // +0x10
        int turn[3];                  // +0x1c
        int turnSpeed[3];             // +0x28
        int spin[3];                  // +0x34
        int acceleration[3];          // +0x40
    """,
    "PieceTransform": """
        int object;                   // +0x0
        int translation[3];           // +0x4
        unsigned short rotation[3];   // +0x10
        Vec3 pos;                     // +0x16
        int* sfxOffset;               // +0x22
        short value;                  // +0x26
        unsigned short flags;         // +0x28
        char rest[12];                // +0x2a
    """,
})
SYNTHETIC.update({
    "PlayerAI": """
        Ref<Player> owner;                // +0x0
        unsigned char index;          // +0x4
        char visible[16];             // +0x5
        char known[16];               // +0x15
        char factories[16];           // +0x25
        Vec3 centre;                  // +0x35
        Vec3 pos_41;                  // +0x41
        char cells[16];               // +0x4d
        Point16 center;               // +0x5d
        int centerPad;                // +0x61
        char vec_65[16];              // +0x65
        int builders;                 // +0x75
        int hasSpecial;               // +0x79
        char counts[16];              // +0x7d
        char vec_8d[16];              // +0x8d
        char weights[16];             // +0x9d
        char vec_ad[16];              // +0xad
        char vec_bd[16];              // +0xbd
        char values[16];              // +0xcd
        char locked[16];              // +0xdd
        unsigned int lastTick;        // +0xed
        Point16 spacing0;             // +0xf1
        Point16 offset0;              // +0xf5
        int margin0;                  // +0xf9
        Point16 spacing1;             // +0xfd
        Point16 offset1;              // +0x101
        int margin1;                  // +0x105
        int searchRadius;             // +0x109
    """,
    "SquadManager": """
        Ref<Player> player;               // +0x0
        unsigned char index;          // +0x4
        int countdown;                // +0x5
        int unused_9;                 // +0x9
        int nextAction;               // +0xd
        char timers[0x28];            // +0x11
        Ref<Unit> cursor;                 // +0x39
    """,
    "SquadTimer": """
        char vptr[4];                 // +0x0
        char manager[4];              // +0x4
        char group[4];                // +0x8
        int next;                     // +0xc
        unsigned int player;          // +0x10
    """,
    "AssaultTimer": """
        char vptr[4];                 // +0x0
        char manager[4];              // +0x4
        char group[4];                // +0x8
        int next;                     // +0xc
        unsigned int player;          // +0x10
        int minimum;                  // +0x14
        int maximum;                  // +0x18
        int limit;                    // +0x1c
        int kind;                     // +0x20
        int attacking;                // +0x24
    """,
    "EscortTimer": """
        char vptr[4];                 // +0x0
        char manager[4];              // +0x4
        char group[4];                // +0x8
        int next;                     // +0xc
        unsigned int player;          // +0x10
        int other;                    // +0x14
    """,
    "SpatialTimer": """
        char vptr[4];                 // +0x0
        char manager[4];              // +0x4
        char group[4];                // +0x8
        int next;                     // +0xc
        unsigned int player;          // +0x10
        Vec3 best;                    // +0x14
        Vec3 probe;                   // +0x20
        Vec3 step;                    // +0x2c
        int bestRating;               // +0x38
    """,
    "Squad": """
        Ref<Player> owner;                // +0x0
        int index;                    // +0x4
        int field_8;                  // +0x8
        int field_c;                  // +0xc
        char items[16];               // +0x10
    """,
    "UnitResources": """
        float energyMake;             // +0x0
        float energyUse;              // +0x4
        float energyUsePaid;          // +0x8
        float energyStall;            // +0xc
        float energyMakePrev;         // +0x10
        float energyUsePrev;          // +0x14
        float metalMake;              // +0x18
        float metalUse;               // +0x1c
        float metalUsePaid;           // +0x20
        float metalStall;             // +0x24
        float metalMakePrev;          // +0x28
        float metalUsePrev;           // +0x2c
        Ref<Player> player;           // +0x30
    """,
    "MissionConditions": """
        char victory[0x40];           // +0x0
        int victoryCount;             // +0x40
        char defeat[0x40];            // +0x44
        int defeatCount;              // +0x84
        int active;                   // +0x88
    """,
    "MissionCondition": """
        char vptr[4];                 // +0x0
        int satisfied;                // +0x4
        int celebrated;               // +0x8
    """,
    "ConditionNumUnits": """
        char head[0x10];              // +0x0
        int numUnits;                 // +0x10
    """,
    "ConditionNumLeft": """
        char head[0x2c];              // +0x0
        int numLeftToKill;            // +0x2c
    """,
    "MissionData": """
        int type;                     // +0x0
        char text[0xd28];             // +0x4
        int multi;                    // +0xd2c
        int threshold;                // +0xd30
        int minWindSpeed;             // +0xd34
        int maxWindSpeed;             // +0xd38
        int gravity;                  // +0xd3c
        float tidalStrength;          // +0xd40
        int lavaWorld;                // +0xd44
        int noSeaLevelTrigger;        // +0xd48
        int waterDoesDamage;          // +0xd4c
        int waterDamage;              // +0xd50
        float killMul;                // +0xd54
        float timeMul;                // +0xd58
        float startMetal[2];          // +0xd5c
        char startMetalRest[32];      // +0xd64
        float startEnergy[2];         // +0xd84
        char startEnergyRest[32];     // +0xd8c
        char* units;                  // +0xdac
        int unitCount;                // +0xdb0
        char* rules;                  // +0xdb4
        int ruleCount;                // +0xdb8
        char* features;               // +0xdbc
        int featureCount;             // +0xdc0
        char tail[0x100];             // +0xdc4
    """,
    "WeaponDefData": """
        char name[0x20];              // +0x0
        char description[0x40];       // +0x20
        char* fire;                   // +0x60
        char* table;                  // +0x64
        int speed;                    // +0x68
        int startSpeed;               // +0x6c
        int acceleration;             // +0x70
        char* model;                  // +0x74
        char* explosionSeq;           // +0x78
        char* splash;                 // +0x7c
        char modelName[0x40];         // +0x80
        float energyPerShot;          // +0xc0
        float metalPerShot;           // +0xc4
        float pitch;                  // +0xc8
        int shakeMagnitude;           // +0xcc
        int shakeDuration;            // +0xd0
        unsigned short damage;        // +0xd4
        unsigned short areaOfEffect;  // +0xd6
        float edgeDamage;             // +0xd8
        int range;                    // +0xdc
        int coverage;                 // +0xe0
        unsigned short reloadTime;    // +0xe4
        unsigned short lifetime;      // +0xe6
        unsigned short turnRate;      // +0xe8
        unsigned short burst;         // +0xea
        unsigned short burstRate;     // +0xec
        unsigned short spread;        // +0xee
        unsigned short duration;      // +0xf0
        unsigned short lifeRand;      // +0xf2
        unsigned short sound;         // +0xf4
        unsigned short soundHit;      // +0xf6
        unsigned short soundWater;    // +0xf8
        unsigned short smokeRate;     // +0xfa
        unsigned short flightTime;    // +0xfc
        unsigned short holdTime;      // +0xfe
        char pad100[4];               // +0x100
        short accuracy;               // +0x104
        unsigned short tolerance;     // +0x106
        unsigned short pitchTolerance; // +0x108
        unsigned char index;          // +0x10a
        unsigned char fireStarter;    // +0x10b
        unsigned char shotKind;       // +0x10c
        unsigned char colour;         // +0x10d
        unsigned char colour2;        // +0x10e
        char pad10f[2];               // +0x10f
        unsigned int flags;           // +0x111
    """,
    "UnitDefData": """
        char name[0x20];              // +0x0
        char unitname[0x20];          // +0x20
        char description[0x40];       // +0x40
        char objectname[0x20];        // +0x80
        char side[0x1e];              // +0xa0
        char aiWeight[0x40];          // +0xbe
        char aiLimit[0x40];           // +0xfe
        unsigned int fbiChecksum;     // +0x13e
        int scriptChecksum;           // +0x142
        int weaponHashXor;            // +0x146
        short footprintx;             // +0x14a
        short footprintz;             // +0x14c
        char* yardmap;                // +0x14e
        int count;                    // +0x152
        char* ids;                    // +0x156
        int maxThisUnit;              // +0x15a
        int modelBox[9];              // +0x15e
        int radius;                   // +0x182
        float energyCost;             // +0x186
        float metalCost;              // +0x18a
        char* data;                   // +0x18e
        int maxvelocity;              // +0x192
        int maxslopevelocity;         // +0x196
        int brakerate;                // +0x19a
        int acceleration;             // +0x19e
        int bankscale;                // +0x1a2
        int pitchscale;               // +0x1a6
        int damagemodifier;           // +0x1aa
        int moverate1;                // +0x1ae
        int moverate2;                // +0x1b2
        Ref<MovementClass> movementclass; // +0x1b6
        short turnrate;               // +0x1ba
        short corpse;                 // +0x1bc
        short maxwaterdepth;          // +0x1be
        short minwaterdepth;          // +0x1c0
        float energymake;             // +0x1c2
        float energyuse;              // +0x1c6
        float metalmake;              // +0x1ca
        float extractsMetal;          // +0x1ce
        float windgenerator;          // +0x1d2
        float tidalgenerator;         // +0x1d6
        float cloakcost;              // +0x1da
        float cloakcostmoving;        // +0x1de
        float energystorage;          // +0x1e2
        float metalstorage;           // +0x1e6
        int buildtime;                // +0x1ea
        Ref<WeaponDef> weapons[3];        // +0x1ee
        unsigned int maxHealth;       // +0x1fa
        unsigned short buildRate;     // +0x1fe
        short healtime;               // +0x200
        short range;                  // +0x202
        short radardistance;          // +0x204
        short sonardistance;          // +0x206
        short mincloakdistance;       // +0x208
        short radardistancejam;       // +0x20a
        short sonardistancejam;       // +0x20c
        short soundcategory;          // +0x20e
        short buildangle;             // +0x210
        unsigned short buildRange;    // +0x212
        short maneuverleashlength;    // +0x214
        unsigned short attackrunlength; // +0x216
        short kamikazedistance;       // +0x218
        short sortbias;               // +0x21a
        short altitude;               // +0x21c
        unsigned short id;            // +0x21e
        Ref<WeaponDef> explodeas;         // +0x220
        Ref<WeaponDef> selfdestructas;    // +0x224
        unsigned char maxslope;       // +0x228
        unsigned char maxwaterslope;  // +0x229
        unsigned char capacity;       // +0x22a
        char transportcapacity;       // +0x22b
        unsigned char draft;          // +0x22c
        unsigned char makesMetal;     // +0x22d
        unsigned char buildMenuPageCount; // +0x22e
        unsigned char mobile;         // +0x22f
        char defaultmissiontype;      // +0x230
        Ref<UnitTypeSet> weaponCategories[3]; // +0x231
        Ref<UnitTypeSet> categories;      // +0x23d
        unsigned int flags1;          // +0x241
        unsigned int flags2;          // +0x245
    """,
})
SYNTHETIC_SIZES: dict[str, int] = {
    "PlayerAI": 0x10D, "SquadManager": 0x3D, "SquadTimer": 0x14, "AssaultTimer": 0x28, "EscortTimer": 0x18,
    "SpatialTimer": 0x3C, "Squad": 0x20, "UnitResources": 0x34, "MissionConditions": 0x8C,
    "MissionCondition": 0xC, "ConditionNumUnits": 0x14, "ConditionNumLeft": 0x30, "MissionData": 0xEC4,
    "WeaponDefData": 0x115, "UnitDefData": 0x249,
    "Order": 0x56, "ApproachRadius": 0x14, "RingApproach": 0x1C, "PointMarker": 0x18, "PathOrder": 0x36,
    "AirManeuverOrder": 0x2C, "UnitMotion": 0x2F, "PatrolGoal": 0x1C, "AiSearchGoal": 0x65, "PackedGoal": 0x28,
    "ScriptState": 0x544, "ScriptChannel": 0xA4, "ScriptPiece": 0x4C, "PieceTransform": 0x36,
    "ExplodedPiece": 0x30, "PieceRec": 0x36, "Face": 0x20, "SpotObject": 0x30, "SpotAnim": 0x30,
    "Rec": 0xA, "Eye": 0x24, "Node": 0x14, "MovementClass": 0x20, "Pathfinder": 0xC9,
}

TYPE_ORDER: list[tuple[str, str]] = [
    ("Unit", "Unit"),
    ("Projectile", "Projectile"),
    ("Player", "Player"),
    ("Debris", "Debris"),
    ("Object3do", "Piece"),
    ("ExplodedPiece", "ExplodedPiece"),
    ("PieceRec", "PieceRec"),
    ("Face", "Face"),
    ("SpotObject", "SpotObject"),
    ("SpotAnim", "SpotAnim"),
    ("Rec", "Rec"),
    ("Eye", "Eye"),
    ("Node", "Node"),
    ("MovementClass", "MoveClass"),
]

GAME_SCALARS: list[tuple[str, int, int, str | None, int]] = [
    ("numPlayers", 0x2A3C, 2, None, 0),
    ("localPlayer", 0x2A42, 1, None, 0),
    ("playerIndex", 0x2A43, 1, None, 0),
    ("netGameFlags", 0x2A44, 2, None, 0),
    ("spotFeatureUnit", 0x1420F, 4, "UNIT", 0),
    ("spotUsedHead", 0x14213, 4, None, 0),
    ("spotRestHead", 0x14217, 4, None, 0),
    ("spotFreeHead", 0x1421B, 4, None, 0),
    ("spotField_1421f", 0x1421F, 4, "HEAP", 0),
    ("scanIndex", 0x14257, 4, None, 0),
    ("mapFlags", 0x14281, 2, None, 0xFFF7),
    ("endGameFlags", 0x3923B, 2, None, 0xFFFC),
    ("uiOptionFlags", 0x37F2F, 2, None, 0x788),
]

SCALAR_GLOBALS: list[tuple[str, str, int, str | None]] = [
    ("economyPacketTick", "g_economyPacketTick", 4, None),
]

PATH_GLOBALS: list[tuple[str, str, int, str | None]] = [
    ("playerTickLoad", "g_playerTickLoad", 40, None),
    ("playerBudgetCap", "g_playerBudgetCap", 40, None),
    ("budgetRefreshCounter", "g_budgetRefreshCounter", 4, None),
]

RESULTS_SECTION = 32
RESULT_POINTS = 64
PACKETS_SECTION = 35
PACKET_FIELDS: list[tuple[str, int, str, str | None]] = [
    ("type", 4, "scalar", None),
    ("subtype", 4, "scalar", None),
    ("from", 4, "scalar", None),
    ("to", 4, "scalar", None),
    ("amount", 4, "scalar", None),
]
INTERFACES = ROOT / "interfaces"
EVENT_REF_NAMES = ("unit", "target", "source", "attacker", "builder")
EVENT_HANDLE_NAMES = ("state", "order", "ref")
EVENT_FLATTENED = ("PlayersOwnershipRecord",)
EVENT_OUTCOME_OFFSET = "TRACE_EVENT_OUTCOME"
SCALAR_TYPES = {"int": 4, "unsigned int": 4, "unsigned": 4, "float": 4, "EconUnit": 4, "EconType": 4,
                "PathUnit": 4, "PathHandle": 4, "char": 1, "unsigned char": 1}
UNIT_TYPES = ("unsigned int", "EconUnit", "PathUnit")


class EventModule:
    """One event section: where it is dumped, which header and enums name its kinds, and each kind's payload."""

    def __init__(self, key, section, c_name, header_file, header, enums, payloads, outcome=True, handles=(), size_header=None):
        self.key, self.section, self.c_name = key, section, c_name
        self.handles = handles
        self.header_file, self.header, self.enums = header_file, header, enums
        self.payloads, self.outcome, self.size_header = payloads, outcome, size_header


EVENT_MODULES = [
    EventModule("economy", 33, "Economy", "economy.h", "EconomyEventHeader",
                ["EconomyEventKind", "EconomyEffectKind"],
                {"ECONOMY_RESET": None, "ECONOMY_LOAD": "EconomyLoad", "ECONOMY_REQUEST": "EconomyRequest",
                 "ECONOMY_SPEND": "EconomySpend", "ECONOMY_INCOME": "EconomyIncome",
                 "ECONOMY_EFFECT_CLOAK": "EconomyCloak", "ECONOMY_EFFECT_EXTRACTOR": "EconomyExtractor",
                 "ECONOMY_EFFECT_SHARE": "EconomyShare"}),
    EventModule("features", 36, "Features", "features.h", "FeaturesEventHeader",
                ["FeaturesEventKind", "FeaturesEffectKind"],
                {"FEATURES_PLACE": "FeaturesPlace", "FEATURES_REMOVE": "FeaturesRemove",
                 "FEATURES_DAMAGE": "FeaturesDamage", "FEATURES_RECLAIM": "FeaturesReclaim", "FEATURES_REMOVE_ALL": None,
                 "FEATURES_EFFECT_FREE_STATE": "FeaturesFreeState", "FEATURES_EFFECT_INIT_STATE": "FeaturesInitState",
                 "FEATURES_EFFECT_PASS_MAPS": "FeaturesPassMaps",
                 "FEATURES_EFFECT_AREA_DAMAGE": "FeaturesAreaDamage"}),
    EventModule("windMeteors", 37, "WindMeteors", "wind_meteors.h", "WindMeteorsEventHeader",
                ["WindMeteorsEventKind", "WindMeteorsEffectKind"],
                {"WIND_METEORS_ENABLE": None, "WIND_METEORS_DISABLE": None, "WIND_METEORS_PARAMS": "WindMeteorsParams",
                 "WIND_METEORS_START": None, "WIND_METEORS_LIMITS": "WindMeteorsLimits", "WIND_METEORS_RESET": None,
                 "WIND_METEORS_EFFECT_SPAWN": "WindMeteorsSpawn"}, outcome=False),
    EventModule("targeting", 38, "Targeting", "targeting.h", "TargetingEventHeader",
                ["TargetingEventKind", "TargetingEffectKind"],
                {"TARGETING_SET_UNIT": "TargetingSetUnit", "TARGETING_SET_POS": "TargetingSetPos",
                 "TARGETING_CLEAR": None, "TARGETING_RESET": None, "TARGETING_LOAD": "TargetingLoad",
                 "TARGETING_EFFECT_CLEARED": None}),
    EventModule("los_radar", 39, "LosRadar", "los_radar.h", "LosRadarEventHeader", ["LosRadarEventKind"],
                {"LOS_RADAR_UPDATE_UNIT": "LosRadarUnit", "LOS_RADAR_REMOVE_UNIT": "LosRadarUnit",
                 "LOS_RADAR_REVEAL_UNIT": "LosRadarUnit", "LOS_RADAR_ADD_EYEBALL": "LosRadarAddEyeball",
                 "LOS_RADAR_CELL_HEIGHTS": "LosRadarCellHeights", "LOS_RADAR_RECALCULATE": "LosRadarRecalculate",
                 "LOS_RADAR_SHARE_MAPPING": "LosRadarSharePlayer", "LOS_RADAR_SHARE_RADAR": "LosRadarSharePlayer",
                 "LOS_RADAR_SHARE_MAP": "LosRadarShareMap", "LOS_RADAR_SIGHT_RESET": "LosRadarUnit",
                 "LOS_RADAR_SIGHT_LOAD": "LosRadarSightLoad", "LOS_RADAR_SET_MODE": "LosRadarSetMode"}, size_header="los_radar_event_size.h"),
    EventModule("map", 40, "Map", "map.h", "MapEventHeader", ["MapEventKind", "MapEffectKind"],
                {"MAP_ADD_UNIT": None, "MAP_REMOVE_UNIT": None, "MAP_CLEAR_UNIT": None, "MAP_RECLAIM_FOOTPRINT": None,
                 "MAP_SET_YARD": "MapSetYard", "MAP_BUCKET_UNLINK": None, "MAP_BUCKET_PREPEND": None,
                 "MAP_PASS_MAPS": "MapPassMaps", "MAP_LOAD_PATH_LOCK_STAMP": "MapPathLockStamp",
                 "MAP_SET_SEA_LEVEL": "MapSetSeaLevel", "MAP_SET_EDGE": "MapSetEdge",
                 "MAP_EFFECT_CELLS_CHANGED": "MapCellsChanged"}, size_header="map_event_size.h"),
    EventModule("playersEvents", 41, "Players", "players.h", "PlayersEventHeader",
                ["PlayersEventKind", "PlayersEffectKind"],
                {"PLAYERS_GIVE_UNIT": "PlayersGiveUnit", "PLAYERS_KILL_UNITS": "PlayersKillUnits",
                 "PLAYERS_UNIT_CREATED": None, "PLAYERS_UNIT_DIED": None, "PLAYERS_TRANSFER": "PlayersTransfer", "PLAYERS_SET_STORE": "PlayersSetStore",
                 "PLAYERS_SET_TYPE": "PlayersSetType", "PLAYERS_END_GAME": "PlayersEndGame",
                 "PLAYERS_DEACTIVATE_CONDITIONS": None, "PLAYERS_SET_CHEATS": "PlayersSetCheats",
                 "PLAYERS_LEAVE_GAME": None, "PLAYERS_SET_CONTROL": "PlayersSetPlayer", "PLAYERS_SET_VIEW": "PlayersSetPlayer",
                 "PLAYERS_COMPACT_RANKS": None, "PLAYERS_SET_WATCHING": "PlayersSetWatching",
                 "PLAYERS_EFFECT_KILL_UNIT": "PlayersKillUnit", "PLAYERS_EFFECT_SEND_UNIT": "PlayersSendUnit",
                 "PLAYERS_EFFECT_CAPTURE_UNIT": "PlayersCaptureUnit"}, size_header="players_event_size.h"),
    EventModule("aiEvents", 42, "Ai", "ai.h", "AiEventHeader", ["AiEventKind", "AiEffectKind"],
                {"AI_REACT_TO_ATTACK": "AiReactToAttack", "AI_SET_SQUAD": "AiSetSquad", "AI_PLAN": "AiPlan",
                 "AI_WEIGHT": "AiWeight", "AI_LIMIT": "AiLimit", "AI_RELOAD_PROFILES": None, "AI_EFFECT_ADD_ORDER": "AiAddOrder",
                 "AI_EFFECT_QUEUE_BUILD": "AiQueueBuild", "AI_EFFECT_STOP": "AiStop",
                 "AI_EFFECT_ACTIVATE": "AiActivate", "AI_EFFECT_SET_STATES": "AiSetStates"}, size_header="ai_event_size.h"),
    EventModule("weaponsEvents", 47, "Weapons", "weapons.h", "WeaponsEventHeader",
                ["WeaponsDamageEventKind", "WeaponsDamageEffectKind", "WeaponsEventKind", "WeaponsEffectKind"],
                {"WEAPONS_DAMAGE": "WeaponsDamage", "WEAPONS_REMOTE_DAMAGE": "WeaponsDamage",
                 "WEAPONS_DETONATE": "WeaponsDetonate", "WEAPONS_RELEASE": "WeaponsRelease",
                 "WEAPONS_CLAIM": "WeaponsClaim", "WEAPONS_INIT_SLOTS": None, "WEAPONS_REMOVE_PROJECTILES": None,
                 "WEAPONS_AIM_DONE": "WeaponsAimDone", "WEAPONS_EXPLODE_PIECE": "WeaponsExplodePiece",
                 "WEAPONS_AREA_DAMAGE": "WeaponsAreaDamage", "WEAPONS_SPAWN": "WeaponsSpawn",
                 "WEAPONS_SET_STOCKPILES": "WeaponsSetStockpiles", "WEAPONS_ADD_STOCKPILE": "WeaponsAddStockpile",
                 "WEAPONS_EFFECT_ATTACKED": "WeaponsAttacked", "WEAPONS_EFFECT_HIT": "WeaponsHit",
                 "WEAPONS_EFFECT_MARK_DAMAGED": None, "WEAPONS_EFFECT_DAMAGE_RECORD": "WeaponsDamageRecord",
                 "WEAPONS_EFFECT_HEALTH": "WeaponsHealth", "WEAPONS_EFFECT_PARALYZE": "WeaponsParalyze",
                 "WEAPONS_EFFECT_START_SCRIPT": "WeaponsStartScript", "WEAPONS_EFFECT_DETACH_PIECE": "WeaponsDetachPiece",
                 "WEAPONS_EFFECT_SHOT_FIRED": None, "WEAPONS_EFFECT_BUSY": "WeaponsBusy",
                 "WEAPONS_EFFECT_COMMAND_SHOT_FIRED": None, "WEAPONS_EFFECT_OUT_OF_REACH": None},
                size_header="weapons_event_size.h"),
    EventModule("ordersEvents", 48, "Orders", "orders.h", "OrdersEventHeader",
                ["OrdersEventKind", "OrdersEffectKind"],
                {"ORDERS_ADD": "OrdersAdd", "ORDERS_QUEUE_BUILD": "OrdersQueueBuild", "ORDERS_STOP": "OrdersStop",
                 "ORDERS_BE_CARRIED": None, "ORDERS_STATUS_FLAGS": "OrdersStatusFlags",
                 "ORDERS_ATTACKED": "OrdersAttacked", "ORDERS_PARALYZE": "OrdersParalyze",
                 "ORDERS_COMMAND": "OrdersAdd", "ORDERS_CANCEL": "OrdersCancel",
                 "ORDERS_GROUP_COMMAND": "OrdersGroupCommand", "ORDERS_GROUP_BUILD": "OrdersGroupCommand",
                 "ORDERS_EFFECT_SET_STATE_BITS": "OrdersSetStateBits", "ORDERS_EFFECT_SET_POSITION": "OrdersSetPosition",
                 "ORDERS_EFFECT_ATTACH_TO_PIECE": "OrdersAttachToPiece",
                 "ORDERS_EFFECT_FINISH_CONSTRUCTION": "OrdersFinishConstruction",
                 "ORDERS_EFFECT_BUILD_DECAY": "OrdersBuildDecay", "ORDERS_EFFECT_REPAIR": "OrdersRepair",
                 "ORDERS_EFFECT_UNLINK": "OrdersUnlink", "ORDERS_EFFECT_START_SCRIPT": "OrdersStartScript",
                 "ORDERS_EFFECT_BUSY": "OrdersBusy", "ORDERS_EFFECT_SET_FLAGS": "OrdersSetFlags",
                 "ORDERS_EFFECT_CLEAR_NET_DIRTY": "OrdersClearNetDirty", "ORDERS_EFFECT_SET_STANCE": "OrdersSetStance",
                 "ORDERS_EFFECT_SET_ANGLES": "OrdersSetAngles",
                 "ORDERS_EFFECT_SET_BUILD_STATE": "OrdersSetBuildState"},
                size_header="orders_event_size.h"),
    EventModule("movementEvents", 49, "Movement", "movement.h", "MovementEventHeader",
                ["MovementEventKind", "MovementEffectKind"],
                {"MOVEMENT_NEW": None, "MOVEMENT_DESTROY": None, "MOVEMENT_LOAD": "MovementLoadState",
                 "MOVEMENT_SET_MODE": "MovementSetMode", "MOVEMENT_SET_SPEED": "MovementSetSpeed",
                 "MOVEMENT_SET_TARGET": "MovementTarget",
                 "MOVEMENT_DESTROY_TARGET": "MovementTarget", "MOVEMENT_SET_FLIGHT_MODE": "MovementSetMode",
                 "MOVEMENT_SET_ALTITUDE": "MovementTargetValue", "MOVEMENT_SET_APPROACH_RADIUS": "MovementTargetValue",
                 "MOVEMENT_SET_HEADING": "MovementTargetValue",
                 "MOVEMENT_EFFECT_ORDER_FLAGS": "MovementOrderFlags", "MOVEMENT_EFFECT_TURN": "MovementTurn",
                 "MOVEMENT_EFFECT_TILT": "MovementTilt", "MOVEMENT_EFFECT_ANGLES": "MovementAngles",
                 "MOVEMENT_EFFECT_MOVE": "MovementMove", "MOVEMENT_EFFECT_MOVED": "MovementMoved",
                 "MOVEMENT_EFFECT_CHANGE_CELL": "MovementChangeCell", "MOVEMENT_EFFECT_MOVE_RATE": "MovementMoveRate",
                 "MOVEMENT_EFFECT_SET_POSITION": "MovementSetPosition",
                 "MOVEMENT_EFFECT_SET_STATE_BITS": "MovementSetStateBits",
                 "MOVEMENT_EFFECT_SFX_OCCUPY": None, "MOVEMENT_EFFECT_START_SCRIPT": "MovementStartScript"},
                handles=("target",), size_header="movement_event_size.h"),
    EventModule("unitsEvents", 50, "Units", "units.h", "UnitsEventHeader",
                ["UnitsEventKind"],
                {"UNITS_SET_STATE_BITS": "UnitsSetStateBits", "UNITS_SET_FLAGS": "UnitsSetFlags",
                 "UNITS_SET_NET_DIRTY": "UnitsSetNetDirty", "UNITS_SET_WORK_TIME": "UnitsSetWorkTime",
                 "UNITS_SET_POSITION": "UnitsSetPosition", "UNITS_ATTACH_TO_PIECE": "UnitsAttachToPiece",
                 "UNITS_FINISH_CONSTRUCTION": "UnitsFinishConstruction", "UNITS_BUILD_DECAY": "UnitsBuildDecay",
                 "UNITS_REPAIR": "UnitsRepair", "UNITS_UNLINK": "UnitsUnlink", "UNITS_SET_STANCE": "UnitsSetStance",
                 "UNITS_SET_ANGLES": "UnitsSetAngles", "UNITS_SET_BUILD_STATE": "UnitsSetBuildState",
                 "UNITS_TURN": "UnitsTurn", "UNITS_MOVE": "UnitsMove", "UNITS_CHANGE_CELL": "UnitsChangeCell",
                 "UNITS_SET_MOVED": "UnitsSetMoved", "UNITS_SFX_OCCUPY": None, "UNITS_SCRIPT_VALUE": "UnitsScriptValue",
                 "UNITS_NOTIFY_REFS": "UnitsNotifyRefs", "UNITS_ATTACKED_SPEECH": None, "UNITS_MARK_DAMAGED": None,
                 "UNITS_DAMAGE_RECORD": "UnitsDamageRecord", "UNITS_SET_HEALTH": "UnitsSetHealth",
                 "UNITS_KILL": "UnitsKill", "UNITS_SEND": "UnitsSend", "UNITS_CAPTURE": "UnitsCapture",
                 "UNITS_CREATE": "UnitsCreate", "UNITS_KILL_ALL": None, "UNITS_RELOAD_TYPE": "UnitsReloadType",
                 "UNITS_FORGET_ATTACKER": None},
                size_header="units_event_size.h"),
    EventModule("scriptsEvents", 51, "Scripts", "scripts.h", "ScriptsEventHeader",
                ["ScriptsEventKind"],
                {"SCRIPTS_START": "ScriptsStart", "SCRIPTS_DETACH_PIECE": "ScriptsDetachPiece",
                 "SCRIPTS_FREE_STATE": "ScriptsState", "SCRIPTS_INIT_STATE": "ScriptsState"},
                handles=("callback",), size_header="scripts_event_size.h"),
]


def is_unit_ref(ctype, name):
    """Whether a payload field holds a unit as its block offset, by the one list both schemas read."""
    return name in EVENT_REF_NAMES and ctype in UNIT_TYPES


def module_of_header(header_file):
    """The event module whose kinds interfaces/<header_file> declares."""
    for module in EVENT_MODULES:
        if module.header_file == header_file:
            return module
    raise ValueError("no event module declares its kinds in %s" % header_file)


def interface_text(module):
    text = (INTERFACES / module.header_file).read_text(encoding="latin-1")
    return re.sub(r"//[^\n]*", "", text)


def parse_struct(text, name):
    """The members of a plain-data struct as (type, name, count) in order, or None when text has none."""
    m = re.search(r"\bstruct %s \{([^{}]*)\};" % re.escape(name), text)
    if not m:
        return None
    members = []
    for line in m.group(1).split(";"):
        line = line.strip()
        if not line:
            continue
        d = re.fullmatch(r"(.+?)\s+(\w+)(?:\[(\d+)\])?", line)
        if not d:
            raise ValueError("cannot parse %r in struct %s" % (line, name))
        members.append((d.group(1), d.group(2), int(d.group(3) or 1) if d.group(3) else 0))
    return members


def struct_size(text, name):
    total = 0
    for ctype, _, count in parse_struct(text, name):
        each = SCALAR_TYPES[ctype] if ctype in SCALAR_TYPES else struct_size(text, ctype)
        total += each * (count or 1)
    return total


def event_fields(module, text, struct, prefix="", cprefix="", first=True):
    """The fields of one payload (or header) as (name, size, kind, target, C member expression), in order."""
    out = []
    for ctype, name, count in parse_struct(text, struct):
        if first and name == "h" and ctype == module.header:
            out += event_fields(module, text, ctype, prefix, cprefix + "h.", False)
        elif ctype in EVENT_FLATTENED:
            out += event_fields(module, text, ctype, prefix + name + ".", cprefix + name + ".", False)
        elif ctype in SCALAR_TYPES and not count:
            kind, target = "scalar", None
            if name in module.handles:
                kind = "handle"
            elif is_unit_ref(ctype, name):
                kind, target = "ref", "unit"
            elif name in EVENT_HANDLE_NAMES:
                kind = "handle"
            out.append((prefix + name, SCALAR_TYPES[ctype], kind, target, cprefix + name))
        else:
            each = SCALAR_TYPES[ctype] if ctype in SCALAR_TYPES else struct_size(text, ctype)
            out.append((prefix + name, each * (count or 1), "bytes", None, cprefix + name))
        first = False
    return out


def event_kinds(module):
    """Per kind value: (enum name, payload struct, size, fields), from the interface header and the module's table."""
    text = interface_text(module)
    kinds = {}
    for enum in module.enums:
        m = re.search(r"\benum %s \{([^{}]*)\};" % enum, text)
        if not m:
            raise ValueError("%s has no enum %s" % (module.header_file, enum))
        for member in m.group(1).split(","):
            name, value = [part.strip() for part in member.split("=")]
            if name not in module.payloads:
                raise ValueError("no payload for %s" % name)
            struct = module.payloads[name] or module.header
            fields = event_fields(module, text, struct)
            if module.outcome:
                fields.append(("outcome", 4, "scalar", None, EVENT_OUTCOME_OFFSET))
            kinds[int(value)] = (name, struct, struct_size(text, struct), fields)
    unused = set(module.payloads) - {k[0] for k in kinds.values()}
    if unused:
        raise ValueError("payloads for kinds the header lacks: %s" % sorted(unused))
    return dict(sorted(kinds.items()))


RESULT_FIELDS: list[tuple[str, int, str, str | None]] = [
    ("kind", 4, "scalar", None),
    ("status", 4, "scalar", None),
    ("unit", 4, "ref", "unit"),
    ("tick", 4, "scalar", None),
    ("count", 4, "scalar", None),
    ("points", 4, "bytes", None),
]

WIND_FIELDS: list[tuple[str, str]] = [
    ("windCounter", "unsigned int"), ("windSpeedDenominator", "int"), ("windX", "int"),
    ("windY", "int"), ("windZ", "int"), ("windDirection", "unsigned short"),
    ("windSpeed", "int"), ("windStrength", "float"), ("windEnabled", "int"),
    ("windSpeedMin", "int"), ("windSpeedMax", "int"),
]

METEOR_GLOBALS: list[tuple[str, str, int, str | None]] = [
    ("nextStrikeTime", "g_meteorNextStrikeTime", 4, None),
    ("weaponName", "g_meteorWeaponName", 32, None),
    ("spawnMagnitude", "g_meteorSpawnMagnitude", 4, None),
    ("spawnInterval", "g_meteorSpawnInterval", 4, None),
    ("active", "g_meteorActive", 4, None),
    ("strikeEndTime", "g_meteorStrikeEndTime", 4, None),
    ("origin", "g_meteorOrigin", 4, None),
    ("showerDuration", "g_meteorShowerDuration", 4, None),
    ("weapon", "g_meteorWeapon", 4, "WEAPONDEF"),
    ("enabled", "g_meteorsEnabled", 4, None),
    ("nextHitTime", "g_meteorNextHitTime", 4, None),
    ("target", "g_meteorTarget", 4, None),
    ("scheduleGap", "g_meteorScheduleGap", 4, None),
]
REF_GLOBALS = REF_FIELDS
GLOBAL_DECLS: dict[str, str] = {}
METEOR_DECLS: dict[str, str] = {
    "g_meteorWeaponName": "char g_meteorWeaponName[32]",
    "g_meteorOrigin": "Point16 g_meteorOrigin",
    "g_meteorTarget": "Point16 g_meteorTarget",
    "g_meteorWeapon": "WeaponDef* g_meteorWeapon",
}


class Schema:
    def __init__(self):
        self.text = "\n".join(p.read_text(encoding="latin-1") for p in LAYOUT_HEADERS)
        self.cache = {}
        self.errors = []

    def struct_source(self, name):
        m = re.search(r"^(?:struct|class|union) %s \{[^\n]*\n(.*?)^\};" % re.escape(name),
                      self.text, re.S | re.M)
        if not m:
            raise KeyError(name)
        head = re.search(r"^(?:struct|class|union) %s \{\s*//\s*0x([0-9a-f]+) bytes" % re.escape(name),
                         self.text, re.M)
        return m.group(1), int(head.group(1), 16) if head else None

    def size_of(self, ctype):
        ctype = " ".join(ctype.split())
        if "*" in ctype:
            return 4
        if ctype in BASE_SIZES:
            return BASE_SIZES[ctype]
        return self.layout(ctype)[1]

    def layout(self, name):
        if name in self.cache:
            return self.cache[name]
        if name in SYNTHETIC:
            body, declared = SYNTHETIC[name], SYNTHETIC_SIZES[name]
        else:
            body, declared = self.struct_source(name)
        result = self.parse(name, body, declared)
        self.cache[name] = result
        return result

    def flatten_unions(self, body):
        """Keep the first member of each multi-line anonymous union, the fine view of the bytes."""
        lines = body.split("\n")
        out = []
        i = 0

        def block(start):
            depth = 0
            j = start
            while True:
                depth += lines[j].count("{") - lines[j].count("}")
                if depth == 0:
                    return j
                j += 1
        while i < len(lines):
            if lines[i].strip() == "union {":
                end = block(i)
                first = i + 1
                if lines[first].strip() == "struct {":
                    last = block(first)
                    out += self.flatten_unions("\n".join(lines[first + 1:last])).split("\n")
                else:
                    out.append(lines[first])
                i = end + 1
                continue
            out.append(lines[i])
            i += 1
        return "\n".join(out)

    def strip_method_bodies(self, body):
        out = []
        depth = 0
        pending = False
        for raw in body.split("\n"):
            code = raw.split("//")[0].strip()
            if depth == 0:
                if pending and code.startswith("{"):
                    pending = False
                    depth = code.count("{") - code.count("}")
                    continue
                pending = False
                m = re.search(r"\)\s*(?:const\s*)?(\{.*)?$", code)
                if m and not code.endswith(";") and not code.startswith("}"):
                    out.append(raw)
                    if m.group(1) is None:
                        pending = True
                    else:
                        depth = max(m.group(1).count("{") - m.group(1).count("}"), 0)
                    continue
                out.append(raw)
            else:
                depth += code.count("{") - code.count("}")
        return "\n".join(out)

    def parse(self, name, body, declared):
        body = self.flatten_unions(self.strip_method_bodies(body))
        leaves = []
        pos = 0
        group = None
        for raw in body.split("\n"):
            line = raw.strip()
            if not line or line.startswith("//") or line in ("public:", "private:", "protected:"):
                continue
            comment = re.search(r"//\s*\+0x([0-9a-f]+)", line)
            explicit = int(comment.group(1), 16) if comment else None
            line = line.split("//")[0].strip()
            fn = re.match(r"^[\w\s:*]+?\(\s*(?:\w+\s+)?\*\s*(\w+)\s*\)\s*\(.*\)\s*;$", line)
            if fn:
                line = "void* %s;" % fn.group(1)
            if not line.endswith(";") or "(" in line:
                continue
            line = line[:-1].strip()
            if line.startswith("union {") and line.endswith("}"):
                members = [m.strip() for m in line[len("union {"):-1].split(";") if m.strip()]
                decls = [self.decl(m) for m in members]
                decl = dict(decls[0])
                decl["size"] = max(d["size"] for d in decls)
                decl["union"] = True
                group = None
                pos = self.place(name, leaves, pos, explicit, decl)
                continue
            d = self.decl(line)
            if d["bits"] is not None:
                size = d["size"]
                if group and group["size"] == size and group["used"] + d["bits"] <= 8 * size:
                    group["used"] += d["bits"]
                    if group["name"] == "" and d["name"]:
                        group["name"] = d["name"]
                    continue
                if explicit is not None and explicit != pos:
                    self.errors.append("%s: %s at %#x, comment says %#x" % (name, d["name"], pos, explicit))
                    pos = explicit
                group = {"size": size, "used": d["bits"], "name": d["name"]}
                leaves.append({"name": "", "offset": pos, "size": size, "kind": "scalar",
                               "target": None, "group": group})
                pos += size
                continue
            group = None
            pos = self.place(name, leaves, pos, explicit, d)
        for leaf in leaves:
            if "group" in leaf:
                leaf["name"] = "" if leaf["group"]["name"].startswith("unknown") else leaf["group"]["name"]
                del leaf["group"]
        if declared is not None and pos != declared:
            self.errors.append("%s: layout is %#x bytes, header says %#x" % (name, pos, declared))
        return leaves, declared if declared is not None else pos

    def decl(self, text):
        m = re.match(r"^(.*?)\s*:\s*(\d+)$", text)
        if m:
            left = " ".join(m.group(1).split())
            name = ""
            if left not in BASE_SIZES:
                left, name = left.rsplit(" ", 1)
            return {"name": name, "ctype": left, "ptr": False, "dims": [], "bits": int(m.group(2)),
                    "size": self.size_of(left)}
        m = re.match(r"^(.*?)(\w+)((?:\[[^\]]+\])*)$", text)
        ctype = " ".join(m.group(1).replace("*", " * ").split())
        dims = [int(x, 0) for x in re.findall(r"\[([^\]]+)\]", m.group(3))]
        ref = re.fullmatch(r"Ref<\s*([\w ]+?)\s*>", ctype)
        if ref:
            ctype = ref.group(1) + "*"
        ptr = "*" in ctype
        elem = 4 if ptr else self.size_of(ctype)
        count = 1
        for n in dims:
            count *= n
        return {"name": m.group(2), "ctype": ctype.replace(" * ", "*").replace(" *", "*"), "ptr": ptr,
                "ref": bool(ref), "dims": dims, "bits": None, "size": elem * count}

    def place(self, tname, leaves, pos, explicit, d):
        if explicit is not None and explicit != pos:
            self.errors.append("%s: %s at %#x, comment says %#x" % (tname, d["name"], pos, explicit))
            pos = explicit
        name = "" if d["name"].startswith("unknown") else d["name"]
        ctype = d["ctype"]
        base = ctype.rstrip("*").strip()
        count = 1
        for x in d["dims"]:
            count *= x
        if d.get("union"):
            leaves.append({"name": name, "offset": pos, "size": d["size"],
                           "kind": "scalar" if d["size"] in (1, 2, 4, 8) else "bytes", "target": None})
        elif d["ptr"]:
            target = POINTER_TARGETS.get(base, "HEAP")
            for i in range(count):
                label = name + ("[%d]" % i if d["dims"] else "")
                leaves.append({"name": label, "offset": pos + 4 * i, "size": 4, "kind": "ref" if d.get("ref") else "pointer",
                               "target": target})
        elif ctype in BASE_SIZES:
            size = d["size"]
            kind = "scalar" if not d["dims"] and size in (1, 2, 4, 8) else "bytes"
            leaves.append({"name": name, "offset": pos, "size": size, "kind": kind, "target": None})
        else:
            sub, subsize = self.layout(ctype)
            for i in range(count):
                label = name + ("[%d]" % i if d["dims"] else "")
                for leaf in sub:
                    leaves.append(dict(leaf, name=(label + "." + leaf["name"]) if leaf["name"] else "",
                                       offset=pos + i * subsize + leaf["offset"]))
        return pos + d["size"]


def retype_pointer(schema, key, leaves, offset, target):
    """Make bytes offset..offset+4 one pointer leaf; leaves it overlaps are cut to the bytes outside it."""
    end = offset + 4
    out = []
    kind = "pointer"
    for leaf in leaves:
        lo, hi = leaf["offset"], leaf["offset"] + leaf["size"]
        if hi <= offset or lo >= end:
            out.append(leaf)
            continue
        if leaf["kind"] == "ref" and lo == offset and hi == end:
            kind = "ref"
        elif leaf["kind"] in ("pointer", "ref"):
            schema.errors.append("%s: pointer override at %#x cuts the pointer at %#x" % (key, offset, lo))
        if lo < offset:
            out.append({"name": "", "offset": lo, "size": offset - lo, "kind": "bytes", "target": None})
        if hi > end:
            out.append({"name": "", "offset": end, "size": hi - end, "kind": "bytes", "target": None})
    out.append({"name": POINTER_NAMES.get((key, offset), ""), "offset": offset, "size": 4, "kind": kind,
                "target": target})
    out.sort(key=lambda leaf: leaf["offset"])
    return out


def finish(schema, ctype, key):
    leaves, size = schema.layout(ctype)
    names = NAMES.get(key, {})
    excluded = {(t, f) for t, f, _ in EXCLUSIONS if t == key}
    ranges = [tuple(int(end, 16) for end in f.replace("+0x", "").split("..")) for t, f, _ in EXCLUSIONS
              if t == key and ".." in f]
    leaves = [dict(leaf) for leaf in leaves]
    for offset, target in sorted(POINTERS.get(key, {}).items()):
        leaves = retype_pointer(schema, key, leaves, offset, target)
    for leaf in leaves:
        if leaf["offset"] in REFS.get(key, ()) and leaf["kind"] == "pointer":
            leaf["kind"] = "ref"
    out = []
    for leaf in leaves:
        if leaf["offset"] in names and "." not in leaf["name"]:
            leaf["name"] = names[leaf["offset"]]
        mask = MASKS.get((key, leaf["offset"]))
        if mask:
            leaf["mask"] = mask[0]
        if any(lo <= leaf["offset"] <= hi for lo, hi in ranges):
            continue
        label = leaf["name"] or "+0x%x" % leaf["offset"]
        if (key, label) in excluded or (key, base_name(leaf)) in excluded or (key, "+0x%x" % leaf["offset"]) in excluded:
            continue
        out.append(leaf)
    return out, size


def c_string(text):
    return '"%s"' % text


def base_name(leaf):
    return leaf["name"].split(".")[0].split("[")[0]


def plan_of(fields):
    plan = []
    for f in fields:
        if f["kind"] in ("pointer", "ref") or f.get("mask"):
            plan.append(f)
        elif plan and plan[-1]["kind"] == "bytes" and plan[-1]["offset"] + plan[-1]["size"] == f["offset"]:
            plan[-1] = dict(plan[-1], size=plan[-1]["size"] + f["size"])
        else:
            plan.append({"name": "", "offset": f["offset"], "size": f["size"], "kind": "bytes", "target": None})
    return plan


def emit_table(lines, cname, entries, with_name):
    lines.append("static const TraceField %s[] = {" % cname)
    for e in entries:
        kind = {"scalar": "TF_SCALAR", "bytes": "TF_BYTES", "pointer": "TF_POINTER", "ref": "TF_REF"}[e["kind"]]
        target = "TT_" + e["target"] if e["target"] else "TT_NONE"
        name = c_string(e["name"]) if with_name else '""'
        lines.append("    { %s, 0x%x, %d, %s, %s, 0x%x }," % (name, e["offset"], e["size"], kind, target,
                                                         e.get("mask", 0)))
    lines.append("};")
    lines.append("")


KIND_NAMES = {"TF_SCALAR": "scalar", "TF_BYTES": "bytes", "TF_POINTER": "pointer", "TF_REF": "ref", "TF_HANDLE": "handle"}


def model_field(entry, mask_reason=None):
    """One field or plan entry as the JSON holds it."""
    out = {"name": entry["name"], "offset": entry["offset"], "size": entry["size"], "kind": entry["kind"],
           "target": entry["target"].lower() if entry["target"] else None}
    if entry.get("mask"):
        out["mask"] = entry["mask"]
        if mask_reason:
            out["mask_reason"] = mask_reason
    return out


def mask_reason_of(key, entry):
    found = MASKS.get((key, entry["offset"]))
    return found[1] if found and entry.get("mask") else None


def model_table(key, size, fields, plan, split_of):
    """A table as the JSON holds it: size, fields in hash order, the hash plan, the exclusions."""
    owner = split_of or key
    table = {"size": size}
    if split_of:
        table["split_of"] = split_of
    table["fields"] = [model_field(f, mask_reason_of(owner, f)) for f in fields]
    table["plan"] = [model_field(f) for f in plan]
    if not split_of:
        table["excluded"] = [{"field": f, "reason": r} for t, f, r in EXCLUSIONS if t == key]
    return table


def render_json(model):
    """Deterministic text: two-space indent, one field or plan entry a line, keys in a fixed order."""
    def one(value):
        return json.dumps(value, separators=(", ", ": "))

    def many(items, pad):
        return "[\n" + ",\n".join(pad + "  " + one(i) for i in items) + "\n" + pad + "]"

    out = ["{", '  "trace_format": %d,' % TRACE_FORMAT, '  "targets": %s,' % one(
        [{"tag": n, "name": name} for n, name in enumerate(TARGET_NAMES) if n])]
    out.append('  "tables": {')
    names = list(model["tables"])
    for n, name in enumerate(names):
        t = model["tables"][name]
        out.append("    %s: {" % one(name))
        out.append('      "size": %d,' % t["size"])
        if "split_of" in t:
            out.append('      "split_of": %s,' % one(t["split_of"]))
        out.append('      "fields": %s,' % many(t["fields"], "      "))
        tail = "," if "excluded" in t else ""
        out.append('      "plan": %s%s' % (many(t["plan"], "      "), tail))
        if "excluded" in t:
            out.append('      "excluded": %s' % many(t["excluded"], "      "))
        out.append("    }" + ("," if n + 1 < len(names) else ""))
    out.append("  },")
    out.append('  "game_scalars": %s,' % many(model["game_scalars"], "  "))
    out.append('  "wind": %s,' % many(model["wind"], "  "))
    out.append('  "globals": {')
    groups = list(model["globals"])
    for n, g in enumerate(groups):
        out.append('    %s: %s%s' % (one(g), many(model["globals"][g], "    "), "," if n + 1 < len(groups) else ""))
    out.append("  },")
    results = model["results"]
    out.append('  "results": {')
    out.append('    "section": %d,' % results["section"])
    out.append('    "points": %d,' % results["points"])
    out.append('    "fields": %s' % many(results["fields"], "    "))
    out.append("  },")
    def event_section(key, last):
        section = model[key]
        out.append('  %s: {' % one(key))
        out.append('    "section": %d,' % section["section"])
        out.append('    "kinds": {')
        values = list(section["kinds"])
        for n, value in enumerate(values):
            kind = section["kinds"][value]
            out.append('      %s: {"name": %s, "size": %d, "fields": %s}%s' % (
                one(value), one(kind["name"]), kind["size"], one(kind["fields"]), "," if n + 1 < len(values) else ""))
        out.append("    }")
        out.append("  }" + ("" if last else ","))

    def plain_section(key):
        section = model[key]
        out.append('  %s: {' % one(key))
        out.append('    "section": %d,' % section["section"])
        out.append('    "fields": %s' % many(section["fields"], "    "))
        out.append("  },")

    plain_section("packets")
    for n, module in enumerate(EVENT_MODULES):
        event_section(module.key, n + 1 == len(EVENT_MODULES))
    out.append("}")
    return "\n".join(out) + "\n"


def event_fields_name(kind):
    """The C name of a kind's field table: WEAPONS_CLAIM gives kEventWeaponsClaim."""
    return "kEvent" + "".join(part.capitalize() for part in kind.split("_"))


def event_tables(event_models, schema):
    """The C tables of the event sections: per kind its fields with offsets from offsetof, per module its kinds."""
    biggest = max(size for _, kinds in event_models for _, _, size, _ in kinds.values())
    refs = max(sum(1 for f in fields if f[2] == "ref") for _, kinds in event_models for *_, fields in kinds.values())
    lines = ["#define TRACE_EVENT_OUTCOME 0xffffffffu", "#define TRACE_EVENT_MAX_BYTES %d" % biggest,
             "#define TRACE_EVENT_MAX_REFS %d" % refs, ""]
    cnames = {"scalar": "TF_SCALAR", "bytes": "TF_BYTES", "ref": "TF_REF", "handle": "TF_HANDLE"}
    for module, kinds in event_models:
        for value, (name, struct, size, fields) in kinds.items():
            lines.append("static_assert(sizeof(%s) == %d, \"%s\");" % (struct, size, struct))
            lines.append("static const TraceField %s[] = {" % event_fields_name(name))
            for fname, fsize, kind, target, expr in fields:
                offset = expr if expr == EVENT_OUTCOME_OFFSET else "offsetof(%s, %s)" % (struct, expr)
                lines.append("    { %s, %s, %d, %s, %s, 0 }," % (
                    c_string(fname), offset, fsize, cnames[kind], "TT_" + target.upper() if target else "TT_NONE"))
            lines.append("};")
        lines.append("static const TraceEventKind k%sKinds[] = {" % module.c_name)
        for value, (name, struct, size, fields) in kinds.items():
            lines.append("    { %d, %s, sizeof(%s), %s, %d }," % (value, c_string(name), struct, event_fields_name(name),
                                                               len(fields)))
        lines.append("};")
        lines.append("static const TraceEventModule k%sEvents = { %s, %d, k%sKinds, %d };" % (
            module.c_name, c_string(module.key), module.section, module.c_name, len(kinds)))
        lines.append("")
    return lines


def generate():
    schema = Schema()
    model = {}
    lines = [
        "// Generated by tools/traceschema.py from the headers under src/. Do not edit.",
        "#ifndef TRACE_SCHEMA_H",
        "#define TRACE_SCHEMA_H",
        "",
        "#define TRACE_FORMAT %d" % TRACE_FORMAT,
        "",
        "#include <stddef.h>",
    ] + ['#include "../../interfaces/%s"' % m.header_file for m in EVENT_MODULES] + [
        "",
        "enum TraceKind { TF_SCALAR, TF_BYTES, TF_POINTER, TF_REF, TF_HANDLE };",
        "enum TraceTarget { TT_NONE, TT_HEAP, TT_UNIT, TT_PLAYER, TT_UNITDEF, TT_WEAPONDEF, TT_PROJECTILE,",
        "                   TT_FEATURE, TT_PIECE, TT_REC, TT_NODE, TT_MOVECLASS, TT_ORDER, TT_ORDERFX, TT_LINK };",
        "",
        "struct TraceField {",
        "    const char* name;",
        "    unsigned offset;",
        "    unsigned size;",
        "    unsigned char kind;",
        "    unsigned char target;",
        "    unsigned mask;",
        "};",
        "",
        "struct TraceGlobal {",
        "    const char* name;",
        "    const void* address;",
        "    unsigned size;",
        "    unsigned char kind;",
        "    unsigned char target;",
        "    unsigned char relative;",
        "};",
        "",
        "struct TraceEventKind {",
        "    int kind;",
        "    const char* name;",
        "    unsigned payloadSize;",
        "    const TraceField* fields;",
        "    unsigned fieldCount;",
        "};",
        "",
        "struct TraceEventModule {",
        "    const char* prefix;",
        "    unsigned section;",
        "    const TraceEventKind* kinds;",
        "    unsigned kindCount;",
        "};",
        "",
        "struct TraceTable {",
        "    const TraceField* fields;",
        "    unsigned fieldCount;",
        "    const TraceField* plan;",
        "    unsigned planCount;",
        "    unsigned size;",
        "};",
        "",
    ]
    event_models = [(m, event_kinds(m)) for m in EVENT_MODULES]
    tables = []
    model_tables = {}
    for ctype, key in TYPE_ORDER:
        fields, size = finish(schema, ctype, key)
        plan = plan_of(fields)
        emit_table(lines, "k%sFields" % key, fields, True)
        emit_table(lines, "k%sPlan" % key, plan, False)
        tables.append((key, len(fields), len(plan), size))
        model_tables[key] = model_table(key, size, fields, plan, None)
    for ctype, key in [("Pathfinder", "Pathfinder")] + HEAP_TYPES:
        fields, size = finish(schema, ctype, key)
        parts = SPLITS.get(key, [])
        taken = set().union(*[names for _, names in parts]) if parts else set()
        pieces = [(key, [f for f in fields if base_name(f) not in taken and f["name"] not in taken])]
        pieces += [(part, [f for f in fields if base_name(f) in names or f["name"] in names]) for part, names in parts]
        for part_key, part in pieces:
            plan = plan_of(part)
            emit_table(lines, "k%sFields" % part_key, part, True)
            emit_table(lines, "k%sPlan" % part_key, plan, False)
            tables.append((part_key, len(part), len(plan), size))
            model_tables[part_key] = model_table(part_key, size, part, plan, None if part_key == key else key)
    for key, nf, npl, size in tables:
        lines.append("static const TraceTable k%sTable = { k%sFields, %d, k%sPlan, %d, 0x%x };"
                     % (key, key, nf, key, npl, size))
    lines.append("")
    lines += event_tables(event_models, schema)

    game_fields = {l["name"]: l for l in schema.layout("Game")[0]}
    wind = []
    for name, ctype in WIND_FIELDS:
        m = game_fields.get(name)
        if not m:
            schema.errors.append("Game has no field %s" % name)
            continue
        wind.append({"name": name, "offset": m["offset"], "size": schema.size_of(ctype),
                     "kind": "scalar", "target": None})
    emit_table(lines, "kWindFields", wind, True)
    model["wind"] = [model_field(e) for e in wind]
    lines.append("static const unsigned kWindFieldCount = %d;" % len(wind))
    lines.append("")

    scalars = []
    game_text = schema.struct_source("Game")[0]
    for name, offset, size, target, mask in GAME_SCALARS:
        has_field = any(l["offset"] == offset for l in game_fields.values()) or re.search(r"\bunknown_%x\[" % offset, game_text)
        if not has_field and offset not in (0x14217,):
            schema.errors.append("Game has no field at %#x for %s" % (offset, name))
        entry = {"name": name, "offset": offset, "size": size, "kind": "pointer" if target else "scalar",
                 "target": target}
        if mask:
            entry["mask"] = mask
        scalars.append(entry)
    emit_table(lines, "kGameScalarFields", scalars, True)
    model["game_scalars"] = [model_field(e, GAME_MASK_REASONS.get(e["name"])) for e in scalars]
    lines.append("static const unsigned kGameScalarFieldCount = %d;" % len(scalars))
    lines.append("")

    sim = load_sim_map()
    moved = {}
    for name, field in sim.names.items():
        moved[name] = "offsetof(SimGlobals, %s)" % field
    for name, (container, offset) in sim.interior_of.items():
        moved[name] = "offsetof(SimGlobals, %s) + 0x%x" % (container, offset)
    used = [symbol for group in (METEOR_GLOBALS, SCALAR_GLOBALS) for _, symbol, _, _ in group
            if symbol in moved]
    used += [sim.interior_of[symbol][0] for symbol in used if symbol in sim.interior_of]
    if used:
        lines.append("#include <stddef.h>")
        lines.append('#include "../state/sim_globals.h"')
        lines.append("#define TRACE_SIM_BASE ((const unsigned char*)&Sim())")
        lines.append("#pragma clang diagnostic push")
        lines.append('#pragma clang diagnostic ignored "-Winvalid-offsetof"')
        for symbol in dict.fromkeys(used):
            lines.append('#pragma push_macro("%s")' % symbol)
            lines.append("#undef %s" % symbol)
    declared = set()
    for group in (METEOR_GLOBALS, SCALAR_GLOBALS):
        for _, symbol, size, _ in group:
            if symbol in declared or symbol in moved:
                continue
            declared.add(symbol)
            decl = METEOR_DECLS.get(symbol) or GLOBAL_DECLS.get(symbol) or "int %s" % symbol
            lines.append("extern %s;" % decl)
    lines.append("")
    model["globals"] = {}
    for cname, gkey, group in (("kMeteorGlobals", "meteors", METEOR_GLOBALS), ("kScalarGlobals", "game", SCALAR_GLOBALS),
                               ("kPathGlobals", "pathfinder", PATH_GLOBALS)):
        model["globals"][gkey] = []
        lines.append("static const TraceGlobal %s[] = {" % cname)
        for index, (name, symbol, size, target) in enumerate(group):
            kind = "TF_REF" if symbol in REF_GLOBALS else "TF_POINTER" if target else ("TF_BYTES" if size > 8 else "TF_SCALAR")
            model["globals"][gkey].append({"name": name, "size": size, "kind": KIND_NAMES[kind],
                                           "target": target.lower() if target else None})
            tail = "TT_" + target if target else "TT_NONE"
            if cname == "kPathGlobals":
                address = "nullptr" if index == 0 else "(const void*)%d" % index
                lines.append("    { %s, %s, %d, %s, %s }," % (c_string(name), address, size, kind, tail))
            elif symbol in moved:
                lines.append("    { %s, (const void*)(%s), %d, %s, %s, 1 }," % (
                    c_string(name), moved[symbol], size, kind, tail))
            else:
                lines.append("    { %s, &%s, %d, %s, %s }," % (c_string(name), symbol, size, kind, tail))
        lines.append("};")
        lines.append("static const unsigned %sCount = %d;" % (cname, len(group)))
        lines.append("")
    for symbol in reversed(list(dict.fromkeys(used))):
        lines.append('#pragma pop_macro("%s")' % symbol)
    if used:
        lines.append("#pragma clang diagnostic pop")
        lines.append("")
    lines.append("#endif")
    model["tables"] = dict(sorted(model_tables.items()))
    model["results"] = {"section": RESULTS_SECTION, "points": RESULT_POINTS,
                        "fields": [{"name": n, "size": size, "kind": kind, "target": target}
                                   for n, size, kind, target in RESULT_FIELDS]}
    model["packets"] = {"section": PACKETS_SECTION,
                        "fields": [{"name": n, "size": size, "kind": kind, "target": target}
                                   for n, size, kind, target in PACKET_FIELDS]}
    for module, kinds in event_models:
        model[module.key] = {"section": module.section,
                             "kinds": {str(value): {"name": name, "size": size,
                                                    "fields": [{"name": n, "size": sz, "kind": kind, "target": target}
                                                               for n, sz, kind, target, _ in fields]}
                                       for value, (name, _, size, fields) in kinds.items()}}
    return "\n".join(lines) + "\n", schema.errors, render_json(model)


def event_size_header(module, kinds):
    """src/game/<module>_event_size.h: the payload size of each kind, the header's for a kind with no payload or an unknown one."""
    groups = {}
    for name, struct, _, _ in kinds.values():
        if struct != module.header:
            groups.setdefault(struct, []).append(name)
    guard = "GAME_%s_H" % Path(module.size_header).stem.upper()
    lines = [
        "// Generated by tools/traceschema.py from interfaces/%s. Do not edit." % module.header_file,
        "#ifndef " + guard,
        "#define " + guard,
        "",
        '#include "../../interfaces/%s"' % module.header_file,
        "",
        "inline unsigned int %sEventSize(int kind)" % module.c_name,
        "{",
        "    switch (kind) {",
    ]
    for struct, names in groups.items():
        lines += ["    case %s:" % name for name in names]
        lines.append("        return sizeof(%s);" % struct)
    lines += ["    default:", "        return sizeof(%s);" % module.header, "    }", "}", "", "#endif"]
    return "\n".join(lines) + "\n"


def event_size_files():
    """(path, text) of each module's generated size function."""
    return [(ROOT / "src/game" / m.size_header, event_size_header(m, event_kinds(m))) for m in EVENT_MODULES if m.size_header]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text, errors, schema_json = generate()
    for e in errors:
        print("layout: " + e, file=sys.stderr)
    files = [(OUT, text), (JSON_OUT, schema_json)] + event_size_files()
    if args.check:
        stale = [path for path, want in files if not path.exists() or path.read_text() != want]
        for path in stale:
            print("stale %s" % path.relative_to(ROOT), file=sys.stderr)
        sys.exit(1 if stale else 0)
    for path, want in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_text() != want:
            path.write_text(want, newline="\n")
            print("wrote %s" % path.relative_to(ROOT))
        else:
            print("unchanged %s" % path.relative_to(ROOT))


if __name__ == "__main__":
    main()
