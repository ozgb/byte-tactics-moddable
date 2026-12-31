"""Find where two builds' game logic first differs, on one reference scenario.

    uv run tools/tracediff.py A/TotalA.exe B/TotalA.exe --scenario reference/scenarios/skirmish2.txt
    uv run tools/tracediff.py --traces a/trace.txt b/trace.txt
    uv run tools/tracediff.py --dumps a/dump.txt b/dump.txt --at 900 units
    uv run tools/tracediff.py A/TotalA.exe B/TotalA.exe --scenario reference/scenarios/skirmish2.txt --events
    uv run tools/tracediff.py --event-logs a/events.txt b/events.txt
    uv run tools/tracediff.py A/TotalA.exe B/TotalA.exe --scenario reference/scenarios/skirmish2.txt --display
    uv run tools/tracediff.py --display-lists a/displaylist.txt b/displaylist.txt

Runs both exes on the scenario under Wine (tools/playtest.py --testmode), compares
the trace.txt each writes and reports the first tick and phase whose hashes differ.
It then runs both again with `--testdump <tick>` and prints every field of that
phase that differs, with its value in A and in B. Set WINEARCH=win64 for Wine.

    first divergence: tick 900, phase units
      phase function: UpdateAllUnits (FUNCTION: 0x48ad30)
      first differing field: units[12].health: a=0x0064 b=0x0063
      all 1 differing fields:
        units[12].health: a=0x0064 b=0x0063

The row `world` is the tables hashed once per tick (game scalars, map, line of sight, orders), after the last
phase's row. The pathfinder's own report (`pathfinder.*`), economy's report (`economyState.*`), ai's report (`aiState.*`), map's report (`mapState.*`), players' report (`playersState.*`), weapons' report (`weaponsState.*`), los_radar's sight cache and eyes (`losRadarState.*`), weapons' report (`weaponsState.explodedPieces[i].*`, `weaponsState.debris[d].*`, `weaponsState.pieces[i].*`, `weaponsState.units[i].*`, `weaponsState.projectiles[p].*`), orders' report (`ordersState.units[i].*`), movement's report (`movementState.units[i].*`), units' report (`unitsState.units[i].*`), scripts' report (`scriptsState.units[i].*`), the path results
(`results[k].*`), the economy events (`economy[k].*`), the features events (`features[k].*`), the share packets
(`packets[k].*`) wind_meteors' events (`windMeteors[k].*`), targeting's events (`targeting[k].*`) los_radar's events (`los_radar[k].*`) map's events (`map[k].*`) players' events (`playersEvents[k].*`) ai's events (`aiEvents[k].*`) weapons' events (`weaponsEvents[k].*`), orders' events (`ordersEvents[k].*`), movement's events (`movementEvents[k].*`), units' events (`unitsEvents[k].*`) and scripts' events (`scriptsEvents[k].*`) are dumped but not hashed: they show the modules' state
and what they delivered at a divergence. A dump holds them after every phase
(the share packets after the last phase only), so the fields of a `world` divergence are read from the last phase's
lines.

The row `tick` is hashed after the whole step (the tail after `meteors` included): the phase rows' state, then the
tables of `world`, in one hash. Its dump block is the `tick` block. `--end-of-tick` (two exes, or `--traces`)
compares only the `tick` rows and reports the first tick whose `tick` row differs, as phase `tick`; when the `tick` rows are all
equal it looks at the `view` rows and reports the first that differs, as phase `view`.

The row `view` (format 10) hashes the player view of the end of the tick (docs/view.md, "The recorded view"). Its divergence is not
a dump block: both builds play again with `--testdump <tick>`, which also writes views/<tick>.bin beside the trace, and the first
field in which the two files differ is named (tools/viewblock.py), with both values. `--traces` does the same when a
`views/<tick>.bin` lies beside each trace.txt.

With `--events` or `--event-logs`, `--end-of-tick` compares the two sim event logs tick by tick under the rule of docs/events-log.md ("What the check compares"): it names the first tick whose `tick` line of the event digest differs and, in it, the first record that the logs hold a different number of times, or else the first pair of kinds whose projection differs and the first record of that projection that differs, with both records and their line numbers.

With `--display`, both exes play the scenario and their display digests (display.txt, docs/display-log.md) are compared; at the first frame that differs both play again with `-testdisplay <tick>` (`-testdisplay all` for a frame of tick 0, such as a loading frame; `--display-tick TICK` names the tick and skips the first pair of runs) and the first item of that frame's display lists that differs is printed, with both lines and their line numbers. `--display-lists` compares two displaylist.txt files without running. `--end-of-tick` compares frame numbers, ticks, counts and `set` of the digests, and the items of a frame as sorted `<layer> <item>` lines.

`--traces` compares existing trace files without running, and reports the first
divergence only. `--dumps` diffs the phase of two existing dump files.

`--reference a|b` says which side's dump came from the reference build, whose leaf names predate the
renames on moddable. Its names are translated to the modern ones before diffing, using the tables of
src/harness/trace_schema.h in this tree and on `--reference-ref` (default origin/reference), matched
by table and offset. A leaf with the same offset and size in both is renamed. Leaves that were split
or merged are compared once, as the bytes they cover, under the modern names joined by "/". Without
`--reference` the names are compared as they are.

`--poison-b` runs B with `playtest.py --poison` (new allocations filled with 0xCD), A as usual.

`--ignore-view-seed` accepts traces whose headers differ only in view_seed (any
other header difference is still refused). In run mode, give `--scenario` twice
to run A on the first file and B on the second.

Exit status: 0 if the traces are identical, 1 if they differ, 2 on a usage
error, a failed run or traces that cannot be compared (different seeds or
scenario).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import displaylog
import eventdigest
import viewblock
from traceschema import TRACE_FORMAT

ROOT = Path(__file__).resolve().parent.parent
PHASES = ("net", "units", "projectiles", "explosions", "players", "features", "wind", "meteors", "world", "tick", "view")
DUMP_PHASES = tuple(p for p in PHASES if p != "view")
VIEWS_DIR = "views"
PHASE_FUNCTIONS = {
    "net": ("HandleNetPackets", 0x453D40),
    "units": ("UpdateAllUnits", 0x48AD30),
    "projectiles": ("UpdateProjectiles", 0x49B720),
    "explosions": ("UpdateExplosions", 0x420F30),
    "players": ("UpdatePlayers", 0x464F80),
    "features": ("UpdateFeatures", 0x424050),
    "wind": ("UpdateWind", 0x490C40),
    "meteors": ("UpdateMeteors", 0x437DE0),
}
DUMP_PHASE = {"world": "meteors"}
SCHEMA_PATH = "src/harness/trace_schema.h"
DEFAULT_REFERENCE_REF = "origin/reference"
FIELD_TABLE = re.compile(r"static const TraceField (k\w+Fields)\[\] = \{\n(.*?)\n\};", re.S)
FIELD_ROW = re.compile(r'\{ "([^"]*)", 0x([0-9a-f]+), (\d+), (TF_\w+),')
ORDER_TABLES = ("Order", "OrderPosY")
FX_TABLES = ("ApproachRadius", "RingApproach", "PointMarker", "PathOrder", "PathOrderRef", "PathOrderPosY", "PathOrderHeading",
             "PathOrderPiece", "PathOrderFollow", "AirManeuverOrder", "AirManeuverOrderHeading")
TIMER_TABLES = ("AssaultTimer", "EscortTimer", "SpatialTimer", "SquadTimer")
CONDITION_TABLES = ("MissionCondition", "ConditionNumUnits", "ConditionNumLeft")
PATH_TABLES = [
    (r"units\[\d+\]\.(?:list|list2)\[\d+\]", ORDER_TABLES),
    (r"units\[\d+\]\.motion", ("UnitMotion",)),
    (r"units\[\d+\]\.script\.transforms\[\d+\]", ("PieceTransform",)),
    (r"units\[\d+\]", ("Unit",)),
    (r"orderFx\[\d+\]", FX_TABLES),
    (r"projectiles\[\d+\]", ("Projectile",)),
    (r"aiState\.players\[\d+\]\.ai", ("PlayerAI",)),
    (r"aiState\.players\[\d+\]\.squadManager\.timers\[\d+\]", TIMER_TABLES),
    (r"aiState\.players\[\d+\]\.squadManager", ("SquadManager",)),
    (r"aiState\.players\[\d+\]\.squads\[\d+\]", ("Squad",)),
    (r"players\[\d+\]\.econ", ("UnitResources",)),
    (r"players\[\d+\]", ("Player",)),
    (r"features\[\d+\]", ("SpotObject", "SpotAnim")),
    (r"spatial\[\d+\]|spatial\.overflow|mapState\.spatial\[\d+\]|mapState\.overflow", ("Rec",)),
    (r"losRadarState\.eyes\[\d+\]", ("Eye",)),
    (r"pathfinder\.pool\[\d+\]", ("Node",)),
    (r"pathfinder", ("Pathfinder", "PathfinderSearch")),
    (r"moveClasses\[\d+\]", ("MoveClass",)),
    (r"playersState\.conditions\.(?:victory|defeat)\[\d+\]", CONDITION_TABLES),
    (r"playersState\.conditions", ("MissionConditions",)),
    (r"mission", ("MissionData", "MissionStartRest")),
    (r"weapons\[\d+\]", ("WeaponDefData",)),
    (r"defs\[\d+\]", ("UnitDefData",)),
    (r"wind", ("Wind",)),
    (r"game", ("GameScalar",)),
]
COMPILED_PATH_TABLES = [(re.compile(f"({stem})\\.(.*)", re.S), [f"k{t}Fields" for t in tables])
                        for stem, tables in PATH_TABLES]
COMPARED_HEADERS = ("scenario", "game_seed", "crt_seed", "view_seed")


class Error(Exception):
    pass


def parse_row(line: str) -> tuple[int, str, str] | None:
    """The (tick, phase, hash) of a trace row, or None when the line is not one."""
    words = line.split()
    if len(words) == 3 and words[0].isdigit() and words[1] in PHASES:
        return int(words[0]), words[1], words[2]
    return None


def parse_trace(path: Path) -> tuple[dict[str, str], list[tuple[int, str, str]]]:
    """The header lines as a dict, and the (tick, phase, hash) lines."""
    header: dict[str, str] = {}
    rows: list[tuple[int, str, str]] = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        words = line.split()
        if n == 1:
            if words != ["bt-trace", str(TRACE_FORMAT)]:
                raise Error(f"{path}: not a bt-trace {TRACE_FORMAT} file")
        elif row := parse_row(line):
            rows.append(row)
        elif rows or not words:
            raise Error(f"{path}:{n}: unexpected line")
        else:
            header[words[0]] = line[len(words[0]):].strip()
    return header, rows


def check_headers(a: dict[str, str], b: dict[str, str], ignore_view_seed: bool = False) -> None:
    keys = [k for k in COMPARED_HEADERS if not (ignore_view_seed and k == "view_seed")]
    bad = [f"{k}: a={a.get(k)} b={b.get(k)}" for k in keys if a.get(k) != b.get(k)]
    if bad:
        raise Error("the traces are not of the same run, " + "; ".join(bad))


def end_of_tick_rows(rows: list[tuple[int, str, str]], phase: str = "tick") -> list[tuple[int, str, str]]:
    """The `tick` rows of a trace (the rows of another `phase`, such as `view`, when named)."""
    return [row for row in rows if row[1] == phase]


def end_of_tick_divergence(a: list[tuple[int, str, str]], b: list[tuple[int, str, str]]) -> tuple[int, str] | None:
    """The first tick whose `tick` row differs, else the first whose `view` row differs, else None.

    The state is the verdict (docs/trace-format.md, section 6); the view is looked at only when the states are equal."""
    return first_divergence(end_of_tick_rows(a), end_of_tick_rows(b)) or first_divergence(
        end_of_tick_rows(a, "view"), end_of_tick_rows(b, "view"))


def first_divergence(a: list[tuple[int, str, str]], b: list[tuple[int, str, str]]) -> tuple[int, str] | None:
    for x, y in zip(a, b):
        if x != y:
            return (x[0], x[1]) if x[:2] == y[:2] else min((x[:2], y[:2]), key=lambda t: (t[0], PHASES.index(t[1])))
    if len(a) != len(b):
        return (a if len(a) > len(b) else b)[min(len(a), len(b))][:2]
    return None


def parse_dump(path: Path) -> dict[tuple[int, str], dict[str, str]]:
    """Path -> value for each (tick, phase), paths in file order."""
    out: dict[tuple[int, str], dict[str, str]] = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if n == 1:
            if line.split() != ["bt-dump", str(TRACE_FORMAT)]:
                raise Error(f"{path}: not a bt-dump {TRACE_FORMAT} file")
            continue
        m = re.fullmatch(r"(\d+) (\w+) (\S+) (.*)", line)
        if not m:
            raise Error(f"{path}:{n}: unexpected line")
        out.setdefault((int(m[1]), m[2]), {})[m[3]] = m[4]
    return out


def diff_dumps(a: Path, b: Path, tick: int, phase: str, reference: str | None = None,
               maps: dict[str, TableMap] | None = None) -> list[tuple[str, str, str]]:
    """The (path, a value, b value) of each field of that phase that differs; "-" if absent.

    With reference "a" or "b" (and the maps from build_maps), that side's names become the modern ones."""
    phase = DUMP_PHASE.get(phase, phase)
    fa = parse_dump(a).get((tick, phase), {})
    fb = parse_dump(b).get((tick, phase), {})
    if reference:
        if maps is None:
            raise Error("--reference needs the schema maps")
        fa = translate_phase(fa, maps, reference == "a")
        fb = translate_phase(fb, maps, reference == "b")
    if not fa and not fb:
        raise Error(f"no tick {tick} phase {phase} in either dump")
    return [(k, fa.get(k, "-"), fb.get(k, "-")) for k in [*fa, *(k for k in fb if k not in fa)]
            if fa.get(k) != fb.get(k) and not (reference and same_bytes(fa.get(k), fb.get(k)))]


