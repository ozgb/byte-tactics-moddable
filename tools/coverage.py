"""Report how much of each subsystem the scenario suite runs: function, line and branch coverage.

    uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir ~/.ta   # play the suite, print the table
    uv run tools/coverage.py --exe E --game-dir D --write                       # also write data/coverage.csv
    uv run tools/coverage.py --exe E --game-dir D --check                       # fail if a subsystem's coverage fell
    uv run tools/coverage.py --exe E --from PROFDATA [--write|--check]          # use a merged profile, play nothing
    uv run tools/coverage.py ... --live-counters FILE                           # default: live_counters.txt beside the exe
    uv run tools/coverage.py --exe E --game-dir D --scenario N... [--parallel N]   # a subset (no --write or --check)
    uv run tools/coverage.py --exe E --game-dir D --tier                        # play reference.GATE_TIER; fail below TIER_LINE_FLOOR of the baseline's lines
    uv run tools/coverage.py --slots ai --slots all [--runs DIR] [--json FILE]  # which scenarios enter each slot of a subsystem; plays nothing
    uv run tools/coverage.py --exe E --choose-tier [--max-ticks N] [--eight NAME] [--runs DIR]   # the greedy tier cover; plays nothing
    uv run tools/test_coverage.py                                               # tests, on hand-written exports

The exe is the coverage build (clang's -fprofile-instr-generate -fcoverage-mapping -fprofile-update=atomic, #385). Every scenario
of reference/scenarios/ is played under Wine through tools/reference.py with LLVM_PROFILE_FILE naming
build/coverage-run/<scenario>/cov-%p.profraw, so parallel runs never share a file. The modules run as native code (BT_NATIVE_MODULES=1, as reference.py's native mode), because the profile counts only the code the exe runs itself: a module in WASM would count nothing. The link leaves out the
profile runtime's initialiser, which would register its own writer, so the exe writes the profile itself: in
host_exit, the end of a test-mode run, and through the atexit handler HarnessInit registers (WriteCoverageProfile in
src/harness/harness.cpp), when the game leaves through its exit menu and WinMain returns to the CRT's exit (ui-dialogs).
host_exit ends with TerminateProcess, which skips atexit, so no run writes it twice. A scenario that fails
or writes no profile exits 1: the coverage of a partial suite is not a baseline. The profiles are merged
(llvm-profdata merge -sparse) into build/coverage-run/merged.profdata, whose path is printed so that
`llvm-cov show <exe> -instr-profile=<it>` can show the source, and `llvm-cov export -format=text` gives
the mapping and counts that this tool reads.

Slots. `--slots SUBSYSTEM` (repeatable, or `all`) reads the per-scenario profiles a coverage run left in build/coverage-run/
(`--runs DIR` names another) and plays nothing. Each slot of interfaces/<subsystem>.h is bound in src/seams/native.cpp by
`s_<subsystem>.<Slot> = <Function>;`. A `<Slot>Native` function is a `wrapper`, whose entry count is the number of seam calls; any
other binding is `direct`, and its count also includes the calls from inside the subsystem, so it is an upper bound. Per slot the
table lists the scenarios that enter it, with entry counts and ticks, fewest ticks first, or `never` (with the reason of the
function's row in data/coverage.csv, if it has one). Per subsystem it lists a smallest set of scenarios that enters every slot
some scenario enters: greedy, each step taking the scenario that enters most of the slots still missing, fewest ticks first
among equals. `--json FILE` writes the same table.

Assignment. data/subsystems.csv keys a function by (name, file). A function of the export gets a plain
name (tools/blockpointers.py demangle, and `X::X`, `X::~X`, `X::operator<code>` for the decorated
constructors, destructors and operators it leaves alone). It is matched by that name and its primary file,
relative to the repository; when no row has that file, by name alone if every row of that name is in one
subsystem. A function still without a row is `state` when its file is under interfaces/ or src/state/ (the
shared state block, #7: Ref<T>, SimAllocator, the block heap), else the subsystem coupling.rule_of gives
its name and file (the rule that built subsystems.csv, without phase reachability). `unassigned` (counted
and printed) is left for a function that nothing resolves. Functions in src/harness/, build/, toolchain/ or outside the repository are
excluded (counted and printed).

Counting, per function and then summed per subsystem. Copies of one source function (a header function
`static` in every translation unit that includes it, named `<tu>.cpp:<decorated>`) are merged first, keyed by
(file, decorated name): entered if any copy is, a line hit if any copy hit it, a branch side covered if any
copy covered it, branches counted once per position. Functions: entered when the execution count is
above 0. Lines: the lines of the function's code regions in its primary file; a line's count is the
largest of the innermost covering region's count and the counts of the regions that start on it, as
llvm-cov show counts it; the line is hit when that count is above 0. Branches: each branch condition has a true and a false side, both
counted in the total, and each side taken at least once is covered.

Dead functions. 3.1c's code cannot reach a function when no code the link keeps contains it, so it is left
out of the totals and listed apart. The coverage link keeps every function (the profile data names each one),
so tools/aliases.py walks the sections again without the profile data as a root and writes the profile counters
the kept code increments to live_counters.txt beside the exe (--live-counters). A function is live when it was
entered or its counter (`___profc_<decorated name>`, `file.cpp_` before the name of a static) is in that file:
the counter of a function inlined into a kept function is there, though the function has no symbol, and the
counter of a function in a section nothing reaches is not. A function that is neither entered nor live is
dead. Of the copies of a source function, it is dead when all are.

Saturated counts. A branch side whose count is 2^62 or more is not covered: a count that underflowed to 2^63-1
is what llvm-cov reports for the other side when an update was lost between threads, and the build's atomic
profile updates (-fprofile-update=atomic) make that rare but not impossible.

Run time. The coverage build plays slower than the gate's exe (a six-player game needs a timeout of more than the gate's 25 ticks
a second under load), so the suite's runs time out at TICKS_PER_SECOND ticks a second. A run that times out is tried
once more at RETRY_TICKS_PER_SECOND, so only a scenario that a loaded machine slowed pays the longer timeout (a flat
RETRY_TICKS_PER_SECOND would give `long-greenhaven-8p` about 7.5 hours).

The tier. `--tier` plays the scenarios of reference.GATE_TIER (the pull request gate, plus the scenarios that save the
games they load) and prints the lines hit and functions entered as a share of the full suite's, the sums of
data/coverage.csv's totals rows. It exits 1 when lines are under TIER_LINE_FLOOR (96%). Run it when a scenario is added or
removed and when the tier changes.

Choosing the tier. `--choose-tier` reads the per-scenario profiles a coverage run left in build/coverage-run/ (`--runs DIR` names
another) and plays nothing. Each scenario's profiles are merged and exported (llvm-cov export), and its set is the (file,
decorated name, line) of every line of a game function that the scenario hit; the full suite's is the union. The cover is
greedy: it takes the scenario adding the most lines per tick (its ticks are the rows of its stored trace; a scenario counts for at
least CHOOSE_FLOOR_TICKS; ties go to fewer ticks, then the name), until the best adds fewer than CHOOSE_MIN_NEW_LINES, and then, if no scenario has
CHOOSE_PLAYERS players, takes the one of them adding the most per tick. A scenario that loads a save comes with its saver.
`--max-ticks N` leaves out every scenario longer than N, and `--eight NAME` takes NAME (an 8-player scenario) first, as the only one of
its players, instead of leaving the choice to the rule. It prints the chosen scenarios with their players, ticks and new lines, and the lines and
functions of the cover as a share of the union.

Unstable functions. A row with `functions` and `dead` 0 and a reason starting `unstable:` marks a live function whose
lines, branches or entry depend on timing (a sampler on GetTicks, a wait on a lock another thread holds, a timer
callback such a sampler starts). It is left out of every count of its subsystem, its functions included, since a run
may not enter it at all. The rows are written by hand, and `--write` keeps them. `--write` and `--check` fail when a marked (subsystem, function, file, decorated) row
matches no live function of the export.

Functions counted apart. A never-entered row with `dead` 0 and a reason starting `kit:` or `demo:` marks a live function
that the suite cannot enter by design. It is left out of its subsystem's sums as a dead function is, and printed in its own
list. `kit:` marks a function that no 3.1c code calls, such as the native of a seam slot added for the oracle kit: only a row
of the `seams` subsystem whose function is the native (`<Slot>Native`) of a slot that `--slots all` lists may carry it.
`demo:` marks a function of the HPA* pathfinder demo (#930) or of the idle ai demo (#968), alternatives that a scenario
selects only by changing its traces, so that the totals measure the default modules alone: only a row of a function
defined in src/ai/pathfind_hpa.cpp or src/ai/ai_idle.cpp may carry it. `--write` and `--check` fail on a row that breaks its prefix's rule.
`--write` carries the reason over, and `--check` fails when such a row's function is entered, since its reason is then
wrong and the function counts again.
A never-entered function defined under `src/wasm/` is counted apart in the same way, automatically by its path: the
coverage run plays the modules as native code (#1411), so no scenario can enter the WASM host glue. Its row carries the
reason `wasm:`, which `--write` writes and `--check` ignores on reading, so a new glue function can't fail the check. An entered
function under `src/wasm/` counts as before.

data/coverage.csv: columns subsystem, function, file, functions, functions_entered, lines, lines_hit,
branches, branches_covered, decorated, dead, reason. One totals row per subsystem (function `*`, file and decorated
empty, dead the number of dead functions, every other count over live functions only), one row per live
function no scenario enters (functions 1, every other count 0, decorated the export name that tells overloads
apart, dead 0, reason why test mode never enters it, a short word such as `network` or `menu`) and one row per dead
function (every count 0, dead 1), sorted by subsystem, totals first, then by name, file and decorated name; the reason
of a totals or dead row is empty. `--write` reads the old file first and carries each never-entered row's reason to
the row with the same subsystem, function, file and decorated name; a new row has none. In the subsystems of SORTED
(every subsystem but presentation, platform and seams) every never-entered row needs a reason: `--write` (after
writing) and `--check` fail and list the rows without. Percentages are derived. `--check` fails when a subsystem's function, line or
branch fraction is below the file's, or the file is missing; rises and new functions only print a note.

data/coverage_functions.csv: the per-function baseline that `--write` writes beside data/coverage.csv: one row per
entered, counted function (no unstable, dead or never-entered ones) with its lines, lines hit, branch sides and sides
covered, and its unhit lines (`3 5-7`) and untaken sides (`line:column:true`), both as offsets from the function's first
line, so an edit elsewhere in its file changes nothing. When `--check` finds a fall it prints, for each subsystem that
fell, the functions that lost coverage against this file: for a function with the same number of lines and sides, the
lines no longer hit and the sides no longer taken, as line numbers of the source measured; else the function that is no
longer entered, gone, new, or resized with more left unhit or a lower share hit. It says so when the file's sums are not those of
data/coverage.csv.
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import blockpointers
import coupling
import noorig
import reference
import replayschema
import tracediff

ROOT = Path(__file__).resolve().parent.parent
SUBSYSTEMS = ROOT / "data/subsystems.csv"
OUT = ROOT / "data/coverage.csv"
FUNCTIONS = ROOT / "data/coverage_functions.csv"
RUN_DIR = ROOT / "build/coverage-run"
NATIVE = ROOT / "src/seams/native.cpp"
NATIVE_FILE = "native.cpp"
WRAPPER_SUFFIX = "Native"
DEFAULT_EXE = ROOT / "build/coverage/TotalA.exe"
LIVE_COUNTERS = "live_counters.txt"
UNASSIGNED = "unassigned"
STATE_PREFIXES = ("interfaces/", "src/state/")
STATE = "state"
EXCLUDED_PREFIXES = ("src/harness/", "build/", "toolchain/")
COLUMNS = ["subsystem", "function", "file", "functions", "functions_entered", "lines", "lines_hit",
           "branches", "branches_covered", "decorated", "dead", "reason"]
FUNCTION_COLUMNS = ["subsystem", "function", "file", "decorated", "lines", "lines_hit", "branches", "branches_covered",
                    "missed_lines", "missed_sides"]
SORTED = tuple(sorted(set(coupling.SIM_SUBSYSTEMS) | {"files", "game", "network", "state"}))
METRICS = (("functions", "functions", "functions_entered"), ("lines", "lines", "lines_hit"),
           ("branches", "branches", "branches_covered"))
CODE_REGION = 0
SKIPPED_REGION = 2
UNSTABLE = "unstable:"
KIT = "kit:"
KIT_SUBSYSTEM = "seams"
DEMO = "demo:"
DEMO_FILES = ("src/ai/pathfind_hpa.cpp", "src/ai/ai_idle.cpp")
WASM = "wasm:"
WASM_DIR = "src/wasm/"
WASM_REASON = WASM + " the suite plays the modules as native code"
APART = (KIT, DEMO, WASM)
SATURATED = 1 << 62
TIER_LINE_FLOOR = 96
TICKS_PER_SECOND = 6
RETRY_TICKS_PER_SECOND = 2
TIMED_OUT = "still runs after"
CHOOSE_FLOOR_TICKS = 600
CHOOSE_MIN_NEW_LINES = 20
CHOOSE_PLAYERS = 8
REGION_FILE_ID = 5
REGION_KIND = 7
BRANCH_FILE_ID = 6


@dataclass
class Function:
    """One source function: its place, whether it was entered or is dead, and its line and branch counts."""
    name: str
    file: str
    entered: bool
    lines: int
    lines_hit: int
    branches: int
    branches_covered: int
    dead: bool = False
    first: int = 0
    missed_lines: tuple[int, ...] = ()
    missed_sides: tuple[tuple[int, int, str], ...] = ()


@dataclass
class Copy:
    """One export entry: a function's decorated name and place, its entry, per-line counts and per-position branch sides."""
    decorated: str
    name: str
    file: str
    entered: bool
    line_counts: dict[int, int]
    branch_sides: dict[tuple[int, int, int, int], tuple[bool, bool]]
    counter: str = ""


