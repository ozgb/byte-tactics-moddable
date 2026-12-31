"""The game manifest's module entries and the generic glue's tables, both made from the seam headers and the replay schema.

Every simulation subsystem has an entry in wasm/modules.json (docs/module-abi.md, 4.2): its window and table range, the
slots it exports (the seam header's order, less the slots that stay in the engine, which the entry's "engine" object
names with their reason), its data words, its imports, the calls it may import or not ("optional_imports") and the kinds it publishes. src/wasm/glue_tables.cpp holds, for
every entry, the native thunks the seam points at in WASM mode, the timed native slots of a timing run and the import
thunks of the interfaces it imports; src/wasm/module_glue.cpp is the hand-written core they call.

  uv run tools/wasm_glue.py --write    regenerate both
  uv run tools/wasm_glue.py --check    exit 1 when either is stale (CI)
"""

import argparse
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import replayschema
import wasm_modules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "data", "replay_schema.json")
TABLES = os.path.join(ROOT, "src", "wasm", "glue_tables.cpp")
INTERFACES = os.path.join(ROOT, "interfaces")
REPLAY = os.path.join(ROOT, "tests", "replay")

MODULES = ["wind_meteors", "economy", "features", "ai", "pathfinding", "weapons", "targeting", "los_radar", "orders",
           "units", "players", "map", "scripts", "movement", "mission"]
PRESENTATION = "presentation"
PRESENTATION_GROUPS = {"display": "DisplayCalls", "sound": "SoundCalls", "interface": "InterfaceCalls", "commands": "CommandCalls", "music": "MusicCalls"}
PRESENTATION_FILES = ["OpenRead", "Close", "Seek", "Tell", "Read", "Length", "LengthByName", "ReadAt", "FindFirst", "FindNext",
                      "FindClose", "CountDirectoryEntries", "MatchWildcard"]
PRESENTATION_BLOCKED = "a clean-room module only: the native presentation is behind no seam, so the repository builds no module of it"
ENGINE = "engine"
ENGINE_BLOCKED = "a clean-room module only: the game's own engine answers these services natively, so the repository builds no module of it"
ENGINE_DATA_BASE = 0x28000
ENGINE_TABLE_BASE = 16
ENGINE_SERVICES = ["GameRand", "RandomInt", "SimAlloc", "SimFree", "SimRealloc", "LoadAlloc", "RecordSimEvent", "SimCaptureAlloc"]
ENGINE_HOST_SLOTS = ["LoadBegin", "LoadEnd"]
ENGINE_HOST_GROUP = "engine_host"
ENGINE_WORLD_HOST_CALLS = {"econworld": ["Emit"], "pathworld": ["BeginSearch", "EndSearch"]}
ENGINE_PARSERS = ["BuildDataPath", "TdfFile_Construct", "TdfFile_Destruct", "TdfFile_LoadFile", "TdfFile_SelectRecord", "TdfRecord_GetFieldInt",
                  "TdfRecord_GetFieldDouble", "TdfRecord_GetFieldString", "GetGafFrame", "InitGafSequence", "StepGafSequence", "GetGafSequenceFrame",
                  "TdfFile_SelectRecordAt"]
ENGINE_SETUP_SLOTS = ["Setup", "Next"]
ENGINE_FILES = ["LengthByName", "ReadAt"]
ENGINE_WORDS = ["g_game", "g_simGlobals", "g_blockBase"]
FIRST_DATA_BASE = 0x30000
FIRST_TABLE_BASE = 48
WINDOW = 0x8000
TABLE_SLOTS = 32
WORDS = ["g_game", "g_simGlobals", "g_extTdf", "g_blockBase"]
REGION_WORD = "g_region"
NO_WORDS = {"los_radar": ("g_extTdf",)}
HOSTED_REGIONS = {
    "economy": ("EconomyAttach(world, region)", "EconomyShutdown()"),
    "los_radar": ("LosRadarAttach(region)", "LosRadarShutdown()"),
    "players": ("PlayersAttach(region)", "PlayersShutdown()"),
}
REGION_NOT_STATIC = {
    "pathfinding": "the native region lives in g_game->pathfinder, a word of the block, not in a file static set by the native Init",
}
NAMED_ONLY = ("TdfFile_SelectRecordAt",)
QUIET_IMPORTED = {"weapons": ("BuildDataPath",), "players": ("TdfRecord_GetFieldInt", "TdfRecord_GetFieldString"),
                  "mission": ("TdfFile_Construct", "TdfFile_Destruct", "TdfFile_LoadFile", "TdfFile_SelectRecord", "TdfFile_SelectRecordAt", "TdfRecord_GetFieldString")}
WORLD_VIEWS = {"econworld": ("economy", "EconomyWorldView"), "pathworld": ("pathfinding", "PathWorldView")}

BLOCKED = {
    "economy": "a static object with a destructor (ConstructedElement) needs __cxa_atexit, and SimBlockTrack has no import",
    "features": "map/features.cpp mixes the load code (std::vector of TdfFile*, insert and std::copy) with the kept slots, "
                "and the GAF services, which the glue does not give until the frame tables are in the shared memory",
    "pathfinding": "the direction and turn tables (g_dirDeltaX, g_dirDeltaZ, g_turnCosts) live in another file, and "
                   "PathGoalDistance, PathGoalCells and PathGoalContains are direct calls with no import",
    "weapons": "about 20 engine calls with no import (AngleOfVector, SolveLaunchAngle, InitProjectile, CalcAimAngles, "
               "AddExplosionEffect and others), the GAF services, which the glue does not give until the frame tables are in the shared memory, and the aim-script vtable data.",
    "targeting": "unit_query_buffer.h is a std::vector<Ref<Unit>> on the heap",
    "los_radar": "operator new in line_of_sight.cpp, the std::allocator internals of los_tables.cpp and the GAF services, "
                 "which the glue does not give until the frame tables are in the shared memory",
    "orders": "std::list in vtol_orders.cpp, the MSVC STL internals of order_list.cpp and new of sim objects",
    "units": "std::vector, std::list and std::string in units.cpp, unit_commands.cpp, unit_types.cpp and control_panel.cpp, "
             "and UI code in its files.",
    "players": "ScheduleMapCanPlaceUnitFootprint, FindHostSlot and the four g_*Key string tables have no import",
    "map": "operator new[] and delete[] of the spatial buckets",
    "scripts": "std::string in unit_script.cpp and ReleaseUnitPictures in its files.",
    "movement": "the MSVC vector internals of order_targets.cpp, new and delete of path orders, and PathGoal::DrawOnSurface (UI)",
    "mission": "its slots read a heap singleton (TheMission) with a std::vector map cache",
}

LOAD_REASONS = ("save class", "saved game", "engine free", "reload", "engine load", "later issue")
ENGINE_REASONS = LOAD_REASONS + ("a query of a saved game", "a dump query", "a query for the trace dump",
                  "network class", "presentation", "a query no match makes", "a campaign query", "optional,",
                  "a query of the game data", "only units itself calls it")
