#!/usr/bin/env python3
"""Checks interfaces/presentation.h against the kit's docs and data: every kind of display item, sound request, raw input event
and interface command of the docs has its call or record in the header, and the header has none the docs lack.

    uv run tools/presentationcheck.py          # exits 1 and names each difference
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRAME_CALLS = {"FrameBegin", "FrameEnd", "Palette", "TargetCreate", "TargetFree", "Target", "Clip", "Picture", "PictureFromTarget", "Cursor"}
INTERFACE_EXTRA = {"Pause", "Console", "StartMatch", "RestoreSpeed", "LeaveMatch", "GraphicsRuntimeTooOld"}
NOT_IN_CSV = {"pixels", "cargo"}
MUSIC_KINDS = {"music_category": "SetCategory", "music_track": "PlayTrack", "narration": "StartNarration",
               "music_stop": "StopMusic", "music_pause": "PauseMusic", "music_resume": "ResumeMusic", "music_volume": "SetMusicVolume"}
MUSIC_ASKS = {"TrackCount", "Playing"}
HOST_INPUT = {"INTERFACE_TYPE", "DEBUG_KEYS", "CLOSE", "TRACK_END", "MUSIC_MODE", "MUSIC_PLAY", "MUSIC_STOP"}
CACHE = {"n": "FRESH", "k": "KEPT", "-": "NONE"}
DRAW = {"s": "STRUCTURE", "m": "MOVING", "t": "OWN", "z": "DEPTH", "u": "SEA_SHADOW", "n": "NO_SHADOW", "h": "WATER_SHADOW", "v": "NO_OUTLINE", "r": "NEW_SHADOW", "p": "NEW_PICTURE", "l": "NO_SHADING", "a": "NO_ANTI_ALIAS"}
KEY = {"UNIT": 0, "FEATURE": 1}
GAME_TYPE = {"CAMPAIGN": 1, "SKIRMISH": 2, "MULTIPLAYER": 3}
OPEN_CONTROLLER = "OPEN"
MATCH_EVENT = {"NONE": 0, "LOADED": 1, "ENDED": 2}


def camel(snake: str) -> str:
    """The member name of a snake_case kind."""
    return "".join(p.capitalize() for p in snake.split("_"))


def section(text: str, heading: str) -> str:
    """The text under a heading line, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip("#"))
    match = re.search(r"^%s\s*$(.*?)(?=^#{1,%d} |\Z)" % (re.escape(heading), level), text, re.M | re.S)
    return match.group(1) if match else ""


def first_column(block: str) -> list[str]:
    """The backticked first cell of each row of the tables in a block."""
    return [m.group(1) for m in re.finditer(r"^\| `([^`]+)` \|", block, re.M)]


def struct_members(header: str, struct: str) -> set[str]:
    """The function pointer members of a struct of the header."""
    body = re.search(r"^struct %s \{(.*?)^\};" % struct, header, re.M | re.S)
    return set(re.findall(r"\(__stdcall\* (\w+)\)", body.group(1))) if body else set()


def enum_names(header: str, prefix: str) -> set[str]:
    """The enumerators of the header that start with a prefix, without it."""
    return {m.group(1)[len(prefix):] for m in re.finditer(r"^\s*(%s\w+)\s*=" % prefix, header, re.M)}


def format_cache(value: int) -> str:
    """The display log's cache character of a DisplayModelCache: the character of the constant that has the value."""
    names = {"NONE": 0, "FRESH": 1, "KEPT": 2}
    return next(c for c, name in CACHE.items() if names[name] == value)


def format_draw(flags: int) -> str:
    """The display log's draw letters of DisplayModelDraw bits: the letters in the log's order, or - for no bit."""
    letters = "".join(c for i, c in enumerate(DRAW) if flags >> i & 1)
    return letters or "-"


def format_key(kind: int, number: int) -> str:
    """The display log's key of a model: the unit's number, or f and the feature's spot."""
    return str(number) if kind == KEY["UNIT"] else "f%d" % number