@dataclass
class Totals:
    """The sums of a subsystem's functions."""
    functions: int = 0
    functions_entered: int = 0
    lines: int = 0
    lines_hit: int = 0
    branches: int = 0
    branches_covered: int = 0
    dead: int = 0
    unstable: list[tuple[str, str, str]] = field(default_factory=list)
    apart: list[tuple[str, str, str]] = field(default_factory=list)
    apart_entered: list[tuple[str, str, str]] = field(default_factory=list)
    never_entered: list[tuple[str, str, str]] = field(default_factory=list)
    dead_functions: list[tuple[str, str, str]] = field(default_factory=list)
    reasons: dict[tuple[str, str, str], str] = field(default_factory=dict)
    details: dict[tuple[str, str], Function] = field(default_factory=dict, compare=False)

    def add(self, fn: Function) -> None:
        """Add one function to the sums."""
        self.functions += 1
        self.functions_entered += fn.entered
        self.lines += fn.lines
        self.lines_hit += fn.lines_hit
        self.branches += fn.branches
        self.branches_covered += fn.branches_covered


def percent(hit: int, total: int) -> str:
    """The fraction as `87.5%`, or `-` when there is nothing to cover."""
    return "%.1f%%" % (100 * hit / total) if total else "-"


def repo_path(filename: str) -> str | None:
    """The path relative to the repository, or None when the file is outside it or is not game code."""
    text = filename.replace("\\", "/")
    if text[1:3] == ":/":
        text = text[2:]
    try:
        rel = Path(text).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None
    return None if rel.startswith(EXCLUDED_PREFIXES) else rel


