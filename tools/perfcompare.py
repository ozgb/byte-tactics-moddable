"""Compare the time the engines take for the same battle (a local report, not a gate).

    uv run tools/perfcompare.py --exe reference=build/reference/HEAD/TotalA.exe --exe modern=build/modern/TotalA.exe \
        --btm path/to/core --game-dir ~/.ta [--runs 5] [--ticks N] [--json FILE] tools/perfscenarios/battle.txt ...

A scenario is first played by every build with the hashes on, and the end-of-tick state hashes (the `tick` rows of
trace.txt) must be equal: when they are not, nothing is timed and the exit status is 2. Then each build is timed
`--runs` times (at least 5 for a result), alternating the builds within each round, and the report gives for each
build the load, the median, the 99th percentile and the longest tick, and the frame, with the ratio to the first build.

A TotalA.exe is timed by test mode's timing mode (a timing.on file in the game directory, reference/README.md,
"Timing"): no hashes and no logs are written, and the exe writes the time of each tick and of each frame drawn.
Wine is a confounder, and a headline number comes from Windows. The reference build has no headless host and gets an
invisible X display. Ticks and frames are in the exe's own counter, taken to seconds with counter_hz when the exe
names it and else by the run's wall clock, snapped to a round frequency.
--btm is the clean-room core (`core play --game DIR SCENARIO --out DIR`), timed with CORE_NOPRES=1 CORE_TIMES=1: it
reports the session without the state hash, so its tick is the mean over the ticks after the last tick a scenario
line names (the difference of the full session and a run that stops there, as btm's docs/performance.md does), its load is
what is left of the short run, and it has no median, 99th percentile or longest tick, nor a frame. Peak memory is the peak resident set
of the core process; a TotalA.exe has none.
"""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tracediff

ROOT = tracediff.ROOT
MIN_RUNS = 5
COUNTER_RATES = (1e6, 1e7, 1e8, 1e9)


class Unequal(Exception):
    """The builds did not play the same match."""


def parse_timing(text: str) -> dict:
    """The timing.txt of an exe: its load, per-tick and per-frame times in seconds, and the counter rate used."""
    lines = text.splitlines()
    if not lines or lines[0] != "bt-timing 1":
        raise ValueError("not a bt-timing 1 file")
    head: dict[str, int] = {}
    ticks: list[int] = []
    frames: list[int] = []
    for line in lines[1:]:
        words = line.split()
        if len(words) == 2:
            head[words[0]] = int(words[1])
        elif len(words) == 3 and words[0] == "tick":
            ticks.append(int(words[2]))
        elif len(words) == 3 and words[0] == "frame":
            frames.append(int(words[2]))
        else:
            raise ValueError(f"unexpected line: {line}")
    for key in ("load", "wall_counter", "wall_ms"):
        if key not in head:
            raise ValueError(f"no {key} line")
    hz = head.get("counter_hz") or counter_rate(head["wall_counter"], head["wall_ms"])
    return {"hz": hz, "load": head["load"] / hz, "ticks": [t / hz for t in ticks], "frames": [f / hz for f in frames]}


def counter_rate(counter: int, wall_ms: int) -> float:
    """The counter's rate from a run's counter and wall clock, snapped to a round rate when within 10%."""
    if wall_ms <= 0:
        raise ValueError("the run has no wall time")
    estimate = counter / wall_ms * 1000
    for rate in COUNTER_RATES:
        if abs(estimate - rate) <= rate * 0.1:
            return rate
    return estimate


def parse_btm_times(stderr: str) -> dict:
    """The seconds of a core's session without the state hash, and its tick count, from its CORE_TIMES lines."""
    m = re.search(r"^TIMES session [\d.]+ ms, without the state hash ([\d.]+) ms \([\d.]+ ms a tick over (\d+) ticks\)", stderr, re.M)
    if not m:
        raise ValueError("no TIMES session line: is CORE_TIMES supported?")
    return {"session": float(m[1]) / 1000, "ticks": int(m[2])}


def percentile(values: list[float], p: float) -> float:
    """The p-th percentile (0 to 100) of values by the nearest rank."""
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))
    return ordered[int(rank) - 1]


def stats(values: list[float]) -> dict:
    """The median, the 99th percentile and the longest of a list of times."""
    return {"median": statistics.median(values), "p99": percentile(values, 99), "max": max(values)}


def tick_hashes(trace: Path) -> dict[int, str]:
    """The end-of-tick hash of each tick in a trace.txt."""
    _, rows = tracediff.parse_trace(trace)
    return {tick: digest for tick, _, digest in tracediff.end_of_tick_rows(rows)}


