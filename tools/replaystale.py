"""Fail when a change to a scenario leaves a stored recording of it as it was.

    python3 tools/replaystale.py [RANGE]     # default origin/moddable...HEAD

For each reference/scenarios/<name>.txt that RANGE changes, every recording of <name> under tests/replay/
(<subsystem>/<name>.txt or <subsystem>/long/<name>.txt) must change in RANGE too. A recording whose window
(tests/replay/windows.json) ends before the first tick the change touches is not stale. A changed `input`,
`spawn`, `order` or `console` line touches its own tick, a changed `ticks` line the smaller of the old and new
counts (the end of the run), and any other line tick 0 (conservative, as for `save` and `frames`). Comment and
blank lines touch nothing. The recordings are the ones `replay.py --check` records again, and the windows are its. Prints each stale recording and the command that records it again, and
exits 1 if there are any. Standard library only.
"""

import argparse
import re
import sys
from pathlib import Path

import replay
from commentlint import DEFAULT_RANGE, git

SCENARIOS = "reference/scenarios/"
REPLAY = "tests/replay/"
TICK_LINES = {"input", "spawn", "order", "console", "ticks"}


def line_tick(line):
    parts = line.split()
    if not parts or parts[0].startswith("#"):
        return None
    if len(parts) >= 2 and parts[0] in TICK_LINES and parts[1].isdigit():
        return int(parts[1])
    return 0


def first_tick(diff):
    """The first tick a scenario's `git diff -U0` touches, or None when it has no changed line."""
    removed, added = [], []
    for row in diff.splitlines():
        if row.startswith(("+++", "---")):
            continue
        if row.startswith("-"):
            removed.append(row[1:])
        elif row.startswith("+"):
            added.append(row[1:])
    if not removed and not added:
        return None
    ticks = [t for t in map(line_tick, removed + added) if t is not None]
    if not ticks:
        return None
    return min(ticks)


def recordings(name):
    """The stored recordings of the scenario that replay.py --check records again, as paths below tests/replay/."""
    subsystems = sorted(p.name for p in replay.RECORDINGS.iterdir() if p.is_dir() and not p.name.startswith("."))
    return [replay.recording_name(p) + ".txt" for s in subsystems for p in replay.scenario_recordings(s) if p.stem == name]


def stale(root, rev_range):
    """[(recording, scenario)] for each recording of a changed scenario that the range leaves unchanged."""
    names = git(root, "diff", "--name-only", "--diff-filter=ACMR", rev_range, "--").split("\n")
    changed = {n for n in names if n}
    wins = replay.stored_windows()
    result = []
    for path in sorted(changed):
        m = re.fullmatch(re.escape(SCENARIOS) + r"([^/]+)\.txt", path)
        if not m:
            continue
        name = m.group(1)
        tick = first_tick(git(root, "diff", "-U0", "--no-color", "--no-ext-diff", rev_range, "--", path))
        if tick is None:
            continue
        for rec in recordings(name):
            if REPLAY + rec in changed:
                continue
            window = wins.get(f"{rec.split('/')[0]}/{name}")
            if window is not None and window[1] < tick:
                continue
            result.append((rec, name))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("range", nargs="?", default=DEFAULT_RANGE)
    args = ap.parse_args(argv)
    root = git(".", "rev-parse", "--show-toplevel").strip()
    found = stale(root, args.range)
    for rec, name in found:
        sub = rec.split("/")[0]
        print(f"{REPLAY}{rec}: stale, {SCENARIOS}{name}.txt changed; record it again with "
              f"uv run tools/replay.py --record --exe build/modern/TotalA.exe --out DIR --subsystem {sub} {name}, "
              f"and copy DIR/{rec} over it")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