ENGINE_SLOTS = {
    ("map", "LoadMetalPlotmap"): "save class: reads the metal plot map of a saved game into a width x height buffer of the engine",
    ("map", "SaveMetalPlotmap"): "save class: writes the metal plot map of a saved game from a width x height buffer of the engine",
    ("map", "LoadPlayerFeaturesPlotmap"): "save class: reads a player's feature plot map of a saved game into a buffer of the engine",
    ("map", "SavePlayerFeaturesPlotmap"): "save class: writes a player's feature plot map of a saved game from a buffer of the engine",
    ("map", "FreePassMaps"): "engine free: frees the pass maps when the map is unloaded",
    ("ai", "DumpPlayerAI"): "a dump query: writes its report to a file, which no import gives a module",
}

WRITTEN_UNCONDITIONALLY = {("map", "PickRandomReclaimableResourcesInRadius")}
LOAD_DATA_ARGS = {("scripts", "ObjectStateSize", "model"), ("scripts", "CreateObjectState", "model"),
                  ("scripts", "CreatePlayerObjectState", "model")}
LOAD_DATA_KINDS = {"model", "cob"}
LOAD_DATA_RECORDED_AS_OBJECT = {
    ("scripts", "ObjectStateSize", "model"): "features' recordings name the model of a feature, which no holder of the load kinds names, as an Object3do object (docs/replay-format.md), so the schema keeps the object form and the glue passes its address",
}

BANK_SERVICES = {"BankOpenAccount": "HapiBank_OpenAccount", "BankSetInteger": "HapiBank_SetIntegerItem",
                 "BankGetInteger": "HapiBank_GetIntegerItem"}
SCHEDULED = {
    "ScheduleTargetingTargetUnit": ("targeting", "GetWeaponTargetUnit", "ScheduleTargetingTargetUnit({0}, {1})"),
    "ScheduleTargetingTargetPos": ("targeting", "GetWeaponTargetPos", "ScheduleTargetingTargetPos({0}, {1}, {2})"),
    "ScheduleTargetingFind": ("targeting", "FindWeaponTarget", "ScheduleTargetingFind({0}, {1}, {2})"),
    "ScheduleTargetingFireAtWill": ("targeting", "FindBestTargetIfFireAtWill", "ScheduleTargetingFireAtWill({0})"),
    "ScheduleMapCanBuildAt": ("map", "CanBuildAt", "ScheduleMapCanBuildAt({0}, *{1}, {2}, {3})"),
    "ScheduleMapCanPlaceUnitFootprint": ("map", "CanPlaceUnitFootprint", "ScheduleMapCanPlaceUnitFootprint({0}, {1}, *{2}, {3})"),
    "ScheduleMapPickReclaimable": ("map", "PickRandomReclaimableResourcesInRadius",
                                   "ScheduleMapPickReclaimable({0}, {1}, {2}, {3}, {4}, {5})"),
    "ScheduleEconomySpend": ("economy", "Spend", "ScheduleEconomySpend({0})"),
    "ScheduleEconomyRequestGranted": ("economy", "RequestGranted", "ScheduleEconomyRequestGranted({0}, {1})"),
    "ScheduleMetalExtraction": ("economy", "UpdateMetalExtraction", "ScheduleMetalExtraction({0})"),
    "ScheduleFeaturesPlace": ("features", "Place", "ScheduleFeaturesPlace({0})"),
}

SEAM_SLOT = re.compile(r"^\s*(?P<ret>[^()\n/]+?)\s*\((?P<conv>__\w+)\*\s*(?P<name>\w+)\)\((?P<params>[^)]*)\);", re.M)
SERVICE_DECL = re.compile(r"^[^/\n][^\n(]*?\b(\w+)\(", re.M)


def camel(name):
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def pascal(name):
    return "".join(part.title() for part in name.split("_"))


def read(path):
    with open(path) as f:
        return f.read()


def seam_slots(header, struct):
    """[(name, conv, ret, [(type, name)])] of a seam struct, in the header's order."""
    text = read(os.path.join(INTERFACES, header))
    start = re.search(rf"^struct {struct} {{", text, re.M)
    if start is None:
        sys.exit(f"interfaces/{header}: no struct {struct}")
    body = text[start.end():text.index("\n};", start.end())]
    slots = []
    for m in SEAM_SLOT.finditer(body):
        params = []
        raw = m["params"].strip()
        if raw and raw != "void":
            for i, part in enumerate(raw.split(",")):
                part = part.strip()
                pm = re.match(r"^(.*?[\s\*&>])(\w+)$", part)
                if pm is None:
                    params.append((part, f"a{i}"))
                else:
                    params.append((pm[1].strip(), pm[2]))
        slots.append((m["name"], m["conv"], m["ret"].strip(), params))
    return slots


def service_names():
    text = wasm_modules.COMMENT.sub("", read(os.path.join(INTERFACES, "services.h")))
    return [m for m in SERVICE_DECL.findall(text) if m not in ("defined",)]


class Schema:
    def __init__(self):
        self.data = json.load(open(SCHEMA))

    def header(self, subsystem):
        return self.data["subsystems"][subsystem]["header"]

    def slot(self, subsystem, name):
        """(args by name, result) of a slot: the recorded entry, else the annotation."""
        recorded = self.data["subsystems"].get(subsystem, {}).get("slots", {}).get(name)
        if recorded is not None:
            return {a["name"]: a for a in recorded.get("args", [])}, recorded.get("result")
        note = self.data["annotations"]["subsystems"].get(subsystem, {}).get("slots", {}).get(name, {})
        return dict(note.get("args", {})), note.get("result")

    def engine_reason(self, subsystem, name):
        if (subsystem, name) in ENGINE_SLOTS:
            return ENGINE_SLOTS[(subsystem, name)]
        note = self.data["annotations"]["subsystems"].get(subsystem, {}).get("slots", {}).get(name, {})
        reason = note.get("reason") if note.get("record") is False else None
        if reason is not None and reason.startswith(ENGINE_REASONS):
            return reason
        return None

    def services(self, subsystem):
        names = list(self.data["annotations"]["subsystems"].get(subsystem, {}).get("services") or [])
        if self.has_load(subsystem):
            names.append("LoadAlloc")
        return names

    def quiet_services(self):
        """The services that are silent in a load and that the replayer does not run there: a module's call of one in a load slot is a replayer fault."""
        return {s["name"] for s in self.data["annotations"]["services"] if s.get("load_quiet") and not s.get("load_run")}

    def has_load(self, subsystem):
        """Whether the subsystem has a load slot: its module allocates what it keeps through LoadAlloc."""
        slots = self.data["annotations"]["subsystems"].get(subsystem, {}).get("slots", {})
        return any(note.get("load") for note in slots.values())


RECORD_POINTERS = None


