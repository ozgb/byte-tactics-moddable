"""data/routes.csv: the scheduler's route table as data, one row per event a route delivers, in the order of src/game/routes.cpp.

    uv run tools/routes.py --write   # regenerate data/routes.csv
    uv run tools/routes.py --check   # exit 1 when the file differs from the routes and their handlers, or a row is wrong

Columns: publisher, kind, value, subscriber, delivery, subscriber_kind, subscriber_value, mapping. Publisher and subscriber are the
lower-case subsystem names of docs/schedule.md, kind is the enumerator of interfaces/ and value its integer, delivery is synchronous
or queued. The last three say what the subscriber is handed: the kind of the event it gets (or the slot it is called through),
its value, and how each field of that event is filled from the publisher's payload (docs/schedule.md, "Routes").

The route table names the handler of each route (src/game/routes.cpp); the handlers are in src/seams/*_world.cpp. A handler that
only reads the effect and builds the subscriber's own event is read by this tool; the few that do more are described in HAND,
each with the digest of the handler it describes, so that a change to the handler fails the check until the row is read again.
"""

from __future__ import annotations

import argparse
import csv
import functools
import hashlib
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import schedule
import traceschema

ROOT = schedule.ROOT
OUTPUT = ROOT / "data" / "routes.csv"
SEAMS = ROOT / "src" / "seams"
COLUMNS = ["publisher", "kind", "value", "subscriber", "delivery", "subscriber_kind", "subscriber_value", "mapping"]
BASE_COLUMNS = COLUMNS[:5]
AS_PUBLISHED = "as published"

ROUTE_ENTRY = re.compile(r"\{SCHED_(\w+), (\w+), SCHED_(\w+), (\w+), ([01])\}")
HANDLER_SIGNATURE = re.compile(r"\(const void\* event, unsigned int size\)")
FUNCTION = re.compile(r"^(?:static )?[A-Za-z_][\w:<>*& ]*?[ *&](\w+)\(([^;{}]*)\)\s*\{", re.M)
WIDE_CAST = re.compile(r"\(\s*(?:unsigned\s+int|int|unsigned)\s*\)")
INBOX_BODY = re.compile(r"const (\w+)\* e = static_cast<const \1\*>\(event\); Harness(\w+)Event\(e, size, g_seams\.(\w+)->Apply\(e, size\)\)")
INTEGRAL = {"int", "unsigned int", "unsigned", "EconUnit", "EconType", "PathUnit", "PathHandle"}
EFFECT_FIELD = re.compile(r"\beffect->(?:h\.)?(\w+(?:\.\w+)*)")
SIZE_GUARD = re.compile(r"if \(size < sizeof\((\w+)\)\) return")
EFFECT_CAST = re.compile(r"const (\w+)\* effect = static_cast<const \w+\*>\(event\)")
EVENT_VAR = re.compile(r"(\w+) e(?: = (\w+)HeaderOf\((\w+)\))?")
HEADER_SET = re.compile(r"e\.h = \w+HeaderOf\((\w+)\)")
KIND_SET = re.compile(r"e\.h\.kind = (\w+)")
FIELD_SET = re.compile(r"e\.(\w+(?:\.\w+)*)(?:\[(\d+)\])? = (.+)", re.S)
MEMCPY = re.compile(r"memcpy\(e\.(\w+), effect->(\w+(?:\.\w+)*), sizeof\(e\.\w+\)\)")
STRNCPY = re.compile(r"strncpy\(e\.(\w+), (.+), sizeof\(e\.\w+\) - 1\)", re.S)
INBOX_CALL = re.compile(r"(\w+)Inbox\(&e, sizeof\(e\)\)")
HEX_SUFFIX = re.compile(r"\b(0x[0-9a-fA-F]+|\d+)[uU]\b")

RULES = {
    "(effect->enemyDamage>effect->friendlyDamage*2)?0x4000:0x2000": "hit_notice_bit",
    "(unsignedshort)NoticeBit(effect->kind)": "notice_bit",
    "((effect->rate&3)<<2)": "move_rate_bits",
    "(effect->movement<<18)|(effect->firing<<20)": "ai_state_bits",
    "(char*)&g_game->defs[effect->type].unitname[0]": "unit_type_name",
}

