"""Host-side broker for a clean-room session: git sync and the gate mailbox.

    uv run tools/cleanroom/broker.py serve --session DIR [--interval SECONDS] [--btm-token-file FILE] [--no-push] [--review] [--game-dir DIR] [--core-image FILE]
    uv run tools/cleanroom/broker.py once --session DIR

The session directory holds `outbox/` (the agent writes, the broker reads), `inbox/` (only the
broker writes) and `bare/btm.git` (the host's own bare repository, created on first use). Nothing
is ever read from the agent's working tree, and no repository the agent controls is ever opened.

Git sync: the agent writes `git bundle create` output to `outbox/btm.bundle` (writing a temporary
name and renaming it). The broker opens it with O_NOFOLLOW through the outbox directory descriptor,
requires a regular file, copies the bytes into a file only the broker can write, runs
`git bundle verify` on the copy against the bare repository, and fetches `refs/heads/*` from the
copy without force, with hooks, system config and global config switched off. A bundle whose
prerequisites the bare repository lacks fails to verify, and a ref that is not a fast-forward is
refused and logged. Each distinct bundle is processed once.

Gate mailbox: the agent writes `outbox/ID/module.wasm` and `outbox/ID/subsystem`, then creates
`outbox/ID/ready`. The broker opens every one of them with O_NOFOLLOW relative to a directory
descriptor and checks the opened descriptors, so a swap for a symlink after the check cannot
redirect a read. It checks the id, the subsystem name, the size and the wasm magic, runs the gate,
and runs `tools/oraclegate.py` on a copy of the module in `SESSION/gate/ID/`, on the host. Only that run's `result.json`
crosses, as `inbox/ID.json` by rename; its `logs/` and `runtime/` stay in `SESSION/gate/`. A `refused` result crosses with
check-module's problems, or with the refusal's reason and class and the broker's own sentence for them (no text of the
loader's message), else as `reason: unknown`.

Core requests: `outbox/ID/core` (an executable of at most 256 MiB with the ELF magic), `outbox/ID/module.wasm` (its
wind_meteors module) and `outbox/ID/ready` make a core request, opened and checked the same way; a request with both
`core` and `subsystem` is refused. The broker runs `tools/coregate.py CORE --module MODULE --sandbox IMAGE --out DIR [--game-dir DIR]` in
`SESSION/gate/ID/` on the host (the core only ever runs inside a microVM that script starts) and lets only
`out/result.json` cross, with `"gate": "coregate"`. Without `--core-image` a core request is answered with an error.

Machine count: before it starts a core gate the broker takes `flock -x /tmp/claude-1001/sandbox-gate.lock` (the lock an
outside read-only gate takes, the `spec-writer` skill) and counts the machines `smolvm machine ls --json` lists in a state
other than `stopped`, the session's own included. It starts the gate only when fewer than two run, waiting (and saying so
once in `broker.log`) while two or more do, and releases the lock once the gate's machine (`core-<the gate's pid>-*`) is
listed as not stopped, or the gate has exited, or ten minutes have passed. A machine list it cannot read answers the
request with an error.

Presentation requests: `outbox/ID/module.wasm`, `outbox/ID/presentation` (the text `tier` or `all`, empty meaning `tier`)
and `outbox/ID/ready` make a presentation request, opened and checked the same way; a request with `presentation` and
`core` or `subsystem` is refused. The broker runs `tools/presentationgate.py --check --module MODULE --out DIR [--tier]
[--game-dir DIR]` in `SESSION/gate/ID/` on the host (`tier` judges the gate tier, `all` every stored recording) and lets only
the result.json cross, as `inbox/ID.json` with `"gate": "presentationgate"`, cut to a fixed form: the verdict (`equal`,
`differs` or `refused`), per scope `equal` or the first difference (scenario, frame, tick, scope and item, never the stored
value), in `differences`, for each scope that differs, the first difference of each scenario that differs in it, in name
order and in the same form, for `refused` the first refused scenario's name and its refusal when it is a form of
tools/presentationrefusal.py, and in `failed` each scenario the host could not run, with the host's message only when it
is one of the forms the kit documents (a frame too big for the scratch area, `the run reached the time limit of N s`, or
`the game exited with code N`) and a fixed text otherwise, the others judged as usual. A run in which no scenario ran to
its end and the module refused none answers with an error and the reason `no-run`.

Every result that crosses, as `inbox/ID.json`, carries `"kit"`: the data kit version (`interfaces` and `reference_traces` tags)
that `launch.py` recorded in `SESSION/launch.json` after checking this checkout against it, left out when none was recorded, so a
hand-over shows what a verdict judged.

Review hand-over: with `--review` the broker serves a code review session. It pushes nothing, answers every gate
request with an error (a reviewer never submits), and takes the report the session writes to `outbox/review.md`:
it opens it as it opens a bundle, requires a regular file of at most 1 MiB in UTF-8, and copies it to
`SESSION/review.md` by rename, with its sha256 in `SESSION/review.state`. Each distinct report is taken once, and
a refusal is logged once per reason. Only a `--review` broker takes a report.

Push: after each sync the broker pushes every `refs/heads/impl/<name>` of the bare repository whose commit changed to
`--btm-remote` and opens a pull request into `main` of `--btm-repo` for each new branch. It reads the token from
`--btm-token-file` (default `~/.config/bt-cleanroom/btm-token`) at that moment, hands it to git through
`GIT_ASKPASS` (askpass.sh, which prints an environment variable set on that one process) and to the API in one
Authorization header. The token is never in the broker's environment, a git config file or a log line. Without a usable
token file (missing, empty, or readable by group or others) nothing is pushed. Before each push it lists every blob
in the commit's whole history and refuses the push (logging the ref and the path, never content) when a blob's path
ends in `.wasm`, when its sha256 is in `SESSION/manifest.txt`, or when it equals a `*.wasm` of the build directories;
with no manifest nothing is pushed.

Pull request body: the broker reads `NONCONFORMANT.md` from the bare repository at the pushed commit (a regular file,
at the module's directory, `core/` for every `impl/engine-*` branch and `<name>/` for `impl/<name>`, else at the repository root) and
puts it, unchanged, under the heading `## Decisions that may not conform (from NONCONFORMANT.md at <sha>)` in the body of
the pull request it opens, and in the body of the open pull request of the branch after each later push (GitHub's
"exists" answer, or a pull request opened by an earlier push). A file that is not UTF-8 text, or is over 1 MiB, is
refused and logged, and the body stays as it was; a longer text than GitHub's body limit is cut. With no such file the
body is `Opened by the clean-room broker.` and is never updated.

A branch kept after its pull request merged or closed gets a new one: when a push finds no open pull request for the
branch, the broker forgets the earlier one and opens another in the same pass. A branch with no commits that `main` lacks
gets none (GitHub refuses it; the pushed commit is recorded and logged once, and the broker asks again only after the branch
has a new commit).

`serve` loops until SIGTERM or SIGINT and makes a last pass before it exits. `once` makes one pass.
"""