def check_equal(first: tuple[str, dict[int, str]], others: list[tuple[str, dict[int, str]]]) -> None:
    """Raise Unequal naming the first tick where a build's hashes part from the first build's, or that has none."""
    name, want = first
    if not want:
        raise Unequal(f"{name} wrote no end-of-tick hashes")
    for other, have in others:
        for tick in sorted(set(want) | set(have)):
            if want.get(tick) != have.get(tick):
                raise Unequal(f"{other} differs from {name} at tick {tick}: {name} {want.get(tick)}, {other} {have.get(tick)}")


def with_ticks(scenario: Path, ticks: int | None, dest: Path) -> Path:
    """A copy of the scenario in dest with its ticks line replaced (the scenario itself when ticks is None)."""
    if ticks is None:
        return scenario
    text = scenario.read_text()
    out, n = re.subn(r"^ticks\s+\d+", f"ticks {ticks}", text, flags=re.M)
    if n != 1:
        raise ValueError(f"{scenario} has no single ticks line")
    path = dest / f"{scenario.stem}-{ticks}.txt"
    path.write_text(out)
    return path


def last_line_tick(scenario: Path) -> int:
    """The latest tick a spawn, order, console or input line names (1 when there is none)."""
    last = 1
    for line in scenario.read_text().splitlines():
        m = re.match(r"(?:spawn|order|console|input)\s+(\d+)", line)
        if m:
            last = max(last, int(m[1]))
    return last


def ticks_of(scenario: Path) -> int:
    m = re.search(r"^ticks\s+(\d+)", scenario.read_text(), re.M)
    if not m:
        raise ValueError(f"{scenario} has no ticks line")
    return int(m[1])


class Exe:
    def __init__(self, label: str, path: Path, game_dir: str):
        self.label, self.path, self.game_dir = label, path, game_dir
        self.xserver = label == "reference" or "reference" in path.parts

    def hashes(self, scenario: Path) -> dict[int, str]:
        run = tracediff.play(self.path, scenario, self.game_dir, None, 7200, xserver=self.xserver, collect=("trace.txt",))
        try:
            return tick_hashes(run / "trace.txt")
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)

    def timed(self, scenario: Path, scratch: Path) -> dict:
        marker = scratch / "timing.on"
        marker.write_text("")
        run = tracediff.play(self.path, scenario, self.game_dir, None, 7200, xserver=self.xserver, put={"timing.on": marker},
                             collect=("timing.txt",))
        try:
            if not (run / "timing.txt").is_file():
                raise tracediff.Error(f"{self.path} wrote no timing.txt: does this exe have the timing mode?")
            t = parse_timing((run / "timing.txt").read_text())
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)
        return {"load": t["load"], "tick": stats(t["ticks"]), "tick_mean": statistics.fmean(t["ticks"]),
                "frame": stats(t["frames"]) if t["frames"] else None, "memory": None}


class Btm:
    label = "btm"

    def __init__(self, binary: Path, game_dir: str):
        self.binary, self.game_dir = binary, game_dir

    def play(self, scenario: Path, env: dict[str, str]) -> tuple[Path, str, int]:
        out = Path(tempfile.mkdtemp(prefix="perf-btm-", dir=ROOT / "build/scratch"))
        cmd = [str(self.binary), "play", "--game", self.game_dir, str(scenario), "--out", str(out)]
        with open(out / "stdout.log", "w") as so, open(out / "stderr.log", "w") as se:
            proc = subprocess.Popen(cmd, stdout=so, stderr=se, env={**os.environ, **env})
            _, status, usage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
        stderr = (out / "stderr.log").read_text()
        if proc.returncode != 0:
            raise tracediff.Error(f"{self.binary} failed (exit {proc.returncode}):\n{(out / 'stdout.log').read_text()}{stderr}")
        return out, stderr, usage.ru_maxrss

    def hashes(self, scenario: Path) -> dict[int, str]:
        out, _, _ = self.play(scenario, {})
        try:
            return tick_hashes(out / "trace.txt")
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def timed(self, scenario: Path, scratch: Path) -> dict:
        env = {"CORE_NOPRES": "1", "CORE_TIMES": "1"}
        short = last_line_tick(scenario)
        out, err, _ = self.play(with_ticks(scenario, short, scratch), env)
        shutil.rmtree(out, ignore_errors=True)
        head = parse_btm_times(err)
        out, err, rss = self.play(scenario, env)
        shutil.rmtree(out, ignore_errors=True)
        got = parse_btm_times(err)
        if got["ticks"] <= head["ticks"]:
            raise ValueError(f"{scenario} plays {got['ticks']} ticks, and its lines reach tick {head['ticks']}: no ticks left to time")
        mean = max(got["session"] - head["session"], 0.0) / (got["ticks"] - head["ticks"])
        load = max(head["session"] - mean * head["ticks"], 0.0)
        return {"load": load, "tick": None, "tick_mean": mean, "frame": None, "memory": rss * 1024}