RULE_HELPERS = {"NoticeBit": "1a55ca54babb"}

INBOX_PINNED = {"UnitsInbox": "7eab13eee482", "WindMeteorsInbox": "d2561fe4f174"}

PINS = {
    ("src/game/units_events.h", "UnitsHeaderOf"): "57c68563200e",
    ("src/game/orders_events.h", "OrdersHeaderOf"): "bca6a13c0e7b",
    ("src/game/scripts_events.h", "ScriptsHeaderOf"): "826b10a6fc58",
    ("src/game/scripts_events.h", "ScriptsStartOf"): "73b83786f69b",
    ("src/game/weapons_events.h", "WeaponsHeaderOf"): "eb6d7bc184b3",
    ("src/game/map_events.h", "MapPassMapsOf"): "623dccb5c0d3",
    ("link/data.cpp", "g_takeDamageScriptName"): "9eeee18d7c63",
    ("link/data.cpp", "g_hitByWeaponScriptName"): "95dffb8aa0e8",
    ("link/data.cpp", "g_fireScriptNames"): "bc5868b44123",
    ("link/data.cpp", "g_aimScriptNames"): "280aba5fd14b",
}

RULE_DOCS = {
    "hit_notice_bit": "0x4000 when enemyDamage is greater than friendlyDamage * 2, else 0x2000; both fields are signed 32-bit integers, "
                       "the product is computed in 32 bits and wraps (two's complement), and the comparison is signed.",
    "notice_bit": "The dirty bit that tells a unit's orders of a weapon notice: 0x400 for kind WEAPONS_EFFECT_SHOT_FIRED, "
                  "0x800 for WEAPONS_EFFECT_COMMAND_SHOT_FIRED, and 0x1000 for any other kind (WEAPONS_EFFECT_OUT_OF_REACH).",
    "move_rate_bits": "The two bits of rate, moved to bits 2 and 3: (rate & 3) << 2.",
    "ai_state_bits": "(movement << 18) | (firing << 20), computed on 32-bit values and not masked: movement and firing are 0 to 2, "
                     "so they occupy bits 18 to 19 and 20 to 21.",
    "unit_type_name": "The name of the unit type whose index is type, as the unit definitions give it, as text of at most 31 characters.",
    "weapons_script_form": "SCRIPTS_START_BY_NAME_WITH_ARGS when withArgs is 1, else SCRIPTS_START_BY_NAME.",
    "weapons_script_name": "The name of the unit script a WeaponsScript stands for: FirePrimary, FireSecondary and FireTertiary for "
                           "WEAPONS_SCRIPT_FIRE_PRIMARY to WEAPONS_SCRIPT_FIRE_TERTIARY; AimPrimary, AimSecondary and AimTertiary for "
                           "WEAPONS_SCRIPT_AIM_PRIMARY to WEAPONS_SCRIPT_AIM_TERTIARY; RockUnit, SetMaxReloadTime, HitByWeapon and "
                           "TakeDamage for WEAPONS_SCRIPT_ROCK_UNIT, WEAPONS_SCRIPT_SET_MAX_RELOAD_TIME, WEAPONS_SCRIPT_HIT_BY_WEAPON "
                           "and WEAPONS_SCRIPT_TAKE_DAMAGE; the empty text for any other script. The event is published in every case.",
    "orders_script_form": "SCRIPTS_START_BY_NAME_WITH_ARGS for ORDERS_SCRIPT_BY_NAME_WITH_ARGS, SCRIPTS_START_BY_INDEX_WITH_ARGS for "
                          "ORDERS_SCRIPT_BY_INDEX_WITH_ARGS, and SCRIPTS_START_BY_NAME for any other form.",
    "movement_script_known": "Whether script is one of the five MovementScript values, 0 to 4; when it is not, nothing is published.",
    "movement_script_name": "The name of the unit script a MovementScript stands for: StartMoving, StopMoving, MoveRate1, MoveRate2 and "
                            "MoveRate3 for MOVEMENT_SCRIPT_START_MOVING to MOVEMENT_SCRIPT_MOVE_RATE_3.",
    "unit_has_script": "Whether the unit has a script; when it has none, nothing is published.",
    "share_resource": "1 when resources has the bit ECON_METAL (2) set, else 0.",
    "share_amount": "metal when resources has the bit ECON_METAL (2) set, else energy.",
    "narrow16": "The value reduced to a 16-bit signed integer (its low 16 bits, sign-extended).",
    "stance_fields": "The bits of fields that are ORDERS_STANCE_MOVE, ORDERS_STANCE_FIRE or ORDERS_STANCE_GROUP, as the "
                     "UNITS_STANCE_MOVE, UNITS_STANCE_FIRE or UNITS_STANCE_GROUP bit; no other bit is kept.",
}

