"""Judge a clean-room engine core by its behaviour on the stored vectors of reference/core/ (#1041).

    uv run tools/coregate.py CORE --sandbox IMAGE --module MODULE.wasm [--game-dir DIR] [--group G] [--fast] [--out DIR]   # a submitted core
    uv run tools/coregate.py --trusted [--game-dir DIR] [--group G] [--out DIR]                                   # the in-repo engine
    uv run tools/coregate.py record [GROUP ...] [--game-dir DIR]                                                  # remake reference/core/
    uv run tools/coregate.py --check-frozen [--base REF]                                           # refuse a change to a stored vector

A core answers `CORE GROUP CALLS OUT` as docs/core-gate.md states. Each vector of reference/core/<group>.json is one run:
the gate copies reference/core/ to an inputs directory (unpacking each `.xz`, adding data/trace_schema.json and the
module as `module.wasm`, and the files gate's fixtures), writes every vector's CALLS, and only then runs the core there,
once for each vector. It writes nothing into that directory once the core has run, and reads each OUT through
descriptors taken before, following no link: a core shares the directory read-write, and a link it makes must not
lead the host to a file of its own. Each line of OUT is compared with the stored result on the host. The `files` group
is the files gate's vectors (tools/filesgate.py), run the same way. The `runtime` group's vectors are the entries of
tests/runtime/vectors/, one call per record: the core gets the record's inputs, and the gate compares its outputs.
The `raster` group runs as `CORE raster --game DIR CALLS OUT` on the retail game directory of `--game-dir`: the core
draws the stored display lists (unpacked into the inputs directory under raster/) and the gate compares the hashes of
the frames it draws with the stored frames' (reference/core/raster.json, made from reference/frames/ by `record`).
Without `--game-dir` a default run reports the group `not_judged` and one that asks for it with `--group raster` is
`failed`. When a tick's hashes differ, the gate runs `frame-dump` for the first such tick of the vector, compares the
frame with the stored one on the host, and reports where they part (the part, the palette entry or the item and the
pixel), never a value of either frame. The sandbox mounts the game directory read-only for the run alone.

The `play` group runs as `CORE play --game DIR scenarios/NAME.txt --out play/NAME` on each scenario of docs/commands.md,
section 7, marked judged, and judges the files the core writes into the directory (docs/core-gate.md, "The scenario
mode"): the `state` of the trace's `tick` rows, the `tick` lines of the event digest, and, for what the core writes of
them, the display digest, the sound log (as the presentation gate judges a module's), the UI log, the interface commands and the
setup log. It needs `--game-dir` as
`raster` does, and `--scenario NAME` plays only that scenario.

A submitted core runs only inside a machine of the clean-room image with no network (tools/cleanroom/coresandbox.py);
nothing of the stored values enters it. `--trusted` runs the in-repo engine, tools/coreadapter.py, directly, and takes
no CORE: a submitted core is never run on the host. `record` writes the vectors of tools/corecases/ from the in-repo
engine, and refuses a vector that two runs disagree on.

`--check-frozen` (#1089) compares reference/core/ with REF (default: the merge base of HEAD and origin/moddable) and
fails on a vector of <group>.json that changed or was removed, keyed by its name, and on a file of reference/core/<group>/
that changed or was removed. Added vectors, files and groups pass. A group may change only when the pull request adds or
edits its row in data/frozen_interfaces.csv (`header` reference/core/<group>.json, with a decision): a row left from an
earlier change unfreezes nothing.
"""

from __future__ import annotations

import argparse
import bisect
import concurrent.futures
import contextlib
import hashlib
import json
import lzma
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commands as commandsdoc
import displaylog
import eventdigest
import fastset
import filesgate
import interfacelog
import presentationgate
import screensize
import tracediff
import tracedigest
import wineserver
from abidiff import frozen_rows
from filesgate import CouldNotRun, compare, kit_tag, parse_out, same

ROOT = Path(__file__).resolve().parent.parent
VECTORS = ROOT / "reference" / "core"
CASES = ROOT / "tools" / "corecases"
RUNTIME = ROOT / "tests" / "runtime" / "vectors"
ADAPTER = ROOT / "tools" / "coreadapter.py"
SCHEMA = ROOT / "data" / "trace_schema.json"
TRUSTED_MODULE = ROOT / "build" / "modern" / "wind_meteors.wasm"
FORMAT = 1
TIMEOUT = 120
OUT_LIMIT = 256 << 20
MADE = "raster-made"
SETUP_GROUP = "engine_setup"
SETUP_STORED = "stored"
JUDGED = ("hash", "rand", "events", "commands", "loader", "fuel", "host", "console", "engine_setup", "map_setup", "runtime", "raster", MADE)
RASTER_GROUPS = ("raster", MADE)
RECORDED = tuple(g for g in JUDGED if g not in ("runtime", *RASTER_GROUPS))
MADE_DIR = ROOT / "reference" / "rastermade"
MADE_FRAMES = MADE_DIR / "frames"
MADE_LISTS = VECTORS / MADE
MADE_FIXTURE = "rastermade"
REPLAY_SCENARIO = ROOT / "reference" / "scenarios" / "display-tab-menu.txt"
SCENARIOS = ROOT / "reference" / "scenarios"
PLAYMADE = ROOT / "reference" / "playmade"
LISTS = ROOT / "reference" / "displaylists"
FRAMES = ROOT / "reference" / "frames"
LIST_DIR = "raster"
FRAME_MAGIC = b"BTFR"
HEADER_SIZE = 16
PALETTE_SIZE = 1024
SCREEN = (640, 480)
HEX = re.compile(r"[0-9a-f]*")
FIXED = {"i32": "<i", "u32": "<I", "f64": "<Q"}
BYTES = re.compile(r"bytes([1-9][0-9]*)")
GROUPS = (*JUDGED, "files", "play")
PLAY_KINDS = ("trace", "events", "display", "sound", "ui", "commands", "setup")
PLAY_FILE = {"trace": "trace.txt", "events": "events.txt", "display": "display.txt", "sound": "sound.txt",
             "ui": "ui.txt", "commands": "commands.txt", "setup": "setup.txt"}
PLAY_STORED = {"trace": "traces", "events": "events", "display": "display", "sound": "sounds", "ui": "ui",
               "commands": "commands", "setup": "setup"}
PLAY_REQUIRED = ("trace", "events")
PLAY_TIMEOUT = 900
PLAY_MAX_TIMEOUTS = 3
PLAY_LIMIT = 64 << 20
PLAY_LINES = 4_000_000
EVENT_DIGEST = eventdigest.DIGEST_HEADER
PLAY_SHOWN = 256
STDERR_KEPT = 1024
TIMINGS: dict[str, dict[str, float]] = {"phases": {}, "vectors": {}}
TICK = re.compile(r"[0-9]{1,18}")
REFERENCE = ROOT / "reference"
COMMANDS_DOC = ROOT / "docs" / "commands.md"
HEX16 = re.compile(r"[0-9a-f]{16}")
BASE_BRANCH = "origin/moddable"
FROZEN = "data/frozen_interfaces.csv"


def made_frame(name: str) -> bytes | None:
    """The stored frame of a made list (reference/rastermade/frames/<name>.bin.xz), or None."""
    path = MADE_FRAMES / (name + ".bin.xz")
    return lzma.decompress(path.read_bytes()) if path.is_file() else None


def calls_text(calls: list[list[str]]) -> str:
    return "".join("\t".join(c) + "\n" for c in calls)


GAME_DATA_STORED = ".tdf.txt"


def served_path(dest: Path) -> Path:
    """Where the inputs directory holds a stored vector file: a TDF fixture is stored as NAME.tdf.txt, since the repository
    refuses game data extensions (ci.yml, "No game data or Microsoft software"), and the core reads it as NAME.tdf
    (docs/core-gate.md, "The files directory")."""
    if dest.name.lower().endswith(GAME_DATA_STORED):
        return dest.with_name(dest.name[:-len(".txt")])
    return dest


def make_inputs(where: Path, module: Path, raster: bool = False) -> None:
    """The inputs directory: reference/core/ with each .xz unpacked, the trace schema and the module, and with `raster`
    the stored display lists unpacked as raster/<scenario>.txt (the frames and their hashes stay on the host). The stored
    scenarios are copied to engine_setup/stored/ for that group's parse calls."""
    for src in VECTORS.rglob("*"):
        if src.is_dir() or src.parent == VECTORS:
            continue
        dest = served_path(where / src.relative_to(VECTORS))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ".xz":
            dest.with_suffix("").write_bytes(lzma.decompress(src.read_bytes()))
        else:
            shutil.copyfile(src, dest)
    stored = where / SETUP_GROUP / SETUP_STORED
    stored.mkdir(parents=True, exist_ok=True)
    for src in sorted(SCENARIOS.glob("*.txt")):
        shutil.copyfile(src, stored / src.name)
    shutil.copyfile(SCHEMA, where / "trace_schema.json")
    shutil.copyfile(module, where / "module.wasm")
    if raster:
        (where / LIST_DIR).mkdir(exist_ok=True)
        for src in sorted(LISTS.glob("*.txt.xz")):
            (where / LIST_DIR / src.name[:-len(".xz")]).write_bytes(lzma.decompress(src.read_bytes()))


def write_calls(inputs: Path, jobs: list[tuple[str, list[str], list[list[str]]]]) -> None:
    """Every vector's calls file, written before the core first runs: the gate writes nothing into the share after."""
    for n, (_, _, calls) in enumerate(jobs):
        (inputs / "runs" / ("%d.calls" % n)).write_text(calls_text(calls), newline="")