def summarise(runs: list[dict]) -> dict:
    """The median over the runs of each figure, with the least and greatest of the run medians as the spread."""
    def over(get):
        values = [v for v in (get(r) for r in runs) if v is not None]
        return None if not values else {"median": statistics.median(values), "min": min(values), "max": max(values)}
    out = {"runs": len(runs), "load": over(lambda r: r["load"]), "tick_mean": over(lambda r: r["tick_mean"]),
           "memory": over(lambda r: r["memory"])}
    for part in ("tick", "frame"):
        for key in ("median", "p99", "max"):
            out[f"{part}_{key}"] = over(lambda r, part=part, key=key: r[part][key] if r[part] else None)
    return out


ROWS = (("load", "load (s)", 1), ("tick_mean", "tick mean (ms)", 1000), ("tick_median", "tick median (ms)", 1000),
        ("tick_p99", "tick p99 (ms)", 1000), ("tick_max", "tick longest (ms)", 1000), ("frame_median", "frame median (ms)", 1000),
        ("frame_p99", "frame p99 (ms)", 1000), ("frame_max", "frame longest (ms)", 1000), ("memory", "peak memory (MB)", 1 / 1048576))


def report(scenario: str, summaries: dict[str, dict]) -> str:
    """A table of one scenario: a row for each figure, a column for each build with the spread, and the ratio to the first."""
    labels = list(summaries)
    lines = [f"{scenario}", "  " + f"{'':<20}" + "".join(f"{label:>34}" for label in labels)]
    for key, title, scale in ROWS:
        cells = []
        base = summaries[labels[0]].get(key)
        for label in labels:
            s = summaries[label].get(key)
            if s is None:
                cells.append("n/a")
                continue
            text = f"{s['median'] * scale:.3f} ({s['min'] * scale:.3f}..{s['max'] * scale:.3f})"
            if label != labels[0] and base is not None and base["median"] > 0:
                text += f" x{s['median'] / base['median']:.2f}"
            cells.append(text)
        lines.append("  " + f"{title:<20}" + "".join(f"{c:>34}" for c in cells))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="+", type=Path)
    ap.add_argument("--exe", action="append", default=[], metavar="LABEL=PATH", help="a TotalA.exe to time (repeatable; the first is the baseline of the ratios)")
    ap.add_argument("--btm", type=Path, help="the clean-room core binary")
    ap.add_argument("--game-dir", default=str(Path.home() / ".ta"))
    ap.add_argument("--runs", type=int, default=MIN_RUNS, help=f"timed runs of each build (default and least for a result: {MIN_RUNS})")
    ap.add_argument("--ticks", type=int, help="play this many ticks of each scenario instead of its own")
    ap.add_argument("--json", type=Path, help="write the figures here")
    args = ap.parse_args()
    if args.runs < MIN_RUNS:
        print(f"perfcompare: --runs {args.runs} is below {MIN_RUNS}", file=sys.stderr)
        return 2
    builds: list = []
    for spec in args.exe:
        label, sep, path = spec.partition("=")
        if not sep:
            print(f"perfcompare: --exe wants LABEL=PATH, not {spec}", file=sys.stderr)
            return 2
        builds.append(Exe(label, Path(path).resolve(), args.game_dir))
    if args.btm:
        builds.append(Btm(args.btm.resolve(), args.game_dir))
    if len(builds) < 2:
        print("perfcompare: needs two builds to compare", file=sys.stderr)
        return 2
    (ROOT / "build/scratch").mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(prefix="perfcompare-", dir=ROOT / "build/scratch") as tmp:
        scratch = Path(tmp)
        for original in args.scenarios:
            scenario = with_ticks(original.resolve(), args.ticks, scratch)
            try:
                gathered = [(b.label, b.hashes(scenario)) for b in builds]
                check_equal(gathered[0], gathered[1:])
            except Unequal as e:
                print(f"perfcompare: {original.stem}: the builds did not play the same match, nothing is timed: {e}", file=sys.stderr)
                return 2
            print(f"{original.stem}: {len(gathered[0][1])} ticks, end-of-tick hashes equal in {len(builds)} builds", flush=True)
            runs: dict[str, list[dict]] = {b.label: [] for b in builds}
            for n in range(args.runs):
                for b in builds:
                    runs[b.label].append(b.timed(scenario, scratch))
                    print(f"  run {n + 1}/{args.runs} {b.label} done", flush=True)
            summaries = {label: summarise(r) for label, r in runs.items()}
            results[original.stem] = summaries
            print(report(original.stem, summaries), flush=True)
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (tracediff.Error, ValueError) as e:
        print(f"perfcompare: {e}", file=sys.stderr)
        sys.exit(2)