def record_pointers(base):
    """[(field, is_text)] of the pointer fields of an interface header's plain-data struct: each holds a linear address on the module side."""
    global RECORD_POINTERS
    if RECORD_POINTERS is None:
        RECORD_POINTERS = {}
        for name in sorted(os.listdir(INTERFACES)):
            if not name.endswith(".h"):
                continue
            text = wasm_modules.COMMENT.sub("", read(os.path.join(INTERFACES, name)))
            for m in re.finditer(r"^struct (\w+) {(.*?)^};", text, re.M | re.S):
                if m[1].endswith(("Seam", "View")) or "(" in m[2] or "{" in m[2]:
                    continue
                fields = []
                for decl in m[2].split(";"):
                    decl = " ".join(decl.split())
                    if "*" not in decl:
                        continue
                    pm = re.match(r"^(?P<type>.*\*)\s*(?P<name>\w+)$", decl)
                    if pm is None:
                        sys.exit(f"interfaces/{name}: {m[1]}: the pointer field '{decl}' is not a plain pointer the glue can translate")
                    fields.append((pm["name"], pm["type"].replace("const ", "").replace(" ", "") == "char*"))
                if fields:
                    RECORD_POINTERS[m[1]] = fields
    return RECORD_POINTERS.get(base, [])


def pointer(ctype):
    return ctype.rstrip().endswith("*")


def pointee(ctype):
    return ctype.rstrip()[:-1].strip()


def scalar_field(ctype):
    base = ctype.replace("const ", "").strip()
    if base == "double":
        return "f64"
    if base == "float":
        return "f32"
    return "i32"


def kind_of(ctype, spec, result=False):
    """The manifest kind of an argument or result (docs/module-abi.md, 4.2)."""
    mode = (spec or {}).get("mode")
    if ctype == "void":
        return "void"
    if not pointer(ctype):
        return {"f64": "f64", "f32": "f32"}.get(scalar_field(ctype), "int")
    if mode == "handle":
        return "handle"
    if mode == "load" and spec.get("load") in LOAD_DATA_KINDS:
        return "linear"
    if mode in ("object", "weapon", "region", "load", "pending"):
        return "block"
    return "linear"


def import_group(subsystem):
    return subsystem


FILE_RANGES = {("files", "LengthByName", "name"): "1", ("files", "ReadAt", "name"): "1", ("files", "ReadAt", "buffer"): "(unsigned)a[3].i32",
               ("files", "FindFirst", "path"): "1", ("files", "FindFirst", "fd"): "280", ("files", "FindNext", "fd"): "280"}
FILE_BUFFERS = {("files", "ReadAt"): ("buffer", True), ("files", "FindFirst"): ("fd", False), ("files", "FindNext"): ("fd", False)}


class Slot:
    def __init__(self, subsystem, name, conv, ret, params, schema):
        self.subsystem, self.name, self.conv, self.ret, self.params = subsystem, name, conv, ret, params
        args, result = schema.slot(subsystem, name)
        self.specs = []
        self.schema_specs = []
        for i, (ctype, pname) in enumerate(params):
            spec = args.get(pname)
            if spec is None:
                spec = next((a for a in args.values() if a.get("index") == i), None)
            spec = spec or {}
            self.schema_specs.append(spec)
            if (subsystem, name, pname) in LOAD_DATA_RECORDED_AS_OBJECT:
                spec = {"mode": "load", "load": "model"}
            self.specs.append(spec)
        self.result = result or {}
        if (subsystem, name) in FILE_BUFFERS:
            pending, in_memory = FILE_BUFFERS[(subsystem, name)]
            self.specs = [{"mode": "text"} if pname == pending else s for (_, pname), s in zip(params, self.specs)]
            if in_memory:
                self.result = {"mode": "text"}

    def signature(self, imported=False):
        specs = [dict(s, **s.get("import", {})) if imported else s for s in self.specs]
        return [[kind_of(t, s) for (t, _), s in zip(self.params, specs)], kind_of(self.ret, self.result, True)]

    def decl(self, name):
        params = ", ".join(f"{t} {n}" for t, n in self.params) or ""
        return f"{self.ret} {self.conv} {name}({params})"


def seams(schema):
    """{subsystem: [Slot]} of every module and every interface a module imports."""
    out = {}
    for name in os.listdir(INTERFACES):
        if not name.endswith(".h"):
            continue
        text = read(os.path.join(INTERFACES, name))
        for struct in re.findall(r"^struct (\w+Seam) {", text, re.M):
            subsystem = name[:-2]
            out[subsystem] = [Slot(subsystem, *s, schema) for s in seam_slots(name, struct)]
    for view, (owner, struct) in WORLD_VIEWS.items():
        out[view] = [Slot(view, *s, schema) for s in seam_slots(owner + ".h", struct)]
    return out


def recorded_services(subsystem):
    """The services names a subsystem's recordings import, in the order they first appear."""
    names = []
    directory = os.path.join(REPLAY, subsystem)
    if not os.path.isdir(directory):
        return names
    for file in sorted(os.listdir(directory)):
        if not file.endswith(".txt"):
            continue
        for m in re.finditer(r"^\s*i services\.(\w+)", read(os.path.join(directory, file)), re.M):
            if m[1] not in names:
                names.append(m[1])
    return names


def load_calls(subsystem, schema):
    """The "group.name" of every interface slot that a load slot of the subsystem calls in its load recording (tests/replay/loads.json)."""
    loads = json.loads(read(os.path.join(REPLAY, "loads.json")))
    if subsystem not in loads:
        return set()
    slots = schema.data["annotations"]["subsystems"].get(subsystem, {}).get("slots", {})
    calls = set()
    in_load = False
    for line in read(os.path.join(REPLAY, subsystem, loads[subsystem] + ".txt")).splitlines():
        if line.startswith("call "):
            _, tick, slot = line.split()[:3]
            in_load = tick in ("-", "0") and slots.get(slot, {}).get("load", False)
        elif in_load and line.startswith("  i "):
            name = line.split()[1]
            if name.split(".")[0] in MODULES:
                calls.add(name)
    return calls


def sim_event_callers():
    """The subsystems whose code calls RecordSimEvent, directly or through an inline helper of a game header that calls it
    (src/state/sim_effects.h and the like), by data/coupling.csv and data/subsystems.csv."""
    helpers = {"RecordSimEvent"}
    with open(os.path.join(ROOT, "data", "subsystems.csv"), newline="") as f:
        for row in csv.DictReader(f):
            path = os.path.join(ROOT, row["file"])
            if row["subsystem"] == "game" and row["file"].endswith(".h") and os.path.isfile(path) \
                    and "RecordSimEvent(" in read(path):
                helpers.add(row["function"])
    callers = set()
    with open(os.path.join(ROOT, "data", "coupling.csv"), newline="") as f:
        for row in csv.DictReader(f):
            if row["to"] == "game" and row["kind"] == "call" and row["target"] in helpers:
                callers.add(row["from"])
    return callers