def read_out(inputs_fd: int, name: str) -> str:
    """OUT through descriptors taken before the core ran, following no link the core made: a regular file, capped."""
    runs = os.open("runs", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=inputs_fd)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=runs)
    finally:
        os.close(runs)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular()
        if st.st_size > OUT_LIMIT:
            raise ValueError("OUT is larger than %d bytes" % OUT_LIMIT)
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(OUT_LIMIT + 1)
        if len(data) > OUT_LIMIT:
            raise ValueError("OUT is larger than %d bytes" % OUT_LIMIT)
        return data.decode("latin-1")
    finally:
        os.close(fd)


class NotRegular(Exception):
    pass


def run_core(argv: list[str], cwd: Path, timeout: float, env=None) -> tuple[int, str]:
    """Run the core with no input: (its exit status, the first STDERR_KEPT bytes of its standard error). The standard
    error goes to a file read after the core exits, so a child that keeps it open (wineserver) holds up nothing."""
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, env=env)
        try:
            status = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        err.seek(0)
        kept = err.read(STDERR_KEPT)
    return status, " ".join(kept.decode("utf-8", "replace").split())


def exit_reason(status: int, said: str) -> str:
    """The reason of a run that exited with a status other than 0, with the start of what the core wrote to its standard error."""
    return "exit status %d" % status + (": %s" % cut(said) if said else "")


def run_one(argv: list[str], inputs: Path, inputs_fd: int, n: int, env=None) -> dict:
    """Run one vector in the inputs directory: {"lines": [...]} or {"failed": reason}."""
    runs = inputs / "runs"
    try:
        status, said = run_core(argv + [str(runs / ("%d.calls" % n)), str(runs / ("%d.out" % n))], inputs, TIMEOUT, env)
    except subprocess.TimeoutExpired:
        return {"failed": "timed out after %d s" % TIMEOUT}
    except OSError as e:
        return {"failed": "could not start the core: %s" % e}
    if status != 0:
        return {"failed": exit_reason(status, said)}
    try:
        text = read_out(inputs_fd, "%d.out" % n)
    except FileNotFoundError:
        return {"failed": "no output file"}
    except (NotRegular, OSError):
        return {"failed": "OUT is not a regular file"}
    except ValueError as e:
        return {"failed": str(e)}
    try:
        return {"lines": parse_out(text)}
    except ValueError as e:
        return {"failed": "malformed output: %s" % e}


