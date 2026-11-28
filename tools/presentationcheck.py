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
FRAME_CALLS = {"FrameBegin", "FrameEnd", "Palette", "TargetCreate", "TargetFree", "Target", "Clip", "Picture", "Cursor"}
INTERFACE_EXTRA = {"Pause", "Console"}
NOT_IN_CSV = {"pixels", "cargo"}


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


def check(root: Path = ROOT) -> list[str]:
    """The differences between the header and the docs, one line each."""
    header = (root / "interfaces/presentation.h").read_text()
    display = (root / "docs/display-log.md").read_text()
    sound = (root / "docs/sound-log.md").read_text()
    ui = (root / "docs/ui-log.md").read_text()
    commands = (root / "docs/commands.md").read_text()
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
    same("sound kinds", {camel(k) for k in first_column(section(sound, "## Kinds"))}, struct_members(header, "SoundCalls"))
    events = set()
    for row in re.findall(r"^\| (.*?) \|", section(ui, "## Scripted input"), re.M):
        for event in re.findall(r"`(key down|key up|char|mouse move|mouse (?:left|right) (?:down|up))\b", row):
            events.add(event.upper().replace(" ", "_"))
    ui_kinds = set(first_column(section(ui, "## Format"))) - {"input"}
    same("ui log records", {camel(k) for k in ui_kinds}, struct_members(header, "InterfaceCalls") - INTERFACE_EXTRA)
    for name in sorted(INTERFACE_EXTRA - struct_members(header, "InterfaceCalls")):
        problems.append("interface calls: %s is not in the header" % name)
    same("input kinds", events, enum_names(header, "PRESENTATION_INPUT_"))
    same("commands", set(first_column(section(commands, "## 8. The interface's commands"))), enum_names(header, "PRESENTATION_COMMAND_"))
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