import argparse
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import presentationrefusal

REPO_NAME = "btm.git"
WASM_MAGIC = b"\0asm"
MAX_WASM = 64 * 1024 * 1024
MAX_CORE = 256 * 1024 * 1024
ELF_MAGIC = b"\x7fELF"
MAX_BUNDLE = 1024 * 1024 * 1024
BUNDLE_NAME = "btm.bundle"
REVIEW_NAME = "review.md"
REVIEW_STATE = "review.state"
REVIEW_REFUSED = "review.refused"
MAX_REVIEW = 1024 * 1024
NO_GATE = "this session has no gate: a code review session does not submit"
STATE_NAME = "bundle.state"
PUSH_STATE = "push.state"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
SUBSYSTEM_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
STUB_VERDICT = "stub: the module was not judged"
ROOT = Path(__file__).resolve().parents[2]
WASM_DIRS = (ROOT / "build" / "modern", ROOT / "build" / "wasm-modules")
MANIFEST_NAME = "manifest.txt"
NULL_SHA = "0" * 40
ORACLEGATE = ROOT / "tools" / "oraclegate.py"
COREGATE = ROOT / "tools" / "coregate.py"
PRESENTATIONGATE = ROOT / "tools" / "presentationgate.py"
SCENARIOS = ROOT / "reference" / "scenarios"
PRESENTATION_MODES = ("tier", "all")
PRESENTATION_VERDICTS = ("equal", "differs", "refused")
PRESENTATION_SCOPES = ("battle", "interface", "frontend", "sound", "display")
ITEM_RE = re.compile(r"[A-Za-z0-9 _.:-]{1,64}")
SCENARIO_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,127}$")
FAILED_FORMS = (
    presentationrefusal.TOO_BIG,
    presentationrefusal.TIME_LIMIT,
    re.compile(r"the game exited with code -?[0-9]{1,10}"),
)
FAILED_TEXT = "the host could not run the scenario"
CORE_NOT_CONFIGURED = "the core gate is not configured: the broker has no --core-image"
SMOLVM = Path.home() / ".local" / "bin" / "smolvm"
GATE_LOCK = Path("/tmp/claude-1001/sandbox-gate.lock")
MAX_MACHINES = 2
MACHINE_POLL = 5.0
MACHINE_UP_TIMEOUT = 600
NO_MACHINE_LIST = "the host could not count its machines"
ASKPASS = Path(__file__).resolve().parent / "askpass.sh"
GATE_TIMEOUT = 4 * 3600
MAX_RESULT = 1024 * 1024
HOST_REASONS = {
    "host-runtime": "the host could not start the replayer: wine or the wasmtime runtime did not start (a fault of the host, not of the module)",
    "host-replayer": "the host's build has no replay_native_test.exe (a fault of the host, not of the module)",
}
PRESENTATION_REASONS = {**HOST_REASONS, "no-run": "no scenario ran to its end"}
REFUSAL_TEXT = {
    "module-load": "the loader refused the module before the match: {}",
    "module-trap": "the module was stopped before the match: {}",
}
REFUSAL_CLASSES = {
    "module-load": ("compile", "instantiate", "export", "major", "other"),
    "module-trap": ("unreachable", "memory_access", "divide", "table", "stack", "trap", "out_of_fuel", "import", "glue", "fatal"),
}
CHECK_MODULE_LIMIT = 2000
REFUSED_KEYS = ("format", "subsystem", "module", "kit", "scope", "budgets", "rules", "suite", "seconds", "verdict", "fast")
DEFAULT_TOKEN_FILE = Path.home() / ".config" / "bt-cleanroom" / "btm-token"
DEFAULT_REPO = "ozgb/btm"
DEFAULT_API = "https://api.github.com"
TOKEN_ENV = "BT_BTM_TOKEN"
BRANCH_PREFIX = "refs/heads/impl/"
NONCONFORMANT_NAME = "NONCONFORMANT.md"
NONCONFORMANT_HEADING = "## Decisions that may not conform (from NONCONFORMANT.md at {})"
PR_OPENED_BODY = "Opened by the clean-room broker."
PR_BODY_LIMIT = 65536
PR_BODY_CUT = "\n\n(cut: NONCONFORMANT.md is longer than a pull request body can be)\n"
MAX_NONCONFORMANT = 1024 * 1024
SEGMENT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ATTR_NOSYSTEM": "1",
}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def log(session, message):
    with open(Path(session) / "broker.log", "a", encoding="utf-8") as f:
        f.write(f"{stamp()} {message}\n")


def git(args, cwd=None, extra_env=None, input=None, text=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ENV)
    env.update(extra_env or {})
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "transfer.fsckObjects=true", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=text,
        input=input,
    )


def branch_allowed(ref):
    """Return True for refs/heads/impl/<name>, <name> being /-separated segments of [a-z0-9][a-z0-9._-]*."""
    if not ref.startswith(BRANCH_PREFIX) or len(ref) > 200:
        return False
    segments = ref[len(BRANCH_PREFIX):].split("/")
    return all(
        SEGMENT_RE.match(seg) and ".." not in seg and not seg.endswith((".", ".lock"))
        for seg in segments
    )


def prepare(session):
    """Create the session's channel directories and the host's bare repository."""
    session = Path(session)
    for name in ("outbox", "inbox"):
        (session / name).mkdir(parents=True, exist_ok=True)
    repo = session / "bare" / REPO_NAME
    if not repo.exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        result = git(["init", "--bare", "--initial-branch=main", str(repo)])
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
    return session