def run_all(core, inputs: Path, jobs: list[tuple[str, list[str], list[list[str]]]], env=None, workers: int = 8,
            hold: frozenset[int] = frozenset(), choose=None) -> list[dict | None]:
    """Run each (key, arguments before CALLS and OUT, calls) job; every host input is written before the first run.

    The jobs of `hold` are written with the others and not run at first. `choose(runs)` then names which of them to run,
    from the runs so far (the gate writes nothing into the inputs directory after the core first runs). A job not run
    is None.
    """
    write_calls(inputs, jobs)
    inputs_fd = os.open(inputs, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        argv = core(inputs)
        with concurrent.futures.ThreadPoolExecutor(workers) as pool:
            def run(numbers: list[int]) -> list[dict]:
                def timed(n: int) -> dict:
                    began = time.time()
                    try:
                        return run_one(argv + jobs[n][1], inputs, inputs_fd, n, env)
                    finally:
                        TIMINGS["vectors"][jobs[n][0]] = round(time.time() - began, 2)

                return list(pool.map(timed, numbers))

            first = [n for n in range(len(jobs)) if n not in hold]
            runs: list[dict | None] = [None] * len(jobs)
            for n, r in zip(first, run(first)):
                runs[n] = r
            later = sorted(set(choose(runs)) & hold) if choose else []
            for n, r in zip(later, run(later)):
                runs[n] = r
            return runs
    finally:
        os.close(inputs_fd)


def play_plan(only: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    """(the scenarios every core plays, those that need the presentation) from docs/commands.md, section 7.

    The first are the ones marked `judged`. The second are the ones left out for their `input` lines alone: a scenario
    with an `input` line and no `save` or `load` line. `only` names the scenarios to play instead (both lists are cut to it)."""
    problems: list[str] = []
    verdicts = commandsdoc.verdicts(COMMANDS_DOC.read_text().splitlines(), "docs/commands.md", problems,
                                    commandsdoc.VERDICT_HEADING)
    if problems:
        raise CouldNotRun("coregate: docs/commands.md: " + "; ".join(problems))
    judged, presentation = [], []
    for name, (verdict, _) in sorted(verdicts.items()):
        path = SCENARIOS / (name + ".txt")
        if not path.is_file():
            raise CouldNotRun("coregate: docs/commands.md lists the scenario %s, which reference/scenarios/ lacks" % name)
        if verdict == "judged":
            judged.append(name)
        else:
            keys = {key for _, key, _ in commandsdoc.scenario_lines(path)}
            if "input" in keys and not keys & {"save", "load"}:
                presentation.append(name)
    judged += made_scenarios()
    unknown = [n for n in only if n not in judged and n not in presentation]
    if unknown:
        raise CouldNotRun("coregate: no scenario of the play group is named %s" % ", ".join(unknown))
    if only:
        return [n for n in judged if n in only], [n for n in presentation if n in only]
    return judged, presentation


def made_scenarios() -> list[str]:
    """The names of the made scenarios of the play group (reference/playmade/scenarios/), which the stored set lacks."""
    return sorted(p.stem for p in (PLAYMADE / "scenarios").glob("*.txt"))


def scenario_path(name: str) -> Path:
    """The file of a scenario of the play group, stored or made."""
    made = PLAYMADE / "scenarios" / (name + ".txt")
    return made if made.is_file() else SCENARIOS / (name + ".txt")


def is_made(name: str) -> bool:
    return (PLAYMADE / "scenarios" / (name + ".txt")).is_file()


def stored_play(name: str, kind: str) -> str | None:
    """The stored file of a scenario for a kind of the play group (None when the scenario has none stored)."""
    path = (PLAYMADE if is_made(name) else REFERENCE) / PLAY_STORED[kind] / (name + ".txt")
    if path.is_file():
        return path.read_text(encoding="latin-1")
    if kind in ("commands", "setup"):
        return None
    raise CouldNotRun("coregate: no stored %s for the scenario %s: %s is missing" % (kind, name, path))


def stored_scopes(name: str) -> str:
    """The stored scopes.txt of a scenario's presentation recording, which says which frame counts each stored sound request."""
    try:
        return presentationgate.stored_scopes(name)
    except presentationgate.Error as e:
        raise CouldNotRun("coregate: %s (the recordings are release assets: uv run tools/recordings.py fetch)" % e)


def prepare_play(inputs: Path, names: list[str]) -> dict[str, int]:
    """scenarios/<name>.txt and an empty play/<name>/ for each scenario, and a descriptor of each directory, taken before
    the core first runs (the caller closes them)."""
    (inputs / "scenarios").mkdir()
    (inputs / "play").mkdir()
    fds: dict[str, int] = {}
    try:
        for name in names:
            shutil.copyfile(scenario_path(name), inputs / "scenarios" / (name + ".txt"))
            (inputs / "play" / name).mkdir()
            fds[name] = os.open(inputs / "play" / name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except BaseException:
        for fd in fds.values():
            os.close(fd)
        raise
    return fds


def play_ticks(name: str) -> int:
    """The `ticks` of scenario NAME (0 when it has none): the play group starts the longest scenarios first, and the fast set cuts by it."""
    return fastset.scenario_ticks(scenario_path(name))


def run_play(argv: list[str], inputs: Path, name: str, game: str, env=None) -> str | None:
    """Run the core on one scenario: None when it exited with status 0, else why the run failed."""
    try:
        status, said = run_core(argv + ["play", "--game", game, "scenarios/%s.txt" % name, "--out", "play/%s" % name],
                                inputs, PLAY_TIMEOUT, env)
    except subprocess.TimeoutExpired:
        return "timed out after %d s" % PLAY_TIMEOUT
    except OSError as e:
        return "could not start the core: %s" % e
    return None if status == 0 else exit_reason(status, said)


def cut(text: str) -> str:
    """Text the core wrote, cut to what a result may carry."""
    return text if len(text) <= PLAY_SHOWN else text[:PLAY_SHOWN] + "..."


def wrote_scenario_file(dir_fd: int) -> bool:
    """Whether the directory holds a trace.txt or an events.txt, of any kind (nothing of it is read)."""
    for kind in PLAY_REQUIRED:
        try:
            os.stat(PLAY_FILE[kind], dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError:
            pass
        return True
    return False


def read_play_file(dir_fd: int, name: str, limit: int = PLAY_LIMIT) -> str | None:
    """A file of a scenario's output directory through its descriptor, following no link: None when absent.

    A file of more than `limit` bytes is a ValueError."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise NotRegular()
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular()
        if st.st_size > limit:
            raise ValueError("%s is larger than %d bytes" % (name, limit))
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError("%s is larger than %d bytes" % (name, limit))
        return data.decode("latin-1")
    finally:
        os.close(fd)


def tick_states(text: str) -> list[tuple[int, str]]:
    """The (tick, hash) of each `tick` row of a trace.txt; a ValueError for a file that is not a trace."""
    lines = text.split("\n")
    if not lines[0].startswith("bt-trace "):
        raise ValueError("the first line is not `bt-trace <version>`")
    rows: list[tuple[int, str]] = []
    started = False
    for number, line in enumerate(lines[1:], 2):
        words = line.split(" ")
        if len(words) == 3 and TICK.fullmatch(words[0]) and HEX16.fullmatch(words[2]):
            started = True
            if words[1] == "tick":
                rows.append((int(words[0]), words[2]))
        elif started and line:
            raise ValueError("line %d is not a trace row" % number)
    return rows


def trace_difference(text: str, name: str) -> dict:
    """The `state` column of the stored digest against the `tick` rows of the core's trace."""
    path = (PLAYMADE if is_made(name) else REFERENCE) / PLAY_STORED["trace"] / (name + ".txt")
    try:
        want = [(tick, state) for tick, _, state, _ in tracedigest.parse_digest(path)[1]]
        got = tick_states(text)
    except (tracedigest.Error, ValueError) as e:
        return {"status": "failed", "reason": cut("malformed trace.txt: %s" % e)}
    for i, (tick, state) in enumerate(want):
        if i >= len(got):
            return {"status": "differs", "tick": tick, "field": "state", "value": "missing"}
        if got[i][0] != tick:
            return {"status": "differs", "tick": tick, "field": "tick", "value": str(got[i][0])}
        if got[i][1] != state:
            return {"status": "differs", "tick": tick, "field": "state", "value": got[i][1]}
    if len(got) > len(want):
        return {"status": "differs", "tick": got[len(want)][0], "field": "state", "value": got[len(want)][1]}
    return {"status": "equal"}


def line_items(text: str, keep=None) -> list[tuple[int, str, object]]:
    """(line number, line, what is compared) for each line of a text that `keep(number, line)` accepts (all by default)."""
    return [(n, line, line) for n, line in enumerate(text.split("\n"), 1) if keep is None or keep(n, line)]


def play_difference(want, got, names: tuple[str, ...] = (), tick_at: int | None = 0, header: int = 0,
                    ignore: tuple[int, ...] = ()) -> dict:
    """equal, or differs at the first line whose compared part differs: its `line` number in the file, its `tick`, the
    `field` (a word of the line by `names`, or `line`) and the `value` the core wrote there (`missing` for a line it lacks)."""
    def tick_of(number: int, line: str) -> dict:
        words = line.split(" ", tick_at + 1) if tick_at is not None else []
        return {"tick": int(words[tick_at])} if number > header and len(words) > tick_at and TICK.fullmatch(words[tick_at]) else {}

    for (number, a, ka), (_, b, kb) in zip(want, got):
        if ka != kb:
            field, value = "line", cut(b)
            if number <= header:
                field = "header"
            elif names and len(a.split(" ")) == len(b.split(" ")):
                for i, (x, y) in enumerate(zip(a.split(" "), b.split(" "))):
                    if x != y and i not in ignore:
                        field, value = (names[i] if i < len(names) else "word %d" % (i + 1)), cut(y)
                        break
            return {"status": "differs", "line": number, "field": field, "value": value, **tick_of(number, a)}
    if len(want) != len(got):
        if len(want) > len(got):
            number, line, _ = want[len(got)]
            return {"status": "differs", "line": number, "field": "line", "value": "missing", **tick_of(number, line)}
        number, line, _ = got[len(want)]
        return {"status": "differs", "line": number, "field": "line", "value": cut(line), **tick_of(number, line)}
    return {"status": "equal"}


def sound_compare(name: str, text: str, stored: str, native: bool) -> dict:
    """The verdict on a core's sound.txt: as the presentation gate judges a module's (docs/core-gate.md, "The scenario mode")."""
    scenario = (SCENARIOS / (name + ".txt")).read_text(encoding="latin-1")
    want, have, left_out = presentationgate.core_sound_texts(stored, text, stored_scopes(name), scenario, native)
    found = play_difference(line_items(want), line_items(have))
    return {**found, "left_out": left_out} if left_out else found


KINDS_LINE = re.compile(r"([0-9]{1,18}) %s ([0-9]{1,5}) ([0-9]{1,5}) ([0-9a-f]{16})" % eventdigest.KINDS_PHASE)


def module_projections(text: str, tick: int) -> dict[tuple[int, int], str] | None:
    """The `kinds` lines of a core's events.txt for one tick, as {(A, B): hash}; None when the file has no `kinds` line at all.

    The lines are optional (docs/events-log.md, "The lines of the kinds"): the verdict never reads them."""
    found: dict[tuple[int, int], str] = {}
    seen = False
    for line in text.split("\n"):
        if line.split(" ", 2)[1:2] != [eventdigest.KINDS_PHASE]:
            continue
        seen = True
        match = KINDS_LINE.fullmatch(line)
        if match and int(match[1]) == tick:
            found[(int(match[2]), int(match[3]))] = match[4]
    return found if seen else None


def play_compare(kind: str, name: str, text: str, native: bool = False) -> dict:
    """The verdict of one file of the core's output for a scenario, against the stored one.

    `native` says the core is the in-repo engine, which plays the scenario's script itself (the sound log)."""
    stored = stored_play(name, kind)
    if kind == "trace":
        return trace_difference(text, name)
    if kind == "events":
        if not text.startswith(EVENT_DIGEST + "\n"):
            return {"status": "failed", "reason": "malformed events.txt: the first line is not `%s`" % EVENT_DIGEST}

        def tick_line(n: int, line: str) -> bool:
            return n <= 2 or line.split(" ", 2)[1:2] == [eventdigest.TICK_PHASE]

        found = play_difference(line_items(stored, tick_line), line_items(text, tick_line),
                                ("tick", "phase", "count", "ordered", "set"), 0, 2)
        if found["status"] == "differs" and "tick" in found:
            kinds = module_projections(text, found["tick"])
            if kinds is not None:
                found["kinds"] = [[a, b, h] for (a, b), h in sorted(kinds.items())]
        return found
    if kind == "display":
        return play_difference(displaylog.kept_lines(stored, True), displaylog.kept_lines(text, True),
                               ("frame", "tick", "count", "ordered", "set"), 1, 2, (3,))
    if kind == "commands":
        try:
            decoded = interfacelog.decode(text, json.loads(SCHEMA.read_text()))
        except ValueError as e:
            return {"status": "failed", "reason": cut("malformed commands.txt: %s" % e)}
        wanted = stored if stored is not None else interfacelog.INTERFACE_HEADER + "\n"
        import reference
        left_out = reference.COMMANDS_LEFT_OUT.get(name)
        count = 0
        if left_out is not None:
            decoded, count = interfacelog.leave_out(decoded, left_out[0])
        found = play_difference(line_items(wanted), line_items(decoded))
        return {**found, "left_out": "%d %s command(s) left out" % (count, left_out[0])} if count else found
    if stored is None:
        return {"status": "not_judged"}
    if kind == "sound":
        return sound_compare(name, text, stored, native)
    return play_difference(line_items(stored), line_items(text))


def play_verdicts(name: str, dir_fd: int, native: bool = False) -> tuple[dict[str, dict], bool]:
    """(the verdict of each kind of file the core wrote for a scenario, whether it wrote a trace.txt or an events.txt).

    A kind of a file the core did not write is `not_judged`, except the two it must write."""
    out: dict[str, dict] = {}
    wrote = False
    for kind in (PLAY_REQUIRED if is_made(name) else PLAY_KINDS):
        try:
            text = read_play_file(dir_fd, PLAY_FILE[kind], PLAY_LIMIT)
        except NotRegular:
            out[kind] = {"status": "failed", "reason": "%s is not a regular file" % PLAY_FILE[kind]}
            continue
        except ValueError as e:
            out[kind] = {"status": "failed", "reason": cut(str(e))}
            continue
        if text is None:
            out[kind] = ({"status": "failed", "reason": "no %s" % PLAY_FILE[kind]} if kind in PLAY_REQUIRED
                         else {"status": "not_judged"})
        elif text.count("\n") > PLAY_LINES:
            wrote = wrote or kind in PLAY_REQUIRED
            out[kind] = {"status": "failed", "reason": "%s has more than %d lines" % (PLAY_FILE[kind], PLAY_LINES)}
        else:
            wrote = wrote or kind in PLAY_REQUIRED
            try:
                out[kind] = play_compare(kind, name, text, native)
            except Exception as e:
                out[kind] = {"status": "failed", "reason": cut("could not judge %s: %s" % (PLAY_FILE[kind], e))}
    return out, wrote


def play_group(argv: list[str], inputs: Path, fds: dict[str, int], judged: list[str], presentation: list[str], only: bool,
               game: str, env, workers: int, required: bool = True, native: bool = False) -> tuple[dict[str, dict], dict]:
    """Run the core on the scenarios and judge what it wrote: (the vectors, the group's status).

    A core that has no scenario mode answers every run with nothing, or with an error: when `required` is false (the
    group was not asked for by name) and no run, whatever its exit status, left a trace.txt or an events.txt, the group
    is `not_judged` and has no vectors. After PLAY_MAX_TIMEOUTS runs time out the rest are not run and are `failed`; the
    directory of a run that failed is never read, it is only looked at for those two names.

    Every scenario is started longest first, the ones that need the presentation with the others. The verdicts of the
    scenarios of `judged` are read first. Those of the ones that need the presentation are read after them, when the core
    wrote a display digest for one of the first (it plays with the presentation module) or when `only` names them, and are
    left unread (and unreported) otherwise. The timeouts of the ones that need the presentation count towards
    PLAY_MAX_TIMEOUTS only when `only` names them: a core that has no presentation does not lose the verdicts of the judged
    scenarios to them."""
    vectors: dict[str, dict] = {}
    by_kind: dict[str, list[str]] = {kind: [] for kind in PLAY_KINDS}
    played: list[str] = []
    wrote_any = False
    timeouts: list[str] = []
    lock = threading.Lock()
    counted = set(judged) | (set(presentation) if only else set())

    def run(name: str) -> str | None:
        with lock:
            if len(timeouts) >= PLAY_MAX_TIMEOUTS:
                return "not run: %d runs timed out" % len(timeouts)
        began = time.time()
        failure = run_play(argv, inputs, name, game, env)
        TIMINGS["vectors"]["play/" + name] = round(time.time() - began, 2)
        if failure is not None and failure.startswith("timed out") and name in counted:
            with lock:
                timeouts.append(name)
        return failure

    def play_all(names: list[str], failures: dict[str, str | None]) -> bool:
        nonlocal wrote_any
        shown = False
        for name in names:
            failure = failures[name]
            played.append(name)
            if failure is not None:
                wrote_any = wrote_any or wrote_scenario_file(fds[name])
                vectors["play/" + name] = {"status": "failed", "reason": failure}
                for kind in PLAY_REQUIRED:
                    by_kind[kind].append("failed")
                continue
            verdicts, wrote = play_verdicts(name, fds[name], native)
            wrote_any = wrote_any or wrote
            for kind, v in verdicts.items():
                if v["status"] == "not_judged":
                    continue
                vectors["play/%s/%s" % (name, kind)] = v
                by_kind[kind].append(v["status"])
                shown = shown or kind == "display"
        return shown

    longest_first = sorted([*judged, *presentation], key=lambda n: -play_ticks(n))
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        failures = dict(zip(longest_first, pool.map(run, longest_first)))
    shown = play_all(judged, failures)
    if presentation and (shown or only):
        if len(timeouts) >= PLAY_MAX_TIMEOUTS:
            failures.update({n: "not run: %d runs timed out" % len(timeouts) for n in presentation if failures[n] is None})
        play_all(presentation, failures)
    if not required and not wrote_any:
        return {}, {"status": "not_judged", "vectors": 0, "reason": "the core wrote no trace.txt or events.txt for any scenario"}
    kinds = {kind: {"status": status_of(states), "vectors": len(states)} if states else {"status": "not_judged"}
             for kind, states in by_kind.items()}
    states = [s for states in by_kind.values() for s in states]
    return vectors, {"status": status_of(states) if states else "not_judged", "vectors": len(played), "kinds": kinds}


def runtime_layouts() -> dict[str, tuple[list[str], list[str]]]:
    """Each entry of tests/runtime/vectors/layouts.txt: its input types and its output types."""
    layouts = {}
    for line in (RUNTIME / "layouts.txt").read_text().splitlines():
        if line.strip():
            entry, ins, outs = line.split()
            layouts[entry] = (ins.split(","), outs.split(","))
    return layouts


def read_field(data: bytes, pos: int, kind: str):
    """One field of a runtime record at pos: (value, next pos); integers stay integers, str and bytes<N> are hex."""
    if kind in FIXED:
        return struct.unpack_from(FIXED[kind], data, pos)[0], pos + struct.calcsize(FIXED[kind])
    if kind == "str":
        n = struct.unpack_from("<I", data, pos)[0]
        start, pos = pos + 4, pos + 4 + n
    else:
        m = BYTES.fullmatch(kind)
        if m is None:
            raise ValueError("unknown field type %s" % kind)
        start, pos = pos, pos + int(m.group(1))
    if pos > len(data):
        raise ValueError("a record runs past the end of the file")
    return data[start:pos].hex(), pos


def runtime_vectors() -> dict:
    """The runtime group: one vector per entry, one call per record, its inputs as the call and its outputs as the result."""
    vectors = []
    for entry, (ins, outs) in runtime_layouts().items():
        data = (RUNTIME / (entry + ".bin")).read_bytes()
        calls, results, pos = [], [], 0
        try:
            while pos < len(data):
                inputs, outputs = [], []
                for kind in ins:
                    value, pos = read_field(data, pos, kind)
                    inputs.append(value)
                for kind in outs:
                    value, pos = read_field(data, pos, kind)
                    outputs.append(value)
                calls.append([entry, json.dumps(inputs)])
                results.append([entry, outputs])
        except (struct.error, ValueError) as e:
            raise ValueError("%s.bin: %s" % (entry, e))
        vectors.append({"name": entry, "calls": calls, "results": results})
    return {"format": FORMAT, "group": "runtime", "vectors": vectors}


def scenario_ticks(path: Path) -> list[int]:
    """The ticks of a scenario's `frames` line (none when it has no such line)."""
    for line in path.read_text().splitlines():
        words = line.split()
        if words and words[0] == "frames":
            return [int(w) for w in words[1:]]
    return []


def read_list(path: Path) -> str:
    return lzma.decompress(path.read_bytes()).decode("latin-1")


def frame_items(text: str, tick: int) -> list[str] | None:
    """The item lines (no `picture` line, no cursor line) of the first frame of a display list with this tick, or None."""
    found: list[str] | None = None
    items: list[str] | None = None
    for line in text.split("\n"):
        word = line.partition(" ")[0]
        if word == "frame":
            fields = line.split(" ")
            items = [] if found is None and len(fields) > 2 and fields[2] == str(tick) else None
            if items is not None:
                found = items
        elif items is not None and word not in ("picture", "cursor", ""):
            items.append(line)
    return found


def check_frame(data: bytes) -> str | None:
    """Why `data` is not a frame file (docs/frame-dump.md), or None."""
    if len(data) < HEADER_SIZE + PALETTE_SIZE or data[:4] != FRAME_MAGIC:
        return "not a frame file"
    version, width, height = struct.unpack_from("<HHH", data, 4)
    if version != 1:
        return "not version 1"
    if len(data) != HEADER_SIZE + PALETTE_SIZE + width * height:
        return "the size does not match the header"
    return None


def frame_hashes(data: bytes) -> list[str]:
    """[sha256 of the 1024 palette bytes, sha256 of the pixel bytes], lowercase hex."""
    body = HEADER_SIZE + PALETTE_SIZE
    return [hashlib.sha256(data[HEADER_SIZE:body]).hexdigest(), hashlib.sha256(data[body:]).hexdigest()]


def raster_vectors(lists: Path = LISTS, frames: Path = FRAMES, scenarios: Path = SCENARIOS) -> dict:
    """The raster group from the stored frames: one vector for each stored list whose scenario has a `frames` line, a
    `draw` for each tick of the line in ascending order, the result the hashes of the stored frame. No engine runs."""
    vectors = []
    for listing in sorted(lists.glob("*.txt.xz")):
        name = listing.name[:-len(".txt.xz")]
        scenario = scenarios / (name + ".txt")
        ticks = scenario_ticks(scenario) if scenario.is_file() else []
        if not ticks:
            continue
        size = screensize.screen_of(scenario.read_text())
        extra = [] if size == SCREEN else [str(size[0]), str(size[1])]
        text = read_list(listing)
        calls, results = [], []
        for tick in sorted(ticks):
            path = frames / name / ("%d.bin" % tick)
            if not path.is_file():
                raise ValueError("%s has no stored frame for tick %d" % (name, tick))
            data = path.read_bytes()
            problem = check_frame(data)
            if problem is None and struct.unpack_from("<HH", data, 6) != size:
                problem = "not %dx%d" % size
            if problem is None and struct.unpack_from("<I", data, 12)[0] != tick:
                problem = "its tick is not %d" % tick
            if problem is None and frame_items(text, tick) is None:
                problem = "the list has no frame of tick %d" % tick
            if problem:
                raise ValueError("%s/%d.bin: %s" % (name, tick, problem))
            calls.append(["draw", "%s/%s.txt" % (LIST_DIR, name), str(tick), *extra])
            results.append(["draw", frame_hashes(data)])
        vectors.append({"name": name, "calls": calls, "results": results})
    return {"format": FORMAT, "group": "raster", "vectors": vectors}


def made_vectors(lists: Path = MADE_LISTS, frames: Path = MADE_FRAMES) -> dict:
    """The raster-made group from the made lists and their stored frames: one vector for each list, a `draw` for each
    tick of its frame lines in ascending order, the result the hashes of the stored frame. No engine runs."""
    vectors = []
    for listing in sorted(lists.glob("*.txt")):
        name = listing.stem
        text = listing.read_text(encoding="latin-1")
        ticks = sorted({int(line.split(" ")[2]) for line in text.split("\n") if line.startswith("frame ")})
        calls, results = [], []
        for tick in ticks:
            path = frames / name / ("%d.bin.xz" % tick)
            if not path.is_file():
                raise ValueError("%s has no stored frame for tick %d" % (name, tick))
            data = lzma.decompress(path.read_bytes())
            problem = check_frame(data)
            if problem is None and struct.unpack_from("<HH", data, 6) != SCREEN:
                problem = "not 640x480"
            if problem is None and struct.unpack_from("<I", data, 12)[0] != tick:
                problem = "its tick is not %d" % tick
            if problem:
                raise ValueError("%s/%d: %s" % (name, tick, problem))
            calls.append(["draw", "%s/%s.txt" % (MADE, name), str(tick)])
            results.append(["draw", frame_hashes(data)])
        vectors.append({"name": name, "calls": calls, "results": results})
    return {"format": FORMAT, "group": MADE, "vectors": vectors}


def stored_frame(group: str, name: str, tick: int) -> bytes | None:
    """The stored frame a raster group's vector compares with, or None."""
    if group == MADE:
        path = MADE_FRAMES / name / ("%d.bin.xz" % tick)
        return lzma.decompress(path.read_bytes()) if path.is_file() else None
    path = FRAMES / name / ("%d.bin" % tick)
    return path.read_bytes() if path.is_file() else None


def stored_items(group: str, name: str, tick: int) -> list[str] | None:
    """The item lines of the first frame of this tick in the list a raster group's vector draws, or None."""
    if group == MADE:
        path = MADE_LISTS / (name + ".txt")
        return frame_items(path.read_text(encoding="latin-1"), tick) if path.is_file() else None
    listing = LISTS / (name + ".txt.xz")
    return frame_items(read_list(listing), tick) if listing.is_file() else None


def hex_frame(value) -> bytes | None:
    """The bytes of a `frame-dump` value: one lowercase hex string that is a whole frame file, else None."""
    if not isinstance(value, str) or len(value) % 2 or HEX.fullmatch(value) is None:
        return None
    data = bytes.fromhex(value)
    return data if check_frame(data) is None else None


def first_difference(want: bytes, got: bytes, items: list[str] | None) -> dict:
    """Where two frame files part: the header, the first palette entry, or the first pixel (docs/core-gate.md, "raster").

    For the pixels, `item` is the 1-based number of the first item of the frame, in list order, whose area on the target
    `screen` holds a differing pixel, and `x`, `y` the first differing pixel in reading order inside that area. With no
    such item `item` and `kind` are null and the pixel is the first of the frame. No value of either file is returned.
    """
    if want[:HEADER_SIZE] != got[:HEADER_SIZE]:
        return {"part": "header"}
    palette = slice(HEADER_SIZE, HEADER_SIZE + PALETTE_SIZE)
    if want[palette] != got[palette]:
        a, b = want[palette], got[palette]
        return {"part": "palette", "entry": next(i for i in range(PALETTE_SIZE // 4) if a[4 * i:4 * i + 4] != b[4 * i:4 * i + 4])}
    width, height = struct.unpack_from("<HH", want, 6)
    base = HEADER_SIZE + PALETTE_SIZE
    rows: list[list[int]] = []
    for y in range(height):
        a, b = want[base + y * width:base + (y + 1) * width], got[base + y * width:base + (y + 1) * width]
        rows.append([x for x in range(width) if a[x] != b[x]] if a != b else [])
    for number, line in enumerate(items or [], 1):
        fields = line.split(" ", 6)
        if len(fields) < 6 or fields[1] != "screen":
            continue
        try:
            x0, y0, x1, y1 = (int(f) for f in fields[2:6])
        except ValueError:
            continue
        for y in range(max(y0, 0), min(y1, height)):
            row = rows[y]
            at = bisect.bisect_left(row, x0)
            if at < len(row) and row[at] < x1:
                return {"part": "pixels", "item": number, "kind": fields[0], "x": row[at], "y": y}
    first = next(((row[0], y) for y, row in enumerate(rows) if row), (None, None))
    return {"part": "pixels", "item": None, "kind": None, "x": first[0], "y": first[1]}


def stored(groups) -> dict[str, dict]:
    try:
        return {g: runtime_vectors() if g == "runtime" else json.loads((VECTORS / (g + ".json")).read_text())
                for g in groups}
    except (OSError, ValueError) as e:
        raise CouldNotRun("coregate: could not read the stored vectors: %s" % e)


def all_failed(verdicts: list[dict]) -> dict:
    """{"reason": ...} for a group whose every vector failed, naming the first one's reason (a core that doesn't answer
    the group, or a run that lacks an input, fails each vector the same way), else {}."""
    if verdicts and all(v["status"] == "failed" for v in verdicts):
        return {"reason": "all %d vectors failed, the first with: %s" % (len(verdicts), verdicts[0]["reason"])}
    return {}


def status_of(states: list[str]) -> str:
    return "equal" if all(s == "equal" for s in states) else "failed" if "failed" in states else "differs"


def verdict_of(group_status: dict[str, dict]) -> str:
    """The verdict of a run: the worst status of the groups judged, and `not_judged` when none was."""
    states = [s["status"] for s in group_status.values() if s["status"] != "not_judged"]
    return status_of(states) if states else "not_judged"


def verdict(calls: list[list[str]], want: list, run: dict) -> dict:
    return {"status": "failed", "reason": run["failed"]} if "failed" in run else compare(calls, want, run["lines"])


NO_GAME_DIR = "the raster group needs the retail game directory: give --game-dir"
NO_GAME_DIR_PLAY = "the play group needs the retail game directory: give --game-dir"


def plan_groups(requested, game_dir, trusted: bool = False) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(the groups to judge, the groups reported not_judged): a default run leaves raster and play out without a game directory,
    and a trusted one engine_setup too, which the in-repo exe answers beside the game's libraries."""
    if requested:
        return tuple(requested), ()
    if game_dir is None:
        left = ("raster", "play", SETUP_GROUP) if trusted else ("raster", "play")
        return tuple(g for g in GROUPS if g not in left), left
    return GROUPS, ()


def dump_where(items: list[str] | None, run: dict | None, want: bytes | None) -> dict:
    """What the first differing tick's `frame-dump` run adds to the vector: {"where": ...}, {"failed": reason} or {}."""
    if run is None or "failed" in run or want is None or not run["lines"]:
        return {}
    line = run["lines"][0]
    got = hex_frame(line[1]) if len(run["lines"]) == 1 and line[0] == "frame-dump" else None
    if got is None:
        return {"failed": "frame-dump is not one lowercase hex string holding a frame file"}
    return {"where": first_difference(want, got, items)}


def judge(core, module: Path, groups=GROUPS, scratch: Path | None = None, env=None, jobs: int = 8,
          game_dir: Path | None = None, skip: tuple[str, ...] = (), scenarios: tuple[str, ...] = (), required: tuple[str, ...] = ("play",),
          native: bool = False, fast: bool = False) -> dict:
    """result.json (without `core`) on the stored vectors; `core(inputs)` is the command that runs the core there.

    `scenarios` narrows the play group to the scenarios it names. `required` lists the groups the caller asked for by
    name: a play group that is not, and that the core answers with no trace or event log, is `not_judged`. `native` says the
    core is the in-repo engine (`--trusted`), whose sound log holds what no module can make. `fast` plays only the scenarios of
    at most fastset.MAX_TICKS ticks (for an implementer's requests and interim checks: the result says `"fast": true`). `fast` does
    nothing when `scenarios` names the scenarios to play: a named scenario runs whatever its length, and the result is not fast."""
    start = time.time()
    fast = fast and not scenarios
    for phase in ("setup", "vectors", "play"):
        TIMINGS["phases"].pop(phase, None)
    TIMINGS["vectors"].clear()
    judged = [g for g in JUDGED if g in groups and (g != "raster" or game_dir is not None)]
    data = stored([g for g in JUDGED if g in groups])
    playing = "play" in groups and game_dir is not None
    play_required = "play" in required
    play_names = play_plan(scenarios) if playing else ([], [])
    if fast:
        play_names = tuple(fastset.fast_scenarios(names, play_ticks) for names in play_names)
    for name in (*play_names[0], *play_names[1]):
        for kind in (PLAY_REQUIRED if is_made(name) else ("trace", "events", "display", "sound", "ui")):
            stored_play(name, kind)
        if not is_made(name):
            stored_scopes(name)
    vectors: dict[str, dict] = {}
    group_status: dict[str, dict] = {}
    if scratch is not None:
        scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="coregate-", dir=scratch) as tmp, contextlib.ExitStack() as stack:
        inputs = Path(tmp) / "inputs"
        (inputs / "runs").mkdir(parents=True)
        make_inputs(inputs, module, "raster" in judged)
        play_fds = prepare_play(inputs, [*play_names[0], *play_names[1]]) if playing else {}
        for fd in play_fds.values():
            stack.callback(os.close, fd)
        if MADE in judged:
            problems = build_made_fixture(inputs / MADE_FIXTURE)
            if problems:
                raise CouldNotRun("coregate: the rebuilt raster-made fixture differs from reference/rastermade/fixture.json:\n"
                                  + "\n".join(problems))
        games = {"raster": str(game_dir), MADE: str(inputs / MADE_FIXTURE)}
        work = [("%s/%s" % (g, v["name"]), [g, "--game", games[g]] if g in games else [g], v)
                for g in judged for v in data[g]["vectors"]]
        files_data, files_problem = {}, None
        if "files" in groups:
            fixtures = inputs / "fixtures"
            try:
                files_data = filesgate.stored_groups()
                problems = filesgate.build_fixtures(fixtures)
                if problems:
                    raise CouldNotRun("filesgate: the rebuilt fixtures differ from reference/files/fixtures.json:\n"
                                      + "\n".join(problems))
            except CouldNotRun as e:
                files_data, files_problem = {}, str(e)
            work += [("files/%s/%s" % (fg, v["name"]), ["files", "--game", str(fixtures / v["fixture"])], v)
                     for fg in filesgate.GROUPS if fg in files_data for v in files_data[fg]["vectors"]]
        main_jobs = len(work)
        dump_job: dict[tuple[str, int], int] = {}
        for key, args, v in work[:main_jobs]:
            if key.split("/")[0] in RASTER_GROUPS:
                for i, call in enumerate(v["calls"]):
                    dump_job[(key, i)] = len(work)
                    work.append(("%s#%d" % (key, i + 1), args, {"calls": [["frame-dump", *call[1:]]]}))

        def first_difference_of(n: int, runs: list) -> tuple[int, dict] | None:
            key, _, v = work[n]
            run = runs[n]
            if key.split("/")[0] in RASTER_GROUPS and run is not None and "failed" not in run:
                found = compare(v["calls"], v["results"], run["lines"])
                if found["status"] == "differs" and (key, found["line"] - 1) in dump_job:
                    return dump_job[(key, found["line"] - 1)], found
            return None

        def choose(runs: list) -> list[int]:
            return [d[0] for n in range(main_jobs) if (d := first_difference_of(n, runs))]

        TIMINGS["phases"]["setup"] = round(time.time() - start, 1)
        began = time.time()
        runs = run_all(core, inputs, [(key, args, v["calls"]) for key, args, v in work], env, jobs,
                       frozenset(range(main_jobs, len(work))), choose)
        TIMINGS["phases"]["vectors"] = round(time.time() - began, 1)
        for n in range(main_jobs):
            key, _, v = work[n]
            vectors[key] = verdict(v["calls"], v["results"], runs[n])
            hit = first_difference_of(n, runs)
            if hit is not None:
                group, name, call = key.split("/")[0], v["name"], v["calls"][vectors[key]["line"] - 1]
                extra = dump_where(stored_items(group, name, int(call[2])), runs[hit[0]],
                                   stored_frame(group, name, int(call[2])))
                if "failed" in extra:
                    vectors[key] = {"status": "failed", "reason": extra["failed"]}
                else:
                    vectors[key].update(extra)
        for g in judged:
            mine = [vectors["%s/%s" % (g, v["name"])] for v in data[g]["vectors"]]
            group_status[g] = {"status": status_of([m["status"] for m in mine]), "vectors": len(mine), **all_failed(mine)}
        if "raster" in groups and game_dir is None:
            group_status["raster"] = {"status": "failed", "vectors": 0, "reason": NO_GAME_DIR}
        if "play" in groups and game_dir is None:
            group_status["play"] = {"status": "failed", "vectors": 0, "reason": NO_GAME_DIR_PLAY}
        began = time.time()
        if playing:
            play_vectors, group_status["play"] = play_group(core(inputs), inputs, play_fds, *play_names, bool(scenarios),
                                                            str(game_dir), env, jobs, play_required, native)
            vectors.update(play_vectors)
            TIMINGS["phases"]["play"] = round(time.time() - began, 1)
        if files_problem is not None:
            group_status["files"] = {"status": "failed", "vectors": 0, "reason": files_problem}
        elif "files" in groups:
            inner = {}
            every: list[dict] = []
            for fg in filesgate.GROUPS:
                mine = [vectors["files/%s/%s" % (fg, v["name"])] for v in files_data[fg]["vectors"]]
                every += mine
                inner[fg] = {"status": status_of([m["status"] for m in mine]), "vectors": len(mine), **all_failed(mine)}
            group_status["files"] = {"status": status_of([s["status"] for s in inner.values()]),
                                     "vectors": sum(s["vectors"] for s in inner.values()), **all_failed(every), "groups": inner}
    for g in skip:
        group_status[g] = {"status": "not_judged"}
    return {
        "format": FORMAT,
        "verdict": verdict_of(group_status),
        "suite": "core",
        **({"fast": True} if fast else {}),
        "kit": {"interfaces": kit_tag("interfaces"), "reference_traces": kit_tag("reference-traces")},
        "seconds": round(time.time() - start, 1),
        "groups": group_status,
        "vectors": vectors,
    }


def trusted_core(inputs: Path | None = None) -> list[str]:
    return [sys.executable, str(ADAPTER)]


def refused(message: str) -> dict:
    return {"format": FORMAT, "verdict": "refused", "suite": "core",
            "kit": {"interfaces": kit_tag("interfaces"), "reference_traces": kit_tag("reference-traces")},
            "seconds": 0, "message": message}


def judge_submitted(core: Path, module: Path, image: Path, groups=GROUPS, game_dir: Path | None = None,
                    skip: tuple[str, ...] = (), scenarios: tuple[str, ...] = (), required: tuple[str, ...] = ("play",),
                    fast: bool = False) -> dict:
    """result.json for a submitted core, run in a sandbox of the clean-room image, with `game_dir` mounted read-only."""
    sys.path.insert(0, str(ROOT / "tools" / "cleanroom"))
    import coresandbox

    data = core.read_bytes()
    about = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    reason = coresandbox.is_core_executable(core)
    if reason is not None:
        return {**refused("the core is %s" % reason), "core": about}
    if module.read_bytes()[:4] != b"\0asm":
        return {**refused("the module is not a WebAssembly binary"), "core": about}
    scratch = ROOT / "build" / "scratch" / "coregate"
    scratch.mkdir(parents=True, exist_ok=True)
    share = Path(tempfile.mkdtemp(prefix="share-", dir=scratch))
    try:
        exe = share / "core"
        exe.write_bytes(data)
        exe.chmod(0o755)
        try:
            mounted = game_dir if "raster" in groups or "play" in groups else None
            began = time.time()
            with coresandbox.Sandbox(image, share, game_dir=mounted) as box:
                TIMINGS["phases"]["sandbox_start"] = round(time.time() - began, 1)
                result = judge(lambda inputs: [*box.prefix(), "/bin/sh", "-c", 'cd "$0" && exec "$@"', str(inputs),
                                               str(exe)], module, groups, scratch=share, game_dir=box.core_game_dir, skip=skip,
                               scenarios=scenarios, required=required, fast=fast)
        except coresandbox.SandboxRefused as e:
            return {**refused("the sandbox could not start: %s" % e), "core": about}
    finally:
        shutil.rmtree(share, ignore_errors=True)
    return {**result, "core": about}


def build_made_fixture(where: Path) -> list[str]:
    """Build the raster-made fixture directory in `where`; the files that differ from the stored digests, one a line."""
    import rastermade

    return rastermade.check(where)


def run_replay(exe: Path, game_dir: Path, fixture: Path, listing: Path) -> bytes:
    """The frame of tick 20 that the in-repo engine draws from `listing` over the retail game directory with the fixture's
    files placed in its copy (the disk is searched before the archives): the file as the frame dump writes it."""
    import tracediff

    put = {str(p.relative_to(fixture)): p for p in sorted(fixture.rglob("*")) if p.is_file()}
    put["displayreplay.txt"] = listing
    run = tracediff.play(exe, REPLAY_SCENARIO, str(game_dir), None, 900, put=put, collect=("frames/20.bin",),
                         testreplay="displayreplay.txt")
    try:
        log = (run / "wine.log").read_text(errors="replace") if (run / "wine.log").is_file() else ""
        left = [line for line in log.splitlines() if re.fullmatch(r"testreplay: \d+ .+ items not drawn", line)]
        if left:
            raise SystemExit("coregate: %s: %s" % (listing.stem, "; ".join(left)))
        return (run / "frames" / "20.bin").read_bytes()
    finally:
        shutil.rmtree(run.parent, ignore_errors=True)


def record_made(exe: Path, game_dir: Path) -> None:
    """Write the lists, the fixture digests, the stored frames and reference/core/raster-made.json: the in-repo engine
    (`exe`, with the retail data of `game_dir` under it) draws each list twice over the fixture, and the runs must agree."""
    import rastermade

    lists = rastermade.lists()
    MADE_LISTS.mkdir(parents=True, exist_ok=True)
    for stale in MADE_LISTS.glob("*.txt"):
        if stale.stem not in lists:
            stale.unlink()
    for name, text in lists.items():
        (MADE_LISTS / (name + ".txt")).write_text(text, newline="")
    scratch = ROOT / "build" / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="coregate-made-", dir=scratch) as tmp:
        fixture = Path(tmp) / MADE_FIXTURE
        rastermade.build(fixture)
        jobs = [(name, k) for name in lists for k in range(2)]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            frames = list(pool.map(lambda j: run_replay(exe, game_dir, fixture, MADE_LISTS / (j[0] + ".txt")), jobs))
    for k in range(0, len(jobs), 2):
        if frames[k] != frames[k + 1]:
            raise SystemExit("coregate: %s differs between two runs" % jobs[k][0])
        target = MADE_FRAMES / jobs[k][0] / ("%d.bin.xz" % rastermade.TICK)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(lzma.compress(frames[k], preset=9 | lzma.PRESET_EXTREME))
    MADE_DIR.mkdir(parents=True, exist_ok=True)
    (MADE_DIR / "fixture.json").write_text(json.dumps(rastermade.digests(), indent=1, sort_keys=True) + "\n")
    try:
        body = made_vectors()
    except (OSError, ValueError) as e:
        raise SystemExit("coregate: %s: %s" % (MADE, e))
    (VECTORS / (MADE + ".json")).write_text(dump(body))
    print("coregate: wrote %s (%d vectors)" % (MADE, len(body["vectors"])))


def record_playmade(exe: Path, game_dir: Path) -> None:
    """Write the stored traces and events of the made scenarios: the in-repo engine plays each twice, and the runs must agree."""
    import tracediff

    for name in made_scenarios():
        texts = []
        for _ in range(2):
            run = tracediff.play(exe, scenario_path(name), str(game_dir), None, PLAY_TIMEOUT - 60,
                                 collect=(PLAY_FILE["trace"], PLAY_FILE["events"]))
            try:
                header, rows = tracedigest.parse_trace(run / PLAY_FILE["trace"])
                header.update(commit="made", scenario="reference/playmade/scenarios/%s.txt" % name)
                events = eventdigest.digest_text((run / PLAY_FILE["events"]).read_text(encoding="latin-1"))
                texts.append((tracedigest.render(header, tracedigest.digests(rows)), events))
            finally:
                shutil.rmtree(run.parent, ignore_errors=True)
        if texts[0] != texts[1]:
            raise SystemExit("coregate: %s differs between two runs" % name)
        for kind, text in zip(("trace", "events"), texts[0]):
            target = PLAYMADE / PLAY_STORED[kind] / (name + ".txt")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="latin-1", newline="\n")
    print("coregate: wrote the stored traces and events of %d made scenarios" % len(made_scenarios()))


def record_raster() -> None:
    """Write reference/core/raster.json from the stored frames. No engine runs: tools/displayreplay.py is what shows
    that the stored lists draw the stored frames."""
    try:
        body = raster_vectors()
    except (OSError, ValueError) as e:
        raise SystemExit("coregate: raster: %s" % e)
    (VECTORS / "raster.json").write_text(dump(body))
    print("coregate: wrote raster (%d vectors)" % len(body["vectors"]))


def record(only: tuple[str, ...] = ()) -> None:
    """Write reference/core/<group>.json from the in-repo engine; refuse when two runs disagree."""
    if "raster" in only or not only:
        record_raster()
    recorded = tuple(g for g in RECORDED if not only or g in only)
    if not only and "BT_GAME_DIR" not in os.environ:
        print("coregate: %s is left out: give --game-dir (or BT_GAME_DIR) to record it" % SETUP_GROUP)
        recorded = tuple(g for g in recorded if g != SETUP_GROUP)
    if not recorded:
        return
    with tempfile.TemporaryDirectory(prefix="coregate-rec-") as tmp:
        inputs = Path(tmp)
        (inputs / "runs").mkdir()
        make_inputs(inputs, TRUSTED_MODULE)
        cases = {g: json.loads((CASES / (g + ".json")).read_text()) for g in recorded}
        work = [(g, c) for g in recorded for c in cases[g] for _ in range(2)]
        runs = run_all(trusted_core, inputs, [(g, [g], c["calls"]) for g, c in work])
        vectors: dict[str, list] = {g: [] for g in recorded}
        for k in range(0, len(work), 2):
            g, case = work[k]
            pair = runs[k:k + 2]
            for run in pair:
                if "failed" in run:
                    raise SystemExit("coregate: %s/%s failed: %s" % (g, case["name"], run["failed"]))
            if not same(pair[0]["lines"], pair[1]["lines"]):
                raise SystemExit("coregate: %s/%s differs between two runs" % (g, case["name"]))
            vectors[g].append({"name": case["name"], "calls": case["calls"], "results": pair[0]["lines"]})
        for g in recorded:
            (VECTORS / (g + ".json")).write_text(dump({"format": FORMAT, "group": g, "vectors": vectors[g]}))
            print("coregate: wrote %s (%d vectors)" % (g, len(vectors[g])))


def dump(body: dict) -> str:
    """A vector file: one vector per block, one call and one result per line, so a diff names the line."""
    lines = ['{"format": %d, "group": %s, "vectors": [' % (body["format"], json.dumps(body["group"]))]
    for i, v in enumerate(body["vectors"]):
        lines.append(' {"name": %s,' % json.dumps(v["name"]))
        lines.append('  "calls": [')
        lines.append(",\n".join("   " + json.dumps(c) for c in v["calls"]))
        lines.append('  ],')
        lines.append('  "results": [')
        lines.append(",\n".join("   " + json.dumps(r) for r in v["results"]))
        lines.append("  ]}" + ("," if i + 1 < len(body["vectors"]) else ""))
    lines.append("]}")
    return "\n".join(lines) + "\n"


def timings() -> dict:
    """The seconds of each phase and of each vector of the last run, and of each group (the sum over its vectors), for the host: they are not part of result.json."""
    groups: dict[str, float] = {}
    for key, seconds in TIMINGS["vectors"].items():
        group = key.split("/")[0].split("#")[0]
        groups[group] = round(groups.get(group, 0) + seconds, 1)
    return {"phases": TIMINGS["phases"], "group_vector_seconds_summed": groups, "vectors": TIMINGS["vectors"]}


def kind_name(value: int) -> str:
    return next((n for n, v in eventdigest.load_classes().values.items() if v == value), str(value))


def explain_text(name: str, found: dict, records: list, stored_line: str | None) -> str:
    """What the reference says about the tick where the events of a scenario differ, next to the core's `kinds` lines when it wrote them.

    `found` is the events verdict (`tick`, `field`, `value`, and `kinds` when the core wrote the lines), `records` the reference's
    records of that tick in log order, `stored_line` the stored digest's `tick` line of the tick."""
    tick = str(found["tick"])
    mine = {(a, b): "%016x" % h for a, b, h in eventdigest.projection_hashes(records)}
    theirs = {(a, b): h for a, b, h in found["kinds"]} if "kinds" in found else None
    lines = ["events of %s differ at tick %s, field %s: the core wrote %s" % (name, tick, found.get("field", "line"), found.get("value", "?"))]
    line = eventdigest.tick_line(tick, records)
    lines.append("the reference's records of tick %s: %d%s" % (
        tick, len(records), "" if stored_line is None else (", its tick line equals the stored one" if line == stored_line
                                                              else ", its tick line is NOT the stored one (%s, stored %s)" % (line, stored_line))))
    lines.append("%-46s %7s %8s  %-16s  %s" % ("kinds whose order counts", "records", "distinct", "reference", "core"))
    movable: list[tuple[int, int]] = []
    quiet = 0
    for pair, h in mine.items():
        projected = [r for r in records if r.kind in pair]
        distinct = len({r.raw for r in projected})
        if distinct > 1:
            movable.append(pair)
        core = "-" if theirs is None else theirs.get(pair, "missing")
        mark = "  <- differs" if theirs is not None and core != h else ""
        if distinct < 2 and not mark:
            quiet += 1
            continue
        lines.append("%-46s %7d %8d  %s  %s%s" % (" / ".join(dict.fromkeys(kind_name(k) for k in pair)), len(projected), distinct, h, core, mark))
    lines.append("(%d projections of fewer than two different records left out: their order cannot differ)" % quiet)
    if theirs is None:
        lines.append("module side has no per-kind digests")
        if movable:
            names = sorted({kind_name(k) for pair in movable for k in pair})
            lines.append("reference kinds whose order can have moved (a projection with two different records): " + ", ".join(names))
        else:
            lines.append("no projection of the reference has two different records at this tick: the difference is not an order")
    else:
        bad = [pair for pair in sorted(set(mine) | set(theirs)) if mine.get(pair) != theirs.get(pair)]
        if bad:
            lines.append("first differing projection: " + " / ".join(dict.fromkeys(kind_name(k) for k in bad[0])))
        else:
            lines.append("every projection of the core equals the reference's at this tick")
    return "\n".join(lines)


def reference_run(name: str, game_dir: Path, reference_dir: Path | None) -> tuple[Path, str]:
    """(the run directory holding events.txt, the commit) of the reference build of the scenario's stored trace playing it."""
    match = None if is_made(name) else re.search(r"^commit (\S+)$", (REFERENCE / "traces" / (name + ".txt")).read_text(), re.M)
    if match is None:
        raise SystemExit("coregate: %s has no stored reference commit: only a stored scenario can be explained" % name)
    sha = match[1]
    if reference_dir is None:
        import reference
        reference_dir = reference.build_cached(sha)
    run = tracediff.play_loading(reference_dir / "TotalA.exe", scenario_path(name), str(game_dir), None, PLAY_TIMEOUT - 60,
                                 False, True, collect=(PLAY_FILE["events"],))
    return run, sha


def explain_events(name: str, out: Path, game_dir: Path, reference_dir: Path | None = None) -> int:
    """Print what the reference says about the tick where a scenario's events differ in `out`/result.json (0 when they are equal)."""
    try:
        found = json.loads((out / "result.json").read_text())["vectors"].get("play/%s/events" % name)
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit("coregate: cannot read %s: %s" % (out / "result.json", e))
    if found is None:
        raise SystemExit("coregate: %s has no events verdict for %s" % (out / "result.json", name))
    if found["status"] == "equal":
        print("events of %s are equal: nothing to explain" % name)
        return 0
    if found["status"] != "differs" or "tick" not in found:
        raise SystemExit("coregate: the events of %s are %s, with no tick to explain" % (name, found["status"]))
    run, sha = reference_run(name, game_dir, reference_dir)
    wanted = str(found["tick"])
    kept = []
    try:
        with open(run / PLAY_FILE["events"], encoding="latin-1") as f:
            first = f.readline().rstrip("\n")
            kept = [line for line in f if line.split(" ", 1)[0] == wanted]
    finally:
        shutil.rmtree(run.parent, ignore_errors=True)
    _, records = eventdigest.parse_log(first + "\n" + "".join(kept))
    prefix = wanted + " " + eventdigest.TICK_PHASE + " "
    stored = next((l for l in (stored_play(name, "events") or "").split("\n") if l.startswith(prefix)), None)
    print("reference commit %s" % sha)
    print(explain_text(name, found, records, stored))
    return 1


def report(result: dict, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    (out / "timings.json").write_text(json.dumps(timings(), indent=1) + "\n")
    if result["verdict"] == "refused":
        print("coregate: refused: %s" % result["message"])
        return 2
    for g, s in result["groups"].items():
        print("%-10s %s" % (g, s["status"]) + (" (%s)" % s["reason"] if "reason" in s else ""))
        for kind, k in (*s.get("kinds", {}).items(), *s.get("groups", {}).items()):
            print("  %-8s %s" % (kind, k["status"]) + (" (%s)" % k["reason"] if "reason" in k else ""))
    for name, v in result["vectors"].items():
        if v["status"] != "equal" or "left_out" in v:
            print("  %s: %s %s" % (name, v["status"], " ".join(
                "%s %s" % (key, v[key]) for key in ("tick", "line", "field", "reason") if key in v)
                + (" (%s)" % v["left_out"] if "left_out" in v else "")))
            if name.startswith("play/") and name.endswith("/events") and v["status"] == "differs" and "tick" in v:
                print("    which kind moved: uv run tools/coregate.py --explain-events %s --game-dir DIR --out %s" % (name.split("/")[1], out))
    print("coregate: %s%s, result in %s" % (result["verdict"], " (fast: not the full set)" if result.get("fast") else "", out / "result.json"))
    return 0 if result["verdict"] == "equal" else 1


def git_bytes(*args: str) -> bytes | None:
    """The output of a git command, or None when it fails."""
    run = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    return run.stdout if run.returncode == 0 else None


def vector_group(path: str) -> str | None:
    """The group a path of reference/core/ belongs to: <group>.json, or a file under <group>/."""
    parts = path.split("/")
    if len(parts) == 3 and parts[2].endswith(".json"):
        return parts[2][:-len(".json")]
    return parts[2] if len(parts) > 3 else None


def changed_vectors(old: bytes, new: bytes | None) -> list[str]:
    """The names of the vectors of a stored group file that new changes or removes."""
    have = {v["name"]: v for v in json.loads(new)["vectors"]} if new is not None else {}
    out = []
    for v in json.loads(old)["vectors"]:
        if v["name"] not in have:
            out.append("vector %s removed" % v["name"])
        elif have[v["name"]] != v:
            out.append("vector %s changed" % v["name"])
    return out


def unfrozen_groups(old_rows: dict[str, dict], new_rows: dict[str, dict]) -> set[str]:
    """The groups whose row of data/frozen_interfaces.csv is added or edited, with a decision."""
    return {vector_group(path) for path, row in new_rows.items()
            if path.startswith("reference/core/") and row.get("decision") and old_rows.get(path) != row}


def frozen_failures(base: dict[str, bytes], head: dict[str, bytes | None], unfrozen: set[str]) -> list[str]:
    """One line for each change to an existing vector or input file of a group not unfrozen. base holds the changed
    paths that exist at the baseline, head the same paths now (None when removed)."""
    out = []
    for path in sorted(base):
        group = vector_group(path)
        if group is None or group in unfrozen:
            continue
        new = head.get(path)
        if path.count("/") == 2:
            out += ["%s: %s" % (path, line) for line in changed_vectors(base[path], new)]
        elif new != base[path]:
            out.append("%s: %s" % (path, "removed" if new is None else "changed"))
    return out


def check_frozen(ref: str | None) -> int:
    if ref is None:
        found = git_bytes("merge-base", "HEAD", BASE_BRANCH)
        if found is None:
            print("coregate: no merge base with %s" % BASE_BRANCH, file=sys.stderr)
            return 2
        ref = found.decode().strip()
    listed = git_bytes("diff", "--no-renames", "--name-only", ref, "--", "reference/core/")
    if listed is None:
        print("coregate: can't diff reference/core/ with %s" % ref, file=sys.stderr)
        return 2
    base: dict[str, bytes] = {}
    head: dict[str, bytes | None] = {}
    for path in listed.decode().splitlines():
        old = git_bytes("show", "%s:%s" % (ref, path))
        if old is None:
            continue
        base[path] = old
        head[path] = (ROOT / path).read_bytes() if (ROOT / path).exists() else None
    old_rows = frozen_rows((git_bytes("show", "%s:%s" % (ref, FROZEN)) or b"").decode())
    new_rows = frozen_rows((ROOT / FROZEN).read_text()) if (ROOT / FROZEN).exists() else {}
    unfrozen = unfrozen_groups(old_rows, new_rows)
    failures = frozen_failures(base, head, unfrozen)
    for line in failures:
        print("  " + line)
    if failures:
        print("coregate: frozen vectors changed since %s: a group changes only with its row in %s and a decision" % (ref[:12], FROZEN))
        return 1
    print("coregate: no frozen vector changed since %s%s" % (
        ref[:12], " (unfrozen by %s: %s)" % (FROZEN, ", ".join(sorted(unfrozen))) if unfrozen else ""))
    return 0


def main() -> None:
    if sys.argv[1:2] == ["record"]:
        os.environ.setdefault("WINEDEBUG", "-all")
        rec = argparse.ArgumentParser(prog="coregate.py record")
        rec.add_argument("groups", nargs="*")
        rec.add_argument("--exe", type=Path, default=ROOT / "build" / "modern" / "TotalA.exe",
                         help="the engine that draws the made lists (record %s)" % MADE)
        rec.add_argument("--game-dir", type=Path, help="the retail game directory under it (record %s), and beside the game's libraries the exe reads scenarios in (record %s)" % (MADE, SETUP_GROUP))
        opts = rec.parse_args(sys.argv[2:])
        if opts.game_dir is not None:
            os.environ["BT_GAME_DIR"] = str(opts.game_dir.resolve())
        known = (*RECORDED, "raster", MADE, "playmade")
        unknown = [g for g in opts.groups if g not in known]
        if unknown:
            raise SystemExit("coregate: record takes %s, not %s" % (", ".join(known), ", ".join(unknown)))
        if MADE in opts.groups:
            if opts.game_dir is None:
                raise SystemExit("coregate: record %s needs --game-dir" % MADE)
            record_made(opts.exe.resolve(), opts.game_dir.resolve())
        if "playmade" in opts.groups:
            if opts.game_dir is None:
                raise SystemExit("coregate: record playmade needs --game-dir")
            record_playmade(opts.exe.resolve(), opts.game_dir.resolve())
        others = tuple(g for g in opts.groups if g not in (MADE, "playmade"))
        if others or not opts.groups:
            record(others)
        return
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("core", type=Path, nargs="?")
    parser.add_argument("--module", type=Path)
    parser.add_argument("--sandbox", type=Path, metavar="IMAGE")
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--group", action="append", choices=GROUPS)
    parser.add_argument("--game-dir", type=Path, help="the retail game directory the raster and play groups run with")
    parser.add_argument("--scenario", action="append", default=[], metavar="NAME", help="play only this scenario of the play group (repeatable)")
    parser.add_argument("--fast", action="store_true", help="play only the scenarios of at most %d ticks: for an implementer's requests and interim checks, never for a hand-over, a merge or a verdict" % fastset.MAX_TICKS)
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "core-gate")
    parser.add_argument("--check-frozen", action="store_true")
    parser.add_argument("--base", metavar="REF")
    parser.add_argument("--explain-events", metavar="NAME", help="name the kinds behind a difference of NAME's events in OUT/result.json, by playing the reference build (needs --game-dir)")
    parser.add_argument("--reference-dir", type=Path, help="--explain-events: a built reference directory holding TotalA.exe (default: build/reference/<commit>, built when missing)")
    args = parser.parse_args()
    if args.explain_events:
        if args.core or args.sandbox or args.module or args.trusted or args.check_frozen or args.group or args.scenario:
            parser.error("--explain-events takes only --game-dir, --out and --reference-dir")
        if args.game_dir is None:
            parser.error("--explain-events needs --game-dir")
        os.environ.setdefault("WINEDEBUG", "-all")
        sys.exit(explain_events(args.explain_events, args.out, args.game_dir.resolve(), args.reference_dir and args.reference_dir.resolve()))
    if args.check_frozen:
        if args.core or args.sandbox or args.module or args.trusted or args.game_dir:
            parser.error("--check-frozen takes no CORE, --sandbox, --module, --game-dir or --trusted")
        sys.exit(check_frozen(args.base))
    if args.base:
        parser.error("--base goes with --check-frozen")
    if args.scenario and args.group and "play" not in args.group:
        parser.error("--scenario goes with the play group")
    game_dir = args.game_dir.resolve() if args.game_dir else None
    groups, skip = plan_groups(args.group, game_dir, args.trusted)
    os.environ.setdefault("WINEDEBUG", "-all")
    if args.trusted and game_dir is not None:
        os.environ["BT_GAME_DIR"] = str(game_dir)
    try:
        if args.trusted:
            if args.core or args.sandbox or args.module:
                parser.error("--trusted runs the in-repo engine and takes no CORE, --sandbox or --module")
            with wineserver.persistent(["wine"]):
                result = judge(trusted_core, TRUSTED_MODULE, groups, game_dir=game_dir, skip=skip, scenarios=tuple(args.scenario),
                              required=tuple(args.group or ()), native=True, fast=args.fast)
        else:
            if not (args.core and args.sandbox and args.module):
                parser.error("a core runs only in the sandbox: give CORE, --sandbox IMAGE and --module MODULE.wasm")
            result = judge_submitted(args.core.resolve(), args.module.resolve(), args.sandbox.resolve(), groups, game_dir, skip,
                                      tuple(args.scenario), tuple(args.group or ()), args.fast)
    except CouldNotRun as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    sys.exit(report(result, args.out))


if __name__ == "__main__":
    main()