HAND = {
    "ScriptsOnWeaponsStartScript": {
        "helpers": ("WeaponsScriptName", "ScriptsWorldStartOf"), "digest": "7354a53bb82a",
        "rows": [("SCRIPTS_START", "unit=unit; form=@weapons_script_form(withArgs); name=@weapons_script_name(script); index=0; "
                                   "callback=callback; update=update; count=count; args=args")]},
    "ScriptsOnOrdersStartScript": {
        "helpers": ("ScriptsWorldStartOf",), "digest": "d9b99015ec49",
        "rows": [("SCRIPTS_START", "unit=unit; form=@orders_script_form(form); name=name; index=index; callback=callback; "
                                   "update=update; count=count; args=args")]},
    "ScriptsOnMovementStartScript": {
        "helpers": ("MovementScriptName", "ScriptsWorldStartOf"), "digest": "aaf4565e84b4",
        "rows": [("SCRIPTS_START", "when @movement_script_known(script); unit=unit; form=SCRIPTS_START_BY_NAME; "
                                   "name=@movement_script_name(script); index=0; callback=0; update=1; count=0")]},
    "ScriptsOnEconomyExtractor": {
        "helpers": ("ScriptsWorldStartOf",), "digest": "7c7b0d9d5cd0",
        "rows": [("SCRIPTS_START", 'when @unit_has_script(unit); unit=unit; form=SCRIPTS_START_BY_NAME_WITH_ARGS; name="SetSpeed"; '
                                   "index=0; callback=0; update=0; count=1; args[0]=metal")]},
    "ScriptsOnTargetingCleared": {
        "helpers": ("ScriptsWorldStartOf",), "digest": "2f9e1d8fc6f2",
        "rows": [("SCRIPTS_START", 'unit=unit; form=SCRIPTS_START_BY_NAME_WITH_ARGS; name="TargetCleared"; index=0; callback=0; '
                                   "update=0; count=1; args[0]=weapon")]},
    "PlayersOnEconomyShare": {
        "helpers": (), "digest": "d51d6342341a",
        "rows": [("PLAYERS_TRANSFER", "from=player; to=to; resource=@share_resource(resources); "
                                      "amount=@share_amount(resources,metal,energy); announce=1")]},
    "MapOnFeaturesPassMaps": {
        "helpers": (), "digest": "8964bfca27cf",
        "rows": [("MAP_PASS_MAPS", "cell[0]=@narrow16(x); cell[1]=@narrow16(z); size[0]=@narrow16(width); size[1]=@narrow16(height)")]},
    "UnitsOnOrdersSetStance": {
        "helpers": (), "digest": "baa15f077622",
        "rows": [("UNITS_SET_STANCE", "unit=unit; fields=@stance_fields(fields); moveOrder=moveOrder; fireOrder=fireOrder; group=group")]},
    "PathfindingOnMapCellsChanged": {
        "helpers": (), "digest": "9c6927e5e340",
        "rows": [("CellsChanged", "left=rect[0]; top=rect[1]; right=rect[2]; bottom=rect[3]; classes=classes; cause=cause")]},
    "PathfindingOnSetSearch": {"helpers": (), "digest": "d50edba38573", "rows": [("", AS_PUBLISHED)]},
    "OrdersOnCommand": {"helpers": (), "digest": "ef746d5a360f", "rows": [("", AS_PUBLISHED)]},
    "OrdersOnGroupCommand": {"helpers": (), "digest": "d5b6266f0e87", "rows": [("", AS_PUBLISHED)]},
}