def open_outbox(session):
    """Return a directory descriptor for the outbox that refuses a symlink."""
    return os.open(Path(session) / "outbox", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def open_regular(name, dir_fd):
    """Open a regular file below a directory descriptor without following a symlink; return (fd, size)."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError as err:
        if err.errno in (errno.ELOOP, errno.ENXIO):
            raise ValueError(f"not a regular file: {name}") from err
        raise
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise ValueError(f"not a regular file: {name}")
    return fd, info.st_size


def read_limited(fd, limit):
    """Read a descriptor to its end and close it; raise ValueError when it holds more than limit bytes."""
    with os.fdopen(fd, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too large")
    return data


def copy_bundle(outbox_fd, dest):
    """Copy the outbox bundle into dest and return its sha256, or None when there is no bundle."""
    try:
        fd, size = open_regular(BUNDLE_NAME, outbox_fd)
    except FileNotFoundError:
        return None
    if size > MAX_BUNDLE:
        os.close(fd)
        raise ValueError("bundle too large")
    digest = hashlib.sha256()
    total = 0
    with os.fdopen(fd, "rb") as src, open(dest, "wb") as out:
        while chunk := src.read(1 << 20):
            total += len(chunk)
            if total > MAX_BUNDLE:
                raise ValueError("bundle too large")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


_unverified_logged = set()


def sync_refs(session):
    """Fetch the allowed branches of the outbox bundle into the host's bare repository; return the output."""
    session = Path(session)
    bare = session / "bare" / REPO_NAME
    state = session / STATE_NAME
    scratch = session / ".bundle.tmp"
    fd = None
    try:
        fd = open_outbox(session)
        try:
            digest = copy_bundle(fd, scratch)
        except (ValueError, OSError) as err:
            log(session, f"sync refused: {err}")
            return ""
        if digest is None or (state.exists() and state.read_text().strip() == digest):
            return ""
        verify = git(["--git-dir", str(bare), "bundle", "verify", str(scratch)])
        if verify.returncode:
            out = (verify.stdout + verify.stderr).strip()
            if (str(session), digest) not in _unverified_logged:
                _unverified_logged.add((str(session), digest))
                log(session, f"sync refused: bundle {digest[:12]} does not verify: {out}")
            return out
        state.write_text(digest + "\n")
        heads = git(["--git-dir", str(bare), "bundle", "list-heads", str(scratch)])
        refs = [line.split(" ", 1)[1] for line in heads.stdout.splitlines() if " " in line]
        allowed = [r for r in refs if branch_allowed(r)]
        for ref in refs:
            if ref not in allowed:
                log(session, f"sync refused: ref {ref!r} is not refs/heads/impl/<name>")
        if not allowed:
            return ""
        result = git(["--git-dir", str(bare), "fetch", "--no-tags", str(scratch), *[f"{r}:{r}" for r in allowed]])
        out = (result.stdout + result.stderr).strip()
        log(session, f"sync refused: {out}" if result.returncode else f"sync: {out or 'bundle ' + digest[:12]}")
        return out
    finally:
        if fd is not None:
            os.close(fd)
        scratch.unlink(missing_ok=True)


def write_bytes_atomic(directory, name, data):
    """Write data to directory/name through a temporary name and a rename."""
    tmp = Path(directory) / f".{name}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, Path(directory) / name)


def refuse_review(session, reason):
    """Log a refused review, once for each run of the same reason."""
    marker = Path(session) / REVIEW_REFUSED
    if marker.exists() and marker.read_text() == reason:
        return
    marker.write_text(reason)
    log(session, f"review refused: {reason}")


def take_review(session):
    """Copy a new outbox/review.md to SESSION/review.md; return its sha256, or None when there is nothing new."""
    session = Path(session)
    state = session / REVIEW_STATE
    fd = open_outbox(session)
    try:
        try:
            file_fd, size = open_regular(REVIEW_NAME, fd)
        except FileNotFoundError:
            return None
        except (ValueError, OSError) as err:
            refuse_review(session, str(err))
            return None
        if size > MAX_REVIEW:
            os.close(file_fd)
            refuse_review(session, "too large")
            return None
        try:
            data = read_limited(file_fd, MAX_REVIEW)
            data.decode("utf-8")
        except (ValueError, OSError) as err:
            refuse_review(session, str(err))
            return None
    finally:
        os.close(fd)
    (session / REVIEW_REFUSED).unlink(missing_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    if state.exists() and state.read_bytes().strip() == digest.encode():
        return None
    write_bytes_atomic(session, REVIEW_NAME, data)
    state.write_text(digest + "\n")
    log(session, f"review: {digest[:12]}, {len(data)} bytes")
    return digest


def read_token(token_file):
    """Return the token in a file only its owner may access, or None (with the reason logged by the caller)."""
    path = Path(token_file)
    try:
        info = path.stat()
        if info.st_mode & 0o077:
            return None, f"{path} is accessible to group or others"
        token = path.read_text().strip()
    except OSError as err:
        return None, f"{path} is unreadable: {err.strerror}"
    return (token, "") if token else (None, f"{path} is empty")


def bare_branches(bare):
    """Return {ref: sha} for the refs of the bare repository that the branch rule allows."""
    out = git(["--git-dir", str(bare), "for-each-ref", "--format=%(objectname) %(refname)", "refs/"]).stdout
    refs = {}
    for line in out.splitlines():
        sha, _, ref = line.partition(" ")
        if branch_allowed(ref):
            refs[ref] = sha
    return refs


def api_request(api_base, token, method, path, payload=None):
    """Send one request to the GitHub API with the token in one header; return the decoded JSON of the answer."""
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}{path}",
        data=None if payload is None else json.dumps(payload).encode(),
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "bt-cleanroom-broker",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read() or b"null")


def open_pull_request(api_base, repo, token, branch, base="main", body=PR_OPENED_BODY):
    """Open a pull request of `branch` into `base`; return its URL, "exists" when GitHub says one is open, or "none" when it says the head has no commits the base lacks."""
    payload = {"title": f"Implementer: {branch}", "head": branch, "base": base, "body": body}
    try:
        return api_request(api_base, token, "POST", f"/repos/{repo}/pulls", payload).get("html_url", "")
    except urllib.error.HTTPError as err:
        try:
            detail = err.read(1 << 20)
        finally:
            err.close()
        if err.code == 422 and pull_request_exists(detail):
            return "exists"
        if err.code == 422 and pull_request_without_commits(detail):
            return "none"
        raise


