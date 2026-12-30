"""The in-repo engine's answer to the core gate's command line (docs/core-gate.md, #1041).

    uv run tools/coreadapter.py GROUP CALLS OUT
    uv run tools/coreadapter.py files --game DIR CALLS OUT
    uv run tools/coreadapter.py raster --game DIR CALLS OUT
    uv run tools/coreadapter.py raster-made --game DIR CALLS OUT
    uv run tools/coreadapter.py play --game DIR SCENARIO --out DIR

It is the in-repo engine as one program: `hash` is tools/tracerehash.py, `commands` delivers the commands of a script in
the order the harness delivers them, `rand` and `events` are build/modern/core_state_adapter.exe, `loader` and `fuel`
build/modern/core_wasm_adapter.exe, `host` the WASM replay of build/modern/replay_native_test.exe (and its
`presentation` calls the presentation host in build/modern/core_presentation_adapter.exe), `files`
build/modern/files_adapter.exe, `console` the game's console code in build/modern/core_console_adapter.exe, `map_setup` the map module's setup slots in build/modern/core_map_adapter.exe, `engine_setup` the scenario reading of build/modern/TotalA.exe (the game's libraries come from BT_GAME_DIR, else the install playtest.py finds), and `runtime`
lib/bitexact and LIBCMT in build/modern/core_runtime_adapter.exe, each under Wine. The console adapter writes each
event's kind as a number, and this program names it from data/trace_schema.json; the runtime adapter reads and writes
binary records, and this program turns the calls into them and the results back. BT_CORE_BUILD names another build
directory, and BT_FILES_ADAPTER another files adapter.

The `raster` group is answered from the stored frames (reference/frames/), which are the oracle: the adapter draws
nothing and reads neither the display list nor the game directory, so a trusted run of the group is trivial, and
tools/displayreplay.py is what shows that the stored lists draw the stored frames. The `raster-made` group is answered
the same way from reference/rastermade/frames/, which `coregate.py record raster-made` makes by running the engine.

The `play` group plays the scenario with build/modern/TotalA.exe in test mode, under Wine, and copies the files the run
writes (trace.txt, the digest of events.txt, display.txt, sound.txt, ui.txt, commands.txt and setup.txt) into the output directory.

BT_CORE_FAULT injects one fault for the negative tests of tools/test_coregate.py: `hash_step` (the word step of the hash
multiplies by another prime), `commands_swap` (the first two deliveries of a tick change places), and the faults of the
adapters (`rand_skip`, `events_continuation`, `loader_class`, `fuel_budget`, `host_write`, `host_seal`), which the exes read,
`map_bucket` (the first bucket of an allocation is written with another flag word, which the map adapter reads), `setup_line` (the line a refused scenario names is one too far), `console_byte` (a player argument of 256 or more is read as a player that does not exist, as by a core that does not cut
it to a byte) and `runtime:ENTRY` (the first result of that runtime entry is wrong).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coregate
import tracerehash

ROOT = Path(__file__).resolve().parent.parent
KEYS = ("spawn", "order", "console")


def build_dir() -> Path:
    return Path(os.environ.get("BT_CORE_BUILD", ROOT / "build" / "modern")).resolve()


def fault() -> str:
    return os.environ.get("BT_CORE_FAULT", "")


def read_calls(path: str) -> list[list[str]]:
    return [line.rstrip("\n").split("\t") for line in open(path, encoding="latin-1", newline="")]


def rows(dump: str, schema: str) -> list:
    if fault() == "hash_step":
        tracerehash.PRIME = 0x100000001B5
    sch = tracerehash.Schema(json.loads(Path(schema).read_text()))
    try:
        found = tracerehash.rehash(sch, tracerehash.parse_blocks(tracerehash.read_text(dump), sch.data["trace_format"]))
    except tracerehash.Error:
        raise EndsRun({"error": "dump"})
    return [[tick, phase, "%016x" % value] for tick, phase, value in found]


class EndsRun(Exception):
    """An error that ends the run (docs/core-gate.md): its value is the call's last line."""

    def __init__(self, value) -> None:
        super().__init__(value)
        self.value = value


