"""Count the merges on origin/moddable that needed the gate since the last full gate run.

    uv run tools/fullgate.py                          # print the count and whether the full run is due
    uv run tools/fullgate.py due                      # the same, exit 1 when any merge needed the gate
    uv run tools/fullgate.py run                      # play the full suite, the round trip, the coverage check, the match setup test and the presentation gate, print the comment text
    uv run tools/fullgate.py run --replay             # and the replay check after them: the nightly run
    uv run tools/fullgate.py --no-fetch               # do not fetch origin/moddable first
    uv run tools/fullgate.py --comments-json FILE     # tracking issue comments from a file (gh's --json comments)
    uv run tools/test_fullgate.py                     # tests, on a temporary repository and fake comments

The pull request gate plays the tier; the full `reference.py --check` runs on the tip of moddable nightly, when
a merge since the last run needed a gate (issue #631). The maintainer runs it when `due` exits 1, then comments
on tracking issue #632: `Full gate on <sha>: <n> of <n> equal (both modes), block pointers: <result>, round trip: <n> of <n>
equal, coverage: <result>, match setup: <n> of 15 ok, loader refusal: <result>, presentation: <n> of <n> equal, presentation host: <result>[, replay: <n> of <n> equal]`. The newest comment of that form names the last full run. The merges counted are the first-parent merge commits `Merge pull request #N`
on origin/moddable after that sha whose diff against their first parent touches GATE_PATHS, the paths
reference/README.md, "Gate", says need a gate (test_fullgate.py checks the two agree).

`run` plays `reference.py --check --both-modes --no-cache` and then, straight after it, `--check --no-cache
--roundtrip auto` (the same exe, a fresh Wine prefix for each), prints their output to stderr and the text of the
comment to stdout (or to --out FILE), and exits with the first nonzero status of its checks. Posting stays with the maintainer.
The round trip run scans block pointers too; the comment names them only when they are not all covered.

After them `run` builds the coverage exe (tools/coverage_runtime.sh, then the BT_COVERAGE=ON build in build/coverage, with its
wasm_runtime target) and plays `tools/coverage.py --check` on it, so that the next time the coverage link breaks or
data/coverage.csv goes stale a periodic run says so (issue #770). The comment's coverage field is `no subsystem fell`, or
`build failed`, or `failed`, or `not finished`.

Last, on a fresh prefix, `run` plays `tools/test_matchsetup.py` on the exe (issue #1158), whose checks need Wine and so
run in no pull request's CI. The comment's match setup field is its `<n> of 15 ok` line, or `not finished`. After it
`run` plays `tools/test_wasm_modules.py LoaderRefusalTests` on the exe (issue #1326), the only test of the exe refusing a
modules.json from another tree, which CI skips for want of the game's DLLs. The comment's loader refusal field is `ok`,
`skipped` (counted as a failure, exit 1), `failed` or `not finished`.

Then, on a fresh prefix, `run` plays `tools/presentationgate.py --check --native` on the exe (issue #1474): every stored
presentation recording in every scope against the stored sound, UI, command and display logs, which no pull request's CI
plays. The comment's presentation field is `<n> of <n> equal`, counted from its scenario and scope lines, or `not finished`.

After it, on a fresh prefix, `run` plays `tools/test_presentationhost.py` on the exe (issue #1784): the fixtures of
tests/presentation hosted on a small scenario, which need Wine and the game's DLLs and so run in no pull request's CI (a local
run is how a pull request sees them, and a test that ran nowhere had rotted). The comment's presentation host field is `ok`,
`skipped` (counted as a failure, exit 1), `failed` or `not finished`.

With --replay, which the nightly run passes, `run` then plays `tools/replay.py --check` on the exe on a fresh prefix
(issue #1156): every stored seam call recording recorded again and compared, so that recordings a change made stale show
at the next periodic run (pull request CI only replays the stored files). It takes about 37 minutes, hence the flag. The
comment's replay field is `<n> of <n> equal`, counted from its per-recording lines, or `not finished`; without --replay the
comment has no replay field.

The comments are read through `bwai-outside gh issue -R ozgb/byte-tactics-moddable view 632 --json comments`,
or through the command in FULLGATE_GH (split like a shell line, the issue arguments appended) or from
--comments-json. With no way to read them, or no `Full gate on` comment, it prints why and exits 2.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import noorig

ROOT = Path(__file__).resolve().parent.parent
REPO = "ozgb/byte-tactics-moddable"
TRACKING_ISSUE = 632
BUILD_FAILED = -1
BRANCH = "origin/moddable"
GATE_PATHS = (
    "src/",
    "include/",
    "interfaces/",
    "lib/",
    "wasm/",
    "reference/",
    "CMakeLists.txt",
    "cmake/",
    "data/layout_refs.csv",
    "data/trace_schema.json",
    "tools/traceschema.py",
    "tools/reference.py",
    "tools/playtest.py",
)
FULL_RUN = re.compile(r"\s*(?:(?:Lead|Maintainer):\s*)?Full gate on ([0-9a-fA-F]{7,40})\b")
MERGE_SUBJECT = re.compile(r"Merge pull request #(\d+)\b")
EQUAL_LINE = re.compile(r"^(\d+) of (\d+) scenarios equal, total ", re.MULTILINE)
POINTERS_OK = re.compile(r"^(?:\[(\w+)\] )?block pointers: all covered by ", re.MULTILINE)
COVERAGE_OK = re.compile(r"^coverage: no subsystem fell$", re.MULTILINE)
MATCH_SETUP_LINE = re.compile(r"^(\d+ of \d+) ok$", re.MULTILINE)
LOADER_OK = re.compile(r"^OK$", re.MULTILINE)
LOADER_SKIPPED = re.compile(r"^test_\w+ \(.*\) \.\.\. skipped", re.MULTILINE)
PRESENTATION_LINE = re.compile(r"^[\w.-]+ (?:battle|interface|frontend|sound|display): (differs)?", re.MULTILINE)
PRESENTATION_FAILED = re.compile(r"^[\w.-]+: (?:error|refused) \(", re.MULTILINE)
REPLAY_LINE = re.compile(r"^[\w.-]+(?:/[\w.-]+)+\.txt: (equal|differs)", re.MULTILINE)
POINTERS_BAD = re.compile(r"^(?:\[(\w+)\] )?(\d+) problems with the pointers out of the block", re.MULTILINE)
CHECK_COMMAND = ["uv", "run", "tools/reference.py", "--check", "--no-cache"]
COVERAGE_DIR = "build/coverage"
COVERAGE_BUILD = (
    ["tools/coverage_runtime.sh"],
    ["cmake", "-S", ".", "-B", COVERAGE_DIR, "-G", "Ninja", "-DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake", "-DBT_COVERAGE=ON"],
    ["cmake", "--build", COVERAGE_DIR],
    ["cmake", "--build", COVERAGE_DIR, "--target", "wasm_runtime"],
)


def fail(message: str, code: int = 1):
    print(f"fullgate: {message}", file=sys.stderr)
    sys.exit(code)


def git(*args: str) -> str:
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        fail(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def needs_gate(path: str) -> bool:
    return any(path.startswith(p) for p in GATE_PATHS)


def last_full_run(comments: list[dict]) -> str | None:
    """The sha of the newest comment that starts with `Full gate on <sha>`, or None."""
    ordered = sorted(enumerate(comments), key=lambda item: (item[1].get("createdAt") or "", item[0]))
    for _, comment in reversed(ordered):
        match = FULL_RUN.match(comment.get("body") or "")
        if match:
            return match.group(1)
    return None


def read_comments(path: str | None) -> list[dict]:
    if path:
        text = Path(path).read_text()
    else:
        command = shlex.split(os.environ.get("FULLGATE_GH", "")) or (
            ["bwai-outside", "gh"] if shutil.which("bwai-outside") else [])
        if not command:
            fail("cannot read the comments of issue #632: no bwai-outside on PATH; "
                 "give --comments-json FILE or set FULLGATE_GH", 2)
        run = subprocess.run([*command, "issue", "-R", REPO, "view", str(TRACKING_ISSUE), "--json", "comments"],
                             capture_output=True, text=True)
        if run.returncode != 0:
            fail(f"reading the comments of issue #{TRACKING_ISSUE} failed: {run.stderr.strip()}", 2)
        text = run.stdout
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        fail(f"the comments are not JSON: {error}", 2)
    return data["comments"] if isinstance(data, dict) else data


def merges_since(sha: str) -> list[tuple[int, str, bool]]:
    """(pull request number, merge sha, needed the gate) for each first-parent merge after sha, oldest first."""
    log = git("log", "--first-parent", "--merges", "--reverse", "--format=%H %s", f"{sha}..{BRANCH}")
    merges = []
    for line in log.splitlines():
        merge, _, subject = line.partition(" ")
        match = MERGE_SUBJECT.match(subject)
        if not match:
            continue
        changed = git("diff", "--name-only", f"{merge}^1", merge).splitlines()
        merges.append((int(match.group(1)), merge, any(needs_gate(p) for p in changed)))
    return merges


def equal_count(output: str) -> str:
    """`<n> of <n>` from the `<n> of <n> scenarios equal` line of a reference.py --check run, or `not finished`."""
    match = EQUAL_LINE.search(output)
    return f"{match.group(1)} of {match.group(2)}" if match else "not finished"


def pointer_result(output: str) -> str:
    """The block pointer field of a reference.py --check run: what it printed for each mode, or `not reported`."""
    ok = [m.group(1) or "" for m in POINTERS_OK.finditer(output)]
    bad = {m.group(1) or "": int(m.group(2)) for m in POINTERS_BAD.finditer(output)}
    modes = list(dict.fromkeys(ok + list(bad)))
    if not modes:
        return "not reported"
    if not bad:
        return "all covered by data/block_pointers.csv" + (" in both modes" if modes != [""] else "")
    parts = []
    for mode in modes:
        what = f"{bad[mode]} block pointer problems" if mode in bad else "all covered by data/block_pointers.csv"
        parts.append(f"[{mode}] {what}" if mode else what)
    return "; ".join(parts)


def coverage_result(code: int, output: str) -> str:
    """The coverage field: `no subsystem fell` for a passing check, else `build failed` (-1), `failed` or `not finished`."""
    if code == 0 and COVERAGE_OK.search(output):
        return "no subsystem fell"
    if code == BUILD_FAILED:
        return "build failed"
    return "failed" if output.strip() else "not finished"


def match_setup_result(output: str) -> str:
    """The match setup field: `<n> of <n> ok` from a test_matchsetup.py run, or `not finished`."""
    match = MATCH_SETUP_LINE.search(output)
    return f"{match.group(1)} ok" if match else "not finished"


def loader_refusal_result(code: int, output: str) -> str:
    """The loader refusal field: `ok`, `skipped` when the tests did not play, `failed`, or `not finished`."""
    if LOADER_SKIPPED.search(output):
        return "skipped"
    if code == 0 and LOADER_OK.search(output):
        return "ok"
    return "failed" if output.strip() else "not finished"


def presentation_host_result(code: int, output: str) -> str:
    """The presentation host field: `ok`, `skipped` when the tests did not play, `failed`, or `not finished`."""
    return loader_refusal_result(code, output)


def presentation_result(output: str) -> str:
    """The presentation field: `<n> of <n> equal` from the scenario and scope lines of a presentationgate.py --check run (and
    `, <n> failed to run` for its scenarios the host could not run), or `not finished`."""
    verdicts = PRESENTATION_LINE.findall(output)
    failed = len(PRESENTATION_FAILED.findall(output))
    if not verdicts and not failed:
        return "not finished"
    return f"{verdicts.count('')} of {len(verdicts)} equal" + (f", {failed} failed to run" if failed else "")


def replay_result(output: str) -> str:
    """The replay field: `<n> of <n> equal` from the per-recording lines of a replay.py --check run, or `not finished`."""
    verdicts = REPLAY_LINE.findall(output)
    return f"{verdicts.count('equal')} of {len(verdicts)} equal" if verdicts else "not finished"


def comment_text(sha: str, check: tuple[int, str], roundtrip: tuple[int, str], coverage: tuple[int, str],
                 matchsetup: tuple[int, str], replay: tuple[int, str] | None = None,
                 loader: tuple[int, str] | None = None, presentation: tuple[int, str] | None = None,
                 presentation_host: tuple[int, str] | None = None) -> str:
    """The comment for issue #632 from the exit status and output of the both-modes run, the round trip run, the coverage check, the match setup test, the loader refusal tests, the presentation gate, the presentation host tests and, when it ran, the replay check."""
    (code, output), (trip_code, trip_output), (cov_code, cov_output), (setup_code, setup_output) = check, roundtrip, coverage, matchsetup
    text = (f"Full gate on {sha}: {equal_count(output)} equal (both modes), block pointers: {pointer_result(output)}, "
            f"round trip: {equal_count(trip_output)} equal, coverage: {coverage_result(cov_code, cov_output)}")
    trip_pointers = pointer_result(trip_output)
    if "problems" in trip_pointers:
        text += f" (block pointers: {trip_pointers})"
    text += f", match setup: {match_setup_result(setup_output)}"
    statuses = [("both modes", code), ("round trip", trip_code), ("coverage", cov_code), ("match setup", setup_code)]
    if loader is not None:
        text += f", loader refusal: {loader_refusal_result(*loader)}"
        statuses.append(("loader refusal", loader[0]))
    if presentation is not None:
        text += f", presentation: {presentation_result(presentation[1])}"
        statuses.append(("presentation", presentation[0]))
    if presentation_host is not None:
        text += f", presentation host: {presentation_host_result(*presentation_host)}"
        statuses.append(("presentation host", presentation_host[0]))
    if replay is not None:
        text += f", replay: {replay_result(replay[1])}"
        statuses.append(("replay", replay[0]))
    for name, status in statuses:
        if status != 0:
            text += f", {name} exit {1 if status == BUILD_FAILED else status}"
    return text