def open_pull_request_number(api_base, repo, token, branch):
    """Return the number of the open pull request of `branch`, None when it has none (merged and closed ones are not open)."""
    owner = repo.partition("/")[0]
    found = api_request(api_base, token, "GET", f"/repos/{repo}/pulls?state=open&head={owner}:{urllib.parse.quote(branch, safe='')}")
    numbers = [p.get("number") for p in found if isinstance(p, dict) and isinstance(p.get("number"), int)] if isinstance(found, list) else []
    return numbers[0] if numbers else None


def update_pull_request_body(api_base, repo, token, branch, body):
    """Set the body of the open pull request of `branch`; return False when the branch has none open."""
    number = open_pull_request_number(api_base, repo, token, branch)
    if number is None:
        return False
    api_request(api_base, token, "PATCH", f"/repos/{repo}/pulls/{number}", {"body": body})
    return True


def nonconformant_paths(branch):
    """Return the paths in the repository where `branch` may keep NONCONFORMANT.md: its module's directory, then the root."""
    name = branch[len("impl/"):] if branch.startswith("impl/") else branch
    module = "core" if name.startswith("engine-") else name
    return [f"{module}/{NONCONFORMANT_NAME}", NONCONFORMANT_NAME]


def read_nonconformant(bare, sha, branch):
    """Return the text of the branch's committed NONCONFORMANT.md at sha, None when it has none; raise ValueError when it is refused."""
    for path in nonconformant_paths(branch):
        listed = git(["--git-dir", str(bare), "ls-tree", "-z", sha, "--", path])
        if listed.returncode:
            raise ValueError(listed.stderr.strip())
        entry = listed.stdout.rstrip("\0")
        if not entry:
            continue
        meta, _, _ = entry.partition("\t")
        mode, kind, blob = meta.split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError(f"{path} is not a regular file")
        size = git(["--git-dir", str(bare), "cat-file", "-s", blob])
        if size.returncode or not size.stdout.strip().isdigit():
            raise ValueError(f"{path} is unreadable")
        if int(size.stdout) > MAX_NONCONFORMANT:
            raise ValueError(f"{path} is over {MAX_NONCONFORMANT} bytes")
        data = git(["--git-dir", str(bare), "cat-file", "blob", blob], text=False)
        if data.returncode:
            raise ValueError(f"{path} is unreadable")
        try:
            text = data.stdout.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{path} is not UTF-8 text") from None
        if "\0" in text:
            raise ValueError(f"{path} is not text")
        return text if text.strip() else None
    return None


def pull_request_body(text, sha):
    """Return the pull request body for NONCONFORMANT.md's text at sha: the heading, the text unchanged, cut to GitHub's limit."""
    body = f"{PR_OPENED_BODY}\n\n{NONCONFORMANT_HEADING.format(sha[:12])}\n\n{text}"
    if len(body) > PR_BODY_LIMIT:
        body = body[:PR_BODY_LIMIT - len(PR_BODY_CUT)] + PR_BODY_CUT
    return body


def pull_request_exists(body):
    """Return True when a GitHub error body says a pull request already exists."""
    try:
        errors = json.loads(body).get("errors", [])
        return any("A pull request already exists" in str(e.get("message", "")) for e in errors if isinstance(e, dict))
    except (ValueError, AttributeError, TypeError):
        return False


def pull_request_without_commits(body):
    """Return True when a GitHub error body says the head has no commits the base lacks."""
    try:
        errors = json.loads(body).get("errors", [])
        return any("No commits between" in str(e.get("message", "")) for e in errors if isinstance(e, dict))
    except (ValueError, AttributeError, TypeError):
        return False


def read_manifest(path):
    """Return the set of sha256 values in a canary manifest, or None when there is no manifest."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return None
    return {line.split(None, 1)[0] for line in lines if line.strip()}


def wasm_hashes(directories):
    """Return the sha256 of every *.wasm under the directories."""
    found = set()
    for directory in directories:
        for path in Path(directory).rglob("*.wasm"):
            if path.is_file() and not path.is_symlink():
                found.add(hashlib.sha256(path.read_bytes()).hexdigest())
    return found


def history_blobs(bare, sha):
    """Return [(blob sha, path)] for every blob any commit reachable from sha adds or changes, under every path it has."""
    commits = git(["--git-dir", str(bare), "rev-list", sha])
    if commits.returncode:
        raise RuntimeError(commits.stderr.strip())
    diff = git(["--git-dir", str(bare), "diff-tree", "--stdin", "-r", "-m", "--root", "--no-renames", "--no-commit-id", "--raw", "-z"],
               input=commits.stdout.encode(), text=False)
    if diff.returncode:
        raise RuntimeError(diff.stderr.decode(errors="replace").strip())
    parts = diff.stdout.split(b"\0")
    blobs = []
    for i, part in enumerate(parts):
        if part.startswith(b":") and i + 1 < len(parts):
            fields = part.decode().split()
            if fields[1] != "160000" and fields[3] != NULL_SHA:
                blobs.append((fields[3], parts[i + 1].decode(errors="replace")))
    return blobs


def content_refusal(bare, sha, manifest, wasm_digests):
    """Return (path, reason) for a forbidden blob in the commit's history (never its content), or None."""
    cache = {}
    for blob, path in history_blobs(bare, sha):
        if path.lower().endswith(".wasm"):
            return path, "is a .wasm file"
        if blob not in cache:
            data = git(["--git-dir", str(bare), "cat-file", "blob", blob], text=False)
            if data.returncode:
                raise RuntimeError(data.stderr.decode(errors="replace").strip())
            cache[blob] = (hashlib.sha256(data.stdout).hexdigest(), len(data.stdout))
        digest, size = cache[blob]
        if size and digest in manifest:
            return path, "is a file of the canary manifest"
        if size and digest in wasm_digests:
            return path, "is a build wasm module"
    return None