def deliver(script: str) -> list[str]:
    """The commands.txt lines of a script, in the order of docs/commands.md, section 1."""
    lines = Path(script).read_text(encoding="latin-1").splitlines()
    if not lines or lines[0] != "bt-script 1":
        raise ValueError("%s is not a bt-script 1 file" % script)
    commands = []
    for position, line in enumerate(lines[1:]):
        number, key, tick, rest = line.split(" ", 3)
        commands.append(((int(tick), KEYS.index(key), position), "%s %s %s %s" % (tick, key, number, rest)))
    commands.sort()
    out = [text for _, text in commands]
    if fault() == "commands_swap":
        for i in range(len(commands) - 1):
            if commands[i][0][0] == commands[i + 1][0][0]:
                out[i], out[i + 1] = out[i + 1], out[i]
                break
    return out


def answer_python(group: str, calls_path: str, out_path: str) -> int:
    handlers = {("hash", "rows"): rows, ("commands", "deliver"): deliver}
    with open(out_path, "w", encoding="latin-1", newline="\n") as out:
        for call in read_calls(calls_path):
            handler = handlers.get((group, call[0]))
            if handler is None:
                print("coreadapter: no call %s in group %s" % (call[0], group), file=sys.stderr)
                return 2
            try:
                value = handler(*call[1:])
            except EndsRun as e:
                out.write("%s\t%s\n" % (call[0], json.dumps(e.value)))
                return 0
            out.write("%s\t%s\n" % (call[0], json.dumps(value)))
    return 0


def beside_modules(calls_path: str, build: Path) -> None:
    """The replayer loads the runtime from beside the module, so put the build's runtime there."""
    for call in read_calls(calls_path):
        where = Path(call[2] if call[0] in ("replay", "nest") else call[-1]).resolve().parent
        for name in ("wasmtime_host.dll", "modules.json"):
            if not (where / name).exists():
                shutil.copyfile(build / name, where / name)


def wine(exe: Path, args: list[str]) -> int:
    return subprocess.run(["wine", str(exe), *args], stdin=subprocess.DEVNULL).returncode


def event_names() -> dict[int, str]:
    schema = json.loads(coregate.SCHEMA.read_text())
    names = {}
    for section in schema.values():
        if isinstance(section, dict) and isinstance(section.get("kinds"), dict):
            for kind, entry in section["kinds"].items():
                names[int(kind)] = entry["name"]
    return names


def player_not_cut(text: bytes) -> bytes:
    words = text.split()
    if len(words) > 1 and words[0].lower() != b"now":
        digits = words[1].lstrip(b"+-")
        n = len(digits) - len(digits.lstrip(b"0123456789"))
        value = int(digits[:n] or b"0") * (-1 if words[1].startswith(b"-") else 1)
        if not 0 <= value < 256:
            return text.replace(words[1], b"10", 1)
    return text


def answer_console(build: Path, calls_path: str, out_path: str) -> int:
    calls = read_calls(calls_path)
    if fault() == "console_byte":
        calls = [c[:1] + [player_not_cut(bytes.fromhex(c[1])).hex()] if c[0] == "line" else c for c in calls]
    with tempfile.TemporaryDirectory(prefix="coreadapter-") as tmp:
        cpath, opath = Path(tmp) / "calls", Path(tmp) / "out"
        cpath.write_text("".join("\t".join(c) + "\n" for c in calls), newline="")
        status = wine(build / "core_console_adapter.exe", ["console", str(cpath), str(opath)])
        if status != 0:
            return status
        lines = opath.read_text(encoding="latin-1").splitlines()
    names = event_names()
    with open(out_path, "w", encoding="latin-1", newline="\n") as out:
        for line in lines:
            name, _, text = line.partition("\t")
            value = json.loads(text)
            if name == "line":
                value["events"] = [[names.get(kind, "KIND_%d" % kind), data] for kind, data in value["events"]]
            out.write("%s\t%s\n" % (name, json.dumps(value)))
    return 0


def encode_field(kind: str, value) -> bytes:
    if kind in coregate.FIXED:
        return struct.pack(coregate.FIXED[kind], value)
    data = bytes.fromhex(value)
    return struct.pack("<I", len(data)) + data if kind == "str" else data


def wrong(outputs: list) -> list:
    first = outputs[0]
    if isinstance(first, int):
        return [first ^ 1] + outputs[1:]
    return [("%02x" % (int(first[:2] or "00", 16) ^ 1)) + first[2:]] + outputs[1:]