def decorated_name(name: str) -> str:
    """The export name without the `file.cpp:` prefix llvm-cov gives static functions."""
    if not name.startswith("?") and ":" in name:
        return name.split(":", 1)[1]
    return name


def plain_name(name: str) -> str:
    """The function's name without MSVC decoration or the `file.cpp:` prefix llvm-cov gives static functions."""
    name = decorated_name(name)
    special = re.match(r"\?\?(_?[0-9A-Z])(?:\?\$([^@]+)@|([^@?]+)@)", name)
    if special:
        code, owner = special.group(1), special.group(2) or special.group(3)
        member = owner if code == "0" else "~" + owner if code == "1" else "operator?" + code
        return "%s::%s" % (owner, member)
    return blockpointers.demangle(name)


def counter_name(name: str) -> str:
    """The profile counter name of an export function name: `file.cpp:f` is `file.cpp_f`."""
    if not name.startswith("?") and ":" in name:
        return name.replace(":", "_", 1)
    return name


def read_live_counters(path: Path) -> set[str]:
    """The counter names tools/aliases.py wrote: those the code the link keeps increments."""
    return set(path.read_text().split())


def region_lines(regions: list[list[int]], primary: set[int]) -> dict[int, int]:
    """Line -> count over the code regions in the primary file: the larger of the innermost covering region's count and the largest count of the regions starting on the line, without the lines a skipped region covers unless a code region starts on them."""
    starts: dict[int, int] = {}
    wrapped: dict[int, tuple[tuple[int, int], int]] = {}
    for r in regions:
        if r[REGION_KIND] != CODE_REGION or r[REGION_FILE_ID] not in primary:
            continue
        first, col, last, end_col, count = r[:5]
        if end_col == 1 and last > first:
            last -= 1
        starts[first] = max(starts.get(first, 0), count)
        for line in range(first + 1, last + 1):
            if (first, col) >= wrapped.get(line, ((0, 0), 0))[0]:
                wrapped[line] = ((first, col), count)
    counts = {line: count for line, (_, count) in wrapped.items()}
    for r in regions:
        if r[REGION_KIND] == SKIPPED_REGION and r[REGION_FILE_ID] in primary:
            for line in range(r[0], r[2] + 1):
                counts.pop(line, None)
    for line, count in starts.items():
        counts[line] = max(counts.get(line, 0), count)
    return counts


def parse_function(entry: dict) -> Copy | None:
    """The Copy of an export entry, or None when it is not game code (the file is outside the repository, in the harness or build)."""
    names = entry.get("filenames") or []
    if not names:
        return None
    rel = repo_path(names[0])
    if rel is None:
        return None
    primary = {i for i, n in enumerate(names) if n == names[0]}
    sides = {tuple(b[:4]): (0 < b[4] < SATURATED, 0 < b[5] < SATURATED) for b in entry.get("branches", []) if b[BRANCH_FILE_ID] in primary}
    return Copy(decorated_name(entry["name"]), plain_name(entry["name"]), rel, entry.get("count", 0) > 0,
                region_lines(entry.get("regions", []), primary), sides, counter_name(entry["name"]))


def merge_copies(copies: list[Copy], live: set[str] | None = None) -> Function:
    """One Function from the copies of a source function: entered if any copy is, per line the largest count, per branch position either copy's covered sides. With live (the counters code the link keeps increments) it is dead when no copy is entered or live."""
    lines: dict[int, int] = {}
    sides: dict[tuple[int, int, int, int], tuple[bool, bool]] = {}
    for c in copies:
        for line, count in c.line_counts.items():
            lines[line] = max(lines.get(line, 0), count)
        for pos, (taken, other) in c.branch_sides.items():
            old = sides.get(pos, (False, False))
            sides[pos] = (old[0] or taken, old[1] or other)
    first = copies[0]
    dead = live is not None and not any(c.entered or c.counter in live for c in copies)
    start = min(lines, default=0)
    missed = tuple(sorted(line - start for line, count in lines.items() if count <= 0))
    untaken = tuple(sorted((pos[0] - start, pos[1], side) for pos, covered in sides.items()
                           for side, hit in zip(("true", "false"), covered) if not hit))
    return Function(first.name, first.file, any(c.entered for c in copies), len(lines),
                    sum(1 for n in lines.values() if n > 0), 2 * len(sides),
                    sum(a + b for a, b in sides.values()), dead, start, missed, untaken)


def read_subsystems(path: Path = SUBSYSTEMS) -> tuple[dict[tuple[str, str], str], dict[str, set[str]]]:
    """((file, function) -> subsystem, function -> its subsystems) from data/subsystems.csv."""
    by_key: dict[tuple[str, str], str] = {}
    by_name: dict[str, set[str]] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            by_key[(row["file"], row["function"])] = row["subsystem"]
            by_name.setdefault(row["function"], set()).add(row["subsystem"])
    return by_key, by_name


def subsystem_of(fn: Function, by_key: dict[tuple[str, str], str], by_name: dict[str, set[str]]) -> str:
    """The subsystem of the (file, name) row, else of the name when all its rows agree, else `state` under interfaces/ or src/state/, else coupling.rule_of's, else `unassigned`."""
    found = by_key.get((fn.file, fn.name))
    if found:
        return found
    owners = by_name.get(fn.name, set())
    if len(owners) == 1:
        return next(iter(owners))
    if fn.file.startswith(STATE_PREFIXES):
        return STATE
    return coupling.rule_of(fn.name, fn.file, {})[0] or UNASSIGNED


def summarize(export: dict, by_key: dict[tuple[str, str], str], by_name: dict[str, set[str]],
              live: set[str] | None = None,
              unstable: dict[tuple[str, str, str, str], str] | None = None,
              apart: dict[tuple[str, str, str, str], str] | None = None) -> tuple[dict[str, Totals], int, int]:
    """(subsystem -> Totals, entries excluded, functions unassigned) of an llvm-cov export, counting each (file, decorated name) once. Dead functions (see merge_copies) are listed and counted apart, and left out of the sums. A function named by an unstable key (subsystem, function, file, decorated) is listed in its subsystem's unstable and reasons, and left out of the sums, whether this run entered it or not. A never-entered function defined under src/wasm/ is listed in apart as well, whatever the file says. A never-entered function named by an apart key (a `kit:` or `demo:` row) is listed in its subsystem's apart and reasons, and left out of the sums as a dead function is; an entered one counts as before and is listed in apart_entered."""
    groups: dict[tuple[str, str], list[Copy]] = {}
    missed: dict[str, list[tuple[str, str, str]]] = {}
    dead: dict[str, list[tuple[str, str, str]]] = {}
    totals: dict[str, Totals] = {}
    excluded = unassigned = 0
    for data in export.get("data", []):
        for entry in data.get("functions", []):
            copy = parse_function(entry)
            if copy is None:
                excluded += 1
                continue
            groups.setdefault((copy.file, copy.decorated), []).append(copy)
    for (_, decorated), copies in groups.items():
        fn = merge_copies(copies, live)
        subsystem = subsystem_of(fn, by_key, by_name)
        unassigned += subsystem == UNASSIGNED
        t = totals.setdefault(subsystem, Totals())
        if fn.dead:
            t.dead += 1
            dead.setdefault(subsystem, []).append((fn.name, fn.file, decorated))
            continue
        key = (subsystem, fn.name, fn.file, path_free(decorated))
        if not fn.entered and fn.file.startswith(WASM_DIR):
            t.apart.append(key[1:])
            t.reasons[key[1:]] = WASM_REASON
            continue
        if apart and key in apart:
            if fn.entered:
                t.apart_entered.append(key[1:])
            else:
                t.apart.append(key[1:])
                t.reasons[key[1:]] = apart[key]
                continue
        if unstable and key in unstable:
            t.unstable.append(key[1:])
            t.reasons[key[1:]] = unstable[key]
            continue
        t.add(fn)
        if fn.entered:
            t.details[(fn.file, path_free(decorated))] = fn
        else:
            missed.setdefault(subsystem, []).append((fn.name, fn.file, decorated))
    for subsystem, rows in missed.items():
        totals[subsystem].never_entered = sorted(rows)
    for subsystem, rows in dead.items():
        totals[subsystem].dead_functions = sorted(rows)
    for t in totals.values():
        t.unstable.sort()
        t.apart.sort()
        t.apart_entered.sort()
    return totals, excluded, unassigned