def push_branches(session, token_file, remote, repo=DEFAULT_REPO, api_base=DEFAULT_API, wasm_dirs=WASM_DIRS):
    """Push the allowed branches of the bare repository to the remote and open a pull request for each new one.

    The token is read now, handed to git through GIT_ASKPASS for that push alone and to the API in one header.
    """
    session = Path(session)
    bare = session / "bare" / REPO_NAME
    state_file = session / PUSH_STATE
    state = json.loads(state_file.read_text()) if state_file.exists() else {"pushed": {}, "pr": {}}
    state.setdefault("refused", {})
    pending = {
        r: sha for r, sha in bare_branches(bare).items()
        if state["pushed"].get(r) != sha and state["refused"].get(r, {}).get("commit") != sha
    }
    bodies = state.setdefault("body", {})
    nocommits = state.setdefault("nocommits", {})
    need_pr = [r for r in bare_branches(bare) if r not in state["pr"] and r in state["pushed"] and r not in pending and nocommits.get(r) != state["pushed"][r]]
    stale = [r for r in bare_branches(bare) if r in state["pr"] and r in state["pushed"] and r not in pending and bodies.get(r) != state["pushed"][r]]
    if not pending and not need_pr and not stale:
        return
    if not REPO_RE.match(repo):
        log(session, f"push skipped: bad repository name {repo!r}")
        return
    token, why = read_token(token_file)
    if token is None:
        if (str(session), why) not in _unverified_logged:
            _unverified_logged.add((str(session), why))
            log(session, f"push skipped: {why}")
        return
    manifest = read_manifest(session / MANIFEST_NAME)
    wasm_digests = wasm_hashes(wasm_dirs) if manifest is not None and pending else set()
    for ref, sha in sorted(pending.items()):
        if manifest is None:
            log(session, f"push refused for {ref}: no {MANIFEST_NAME} in the session, so no check")
            continue
        try:
            found = content_refusal(bare, sha, manifest, wasm_digests)
        except (RuntimeError, OSError) as err:
            log(session, f"push refused for {ref}: the content check failed: {err}")
            continue
        if found:
            path, reason = found
            log(session, f"push refused for {ref}: {path} {reason}")
            state["refused"][ref] = {"commit": sha, "path": path, "reason": reason}
            state_file.write_text(json.dumps(state, sort_keys=True) + "\n")
            write_push_refusals(session / "inbox", state["refused"])
            continue
        result = git(
            ["--git-dir", str(bare), "-c", "credential.helper=", "-c", "core.askPass=", "push", remote, f"{sha}:{ref}"],
            extra_env={"GIT_ASKPASS": str(ASKPASS), TOKEN_ENV: token},
        )
        if result.returncode:
            log(session, f"push refused for {ref}: {(result.stdout + result.stderr).replace(token, '***').strip()}")
            continue
        state["pushed"][ref] = sha
        need_pr.append(ref)
        log(session, f"push: {ref} {sha[:12]}")
        state_file.write_text(json.dumps(state, sort_keys=True) + "\n")
    for ref in sorted(set(need_pr) | set(stale)):
        sha = state["pushed"].get(ref)
        if sha is None or (ref in state["pr"] and bodies.get(ref) == sha) or nocommits.get(ref) == sha:
            continue
        branch = ref[len("refs/heads/"):]
        try:
            text = read_nonconformant(bare, sha, branch)
        except ValueError as err:
            log(session, f"{NONCONFORMANT_NAME} of {branch} not used: {err}")
            text = None
        body = pull_request_body(text, sha) if text is not None else None
        try:
            if ref in state["pr"]:
                if body is not None:
                    found = update_pull_request_body(api_base, repo, token, branch, body)
                else:
                    found = open_pull_request_number(api_base, repo, token, branch) is not None
                if found:
                    log(session, f"pull request body: {branch} updated from {NONCONFORMANT_NAME}" if body is not None else f"pull request: {branch} is open")
                else:
                    log(session, f"pull request: {branch} has no open pull request (merged or closed), opening a new one")
                    del state["pr"][ref]
            if ref not in state["pr"]:
                url = open_pull_request(api_base, repo, token, branch, **({} if body is None else {"body": body}))
                if url == "none":
                    nocommits[ref] = sha
                    log(session, f"pull request: {branch} {sha[:12]} has no commits that main lacks, none opened until the branch changes")
                else:
                    state["pr"][ref] = url
                    log(session, f"pull request: {branch} {url}")
                    if url == "exists" and body is not None:
                        update_body(session, api_base, repo, token, branch, body)
        except (urllib.error.URLError, OSError, ValueError) as err:
            log(session, f"pull request for {branch} failed: {str(err).replace(token, '***')}")
            state_file.write_text(json.dumps(state, sort_keys=True) + "\n")
            continue
        bodies[ref] = sha
        state_file.write_text(json.dumps(state, sort_keys=True) + "\n")


def update_body(session, api_base, repo, token, branch, body):
    """Put `body` in the open pull request of `branch` and log it; raise when the API refuses."""
    if update_pull_request_body(api_base, repo, token, branch, body):
        log(session, f"pull request body: {branch} updated from {NONCONFORMANT_NAME}")
    else:
        log(session, f"pull request body: {branch} has no open pull request to update")


def open_optional(name, dir_fd):
    """Open a regular file as open_regular does, or return None when it does not exist."""
    try:
        return open_regular(name, dir_fd)
    except FileNotFoundError:
        return None


def read_request(outbox_fd, name):
    """Return ("module", wasm, subsystem, fast), ("core", core, wasm, fast) or ("presentation", wasm, mode, False) for a ready request directory, None if not ready; raise ValueError.

    `fast` is true when the request has a file `fast` that says `fast`: the gate then judges the fast set (docs/cleanroom.md). The default is the full set, and a presentation request may not ask for it."""
    try:
        dir_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=outbox_fd)
    except OSError:
        return None
    opened = {}
    try:
        try:
            os.close(open_regular("ready", dir_fd)[0])
        except (FileNotFoundError, ValueError):
            return None
        if not ID_RE.match(name):
            raise ValueError("bad id")
        try:
            for file in ("core", "subsystem", "presentation", "fast", "module.wasm"):
                found = open_optional(file, dir_fd)
                if found:
                    opened[file] = found
        except ValueError as err:
            raise ValueError(f"missing or not a regular file: {err}") from err
        if len({"core", "subsystem", "presentation"} & set(opened)) > 1:
            raise ValueError("a request has one of core, subsystem and presentation")
        kind = "core" if "core" in opened else "presentation" if "presentation" in opened else "module"
        if "fast" in opened and kind == "presentation":
            raise ValueError("a presentation request has no fast set: leave the file fast out")
        if kind == "module" and "subsystem" not in opened:
            raise ValueError("missing or not a regular file: subsystem")
        if "module.wasm" not in opened:
            raise ValueError("missing or not a regular file: module.wasm")
        if opened["module.wasm"][1] > MAX_WASM:
            raise ValueError("module too large")
        if kind == "core" and opened["core"][1] > MAX_CORE:
            raise ValueError("core too large")
        taken = {}
        for file in list(opened):
            fd, _ = opened.pop(file)
            limit = {"core": MAX_CORE, "module.wasm": MAX_WASM}.get(file, 4096)
            taken[file] = read_limited(fd, limit)
    finally:
        for fd, _ in opened.values():
            os.close(fd)
        os.close(dir_fd)
    fast = False
    if "fast" in taken:
        if taken["fast"].decode(errors="replace").strip() != "fast":
            raise ValueError("bad fast file: write fast, or leave the file out")
        fast = True
    wasm = taken["module.wasm"]
    if not wasm.startswith(WASM_MAGIC):
        raise ValueError("not a wasm module")
    if kind == "core":
        if not taken["core"].startswith(ELF_MAGIC):
            raise ValueError("not an ELF executable")
        return "core", taken["core"], wasm, fast
    if kind == "presentation":
        mode = taken["presentation"].decode(errors="replace").strip() or "tier"
        if mode not in PRESENTATION_MODES:
            raise ValueError("bad presentation mode: tier or all")
        return "presentation", wasm, mode, False
    subsystem = taken["subsystem"].decode(errors="replace").strip()
    if not SUBSYSTEM_RE.match(subsystem):
        raise ValueError("bad subsystem name")
    return "module", wasm, subsystem, fast


