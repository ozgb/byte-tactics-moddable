"""Build a test-mode exe from any commit of this repository.

    uv run tools/reference.py HEAD
    uv run tools/reference.py a1b2c3d
    uv run tools/reference.py HEAD --traces     # write reference/traces/
    uv run tools/reference.py HEAD --check      # compare against reference/traces/
    uv run tools/reference.py HEAD --check --quick    # a fixed subset, not the gate
    uv run tools/reference.py --check --exe build/x/TotalA.exe

Checks the commit out in build/reference/<ref>, links it with its own tools
(the conformity harness is part of its src/), and leaves TotalA.exe,
SMACKW32.DLL and commit.txt there. It then runs checkall over every annotated
function and reports which ones no longer MATCH, against the allowlist in the
commit's own reference/changed.txt. Exits 1 if the build fails or a function
outside the allowlist does not MATCH.

Every scenario is played with new game allocations zeroed (the game's own -memset=0 switch, through
tools/playtest.py --testmode). `--check --poison` fills them with 0xCD instead (-memset=0xcdcdcdcd); a
table that reads uninitialised bytes may then differ from the stored digests, and the report lists those.

`--traces` then plays every scenario in reference/scenarios/ (`--parallel N` at a
time, default half the CPUs and at most 6, under Wine through tools/playtest.py) and writes reference/traces/<scenario>.txt:
the header of the run's trace.txt and one digest per tick (tools/tracedigest.py).
`--check` plays the same scenarios and compares the digests with the stored ones.
On the first difference it builds the reference from the commit the trace
records, prints tools/tracediff.py's report for that scenario and exits 1. A
missing or extra trace or scenario exits 1. `--exe` checks a given exe instead
of building the ref. `--quick` restricts `--check` to the scenarios named in QUICK.
A run times out after RUN_SECONDS_BASE seconds plus its ticks at 25 a second (`--ticks-per-second N` sets
the rate for a slower machine) and is tried once more. Set WINEARCH=win64 for Wine; `--game-dir` names the game's
install.
"""

import argparse
import csv
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import playtest
import tracediff
import tracedigest

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ("TotalA.exe", "SMACKW32.DLL", "commit.txt")
SCENARIOS = ROOT / "reference/scenarios"
TRACES = ROOT / "reference/traces"
SOUNDS = ROOT / "reference/sounds"
SOUND_FILE = "sound.txt"
UIS = ROOT / "reference/ui"
UI_FILE = "ui.txt"
COMMANDS = ROOT / "reference/commands"
INTERFACE_FILE = "interface.txt"
EVENTS = ROOT / "reference/events"
EVENTS_FILE = "events.txt"
SETUPS = ROOT / "reference/setup"
SETUP_FILE = "setup.txt"
SETUP_LOGS: dict[str, str | None] = {}
SOUND_LOGS: dict[str, str | None] = {}
UI_LOGS: dict[str, str | None] = {}
INTERFACE_LOGS: dict[str, str | None] = {}
EVENT_LOGS: dict[str, str | None] = {}
DISPLAYS = ROOT / "reference/display"
DISPLAY_FILE = "display.txt"
DISPLAY_LISTS = ROOT / "reference/displaylists"
DISPLAY_LIST_FILE = "displaylist.txt"
DISPLAY_LOGS: dict[str, str | None] = {}
DISPLAY_LIST_LOGS: dict[str, str | None] = {}
PRESENTATIONS = ROOT / "reference/presentation"
PRESENTATION_FILE = "presentation.bin"
SCOPES_FILE = "scopes.txt"
PRESENTATION_STAGING = ROOT / "build/scratch/presentation"
PRESENTATION_LOGS: dict[str, bool] = {}
SAVES = ROOT / "reference/saves"
SAVE_FILE = tracediff.SAVE_FILES[0]
SAVE_BYTES: dict[str, bytes | None] = {}
FRAMES = ROOT / "reference/frames"
FRAME_DUMPS: dict[str, dict[int, bytes | None]] = {}
VIEWS = ROOT / "reference/views"
VIEW_DUMPS: dict[str, dict[int, bytes | None]] = {}
MAX_PARALLEL = 6
QUICK = ("eight-full-moon", "eight-greenhaven", "duel-coast-to-coast", "duel-great-divide", "orders-move-attack")
RUN_SECONDS_BASE = 120
DEFAULT_TICKS_PER_SECOND = 25
RUN_TICKS_PER_SECOND = DEFAULT_TICKS_PER_SECOND
RUN_ATTEMPTS = 2
RETRY_DIALOG = "dialog-directx"
REF_ENV = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}