def path_free(decorated: str) -> str:
    """The decorated name without the path hash of an anonymous namespace (`?A0x` plus its hex digits, however many)."""
    return re.sub(r"\?A0x[0-9A-Fa-f]+@", "?A0x@", decorated)


def csv_rows(totals: dict[str, Totals]) -> list[list[str]]:
    """The rows of data/coverage.csv: per subsystem a totals row, then a row per never-entered live function and per dead function."""
    rows = []
    for subsystem in sorted(totals):
        t = totals[subsystem]
        first = len(rows)
        rows.append([subsystem, "*", "", t.functions, t.functions_entered, t.lines, t.lines_hit,
                     t.branches, t.branches_covered, "", t.dead, ""])
        rows += [[subsystem, name, file, 1, 0, 0, 0, 0, 0, path_free(decorated), 0, t.reasons.get((name, file, decorated), "")]
                 for name, file, decorated in t.never_entered]
        rows += [[subsystem, name, file, 0, 0, 0, 0, 0, 0, path_free(decorated), 1, ""] for name, file, decorated in t.dead_functions]
        rows += [[subsystem, name, file, 0, 0, 0, 0, 0, 0, decorated, 0, t.reasons.get((name, file, decorated), UNSTABLE)]
                 for name, file, decorated in t.unstable]
        rows += [[subsystem, name, file, 1, 0, 0, 0, 0, 0, decorated, 0, t.reasons.get((name, file, decorated), "")]
                 for name, file, decorated in t.apart]
        rows[first:] = sorted(rows[first:], key=lambda r: (r[1] != "*", r[1], r[2], r[9]))
    return [[str(c) for c in r] for r in rows]


def write_csv(totals: dict[str, Totals], path: Path) -> None:
    """Write the rows of csv_rows to path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(csv_rows(totals))


def read_csv(path: Path) -> dict[str, Totals]:
    """The totals, never-entered and dead lists that write_csv wrote (a file without the dead column has no dead functions)."""
    totals: dict[str, Totals] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            t = totals.setdefault(row["subsystem"], Totals())
            if row["function"] == "*":
                for _, attr, hit in METRICS:
                    setattr(t, attr, int(row[attr]))
                    setattr(t, hit, int(row[hit]))
                t.dead = int(row.get("dead") or 0)
            elif int(row.get("dead") or 0):
                t.dead_functions.append((row["function"], row["file"], row["decorated"]))
            elif row.get("reason", "").startswith(UNSTABLE) and not int(row["functions"]):
                key = (row["function"], row["file"], row["decorated"])
                t.unstable.append(key)
                t.reasons[key] = row["reason"]
            elif row.get("reason", "").startswith(APART):
                key = (row["function"], row["file"], row["decorated"])
                t.apart.append(key)
                t.reasons[key] = row["reason"]
            else:
                key = (row["function"], row["file"], row["decorated"])
                t.never_entered.append(key)
                if row.get("reason"):
                    t.reasons[key] = row["reason"]
    return totals


def spans(numbers: list[int]) -> str:
    """The sorted numbers as space-separated runs: `3 5-7`."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return " ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def read_spans(text: str) -> tuple[int, ...]:
    """The numbers of a spans() string."""
    found: list[int] = []
    for run in text.split():
        first, _, last = run.partition("-")
        found += range(int(first), int(last or first) + 1)
    return tuple(found)


def write_functions(totals: dict[str, Totals], path: Path) -> None:
    """Write one row per entered, counted function: its counts, its unhit lines and its untaken branch sides, both as offsets from its first line."""
    rows = []
    for subsystem, t in totals.items():
        for (file, decorated), fn in t.details.items():
            rows.append([subsystem, fn.name, file, decorated, fn.lines, fn.lines_hit, fn.branches, fn.branches_covered,
                         spans(list(fn.missed_lines)), " ".join("%d:%d:%s" % side for side in fn.missed_sides)])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(FUNCTION_COLUMNS)
        w.writerows(sorted(rows, key=lambda r: (r[0], r[2], r[1], r[3])))


def read_functions(path: Path) -> dict[str, dict[tuple[str, str], Function]]:
    """subsystem -> (file, decorated) -> Function of the file write_functions wrote; `first` is unknown and left 0."""
    found: dict[str, dict[tuple[str, str], Function]] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            sides = tuple((int(line), int(col), side) for line, col, side in
                          (word.split(":") for word in row["missed_sides"].split()))
            found.setdefault(row["subsystem"], {})[(row["file"], row["decorated"])] = Function(
                row["function"], row["file"], True, int(row["lines"]), int(row["lines_hit"]), int(row["branches"]),
                int(row["branches_covered"]), False, 0, read_spans(row["missed_lines"]), sides)
    return found


def function_changes(before: dict[tuple[str, str], Function], was: Totals, now: Totals) -> list[str]:
    """One line per function of a subsystem that can have lowered its coverage since the per-function baseline: lines or sides lost by a function of unchanged size, no longer entered, resized with more left unhit or a lower share hit, new, or gone."""
    old_never = {(file, path_free(d)) for _, file, d in was.never_entered}
    new_never = {(file, path_free(d)): name for name, file, d in now.never_entered}
    lost, changed = [], []
    for key in sorted(set(before) | set(now.details)):
        old, new = before.get(key), now.details.get(key)
        if old and new:
            head = f"  {new.name} ({new.file})"
            counts = (f"lines {old.lines_hit}/{old.lines} -> {new.lines_hit}/{new.lines}, "
                      f"branch sides {old.branches_covered}/{old.branches} -> {new.branches_covered}/{new.branches}")
            if (old.lines, old.branches) == (new.lines, new.branches):
                lines = sorted(set(new.missed_lines) - set(old.missed_lines))
                sides = sorted(set(new.missed_sides) - set(old.missed_sides))
                if not lines and not sides:
                    continue
                parts = [counts]
                if lines:
                    parts.append("lines no longer hit: " + spans([new.first + n for n in lines]))
                if sides:
                    parts.append("sides no longer taken: " + ", ".join(
                        f"{new.first + line}:{col} {side}" for line, col, side in sides))
                lost.append(f"{head}: " + "; ".join(parts))
            elif (new.lines - new.lines_hit > old.lines - old.lines_hit
                  or new.branches - new.branches_covered > old.branches - old.branches_covered
                  or new.lines_hit * old.lines < old.lines_hit * new.lines
                  or new.branches_covered * old.branches < old.branches_covered * new.branches):
                changed.append(f"{head}: changed size, more unhit or a lower share hit: {counts}")
        elif old:
            state = "no longer entered" if key in new_never else "gone from the counts"
            changed.append(f"  {old.name} ({old.file}): {state}, had {old.lines_hit} lines hit and "
                           f"{old.branches_covered} branch sides taken")
        elif key not in old_never and (new.lines_hit < new.lines or new.branches_covered < new.branches):
            changed.append(f"  {new.name} ({new.file}): new, lines {new.lines_hit}/{new.lines}, "
                           f"branch sides {new.branches_covered}/{new.branches}")
    changed += [f"  {name} ({file}): new and never entered" for (file, d), name in sorted(new_never.items())
                if (file, d) not in old_never and (file, d) not in before]
    return lost + changed


