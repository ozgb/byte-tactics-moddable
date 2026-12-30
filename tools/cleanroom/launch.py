"""Start a clean-room session VM: exact mounts, no network device, canary checks, then the agent.

    uv run tools/cleanroom/launch.py --tree DIR --datakit DIR --image FILE.smolmachine \\
        [--session DIR] [--credential-file FILE] [--credential-kind oauth|api-key] [--game-dir DIR] [--keep]
        [--review | --review-report FILE] [--nanolathe DIR] -- COMMAND [ARG ...]

The VM has no network device. Its only way out is a Unix socket to proxy.py on the host. It sees the
clean-room tree (read-write at /work), the data kit (read-only at /data), the mailbox directories
/srv/outbox (read-write) and /srv/inbox (read-only) and the proxy socket /srv/proxy.sock. broker.py
runs beside it: it reads a git bundle and the gate requests from the outbox as data.

--review starts a code review session: /work is mounted read-only, the broker pushes nothing and runs no gate, and
the reviewer's report crosses as SESSION/review.md (broker.py, "Review hand-over"). --review-report
R/review.md hands the report review session R took to the next implementer session as
/srv/inbox/review.md, byte for byte; a file whose sha256 is not R/review.state is refused. That check
catches a mistaken edit, not a forgery: R's files are plain files on the host.

--nanolathe DIR (a port session of #1700) adds the pinned Nanolathe files at /data/third_party/nanolathe/, read-only. DIR is a
git checkout of nanolathe-gg/nanolathe at NANOLATHE_PIN; only the paths NANOLATHE_FILES lists are exposed, each checked against
its blob at that commit. The VM's /data is then not the data kit itself but SESSION/data, a derived directory that holds the
kit and those files (a read-only mount can't hold a nested mount, and the kit is not written to).

Machine count: the session's machine (`cr-<pid>`) is created and started under `flock -x /tmp/claude-1001/sandbox-gate.lock`,
the lock a session's gate request and an outside read-only gate take (broker.py, "Machine count"). Under it the launcher
counts the machines `smolvm machine ls --json` lists in a state other than `stopped`, waits while one of them is a core gate's
(`core-*`), saying so once, and releases the lock once its own machine is listed as not stopped, so no gate can start
between the count and that listing. The caller still holds `/tmp/claude-1001/sandbox.lock` around the whole session.

Before the VM starts the launcher writes SESSION/launch.json: the image's path and sha256 and the directory mounted at
/data, which `headbuild.py --core --session SESSION` builds a head's core with.

After the session the proxy log is checked against the allowlist, and the result is written to
SESSION/check-log.txt, ending `check-log: pass` or `check-log: fail`; a failure makes the exit status 5
when the agent's was 0.

Refusals, each exit status 2 before any VM exists: a data kit whose MANIFEST.json version (interfaces and reference_traces tags)
this checkout does not carry, or whose reference/ differs from the traces tag or whose coregate.py and corecases/ differ from the
interfaces tag (the broker gates with this checkout's files, so a session would be judged on other vectors than its kit); a missing
build/modern gate binary (the message names the builds to run); a mount that is, contains or sits inside this
repository (except under build/scratch), another worktree of it, ~/.claude*, $CLAUDE_CONFIG_DIR, ~/.ta, ~/.ssh,
~/.config/gh, ~/.config/bt-cleanroom, ~/.gnupg or ~/source/repos; a tree without its own .git, or one whose git config names
byte-tactics; overlapping mounts, the session directory included; a session directory that is, contains or sits
inside this repository or ~/.claude* and the like; a file of the canary manifest in a mount or the
session directory; --nanolathe with --review, or a DIR that is not a checkout at the pin, lacks or has a changed or symlinked
allowed file, or overlaps the mounts or the places above; a kit that already has third_party; an allowlist that
names GitHub or similar hosts or an IP literal; a credential file that is missing, empty or readable by anyone but its owner,
or whose value equals a credential the host's Claude Code uses (ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN in the
launcher's environment, or the token in ~/.claude/.credentials.json or $CLAUDE_CONFIG_DIR/.credentials.json); an API key variable not named ANTHROPIC_*; a machine list that cannot be read. The
credential reaches the agent command as CLAUDE_CODE_OAUTH_TOKEN (oauth) or ANTHROPIC_API_KEY (api-key), by --secret-env. The
canary checks then run inside the VM, and a failing check stops the session before the agent starts.
The canary directory is deleted from the VM before the agent starts, and the launch fails if it is
still there.
"""