def git(*args: str, cwd: Path = ROOT, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], check=check, text=True,
                          capture_output=capture)


def fail(message: str) -> None:
    sys.exit(f"reference: {message}")


def resolve(ref: str) -> str:
    """The commit a ref names."""
    proc = git("rev-parse", "--verify", "-q", f"{ref}^{{commit}}", check=False, capture=True)
    if proc.returncode:
        fail(f"{ref} names no commit")
    return proc.stdout.strip()


def registered_worktrees() -> set[Path]:
    out = git("worktree", "list", "--porcelain", capture=True).stdout
    return {Path(line[len("worktree "):]).resolve() for line in out.splitlines() if line.startswith("worktree ")}


def prepare_worktree(directory: Path, sha: str) -> None:
    if directory.resolve() in registered_worktrees() and not (directory / ".git").exists():
        removed = git("worktree", "remove", "--force", str(directory), check=False, capture=True)
        if removed.returncode and directory.resolve() in registered_worktrees():
            sys.stderr.write(removed.stderr)
            fail(f"cannot repair the stale worktree registration for {directory}")
    if (directory / ".git").exists():
        git("checkout", "-q", "-f", "--detach", sha, cwd=directory)
        git("clean", "-fdq", cwd=directory)
    else:
        directory.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "-q", "--detach", str(directory), sha)

    link = directory / "toolchain"
    link.unlink(missing_ok=True)
    link.symlink_to(ROOT / "toolchain")
    (directory / "orig").mkdir(exist_ok=True)
    (directory / "build").mkdir(exist_ok=True)
    for name, target in (("orig/TotalA.exe", ROOT / "orig/TotalA.exe"),
                         ("build/ghidra", ROOT / "build/ghidra")):
        if target.exists():
            link = directory / name
            link.unlink(missing_ok=True)
            link.symlink_to(target)


def build(directory: Path, sha: str) -> None:
    proc = subprocess.run(["uv", "run", "tools/link.py", "--carve"], cwd=directory, env=REF_ENV)
    if proc.returncode:
        fail(f"tools/link.py --carve failed ({proc.returncode})")
    for name in ("TotalA.exe", "SMACKW32.DLL"):
        shutil.copyfile(directory / "build/link" / name, directory / name)
    (directory / "commit.txt").write_text(sha + "\n")


def run_checkall(directory: Path, addresses: list[str]) -> dict[int, str]:
    proc = subprocess.run(["uv", "run", "tools/checkall.py", *addresses], cwd=directory, env=REF_ENV,
                          stdout=subprocess.PIPE, text=True)
    results = {int(a, 16): "no result from checkall" for a in addresses}
    for line in proc.stdout.splitlines():
        if line.strip():
            results[int(line.split()[0], 16)] = line
    return results


def is_match(line: str) -> bool:
    return line.endswith("->  MATCH")


def checkall(directory: Path) -> dict[int, str]:
    with open(directory / "data/progress.csv", newline="") as f:
        addresses = [row["address"] for row in csv.DictReader(f)]
    return run_checkall(directory, addresses)


def read_allowlist(directory: Path) -> dict[int, str]:
    path = directory / "reference/changed.txt"
    if not path.is_file():
        fail(f"{path.relative_to(directory)} is missing from {directory.relative_to(ROOT)}")
    allowed = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            address, _, name = line.partition(" ")
            allowed[int(address, 16)] = name.strip()
    return allowed


def label(address: int, name: str) -> str:
    return f"{address:#x} {name}".rstrip()