def format_units(units: list[int]) -> str:
    """The display log's unit list: the indices in ascending order joined by commas, or - when there are none."""
    return ",".join(str(u) for u in sorted(units)) or "-"


def struct_fields(header: str, struct: str) -> set[str]:
    """The data members of a struct of the header: every declaration that is not a function pointer."""
    body = re.search(r"^struct %s \{(.*?)^\};" % struct, header, re.M | re.S)
    if not body:
        return set()
    text = re.sub(r"//[^\n]*", "", body.group(1))
    return {m.group(1) for m in re.finditer(r"^\s+(?!.*\()[\w ]+?[\s*]+(\w+)(?:\[\w+\])?;", text, re.M)}


def setup_keys(scenario: str) -> tuple[set[str], set[str]]:
    """The match keys and the slot keys the setup log writes (section 3.6), as the member names of a record."""
    log = section(scenario, "### 3.6 The setup log")
    keys = re.search(r"Then the keys in the order.*?(?=^- \*\*The rule)", log, re.M | re.S)
    names = re.findall(r"`([a-z_<>.A-Z]+)`", keys.group(0)) if keys else []
    match = {camel_member(k) for k in names if not k.startswith("player<N>")}
    slot = {camel_member(k.split(".", 1)[1]) for k in names if k.startswith("player<N>.")}
    return match, slot


def camel_member(snake: str) -> str:
    """The lower camel case member of a snake_case key."""
    head, *rest = snake.split("_")
    return head + "".join(p.capitalize() for p in rest)


def row_values(block: str, key: str) -> set[str]:
    """The upper case names of the `a` or `b` values of the table row of a key, from its Value cell."""
    row = re.search(r"^\| `%s` \| ([^|]*) \|" % re.escape(key), block, re.M)
    return {v.upper() for v in re.findall(r"`([a-z]+)`", row.group(1))} if row else set()


def bullet(block: str, name: str) -> str:
    """The text of a `- `name`:` bullet of a block, up to the next bullet."""
    match = re.search(r"^- `%s`:(.*?)(?=^- `|\n\n|\Z)" % name, block, re.M | re.S)
    return match.group(1) if match else ""


def enum_values(header: str, prefix: str) -> dict[str, int]:
    """The enumerators of the header that start with a prefix, without it, with their values."""
    return {m.group(1)[len(prefix):]: int(m.group(2)) for m in re.finditer(r"^\s*(%s\w+)\s*=\s*(\d+)" % prefix, header, re.M)}