import argparse
import contextlib
import fnmatch
import hashlib
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import broker
import manifest as mf
import proxy as px

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SMOLVM = Path.home() / ".local" / "bin" / "smolvm"
DENIED_HOST_SUFFIXES = (
    "github.com",
    "githubusercontent.com",
    "githubassets.com",
    "github.io",
    "ghcr.io",
    "gitlab.com",
    "bitbucket.org",
)
HOME_FORBIDDEN = (".ta", ".ssh", ".config/gh", ".config/bt-cleanroom", ".gnupg", "source/repos")
DEFAULT_CREDENTIAL = Path.home() / ".config" / "bt-cleanroom" / "anthropic-impl-key"
CREDENTIAL_VARS = {"oauth": "CLAUDE_CODE_OAUTH_TOKEN", "api-key": "ANTHROPIC_API_KEY"}
HOST_CLAUDE_VARS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
SECRET_HOST_VAR = "BT_CLEANROOM_CREDENTIAL"
GUEST_SCRIPTS = ("canary.py", "manifest.py")
GUEST_HOME = "/home/agent"
CANARY_DIR = "/opt/canary"
FORBIDDEN_FLAGS = ("--net", "--ssh-agent", "--allow-system-mounts", "--allow-host-loopback", "--docker-config", "--nested")
EXIT_REFUSED = 2
KIT_TAGS = {"interfaces": ("tools/coregate.py", "tools/corecases/"), "reference_traces": ("reference/",)}
NANOLATHE_PIN = "9e8daaf1bc9429d55157a7f5abf2a1e35ecd5e46"
NANOLATHE_GUEST = "third_party/nanolathe"
NANOLATHE_RESEARCH = ("README", "hpi", "tdf", "fbi", "cob", "gaf", "3do", "tnt", "ota", "pcx", "pal", "fnt", "gui", "wav")
NANOLATHE_FILES = (
    "LICENSE",
    "NOTICE.md",
    "docs/PUBLICATION.md",
    "internal/cob/load.go",
    "internal/cob/load_test.go",
    *(f"research/formats/{n}.md" for n in NANOLATHE_RESEARCH),
)
NANOLATHE_TREES = ("vfs/",)
NANOLATHE_GLOBS = ("formats/*.go",)


class Refusal(Exception):
    pass


def inside(path, parent):
    return path == parent or parent in path.parents


def repo_roots(repo=REPO):
    """Return the roots of every worktree of the repository."""
    roots = {repo}
    result = subprocess.run(["git", "-C", str(repo), "worktree", "list", "--porcelain"], capture_output=True, text=True)
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            roots.add(Path(line[9:]).resolve())
    return sorted(roots)


def claude_config_dir(environ):
    """Return the resolved CLAUDE_CONFIG_DIR of the environment, or None when it is unset or empty."""
    value = environ.get("CLAUDE_CONFIG_DIR")
    return Path(value).expanduser().resolve() if value else None


def forbidden_paths(home, config_dir=None):
    """Return the paths that a mount may not overlap: under the home directory, and the Claude config directory when given."""
    paths = [home / p for p in HOME_FORBIDDEN]
    paths.extend(sorted(home.glob(".claude*")))
    if config_dir is not None:
        paths.append(config_dir)
    return paths


def check_mount(path, role, roots, home, must_exist=True, config_dir=None):
    """Return the resolved mount path, or raise Refusal. A path that does not exist yet passes when must_exist is False."""
    path = Path(path)
    if path.exists() or must_exist:
        if not path.is_dir():
            raise Refusal(f"{role} {path} is not a directory")
    path = path.resolve()
    for root in roots:
        if inside(root, path):
            raise Refusal(f"{role} {path} contains {root}")
    holders = [r for r in roots if inside(path, r)]
    if holders:
        innermost = max(holders, key=lambda r: len(r.parts))
        scratch = innermost / "build" / "scratch"
        if path == scratch or not inside(path, scratch):
            raise Refusal(f"{role} {path} is inside {innermost}, outside build/scratch")
    for bad in forbidden_paths(home, config_dir):
        if inside(path, bad) or inside(bad, path):
            raise Refusal(f"{role} {path} overlaps {bad}")
    return path


def check_tree(path):
    git = path / ".git"
    if not git.exists():
        raise Refusal(f"tree {path} has no .git of its own")
    config = git / "config" if git.is_dir() else None
    if config is None:
        raise Refusal(f"tree {path} has a .git file, not a directory: a worktree points outside the mount")
    text = config.read_text(errors="replace").lower() if config.exists() else ""
    for needle in ("byte-tactics", "hectorbailey", "ozgb/byte"):
        if needle in text:
            raise Refusal(f"tree {path} git config names {needle}")


