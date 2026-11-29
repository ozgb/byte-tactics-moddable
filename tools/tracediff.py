"""Find where two builds' game logic first differs, on one reference scenario.

    uv run tools/tracediff.py A/TotalA.exe B/TotalA.exe --scenario reference/scenarios/skirmish2.txt
    uv run tools/tracediff.py --traces a/trace.txt b/trace.txt
    uv run tools/tracediff.py --dumps a/dump.txt b/dump.txt --at 900 units

Runs both exes on the scenario under Wine (tools/playtest.py --testmode), compares
the trace.txt each writes and reports the first tick and phase whose hashes differ.
It then runs both again with `--testdump <tick>` and prints every field of that
phase that differs, with its value in A and in B. Set WINEARCH=win64 for Wine.

    first divergence: tick 900, phase units
      phase function: UpdateAllUnits (FUNCTION: 0x48ad30)
      first differing field: units[12].health: a=0x0064 b=0x0063
      all 1 differing fields:
        units[12].health: a=0x0064 b=0x0063

The row `world` is the tables hashed once per tick (game scalars, map, line of sight, pathfinder),
after the last phase's row. A dump holds them after every phase, so the fields of a `world` divergence
are read from the last phase's lines.

The row `view` (format 10) hashes the player view of the end of the tick (docs/view.md, "The recorded view"). Its
divergence is not a dump block: both builds play again with `--testdump <tick>`, which also writes views/<tick>.bin
beside the trace, and the first field in which the two files differ is named (tools/viewblock.py), with both values.

`--traces` compares existing trace files without running, and reports the first
divergence only (for a `view` row, the first differing field too when a `views/<tick>.bin` lies beside each trace.txt). `--dumps` diffs the phase of two existing dump files.

`--poison-b` runs B with `playtest.py --poison` (new allocations filled with 0xCD), A as usual.

`--ignore-view-seed` accepts traces whose headers differ only in view_seed (any
other header difference is still refused). In run mode, give `--scenario` twice
to run A on the first file and B on the second.

Exit status: 0 if the traces are identical, 1 if they differ, 2 on a usage
error, a failed run or traces that cannot be compared (different seeds or
scenario).
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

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
COMPARED_HEADERS = ("scenario", "game_seed", "crt_seed", "view_seed")


class Error(Exception):
    pass


def parse_trace(path: Path) -> tuple[dict[str, str], list[tuple[int, str, str]]]:
    """The header lines as a dict, and the (tick, phase, hash) lines."""
    header: dict[str, str] = {}
    rows: list[tuple[int, str, str]] = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        words = line.split()
        if n == 1:
            if words != ["bt-trace", str(TRACE_FORMAT)]:
                raise Error(f"{path}: not a bt-trace {TRACE_FORMAT} file")
        elif len(words) == 3 and words[0].isdigit() and words[1] in PHASES:
            rows.append((int(words[0]), words[1], words[2]))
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


def diff_dumps(a: Path, b: Path, tick: int, phase: str) -> list[tuple[str, str, str]]:
    """The (path, a value, b value) of each field of that phase that differs; "-" if absent."""
    phase = DUMP_PHASE.get(phase, phase)
    fa = parse_dump(a).get((tick, phase), {})
    fb = parse_dump(b).get((tick, phase), {})
    if not fa and not fb:
        raise Error(f"no tick {tick} phase {phase} in either dump")
    return [(k, fa.get(k, "-"), fb.get(k, "-")) for k in [*fa, *(k for k in fb if k not in fa)]
            if fa.get(k) != fb.get(k)]


def describe_phase(phase: str) -> str:
    """The function a phase's hash follows, from RunGameSteps (src/ingame/dialogs_493340.cpp)."""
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
         poison: bool = False, put: dict[str, Path] | None = None, collect: tuple[str, ...] = (),
         testrecord: bool = False) -> Path:
    """Run the exe on the scenario with playtest.py; the run's directory.

    `put` maps a path in the run's game copy to a file placed there before the exe starts, and each path of
    `collect` that the game writes in its copy is kept at the same path in the run's directory.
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
    if timeout is not None:
        cmd += ["--testmode-timeout", f"{timeout:g}"]
    if poison:
        cmd.append("--poison")
    if testrecord:
        cmd.append("--testrecord")
    r = subprocess.run(cmd, capture_output=True, text=True)
    sys.stderr.write(r.stderr)
    m = re.search(r"^logs and screenshots: (.+)/$", r.stdout, re.M)
    if r.returncode != 0 or not m:
        raise Error(f"playtest.py failed for {exe} (exit {r.returncode}):\n{r.stdout}")
    runs = [d for d in (ROOT / m[1]).iterdir() if d.is_dir()]
    if len(runs) != 1:
        raise Error(f"expected one run in {m[1]}")
    return runs[0]


def need(run: Path, name: str) -> Path:
    if not (run / name).is_file():
        raise Error(f"{run} has no {name}: does the exe write traces?")
    return run / name


def play_loading(exe: Path, scenario: Path, game_dir: str | None, dump: int | None, timeout: float | None = None,
                 poison: bool = False, **extra) -> Path:
    """`play`, but a scenario with a `load` line first plays the scenario it names, from the same directory, and gets its save."""
    saver = scenario_load(scenario)
    if saver is None:
        return play(exe, scenario, game_dir, dump, timeout, poison, **extra)
    saver_path = scenario.parent / f"{saver}.txt"
    if not saver_path.is_file():
        raise Error(f"{scenario.stem}: load {saver}: there is no scenario {saver_path}")
    (ROOT / "build/scratch").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="save-", dir=ROOT / "build/scratch") as scratch:
        try:
            run = play(exe, saver_path, game_dir, None, timeout, poison, collect=SAVE_FILES)
        except Error as e:
            raise Error(f"{scenario.stem}: load {saver}: {saver} failed to run:\n{e}") from None
        try:
            for path in SAVE_FILES:
                if not (run / path).is_file():
                    raise Error(f"{scenario.stem}: load {saver}: {saver} wrote no {path}")
                shutil.copyfile(run / path, Path(scratch) / Path(path).name)
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)
        return play(exe, scenario, game_dir, dump, timeout, poison, put={path: Path(scratch) / Path(path).name for path in SAVE_FILES},
                    **extra)


def view_file(directory: Path, tick: int) -> Path:
    return directory / VIEWS_DIR / f"{tick}.bin"


def view_difference(a: Path, b: Path) -> str | None:
    """`<path>: a=<value> b=<value>` for the first field in which the two view files differ, None when they are equal."""
    for path in (a, b):
        if not path.is_file():
            raise Error(f"{path} is missing: does the exe write views/<tick>.bin on the dump tick?")
    return viewblock.describe_difference(a, b)


def print_view_diff(diff: str | None) -> None:
    if diff is None:
        print("  the view files are equal")
    else:
        print(f"  first differing field: {diff}")


def compare(args: argparse.Namespace) -> int:
    exes = [Path(e).resolve() for e in args.exe]
    scenarios = [Path(s).resolve() for s in args.scenario]
    scenarios *= 2 if len(scenarios) == 1 else 1
    poison = [False, args.poison_b]
    runs = [play_loading(e, s, args.game_dir, None, None, p) for e, s, p in zip(exes, scenarios, poison)]
    (ha, ra), (hb, rb) = (parse_trace(need(r, "trace.txt")) for r in runs)
    check_headers(ha, hb, args.ignore_view_seed)
    div = first_divergence(ra, rb)
    if not div:
        print(f"traces identical ({len(ra)} lines)")
        return 0
    tick, phase = div
    print_divergence(tick, phase)
    extra = {"collect": (f"{VIEWS_DIR}/{tick}.bin",)} if phase == "view" else {}
    runs = [play_loading(e, s, args.game_dir, tick, None, p, **extra) for e, s, p in zip(exes, scenarios, poison)]
    if phase == "view":
        print_view_diff(view_difference(view_file(runs[0], tick), view_file(runs[1], tick)))
        return 1
    print_diff(diff_dumps(need(runs[0], "dump.txt"), need(runs[1], "dump.txt"), tick, phase))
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
    ap.add_argument("--traces", nargs=2, metavar=("A", "B"), help="compare two trace.txt files, without running")
    ap.add_argument("--dumps", nargs=2, metavar=("A", "B"), help="diff two dump.txt files, with --at")
    ap.add_argument("--at", nargs=2, metavar=("TICK", "PHASE"), help="--dumps: the tick and phase to diff")
    args = ap.parse_args()
    modes = [bool(args.traces), bool(args.dumps), bool(args.exe)]
    if sum(modes) != 1:
        ap.error("give two exes with --scenario, or --traces A B, or --dumps A B --at TICK PHASE")
    if args.exe and (len(args.exe) != 2 or not args.scenario):
        ap.error("two exes and --scenario are required")
    if args.exe and len(args.scenario) > 2:
        ap.error("--scenario takes at most two files")
    for s in args.scenario or []:
        if args.exe and not Path(s).is_file():
            ap.error(f"{s} is not a file")
    if args.dumps and (not args.at or not args.at[0].isdigit() or args.at[1] not in DUMP_PHASES):
        ap.error(f"--dumps needs --at TICK PHASE, phase one of {' '.join(DUMP_PHASES)}")
    try:
        if args.traces:
            (ha, ra), (hb, rb) = (parse_trace(Path(t)) for t in args.traces)
            check_headers(ha, hb, args.ignore_view_seed)
            div = first_divergence(ra, rb)
            if not div:
                print(f"traces identical ({len(ra)} lines)")
                return 0
            print_divergence(*div)
            if div[1] == "view":
                dirs = [Path(t).parent for t in args.traces]
                if all(view_file(d, div[0]).is_file() for d in dirs):
                    print_view_diff(view_difference(*(view_file(d, div[0]) for d in dirs)))
            return 1
        if args.dumps:
            diffs = diff_dumps(Path(args.dumps[0]), Path(args.dumps[1]), int(args.at[0]), args.at[1])
            print(f"tick {args.at[0]}, phase {args.at[1]}")
            print(f"  phase function: {describe_phase(args.at[1])}")
            print_diff(diffs)
            return 1 if diffs else 0
        return compare(args)
    except (Error, OSError) as e:
        print(f"tracediff: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