class Leaf(NamedTuple):
    name: str
    offset: int
    size: int

    @property
    def key(self) -> str:
        return self.name or f"+{self.offset:#x}"

    @property
    def end(self) -> int:
        return self.offset + self.size


class Group(NamedTuple):
    key: str
    reference: tuple[Leaf, ...]
    modern: tuple[Leaf, ...]


class TableMap(NamedTuple):
    renames: dict[str, str]
    reference_groups: dict[str, Group]
    modern_groups: dict[str, Group]


def parse_leaf_tables(text: str) -> dict[str, list[Leaf]]:
    """The leaves of each kXxxFields table of a trace_schema.h."""
    return {m[1]: [Leaf(r[1], int(r[2], 16), int(r[3])) for r in FIELD_ROW.finditer(m[2])]
            for m in FIELD_TABLE.finditer(text)}


def overlapping_groups(reference: list[Leaf], modern: list[Leaf]) -> list[Group]:
    """The runs of leaves that cover the same bytes in the two tables but have no leaf in common."""
    both = {(leaf.offset, leaf.size) for leaf in reference} & {(leaf.offset, leaf.size) for leaf in modern}
    loose = sorted([(leaf, True) for leaf in reference if (leaf.offset, leaf.size) not in both] +
                   [(leaf, False) for leaf in modern if (leaf.offset, leaf.size) not in both],
                   key=lambda t: (t[0].offset, t[0].end))
    runs: list[list[tuple[Leaf, bool]]] = []
    end = -1
    for item in loose:
        if runs and item[0].offset < end:
            runs[-1].append(item)
            end = max(end, item[0].end)
        else:
            runs.append([item])
            end = item[0].end
    groups = []
    for run in runs:
        ref = tuple(leaf for leaf, is_ref in run if is_ref)
        mod = tuple(leaf for leaf, is_ref in run if not is_ref)
        if ref and mod:
            groups.append(Group("/".join(leaf.key for leaf in mod), ref, mod))
    return groups