def play(args: list[str], log: Path | None, what: str) -> tuple[int, str]:
    """Run reference.py --check with `args`, copying its output to stderr (and to `log`) as it comes; (exit status, output)."""
    return stream(CHECK_COMMAND + args, log, what)


def stream(command: list[str], log: Path | None, what: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run `command` in the repository, copying its output to stderr (and to `log`) as it comes; (exit status, output)."""
    print(f"fullgate: {what}: {' '.join(command)}", file=sys.stderr, flush=True)
    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               env=None if env is None else dict(os.environ, **env))
    lines = []
    for line in process.stdout:
        sys.stderr.write(line)
        lines.append(line)
    process.wait()
    output = "".join(lines)
    if log is not None:
        with log.open("a") as handle:
            handle.write(f"== {what}\n{output}== exit {process.returncode}\n")
    return process.returncode, output


def coverage_check(game_dir: str | None, log: Path | None) -> tuple[int, str]:
    """Build the coverage exe and play `coverage.py --check` on it; (exit status, output). A failed build is BUILD_FAILED."""
    for step in COVERAGE_BUILD:
        code, output = stream(step, log, "coverage build")
        if code != 0:
            return BUILD_FAILED, output
    shutil.rmtree(ROOT / "build/coverage-run", ignore_errors=True)
    command = ["uv", "run", "tools/coverage.py", "--exe", f"{COVERAGE_DIR}/TotalA.exe", "--check"]
    return stream(command + (["--game-dir", game_dir] if game_dir else []), log, "coverage")


def match_setup(exe: list[str], log: Path | None) -> tuple[int, str]:
    """Play tools/test_matchsetup.py on the exe; (exit status, output)."""
    return stream(["uv", "run", "tools/test_matchsetup.py", *exe], log, "match setup")


def loader_refusal(exe: str, game_dir: str | None, log: Path | None) -> tuple[int, str]:
    """Play tools/test_wasm_modules.py LoaderRefusalTests on the exe; (exit status, output), a skip counted as exit 1."""
    env = {"BT_EXE": str(ROOT / exe)} | ({"BT_GAME_DIR": game_dir} if game_dir else {})
    code, output = stream(["uv", "run", "tools/test_wasm_modules.py", "-v", "LoaderRefusalTests"], log, "loader refusal", env)
    return (1 if code == 0 and LOADER_SKIPPED.search(output) else code), output


def presentation_check(exe: list[str], log: Path | None) -> tuple[int, str]:
    """Play tools/presentationgate.py --check --native on the exe; (exit status, output)."""
    return stream(["uv", "run", "tools/presentationgate.py", "--check", "--native", *exe], log, "presentation")


def presentation_host(exe: str, game_dir: str | None, log: Path | None) -> tuple[int, str]:
    """Play tools/test_presentationhost.py on the exe; (exit status, output), a skip counted as exit 1."""
    env = {"BT_PRESENT_BUILD": str(Path(exe).parent)} | ({"BT_GAME_DIR": game_dir} if game_dir else {})
    code, output = stream(["uv", "run", "tools/test_presentationhost.py", "-v"], log, "presentation host", env)
    return (1 if code == 0 and LOADER_SKIPPED.search(output) else code), output


def replay_check(exe: list[str], log: Path | None) -> tuple[int, str]:
    """Play tools/replay.py --check on the exe; (exit status, output)."""
    return stream(["uv", "run", "tools/replay.py", "--check", *exe], log, "replay")


def run(args: argparse.Namespace) -> int:
    """Play the both-modes check, the round trip check, the coverage check, the match setup test, the loader refusal tests, the presentation gate, the presentation host tests and with --replay the replay check, and print the comment for issue #632."""
    noorig.refuse(ROOT / args.exe)
    sha = args.sha or git("rev-parse", "HEAD").strip()
    exe = ["--exe", args.exe] + (["--game-dir", args.game_dir] if args.game_dir else [])
    log = Path(args.log) if args.log else None
    results = []
    for what, extra in (("both modes", ["--both-modes"]), ("round trip", ["--roundtrip", "auto"])):
        shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
        started = time.time()
        results.append(play(exe + extra, log, what))
        seconds = int(time.time() - started)
        print(f"fullgate: {what} took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
    started = time.time()
    results.append(coverage_check(args.game_dir, log))
    seconds = int(time.time() - started)
    print(f"fullgate: coverage took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
    started = time.time()
    results.append(match_setup(exe, log))
    seconds = int(time.time() - started)
    print(f"fullgate: match setup took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    loader = loader_refusal(args.exe, args.game_dir, log)
    shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
    started = time.time()
    presentation = presentation_check(exe, log)
    seconds = int(time.time() - started)
    print(f"fullgate: presentation took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
    started = time.time()
    host = presentation_host(args.exe, args.game_dir, log)
    seconds = int(time.time() - started)
    print(f"fullgate: presentation host took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    if args.replay:
        shutil.rmtree(ROOT / "build/playtest/prefix", ignore_errors=True)
        started = time.time()
        results.append(replay_check(exe, log))
        seconds = int(time.time() - started)
        print(f"fullgate: replay took {seconds // 60}:{seconds % 60:02d}", file=sys.stderr, flush=True)
    text = comment_text(sha, *results, loader=loader, presentation=presentation, presentation_host=host)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)
    return next((1 if code == BUILD_FAILED else code for code, _ in results + [loader, presentation, host] if code != 0), 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", nargs="?", choices=["due", "run"],
                        help="due: exit 1 when the full run is due; run: play the full suite, the round trip, the coverage check, the match setup test and the presentation gate")
    parser.add_argument("--no-fetch", action="store_true", help=f"do not fetch {BRANCH} first")
    parser.add_argument("--comments-json", metavar="FILE", help="issue comments as JSON, instead of gh")
    parser.add_argument("--exe", default="build/modern/TotalA.exe", help="run: the exe to play")
    parser.add_argument("--game-dir", default=os.path.expanduser("~/.ta"), help="run: the game directory")
    parser.add_argument("--replay", action="store_true", help="run: also play replay.py --check, about 37 minutes (the nightly run passes it)")
    parser.add_argument("--sha", help="run: the commit the comment names, default HEAD")
    parser.add_argument("--out", metavar="FILE", help="run: also write the comment text to FILE")
    parser.add_argument("--log", metavar="FILE", help="run: append every run's output to FILE")
    args = parser.parse_args()
    if args.command == "run":
        return run(args)

    sha = last_full_run(read_comments(args.comments_json))
    if sha is None:
        fail(f"no full run is recorded: no comment on issue #{TRACKING_ISSUE} starts with `Full gate on <sha>`", 2)
    if not args.no_fetch:
        git("fetch", "origin", "moddable")
    if subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{sha}^{{commit}}"],
                      capture_output=True).returncode != 0:
        fail(f"the full run's sha {sha} is not a commit of this repository", 2)

    merges = merges_since(sha)
    needed = [number for number, _, gate in merges if gate]
    names = ", ".join(f"#{n}" for n in needed) or "none"
    merge_word = "merge" if len(needed) == 1 else "merges"
    print(f"fullgate: {len(needed)} {merge_word} since the full gate on {sha[:7]} needed the gate: {names}")
    due = bool(needed)
    print("fullgate: the full gate is due" if due else "fullgate: the full gate is not due")
    return 1 if due and args.command == "due" else 0


if __name__ == "__main__":
    sys.exit(main())