def check_disjoint(*named):
    """Raise Refusal when any two of the (role, path) pairs overlap."""
    for i, (role_a, a) in enumerate(named):
        for role_b, b in named[i + 1:]:
            if inside(a, b) or inside(b, a):
                raise Refusal(f"{role_a} {a} and {role_b} {b} overlap")


def check_allowlist_text(text):
    allowed = px.parse_allowlist(text)
    if not allowed:
        raise Refusal("the allowlist is empty")
    for host, port in sorted(allowed):
        if px.is_ip_literal(host):
            raise Refusal(f"the allowlist names an IP literal: {host}")
        for suffix in DENIED_HOST_SUFFIXES:
            if host == suffix or host.endswith("." + suffix):
                raise Refusal(f"the allowlist names a forbidden host: {host}")
    return allowed


def check_api_key_env(name):
    if name is not None and not name.startswith("ANTHROPIC_"):
        raise Refusal(f"--api-key-env {name} is not an ANTHROPIC_* variable")


def default_host_credentials():
    return Path.home() / ".claude" / ".credentials.json"


def host_claude_tokens(environ, credentials_file=None):
    """Return the credentials the host's Claude Code uses: the two variables and the stored OAuth access token of ~/.claude and of $CLAUDE_CONFIG_DIR."""
    tokens = {environ[v] for v in HOST_CLAUDE_VARS if environ.get(v)}
    files = [Path(credentials_file) if credentials_file else default_host_credentials()]
    config_dir = claude_config_dir(environ)
    if config_dir is not None:
        files.append(config_dir / ".credentials.json")
    for file in files:
        try:
            stored = json.loads(file.read_text())["claudeAiOauth"]["accessToken"]
            if isinstance(stored, str) and stored:
                tokens.add(stored)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return tokens


def read_credential(path, kind, environ, credentials_file):
    """Return (guest variable name, value) for the credential file, or raise Refusal."""
    if kind not in CREDENTIAL_VARS:
        raise Refusal(f"--credential-kind {kind} is not oauth or api-key")
    path = Path(path)
    try:
        info = path.stat()
    except OSError as err:
        raise Refusal(f"credential file {path} is missing: {err.strerror}") from err
    if not path.is_file():
        raise Refusal(f"credential file {path} is not a regular file")
    if info.st_mode & 0o077:
        raise Refusal(f"credential file {path} is readable by group or others (mode {info.st_mode & 0o777:o}): chmod 600 it")
    if info.st_uid != os.getuid():
        raise Refusal(f"credential file {path} is not owned by you")
    value = path.read_text().strip()
    if not value:
        raise Refusal(f"credential file {path} is empty")
    if value in host_claude_tokens(environ, credentials_file):
        raise Refusal(f"credential file {path} holds a credential the host's Claude Code uses: make a separate one")
    return CREDENTIAL_VARS[kind], value


def nanolathe_wanted(path):
    """Return True when a path of the Nanolathe repository is one the port session may read."""
    if path in NANOLATHE_FILES or any(path.startswith(t) for t in NANOLATHE_TREES):
        return True
    return any(fnmatch.fnmatchcase(path, g) and path.count("/") == g.count("/") for g in NANOLATHE_GLOBS)