def table_map(reference: list[Leaf], modern: list[Leaf]) -> TableMap:
    by_place = {(leaf.offset, leaf.size): leaf for leaf in modern}
    renames = {leaf.key: by_place[leaf.offset, leaf.size].key for leaf in reference
               if (leaf.offset, leaf.size) in by_place}
    groups = overlapping_groups(reference, modern)
    return TableMap(renames,
                    {leaf.key: g for g in groups for leaf in g.reference},
                    {leaf.key: g for g in groups for leaf in g.modern})


def build_maps(reference_text: str, modern_text: str) -> dict[str, TableMap]:
    """A TableMap for each table the two trace_schema.h share, matched by table and offset."""
    ref, mod = parse_leaf_tables(reference_text), parse_leaf_tables(modern_text)
    return {name: table_map(ref[name], mod[name]) for name in ref if name in mod}


def value_bytes(value: str) -> str | None:
    """The memory-order hex of a dumped scalar or byte run, None for a pointer."""
    if value.startswith("hex:"):
        return value[4:]
    if re.fullmatch(r"0x(?:[0-9a-f]{2})+", value):
        digits = value[2:]
        return "".join(digits[i:i + 2] for i in range(len(digits) - 2, -2, -2))
    return None


def same_bytes(a: str | None, b: str | None) -> bool:
    """Whether two dumped values are the same bytes, whether printed as a scalar or as a byte run."""
    if a is None or b is None:
        return False
    bytes_a, bytes_b = value_bytes(a), value_bytes(b)
    return bytes_a is not None and bytes_a == bytes_b