class RouteError(ValueError):
    """A route, a handler or a row the tool cannot read."""


def strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def kind_values() -> dict[str, int]:
    """Per enumerator name of every enum of interfaces/: its value; an enumerator without `=` is the one before plus one."""
    return {name: value for name, (value, _header) in kind_table().items()}


def kind_table() -> dict[str, tuple[int, str]]:
    """Per enumerator name of every enum of interfaces/: its value and the stem of the header that declares it."""
    out: dict[str, tuple[int, str]] = {}
    for header in sorted(traceschema.INTERFACES.glob("*.h")):
        text = strip_comments(header.read_text(encoding="latin-1"))
        for m in re.finditer(r"\benum \w+ \{([^{}]*)\};", text):
            value = -1
            for member in m.group(1).split(","):
                name, eq, given = member.partition("=")
                name = name.strip()
                if not name:
                    continue
                try:
                    value = int(given.strip(), 0) if eq else value + 1
                except ValueError:
                    continue
                out[name] = (value, header.stem)
    return out


def functions(text: str) -> dict[str, tuple[str, str]]:
    """Per function defined in text at its left margin: its parameters and its body."""
    out = {}
    for m in FUNCTION.finditer(text):
        depth, i = 1, m.end()
        while depth and i < len(text):
            depth += (text[i] == "{") - (text[i] == "}")
            i += 1
        body = text[m.end():i - 1]
        out[m.group(1)] = (m.group(2), out[m.group(1)][1] + body if m.group(1) in out else body)
    return out


def sources() -> dict[str, tuple[str, str]]:
    """Every function of the seam glue and of the route table, by name."""
    out: dict[str, tuple[str, str]] = {}
    for path in sorted(SEAMS.glob("*_world.cpp")) + [ROOT / schedule.ROUTES]:
        out.update(functions(strip_comments(path.read_text(encoding="latin-1"))))
    return out


def handler_names(funcs: dict[str, tuple[str, str]]) -> set[str]:
    """The handlers (functions of a delivery's signature) of the seam glue, not those of the route table's own file."""
    names = set()
    for path in sorted(SEAMS.glob("*_world.cpp")):
        for name, (params, _body) in functions(strip_comments(path.read_text(encoding="latin-1"))).items():
            if HANDLER_SIGNATURE.search("(" + params + ")") and name in funcs:
                names.add(name)
    return names


def pin_text(path: str, name: str) -> str:
    """The text a PINS entry pins: the body of every function of that name in the file, or the line that defines the datum."""
    text = strip_comments((ROOT / path).read_text(encoding="latin-1"))
    if name in functions(text):
        return functions(text)[name][1]
    return "".join(re.findall(r"^[^\n;]*\b%s\b[^\n]*" % re.escape(name), text, re.M))


def check_pins(funcs: dict[str, tuple[str, str]]) -> None:
    """Fail when a helper a row relies on (a handler's callee, the data a name comes from, an Inbox that does more than pass
    an event on) changed since its row was read."""
    for helper, pinned in RULE_HELPERS.items():
        if digest(funcs[helper][1]) != pinned:
            raise RouteError("the helper %s changed since its rule in RULE_DOCS was read: read it again and set its digest in "
                             "RULE_HELPERS to %s" % (helper, digest(funcs[helper][1])))
    for name, pinned in INBOX_PINNED.items():
        if digest(funcs[name][1]) != pinned:
            raise RouteError("the inbox handler %s changed since its rows were read as `as published`: read it again and set its "
                             "digest in INBOX_PINNED to %s" % (name, digest(funcs[name][1])))
    for (path, name), pinned in PINS.items():
        text = pin_text(path, name)
        if not text or digest(text) != pinned:
            raise RouteError("%s in %s changed since the rows that rely on it were read: read it again and set its digest in PINS "
                             "to %s" % (name, path, digest(text)))