def answer_runtime(build: Path, calls_path: str, out_path: str) -> int:
    """Each run of calls of one entry goes to the runtime adapter as one file of records."""
    layouts = coregate.runtime_layouts()
    calls = read_calls(calls_path)
    runs: list[list[list[str]]] = []
    for call in calls:
        if call[0] not in layouts:
            print("coreadapter: no runtime entry %s" % call[0], file=sys.stderr)
            return 2
        if runs and runs[-1][0][0] == call[0]:
            runs[-1].append(call)
        else:
            runs.append([call])
    with open(out_path, "w", encoding="latin-1", newline="\n") as out, \
            tempfile.TemporaryDirectory(prefix="coreadapter-") as tmp:
        for run in runs:
            entry = run[0][0]
            ins, outs = layouts[entry]
            ipath, opath = Path(tmp) / "in.bin", Path(tmp) / "out.bin"
            ipath.write_bytes(b"".join(encode_field(k, v) for c in run for k, v in zip(ins, json.loads(c[1]))))
            status = wine(build / "core_runtime_adapter.exe", [entry, str(ipath), str(opath)])
            if status != 0:
                return status
            data, pos = opath.read_bytes(), 0
            for n in range(len(run)):
                outputs = []
                for kind in outs:
                    value, pos = coregate.read_field(data, pos, kind)
                    outputs.append(value)
                if n == 0 and fault() == "runtime:" + entry:
                    outputs = wrong(outputs)
                out.write("%s\t%s\n" % (entry, json.dumps(outputs)))
    return 0


SETUP_REFUSED = re.compile(r"testmode: scenario line (\d+): ")
SETUP_ACCEPTED = re.compile(r"testmode: scenario accepted(?:, local_player (\d+))?\s*$", re.M)
SETUP_WHOLE_FILE = re.compile(r"testmode: (?!scenario line)")


def parse_scenario(game: Path, path: str) -> dict:
    """The value of a `parse` call: the in-repo exe reads and checks the scenario file and stops before any match is set up."""
    env = {**os.environ, "WINEDEBUG": "-all"}
    command = ["wine", str(game / "TotalA.exe"), "-modules=native", "-testmode", str(Path(path).resolve()), "-testparse"]
    for attempt in range(3):
        try:
            run = subprocess.run(command, cwd=game, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                 encoding="latin-1", timeout=30)
            break
        except subprocess.TimeoutExpired:
            if attempt == 2:
                raise SystemExit("coreadapter: parse %s: the exe did not stop in 30 seconds, three times" % path)
    accepted = SETUP_ACCEPTED.search(run.stdout)
    if run.returncode == 0 and accepted:
        return {"status": 0, **({"local": int(accepted.group(1))} if accepted.group(1) else {})}
    if "cannot read scenario file" in run.stdout:
        raise SystemExit("coreadapter: parse %s: the file is not there" % path)
    refused = SETUP_REFUSED.search(run.stdout)
    if run.returncode == 2 and refused:
        return {"status": 2, "line": int(refused.group(1)) + (fault() == "setup_line")}
    if run.returncode == 2 and SETUP_WHOLE_FILE.search(run.stdout):
        return {"status": 2, "line": 0}
    raise SystemExit("coreadapter: parse %s: exit %d: %s" % (path, run.returncode, run.stdout[-300:]))


def plan_scenario(game: Path, path: str, seat: str | None, tmp: Path, env: dict[str, str]) -> list[str]:
    """The lines of a `plan` call: the slot calls the in-repo exe makes to set up and load the match, as it prints them with -testplan."""
    value = parse_scenario(game, path)
    if "local" not in value:
        if value["status"] != 0:
            raise SystemExit("coreadapter: plan %s: the file is refused" % path)
        return []
    run_dir = Path(tempfile.mkdtemp(prefix="plan-", dir=tmp))
    for entry in game.iterdir():
        if entry.name != "TotalA.exe":
            (run_dir / entry.name).symlink_to(entry.resolve())
    shutil.copyfile(game / "TotalA.exe", run_dir / "TotalA.exe")
    command = ["wine", "TotalA.exe", "-modules=native", "-testmode", str(Path(path).resolve()), "-testplan"]
    if seat is not None:
        command += ["-testseat", seat]
    for attempt in range(3):
        try:
            run = subprocess.run(command, cwd=run_dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                 encoding="latin-1", timeout=120)
        except subprocess.TimeoutExpired:
            run = None
        if run is not None and run.returncode == 0 and "plan: done" in run.stdout:
            break
        if attempt == 2:
            raise SystemExit("coreadapter: plan %s: the exe did not print its plan: %s" % (path, run.stdout[-300:] if run else "timeout"))
    shutil.rmtree(run_dir, ignore_errors=True)
    return [line[len("plan: "):] for line in run.stdout.splitlines() if line.startswith("plan: ") and line != "plan: done"]