def group_value(leaves: tuple[Leaf, ...], values: dict[str, str]) -> str:
    present = [values[leaf.key] for leaf in leaves if leaf.key in values]
    as_bytes = [value_bytes(v) for v in present]
    if all(b is not None for b in as_bytes):
        return "hex:" + "".join(as_bytes)
    return ",".join(present)


def locate_leaf(path: str, maps: dict[str, TableMap], from_reference: bool) -> tuple[str, str | Group] | None:
    """(stem, new leaf name or Group) for a dumped path whose leaf the maps know."""
    for pattern, tables in COMPILED_PATH_TABLES:
        m = pattern.fullmatch(path)
        if not m:
            continue
        for table in tables:
            tm = maps.get(table)
            if tm is None:
                continue
            groups = tm.reference_groups if from_reference else tm.modern_groups
            if m[2] in groups:
                return m[1], groups[m[2]]
            if from_reference and m[2] in tm.renames:
                return m[1], tm.renames[m[2]]
        return None
    return None


def translate_phase(fields: dict[str, str], maps: dict[str, TableMap], from_reference: bool) -> dict[str, str]:
    """One phase's path -> value, with the reference's names changed to the modern ones.

    The leaves of a Group become one path, valued with their bytes; the modern side gets the same."""
    out: dict[str, str] = {}
    grouped: dict[str, tuple[Group, dict[str, str]]] = {}
    for path, value in fields.items():
        found = locate_leaf(path, maps, from_reference)
        if found is None:
            out[path] = value
        elif isinstance(found[1], Group):
            stem, group = found
            key = f"{stem}.{group.key}"
            if key not in grouped:
                grouped[key] = (group, {})
                out[key] = ""
            grouped[key][1][path[len(stem) + 1:]] = value
        else:
            out[f"{found[0]}.{found[1]}"] = value
    for key, (group, values) in grouped.items():
        out[key] = group_value(group.reference if from_reference else group.modern, values)
    return out


def read_reference_schema(ref: str) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"{ref}:{SCHEMA_PATH}"], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise Error(f"cannot read {SCHEMA_PATH} on {ref} (try git fetch origin reference): {r.stderr.strip()}")
    return r.stdout


def load_maps(ref: str) -> dict[str, TableMap]:
    return build_maps(read_reference_schema(ref), (ROOT / SCHEMA_PATH).read_text())


def describe_phase(phase: str) -> str:
    """The function a phase's hash follows, from RunGameSteps (src/ingame/game_dialogs.cpp)."""
    if phase == "tick":
        return "none (the end of the tick, hashed after the whole step)"
    if phase == "view":
        return "none (the player view of the end of the tick, docs/view.md)"
    if phase not in PHASE_FUNCTIONS:
        return "none (the once-per-tick tables, hashed after UpdateMeteors)"
    name, address = PHASE_FUNCTIONS[phase]
    return f"{name} (FUNCTION: {address:#x})"


def print_diff(diffs: list[tuple[str, str, str]]) -> None:
    """The first differing field on its own line, then all of them."""
    if not diffs:
        print("  no field differs in the dumps")
        return
    path, va, vb = diffs[0]
    print(f"  first differing field: {path}: a={va} b={vb}")
    print(f"  all {len(diffs)} differing fields:")
    for path, va, vb in diffs:
        print(f"    {path}: a={va} b={vb}")


def view_file(directory: Path, tick: int) -> Path:
    return directory / VIEWS_DIR / f"{tick}.bin"


def view_difference(a: Path, b: Path) -> str | None:
    """`<path>: a=<value> b=<value>` for the first field in which the two view files differ, None when they are equal.

    A missing file is named, not read as empty."""
    for path in (a, b):
        if not path.is_file():
            raise Error(f"{path} is missing: does the exe write views/<tick>.bin on the dump tick?")
    return viewblock.describe_difference(a, b)


def print_view_diff(diff: str | None) -> None:
    if diff is None:
        print("  the view files are equal")
    else:
        print(f"  first differing field: {diff}")


def print_divergence(tick: int, phase: str) -> None:
    print(f"first divergence: tick {tick}, phase {phase}")
    print(f"  phase function: {describe_phase(phase)}")