def git_out(directory, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(directory), *args], capture_output=True, env=env)
    if result.returncode:
        raise Refusal(f"nanolathe {directory}: git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def nanolathe_blobs(directory, pin=None):
    """Return {path: blob sha} of the allowed files at the pinned commit of the checkout, or raise Refusal."""
    directory = Path(directory)
    pin = pin or NANOLATHE_PIN
    if not (directory / ".git").exists():
        raise Refusal(f"nanolathe {directory} is not a git checkout of its own")
    if Path(git_out(directory, "rev-parse", "--show-toplevel").decode().strip()).resolve() != directory.resolve():
        raise Refusal(f"nanolathe {directory} is not the top of its git checkout")
    head = git_out(directory, "rev-parse", "HEAD").decode().strip()
    if head != pin:
        raise Refusal(f"nanolathe {directory} is at {head}, not the pinned commit {pin}")
    blobs = {}
    for entry in git_out(directory, "ls-tree", "-r", "-z", "--full-tree", pin).split(b"\0"):
        if not entry:
            continue
        try:
            meta, _, name = entry.decode().partition("\t")
        except UnicodeDecodeError:
            raw = entry.partition(b"\t")[2]
            raise Refusal(f"nanolathe {directory}: a path of the pinned commit is not UTF-8: {raw!r}") from None
        mode, kind, sha = meta.split()
        if not nanolathe_wanted(name):
            continue
        if any(part in ("", ".", "..", ".git") for part in name.split("/")):
            raise Refusal(f"nanolathe {directory}: the path {name!r} has an empty, . , .. or .git component")
        if mode not in ("100644", "100755") or kind != "blob":
            raise Refusal(f"nanolathe {name} is not a regular file at the pinned commit (mode {mode})")
        blobs[name] = sha
    missing = [f for f in NANOLATHE_FILES if f not in blobs]
    for tree in NANOLATHE_TREES:
        if not any(p.startswith(tree) for p in blobs):
            missing.append(tree)
    for glob in NANOLATHE_GLOBS:
        if not any(fnmatch.fnmatchcase(p, glob) and p.count("/") == glob.count("/") for p in blobs):
            missing.append(glob)
    if missing:
        raise Refusal(f"nanolathe {directory}: the pinned commit lacks {missing}")
    return blobs


def read_nanolathe_file(directory, rel):
    """Return the bytes of directory/rel, opened without following any symlink, or raise Refusal."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        parts = rel.split("/")
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        raise Refusal(f"nanolathe {rel} is missing from {directory}") from None
    except OSError as err:
        raise Refusal(f"nanolathe {rel} is a symlink or leads outside {directory}: {err.strerror}") from err
    finally:
        os.close(fd)
    with os.fdopen(file_fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise Refusal(f"nanolathe {rel} is not a regular file")
        return handle.read()


def git_blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def build_data_dir(datakit, nanolathe, out, pin=None):
    """Make out a copy of the data kit plus the allowed Nanolathe files at third_party/nanolathe, or raise Refusal.

    Every file is read once, checked against its blob at the pinned commit and written from the bytes read.
    """
    datakit, nanolathe, out = Path(datakit), Path(nanolathe), Path(out)
    if os.path.lexists(datakit / "third_party"):
        raise Refusal(f"data kit {datakit} already has a third_party")
    blobs = nanolathe_blobs(nanolathe, pin or NANOLATHE_PIN)
    contents = {}
    for rel, sha in sorted(blobs.items()):
        data = read_nanolathe_file(nanolathe, rel)
        if git_blob_sha(data) != sha:
            raise Refusal(f"nanolathe {rel} differs from the pinned commit")
        contents[rel] = data
    if out.is_symlink():
        raise Refusal(f"{out} is a symlink")
    if out.exists():
        for directory, _, _ in os.walk(out):
            os.chmod(directory, 0o755)
        shutil.rmtree(out)

    def link_or_copy(src, dst):
        try:
            os.link(src, dst, follow_symlinks=False)
        except OSError:
            shutil.copy2(src, dst, follow_symlinks=False)

    shutil.copytree(datakit, out, symlinks=True, copy_function=link_or_copy)
    root = (out / NANOLATHE_GUEST).resolve()
    for rel, data in contents.items():
        target = out / NANOLATHE_GUEST / rel
        if not inside(Path(os.path.abspath(target)), root) or not inside(target.parent.resolve(), root):
            raise Refusal(f"nanolathe {rel} would land outside {root}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o444)
    for directory in sorted({p for rel in contents for p in (out / NANOLATHE_GUEST / rel).parents if inside(p, root.parent)}):
        directory.chmod(0o555)
    return out


def check_scan_clean(manifest, *roots):
    for root in roots:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mf.scan(manifest, [str(root)], mf.DEFAULT_MAX)
        if code:
            raise Refusal(f"{root} holds a file of the canary manifest:\n{out.getvalue().strip()}")


def create_argv(name, image, tree, datakit, session, sock, cpus=4, mem=4096, work_read_only=False):
    """Return the `smolvm machine create` argv for a session, with exactly the allowed mounts."""
    return [
        str(SMOLVM), "machine", "create", "--name", name, "--from", str(image),
        "--cpus", str(cpus), "--mem", str(mem),
        "-v", f"{tree}:/work:ro" if work_read_only else f"{tree}:/work",
        "-v", f"{datakit}:/data:ro",
        "-v", f"{session}/outbox:/srv/outbox",
        "-v", f"{session}/inbox:/srv/inbox:ro",
        "--mount-socket", f"{sock}:/srv/proxy.sock",
    ]


def check_argv(argv):
    """Raise Refusal unless a create argv has no network or credential flag and only the expected mounts."""
    for flag in FORBIDDEN_FLAGS:
        if flag in argv:
            raise Refusal(f"forbidden flag {flag}")
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a in ("-v", "--volume")]
    guests = sorted(m.split(":")[1] for m in mounts)
    if guests != ["/data", "/srv/inbox", "/srv/outbox", "/work"]:
        raise Refusal(f"unexpected mounts: {guests}")
    if not any(m.endswith(":ro") and m.split(":")[1] == "/data" for m in mounts):
        raise Refusal("the /data mount is not read-only")
    if argv.count("--mount-socket") != 1:
        raise Refusal("expected exactly one socket mount")


def run(cmd, **kw):
    return subprocess.run(cmd, text=True, **kw)


def exec_in(name, command, user=None, env=(), secret_env=(), detach=False):
    argv = [str(SMOLVM), "machine", "exec", "--name", name]
    if user:
        argv += ["--user", user]
    for e in env:
        argv += ["-e", e]
    for s in secret_env:
        argv += ["--secret-env", s]
    if detach:
        argv += ["--detach"]
    return argv + ["--"] + list(command)


def machine_has_network(name):
    out = subprocess.run([str(SMOLVM), "machine", "ls", "--json"], capture_output=True, text=True).stdout
    return any(m.get("name") == name and m.get("network") for m in json.loads(out))


def drop_network(name):
    """Turn off the network a packed machine may carry, and raise Refusal if it is still on."""
    run([str(SMOLVM), "machine", "update", "--name", name, "--no-net"], capture_output=True)
    if machine_has_network(name):
        raise Refusal(f"machine {name} still has a network after --no-net")


def gates_up(names):
    """Return the core gate machines (`core-*`) among the machine names, sorted."""
    return sorted(n for n in names if n.startswith("core-"))


def start_machine(name, create, on_created=lambda: None, lock=None, machines=None, runner=None, network_off=None,
                  poll=broker.MACHINE_POLL, sleep=time.sleep, clock=time.monotonic, timeout=broker.MACHINE_UP_TIMEOUT,
                  out=None):
    """Create (argv `create`) and start machine `name` under an exclusive flock on `lock`: count the machines, wait while
    a core gate's machine is not stopped, and keep the lock until `name` is listed as not stopped.

    Raise Refusal when the machine list cannot be read before the machine exists, and RuntimeError when the machine
    fails to come up; `on_created` is called once the machine exists. Unset arguments are broker.GATE_LOCK,
    broker.machines_up, run, drop_network and stdout, looked up at the call.
    """
    lock = lock or broker.GATE_LOCK
    machines = machines or broker.machines_up
    runner = runner or run
    network_off = network_off or drop_network
    out = out or sys.stdout
    with broker.flocked(lock):
        waited = False
        while True:
            names = machines()
            if names is None:
                raise Refusal(broker.NO_MACHINE_LIST)
            gates = gates_up(names)
            if not gates:
                break
            if not waited:
                print(f"launch: waits: {len(names)} machines run ({', '.join(sorted(names))}), a session starts only "
                      f"while no core gate machine does", file=out, flush=True)
                waited = True
            sleep(poll)
        print(f"launch: starts {name} beside {len(names)} machines running", file=out, flush=True)
        if runner(create).returncode:
            raise RuntimeError("machine create failed")
        on_created()
        network_off(name)
        if runner([str(SMOLVM), "machine", "start", "--name", name]).returncode:
            raise RuntimeError("machine start failed")
        deadline = clock() + timeout
        while name not in (machines() or ()):
            if clock() >= deadline:
                raise RuntimeError(f"machine {name} is not listed as running {timeout}s after its start")
            sleep(poll)


def wait_for(path, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.1)
    return False


def host_paths(roots, home, config_dir=None):
    paths = [str(p) for p in (home, home / ".claude", home / ".claude.json", home / ".ta", home / ".ssh", home / ".config" / "bt-cleanroom", home / "work")]
    paths += [str(home / "source" / "repos" / n) for n in ("byte-tactics", "byte-tactics-moddable")]
    paths += [str(r) for r in roots]
    if config_dir is not None:
        paths.append(str(config_dir))
    return sorted(set(paths))


def guest_env(proxy_url="http://127.0.0.1:3128"):
    return [
        f"HOME={GUEST_HOME}",
        f"HTTPS_PROXY={proxy_url}",
        f"https_proxy={proxy_url}",
        f"HTTP_PROXY={proxy_url}",
        "NO_PROXY=127.0.0.1,localhost",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
        "DISABLE_AUTOUPDATER=1",
        "GIT_CONFIG_NOSYSTEM=1",
        "CARGO_HOME=/home/agent/.cargo",
        "CARGO_NET_GIT_FETCH_WITH_CLI=false",
    ]


def record_launch(session, image, data_mount, kit=None):
    """Write SESSION/launch.json: the image, the /data directory (which headbuild.py --core builds a head's core with) and the kit version the gate judges."""
    digest = hashlib.sha256()
    with open(image, "rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            digest.update(piece)
    record = {"image": str(image), "sha256": digest.hexdigest(), "datakit": str(data_mount)}
    if kit:
        record["kit"] = kit
    (Path(session) / "launch.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def prepare_guest(name, uid, gid):
    script = (
        f"mkdir -p {GUEST_HOME} && chown {uid}:{gid} {GUEST_HOME} && "
        f"echo 'agent:x:{uid}:{gid}::{GUEST_HOME}:/bin/sh' >> /etc/passwd && "
        f"printf '[user]\\n\\tname = Implementer\\n\\temail = implementer@cleanroom.invalid\\n"
        f"[safe]\\n\\tdirectory = *\\n[init]\\n\\tdefaultBranch = main\\n' > {GUEST_HOME}/.gitconfig && "
        f"chown {uid}:{gid} {GUEST_HOME}/.gitconfig && mkdir -p /opt/canary"
    )
    return run(exec_in(name, ["sh", "-c", script]))


def run_canary(name, manifest, sock_guest, roots, home, home_guest=GUEST_HOME, config_dir=None):
    for script in GUEST_SCRIPTS:
        r = run([str(SMOLVM), "machine", "cp", str(HERE / script), f"{name}:/opt/canary/{script}"])
        if r.returncode:
            return r.returncode
    r = run([str(SMOLVM), "machine", "cp", str(manifest), f"{name}:/opt/canary/manifest.txt"])
    if r.returncode:
        return r.returncode
    argv = ["python3", "/opt/canary/canary.py", "--manifest", "/opt/canary/manifest.txt",
            "--proxy-sock", sock_guest, "--home", home_guest]
    for p in host_paths(roots, home, config_dir):
        argv += ["--host-path", p]
    return run(exec_in(name, argv)).returncode


def remove_canary(name, runner=run):
    """Delete the canary directory from the VM and return 0 only when it is gone."""
    runner(exec_in(name, ["rm", "-rf", CANARY_DIR]))
    return runner(exec_in(name, ["test", "!", "-e", CANARY_DIR])).returncode


def broker_argv(session, game_dir=None, core_image=None, review=False):
    """Return the argv that starts broker.py for this session, with --game-dir and --core-image when given.

    A review session's broker takes the report, pushes nothing and runs no gate.
    """
    argv = [sys.executable, str(HERE / "broker.py"), "serve", "--session", str(session)]
    if review:
        return argv + ["--review"]
    if game_dir:
        argv += ["--game-dir", str(game_dir)]
    if core_image:
        argv += ["--core-image", str(core_image)]
    return argv


def broker_env():
    """Return the broker's environment: the gate's Wine prefix is 64-bit whatever the shell says."""
    return {**os.environ, "WINEARCH": "win64"}


def hand_in_review(report, session):
    """Copy a review session's R/review.md into the session inbox as review.md, or raise Refusal.

    The report must match the sha256 in R/review.state, which only a --review broker writes. This catches a
    copy edited by mistake, not a forgery: both files are plain files on the host.
    """
    path = Path(report)
    if path.name != broker.REVIEW_NAME:
        raise Refusal(f"review report {path} is not named {broker.REVIEW_NAME}")
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as err:
        raise Refusal(f"review report {path}: {err}") from err
    try:
        reads = {}
        for name, limit in ((broker.REVIEW_NAME, broker.MAX_REVIEW), (broker.REVIEW_STATE, 1024)):
            try:
                fd, _ = broker.open_regular(name, dir_fd)
                reads[name] = broker.read_limited(fd, limit)
            except FileNotFoundError:
                raise Refusal(f"review report {path}: no {name} in {path.parent}") from None
            except (ValueError, OSError) as err:
                raise Refusal(f"review report {path}: {name}: {err}") from err
    finally:
        os.close(dir_fd)
    data = reads[broker.REVIEW_NAME]
    if hashlib.sha256(data).hexdigest().encode() != reads[broker.REVIEW_STATE].strip():
        raise Refusal(f"review report {path} is not the report its review session's broker took")
    broker.write_bytes_atomic(Path(session) / "inbox", broker.REVIEW_NAME, data)


def record_check_log(session, proxy_log, allow, runner=run):
    """Check the proxy log against the allowlist, write the outcome to SESSION/check-log.txt; return True on a pass."""
    result = runner([sys.executable, str(HERE / "proxy.py"), "--check-log", str(proxy_log), "--allow", str(allow)],
                    capture_output=True)
    verdict = "pass" if result.returncode == 0 else f"fail (exit {result.returncode})"
    (Path(session) / "check-log.txt").write_text(f"{result.stdout}{result.stderr}check-log: {verdict}\n")
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode == 0


def check_host_build(build):
    """Refuse, before the VM starts, when the build the broker gates from lacks the replayer or the wasmtime DLL."""
    for name in ("replay_native_test.exe", "wasmtime_host.dll"):
        if not (build / name).is_file():
            raise Refusal(f"{build / name} does not exist: build the gate binaries in {build.parent.parent} with `cmake --build build/modern`, "
                          "then `RUSTUP_TOOLCHAIN=1.100.1 PATH=/usr/bin:$PATH cmake --build build/modern --target wasm_runtime`")


def check_kit_version(datakit, repo=None):
    """Return the data kit's version ({"interfaces": tag, "reference_traces": tag}), or raise Refusal when the checkout is not the one the kit was cut from.

    The broker runs tools/coregate.py and the reference/ of its own checkout, so the checkout must carry both tags of the kit's
    MANIFEST.json, with reference/ equal to the traces tag (README files aside) and the gate tools equal to the interfaces tag.
    """
    repo = Path(repo or REPO)
    try:
        version = json.loads((Path(datakit) / "MANIFEST.json").read_text()).get("version")
    except (OSError, ValueError, AttributeError) as err:
        raise Refusal(f"data kit {datakit} has no readable MANIFEST.json: {err}") from err
    if not isinstance(version, dict) or not all(isinstance(version.get(k), str) for k in KIT_TAGS):
        raise Refusal(f"data kit {datakit} has no version (an untagged export): the gate cannot say what it judged")

    def run_git(*args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)

    kit = ", ".join(f"{k} {version[k]}" for k in KIT_TAGS)
    for key, paths in KIT_TAGS.items():
        tag = version[key]
        if run_git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}").returncode:
            raise Refusal(f"data kit is {kit}, but the checkout {repo} has no tag {tag}: fetch the tags and launch from a checkout at the kit's commit")
        diff = run_git("diff", "--name-only", f"refs/tags/{tag}", "--", *paths)
        if diff.returncode:
            raise Refusal(f"data kit is {kit}: git diff against {tag} failed in {repo}: {diff.stderr.strip()}")
        changed = [n for n in diff.stdout.splitlines() if not n.endswith(".md")]
        if changed:
            raise Refusal(f"data kit is {kit}, but the checkout {repo} differs from {tag} in {', '.join(changed[:5])}"
                          f"{' and more' if len(changed) > 5 else ''}: the gate would judge other vectors than the session's kit holds")
    return {k: version[k] for k in KIT_TAGS}


def check_options(args):
    if args.nanolathe and args.review:
        raise Refusal("--nanolathe is for an implementer session, not --review")


def start_session(args):
    """Validate, start everything, run the agent; return the agent's exit status."""
    check_options(args)
    home = Path.home()
    roots = repo_roots()
    config_dir = claude_config_dir(os.environ)
    check_api_key_env(args.api_key_env)
    if args.api_key_env:
        guest_var, secret_value = "ANTHROPIC_API_KEY", os.environ.get(args.api_key_env, "")
        if not secret_value:
            raise Refusal(f"--api-key-env {args.api_key_env} is not set")
    else:
        guest_var, secret_value = read_credential(args.credential_file, args.credential_kind, os.environ, args.host_credentials)
    tree = check_mount(args.tree, "tree", roots, home, config_dir=config_dir)
    datakit = check_mount(args.datakit, "data kit", roots, home, config_dir=config_dir)
    check_tree(tree)
    nanolathe = check_mount(args.nanolathe, "nanolathe", roots, home, config_dir=config_dir) if args.nanolathe else None
    allowed_text = Path(args.allow).read_text()
    check_allowlist_text(allowed_text)
    image = Path(args.image).resolve()
    if not image.is_file():
        raise Refusal(f"image {image} does not exist: build it as docs/cleanroom.md says")
    check_host_build(REPO / "build" / "modern")
    kit = check_kit_version(datakit)
    if not SMOLVM.exists():
        raise Refusal(f"{SMOLVM} is not installed")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise Refusal("/dev/kvm is not usable")
    session = check_mount(args.session, "session", roots, home, must_exist=False, config_dir=config_dir)
    session.mkdir(parents=True, exist_ok=True)
    check_disjoint(("tree", tree), ("data kit", datakit), ("session", session), *([("nanolathe", nanolathe)] if nanolathe else []))
    broker.prepare(session)
    if args.review_report:
        hand_in_review(args.review_report, session)
    manifest = session / "manifest.txt"
    mf.build(REPO, manifest, [])
    check_scan_clean(manifest, tree, datakit, session)
    data_mount = datakit
    if nanolathe:
        data_mount = build_data_dir(datakit, nanolathe, session / "data")
        check_scan_clean(manifest, data_mount)
    record_launch(session, image, data_mount, kit)

    name = f"cr-{os.getpid()}"
    sockdir = Path(tempfile.mkdtemp(prefix="cr-"))
    sock = sockdir / "p.sock"
    argv = create_argv(name, image, tree, data_mount, session, sock, work_read_only=args.review)
    check_argv(argv)
    proxy_log = session / "proxy.log"
    procs = []
    created = False
    status = 1
    try:
        t0 = time.time()
        proxy = subprocess.Popen([sys.executable, str(HERE / "proxy.py"), "--allow", args.allow, "--log", str(proxy_log),
                                  "--listen", f"unix:{sock}"])
        procs.append(proxy)
        if not wait_for(sock):
            raise RuntimeError("the proxy did not start")
        procs.append(subprocess.Popen(broker_argv(session, args.game_dir, image, review=args.review), env=broker_env()))

        def mark_created():
            nonlocal created
            created = True

        start_machine(name, argv, mark_created)
        t_boot = time.time()
        uid, gid = os.getuid(), os.getgid()
        if prepare_guest(name, uid, gid).returncode:
            raise RuntimeError("guest preparation failed")
        relay = ["sh", "-c", "socat TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/srv/proxy.sock"]
        run(exec_in(name, relay, detach=True))
        code = run_canary(name, manifest, "/srv/proxy.sock", roots, home, config_dir=config_dir)
        if remove_canary(name):
            print(f"launch: {CANARY_DIR} is still in the VM", file=sys.stderr)
            code = code or 4
        t_canary = time.time()
        os.replace(proxy_log, session / "canary-proxy.log")
        proxy.send_signal(signal.SIGHUP)
        print(f"launch: vm up in {t_boot - t0:.1f}s, canary checks in {t_canary - t_boot:.1f}s", flush=True)
        if code:
            print("launch: a canary check or the canary cleanup failed: the agent was not started", file=sys.stderr)
            return 3
        secret = [f"{guest_var}={SECRET_HOST_VAR}"]
        agent_env = {**os.environ, SECRET_HOST_VAR: secret_value}
        status = run(exec_in(name, args.command, user=f"{uid}:{gid}", env=guest_env(), secret_env=secret), env=agent_env).returncode
        print(f"launch: agent command exited {status} after {time.time() - t_canary:.1f}s", flush=True)
    finally:
        for p in reversed(procs):
            p.send_signal(signal.SIGTERM)
        for p in procs:
            with contextlib.suppress(Exception):
                p.wait(timeout=20)
        if created and not args.keep:
            run([str(SMOLVM), "machine", "stop", "--name", name], capture_output=True)
            run([str(SMOLVM), "machine", "delete", "--name", name, "--force"], capture_output=True)
        shutil.rmtree(sockdir, ignore_errors=True)
    if proxy_log.exists() and not record_check_log(session, proxy_log, args.allow):
        print("launch: the proxy log has requests off the allowlist (SESSION/check-log.txt)", file=sys.stderr)
        status = status or 5
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tree", required=True, help="clean-room working tree (a git repository), mounted read-write")
    ap.add_argument("--datakit", required=True, help="data kit directory, mounted read-only")
    ap.add_argument("--image", required=True, help=".smolmachine built from tools/cleanroom/Smolfile")
    ap.add_argument("--allow", default=str(HERE / "allowlist.txt"), help="proxy allowlist")
    ap.add_argument("--session", default=None, help="session directory (default: a new one in a temp dir)")
    ap.add_argument("--credential-file", default=str(DEFAULT_CREDENTIAL), help="file holding the implementer credential (mode 600)")
    ap.add_argument("--credential-kind", default="oauth", choices=sorted(CREDENTIAL_VARS), help="oauth: CLAUDE_CODE_OAUTH_TOKEN; api-key: ANTHROPIC_API_KEY")
    ap.add_argument("--host-credentials", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--api-key-env", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--game-dir", default=None, help="game directory the real gate plays on, when it is not in a Steam/GOG place")
    ap.add_argument("--keep", action="store_true", help="leave the machine in place after the command")
    ap.add_argument("--nanolathe", default=None, help=f"checkout of nanolathe-gg/nanolathe at {NANOLATHE_PIN}: its listed files appear read-only at /data/{NANOLATHE_GUEST}/")
    hand = ap.add_mutually_exclusive_group()
    hand.add_argument("--review", action="store_true", help="code review session: /work read-only, no push, the report crosses as SESSION/review.md")
    hand.add_argument("--review-report", default=None, help="a review session's R/review.md, handed to the implementer as /srv/inbox/review.md")
    ap.add_argument("command", nargs="+", help="command to run in the VM, after --")
    args = ap.parse_args(argv)
    if args.session is None:
        args.session = tempfile.mkdtemp(prefix="cr-session-")
    try:
        return start_session(args)
    except Refusal as err:
        print(f"launch: refused: {err}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