def check_inbox(name: str, body: str, subscriber: str) -> None:
    """An Inbox handler is a pass-through, a call of the subscriber's Apply with the event as it is, or is pinned."""
    if name in INBOX_PINNED:
        return
    m = INBOX_BODY.fullmatch(" ".join(body.replace(";", "; ").split()).rstrip("; "))
    if not m or m.group(3) != subscriber:
        raise RouteError("the inbox handler %s does more than call the Apply of %s with the event it was given: describe it in "
                         "INBOX_PINNED" % (name, subscriber))


def digest(text: str) -> str:
    """The digest a HAND entry pins a handler (and the helpers it names) with: its text without comments or white space."""
    return hashlib.sha256(re.sub(r"\s+", "", text).encode()).hexdigest()[:12]


def entries(source: str) -> list[tuple[str, str, str, str, bool]]:
    """The routes of a source in order: publisher, kind, subscriber, handler, synchronous."""
    return [(p.lower(), kind, s.lower(), handler, sync == "1") for p, kind, s, handler, sync in ROUTE_ENTRY.findall(source)]


def parse(source: str, values: dict[str, int]) -> list[list[str]]:
    """The base rows of a routes source; a kind that no interface enum declares is an error naming it."""
    rows = []
    for publisher, kind, subscriber, _handler, sync in entries(source):
        if kind not in values:
            raise ValueError("route kind %s is not an enumerator of any interface" % kind)
        rows.append([publisher, kind, str(values[kind]), subscriber, "synchronous" if sync else "queued"])
    return rows


def normal(expression: str, floats: bool = False) -> str:
    """An expression of a handler without suffixes or white space, and without the casts that change no bit: a cast to a 32-bit
    integer of integer fields. Any other cast stays in the text, so that the expression is no plain copy."""
    text = expression if floats else WIDE_CAST.sub("", expression)
    text = HEX_SUFFIX.sub(r"\1", text)
    return re.sub(r"\s+", "", text)


def source_fields(expression: str) -> list[str]:
    """The fields of the publisher's payload an expression reads, in order of first use."""
    seen: list[str] = []
    for field in EFFECT_FIELD.findall(expression):
        if field not in seen:
            seen.append(field)
    return seen


@functools.lru_cache(maxsize=None)
def struct_types(name: str) -> dict[str, str]:
    """The fields of an interface struct with their C types; the fields of its header and of a nested record count as its own."""
    text = "\n".join(strip_comments(p.read_text(encoding="latin-1")) for p in sorted(traceschema.INTERFACES.glob("*.h")))
    members = traceschema.parse_struct(text, name)
    if members is None:
        return {}
    out: dict[str, str] = {}
    for ctype, field, _count in members:
        nested = struct_types(ctype) if ctype.endswith("Header") or ctype in traceschema.EVENT_FLATTENED else {}
        if nested:
            out.update({(field + "." + k if field != "h" else k): v for k, v in nested.items()})
        else:
            out[field] = ctype
    return out


def item_of(field: str, expression: str, types: dict[str, str], copies: list[tuple[str, str]]) -> str:
    """The mapping item for a field set to an expression of the effect: a copy, a constant, or a named rule. `types` are the
    publisher's fields; a copy is added to `copies` for its types to be compared."""
    floats = any(types.get(f) == "float" for f in source_fields(expression))
    text = normal(expression, floats)
    m = re.fullmatch(r"effect->(?:h\.)?(\w+(?:\.\w+)*)", text)
    if m:
        copies.append((field, m.group(1)))
        return "%s=%s" % (field, m.group(1))
    if "effect->" not in text and "(" not in text:
        return "%s=%s" % (field, text)
    if text not in RULES:
        raise RouteError("a handler sets %s from `%s`, which no rule of RULES names" % (field, text))
    return "%s=@%s(%s)" % (field, RULES[text], ",".join(source_fields(expression)))