def check(root: Path = ROOT) -> list[str]:
    """The differences between the header and the docs, one line each."""
    header = (root / "interfaces/presentation.h").read_text()
    display = (root / "docs/display-log.md").read_text()
    sound = (root / "docs/sound-log.md").read_text()
    ui = (root / "docs/ui-log.md").read_text()
    commands = (root / "docs/commands.md").read_text()
    scenario = (root / "docs/scenario-format.md").read_text()
    problems: list[str] = []

    def same(what: str, docs: set[str], code: set[str]) -> None:
        for name in sorted(docs - code):
            problems.append("%s: %s is in the docs and not in the header" % (what, name))
        for name in sorted(code - docs):
            problems.append("%s: %s is in the header and not in the docs" % (what, name))

    kinds = first_column(section(display, "### Kinds"))
    calls = struct_members(header, "DisplayCalls")
    same("display kinds", {camel(k) for k in kinds}, calls - FRAME_CALLS)
    for name in sorted(FRAME_CALLS - calls):
        problems.append("frame calls: %s is not in the header" % name)
    with open(root / "data/display_items.csv", newline="") as f:
        items = {r["item"] for r in csv.DictReader(f) if not r["item"].startswith(("none", "internal"))}
    for item in sorted(items - set(kinds)):
        problems.append("display_items.csv: %s is not a kind of docs/display-log.md" % item)
    for item in sorted(items):
        if camel(item) not in calls:
            problems.append("display_items.csv: %s has no call in the header" % item)
    for kind in sorted(set(kinds) - items - NOT_IN_CSV):
        problems.append("display kinds: %s is in the docs and no row of display_items.csv draws it" % kind)
    sound_kinds = first_column(section(sound, "## Kinds"))
    same("sound kinds", {camel(k) for k in sound_kinds if k not in MUSIC_KINDS}, struct_members(header, "SoundCalls"))
    for kind in sorted(set(MUSIC_KINDS) - set(sound_kinds)):
        problems.append("music kinds: %s is not a kind of docs/sound-log.md" % kind)
    same("music calls", set(MUSIC_KINDS.values()) | MUSIC_ASKS, struct_members(header, "MusicCalls"))
    events = set()
    for row in re.findall(r"^\| (.*?) \|", section(ui, "## Scripted input"), re.M):
        for event in re.findall(r"`(key down|key up|char|mouse move|mouse (?:left|right) (?:down|up))\b", row):
            events.add(event.upper().replace(" ", "_"))
    ui_kinds = set(first_column(section(ui, "## Format"))) - {"input"}
    same("ui log records", {camel(k) for k in ui_kinds}, struct_members(header, "InterfaceCalls") - INTERFACE_EXTRA)
    for name in sorted(INTERFACE_EXTRA - struct_members(header, "InterfaceCalls")):
        problems.append("interface calls: %s is not in the header" % name)
    model = section(display, "### Kinds")
    same("model cache", set(re.findall(r"`([a-z]|-)`", bullet(model, "cache"))), set(CACHE))
    same("model cache constants", set(CACHE.values()), set(enum_values(header, "DISPLAY_MODEL_CACHE_")))
    same("model draw", set(re.findall(r"`([a-z])`\s", bullet(model, "draw"))), set(DRAW))
    constants = enum_values(header, "DISPLAY_MODEL_DRAW_")
    same("model draw constants", set(DRAW.values()), set(constants))
    for i, (letter, name) in enumerate(DRAW.items()):
        if constants.get(name) != 1 << i:
            problems.append("model draw: %s is not bit %d" % (name, i))
    same("model key", set(KEY), set(enum_values(header, "DISPLAY_MODEL_KEY_")))
    same("input kinds", events, enum_names(header, "PRESENTATION_INPUT_") - HOST_INPUT)
    for name in sorted(HOST_INPUT - enum_names(header, "PRESENTATION_INPUT_")):
        problems.append("input kinds: host event %s is not in the header" % name)
    same("commands", set(first_column(section(commands, "## 8. The interface's commands"))), enum_names(header, "PRESENTATION_COMMAND_"))
    match_keys, slot_keys = setup_keys(scenario)
    same("setup log keys", match_keys, struct_fields(header, "PresentationMatch") - {"players"})
    same("setup log slot keys", slot_keys, struct_fields(header, "PresentationPlayer"))
    same("game types", set(GAME_TYPE), set(enum_values(header, "PRESENTATION_GAME_TYPE_")))
    for name, value in GAME_TYPE.items():
        if enum_values(header, "PRESENTATION_GAME_TYPE_").get(name) != value:
            problems.append("game types: %s is not %d" % (name, value))
    same("controllers", row_values(scenario, "player<N>.controller") | {OPEN_CONTROLLER}, set(enum_values(header, "PRESENTATION_CONTROLLER_")))
    same("start positions", row_values(scenario, "start_positions"), set(enum_values(header, "PRESENTATION_START_POSITIONS_")))
    same("match events", set(MATCH_EVENT), set(enum_values(header, "PRESENTATION_MATCH_")))
    for name, value in MATCH_EVENT.items():
        if enum_values(header, "PRESENTATION_MATCH_").get(name) != value:
            problems.append("match events: %s is not %d" % (name, value))
    return problems


def main() -> int:
    """Print the differences and return the exit status."""
    problems = check()
    for line in problems:
        print(line)
    if not problems:
        print("presentation interface: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