def plan_value(call: list[str], game: Path, tmp: Path, prefixes) -> dict:
    import hashlib
    import playtest

    prefix = prefixes.get()
    try:
        lines = plan_scenario(game, call[1], call[2] if len(call) > 2 else None, tmp, playtest.wine_env(prefix))
    finally:
        prefixes.put(prefix)
    if call[0] == "plan-list":
        return {"calls": len(lines), "lines": lines}
    text = "".join(line + "\n" for line in lines)
    return {"calls": len(lines), "digest": hashlib.sha256(text.encode("latin-1")).hexdigest()}


NUMBER_OUT = re.compile(r"^(fscan|ftol) (-?\d+)(?: ([0-9a-f]{8}))?\s*$", re.M)


def read_numbers(game: Path, calls: list[list[str]]) -> list:
    """The values of `fscan` and `ftol` calls: one run of the in-repo exe's -testnumbers hook, which calls the C runtime's sscanf `%f` and the compiler's _ftol on each."""
    env = {**os.environ, "WINEDEBUG": "-all"}
    with tempfile.TemporaryDirectory(prefix="coreadapter-") as tmp:
        path = Path(tmp) / "numbers.txt"
        path.write_text("".join("%s %s\n" % (c[0], c[1]) for c in calls), newline="")
        command = ["wine", str(game / "TotalA.exe"), "-modules=native", "-testmode", str(path), "-testnumbers"]
        for attempt in range(3):
            try:
                run = subprocess.run(command, cwd=game, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     env=env, encoding="latin-1", timeout=120)
                break
            except subprocess.TimeoutExpired:
                if attempt == 2:
                    raise SystemExit("coreadapter: numbers: the exe did not stop in 120 seconds, three times")
    found = NUMBER_OUT.findall(run.stdout)
    if run.returncode != 0 or len(found) != len(calls) or any(f[0] != c[0] for f, c in zip(found, calls)):
        raise SystemExit("coreadapter: numbers: exit %d, %d of %d answers: %s" % (run.returncode, len(found), len(calls), run.stdout[-300:]))
    values = []
    for (kind, number, bits), call in zip(found, calls):
        if kind == "ftol":
            values.append(int(number))
        else:
            values.append({"n": int(number), **({"bits": bits} if number == "1" else {})})
    return values


def answer_engine_setup(build: Path, calls_path: str, out_path: str) -> int:
    """The engine_setup group: each `parse FILE` is the in-repo exe's reading of the scenario file, run beside the game's libraries, `plan` and `plan-list` its load's slot calls, and `fscan HEX` and `ftol HEX` are its C runtime's number routines."""
    import concurrent.futures
    import playtest

    calls = read_calls(calls_path)
    for call in calls:
        if call[0] not in ("parse", "plan", "plan-list", "fscan", "ftol") or not 2 <= len(call) <= (3 if call[0] in ("plan", "plan-list") else 2):
            print("coreadapter: no call %s in group engine_setup" % " ".join(call), file=sys.stderr)
            return 2
    source = playtest.find_game_dir(os.environ.get("BT_GAME_DIR"))
    with tempfile.TemporaryDirectory(prefix="coreadapter-") as tmp:
        game = Path(tmp) / "game"
        runs = Path(tmp) / "runs"
        game.mkdir()
        runs.mkdir()
        for entry in source.iterdir():
            if entry.name.lower() != "totala.exe":
                (game / entry.name).symlink_to(entry.resolve())
        shutil.copyfile(build / "TotalA.exe", game / "TotalA.exe")
        import queue

        workers = 2
        prefixes: queue.Queue = queue.Queue()
        if any(call[0] in ("plan", "plan-list") for call in calls):
            template = playtest.template_prefix()
            for n in range(workers):
                playtest.link_prefix(template, Path(tmp) / ("prefix%d" % n))
                prefixes.put(Path(tmp) / ("prefix%d" % n))
        with concurrent.futures.ThreadPoolExecutor(workers) as pool:
            values = list(pool.map(lambda c: parse_scenario(game, c[1]) if c[0] == "parse" else plan_value(c, game, runs, prefixes) if c[0] in ("plan", "plan-list") else None, calls))
        numbers = [c for c in calls if c[0] in ("fscan", "ftol")]
        answers = iter(read_numbers(game, numbers) if numbers else [])
        values = [next(answers) if call[0] in ("fscan", "ftol") else v for call, v in zip(calls, values)]
    with open(out_path, "w", encoding="latin-1", newline="\n") as out:
        for call, value in zip(calls, values):
            out.write("%s\t%s\n" % (call[0], json.dumps(value)))
    return 0