def derive(name: str, body: str) -> list[tuple[str, str, str, str]]:
    """What a plain handler builds: (subscriber kind, event struct, mapping, publisher struct) of its one event."""
    if "{" in body or "}" in body:
        raise RouteError("handler %s has a block: describe it in HAND" % name)
    guard = effect = kind = struct = inbox = None
    items: list[str] = []
    zeroed = False
    assigned: set[str] = set()
    copies: list[tuple[str, str]] = []
    types: dict[str, str] = {}
    for raw in body.split(";"):
        statement = " ".join(raw.split())
        if not statement:
            continue
        if m := SIZE_GUARD.fullmatch(statement):
            guard = m.group(1)
        elif m := EFFECT_CAST.fullmatch(statement):
            effect = m.group(1)
            types = struct_types(effect)
        elif statement.startswith("memset(&e,"):
            zeroed = True
        elif m := HEADER_SET.fullmatch(statement) or KIND_SET.fullmatch(statement):
            kind = m.group(1)
        elif (m := EVENT_VAR.fullmatch(statement)) and not statement.startswith(("return", "if")):
            struct, kind = m.group(1), m.group(3) or kind
        elif m := MEMCPY.fullmatch(statement):
            items.append("%s=%s" % (m.group(1), m.group(2)))
            copies.append((m.group(1), m.group(2)))
            assigned.add(m.group(1))
        elif m := STRNCPY.fullmatch(statement):
            items.append(item_of(m.group(1), m.group(2), types, copies))
            assigned.add(m.group(1))
        elif m := INBOX_CALL.fullmatch(statement):
            inbox = m.group(1).lower()
        elif m := FIELD_SET.fullmatch(statement):
            field = m.group(1)
            if field.startswith("h."):
                field = field[2:]
            index = "" if m.group(2) is None else "[%s]" % m.group(2)
            items.append(item_of(field + index, m.group(3), types, copies))
            assigned.add(field)
        else:
            raise RouteError("handler %s has a statement the tool does not read: `%s`; describe the handler in HAND" % (name, statement))
    if guard is None or effect is None or guard != effect:
        raise RouteError("handler %s does not start by refusing an effect smaller than the struct it reads" % name)
    if kind is None or struct is None or inbox is None:
        raise RouteError("handler %s does not build one event and hand it to an inbox" % name)
    built = struct_types(struct)
    for to, source in copies:
        a, b = built.get(to.split("[")[0]), types.get(source)
        if a is None or b is None:
            raise RouteError("handler %s copies %s to %s, a field one of the structs lacks" % (name, source, to))
        if (a in INTEGRAL) != (b in INTEGRAL) or (a not in INTEGRAL and a != b):
            raise RouteError("handler %s converts %s (%s) to %s (%s): describe it in HAND or name a rule" % (name, source, b, to, a))
    return [(kind, struct, "; ".join(items), effect, zeroed, inbox, assigned)]


def hand_rows(name: str, funcs: dict[str, tuple[str, str]]) -> list[tuple[str, str]]:
    """The (subscriber kind, mapping) rows HAND gives a handler, once its digest still equals the handler's."""
    entry = HAND[name]
    text = "".join(funcs[n][1] for n in (name,) + entry["helpers"])
    if digest(text) != entry["digest"]:
        raise RouteError("handler %s (or a helper of it) changed since its rows in HAND were read: read it again and set the "
                         "digest to %s" % (name, digest(text)))
    return entry["rows"]


def event_table() -> dict[int, tuple]:
    """Per kind value of every event module: (module, kind name, payload struct, field names) as traceschema gives them."""
    out: dict[int, tuple] = {}
    for module in traceschema.EVENT_MODULES:
        for value, (name, struct, _size, fields) in traceschema.event_kinds(module).items():
            out[value] = (module, name, struct, [f[0] for f in fields if f[0] != "outcome"])
    return out


def header_names(module) -> set[str]:
    """The fields of an event module's header struct."""
    text = traceschema.interface_text(module)
    return {name for name, *_rest in traceschema.event_fields(module, text, module.header)}


def top(name: str) -> str:
    """The field a mapping name starts with: `record.angles` and `pos[1]` are fields of `record` and `pos` in the payload."""
    return re.split(r"[.\[]", name, maxsplit=1)[0]