def module_imports(subsystem, schema, all_seams, services, sim_events=None):
    """{group: [name]} of a module's imports: the header's interface imports, the scheduled services as the interface
    slots they route, and the services its recordings and annotations name, in services.h order."""
    groups = {}

    def add(group, name):
        groups.setdefault(group, [])
        if name not in groups[group]:
            groups[group].append(name)

    wanted = set()
    own = schema.data["annotations"]["subsystems"].get(subsystem, {}).get("module_imports", [])
    for item in list(schema.header(subsystem).get("imports", [])) + [n for n in own if n not in schema.header(subsystem).get("imports", [])]:
        group, name = item.split(".")
        if group == "files" and name in BANK_SERVICES:
            wanted.add(BANK_SERVICES[name])
            continue
        add(group, name)
    for name in schema.services(subsystem):
        if name in ("TdfFile", "TdfRecord"):
            wanted.update(s for s in services if s.startswith(name + "_") and s not in NAMED_ONLY)
        else:
            wanted.add(name)
    for name in recorded_services(subsystem):
        if name in SCHEDULED:
            group, slot, _ = SCHEDULED[name]
            add(group, slot)
        elif name == "SchedPublish":
            wanted.add("Emit")
        else:
            wanted.add(name)
    if subsystem in (sim_event_callers() if sim_events is None else sim_events):
        wanted.add("RecordSimEvent")
    for name in list(wanted):
        if name in SCHEDULED:
            group, slot, _ = SCHEDULED[name]
            add(group, slot)
    if schema.has_load(subsystem):
        recorded = set(recorded_services(subsystem))
        wanted -= {s for s in wanted if s in schema.quiet_services() and s not in recorded and s not in QUIET_IMPORTED.get(subsystem, ())}
    service_list = [s for s in services if s in wanted]
    for group in groups:
        names = {s.name for s in all_seams[group]}
        missing = [n for n in groups[group] if n not in names]
        if missing:
            sys.exit(f"{subsystem}: imports {group}.{missing}, which interfaces declare no slot of")
    called = load_calls(subsystem, schema)
    for group in groups:
        if group in MODULES:
            groups[group] = [n for n in groups[group]
                             if f"{group}.{n}" in called
                             or not (schema.engine_reason(group, n) or "").startswith(LOAD_REASONS)]
    groups = {g: names for g, names in groups.items() if names}
    order = {s.name: i for g in groups for i, s in enumerate(all_seams[g])}
    out = {group: sorted(groups[group], key=lambda n: order[n]) for group in groups}
    if service_list:
        out["services"] = service_list
    return out


def import_signatures(group, names, all_seams, service_sigs):
    """{name: signature} of a module's imports of one group: a service's from the manifest's signatures, an interface slot's from its header."""
    if group == "services":
        return {n: service_sigs[n] for n in names}
    seam = {s.name: s for s in all_seams[group]}
    return {n: seam[n].signature(imported=True) for n in names}


def optional_imports(subsystem, schema, all_seams, service_sigs):
    """{group: {name: signature}} of the calls a module may import or not (docs/module-abi.md, 9.1), from the schema's optional_imports annotation."""
    groups = {}
    for item in schema.data["annotations"]["subsystems"].get(subsystem, {}).get("optional_imports", []):
        group, name = item.split(".")
        known = service_sigs if group == "services" else {s.name for s in all_seams.get(group, [])}
        if name not in known:
            sys.exit(f"{subsystem}: optional_imports names {item}, which interfaces declare no slot or service of")
        groups.setdefault(group, []).append(name)
    return {group: import_signatures(group, names, all_seams, service_sigs) for group, names in groups.items()}


def call_kind(ctype):
    """The manifest kind of an argument or result of a presentation import or entry: a file handle is a handle, any other pointer a linear address."""
    if ctype.replace("const ", "").replace(" ", "") == "FileHandle*":
        return "handle"
    if ctype == "void":
        return "void"
    if pointer(ctype):
        return "linear"
    return {"f64": "f64", "f32": "f32"}.get(scalar_field(ctype), "int")


def call_signature(slot):
    return [[call_kind(t) for t, _ in slot.params], call_kind(slot.ret)]


def presentation_calls():
    """{group: [Slot]} of the presentation module's imports, in the order of section 17: the four call structs of presentation.h, then the read calls of FilesSeam."""
    schema = Schema()
    out = {group: [Slot(group, *s, schema) for s in seam_slots("presentation.h", struct)] for group, struct in PRESENTATION_GROUPS.items()}
    files = {s[0]: Slot("files", *s, schema) for s in seam_slots("files.h", "FilesSeam")}
    missing = [name for name in PRESENTATION_FILES if name not in files]
    if missing:
        sys.exit(f"interfaces/files.h: no slot {missing}, which the presentation module imports")
    out["files"] = [files[name] for name in sorted(PRESENTATION_FILES, key=list(files).index)]
    return out


def presentation_entry(index):
    """The manifest entry of the presentation module (docs/module-abi.md, section 17): no sim seam, no outbox, no data words, and no budgets or build in this repository."""
    entries = {s[0]: Slot(PRESENTATION, *s, Schema()) for s in seam_slots("presentation.h", "PresentationEntries")}
    entry = {"name": PRESENTATION, "interface": PRESENTATION, "layout": wasm_modules.LAYOUT_VERSION}
    entry["data_base"] = FIRST_DATA_BASE + index * WINDOW
    entry["table_base"] = FIRST_TABLE_BASE + index * TABLE_SLOTS
    entry["blocked"] = PRESENTATION_BLOCKED
    entry["exports"] = list(entries)
    entry["data"] = []
    entry["slots"] = {name: call_signature(slot) for name, slot in entries.items()}
    entry["imports"] = {group: {s.name: call_signature(s) for s in slots} for group, slots in presentation_calls().items()}
    return entry


def engine_world_calls(all_seams):
    """{name: signature} of the world view calls the engine module answers (docs/module-abi.md, section 19): each group's calls in its
    header's order, less those the host keeps, one slot for a name both groups have, whose signatures must then agree."""
    out = {}
    for group in WORLD_VIEWS:
        kept = ENGINE_WORLD_HOST_CALLS.get(group, [])
        for name, signature in import_signatures(group, [s.name for s in all_seams[group] if s.name not in kept], all_seams, {}).items():
            if out.setdefault(name, signature) != signature:
                sys.exit(f"{group}.{name}: its signature {signature} differs from {out[name]} of the same name in another world view, "
                         "so one engine slot cannot answer both")
    return out


def engine_entry(all_seams, service_sigs):
    """The manifest entry of the engine module (docs/module-abi.md, section 19): the services, network and world view calls and the parsers it
    answers, with the kinds of the imports it answers (a parser's record handle is the record's address), the host's load bracket and the files
    calls the parsers read with; no outbox, no budgets and no build in this repository."""
    entries = {s[0]: Slot(ENGINE, *s, Schema()) for s in seam_slots("engine.h", "EngineEntries")}
    network = [s.name for s in all_seams["network"]]
    world = engine_world_calls(all_seams)
    want = ENGINE_SERVICES + network + ENGINE_HOST_SLOTS + list(world) + ENGINE_PARSERS + ENGINE_SETUP_SLOTS
    if list(entries) != want:
        sys.exit(f"interfaces/engine.h: EngineEntries is {list(entries)}, not the services {ENGINE_SERVICES}, the network calls in network.h's order, "
                 f"{ENGINE_HOST_SLOTS}, the world view calls {list(world)}, the parsers {ENGINE_PARSERS} and {ENGINE_SETUP_SLOTS}")
    parsers = {name: ([("linear" if kind == "handle" else kind) for kind in args], result)
               for name, (args, result) in import_signatures("services", ENGINE_PARSERS, all_seams, service_sigs).items()}
    slots = {**import_signatures("services", ENGINE_SERVICES, all_seams, service_sigs), **import_signatures("network", network, all_seams, service_sigs),
             **{name: call_signature(entries[name]) for name in ENGINE_HOST_SLOTS}, **world, **parsers,
             **{name: call_signature(entries[name]) for name in ENGINE_SETUP_SLOTS}}
    for name, (args, result) in slots.items():
        declared = call_signature(entries[name])
        if len(declared[0]) != len(args) or any(("f" in a) != ("f" in b) for a, b in zip(declared[0] + [declared[1]], args + [result])) \
                or (declared[1] == "void") != (result == "void"):
            sys.exit(f"interfaces/engine.h: {name} is declared {declared}, which does not fit the kinds {[args, result]} of the import it answers")
    calls = {s[0]: Slot(ENGINE_HOST_GROUP, *s, Schema()) for s in seam_slots("engine.h", "EngineHostCalls")}
    entry = {"name": ENGINE, "interface": ENGINE, "layout": wasm_modules.LAYOUT_VERSION}
    entry["data_base"] = ENGINE_DATA_BASE
    entry["table_base"] = ENGINE_TABLE_BASE
    entry["blocked"] = ENGINE_BLOCKED
    entry["exports"] = want
    entry["data"] = list(ENGINE_WORDS)
    entry["slots"] = slots
    entry["imports"] = {ENGINE_HOST_GROUP: {name: call_signature(slot) for name, slot in calls.items()},
                        "files": import_signatures("files", ENGINE_FILES, all_seams, service_sigs)}
    return entry