def fallen_functions(falls: list[str], want: dict[str, Totals], got: dict[str, Totals], path: Path) -> str:
    """For each subsystem with a fall, the functions that function_changes names against the per-function baseline at path."""
    if not path.is_file():
        return f"coverage: no {path.name}, so the functions that lost coverage are not named; --write writes it"
    baseline = read_functions(path)
    parts = []
    for subsystem in sorted({fall.split()[0] for fall in falls}):
        before = baseline.get(subsystem, {})
        was, now = want[subsystem], got.get(subsystem, Totals())
        parts.append(f"{subsystem} functions that lost coverage:")
        if (sum(f.lines_hit for f in before.values()), sum(f.branches_covered for f in before.values())) != (
                was.lines_hit, was.branches_covered):
            parts.append(f"  ({path.name} is not of the same measurement as coverage.csv here, so this list may be wrong)")
        parts += function_changes(before, was, now) or ["  none by name"]
    return "\n".join(parts)


def unstable_keys(totals: dict[str, Totals]) -> dict[tuple[str, str, str, str], str]:
    """(subsystem, function, file, decorated) -> reason of the unstable rows that read_csv found."""
    return {(subsystem, *key): t.reasons[key] for subsystem, t in totals.items() for key in t.unstable}


def apart_keys(totals: dict[str, Totals]) -> dict[tuple[str, str, str, str], str]:
    """(subsystem, function, file, decorated) -> reason of the `kit:` and `demo:` rows that read_csv found (`wasm:` rows follow from the path, not the file)."""
    return {(subsystem, *key): t.reasons[key] for subsystem, t in totals.items() for key in t.apart
            if not t.reasons[key].startswith(WASM)}


def slot_natives() -> set[str]:
    """The names of the natives (`<Slot>Native`) that native.cpp binds to a slot of the interfaces tables."""
    bindings = parse_bindings(NATIVE.read_text())
    found = set()
    for sub, struct in replayschema.seam_members():
        for slot in replayschema.parse_interface(sub, struct)["slots"]:
            function = bindings.get((sub, slot["name"]))
            if function == slot["name"] + WRAPPER_SUFFIX:
                found.add(function)
    return found


def misplaced_apart(old: dict[str, Totals], natives: set[str]) -> str:
    """The failure text listing the `kit:` rows outside the seams subsystem or on a function that is no slot's native, and the `demo:` rows of a function outside DEMO_FILES, or an empty string."""
    kit, demo = [], []
    for subsystem, t in old.items():
        for name, file, decorated in t.apart:
            reason = t.reasons.get((name, file, decorated), "")
            if reason.startswith(KIT) and (subsystem != KIT_SUBSYSTEM or name not in natives):
                kit.append(f"{subsystem} {name} ({file})")
            elif reason.startswith(DEMO) and file not in DEMO_FILES:
                demo.append(f"{subsystem} {name} ({file})")
    parts = []
    if kit:
        parts.append(f"coverage: {len(kit)} rows of data/coverage.csv have a `{KIT}` reason but are not the native of a slot in "
                     f"the {KIT_SUBSYSTEM} subsystem:\n" + "\n".join(sorted(kit)))
    if demo:
        parts.append(f"coverage: {len(demo)} rows of data/coverage.csv have a `{DEMO}` reason but are not defined in "
                     f"{' or '.join(DEMO_FILES)}:\n" + "\n".join(sorted(demo)))
    return "\n".join(parts)


def entered_apart(got: dict[str, Totals]) -> str:
    """The failure text listing the `kit:` and `demo:` rows whose function a scenario entered, or an empty string."""
    rows = sorted(f"{subsystem} {name} ({file})" for subsystem, t in got.items() for name, file, _ in t.apart_entered)
    if not rows:
        return ""
    return (f"coverage: {len(rows)} functions with a `{KIT}` or `{DEMO}` reason in data/coverage.csv are entered, so the reason "
            "is wrong and the function counts again; remove the row:\n" + "\n".join(rows))


def apart_list(totals: dict[str, Totals]) -> str:
    """The `kit:` functions and the `demo:` functions of every subsystem, one per line under a heading each, or an empty string."""
    heads = ((KIT, "kit functions (no 3.1c code calls them, left out of the sums):"),
             (DEMO, "demo functions (the HPA* and idle ai demos, which no gate scenario selects, left out of the sums):"),
             (WASM, "wasm functions (under src/wasm/, never entered because the suite plays the modules as native code, left out of the sums):"))
    parts = []
    for prefix, head in heads:
        rows = [f"{subsystem} {name} ({file})" for subsystem in sorted(totals) for name, file, decorated in totals[subsystem].apart
                if totals[subsystem].reasons.get((name, file, decorated), "").startswith(prefix)]
        if rows:
            parts.append(head + "\n" + "\n".join(rows))
    return "\n".join(parts)


def unmatched_unstable(want: dict[tuple[str, str, str, str], str], got: dict[str, Totals]) -> str:
    """The failure text listing the unstable rows that no function of the export matched, or an empty string."""
    missing = sorted(k for k in want if k[1:] not in got.get(k[0], Totals()).unstable)
    if not missing:
        return ""
    return ("coverage: %d unstable rows of data/coverage.csv match no live function:\n" % len(missing)
            + "\n".join(f"{s} {name} ({file}) {decorated}" for s, name, file, decorated in missing))


def carry_reasons(totals: dict[str, Totals], old: dict[str, Totals]) -> None:
    """Give each never-entered row the reason the old file has for the same subsystem, function, file and decorated name."""
    for subsystem, t in totals.items():
        before = old[subsystem].reasons if subsystem in old else {}
        for name, file, decorated in t.never_entered:
            reason = before.get((name, file, path_free(decorated)))
            if reason:
                t.reasons[(name, file, decorated)] = reason


def unreasoned(totals: dict[str, Totals]) -> str:
    """The failure text listing the never-entered rows of the SORTED subsystems that have no reason, or an empty string."""
    rows = [f"{subsystem} {name} ({file})" for subsystem in sorted(SORTED) if subsystem in totals
            for name, file, decorated in totals[subsystem].never_entered
            if not totals[subsystem].reasons.get((name, file, decorated))]
    if not rows:
        return ""
    return (f"coverage: {len(rows)} never-entered functions of {', '.join(SORTED[:-1])} and {SORTED[-1]} "
            f"have no reason in data/coverage.csv:\n" + "\n".join(rows))


def compare(want: dict[str, Totals], got: dict[str, Totals]) -> tuple[list[str], list[str]]:
    """(falls, notes): where a subsystem's function, line or branch fraction is below want's, and what rose or is new."""
    falls: list[str] = []
    notes: list[str] = []
    for subsystem in sorted(want):
        old, new = want[subsystem], got.get(subsystem, Totals())
        for label, total, hit in METRICS:
            o = (getattr(old, hit), getattr(old, total))
            n = (getattr(new, hit), getattr(new, total))
            if (n[1] == 0 and o[1] > 0) or n[0] * o[1] < o[0] * n[1]:
                falls.append("%s %s: %s (%d/%d) fell from %s (%d/%d)" % (
                    subsystem, label, percent(*n), *n, percent(*o), *o))
            elif n[0] * o[1] > o[0] * n[1]:
                notes.append("%s %s rose from %s to %s" % (subsystem, label, percent(*o), percent(*n)))
    for subsystem in sorted(set(got) - set(want)):
        notes.append("%s is new" % subsystem)
    return falls, notes


def tier_share(tier: dict[str, Totals], full: dict[str, Totals]) -> tuple[int, int, int, int]:
    """(lines hit, full suite's lines hit, functions entered, full suite's functions entered), summed over the subsystems."""
    return (sum(t.lines_hit for t in tier.values()), sum(t.lines_hit for t in full.values()),
            sum(t.functions_entered for t in tier.values()), sum(t.functions_entered for t in full.values()))