def uncovered(module, struct_fields: list[str], assigned: set[str]) -> list[str]:
    """The payload fields (not the header's) of an event that a handler neither sets nor zeroes."""
    named = {top(f) for f in assigned}
    return [f for f in struct_fields if f not in header_names(module) and top(f) not in named]


def slot_parameters(subscriber: str, slot: str) -> list[str] | None:
    """The parameter names of a slot of a subsystem's seam, or None when it has no such slot."""
    path = traceschema.INTERFACES / (subscriber + ".h")
    if not path.exists():
        return None
    for m in re.finditer(r"\(__stdcall\* (\w+)\)\(([^)]*)\)", strip_comments(path.read_text(encoding="latin-1"))):
        if m.group(1) == slot:
            return [part.split()[-1].lstrip("*") for part in m.group(2).split(",") if part.strip() and part.strip() != "void"]
    return None


def full_rows(source: str | None = None, funcs: dict[str, tuple[str, str]] | None = None) -> list[list[str]]:
    """Every row of data/routes.csv: the base columns of each route, and the event its handler builds, per event."""
    source = (ROOT / schedule.ROUTES).read_text() if source is None else source
    funcs = sources() if funcs is None else funcs
    table = kind_table()
    events = event_table()
    out: list[list[str]] = []
    check_pins(funcs)
    for publisher, kind, subscriber, handler, sync in entries(source):
        if kind not in table:
            raise RouteError("route kind %s is not an enumerator of any interface" % kind)
        base = [publisher, kind, str(table[kind][0]), subscriber, "synchronous" if sync else "queued"]
        where = "route %s %s to %s (handler %s)" % (publisher, kind, subscriber, handler)
        if handler not in funcs:
            raise RouteError("%s: no file of src/seams defines the handler" % where)
        if handler in HAND:
            for built, mapping in hand_rows(handler, funcs):
                built = built or kind
                out.append(base + [built, str(table[built][0]) if built in table else "", mapping])
        elif handler.endswith("Inbox"):
            check_inbox(handler, funcs[handler][1], subscriber)
            out.append(base + [kind, str(table[kind][0]), AS_PUBLISHED])
        else:
            for built, struct, mapping, effect, zeroed, inbox, assigned in derive(handler, funcs[handler][1]):
                if built not in table:
                    raise RouteError("%s builds %s, which no interface declares" % (where, built))
                if inbox != subscriber:
                    raise RouteError("%s hands its event to the %s inbox" % (where, inbox))
                module, _name, expected, fields = events[table[built][0]]
                if struct != expected:
                    raise RouteError("%s builds a %s for %s, whose payload is a %s" % (where, struct, built, expected))
                if kind in table and table[kind][0] in events and effect != events[table[kind][0]][2]:
                    raise RouteError("%s reads a %s, but the payload of %s is a %s" % (where, effect, kind, events[table[kind][0]][2]))
                missing = [] if zeroed else uncovered(module, fields, assigned)
                if missing:
                    raise RouteError("%s leaves %s of the %s unset and does not zero it" % (where, ", ".join(missing), struct))
                out.append(base + [built, str(table[built][0]), mapping])
    return out


def constant_ok(text: str, table: dict[str, tuple[int, str]]) -> bool:
    """Whether a mapping constant is a number, a double-quoted text, or enumerators of the interfaces joined by |."""
    if re.fullmatch(r"-?(?:0x[0-9a-fA-F]+|\d+)|\"[^\"]*\"", text):
        return True
    return all(part in table for part in text.split("|"))