def entries(schema, all_seams, game):
    old = {m["name"]: m for m in game["modules"]}
    services = service_names()
    sim_events = sim_event_callers()
    service_sigs = game["signatures"]["services"]
    out = [engine_entry(all_seams, service_sigs)]
    for index, subsystem in enumerate(MODULES):
        slots = all_seams[subsystem]
        engine = {s.name: r for s in slots if (r := schema.engine_reason(subsystem, s.name)) is not None}
        exports = [s.name for s in slots if s.name not in engine]
        imports = module_imports(subsystem, schema, all_seams, services, sim_events)
        region = any(spec.get("mode") == "region" for s in slots for spec in s.specs)
        entry = {"name": subsystem, "interface": subsystem, "layout": wasm_modules.LAYOUT_VERSION}
        keep = old.get(subsystem, {})
        for key in ("fuel_budget", "size_budget"):
            if key in keep:
                entry[key] = keep[key]
        entry["data_base"] = FIRST_DATA_BASE + index * WINDOW
        entry["table_base"] = FIRST_TABLE_BASE + index * TABLE_SLOTS
        for key in ("cxx", "c"):
            if key in keep:
                entry[key] = keep[key]
        if subsystem in BLOCKED:
            entry["blocked"] = BLOCKED[subsystem]
        entry["exports"] = exports
        entry["data"] = [w for w in WORDS if w not in NO_WORDS.get(subsystem, ())] + ([REGION_WORD] if region else [])
        if engine:
            entry["engine"] = engine
        by_name = {s.name: s for s in slots}
        entry["slots"] = {n: by_name[n].signature() for n in exports}
        entry["imports"] = {group: import_signatures(group, names, all_seams, service_sigs) for group, names in imports.items()}
        optional = optional_imports(subsystem, schema, all_seams, service_sigs)
        if optional:
            entry["optional_imports"] = optional
        publishes = {str(k): v for k, v in sorted(wasm_modules.routed_kinds(subsystem).items())}
        if publishes:
            entry["publishes"] = publishes
        out.append(entry)
    out.append(presentation_entry(len(MODULES)))
    return out


def updated_manifest(schema, all_seams):
    game = wasm_modules.game_manifest()
    modules = entries(schema, all_seams, game)
    out = {}
    for key, value in game.items():
        if key == "layout":
            value = wasm_modules.LAYOUT_VERSION
        elif key == "window":
            value = WINDOW
        elif key == "table_size":
            value = FIRST_TABLE_BASE + (len(MODULES) + 1) * TABLE_SLOTS
        elif key == "modules":
            value = modules
        out[key] = value
    return wasm_modules.with_majors(out, wasm_modules.header_majors())


class Writer:
    def __init__(self):
        self.lines = []

    def __call__(self, line=""):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines).rstrip("\n") + "\n"


EVENT_CAPS = None


def event_cap(header_type):
    import traceschema
    module = next((m for m in traceschema.EVENT_MODULES if m.header == header_type), None)
    if module is None:
        return f"sizeof({header_type})"
    sizes = [f"sizeof({module.header})"]
    for kind, struct in module.payloads.items():
        if struct is not None and "_EFFECT_" not in kind:
            sizes.append(f"sizeof({struct})")
    expr = sizes[0]
    for size in sizes[1:]:
        expr = f"GlueMax({expr}, {size})"
    return expr


RESULT_IS_BYTES = {("pathfinding", "Poll"): "out"}


def counted_size(subsystem, slot, name, mode, spec, base):
    """The bytes of an out buffer to copy back when the slot's result says how much of it the module wrote, else None."""
    if slot.ret == "void" or pointer(slot.ret):
        return None
    limit = spec.get("length") or spec.get("capacity") or spec.get("count")
    if mode == "units-buffer":
        return f"GlueCount(slotArgs[0].i32, {limit}) * sizeof({base})"
    if mode == "bytes-out" and "resultElem" in spec:
        return f"GlueCount(slotArgs[0].i32, {limit}) * {replayschema.elem_size(spec['resultElem'])}"
    if RESULT_IS_BYTES.get((subsystem, slot.name)) == name:
        return f"GlueCount(slotArgs[0].i32, {limit})"
    return None