def stub_gate(wasm, subsystem, request_id, fast=False):
    """Return the stub gate's fixed result for a module."""
    return {
        "gate": "stub",
        "id": request_id,
        "subsystem": subsystem,
        "sha256": hashlib.sha256(wasm).hexdigest(),
        "bytes": len(wasm),
        "verdict": STUB_VERDICT,
    }


def make_gate(session, command=None, timeout=GATE_TIMEOUT, game_dir=None):
    """Return a gate that runs oraclegate on a module and lets only its result.json cross.

    `command` is the argv prefix of the judge (default: this interpreter and tools/oraclegate.py). It runs as
    `command MODULE --subsystem NAME --out DIR` with DIR on the host, outside the mailbox: its logs/ and
    runtime/ never leave DIR. With `game_dir` it also gets `--game-dir GAME_DIR`.
    """
    prefix = list(command) if command else [sys.executable, str(ORACLEGATE)]
    extra = ["--game-dir", str(game_dir)] if game_dir else []

    def gate(wasm, subsystem, request_id, fast=False):
        work = Path(session) / "gate" / request_id
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        module = work / "module.wasm"
        module.write_bytes(wasm)
        out = work / "out"
        out.mkdir()
        try:
            run = subprocess.run(
                [*prefix, str(module), "--subsystem", subsystem, "--out", str(out), *extra, *(["--fast"] if fast else [])],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {"gate": "oraclegate", "id": request_id, "error": f"the gate timed out after {timeout}s", "reason": "host-timeout"}
        (work / "gate.log").write_text(run.stdout + run.stderr)
        return filter_result(out / "result.json", request_id, run.returncode)

    return gate


def machines_up(smolvm=SMOLVM, runner=subprocess.run):
    """Return the names of the machines `smolvm machine ls --json` lists in a state other than stopped, or None when the
    list cannot be read."""
    try:
        machines = json.loads(runner([str(smolvm), "machine", "ls", "--json"], capture_output=True, text=True).stdout)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(machines, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str) for m in machines):
        return None
    return [m["name"] for m in machines if m.get("state") != "stopped"]


@contextlib.contextmanager
def flocked(lock=GATE_LOCK):
    """Hold an exclusive flock on `lock` (the lock `flock -x` takes) for the block."""
    lock = Path(lock)
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDONLY | os.O_CREAT | os.O_NOCTTY, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextlib.contextmanager
def machine_slot(session, request_id, lock=GATE_LOCK, machines=machines_up, poll=MACHINE_POLL, sleep=time.sleep):
    """Hold an exclusive flock on `lock` and wait while MAX_MACHINES or more machines run; yield the names of those that
    run, or None when the list cannot be read. The lock is released when the block ends."""
    with flocked(lock):
        waited = False
        while True:
            names = machines()
            if names is None or len(names) < MAX_MACHINES:
                break
            if not waited:
                log(session, f"gate request {request_id} waits: {len(names)} machines run ({', '.join(sorted(names))}), "
                             f"a gate starts only while fewer than {MAX_MACHINES} do")
                waited = True
            sleep(poll)
        if waited and names is not None:
            log(session, f"gate request {request_id} stops waiting: {len(names)} machines run")
        yield names


def wait_until_up(proc, machines, deadline, poll=MACHINE_POLL, sleep=time.sleep, clock=time.monotonic):
    """Return True once a machine named `core-<proc's pid>-*` is listed as not stopped, False when proc exits or `clock`
    passes `deadline` first."""
    prefix = f"core-{proc.pid}-"
    while proc.poll() is None and clock() < deadline:
        if any(name.startswith(prefix) for name in machines() or ()):
            return True
        sleep(poll)
    return False


def make_core_gate(session, image, command=None, timeout=GATE_TIMEOUT, game_dir=None, lock=GATE_LOCK, machines=machines_up,
                   poll=MACHINE_POLL):
    """Return a gate that runs coregate on a core and its module and lets only its result.json cross.

    `command` is the argv prefix of the judge (default: this interpreter and tools/coregate.py). It runs as
    `command CORE --module MODULE --sandbox IMAGE --out DIR` in SESSION/gate/ID/ on the host. With `game_dir` it also
    gets `--game-dir GAME_DIR` (the raster group; the core gate mounts it read-only in its own machine for the run).
    It starts under `lock` only while fewer than MAX_MACHINES of `machines()` run, and the lock is held until the gate's
    machine is up (see the module text).
    """
    prefix = list(command) if command else [sys.executable, str(COREGATE)]
    extra = ["--game-dir", str(game_dir)] if game_dir else []

    def gate(core, wasm, request_id, fast=False):
        work = Path(session) / "gate" / request_id
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        core_path = work / "core"
        core_path.write_bytes(core)
        core_path.chmod(0o755)
        module = work / "module.wasm"
        module.write_bytes(wasm)
        out = work / "out"
        out.mkdir()
        argv = [*prefix, str(core_path), "--module", str(module), "--sandbox", str(image), "--out", str(out), *extra, *(["--fast"] if fast else [])]
        with open(work / "gate.log", "w") as gate_log:
            with machine_slot(session, request_id, lock, machines, poll) as running:
                if running is None:
                    log(session, f"gate request {request_id}: {NO_MACHINE_LIST}")
                    return {"gate": "coregate", "id": request_id, "error": NO_MACHINE_LIST}
                log(session, f"gate request {request_id} starts its machine beside {len(running)} running")
                proc = subprocess.Popen(argv, cwd=work, stdout=gate_log, stderr=subprocess.STDOUT)
                deadline = time.monotonic() + timeout
                wait_until_up(proc, machines, min(deadline, time.monotonic() + MACHINE_UP_TIMEOUT), poll)
            try:
                proc.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                return {"gate": "coregate", "id": request_id, "error": f"the gate timed out after {timeout}s"}
        return filter_result(out / "result.json", request_id, proc.returncode, "coregate")

    return gate