def problems(table: list[list[str]], source: str | None = None) -> list[str]:
    """What is wrong with the rows of data/routes.csv as they stand, from the interface headers alone."""
    kinds = kind_table()
    events = event_table()
    out: list[str] = []
    used: set[str] = set()
    for row in table:
        where = "%s %s to %s" % (row[0], row[1], row[3])
        if len(row) != len(COLUMNS):
            out.append("%s: %d columns, not %d" % (where, len(row), len(COLUMNS)))
            continue
        publisher, kind, value, subscriber, _delivery, built, built_value, mapping = row
        items = [item.strip() for item in mapping.split(";")]
        published = events.get(int(value))
        if mapping == AS_PUBLISHED:
            if built != kind or built_value != value:
                out.append("%s: `as published` names %s %s, not the kind %s %s" % (where, built, built_value, kind, value))
            if kind not in kinds or kinds[kind][1] != subscriber and subscriber != "engine":
                out.append("%s: the subscriber has no header with %s" % (where, kind))
            continue
        if built_value == "":
            parameters = slot_parameters(subscriber, built)
            if parameters is None:
                out.append("%s: %s is no slot of %s" % (where, built, subscriber))
                continue
            names = [item.split("=", 1)[0] for item in items]
            if names != parameters:
                out.append("%s: the mapping names %s, but %s takes %s" % (where, names, built, parameters))
            fields = published[3] if published else None
        else:
            if built not in kinds or kinds[built][0] != int(built_value) or kinds[built][1] != subscriber:
                out.append("%s: %s %s is no kind of the header of %s" % (where, built, built_value, subscriber))
                continue
            target = events.get(int(built_value))
            fields = published[3] if published else None
            if target is not None:
                targets = {top(f) for f in target[3]}
                for item in items:
                    if item.startswith("when "):
                        continue
                    field = top(item.split("=", 1)[0])
                    if field not in targets:
                        out.append("%s: %s is no field of the payload of %s" % (where, field, built))
        for item in items:
            if item.startswith("when "):
                rule = item[5:]
                value_text = rule
            elif "=" in item:
                value_text = item.split("=", 1)[1]
            else:
                out.append("%s: `%s` is neither field=value nor when @rule(...)" % (where, item))
                continue
            m = re.fullmatch(r"@(\w+)\(([\w.,\[\]]*)\)", value_text)
            if m:
                used.add(m.group(1))
                args = [a for a in m.group(2).split(",") if a]
                sources_of = args
            elif item.startswith("when "):
                out.append("%s: `%s` is no rule" % (where, item))
                continue
            elif constant_ok(value_text, kinds):
                continue
            else:
                sources_of = [value_text]
            if fields is not None:
                known = {top(f) for f in fields}
                for name in sources_of:
                    if top(name) not in known:
                        out.append("%s: %s is no field of the payload of %s" % (where, name, kind))
    for rule in sorted(used - set(RULE_DOCS)):
        out.append("rule %s is used by a row and has no entry in RULE_DOCS" % rule)
    for rule in sorted(set(RULE_DOCS) - used):
        out.append("RULE_DOCS has the rule %s, which no row uses" % rule)
    return out


def unlisted_handlers(source: str, funcs: dict[str, tuple[str, str]]) -> list[str]:
    """The handlers of src/seams that no route of the table names."""
    named = {handler for _p, _k, _s, handler, _y in entries(source)}
    return sorted(handler_names(funcs) - named)


def rows() -> list[list[str]]:
    """The base rows of data/routes.csv: publisher, kind, value, subscriber, delivery, a row per route."""
    return parse((ROOT / schedule.ROUTES).read_text(), kind_values())


def render(table: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS if table and len(table[0]) == len(COLUMNS) else BASE_COLUMNS)
    writer.writerows(table)
    return out.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args()
    try:
        source = (ROOT / schedule.ROUTES).read_text()
        funcs = sources()
        table = full_rows(source, funcs)
    except ValueError as e:
        print("routes: %s" % e)
        return 1
    text = render(table)
    if args.write:
        OUTPUT.write_text(text)
        return 0
    found = unlisted_handlers(source, funcs) and ["%s is a handler of src/seams that no route names" % h
                                                  for h in unlisted_handlers(source, funcs)]
    current = list(csv.reader(OUTPUT.read_text().splitlines())) if OUTPUT.exists() else [[]]
    found = (found or []) + problems(current[1:], source)
    if found:
        print("\n".join("routes: " + line for line in found))
        return 1
    if OUTPUT.read_text() != text:
        print("data/routes.csv differs from src/game/routes.cpp and its handlers: run uv run tools/routes.py --write")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