SAVE_FILES = ("savegame/harness.sav", "savegame/harness.opt")


def scenario_load(scenario: Path) -> str | None:
    """The scenario named by the file's `load` line, or None when it has none."""
    for line in scenario.read_text().splitlines():
        words = line.split()
        if words and words[0] == "load":
            return words[1] if len(words) > 1 else None
    return None


def play(exe: Path, scenario: Path, game_dir: str | None, dump: int | None, timeout: float | None = None,
         poison: bool = False, blockscan: int = 0, env: dict[str, str] | None = None,
         put: dict[str, Path] | None = None, collect: tuple[str, ...] = (), xserver: bool = False,
         blockscan_verify: bool = False, testdisplay: str | None = None,
         started: Callable[[subprocess.Popen], None] | None = None, testreplay: str | None = None,
         testcommands: Path | None = None, testrecord: bool = False, testpresent: str | None = None,
         testfeed: str | None = None, testmodule: str | None = None) -> Path:
    """Run the exe on the scenario with playtest.py, in `env` (default: this process's); the run's directory.

    `put` maps a path in the run's game copy to a file placed there before the exe starts, and each path of
    `collect` that the game writes in its copy is kept at the same path in the run's directory. An `xserver`
    run gives the game a display: the reference build has no headless host and exits at once without one.
    `testdisplay` (a tick, or `all`) adds that frame (every frame) to the run's displaylist.txt.
    `started` is called with the playtest.py process as soon as it starts, so that a caller can stop it.
    `testreplay` (a path in the run's game copy, placed there with `put`) makes the exe draw that display list instead of playing on.
    `testcommands` (a run's commands.txt) plays the file's commands instead of the scenario's (docs/commands.md, section 2.2).
    `testrecord` runs with -testrecord, which writes presentation.bin and scopes.txt (docs/presentation-recordings.md).
    `testpresent` (a presentation.bin in the run's game copy, placed there with `put`) hosts a presentation module on that recording
    instead of playing on, and `testfeed` (a directory of the game copy, filled with `put`) is the native feeder that stands in for the module;
    `testmodule` (a .wasm in the game copy, placed with `put`) is a presentation module the host loads in its place (one of the two).
    """
    cmd = [sys.executable, str(ROOT / "tools/playtest.py"), "--exe", str(exe), "--testmode", str(scenario)]
    for dest, src in (put or {}).items():
        cmd += ["--put", dest, str(src)]
    for path in collect:
        cmd += ["--collect", path]
    if game_dir:
        cmd += ["--game-dir", game_dir]
    if dump is not None:
        cmd += ["--testdump", str(dump)]
    if testdisplay is not None:
        cmd += ["--testdisplay", testdisplay]
    if testreplay is not None:
        cmd += ["--testreplay", testreplay]
    if testcommands is not None:
        cmd += ["--testcommands", str(testcommands)]
    if testrecord:
        cmd.append("--testrecord")
    if testpresent is not None:
        cmd += ["--testpresent", testpresent]
    if testfeed is not None:
        cmd += ["--testfeed", testfeed]
    if testmodule is not None:
        cmd += ["--testmodule", testmodule]
    if timeout is not None:
        cmd += ["--testmode-timeout", f"{timeout:g}"]
    if poison:
        cmd.append("--poison")
    if blockscan:
        cmd += ["--blockscan-every", str(blockscan)]
        if blockscan_verify:
            cmd.append("--blockscan-verify")
    if xserver:
        cmd.append("--xserver")
    if started is None:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    else:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        started(proc)
        out, err = proc.communicate()
        r = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    sys.stderr.write(r.stderr)
    m = re.search(r"^logs and screenshots: (.+)/$", r.stdout, re.M)
    if r.returncode != 0 or not m:
        raise Error(f"playtest.py failed for {exe} (exit {r.returncode}):\n{r.stdout}")
    runs = [d for d in (ROOT / m[1]).iterdir() if d.is_dir()]
    if len(runs) != 1:
        raise Error(f"expected one run in {m[1]}")
    return runs[0]


def copy_save(run: Path, dest: Path) -> None:
    """Copy each of SAVE_FILES that `run` holds into `dest`, by file name (a file the run lacks is left out)."""
    dest.mkdir(parents=True, exist_ok=True)
    for path in SAVE_FILES:
        if (run / path).is_file():
            shutil.copyfile(run / path, dest / Path(path).name)


def save_put(saved: Path, loader: str, saver: str) -> dict[str, Path]:
    """The `put` map that places the files of `saved` (see copy_save) in a loading run; raises Error if `saver` wrote one short."""
    for path in SAVE_FILES:
        if not (saved / Path(path).name).is_file():
            raise Error(f"{loader}: load {saver}: {saver} wrote no {path}")
    return {path: saved / Path(path).name for path in SAVE_FILES}