def tier_report(tier: dict[str, Totals], full: dict[str, Totals]) -> tuple[str, bool]:
    """(the two share lines, whether the line share reaches TIER_LINE_FLOOR percent)."""
    lines, full_lines, functions, full_functions = tier_share(tier, full)
    text = (f"tier lines: {percent(lines, full_lines)} of the full suite's ({lines}/{full_lines})\n"
            f"tier functions: {percent(functions, full_functions)} of the full suite's ({functions}/{full_functions})")
    return text, lines * 100 >= TIER_LINE_FLOOR * full_lines


def table(totals: dict[str, Totals]) -> str:
    """The per-subsystem summary: function, line and branch coverage."""
    head = ["subsystem", "functions", "lines", "branches", "never entered", "dead"]
    rows = [head]
    for subsystem in sorted(totals):
        t = totals[subsystem]
        rows.append([subsystem, percent(t.functions_entered, t.functions), percent(t.lines_hit, t.lines),
                     percent(t.branches_covered, t.branches), str(len(t.never_entered)), str(t.dead)])
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    return "\n".join("  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths)))
                     for r in rows)


def shown(path: Path) -> str:
    """The path relative to the repository when it is inside it."""
    return str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)


def windows_path(path: Path) -> str:
    """The Z: path Wine gives a host path."""
    return "Z:" + str(path.resolve()).replace("/", "\\")


def with_retry_timeout(args: tuple, kwargs: dict) -> tuple[tuple, dict]:
    """The arguments of a tracediff.play call with its timeout set for the scenario's ticks at RETRY_TICKS_PER_SECOND."""
    timeout = reference.RUN_SECONDS_BASE + reference.scenario_ticks(args[1]) / RETRY_TICKS_PER_SECOND
    if len(args) > 4:
        return (*args[:4], timeout, *args[5:]), kwargs
    return args, {**kwargs, "timeout": timeout}


def play_suite(exe: Path, game_dir: str | None, parallel: int, names: list[str] | None) -> Path:
    """Play the scenarios on the coverage exe, one profile directory each; the merged profile's path. Exits 1 on a failure or a missing profile."""
    scenarios = reference.scenario_files()
    unknown = [n for n in names or [] if n not in scenarios]
    if unknown:
        sys.exit("coverage: no such scenario: %s" % ", ".join(unknown))
    if names:
        scenarios = reference.with_savers({n: scenarios[n] for n in names}, scenarios)
    if RUN_DIR.exists():
        sys.exit("coverage: %s exists from an earlier run; remove it first" % RUN_DIR.relative_to(ROOT))
    local = threading.local()
    original_play = reference.play_scenario
    original_tracediff_play = tracediff.play

    timed_out: set[str] = set()

    def tracediff_play(*args, **kwargs):
        name = getattr(local, "scenario", None)
        if name:
            for stale in (RUN_DIR / name).glob("*.profraw"):
                stale.unlink()
            profile = windows_path(RUN_DIR / name) + "\\cov-%p.profraw"
            kwargs["env"] = {**os.environ, "LLVM_PROFILE_FILE": profile, "BT_NATIVE_MODULES": "1"}
            if name in timed_out:
                args, kwargs = with_retry_timeout(args, kwargs)
        try:
            return original_tracediff_play(*args, **kwargs)
        except tracediff.Error as e:
            if name and TIMED_OUT in str(e):
                timed_out.add(name)
            raise

    def play_scenario(exe, scenario, *args, **kwargs):
        local.scenario = scenario.stem
        (RUN_DIR / scenario.stem).mkdir(parents=True, exist_ok=True)
        return original_play(exe, scenario, *args, **kwargs)

    failed: dict[str, str] = {}
    tracediff.play = tracediff_play
    reference.play_scenario = play_scenario
    original_rate = reference.RUN_TICKS_PER_SECOND
    reference.RUN_TICKS_PER_SECOND = TICKS_PER_SECOND
    try:
        reference.play_all(exe, scenarios, game_dir, parallel, failed=failed, retry_any=True)
    finally:
        tracediff.play = original_tracediff_play
        reference.play_scenario = original_play
        reference.RUN_TICKS_PER_SECOND = original_rate
    problems = [f"{n}: failed to run: {m}" for n, m in sorted(failed.items())]
    profiles = []
    for name in sorted(scenarios):
        found = sorted((RUN_DIR / name).glob("*.profraw"))
        if name not in failed and not found:
            problems.append(f"{name}: wrote no profile")
        profiles += found
    if problems:
        sys.exit("coverage: the suite is incomplete, so this is not a baseline:\n" + "\n".join(problems))
    merged = RUN_DIR / "merged.profdata"
    subprocess.run(["llvm-profdata", "merge", "-sparse", "-o", str(merged), *map(str, profiles)], check=True)
    return merged


def export(exe: Path, profdata: Path) -> dict:
    """The llvm-cov export (JSON) of the exe with the profile."""
    with tempfile.TemporaryFile("w+") as out:
        subprocess.run(["llvm-cov", "export", "-format=text", "-skip-expansions", str(exe),
                        f"-instr-profile={profdata}"], stdout=out, check=True)
        out.seek(0)
        return json.load(out)


def parse_bindings(text: str) -> dict[tuple[str, str], str]:
    """(subsystem, slot) -> function of every `s_<subsystem>.<Slot> = [cast]<Function>;` line of native.cpp."""
    found = {}
    for m in re.finditer(r"^\s*s_(\w+)\.(\w+)\s*=\s*(?:\([^;]*\))?\s*(\w+)\s*;", text, re.M):
        found[(m.group(1), m.group(2))] = m.group(3)
    return found


def read_entry_counts(text: str) -> dict[tuple[str, str], int]:
    """(file of a static function or empty, plain name) -> entry count, summed over overloads, from `llvm-profdata show --all-functions --counts`."""
    counts: dict[tuple[str, str], int] = {}
    key = None
    for line in text.splitlines():
        if line.startswith("  ") and not line.startswith("   ") and line.endswith(":"):
            name = line.strip()[:-1]
            static = re.match(r"([\w.\-]+\.cpp):", name) if not name.startswith("?") else None
            key = (static.group(1) if static else "", plain_name(name))
        elif key and line.strip().startswith("Function count:"):
            counts[key] = counts.get(key, 0) + int(line.split(":")[1])
            key = None
    return counts


def function_count(counts: dict[tuple[str, str], int], function: str, wrapper: bool) -> int | None:
    """The entries of a bound function, or None when the profile has no such function. A wrapper is a static of native.cpp; a direct binding matches the name in any file."""
    found = [n for (file, name), n in counts.items() if name == function and (file == NATIVE_FILE if wrapper else True)]
    return sum(found) if found else None


def profile_counts(run: Path) -> dict[tuple[str, str], int]:
    """The entry counts of one scenario's merged profiles (its *.profraw files)."""
    raws = sorted(run.glob("*.profraw"))
    with tempfile.TemporaryDirectory() as d:
        merged = Path(d) / "run.profdata"
        subprocess.run(["llvm-profdata", "merge", "-sparse", "-o", str(merged), *map(str, raws)], check=True)
        shown = subprocess.run(["llvm-profdata", "show", "--all-functions", "--counts", str(merged)],
                               check=True, capture_output=True, text=True).stdout
    return read_entry_counts(shown)


def slot_table(subsystem: str, slots: list[str], bindings: dict[tuple[str, str], str],
               runs: dict[str, dict[tuple[str, str], int]], ticks: dict[str, int], reasons: dict[str, str]) -> dict:
    """The table of one subsystem: per slot its function, binding, entering scenarios (fewest ticks first) and never-reason, and the greedy set."""
    rows = []
    for slot in slots:
        function = bindings.get((subsystem, slot))
        wrapper = bool(function) and function.endswith(WRAPPER_SUFFIX)
        entering = []
        for scenario, counts in runs.items():
            n = function_count(counts, function, wrapper) if function else None
            if n:
                entering.append({"scenario": scenario, "count": n, "ticks": ticks.get(scenario, 0)})
        entering.sort(key=lambda e: (e["ticks"], e["scenario"]))
        rows.append({"slot": slot, "function": function, "binding": "wrapper" if wrapper else "direct",
                     "scenarios": entering, "never": not entering, "reason": reasons.get(function or "", "") if not entering else ""})
    return {"subsystem": subsystem, "slots": rows, "greedy": greedy_set(rows, ticks)}


