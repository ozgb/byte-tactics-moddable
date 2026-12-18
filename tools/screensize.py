"""The display size of a scenario: its `screen` key (docs/scenario-format.md, section 3.1).

    uv run tools/screensize.py SCENARIO...      # prints "<name> <width> <height>" for each

A scenario with no `screen` line runs at 640x480. The sizes are the display modes 3.1c offers in its options, and any
other size is an error, as it is in the harness (exit status 2). Standard library only.
"""

import re
import sys
from pathlib import Path

DEFAULT = (640, 480)
SIZES = ((640, 480), (800, 600), (1024, 768), (1280, 1024), (1600, 1200))
BATTLE_LEFT, BATTLE_TOP, BATTLE_MARGIN = 128, 32, 32


class Error(Exception):
    pass


def number(text: str) -> int:
    """A scenario number: decimal, `0x` hexadecimal or `0` octal."""
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", text):
        return int(text, 16)
    if re.fullmatch(r"0[0-7]*", text):
        return int(text, 8)
    if re.fullmatch(r"[1-9][0-9]*", text):
        return int(text, 10)
    raise Error(f"{text!r} is not a number")


def screen_of(text: str) -> tuple[int, int]:
    """The (width, height) a scenario's text names, `DEFAULT` for none. One `screen` line only, and a 3.1c size only."""
    found = None
    frontend = False
    load = False
    for line in text.splitlines():
        words = line.split()
        if len(words) == 2 and words[0] == "frontend" and number(words[1]) == 1:
            frontend = True
        if words and words[0] == "load":
            load = True
        if not words or words[0].startswith("#") or words[0] != "screen":
            continue
        if found is not None:
            raise Error("a second screen line")
        if len(words) != 3:
            raise Error("screen needs <width> <height>")
        found = (number(words[1]), number(words[2]))
        if found not in SIZES:
            raise Error(f"{found[0]} {found[1]} is not a display mode 3.1c offers")
    if found is not None and frontend:
        raise Error("screen needs frontend 0, the menus are 640 by 480")
    if found is not None and load:
        raise Error("screen needs no load line, a loaded match is 640 by 480")
    return found if found is not None else DEFAULT


def battle_view(screen: tuple[int, int] = DEFAULT) -> tuple[int, int, int, int]:
    """The battle view (left, top, right, bottom) on a screen: 128 32 640 448 at 640x480 (docs/presentation-gate.md, "The four scopes")."""
    return (BATTLE_LEFT, BATTLE_TOP, screen[0], screen[1] - BATTLE_MARGIN)


def main() -> int:
    status = 0
    for name in sys.argv[1:]:
        try:
            width, height = screen_of(Path(name).read_text())
            print(f"{Path(name).stem} {width} {height}")
        except Error as e:
            print(f"{name}: {e}", file=sys.stderr)
            status = 2
    return status


if __name__ == "__main__":
    sys.exit(main())