def slot_thunk(w, subsystem, index, slot, glue):
    """The native function the seam holds in WASM mode for one module slot."""
    w(f"{slot.decl(f'Glue{pascal(subsystem)}{slot.name}')}")
    w("{")
    hosted = HOSTED_REGIONS.get(subsystem)
    w(f"    GlueModule* glue = &{glue};")
    if hosted and slot.name == "Init":
        w(f"    {hosted[0]};")
    w("    unsigned mark = GlueScratchMark(glue);")
    count = max(len(slot.params), 0 if slot.ret == "void" else 1)
    w(f"    wasmtime_val_raw_t slotArgs[{max(count, 1)}];")
    w("    slotArgs[0].i64 = 0;")
    after = []
    capped = {}
    for i, ((ctype, name), spec) in enumerate(zip(slot.params, slot.specs)):
        mode = spec.get("mode")
        if mode == "event" and "sizeIndex" in spec:
            cap = event_cap(pointee(ctype).replace("const ", ""))
            size = slot.params[spec["sizeIndex"]][1]
            w(f"    unsigned {name}Size = {size} > {cap} ? (unsigned){cap} : (unsigned){size};")
            capped[spec["sizeIndex"]] = f"{name}Size"
    for i, ((ctype, name), spec) in enumerate(zip(slot.params, slot.specs)):
        mode = spec.get("mode")
        if i in capped:
            w(f"    slotArgs[{i}].i32 = (int){capped[i]};")
            continue
        if not pointer(ctype) and ctype.replace("const ", "").strip() in ("char", "signed char"):
            w(f"    slotArgs[{i}].i32 = ((int)(unsigned char){name} ^ 0x80) - 0x80;")
            continue
        if not pointer(ctype):
            field = scalar_field(ctype)
            cast = {"f64": "(double)", "f32": "(float)", "i32": "(int)"}[field]
            w(f"    slotArgs[{i}].{field} = {cast}{name};")
            continue
        base = pointee(ctype).replace("const ", "").strip()
        if mode == "handle":
            w(f"    slotArgs[{i}].i32 = (int)GlueHandleOf((void*){name});")
        elif mode == "text":
            w(f"    slotArgs[{i}].i32 = (int)GlueText(glue, {index}, {name});")
        elif mode == "load" and spec.get("load") in LOAD_DATA_KINDS:
            w(f"    slotArgs[{i}].i32 = (int)LoadAddress({name});")
        elif mode in ("object", "load", "pending", "weapon"):
            w(f"    slotArgs[{i}].i32 = (int)GlueObject(glue, {index}, {name});")
        elif mode == "array" and spec.get("dir") == "in":
            event = spec["from"]
            kinds = spec["count"]
            w(f"    unsigned {name}Count = 0;")
            for j, (kind, member) in enumerate(sorted(kinds.items())):
                struct, field = member.split(".")
                w(f"    {'if' if j == 0 else 'else if'} ({event}->kind == {kind})")
                w(f"        {name}Count = (unsigned)((const {struct}*){event})->{field};")
            w(f"    if ({name}Count > {spec['max']}u)")
            w(f"        {name}Count = {spec['max']}u;")
            w(f"    unsigned {name}At = GlueIn(glue, {index}, {name}, {name}Count * sizeof({spec['elem']}), 1);")
            w(f"    slotArgs[{i}].i32 = (int){name}At;")
        elif mode == "region":
            w(f"    glue->region = (void*){name};")
            w(f"    slotArgs[{i}].i32 = (int)GlueObject(glue, {index}, {name});")
        elif mode == "world":
            w(f"    glue->world = {name};")
            w(f"    slotArgs[{i}].i32 = 0;")
        elif mode == "event":
            size = f"{name}Size" if f"{name}Size" in capped.values() else f"sizeof({base})"
            w(f"    slotArgs[{i}].i32 = (int)GlueIn(glue, {index}, {name}, {size}, 1);")
        elif mode in ("bytes-in", "bytes-out", "units-buffer", "scratch", "structs"):
            length = spec.get("length") or spec.get("capacity") or spec.get("count")
            unit = "1" if mode in ("bytes-in", "bytes-out") else f"sizeof({base})"
            if mode == "bytes-out" and "resultElem" in spec:
                unit = str(replayschema.elem_size(spec["resultElem"]))
            size = f"(unsigned)({length}) * {unit}"
            copy_in = 1 if mode in ("bytes-in", "structs") else 0
            w(f"    unsigned {name}At = GlueIn(glue, {index}, {name}, {size}, {copy_in});")
            w(f"    slotArgs[{i}].i32 = (int){name}At;")
            if mode != "bytes-in" and not ctype.startswith("const "):
                counted = counted_size(subsystem, slot, name, mode, spec, base)
                after.append(f"    GlueOut((void*){name}, {name}At, {counted or size});")
        elif mode == "outptr":
            kind_base = ctype.replace("const ", "").rstrip("*").strip()
            w(f"    unsigned {name}At = GlueIn(glue, {index}, *{name}, sizeof({kind_base}), 0);")
            w(f"    unsigned {name}Cell = {name}At;")
            w(f"    unsigned {name}CellAt = GlueIn(glue, {index}, &{name}Cell, sizeof({name}Cell), 1);")
            w(f"    slotArgs[{i}].i32 = (int){name}CellAt;")
            after.append(f"    GlueOutPtrCell(glue, {index}, (void**){name}, {name}CellAt, {name}At, sizeof({kind_base}));")
        elif not mode:
            w(f"    slotArgs[{i}].i32 = (int)GlueObject(glue, {index}, {name});")
        else:
            if base == "void":
                sys.exit(f"{subsystem}.{slot.name}: argument {name} is void* of mode {mode}, which the glue cannot size")
            direction = spec.get("dir", "in")
            if spec.get("byPointer") or ctype.startswith("const "):
                direction = "in"
            w(f"    unsigned {name}At = GlueIn(glue, {index}, {name}, sizeof({base}), {0 if direction == 'out' else 1});")
            w(f"    slotArgs[{i}].i32 = (int){name}At;")
            fields = record_pointers(base)
            if direction == "inout" and any(text for _, text in fields):
                sys.exit(f"{subsystem}.{slot.name}: argument {name} is copied both ways and has a char* field, which would point into scratch after the call")
            if direction == "out" and fields:
                w(f"    GlueZero({name}, {name}At, sizeof({base}));")
            if direction != "out":
                for field, text in fields:
                    w(f"    GlueInPointer(glue, {index}, {name}, {name}At, offsetof({base}, {field}), {1 if text else 0});")
            if direction != "in":
                after.append(f"    GlueOut((void*){name}, {name}At, sizeof({base}));")
                for field, _ in fields:
                    after.append(f"    GlueOutPointer(glue, {index}, (void*){name}, offsetof({base}, {field}));")
    w(f"    GlueCall(glue, {index}, slotArgs, {count});")
    if hosted and slot.name == "Shutdown":
        w(f"    {hosted[1]};")
    for line in after:
        w(line)
    w("    GlueScratchRelease(mark);")
    if slot.ret != "void":
        if pointer(slot.ret):
            in_block = 0 if slot.result.get("mode") == "text" else 1
            w(f"    return ({slot.ret})GlueResult(glue, {index}, (unsigned)slotArgs[0].i32, {in_block});")
        else:
            field = scalar_field(slot.ret)
            w(f"    return ({slot.ret})slotArgs[0].{field};")
    w("}")
    w()


def timed_native(w, subsystem, index, slot, glue, native):
    w(f"{slot.decl(f'Glue{pascal(subsystem)}Timed{slot.name}')}")
    w("{")
    w("    unsigned long long start = GlueTimedStart();")
    call = f"{native}->{slot.name}({', '.join(n for _, n in slot.params)})"
    if slot.ret == "void":
        w(f"    {call};")
        w(f"    GlueTimed(&{glue}, {index}, start);")
    else:
        w(f"    {slot.ret} result = {call};")
        w(f"    GlueTimed(&{glue}, {index}, start);")
        w("    return result;")
    w("}")
    w()