def greedy_set(rows: list[dict], ticks: dict[str, int]) -> list[str]:
    """Scenarios, picked one at a time by most still-missing slots entered and then fewest ticks, until every slot some scenario enters is."""
    enters: dict[str, set[str]] = {}
    for row in rows:
        for e in row["scenarios"]:
            enters.setdefault(e["scenario"], set()).add(row["slot"])
    missing = set().union(*enters.values()) if enters else set()
    chosen = []
    while missing:
        best = min(enters, key=lambda s: (-len(enters[s] & missing), ticks.get(s, 0), s))
        if not enters[best] & missing:
            break
        chosen.append(best)
        missing -= enters[best]
    return chosen


def render_slots(t: dict) -> str:
    """The text of one subsystem's table."""
    lines = [f"{t['subsystem']}: {len(t['slots'])} slots"]
    for row in t["slots"]:
        mark = "direct, upper bound" if row["binding"] == "direct" else "wrapper"
        lines.append(f"  {row['slot']} = {row['function']} ({mark})")
        if row["never"]:
            lines.append("    never" + (f": {row['reason']}" if row["reason"] else ""))
        for e in row["scenarios"]:
            lines.append(f"    {e['scenario']}  {e['count']}  {e['ticks']} ticks")
    lines.append("  smallest set: " + (", ".join(t["greedy"]) or "none"))
    return "\n".join(lines)


def never_reasons() -> dict[str, str]:
    """Function name -> reason of its never-entered row in data/coverage.csv."""
    out: dict[str, str] = {}
    for t in read_csv(OUT).values():
        for (name, _, _), reason in t.reasons.items():
            out.setdefault(name, reason)
    return out


def slots_main(names: list[str], runs_dir: Path, json_path: Path | None) -> None:
    """Print the slot tables of the named subsystems (`all` for every seam) from the profiles in runs_dir."""
    members = {sub: struct for sub, struct in replayschema.seam_members()}
    wanted = list(members) if "all" in names else names
    unknown = [n for n in wanted if n not in members]
    if unknown:
        sys.exit("coverage: no such subsystem: %s (have %s)" % (", ".join(unknown), ", ".join(members)))
    dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir() and any(d.glob("*.profraw"))) if runs_dir.is_dir() else []
    if not dirs:
        sys.exit(f"coverage: no per-scenario profiles in {runs_dir}; play the suite first")
    scenarios = reference.scenario_files()
    ticks = {d.name: reference.scenario_ticks(scenarios[d.name]) for d in dirs if d.name in scenarios}
    runs = {d.name: profile_counts(d) for d in dirs}
    bindings = parse_bindings(NATIVE.read_text())
    reasons = never_reasons() if OUT.is_file() else {}
    tables = []
    for sub in wanted:
        slots = [s["name"] for s in replayschema.parse_interface(sub, members[sub])["slots"]]
        tables.append(slot_table(sub, slots, bindings, runs, ticks, reasons))
    print("\n\n".join(render_slots(t) for t in tables))
    if json_path:
        json_path.write_text(json.dumps({"runs": str(runs_dir), "subsystems": tables}, indent=1) + "\n")


def scenario_sets(export_json: dict) -> tuple[set[tuple[str, str, int]], set[tuple[str, str]]]:
    """({(file, decorated name, line)} of the game lines hit, {(file, decorated name)} of the game functions entered) of an llvm-cov export, copies of one function merged."""
    groups: dict[tuple[str, str], list[Copy]] = {}
    for data in export_json.get("data", []):
        for entry in data.get("functions", []):
            copy = parse_function(entry)
            if copy is not None:
                groups.setdefault((copy.file, copy.decorated), []).append(copy)
    lines: set[tuple[str, str, int]] = set()
    functions: set[tuple[str, str]] = set()
    for (file, decorated), copies in groups.items():
        fn = merge_copies(copies)
        if fn.entered:
            functions.add((file, decorated))
        for c in copies:
            lines.update((file, decorated, line) for line, count in c.line_counts.items() if count > 0)
    return lines, functions


def trace_ticks(name: str, scenario: Path) -> int:
    """The ticks the scenario plays: the rows of its stored trace (a game that ends early stops before its `ticks` line), else its `ticks` value."""
    trace = reference.TRACES / f"{name}.txt"
    if trace.is_file():
        rows = sum(1 for line in trace.read_text().splitlines() if line[:1].isdigit())
        if rows:
            return rows
    return reference.scenario_ticks(scenario)


def scenario_players(path: Path) -> int:
    """The number of players a scenario file declares."""
    return len(set(re.findall(r"^player(\d+)\.side", path.read_text(), re.M)))


def choose_tier(lines: dict[str, set], ticks: dict[str, int], players: dict[str, int], savers: dict[str, str],
                max_ticks: int | None = None, eight: str | None = None) -> list[tuple[str, int]]:
    """[(scenario, new lines)] in the order the greedy cover takes them: most new lines per tick (at least CHOOSE_FLOOR_TICKS ticks each) until the best adds fewer than CHOOSE_MIN_NEW_LINES, then the best CHOOSE_PLAYERS-player scenario if none is in. `eight` goes first and is the only scenario of CHOOSE_PLAYERS players. A saver follows the loader that loads it. No scenario longer than max_ticks."""
    pool = {n for n in lines if max_ticks is None or ticks[n] <= max_ticks}
    if eight is not None:
        if eight not in lines:
            sys.exit(f"coverage: no profile of {eight}")
        if players[eight] < CHOOSE_PLAYERS:
            sys.exit(f"coverage: {eight} has {players[eight]} players, not {CHOOSE_PLAYERS}")
        if eight not in pool:
            sys.exit(f"coverage: {eight} is longer than --max-ticks {max_ticks}")
    if eight is not None:
        pool = {n for n in pool if players[n] < CHOOSE_PLAYERS or n == eight}
    covered: set = set()
    chosen: list[tuple[str, int]] = []

    def take(name: str) -> None:
        chosen.append((name, len(lines[name] - covered)))
        covered.update(lines[name])
        saver = savers.get(name)
        if saver in lines and saver not in {n for n, _ in chosen}:
            take(saver)

    def best(names: set[str]) -> tuple[str, int] | None:
        rest = names - {n for n, _ in chosen}
        if not rest:
            return None
        name = min(rest, key=lambda n: (-Fraction(len(lines[n] - covered), max(ticks[n], CHOOSE_FLOOR_TICKS)), ticks[n], n))
        return name, len(lines[name] - covered)

    if eight is not None:
        take(eight)
    while (pick := best(pool)) and pick[1] >= CHOOSE_MIN_NEW_LINES:
        take(pick[0])
    if not any(players[n] >= CHOOSE_PLAYERS for n, _ in chosen):
        pick = best({n for n in pool if players[n] >= CHOOSE_PLAYERS})
        if pick is None:
            sys.exit(f"coverage: no scenario of {CHOOSE_PLAYERS} players to choose")
        take(pick[0])
    return chosen