def clock(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


def scenario_files() -> dict[str, Path]:
    return {p.stem: p for p in sorted(SCENARIOS.glob("*.txt"))}


def default_parallel() -> int:
    """Half the CPUs, at least 1 and at most MAX_PARALLEL."""
    return max(1, min(MAX_PARALLEL, (os.cpu_count() or 2) // 2))


def has_input(scenario: Path) -> bool:
    """Whether a scenario file has an `input` line."""
    return any(line.split()[:1] == ["input"] for line in scenario.read_text().splitlines())


def scenario_ticks(scenario: Path) -> int:
    """The scenario's `ticks` value, or a tracediff.Error if it has none that parses."""
    for line in scenario.read_text().splitlines():
        words = line.split()
        if words and words[0] == "ticks":
            try:
                return int(words[1], 0)
            except (IndexError, ValueError):
                break
    raise tracediff.Error(f"{scenario}: the scenario has no valid ticks line")


def scenario_frames(scenario: Path) -> list[int]:
    """The ticks of the scenario's `frames` line, none if it has no such line."""
    for line in scenario.read_text().splitlines():
        words = line.split()
        if words and words[0] == "frames":
            try:
                return [int(w, 0) for w in words[1:]]
            except ValueError:
                break
    return []


def frame_path(tick: int) -> str:
    return f"frames/{tick}.bin"


def view_path(tick: int) -> str:
    return f"views/{tick}.bin"


def difference(want: tuple[dict[str, str], list[tuple[int, str]]], header: dict[str, str],
               digests: list[tuple[int, str]]) -> str | None:
    """Why a run differs from the stored (header, digests), or None when it equals them."""
    want_header, want_digests = want
    diff = first_difference(want_digests, digests)
    seeds = [k for k in ("game_seed", "crt_seed", "view_seed") if want_header.get(k) != header[k]]
    if seeds:
        diff = diff or "the scenario's seeds differ from the stored trace: " + ", ".join(seeds)
    return diff


def keep_run(run: Path, scenario: str) -> Path:
    """Copy the run's trace.txt (and dump.txt, if any) to build/scratch/check-<scenario>-<time>/."""
    kept = ROOT / "build/scratch" / f"check-{scenario}-{time.strftime('%Y%m%d-%H%M%S')}"
    kept.mkdir(parents=True, exist_ok=True)
    for name in ("trace.txt", "dump.txt"):
        if (run / name).is_file():
            shutil.copy2(run / name, kept / name)
    return kept


def should_retry(message: str) -> bool:
    """Whether a failed run is tried again: an exe crash, a hang (a slow machine) or the DirectX init dialog, not another dialog.

    playtest.py names an error dialog's kind (dialog-directx, dialog-crt, ...) in the failure. The DirectX
    box is only classified so before the first tick; the runtime error (R6025) is a real fault.
    """
    if "dialog-" in message:
        return RETRY_DIALOG in message
    return True


def scenario_frontend(scenario: Path) -> bool:
    """Whether the scenario has a `frontend 1` line, so that the menus set up its match and its setup log is stored."""
    return any(line.split() == ["frontend", "1"] for line in scenario.read_text().splitlines())


def scenario_saves(scenario: Path) -> bool:
    """Whether the scenario has a `save` line, so that its run writes harness.sav."""
    return any(line.split()[:1] == ["save"] for line in scenario.read_text().splitlines())


def run_timeout(ticks: int) -> float:
    """The seconds a run of `ticks` ticks may take before it counts as a hang."""
    return RUN_SECONDS_BASE + ticks / RUN_TICKS_PER_SECOND


def play_scenario(exe: Path, scenario: Path, game_dir: str | None,
                  want: tuple[dict[str, str], list[tuple[int, str]]] | None = None, poison: bool = False,
                  save_to: Path | None = None, load_from: Path | None = None, record: bool = False,
                  ) -> tuple[dict[str, str], list[tuple[int, str]], float, Path | None]:
    """Run the scenario under Wine: the trace header, the digest of each tick, the seconds taken.

    With `want` (the stored header and digests), a run that differs is kept: the last element is the
    directory holding its trace.txt, otherwise None.

    A run whose exe crashes (a nonzero exit) is tried once more, since an exe fault at startup
    was seen in 1 of 300 runs, and so is one that stopped on the DirectX initialisation dialog before
    tick 1 (startup under load), and so is one still going at the timeout (RUN_SECONDS_BASE plus its ticks at
    RUN_TICKS_PER_SECOND, set by --ticks-per-second), which a loaded or slow machine reaches. A run that
    stopped on any other error dialog (R6025 and the like) is a game fault and fails at once.

    With `save_to` (a directory), each of tracediff.SAVE_FILES the run wrote in its game copy is copied there by its
    file name before the run's directory is removed (nothing is copied for a file the run wrote none of). With
    `load_from` (a directory), its files are placed in the run's game copy at those paths before the exe starts.
    """
    ticks = scenario_ticks(scenario)
    timeout = run_timeout(ticks)
    t0 = time.time()
    for attempt in range(RUN_ATTEMPTS):
        try:
            extra: dict = {"collect": (*((PRESENTATION_FILE, SCOPES_FILE) if record else ()), SOUND_FILE, UI_FILE, INTERFACE_FILE, EVENTS_FILE, DISPLAY_FILE, DISPLAY_LIST_FILE, SETUP_FILE, *(frame_path(t) for t in scenario_frames(scenario)),
                                *(view_path(t) for t in scenario_frames(scenario)),
                                *dict.fromkeys((*(tracediff.SAVE_FILES if save_to is not None else ()),
                                                *((SAVE_FILE,) if scenario_saves(scenario) else ()))))}
            if record:
                extra["testrecord"] = True
            if load_from is not None:
                extra["put"] = {path: load_from / Path(path).name for path in tracediff.SAVE_FILES}
            run = tracediff.play(exe, scenario, game_dir, None, timeout, poison, **extra)
            break
        except tracediff.Error as e:
            if attempt == RUN_ATTEMPTS - 1 or not should_retry(str(e)):
                raise
            print(f"{scenario.stem}: run failed, trying again: {last_lines(e)}", flush=True)
    elapsed = time.time() - t0
    kept = None
    try:
        if save_to is not None:
            save_to.mkdir(parents=True, exist_ok=True)
            for path in tracediff.SAVE_FILES:
                if (run / path).is_file():
                    shutil.copyfile(run / path, save_to / Path(path).name)
        recorded = (run / PRESENTATION_FILE, run / SCOPES_FILE)
        PRESENTATION_LOGS[scenario.stem] = record and all(p.is_file() for p in recorded)
        if PRESENTATION_LOGS[scenario.stem]:
            (PRESENTATION_STAGING / scenario.stem).mkdir(parents=True, exist_ok=True)
            for path in recorded:
                shutil.copyfile(path, PRESENTATION_STAGING / scenario.stem / path.name)
        sound_log = run / SOUND_FILE
        SOUND_LOGS[scenario.stem] = sound_log.read_text() if sound_log.is_file() else None
        ui_log = run / UI_FILE
        UI_LOGS[scenario.stem] = ui_log.read_text() if ui_log.is_file() else None
        interface_log = run / INTERFACE_FILE
        INTERFACE_LOGS[scenario.stem] = interface_log.read_text() if interface_log.is_file() else None
        events_log = run / EVENTS_FILE
        EVENT_LOGS[scenario.stem] = events_log.read_text() if events_log.is_file() else None
        setup_log = run / SETUP_FILE
        SETUP_LOGS[scenario.stem] = setup_log.read_text() if setup_log.is_file() else None
        display_log = run / DISPLAY_FILE
        DISPLAY_LOGS[scenario.stem] = display_log.read_text() if display_log.is_file() else None
        display_list = run / DISPLAY_LIST_FILE
        DISPLAY_LIST_LOGS[scenario.stem] = display_list.read_text() if display_list.is_file() else None
        if scenario_saves(scenario):
            saved = run / SAVE_FILE
            SAVE_BYTES[scenario.stem] = saved.read_bytes() if saved.is_file() else None
        FRAME_DUMPS[scenario.stem] = {}
        for tick in scenario_frames(scenario):
            dump = run / frame_path(tick)
            FRAME_DUMPS[scenario.stem][tick] = dump.read_bytes() if dump.is_file() else None
        VIEW_DUMPS[scenario.stem] = {}
        for tick in scenario_frames(scenario):
            dump = run / view_path(tick)
            VIEW_DUMPS[scenario.stem][tick] = dump.read_bytes() if dump.is_file() else None
        header, rows = tracediff.parse_trace(tracediff.need(run, "trace.txt"))
        for key in ("game_seed", "crt_seed", "view_seed"):
            if key not in header:
                raise tracediff.Error(f"{scenario}: the trace has no {key} line")
        digests = tracedigest.digests(rows)
        if want is not None and difference(want, header, digests):
            kept = keep_run(run, scenario.stem)
    finally:
        shutil.rmtree(run.parent, ignore_errors=True)
    return header, digests, elapsed, kept


def last_lines(error: Exception, count: int = 1) -> str:
    """The last `count` non-empty lines of an error's message, each cut to 200 characters."""
    lines = [line[:200] for line in str(error).splitlines() if line.strip()]
    return "\n    ".join(lines[-count:]) or type(error).__name__


def play_all(exe: Path, scenarios: dict[str, Path], game_dir: str | None, parallel: int,
             expected: dict[str, tuple] | None = None, poison: bool = False,
             record: bool = False) -> dict[str, tuple]:
    """Every scenario's play_scenario result, `parallel` at a time and longest first; exits 1 if one fails to run.

    Each run has its own session directory, Wine prefix, game directory, X display and audio sink
    (tools/playtest.py names them by its pid), so runs share nothing but the template prefix,
    which they only hardlink. With `expected`, a scenario that differs keeps its trace (see play_scenario).

    A scenario with a `load` line runs after every scenario that has none, with any `parallel`: the scenario
    it names saves a game (the `save` key), the run's savegame/harness.sav and savegame/harness.opt are copied out of its game copy into
    a temporary directory, and put into the loading run's own game copy. A loader whose saver is not among
    `scenarios`, failed to run, or wrote no save fails without running, with a message naming both.
    """
    playtest.template_prefix()
    results: dict[str, tuple] = {}
    failures: list[str] = []
    errors: dict[str, str] = {}
    loads = {name: tracediff.scenario_load(path) for name, path in scenarios.items()}
    (ROOT / "build/scratch").mkdir(parents=True, exist_ok=True)
    saves = Path(tempfile.mkdtemp(prefix="saves-", dir=ROOT / "build/scratch"))

    def load_problem(name: str) -> str | None:
        saver = loads[name]
        if saver is None:
            return None
        if saver not in scenarios:
            return f"{name}: load {saver}: {saver} is not among the scenarios played"
        if saver in errors:
            return f"{name}: load {saver}: {saver} failed to run"
        for path in tracediff.SAVE_FILES:
            if not (saves / saver / Path(path).name).is_file():
                return f"{name}: load {saver}: {saver} wrote no {path}"
        return None

    def one(name: str) -> None:
        try:
            problem = load_problem(name)
            if problem:
                raise tracediff.Error(problem)
            saver = loads[name]
            results[name] = play_scenario(exe, scenarios[name], game_dir, (expected or {}).get(name), poison,
                                          save_to=saves / name if name in loads.values() else None,
                                          load_from=saves / saver if saver else None, record=record)
        except (tracediff.Error, OSError) as e:
            errors[name] = last_lines(e, 5)
            failures.append(f"{name}: failed to run, playtest.py ended with:\n    {last_lines(e, 5)}")

    def longest_first(name: str) -> int:
        try:
            return -scenario_ticks(scenarios[name])
        except tracediff.Error:
            return 0

    ordered = sorted(scenarios, key=longest_first)
    try:
        with ThreadPoolExecutor(parallel) as pool:
            list(pool.map(one, [n for n in ordered if loads[n] is None]))
            list(pool.map(one, [n for n in ordered if loads[n] is not None]))
    finally:
        shutil.rmtree(saves, ignore_errors=True)
    if failures:
        fail("scenarios failed to run:\n" + "\n".join(failures))
    return results


def write_traces(sha: str, exe: Path, game_dir: str | None, parallel: int) -> None:
    scenarios = scenario_files()
    if not scenarios:
        fail(f"no scenarios in {SCENARIOS.relative_to(ROOT)}")
    t0 = time.time()
    shutil.rmtree(PRESENTATION_STAGING, ignore_errors=True)
    results = play_all(exe, scenarios, game_dir, parallel, record=True)
    rendered = {}
    for name, (header, digests, elapsed, _) in results.items():
        if not digests or any(k not in header for k in ("game_seed", "crt_seed", "view_seed")):
            fail(f"{name}: the run produced no complete trace; the stored traces are untouched")
        header = {**header, "commit": sha, "scenario": str(scenarios[name].relative_to(ROOT))}
        rendered[name] = tracedigest.render(header, digests)
    TRACES.mkdir(parents=True, exist_ok=True)
    for old in TRACES.glob("*.txt"):
        old.unlink()
    for name, (header, digests, elapsed, _) in results.items():
        (TRACES / f"{name}.txt").write_text(rendered[name])
        print(f"wrote {(TRACES / f'{name}.txt').relative_to(ROOT)}: {len(digests)} ticks, {clock(elapsed)}")
    for name in results:
        if SOUND_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {SOUND_FILE}; the stored sound logs are untouched")
    for name in results:
        if UI_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {UI_FILE}; the stored UI logs are untouched")
    for name in results:
        if has_input(scenarios[name]) and INTERFACE_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {INTERFACE_FILE}; the stored interface commands are untouched")
    for name in results:
        if EVENT_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {EVENTS_FILE}; the stored event logs are untouched")
    for name in results:
        if DISPLAY_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {DISPLAY_FILE}; the stored display digests are untouched")
        if scenario_frames(scenarios[name]) and DISPLAY_LIST_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {DISPLAY_LIST_FILE}; the stored display lists are untouched")
    for name in results:
        for tick, dump in FRAME_DUMPS.get(name, {}).items():
            if dump is None:
                fail(f"{name}: the run wrote no {frame_path(tick)}; the stored frames are untouched")
    for name in results:
        for tick, dump in VIEW_DUMPS.get(name, {}).items():
            if dump is None:
                fail(f"{name}: the run wrote no {view_path(tick)}; the stored views are untouched")
    for name in results:
        if not PRESENTATION_LOGS.get(name):
            fail(f"{name}: the run wrote no {PRESENTATION_FILE} or {SCOPES_FILE}; the stored recordings are untouched")
    for name in results:
        if scenario_frontend(scenarios[name]) and SETUP_LOGS.get(name) is None:
            fail(f"{name}: the run wrote no {SETUP_FILE}; the stored setup logs are untouched")
    for name in results:
        if scenario_saves(scenarios[name]) and SAVE_BYTES.get(name) is None:
            fail(f"{name}: the run wrote no {SAVE_FILE}; the stored saves are untouched")
    SOUNDS.mkdir(parents=True, exist_ok=True)
    for old in SOUNDS.glob("*.txt"):
        old.unlink()
    for name in results:
        (SOUNDS / f"{name}.txt").write_text(SOUND_LOGS[name])
    print(f"{len(results)} sound logs written to {SOUNDS.relative_to(ROOT)}")
    UIS.mkdir(parents=True, exist_ok=True)
    for old in UIS.glob("*.txt"):
        old.unlink()
    for name in results:
        (UIS / f"{name}.txt").write_text(UI_LOGS[name])
    print(f"{len(results)} UI logs written to {UIS.relative_to(ROOT)}")
    COMMANDS.mkdir(parents=True, exist_ok=True)
    for old in COMMANDS.glob("*.txt"):
        old.unlink()
    inputs = [name for name in results if has_input(scenarios[name])]
    for name in inputs:
        (COMMANDS / f"{name}.txt").write_text(INTERFACE_LOGS[name])
    print(f"{len(inputs)} interface command logs written to {COMMANDS.relative_to(ROOT)}")
    EVENTS.mkdir(parents=True, exist_ok=True)
    for old in EVENTS.glob("*.txt"):
        old.unlink()
    for name in results:
        (EVENTS / f"{name}.txt").write_text(EVENT_LOGS[name])
    print(f"{len(results)} event logs written to {EVENTS.relative_to(ROOT)}")
    DISPLAYS.mkdir(parents=True, exist_ok=True)
    for old in DISPLAYS.glob("*.txt"):
        old.unlink()
    for name in results:
        (DISPLAYS / f"{name}.txt").write_text(DISPLAY_LOGS[name])
    print(f"{len(results)} display digests written to {DISPLAYS.relative_to(ROOT)}")
    shutil.rmtree(DISPLAY_LISTS, ignore_errors=True)
    lists = 0
    for name in results:
        if scenario_frames(scenarios[name]):
            DISPLAY_LISTS.mkdir(parents=True, exist_ok=True)
            (DISPLAY_LISTS / f"{name}.txt").write_text(DISPLAY_LIST_LOGS[name])
            lists += 1
    print(f"{lists} display lists written to {DISPLAY_LISTS.relative_to(ROOT)}")
    shutil.rmtree(SETUPS, ignore_errors=True)
    setups = [name for name in results if scenario_frontend(scenarios[name])]
    for name in setups:
        SETUPS.mkdir(parents=True, exist_ok=True)
        (SETUPS / f"{name}.txt").write_text(SETUP_LOGS[name])
    print(f"{len(setups)} setup logs written to {SETUPS.relative_to(ROOT)}")
    shutil.rmtree(SAVES, ignore_errors=True)
    saved = 0
    for name in results:
        if SAVE_BYTES.get(name) is not None:
            SAVES.mkdir(parents=True, exist_ok=True)
            (SAVES / f"{name}.sav").write_bytes(SAVE_BYTES[name])
            saved += 1
    print(f"{saved} saves written to {SAVES.relative_to(ROOT)}")
    shutil.rmtree(FRAMES, ignore_errors=True)
    frames = 0
    for name in results:
        for tick, dump in FRAME_DUMPS.get(name, {}).items():
            (FRAMES / name).mkdir(parents=True, exist_ok=True)
            (FRAMES / name / f"{tick}.bin").write_bytes(dump)
            frames += 1
    print(f"{frames} frames written to {FRAMES.relative_to(ROOT)}")
    shutil.rmtree(PRESENTATIONS, ignore_errors=True)
    PRESENTATIONS.mkdir(parents=True, exist_ok=True)
    for name in results:
        shutil.move(str(PRESENTATION_STAGING / name), str(PRESENTATIONS / name))
    print(f"{len(results)} presentation recordings written to {PRESENTATIONS.relative_to(ROOT)}")
    shutil.rmtree(VIEWS, ignore_errors=True)
    views = 0
    for name in results:
        for tick, dump in VIEW_DUMPS.get(name, {}).items():
            (VIEWS / name).mkdir(parents=True, exist_ok=True)
            (VIEWS / name / f"{tick}.bin").write_bytes(dump)
            views += 1
    print(f"{views} views written to {VIEWS.relative_to(ROOT)}")
    print(f"{len(results)} traces, commit {sha}, total {clock(time.time() - t0)}")


def first_difference(stored: list[tuple[int, str]], got: list[tuple[int, str]]) -> str | None:
    """A description of the first tick at which the digests differ, or None."""
    for a, b in zip(stored, got):
        if a != b:
            return f"tick {a[0]}: stored {a[1]}, got {b[1]}"
    if len(stored) != len(got):
        longer, which = (stored, "stored") if len(stored) > len(got) else (got, "got")
        return f"tick {longer[min(len(stored), len(got))][0]}: only the {which} trace has it"
    return None


def check_traces(exe: Path, game_dir: str | None, parallel: int, quick: bool = False, poison: bool = False) -> None:
    scenarios = scenario_files()
    stored = {p.stem: p for p in sorted(TRACES.glob("*.txt"))} if TRACES.is_dir() else {}
    if quick:
        missing = [n for n in QUICK if n not in scenarios or n not in stored]
        if missing:
            fail("the quick subset names scenarios without both a scenario and a trace: " + ", ".join(missing))
        scenarios = {n: scenarios[n] for n in QUICK}
        stored = {n: stored[n] for n in QUICK}
    problems = [f"scenario {n} has no trace in {TRACES.relative_to(ROOT)}" for n in scenarios if n not in stored]
    problems += [f"trace {n} has no scenario in {SCENARIOS.relative_to(ROOT)}" for n in stored if n not in scenarios]
    if not scenarios or problems:
        fail("\n".join(problems) or f"no scenarios in {SCENARIOS.relative_to(ROOT)}")
    expected = {}
    for name, path in stored.items():
        try:
            expected[name] = tracedigest.parse_digest(path)
        except tracediff.Error as e:
            fail(str(e))

    t0 = time.time()
    results = play_all(exe, scenarios, game_dir, parallel, expected, poison)
    wall = time.time() - t0
    bad: list[str] = []
    for name in scenarios:
        header, digests, elapsed, kept = results[name]
        diff = difference(expected[name], header, digests)
        where = f" [kept: {kept.relative_to(ROOT)}]" if kept else ""
        print(f"{'DIFF' if diff else 'ok':4} {name} ({len(digests)} ticks, {clock(elapsed)})" + (f" {diff}{where}" if diff else ""))
        if diff:
            bad.append(name)
    print(f"{len(scenarios) - len(bad)} of {len(scenarios)} scenarios equal, total {clock(wall)}")
    if not bad:
        if quick:
            print("quick subset passed; this is not the gate, a pull request needs the full --check")
        return

    name = bad[0]
    sha = expected[name][0].get("commit", "unknown")
    print(f"\ntracediff for {name}: a = the reference at {sha}, b = {exe}", flush=True)
    if resolve_quiet(sha) is None:
        fail(f"{name}: the trace's commit {sha} is not in this repository")
    ref_dir = build_cached(sha)
    cmd = [sys.executable, str(ROOT / "tools/tracediff.py"), str(ref_dir / "TotalA.exe"), str(exe),
           "--scenario", str(scenarios[name])]
    if poison:
        cmd.append("--poison-b")
    if game_dir:
        cmd += ["--game-dir", game_dir]
    subprocess.run(cmd)
    sys.exit(1)


def resolve_quiet(ref: str) -> str | None:
    proc = git("rev-parse", "--verify", "-q", f"{ref}^{{commit}}", check=False, capture=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def build_cached(sha: str) -> Path:
    """build/reference/<sha>, built if it holds no exe of that commit."""
    directory = ROOT / "build/reference" / sha
    stamp = directory / "commit.txt"
    if not (directory / "TotalA.exe").is_file() or not stamp.is_file() or stamp.read_text().strip() != sha:
        for name in OUTPUTS:
            (directory / name).unlink(missing_ok=True)
        prepare_worktree(directory, sha)
        build(directory, sha)
    return directory


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", nargs="?", help="branch, tag or commit to build")
    ap.add_argument("--traces", action="store_true", help="play every scenario and write reference/traces/")
    ap.add_argument("--check", action="store_true", help="play every scenario and compare with reference/traces/")
    ap.add_argument("--quick", action="store_true",
                    help="--check: play only the fixed quick subset (not the gate)")
    ap.add_argument("--poison", action="store_true",
                    help="--check: play the scenarios with new game allocations filled with 0xCD; list the bytes whose starting value reaches hashed state; a difference is expected for real uninitialised reads")
    ap.add_argument("--exe", metavar="PATH", help="--check: check this exe instead of building the ref")
    ap.add_argument("--game-dir", help="--traces, --check: the game's install (default: Steam's)")
    ap.add_argument("--parallel", type=int, default=default_parallel(), metavar="N",
                    help="--traces, --check: scenarios played at once (default: half the CPUs, at most 6)")
    ap.add_argument("--ticks-per-second", type=float, default=None, metavar="N",
                    help=f"--traces, --check: the slowest game speed that is not a hang, in the run timeout (default {DEFAULT_TICKS_PER_SECOND})")
    args = ap.parse_args()
    if args.parallel < 1:
        ap.error("--parallel takes 1 or more")
    if args.ticks_per_second is not None and args.ticks_per_second <= 0:
        ap.error("--ticks-per-second takes a number above 0")
    if args.ticks_per_second is not None:
        global RUN_TICKS_PER_SECOND
        RUN_TICKS_PER_SECOND = args.ticks_per_second
    ref = args.ref
    if args.traces == args.check and (args.traces or args.exe):
        ap.error("give one of --traces and --check")
    if args.poison and not args.check:
        ap.error("--poison needs --check")
    if args.quick and not args.check:
        ap.error("--quick needs --check; it cannot be used with --traces")
    if args.exe and not args.check:
        ap.error("--exe needs --check")
    if args.exe and not Path(args.exe).is_file():
        ap.error(f"{args.exe} is not a file")
    if not args.exe and not ref:
        ap.error("give a ref to build")
    if args.exe:
        check_traces(Path(args.exe).resolve(), args.game_dir, args.parallel, args.quick, args.poison)
        return

    sha = resolve(ref)
    directory = ROOT / "build/reference" / ref
    for name in OUTPUTS:
        (directory / name).unlink(missing_ok=True)

    prepare_worktree(directory, sha)
    allowed = read_allowlist(directory)
    build(directory, sha)
    results = checkall(directory)

    matching = {a for a, line in results.items() if is_match(line)}
    changed = sorted(a for a in allowed if a in results and a not in matching)
    unchanged = sorted(a for a in allowed if a in matching)
    unlisted = sorted(a for a in results if a not in matching and a not in allowed)

    print(f"reference {ref} @ {sha}: {directory.relative_to(ROOT)}/TotalA.exe")
    print(f"checkall: {len(results)} functions, {len(matching)} MATCH")
    print("  allowlisted, changed:   " + (", ".join(label(a, allowed[a]) for a in changed) or "none"))
    print("  allowlisted, unchanged: " + (", ".join(label(a, allowed[a]) for a in unchanged) or "none"))
    if unlisted:
        print("  not allowlisted, changed:")
        for a in unlisted:
            print(f"    {results[a]}")
        sys.exit(1)
    print("  not allowlisted, changed: none")
    if args.traces:
        write_traces(sha, directory / "TotalA.exe", args.game_dir, args.parallel)
    elif args.check:
        check_traces(directory / "TotalA.exe", args.game_dir, args.parallel, args.quick, args.poison)


if __name__ == "__main__":
    main()