def import_thunk(w, group, slot, function):
    """The host function of one interface import: module addresses in, the seam's slot (or the scheduled service), the result out."""
    label = f"{group}.{slot.name}"
    w(f"const char* __cdecl {function}(wasmtime_val_raw_t* a)")
    w("{")
    names = []
    fixups = []
    cells = []
    records = []
    specs = [dict(s, **s.get("import", {})) for s in slot.specs]
    for i, ((ctype, name), spec) in enumerate(zip(slot.params, specs)):
        if not pointer(ctype):
            field = scalar_field(ctype)
            w(f"    {ctype} {name} = ({ctype})a[{i}].{field};")
        elif spec.get("mode") == "handle":
            w(f"    void* {name}Native;")
            w(f"    const char* {name}Error = GlueLiveOf(\"{label}\", (unsigned)a[{i}].i32, &{name}Native);")
            w(f"    if ({name}Error != nullptr)")
            w(f"        return {name}Error;")
            w(f"    {ctype} {name} = ({ctype}){name}Native;")
        elif spec.get("mode") == "outptr":
            base = pointee(pointee(ctype))
            w(f"    if (const char* error = GlueRangeError(\"{label}\", \"argument {i} is null or outside the module memory\", (unsigned)a[{i}].i32, sizeof(unsigned)))")
            w("        return error;")
            w(f"    unsigned* {name}Cell = (unsigned*)GlueLinear((unsigned)a[{i}].i32);")
            w(f"    if (const char* error = GlueRangeError(\"{label}\", \"the cell of argument {i} is null or points outside the module memory\", *{name}Cell, sizeof({base})))")
            w("        return error;")
            w(f"    {base}* {name}To = ({base}*)GlueLinear(*{name}Cell);")
            w(f"    {ctype} {name} = &{name}To;")
            cells.append(name)
        elif (group, slot.name, name) in LOAD_DATA_ARGS:
            w(f"    GLUE_NEED(\"{label}\", {i});")
            w(f"    {ctype} {name} = ({ctype})LoadNativeModel((unsigned)a[{i}].i32);")
        elif (group, slot.name, name) in FILE_RANGES:
            w(f"    if (const char* error = GlueRangeError(\"{label}\", \"argument {i} is null or outside the module memory\", (unsigned)a[{i}].i32, {FILE_RANGES[(group, slot.name, name)]}))")
            w("        return error;")
            w(f"    {ctype} {name} = ({ctype})GlueLinear((unsigned)a[{i}].i32);")
        elif spec.get("mode") == "scalar" and spec.get("dir") == "out" and (group, slot.name) in WRITTEN_UNCONDITIONALLY:
            w(f"    if (const char* error = GlueRangeError(\"{label}\", \"argument {i} is null or outside the module memory\", (unsigned)a[{i}].i32, sizeof({pointee(ctype)})))")
            w("        return error;")
            w(f"    {ctype} {name} = ({ctype})GlueLinear((unsigned)a[{i}].i32);")
        else:
            if group in WORLD_VIEWS and spec.get("dir") == "out" and not ctype.startswith("const ") and not pointee(ctype).endswith("*"):
                w(f"    GLUE_NEED_ROOM(\"{label}\", {i}, sizeof({pointee(ctype)}));")
            else:
                w(f"    GLUE_NEED(\"{label}\", {i});")
            w(f"    {ctype} {name} = ({ctype})GlueLinear((unsigned)a[{i}].i32);")
            if pointee(ctype).endswith("*"):
                fixups.append(name)
            elif spec.get("dir") == "out" and not ctype.startswith("const ") and record_pointers(pointee(ctype)):
                records.append((name, pointee(ctype), spec.get("when")))
        names.append(name)
    scheduled = next((call for _, (g, s, call) in SCHEDULED.items() if g == group and s == slot.name), None)
    if scheduled is not None:
        call = scheduled.format(*names)
    elif group in WORLD_VIEWS:
        struct = WORLD_VIEWS[group][1]
        if group == "pathworld":
            target = "g_seams.pathworld"
        else:
            target = f"((const {struct}*)GlueActive()->world)"
            w("    if (GlueActive() == nullptr || GlueActive()->world == nullptr)")
            w(f"        return GlueImportError(\"{label}\", \"the world view is not set\");")
        call = f"{target}->{slot.name}({', '.join(names)})"
        if slot.name not in ("Emit", "BeginSearch", "EndSearch"):
            w(f"    if (GlueWorldCallRefused(\"{slot.name}\")) {{")
            w("        a[0].i64 = 0;")
            w("        return nullptr;")
            w("    }")
    else:
        call = f"g_seams.{group}->{slot.name}({', '.join(names)})"
    if slot.ret == "void":
        w(f"    {call};")
    else:
        w(f"    {slot.ret} result = {call};")
    for name in fixups:
        w(f"    if ({name} != nullptr) {{")
        w("        unsigned address;")
        w(f"        const char* error = GlueAddressOf(\"{label}\", *(void**){name}, 0, &address, \"pointer\");")
        w("        if (error != nullptr)")
        w("            return error;")
        w(f"        *(unsigned*){name} = address;")
        w("    }")
    for name, base, when in records:
        if when not in (None, "result != 0"):
            sys.exit(f"{label}: argument {name} is written '{when}', which the glue cannot test")
        for field, _ in record_pointers(base):
            pad = "    " if when else ""
            if when:
                w("    if (result != 0) {")
            w(f"{pad}    if (const char* error = GlueOutRecordPointer(\"{label}\", {name}, offsetof({base}, {field})))")
            w(f"{pad}        return error;")
            if when:
                w("    }")
    for name in cells:
        w("    {")
        w("        unsigned address;")
        w(f"        const char* error = GlueAddressOf(\"{label}\", {name}To, 0, &address, \"pointer\");")
        w("        if (error != nullptr)")
        w("            return error;")
        w(f"        *{name}Cell = address;")
        w("    }")
    if slot.ret != "void":
        if pointer(slot.ret):
            in_block = 0 if slot.result.get("mode") == "text" else 1
            w("    unsigned address;")
            noun = {"weapon": "weapon", "object": "object", "region": "region"}.get(slot.result.get("mode"), "pointer")
            w(f"    const char* error = GlueAddressOf(\"{label}\", (const void*)result, {in_block}, &address, \"{noun}\");")
            w("    a[0].i32 = (int)address;")
            w("    return error;")
            w("}")
            w()
            return
        field = scalar_field(slot.ret)
        cast = {"f64": "(double)", "f32": "(float)", "i32": "(int)"}[field]
        w(f"    a[0].{field} = {cast}result;")
    w("    return nullptr;")
    w("}")
    w()


def letters(signature):
    args, ret = signature
    code = {"int": "i", "linear": "i", "block": "i", "handle": "i", "scratch": "i", "f32": "f", "f64": "d", "i64": "I"}
    return "".join(code[k] for k in args) + ">" + ("" if ret == "void" else code[ret])


