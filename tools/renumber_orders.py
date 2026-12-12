"""Writes a copy of an orders recording whose order table is renumbered, with every order kind it holds renumbered to match. The copy has no load call: the table the load call writes is read by its first call.

    uv run tools/renumber_orders.py            # writes tests/replay/orders/mission-passes-z-renumbered.txt
    uv run tools/renumber_orders.py --check    # exit 1 when that file is not what the tool writes

The copy's table has the entries of EXTRA added where their names sort, as a mod's order types would be: the table stays in
the order of its names without regard to case, which 3.1c's lookup by name (a binary search) needs, and each entry after
an added one moves up by one. The kinds it renumbers to match are `Order#N.kind` and `UnitDef#N.defaultmissiontype`, the
only fields of the source recording that hold one. A module that finds kinds by the entries' names is equal on both
recordings; one that uses the recorded numbers differs on the copy.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tests" / "replay" / "orders" / "mission-passes-z.txt"
TARGET = ROOT / "tests" / "replay" / "orders" / "mission-passes-z-renumbered.txt"
DERIVED = [TARGET]

ENTRY = re.compile(r"^(  r SimGlobals\.g_missionOrderTableVec\[)(\d+)(\]\..*)$")
BRACKET = re.compile(r"^  r SimGlobals\.g_missionOrderTableVec \[(\d+)/(\d+)\]$")
KIND = re.compile(r"^(  [rwo] (?:Order#\d+\.kind|UnitDef#\d+\.defaultmissiontype) )(\d+)$")


EXTRA = ["Aa_Extra", "Bu_Extra"]


def permutation(names: list[str]) -> list[int]:
    """The new index of each entry of a table with these names, once EXTRA is added in the order of the names."""
    merged = sorted(names[1:] + EXTRA, key=str.lower)
    if [n for n in merged if n not in EXTRA] != names[1:] or names[0] != "":
        raise SystemExit("renumber_orders: the order table is not in the order of its names")
    return [0] + [1 + merged.index(n) for n in names[1:]]


def added(names: list[str], to: list[int], entries: dict) -> dict:
    """The lines of each added entry, at its new index: entry 0's fields under the added name."""
    taken = set(to)
    free = [i for i in range(len(names) + len(EXTRA)) if i not in taken]
    lines = {}
    for index, name in zip(free, EXTRA):
        lines[index] = [re.sub(r"\[0\]\.name .*$", f'[0].name "{name}"', line).replace("[0].", f"[{index}].") for line in entries[0]]
    return lines


def fold_load(text: str) -> str:
    """The source recording without its load call: the order table it writes is read by the first call that follows, as a module that builds its own table is not judged on a table of entries it did not register."""
    lines = text.split("\n")
    head = [i for i, line in enumerate(lines) if line == "call 0 RegisterAllOrderTypes"]
    if len(head) != 1:
        return text
    end = next(i for i in range(head[0] + 1, len(lines)) if lines[i].startswith("call "))
    table = ["  r " + line[4:] for line in lines[head[0]:end] if line.startswith("  w SimGlobals.g_missionOrderTableVec")]
    return "\n".join(lines[:head[0]] + [lines[end]] + table + lines[end + 1:])


def renumber(text: str) -> str:
    lines = fold_load(text).split("\n")
    out = []
    count = None
    i = 0
    while i < len(lines):
        line = lines[i]
        bracket = BRACKET.match(line)
        if bracket:
            if count is not None:
                raise SystemExit("renumber_orders: the source recording writes the order table twice")
            count = int(bracket.group(1))
            if count != int(bracket.group(2)):
                raise SystemExit("renumber_orders: the order table's size is not its capacity")
            raw = {}
            i += 1
            while i < len(lines) and ENTRY.match(lines[i]):
                m = ENTRY.match(lines[i])
                raw.setdefault(int(m.group(2)), []).append(lines[i])
                i += 1
            if sorted(raw) != list(range(count)):
                raise SystemExit("renumber_orders: the order table does not name every entry")
            names = []
            for index in range(count):
                name = [line for line in raw[index] if ".name " in line]
                if len(name) != 1 or not re.search(r' "[^"\\]*"$', name[0]):
                    raise SystemExit(f"renumber_orders: entry {index} has no plain name")
                names.append(name[0].rsplit(" ", 1)[1][1:-1])
            to = permutation(names)
            entries = {to[index]: [ENTRY.sub(lambda m: m.group(1) + str(to[index]) + m.group(3), line) for line in raw[index]] for index in range(count)}
            entries.update(added(names, to, raw))
            total = count + len(EXTRA)
            out.append(f"  r SimGlobals.g_missionOrderTableVec [{total}/{total}]")
            for index in range(total):
                out.extend(entries[index])
            continue
        if ENTRY.match(line):
            raise SystemExit("renumber_orders: an entry of the order table outside its first write")
        kind = KIND.match(line)
        if kind:
            if count is None:
                raise SystemExit("renumber_orders: a kind before the order table")
            value = int(kind.group(2))
            if value >= count:
                raise SystemExit(f"renumber_orders: kind {value} is not in the table")
            line = kind.group(1) + str(to[value])
        out.append(line)
        i += 1
    if count is None:
        raise SystemExit("renumber_orders: the source recording has no order table")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    want = renumber(SOURCE.read_text())
    if argv == ["--check"]:
        if not TARGET.is_file() or TARGET.read_text() != want:
            print(f"renumber_orders: {TARGET.relative_to(ROOT)} is out of date; run uv run tools/renumber_orders.py", file=sys.stderr)
            return 1
        return 0
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    TARGET.write_text(want)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