def play_loading(exe: Path, scenario: Path, game_dir: str | None, dump: int | None, timeout: float | None = None,
                 poison: bool = False, xserver: bool = False, collect: tuple[str, ...] = (), testdisplay: str | None = None,
                 put: dict[str, Path] | None = None, testreplay: str | None = None) -> Path:
    """`play`, but a scenario with a `load` line first plays the scenario it names, from the same directory, and gets its save."""
    saver = scenario_load(scenario)
    extra: dict = {"collect": collect} if collect else {}
    if testdisplay is not None:
        extra["testdisplay"] = testdisplay
    if testreplay is not None:
        extra["testreplay"] = testreplay
    if saver is None:
        if put:
            extra["put"] = put
        return play(exe, scenario, game_dir, dump, timeout, poison, xserver=xserver, **extra)
    saver_path = scenario.parent / f"{saver}.txt"
    if not saver_path.is_file():
        raise Error(f"{scenario.stem}: load {saver}: there is no scenario {saver_path}")
    (ROOT / "build/scratch").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="save-", dir=ROOT / "build/scratch") as scratch:
        try:
            run = play(exe, saver_path, game_dir, None, timeout, poison, collect=SAVE_FILES, xserver=xserver)
        except Error as e:
            raise Error(f"{scenario.stem}: load {saver}: {saver} failed to run:\n{e}") from None
        try:
            copy_save(run, Path(scratch))
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)
        return play(exe, scenario, game_dir, dump, timeout, poison, put={**(put or {}), **save_put(Path(scratch), scenario.stem, saver)},
                    xserver=xserver, **extra)


def need(run: Path, name: str) -> Path:
    if not (run / name).is_file():
        raise Error(f"{run} has no {name}: does the exe write traces?")
    return run / name


def event_where(line: str) -> str:
    """The tick and phase of an events.txt record, as ` (tick T, phase P)`, or an empty string for a line that has none (the header)."""
    words = line.split(" ", 2)
    if len(words) == 3 and words[0].isdigit():
        return f" (tick {words[0]}, phase {words[1]})"
    return ""


def event_difference(a: str, b: str) -> str | None:
    """Where two sim event logs first differ (a line number, its tick and phase, both records), or None when they are equal."""
    want, have = a.splitlines(), b.splitlines()
    for number, (x, y) in enumerate(zip(want, have), 1):
        if x != y:
            return f"event record at line {number}{event_where(x) or event_where(y)}: a `{x}`, b `{y}`"
    if len(want) != len(have):
        number = min(len(want), len(have)) + 1
        longer, which = (want, "a") if len(want) > len(have) else (have, "b")
        return f"event record at line {number}{event_where(longer[number - 1])}: only {which} has it (`{longer[number - 1]}`)"
    return None


def describe_record(side: str, record: eventdigest.Record | None) -> str:
    return f"  {side}: no such record" if record is None else f"  {side}: line {record.number} `{record.line}`"


def kind_name(value: int) -> str:
    return next(name for name, v in eventdigest.load_classes().values.items() if v == value)


def end_of_tick_event_difference(a: str, b: str) -> str | None:
    """Where two sim event logs first differ under the end-of-tick rule of docs/events-log.md, or None when every tick's `tick` line is equal.

    The first tick whose `tick` line differs is named. When the records as a multiset differ, the first record (in sorted order of the
    records' bytes) that the two logs hold a different number of times is shown; otherwise the first pair of kinds whose projection
    differs, and the first record of that projection that differs."""
    _, records_a = eventdigest.parse_log(a)
    _, records_b = eventdigest.parse_log(b)
    by_tick: list[dict[str, list[eventdigest.Record]]] = []
    for records in (records_a, records_b):
        grouped: dict[str, list[eventdigest.Record]] = {}
        for record in records:
            grouped.setdefault(record.tick, []).append(record)
        by_tick.append(grouped)
    for tick in sorted(set(by_tick[0]) | set(by_tick[1]), key=int):
        one, two = by_tick[0].get(tick), by_tick[1].get(tick)
        if one is None or two is None:
            side, only = ("a", one) if two is None else ("b", two)
            return f"event records at tick {tick}: only {side} has records of the tick ({len(only)}, the first at line {only[0].number})"
        line_a, line_b = eventdigest.tick_line(tick, one), eventdigest.tick_line(tick, two)
        if line_a == line_b:
            continue
        out = [f"event records at tick {tick}: the tick lines differ: a `{line_a}`, b `{line_b}`"]
        first_a = {}
        first_b = {}
        for record in one:
            first_a.setdefault(record.raw, record)
        for record in two:
            first_b.setdefault(record.raw, record)
        counts_a = {raw: sum(1 for r in one if r.raw == raw) for raw in first_a}
        counts_b = {raw: sum(1 for r in two if r.raw == raw) for raw in first_b}
        for raw in sorted(set(first_a) | set(first_b)):
            if counts_a.get(raw, 0) != counts_b.get(raw, 0):
                out.append(f"the records differ as a set: the first record (in sorted order) the logs hold a different number of times is held {counts_a.get(raw, 0)} times by a and {counts_b.get(raw, 0)} times by b")
                out.append(describe_record("a", first_a.get(raw)))
                out.append(describe_record("b", first_b.get(raw)))
                return "\n".join(out)
        hashes_a = {(x, y): h for x, y, h in eventdigest.projection_hashes(one)}
        hashes_b = {(x, y): h for x, y, h in eventdigest.projection_hashes(two)}
        for pair in sorted(set(hashes_a) | set(hashes_b)):
            if hashes_a.get(pair) != hashes_b.get(pair):
                x, y = pair
                proj_a = [r for r in one if r.kind in pair]
                proj_b = [r for r in two if r.kind in pair]
                out.append(f"the order of the kinds `{kind_name(x)}` and `{kind_name(y)}` differs: the first record of their projection that differs")
                for n in range(max(len(proj_a), len(proj_b))):
                    ra = proj_a[n] if n < len(proj_a) else None
                    rb = proj_b[n] if n < len(proj_b) else None
                    if ra is None or rb is None or ra.raw != rb.raw:
                        out.append(f"  is number {n + 1} of {len(proj_a)} and {len(proj_b)}")
                        out.append(describe_record("a", ra))
                        out.append(describe_record("b", rb))
                        break
                return "\n".join(out)
        return "\n".join(out)
    return None