def tables(manifest, all_seams, digest):
    import routes

    w = Writer()
    w("#include <stddef.h>")
    w("#include <wasmtime.h>")
    w("#include \"../units/unit_def.h\"")
    w("#include \"../map/tnt_info.h\"")
    w("#include \"../../interfaces/host.h\"")
    w("#include \"../util/vec3.h\"")
    w("#include \"../util/angles.h\"")
    for header in ("wind_meteors", "economy", "features", "ai", "pathfinding", "weapons", "targeting", "los_radar", "orders",
                   "units", "players", "map", "scripts", "movement", "mission", "network", "ref", "rand_stream", "services", "seams"):
        w(f"#include \"../../interfaces/{header}.h\"")
    w("#include \"../util/engine_services.h\"")
    w("#include \"../state/load_data.h\"")
    w("#include \"module_glue.h\"")
    w()
    w("namespace {")
    w()
    w("unsigned GlueCount(int result, int limit)")
    w("{")
    w("    return result < 0 ? 0u : result > limit ? (unsigned)limit : (unsigned)result;")
    w("}")
    w()
    w("constexpr unsigned GlueMax(unsigned a, unsigned b)")
    w("{")
    w("    return a > b ? a : b;")
    w("}")
    w()
    defs = []
    simulated = [entry for entry in manifest["modules"] if entry["name"] in MODULES]
    for entry in simulated:
        subsystem = entry["name"]
        p = pascal(subsystem)
        seam_type = next(s for s in re.findall(r"^struct (\w+Seam) {", read(os.path.join(INTERFACES, subsystem + ".h")), re.M))
        slots = {s.name: s for s in all_seams[subsystem]}
        exports = entry["exports"]
        glue = f"s_{camel(subsystem)}Glue"
        native = f"s_{camel(subsystem)}Native"
        w(f"const char* const k{p}Slots[] = {{")
        for name in exports:
            w(f"    \"{name}\",")
        w("};")
        w(f"wasmtime_func_t s_{camel(subsystem)}Funcs[{len(exports)}];")
        w(f"GlueTiming s_{camel(subsystem)}Timing[{len(exports)}];")
        w(f"extern GlueModule {glue};")
        w(f"const {seam_type}* {native};")
        w(f"{seam_type} s_{camel(subsystem)}Seam;")
        w(f"{seam_type} s_{camel(subsystem)}Timed;")
        w()
        for index, name in enumerate(exports):
            slot_thunk(w, subsystem, index, slots[name], glue)
        for index, name in enumerate(exports):
            timed_native(w, subsystem, index, slots[name], glue, native)
        field = subsystem
        w(f"void {p}UseSeam(GlueModule* glue)")
        w("{")
        w("    (void)glue;")
        w(f"    if (g_seams.{field} == &s_{camel(subsystem)}Seam)")
        w("        return;")
        w(f"    {native} = g_seams.{field};")
        w(f"    s_{camel(subsystem)}Seam = *{native};")
        for name in exports:
            w(f"    s_{camel(subsystem)}Seam.{name} = Glue{p}{name};")
        w(f"    g_seams.{field} = &s_{camel(subsystem)}Seam;")
        w("}")
        w()
        w(f"void {p}TimeNative()")
        w("{")
        w(f"    {native} = g_seams.{field};")
        w(f"    s_{camel(subsystem)}Timed = *{native};")
        for name in exports:
            w(f"    s_{camel(subsystem)}Timed.{name} = Glue{p}Timed{name};")
        w(f"    g_seams.{field} = &s_{camel(subsystem)}Timed;")
        w("}")
        w()
        outbox = f"SCHED_{subsystem.upper()}" if subsystem != "mission" else "-1"
        w(f"const GlueModuleDef k{p}Def = {{\"{subsystem}\", {outbox}, k{p}Slots, {len(exports)}, s_{camel(subsystem)}Funcs, "
          f"s_{camel(subsystem)}Timing, {p}UseSeam, {p}TimeNative, {1 if wasm_modules.is_blocked(entry) else 0}, "
          f"{0 if 'Emit' in recorded_services(subsystem) else 1}}};")
        w(f"GlueModule {glue} = {{&k{p}Def}};")
        w()
        defs.append(glue)
    imports = {}
    for entry in simulated:
        for table in wasm_modules.IMPORT_TABLES:
            for group, names in entry.get(table, {}).items():
                if group == "services":
                    continue
                for name in names:
                    imports.setdefault((group, name), names[name])
    functions = []
    for (group, name), signature in sorted(imports.items()):
        slot = next(s for s in all_seams[group] if s.name == name)
        function = f"GlueImport{pascal(group)}{name}"
        import_thunk(w, group, slot, function)
        functions.append((group, name, letters(signature), function))
    w("GlueModule* const kGlueModules[] = {")
    for glue in defs:
        w(f"    &{glue},")
    w("};")
    w()
    w("const GlueImport kGlueInterfaceImports[] = {")
    for group, name, sig, function in functions:
        w(f"    {{\"{group}\", \"{name}\", \"{sig}\", {function}}},")
    w("};")
    w()
    rows = sorted({(publisher, int(value)) for publisher, _kind, value, _sub, _how in routes.rows()},
                  key=lambda r: (MODULES.index(r[0]) if r[0] in MODULES else -1, r[1]))
    w("const GlueRoute kGlueRoutes[] = {")
    for publisher, value in rows:
        w(f"    {{SCHED_{publisher.upper()}, {value}}},")
    w("};")
    w()
    w("}")
    w()
    w(f"const char kGlueManifestDigest[] = \"{wasm_modules.MANIFEST_DIGEST_MARK.decode()}{digest}\";")
    w()
    w("const char* GlueManifestDigest()")
    w("{")
    w("    return kGlueManifestDigest + sizeof \"" + wasm_modules.MANIFEST_DIGEST_MARK.decode() + "\" - 1;")
    w("}")
    w()
    for function, kind, table in (("GlueModules", "GlueModule* const", "kGlueModules"),
                                  ("GlueInterfaceImports", "const GlueImport", "kGlueInterfaceImports"),
                                  ("GlueRoutes", "const GlueRoute", "kGlueRoutes")):
        w(f"{kind}* {function}(unsigned* count)")
        w("{")
        w(f"    *count = sizeof {table} / sizeof {table}[0];")
        w(f"    return {table};")
        w("}")
        w()
    return w.text()


def build():
    schema = Schema()
    all_seams = seams(schema)
    manifest = updated_manifest(schema, all_seams)
    text = wasm_modules.manifest_text(manifest)
    return text, tables(manifest, all_seams, wasm_modules.manifest_digest(text.encode()))


def load_data_mismatches(all_seams):
    """The slot arguments of LOAD_DATA_ARGS that the schema does not annotate as load data, except the listed ones.

    A slot the host calls takes its argument through LoadAddress only when the schema says mode load;
    the import side reads LOAD_DATA_ARGS alone, so a slot missing from the schema would pass a block object.
    """
    found = []
    for subsystem, slots in all_seams.items():
        for slot in slots:
            for (ctype, pname), spec in zip(slot.params, slot.schema_specs):
                key = (subsystem, slot.name, pname)
                if key in LOAD_DATA_ARGS and key not in LOAD_DATA_RECORDED_AS_OBJECT and spec.get("mode") != "load":
                    found.append(key)
    return sorted(found)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bad = load_data_mismatches(seams(Schema()))
    if bad:
        for subsystem, slot, arg in bad:
            print(f"{subsystem}.{slot}: argument {arg} is in LOAD_DATA_ARGS but the schema does not annotate it mode load")
        return 1
    manifest_text, tables_text = build()
    targets = [(wasm_modules.GAME_MODULES, manifest_text), (TABLES, tables_text)]
    stale = []
    for path, text in targets:
        current = read(path) if os.path.exists(path) else None
        if current == text:
            continue
        if args.write:
            with open(path, "w", newline="\n") as f:
                f.write(text)
            print(f"wrote {os.path.relpath(path, ROOT)}")
        else:
            stale.append(os.path.relpath(path, ROOT))
    if stale:
        print(f"stale: {', '.join(stale)}: run uv run tools/wasm_glue.py --write")
        return 1
    if args.check:
        print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
