"""The fast sets of the core gate and the oracle gate, from stored data (#1823).

    uv run tools/fastset.py record DIR...      # merge DIR/logs/timings.json of oracle runs into tests/replay/recording_seconds.json
    uv run tools/fastset.py show               # the scenarios and recordings a `--fast` run leaves out

`coregate.py --fast` plays the scenarios of the play group of at most MAX_TICKS ticks (the `ticks` line of the scenario), and
`oraclegate.py --fast` replays the recordings whose stored seconds are at most MAX_SECONDS (a recording with no stored seconds
is replayed). Both are for an implementer's gate requests and for interim checks: a hand-over, a merge and every verdict a
maintainer acts on are judged on the full set. A fast `result.json` says `"fast": true`, and every line that quotes it says fast.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECONDS_FILE = ROOT / "tests" / "replay" / "recording_seconds.json"
MAX_TICKS = 3000
MAX_SECONDS = 30


def scenario_ticks(path: Path) -> int:
    """The `ticks` of a scenario file, 0 when it has none."""
    for line in path.read_text(encoding="latin-1").split("\n"):
        words = line.split()
        if len(words) > 1 and words[0] == "ticks":
            try:
                return int(words[1], 0)
            except ValueError:
                break
    return 0


def fast_scenarios(names: list[str], ticks: Callable[[str], int]) -> list[str]:
    """The scenarios of `names`, in order, of at most MAX_TICKS ticks."""
    return [n for n in names if ticks(n) <= MAX_TICKS]


def fast_recordings(names: list[str], seconds: dict[str, float]) -> list[str]:
    """The recordings of `names`, in order, whose stored seconds are at most MAX_SECONDS or unknown."""
    return [n for n in names if seconds.get(n, 0) <= MAX_SECONDS]


def stored_seconds(path: Path = SECONDS_FILE) -> dict[str, float]:
    """The seconds a recording took in a measured oracle run, by recording name."""
    return json.loads(path.read_text()) if path.is_file() else {}


def record(dirs: list[Path], path: Path = SECONDS_FILE) -> dict[str, float]:
    """Merge the `logs/timings.json` of each oracle run into the stored seconds (the larger of two values wins) and write them."""
    seconds = stored_seconds(path)
    for d in dirs:
        for name, took in json.loads((d / "logs" / "timings.json").read_text()).items():
            seconds[name] = max(took, seconds.get(name, 0))
    path.write_text(json.dumps(dict(sorted(seconds.items())), indent=1) + "\n")
    return seconds


def main() -> int:
    if sys.argv[1:2] == ["record"] and len(sys.argv) > 2:
        print("fastset: %d recordings" % len(record([Path(a) for a in sys.argv[2:]])))
        return 0
    if sys.argv[1:] == ["show"]:
        scenarios = sorted(p.stem for p in (ROOT / "reference" / "scenarios").glob("*.txt"))
        left = [n for n in scenarios if n not in fast_scenarios(scenarios, lambda n: scenario_ticks(ROOT / "reference" / "scenarios" / (n + ".txt")))]
        seconds = stored_seconds()
        print("scenarios left out: %s" % " ".join(left))
        print("recordings left out: %s" % " ".join(n for n in seconds if n not in fast_recordings(list(seconds), seconds)))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