def answer_raster(calls_path: str, out_path: str, made: bool = False) -> int:
    """`draw` and `frame-dump` from the stored frame of the list's scenario (or, for the made lists, of the list) at the call's tick."""
    with open(out_path, "w", encoding="latin-1", newline="\n") as out:
        for call in read_calls(calls_path):
            if call[0] not in ("draw", "frame-dump") or len(call) not in (3, 5):
                print("coreadapter: no call %s in group raster" % call[0], file=sys.stderr)
                return 2
            group = coregate.MADE if made else "raster"
            data = coregate.stored_frame(group, Path(call[1]).stem, int(call[2]))
            if data is None:
                print("coreadapter: no stored frame %s" % Path(call[1]).stem, file=sys.stderr)
                return 2
            value = coregate.frame_hashes(data) if call[0] == "draw" else data.hex()
            out.write("%s\t%s\n" % (call[0], json.dumps(value)))
    return 0


def answer_play(args: list[str]) -> int:
    """Play one scenario with the in-repo exe and copy what the run wrote into the output directory."""
    import eventdigest
    import tracediff

    game, scenario, out = None, None, None
    while args:
        word = args.pop(0)
        if word in ("--game", "--out") and args:
            value = args.pop(0)
            game, out = (value, out) if word == "--game" else (game, value)
        else:
            scenario = word
    if game is None or scenario is None or out is None:
        print("coreadapter: play takes --game DIR SCENARIO --out DIR", file=sys.stderr)
        return 2
    run = tracediff.play(build_dir() / "TotalA.exe", Path(scenario).resolve(), game, None, coregate.PLAY_TIMEOUT - 60,
                       collect=tuple(coregate.PLAY_FILE.values()))
    try:
        for name in coregate.PLAY_FILE.values():
            if name == coregate.PLAY_FILE["events"] and (run / name).is_file():
                (Path(out) / name).write_text(eventdigest.digest_text((run / name).read_text(encoding="latin-1")),
                                              encoding="latin-1", newline="\n")
            elif (run / name).is_file():
                shutil.copyfile(run / name, Path(out) / name)
    finally:
        shutil.rmtree(run.parent, ignore_errors=True)
    return 0


def main(argv: list[str]) -> int:
    os.environ.setdefault("WINEDEBUG", "-all")
    if argv[:1] == ["play"]:
        return answer_play(argv[1:])
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    group = argv[0]
    build = build_dir()
    if group in ("hash", "commands"):
        return answer_python(group, argv[1], argv[2])
    if group in ("rand", "events"):
        return wine(build / "core_state_adapter.exe", argv)
    if group in ("loader", "fuel"):
        return wine(build / "core_wasm_adapter.exe", argv)
    if group == "host":
        beside_modules(argv[1], build)
        if any(call[0] == "presentation" for call in read_calls(argv[1])):
            return wine(build / "core_presentation_adapter.exe", argv)
        return wine(build / "replay_native_test.exe", ["--core", *argv])
    if group == "console":
        return answer_console(build, argv[1], argv[2])
    if group == "engine_setup":
        return answer_engine_setup(build, argv[1], argv[2])
    if group == "map_setup":
        return wine(build / "core_map_adapter.exe", argv)
    if group == "runtime":
        return answer_runtime(build, argv[1], argv[2])
    if group in ("raster", coregate.MADE):
        return answer_raster(argv[-2], argv[-1], group == coregate.MADE)
    if group == "files":
        adapter = Path(os.environ.get("BT_FILES_ADAPTER", build / "files_adapter.exe"))
        return wine(adapter, argv)
    print("coreadapter: unknown group %s" % group, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