def print_event_difference(a: str, b: str, end_of_tick: bool = False) -> int:
    """Print the first record where two event logs differ (or that they are equal); 1 when they differ.

    With `end_of_tick` the logs are compared tick by tick under the rule of docs/events-log.md."""
    if end_of_tick:
        diff = end_of_tick_event_difference(a, b)
        print(diff or f"event logs equal at the end of every tick ({len(a.splitlines())} and {len(b.splitlines())} lines)")
    else:
        diff = event_difference(a, b)
        print(diff or f"event logs identical ({len(a.splitlines())} lines)")
    return 1 if diff else 0


def compare_events(args: argparse.Namespace) -> int:
    """Play both exes on the scenario and print the first record of their event logs that differs."""
    exes = [Path(e).resolve() for e in args.exe]
    scenarios = [Path(s).resolve() for s in args.scenario]
    scenarios *= 2 if len(scenarios) == 1 else 1
    poison = [False, args.poison_b]
    xserver = [args.reference == "a", args.reference == "b"]
    runs = [play_loading(e, s, args.game_dir, None, None, p, x, collect=("events.txt",))
            for e, s, p, x in zip(exes, scenarios, poison, xserver)]
    logs = [(run / "events.txt").read_text() if (run / "events.txt").is_file() else None for run in runs]
    for side, log in zip("ab", logs):
        if log is None:
            raise Error(f"the run of {side} wrote no events.txt")
    return print_event_difference(logs[0], logs[1], args.end_of_tick)


def print_display_difference(a: str, b: str, end_of_tick: bool = False) -> int:
    """Print the first frame and item where two display lists differ (or that they are equal); 1 when they differ."""
    diff = displaylog.list_difference(a, b, end_of_tick)
    print(diff or f"display lists {'equal up to the order that does not count' if end_of_tick else 'identical'} ({len(a.splitlines())} and {len(b.splitlines())} lines)")
    return 1 if diff else 0


def testdisplay_for(tick: int) -> str:
    """The -testdisplay argument that lists the frames of `tick`: `all` for tick 0, which the harness takes as no tick."""
    return "all" if tick == 0 else str(tick)


def compare_display(args: argparse.Namespace) -> int:
    """Play both exes on the scenario, find the first frame whose display digest differs, play both again with `-testdisplay` at its tick and print the first item that differs."""
    exes = [Path(e).resolve() for e in args.exe]
    scenarios = [Path(s).resolve() for s in args.scenario]
    scenarios *= 2 if len(scenarios) == 1 else 1
    poison = [False, args.poison_b]
    xserver = [args.reference == "a", args.reference == "b"]
    tick = args.display_tick
    differing = False
    if tick is None:
        runs = [play_loading(e, s, args.game_dir, None, None, p, x) for e, s, p, x in zip(exes, scenarios, poison, xserver)]
        digests = [(run / "display.txt").read_text() if (run / "display.txt").is_file() else None for run in runs]
        for side, digest in zip("ab", digests):
            if digest is None:
                raise Error(f"the run of {side} wrote no display.txt")
        diff = displaylog.digest_difference(digests[0], digests[1], args.end_of_tick)
        frame = displaylog.digest_frame(digests[0], digests[1], args.end_of_tick)
        if diff is None:
            print(f"display digests identical ({len(digests[0].splitlines()) - 2} frames)")
            return 0
        print(diff)
        differing = True
        if frame is None:
            return 1
        tick = frame[1]
    runs = [play_loading(e, s, args.game_dir, None, None, p, x, testdisplay=testdisplay_for(tick))
            for e, s, p, x in zip(exes, scenarios, poison, xserver)]
    lists = [(run / "displaylist.txt").read_text() if (run / "displaylist.txt").is_file() else None for run in runs]
    for side, text in zip("ab", lists):
        if text is None:
            raise Error(f"the run of {side} wrote no displaylist.txt")
    print(f"display lists at tick {tick}:")
    return print_display_difference(lists[0], lists[1], args.end_of_tick) or int(differing)