def make_presentation_gate(session, command=None, timeout=GATE_TIMEOUT, game_dir=None):
    """Return a gate that runs presentationgate on a presentation module and lets only its filtered result.json cross.

    `command` is the argv prefix of the judge (default: this interpreter and tools/presentationgate.py). It runs as
    `command --check --module MODULE --out DIR [--tier]` in SESSION/gate/ID/ on the host, with `--game-dir GAME_DIR` when set.
    """
    prefix = list(command) if command else [sys.executable, str(PRESENTATIONGATE)]
    extra = ["--game-dir", str(game_dir)] if game_dir else []

    def gate(wasm, mode, request_id):
        work = Path(session) / "gate" / request_id
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        module = work / "module.wasm"
        module.write_bytes(wasm)
        out = work / "out"
        out.mkdir()
        try:
            run = subprocess.run(
                [*prefix, "--check", "--module", str(module), "--out", str(out), *(["--tier"] if mode == "tier" else []), *extra],
                cwd=work, capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {"gate": "presentationgate", "id": request_id, "error": f"the gate timed out after {timeout}s", "reason": "host-timeout"}
        (work / "gate.log").write_text(run.stdout + run.stderr)
        return presentation_result(filter_result(out / "result.json", request_id, run.returncode, "presentationgate", PRESENTATION_REASONS), request_id)

    return gate


def first_difference(value):
    """Return the fixed form of a scope's first difference (scenario, frame, tick, scope, item), or None when it is not one."""
    if not isinstance(value, dict):
        return None
    scenario, scope, item = value.get("scenario"), value.get("scope"), value.get("item")
    if not (isinstance(scenario, str) and SCENARIO_RE.fullmatch(scenario) and scope in PRESENTATION_SCOPES
            and isinstance(item, str) and ITEM_RE.fullmatch(item)):
        return None
    numbers = {}
    for key in ("frame", "tick"):
        number = value.get(key)
        if number is not None and not (type(number) is int and 0 <= number < 2**31):
            return None
        numbers[key] = number
    return {"scenario": scenario, "frame": numbers["frame"], "tick": numbers["tick"], "scope": scope, "item": item}


def scope_differences(value, scope, first):
    """Return the fixed form of a differing scope's list, each scenario's first difference in name order and `first` the
    first of them, or None when it is not one."""
    if not isinstance(value, list):
        return None
    kept = [first_difference(entry) for entry in value]
    if not kept or any(entry is None or entry["scope"] != scope for entry in kept) or kept[0] != first:
        return None
    names = [entry["scenario"] for entry in kept]
    return kept if all(a < b for a, b in zip(names, names[1:])) else None


def presentation_result(result, request_id):
    """Cut a presentation gate's result to the verdict, each scope's `equal` or first difference, each differing scenario's
    first difference per scope, and a refusal line.

    Anything else in it, the stored values a difference came from included, is dropped; a result of another form is an error."""
    if "error" in result:
        return result
    bad = {"gate": "presentationgate", "id": request_id, "error": "the gate stopped with an error", "reason": "unknown"}
    verdict = result.get("verdict")
    if verdict not in PRESENTATION_VERDICTS:
        return bad
    kept = {"gate": "presentationgate", "id": request_id, "verdict": verdict}
    if verdict == "refused":
        refusal = result.get("refusal")
        if not (isinstance(refusal, str) and presentationrefusal.canonical(refusal) == refusal):
            refusal = "the module was refused"
        kept["refusal"] = refusal
        scenario = result.get("scenario")
        if isinstance(scenario, str) and SCENARIO_RE.fullmatch(scenario) and (SCENARIOS / f"{scenario}.txt").is_file():
            kept["scenario"] = scenario
        return kept
    scopes = result.get("scopes")
    if not isinstance(scopes, dict):
        return bad
    kept["scopes"] = {}
    for scope in PRESENTATION_SCOPES:
        if scope not in scopes:
            continue
        value = scopes[scope]
        if value != "equal":
            value = first_difference(value)
            if value is None:
                return bad
        kept["scopes"][scope] = value
    differing = {scope: value for scope, value in kept["scopes"].items() if value != "equal"}
    differences = result.get("differences", {})
    if not isinstance(differences, dict) or differences.keys() != differing.keys():
        return bad
    if differing:
        kept["differences"] = {scope: scope_differences(differences[scope], scope, first) for scope, first in differing.items()}
        if None in kept["differences"].values():
            return bad
    failed = result.get("failed", [])
    if not isinstance(failed, list):
        return bad
    if failed:
        kept["failed"] = []
    for entry in failed:
        if not (isinstance(entry, dict) and isinstance(entry.get("scenario"), str) and SCENARIO_RE.fullmatch(entry["scenario"])):
            return bad
        error = entry.get("error")
        kept["failed"].append({"scenario": entry["scenario"],
                               "error": error if isinstance(error, str) and any(f.fullmatch(error) for f in FAILED_FORMS) else FAILED_TEXT})
    if (verdict == "equal") != (all(v == "equal" for v in kept["scopes"].values()) and not failed):
        return bad
    return kept


def filter_result(path, request_id, code, gate="oraclegate", reasons=HOST_REASONS):
    """Return the parsed result.json at path (and nothing else of the gate's output), or an error result."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RESULT:
            raise ValueError("not a regular file or too large")
        result = json.loads(Path(path).read_text())
        if not isinstance(result, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return {"gate": gate, "id": request_id, "error": f"the gate wrote no usable result (exit {code})"}
    if "error" in result:
        reason = result.get("reason") if result.get("reason") in reasons else "unknown"
        return {"gate": gate, "id": request_id, "error": reasons.get(reason, "the gate stopped with an error"), "reason": reason}
    if gate == "oraclegate" and result.get("verdict") == "refused":
        result = oracle_refusal(result)
    return {**result, "gate": gate, "id": request_id}


def oracle_refusal(result):
    """Cut a refused oraclegate result's refusal to what may cross: check-module's problems, or a loader refusal's reason and
    class with the broker's own fixed sentence for them. No text of the loader's message crosses."""
    kept = {k: result[k] for k in REFUSED_KEYS if k in result}
    message = result.get("message")
    if result.get("stage") == "check-module" and isinstance(message, str):
        return {**kept, "stage": "check-module", "message": message[:CHECK_MODULE_LIMIT]}
    reason, cls = result.get("reason"), result.get("class")
    if isinstance(reason, str) and reason in REFUSAL_CLASSES and isinstance(cls, str) and cls in REFUSAL_CLASSES[reason]:
        return {**kept, "stage": "load", "reason": reason, "class": cls, "message": REFUSAL_TEXT[reason].format(cls)}
    return {**kept, "stage": "load", "reason": "unknown", "message": "the module was refused"}


def gate_kit(session):
    """Return the data kit version the launcher recorded in SESSION/launch.json (what a gate verdict judged), or None when it recorded none."""
    try:
        kit = json.loads((Path(session) / "launch.json").read_text()).get("kit")
    except (OSError, ValueError, AttributeError):
        return None
    return kit if isinstance(kit, dict) else None


def write_result(inbox, request_id, result):
    inbox = Path(inbox)
    tmp = inbox / f".{request_id}.tmp"
    tmp.write_text(json.dumps(result, sort_keys=True) + "\n")
    os.replace(tmp, inbox / f"{request_id}.json")


def write_push_refusals(inbox, refused):
    write_result(inbox, "push", {"refused": [refused[ref] for ref in sorted(refused)]})


def no_gate(first, second, request_id, fast=False):
    """Answer a gate request in a session that may not submit."""
    return {"gate": "none", "id": request_id, "error": NO_GATE}


def process_mailbox(session, gate=None, core_gate=None, presentation_gate=None):
    """Answer every ready request that has no result yet; return the ids answered."""
    session = Path(session)
    answered = []
    gate = gate or make_gate(session)
    presentation_gate = presentation_gate or make_presentation_gate(session)
    outbox_fd = open_outbox(session)
    try:
        for request_id in sorted(os.listdir(outbox_fd)):
            if ID_RE.match(request_id) and (session / "inbox" / f"{request_id}.json").exists():
                continue
            try:
                request = read_request(outbox_fd, request_id)
                if request is None:
                    continue
                kind, first, second, fast = request
                options = {"fast": True} if fast else {}
                if kind == "core":
                    result = core_gate(first, second, request_id, **options) if core_gate else {
                        "gate": "coregate", "id": request_id, "error": CORE_NOT_CONFIGURED,
                    }
                    detail = "core" + (" fast" if fast else "")
                elif kind == "presentation":
                    result = presentation_gate(first, second, request_id)
                    detail = f"presentation {second}"
                else:
                    result = gate(first, second, request_id, **options)
                    detail = f"subsystem {second}" + (" fast" if fast else "")
            except (ValueError, OSError) as err:
                result = {"gate": "oraclegate", "id": request_id, "error": str(err)}
                log(session, f"gate request {request_id!r} refused: {err}")
                if not ID_RE.match(request_id):
                    continue
            else:
                log(session, f"gate request {request_id} {detail} answered")
            kit = gate_kit(session)
            write_result(session / "inbox", request_id, {**result, "kit": kit} if kit else result)
            answered.append(request_id)
    finally:
        os.close(outbox_fd)
    return answered


def one_pass(session, push=None, gate=None, core_gate=None, review=False, presentation_gate=None):
    """Sync the bundle (and the review when `review`), push when `push` (a dict of push_branches options) is given, answer the mailbox."""
    sync_refs(session)
    if review:
        take_review(session)
    if push:
        push_branches(session, **push)
    return process_mailbox(session, gate, core_gate, presentation_gate)


def serve(session, interval, push=None, gate=None, core_gate=None, review=False, presentation_gate=None):
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    log(session, "broker started")
    while not stop:
        one_pass(session, push, gate, core_gate, review, presentation_gate)
        time.sleep(interval)
    one_pass(session, push, gate, core_gate, review, presentation_gate)
    log(session, "broker stopped")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("serve", "once"))
    ap.add_argument("--session", required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--btm-token-file", default=str(DEFAULT_TOKEN_FILE), help="file holding the btm token, read when pushing")
    ap.add_argument("--btm-remote", default=f"https://github.com/{DEFAULT_REPO}.git", help="push URL of the clean-room repository")
    ap.add_argument("--btm-repo", default=DEFAULT_REPO, help="OWNER/NAME for pull requests")
    ap.add_argument("--api-base", default=DEFAULT_API)
    ap.add_argument("--no-push", action="store_true", help="do not push branches or open pull requests")
    ap.add_argument("--review", action="store_true", help="code review session: take outbox/review.md, push nothing, answer every gate request with an error")
    ap.add_argument("--gate-timeout", type=int, default=GATE_TIMEOUT)
    ap.add_argument("--game-dir", default=None, help="game directory for the real gate (default: oraclegate looks in Steam/GOG places)")
    ap.add_argument("--core-image", default=None, help="clean-room .smolmachine the core gate runs cores in (default: core requests are refused)")
    args = ap.parse_args(argv)
    prepare(args.session)
    push = None if args.no_push or args.review else {
        "token_file": args.btm_token_file, "remote": args.btm_remote, "repo": args.btm_repo, "api_base": args.api_base,
    }
    if args.review:
        gate = core_gate = presentation_gate = no_gate
    else:
        presentation_gate = make_presentation_gate(args.session, timeout=args.gate_timeout, game_dir=args.game_dir)
        gate = make_gate(args.session, timeout=args.gate_timeout, game_dir=args.game_dir)
        core_gate = make_core_gate(args.session, args.core_image, timeout=args.gate_timeout, game_dir=args.game_dir) if args.core_image else None
    if args.cmd == "once":
        print(json.dumps(one_pass(args.session, push, gate, core_gate, args.review, presentation_gate)))
        return 0
    return serve(args.session, args.interval, push, gate, core_gate, args.review, presentation_gate)


if __name__ == "__main__":
    sys.exit(main())