def render_tier(chosen: list[tuple[str, int]], lines: dict[str, set], functions: dict[str, set], ticks: dict[str, int],
                players: dict[str, int]) -> str:
    """The chosen scenarios, one per line with players, ticks and new lines, then the totals and the share of the union's lines and functions."""
    names = [n for n, _ in chosen]
    new = dict(chosen)
    union_lines = set().union(*lines.values())
    union_functions = set().union(*functions.values())
    got_lines = set().union(*(lines[n] for n in names))
    got_functions = set().union(*(functions[n] for n in names))
    out = [f"{'scenario':<34}{'players':>8}{'ticks':>8}{'new lines':>10}"]
    out += [f"{n:<34}{players[n]:>8}{ticks[n]:>8}{new[n]:>10}" for n in names]
    out.append(f"{len(names)} scenarios, {sum(ticks[n] for n in names)} of {sum(ticks.values())} ticks")
    out.append(f"lines: {percent(len(got_lines), len(union_lines))} of the full suite's ({len(got_lines)}/{len(union_lines)})")
    out.append(f"functions: {percent(len(got_functions), len(union_functions))} of the full suite's ({len(got_functions)}/{len(union_functions)})")
    return "\n".join(out)


def scenario_profile(run: Path, exe: Path) -> tuple[set, set]:
    """The line and function sets of one scenario's profiles (its *.profraw files)."""
    raws = sorted(run.glob("*.profraw"))
    with tempfile.TemporaryDirectory() as d:
        merged = Path(d) / "run.profdata"
        subprocess.run(["llvm-profdata", "merge", "-sparse", "-o", str(merged), *map(str, raws)], check=True)
        return scenario_sets(export(exe, merged))


def choose_main(exe: Path, runs_dir: Path, max_ticks: int | None, eight: str | None) -> None:
    """Print the greedy tier cover of the profiles in runs_dir."""
    dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir() and any(d.glob("*.profraw"))) if runs_dir.is_dir() else []
    if not dirs:
        sys.exit(f"coverage: no per-scenario profiles in {runs_dir}; play the suite first")
    scenarios = reference.scenario_files()
    names = [d.name for d in dirs if d.name in scenarios]
    with ThreadPoolExecutor(max_workers=4) as pool:
        sets = dict(zip(names, pool.map(lambda n: scenario_profile(runs_dir / n, exe), names)))
    lines = {n: s[0] for n, s in sets.items()}
    functions = {n: s[1] for n, s in sets.items()}
    ticks = {n: trace_ticks(n, scenarios[n]) for n in names}
    players = {n: scenario_players(scenarios[n]) for n in names}
    savers = {n: tracediff.scenario_load(scenarios[n]) for n in names}
    chosen = choose_tier(lines, ticks, players, savers, max_ticks, eight)
    print(render_tier(chosen, lines, functions, ticks, players))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exe", type=Path, default=DEFAULT_EXE, help="the coverage build (default build/coverage/TotalA.exe)")
    parser.add_argument("--game-dir", help="the game's install (default: Steam's)")
    parser.add_argument("--parallel", type=int, metavar="N", help="scenarios played at once")
    parser.add_argument("--scenario", nargs="+", metavar="NAME", help="play only these (refuses --write and --check)")
    parser.add_argument("--tier", action="store_true",
                        help=f"play reference.GATE_TIER and fail when its lines are under {TIER_LINE_FLOOR}%% of data/coverage.csv's")
    parser.add_argument("--from", dest="profdata", type=Path, metavar="PROFDATA",
                        help="use this merged profile and play nothing")
    parser.add_argument("--live-counters", type=Path, metavar="FILE",
                        help="the counters live code increments, from the coverage link (default: live_counters.txt beside the exe)")
    parser.add_argument("--write", action="store_true", help="write data/coverage.csv")
    parser.add_argument("--check", action="store_true", help="fail if a subsystem's coverage fell below data/coverage.csv")
    parser.add_argument("--slots", action="append", metavar="SUBSYSTEM",
                        help="print which scenarios enter each slot of the subsystem (repeatable, or all), from build/coverage-run; plays nothing")
    parser.add_argument("--runs", type=Path, metavar="DIR", default=RUN_DIR, help="with --slots, the directory of per-scenario profiles")
    parser.add_argument("--json", type=Path, metavar="FILE", help="with --slots, also write the table as JSON")
    parser.add_argument("--choose-tier", action="store_true",
                        help="print the greedy tier cover of the profiles in --runs (default build/coverage-run); plays nothing")
    parser.add_argument("--max-ticks", type=int, metavar="N", help="with --choose-tier, leave out scenarios longer than N ticks")
    parser.add_argument("--eight", metavar="NAME", help="with --choose-tier, the 8-player scenario to take first (default: the rule's choice)")
    args = parser.parse_args()
    if args.choose_tier:
        choose_main(args.exe, args.runs, args.max_ticks, args.eight)
        return
    if args.max_ticks is not None or args.eight:
        sys.exit("coverage: --max-ticks and --eight go with --choose-tier")
    if args.slots:
        slots_main(args.slots, args.runs, args.json)
        return
    if args.tier and (args.scenario or args.write or args.check or args.profdata):
        sys.exit("coverage: --tier plays the tier; it cannot be used with --scenario, --write, --check or --from")
    if args.tier and not OUT.is_file():
        sys.exit(f"coverage: {OUT.relative_to(ROOT)} is missing; write it with --write")
    if args.scenario and (args.write or args.check):
        sys.exit("coverage: --scenario plays a subset; it cannot be used with --write or --check")
    if args.write and args.check:
        sys.exit("coverage: use --write or --check, not both")
    if args.check and not OUT.is_file():
        sys.exit(f"coverage: {OUT.relative_to(ROOT)} is missing; write it with --write")
    if not args.exe.is_file():
        sys.exit(f"coverage: no exe at {args.exe}")
    noorig.refuse(args.exe)
    live_path = args.live_counters or args.exe.parent / LIVE_COUNTERS
    if not live_path.is_file():
        sys.exit(f"coverage: no {live_path}; rebuild the coverage build to write it")
    profdata = args.profdata or play_suite(args.exe, args.game_dir, args.parallel or reference.default_parallel(),
                                           list(reference.GATE_TIER) if args.tier else args.scenario)
    print(f"profile: {profdata}")
    by_key, by_name = read_subsystems()
    old = read_csv(OUT) if OUT.is_file() else {}
    marked = unstable_keys(old)
    apart = apart_keys(old)
    if (args.write or args.check) and apart and misplaced_apart(old, slot_natives()):
        sys.exit(misplaced_apart(old, slot_natives()))
    totals, excluded, unassigned = summarize(export(args.exe, profdata), by_key, by_name,
                                           read_live_counters(live_path), marked, apart)
    if (args.write or args.check) and unmatched_unstable(marked, totals):
        sys.exit(unmatched_unstable(marked, totals))
    print(table(totals))
    if apart_list(totals):
        print(apart_list(totals))
    if args.write and not totals:
        sys.exit("coverage: no game function in the export; not writing an empty baseline")
    print(f"excluded (harness, build, outside the repository): {excluded} functions")
    print(f"unassigned: {unassigned} functions")
    if args.tier:
        text, reached = tier_report(totals, read_csv(OUT))
        print(text)
        if not reached:
            sys.exit(f"coverage: the tier's lines are under {TIER_LINE_FLOOR}% of the full suite's")
        print(f"coverage: the tier reaches {TIER_LINE_FLOOR}% of the full suite's lines")
    if args.write:
        if OUT.is_file():
            carry_reasons(totals, old)
        write_csv(totals, OUT)
        write_functions(totals, FUNCTIONS)
        print(f"wrote {shown(OUT)} and {shown(FUNCTIONS)}")
        if unreasoned(totals):
            sys.exit(unreasoned(totals))
    if args.check:
        carry_reasons(totals, old)
        if entered_apart(totals):
            sys.exit(entered_apart(totals))
        falls, notes = compare(old, totals)
        for note in notes:
            print(f"note: {note}")
        if notes:
            print("coverage rose or is new: run with --write to update the baseline")
        if falls:
            sys.exit("\n".join(filter(None, ["coverage fell:\n" + "\n".join(falls),
                                            fallen_functions(falls, old, totals, FUNCTIONS), unreasoned(totals)])))
        if unreasoned(totals):
            sys.exit(unreasoned(totals))
        print("coverage: no subsystem fell")


if __name__ == "__main__":
    main()