def compare(args: argparse.Namespace) -> int:
    exes = [Path(e).resolve() for e in args.exe]
    scenarios = [Path(s).resolve() for s in args.scenario]
    scenarios *= 2 if len(scenarios) == 1 else 1
    poison = [False, args.poison_b]
    xserver = [args.reference == "a", args.reference == "b"]
    runs = [play_loading(e, s, args.game_dir, None, None, p, x) for e, s, p, x in zip(exes, scenarios, poison, xserver)]
    (ha, ra), (hb, rb) = (parse_trace(need(r, "trace.txt")) for r in runs)
    check_headers(ha, hb, args.ignore_view_seed)
    div = end_of_tick_divergence(ra, rb) if args.end_of_tick else first_divergence(ra, rb)
    if args.end_of_tick:
        ra = end_of_tick_rows(ra)
    if not div:
        print(f"traces identical ({len(ra)} lines)")
        return 0
    tick, phase = div
    print_divergence(tick, phase)
    extra = {"collect": (f"{VIEWS_DIR}/{tick}.bin",)} if phase == "view" else {}
    runs = [play_loading(e, s, args.game_dir, tick, None, p, x, **extra) for e, s, p, x in zip(exes, scenarios, poison, xserver)]
    if phase == "view":
        print_view_diff(view_difference(view_file(runs[0], tick), view_file(runs[1], tick)))
        return 1
    maps = load_maps(args.reference_ref) if args.reference else None
    print_diff(diff_dumps(need(runs[0], "dump.txt"), need(runs[1], "dump.txt"), tick, phase, args.reference, maps))
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exe", nargs="*", help="the two exes, A then B")
    ap.add_argument("--scenario", metavar="FILE", action="append",
                    help="a reference/ scenario file (twice: A's, then B's)")
    ap.add_argument("--ignore-view-seed", action="store_true",
                    help="accept traces whose headers differ only in view_seed")
    ap.add_argument("--game-dir", help="the game's install (default: Steam's)")
    ap.add_argument("--poison-b", action="store_true",
                    help="run B with new game allocations filled with 0xCD (as reference.py --check --poison does)")
    ap.add_argument("--reference", choices=("a", "b"),
                    help="the side whose dump came from the reference build: its leaf names are translated to the modern ones")
    ap.add_argument("--reference-ref", default=DEFAULT_REFERENCE_REF, metavar="REF",
                    help=f"the git ref whose {SCHEMA_PATH} names the reference's leaves (default {DEFAULT_REFERENCE_REF})")
    ap.add_argument("--end-of-tick", action="store_true",
                    help="compare only the `tick` rows: the first tick whose `tick` row differs is the divergence")
    ap.add_argument("--events", action="store_true",
                    help="with two exes: compare their sim event logs (docs/events-log.md) and name the first differing record")
    ap.add_argument("--event-logs", nargs=2, metavar=("A", "B"), help="compare two events.txt files, without running")
    ap.add_argument("--display", action="store_true",
                    help="with two exes: compare their display digests and lists (docs/display-log.md) and name the first differing item")
    ap.add_argument("--display-tick", type=int, metavar="TICK", help="--display: play with -testdisplay TICK at once, without the digest run")
    ap.add_argument("--display-lists", nargs=2, metavar=("A", "B"), help="compare two displaylist.txt files, without running")
    ap.add_argument("--traces", nargs=2, metavar=("A", "B"), help="compare two trace.txt files, without running")
    ap.add_argument("--dumps", nargs=2, metavar=("A", "B"), help="diff two dump.txt files, with --at")
    ap.add_argument("--at", nargs=2, metavar=("TICK", "PHASE"), help="--dumps: the tick and phase to diff")
    args = ap.parse_args()
    modes = [bool(args.traces), bool(args.dumps), bool(args.exe), bool(args.event_logs), bool(args.display_lists)]
    if sum(modes) != 1:
        ap.error("give two exes with --scenario, or --traces A B, or --dumps A B --at TICK PHASE, or --event-logs A B, or --display-lists A B")
    if args.end_of_tick and args.dumps:
        ap.error("--end-of-tick applies to two exes, to --traces, to --event-logs and to --display-lists")
    if args.events and not args.exe:
        ap.error("--events needs two exes and --scenario")
    if args.display and not args.exe:
        ap.error("--display needs two exes and --scenario")
    if args.events and args.display:
        ap.error("--events and --display are two comparisons: give one")
    if args.display_tick is not None and not args.display:
        ap.error("--display-tick needs --display")
    if args.exe and (len(args.exe) != 2 or not args.scenario):
        ap.error("two exes and --scenario are required")
    if args.exe and len(args.scenario) > 2:
        ap.error("--scenario takes at most two files")
    if args.reference and args.traces:
        ap.error("--reference applies to --dumps and to running two exes")
    for s in args.scenario or []:
        if args.exe and not Path(s).is_file():
            ap.error(f"{s} is not a file")
    if args.dumps and (not args.at or not args.at[0].isdigit() or args.at[1] not in DUMP_PHASES):
        ap.error(f"--dumps needs --at TICK PHASE, phase one of {' '.join(DUMP_PHASES)}")
    try:
        if args.traces:
            (ha, ra), (hb, rb) = (parse_trace(Path(t)) for t in args.traces)
            check_headers(ha, hb, args.ignore_view_seed)
            div = end_of_tick_divergence(ra, rb) if args.end_of_tick else first_divergence(ra, rb)
            if args.end_of_tick:
                ra = end_of_tick_rows(ra)
            if not div:
                print(f"traces identical ({len(ra)} lines)")
                return 0
            print_divergence(*div)
            if div[1] == "view":
                dirs = [Path(t).parent for t in args.traces]
                if all(view_file(d, div[0]).is_file() for d in dirs):
                    print_view_diff(view_difference(*(view_file(d, div[0]) for d in dirs)))
            return 1
        if args.event_logs:
            return print_event_difference(*(Path(p).read_text() for p in args.event_logs), args.end_of_tick)
        if args.display_lists:
            return print_display_difference(*(Path(p).read_text() for p in args.display_lists), args.end_of_tick)
        if args.dumps:
            maps = load_maps(args.reference_ref) if args.reference else None
            diffs = diff_dumps(Path(args.dumps[0]), Path(args.dumps[1]), int(args.at[0]), args.at[1],
                               args.reference, maps)
            print(f"tick {args.at[0]}, phase {args.at[1]}")
            print(f"  phase function: {describe_phase(args.at[1])}")
            print_diff(diffs)
            return 1 if diffs else 0
        if args.display:
            return compare_display(args)
        return compare_events(args) if args.events else compare(args)
    except (Error, OSError) as e:
        print(f"tracediff: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
