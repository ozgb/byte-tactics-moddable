"""Run a gate's process in a bubblewrap container, cap what it writes, and read what it left without trusting it (#1574, #1585).

    cmd, env = contain.command(["wine", exe, ...], work=DIR, read_only=[GAME_DIR], env={"WINEPREFIX": ...}, keep=["trace.txt"])
    subprocess.run(cmd, env=env)
    problem = contain.outcome(DIR)    # None, or why the run is a fault of the host: it hit a cap

The command runs with no network (a namespace holding only a loopback of its own), a pid, ipc and uts namespace of its
own, an empty environment but the variables given, and the filesystem of the system's `/usr` and a few files of `/etc`,
read-only. It sees a copy of `work` read-write and each of `read_only` read-only, each at the path the caller names (an
input reached through a link at its resolved path too), and nothing else of the host: not the repository, a clone, a worktree, the home directory, the user's runtime directory or the other runs'
files. A container that cannot be set up is a `Refused`, and the caller runs nothing.

What it can write is one tmpfs of `Caps.work` bytes and `Caps.inodes` files, holding the copy of `work`, `/tmp` and
`/dev/shm`; every other path is read-only. The copy has the files of `work` below `LINK_SIZE` and those of `writable`;
the rest, and everything under the directories of `link`, are links to the host's files, mounted read-only. A host
directory of `trees` appears in the copy at its path below `work` and is staged the same way, from the directory itself:
nothing of it is first copied into `work`, and the directory is mounted read-only. It may have
`Caps.tasks` processes and threads, and `Caps.output` bytes of stdout and stderr reach the caller. The paths of `keep`
(files or directories below `work`) are copied back into `work`, `Caps.kept` bytes at most, when the command ends or
`stop` is called; those of `live` are also followed while it runs. Nothing else it wrote reaches the host's disk.

A second, trusted container holds the tmpfs: its holder (`--hold`, in this file) mounts it, drops its capability,
starts the contained one and watches it. A run that hits a cap is killed, gets none of its files back, and `outcome`
names the cap.

What the process wrote is read from the tmpfs and from `work` alike by `open_below`: every component of the path is opened
without following a link, regular files only, up to a size cap (`read_file`, `read_range`, `copy_file`, `copy_tree`).

`BT_CONTAIN=1` in the environment of the gate's tools makes every game and replayer run of a submitted module contained
(tools/playtest.py reads it); `tools/oraclegate.py` and `tools/presentationgate.py --module` set it.
"""

from __future__ import annotations

import ctypes
import json
import os
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

FLAG = "BT_CONTAIN"
FILE_CAP = 1 << 30
COPY_CAP = 2 << 30
TREE_CAP = 3 << 30
CRASH_CAP = 64 << 10
WORK_CAP = 3 << 30
INODE_CAP = 100_000
TASK_CAP = 1024
OUTPUT_CAP = 64 << 20
KEPT_CAP = 3 << 30
LINK_SIZE = 4_000_000
CAP_EXIT = 97
CAP_REASON = "the contained run hit a cap"
REPORT = "contain.json"
STAGE = "/bt-stage"
TREES = "/bt-tree"
PRLIMIT = "/usr/bin/prlimit"
LOOK_SECONDS = 0.05
FOLLOW_SECONDS = 0.25
TASK_SLACK = 2
WINE_PROBE = ["wine", "--version"]
SYSTEM = ("/usr",)
SYSTEM_LINKS = ("/bin", "/sbin", "/lib", "/lib32", "/lib64")
ETC = ("alternatives", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "passwd", "group", "nsswitch.conf", "localtime", "host.conf", "os-release")
BASE_ENV = {"PATH": "/usr/bin:/usr/sbin", "LANG": "C.UTF-8", "TMPDIR": "/tmp", "XDG_RUNTIME_DIR": "/tmp"}
_checked = False


class Refused(Exception):
    """The container could not be set up: nothing was run."""


class TooBig(OSError):
    """A file or tree of the work directory is over its cap."""


@dataclass(frozen=True)
class Caps:
    """What one contained run may use: bytes and files of its tmpfs, tasks, bytes of output, bytes copied back."""

    work: int = WORK_CAP
    inodes: int = INODE_CAP
    tasks: int = TASK_CAP
    output: int = OUTPUT_CAP
    kept: int = KEPT_CAP


CAPS = Caps()


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def require() -> None:
    """Turn containment on for this process and the tools it starts, or raise Refused when it cannot be set up."""
    check()
    os.environ[FLAG] = "1"


def program() -> str:
    found = shutil.which("bwrap")
    if not found:
        raise Refused("bubblewrap (bwrap) is not installed: a submitted module is not run uncontained")
    return found


def command(argv: list[str], work: Path, read_only: Iterable[Path] = (), env: Mapping[str, str] | None = None,
            cwd: Path | None = None, keep: Iterable[str] = (), live: Iterable[str] = (), link: Iterable[str] = (),
            writable: Iterable[str] = (), stoppable: bool = False, caps: Caps | None = None,
            trees: Mapping[str, Path] | None = None) -> tuple[list[str], dict[str, str]]:
    """The argv that runs `argv` in the capped container and the environment to start it with.

    `work` is the directory the process gets a writable copy of, at the same path (it is HOME), `read_only` the inputs, `env`
    the variables the process gets besides PATH, LANG, TMPDIR and HOME; none of the host's. `cwd` defaults to `work`. `keep`,
    `live`, `link` and `writable` are paths below `work` (see the module). `trees` maps paths below `work`, which `work` itself
    must not have, to the host directories staged there. With `stoppable` the caller starts the command with a pipe as its
    stdin, and `stop` ends the run and has its files copied back."""
    work = Path(os.path.abspath(work))
    report_path(work).unlink(missing_ok=True)
    spec = {
        "argv": list(argv), "work": str(work), "read_only": [os.path.abspath(p) for p in read_only],
        "env": {**BASE_ENV, "HOME": str(work), **(env or {})}, "cwd": os.path.abspath(cwd) if cwd else str(work),
        "keep": list(keep), "live": list(live), "link": list(link), "writable": list(writable), "stoppable": stoppable,
        "trees": {rel: os.path.abspath(source) for rel, source in (trees or {}).items()},
        "caps": asdict(caps or CAPS), "bwrap": program(),
    }
    holder = [spec["bwrap"], "--unshare-user", "--unshare-pid", "--die-with-parent", "--cap-add", "CAP_SYS_ADMIN",
              "--dev-bind", "/", "/", "--proc", "/proc", "--", sys.executable, "-I", str(Path(__file__).resolve()),
              "--hold", json.dumps(spec)]
    return holder, {"PATH": os.environ.get("PATH", "/usr/bin")}


def inner_command(spec: dict, cage: Path) -> list[str]:
    """The argv of the contained container, whose writable paths are the directories of the tmpfs at `cage`."""
    work = spec["work"]
    args = [spec["bwrap"], "--unshare-all", "--unshare-user", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL", "--disable-userns"]
    for path in SYSTEM:
        args += ["--ro-bind", path, path]
    for path in SYSTEM_LINKS:
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]
    for name in ETC:
        args += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    args += ["--proc", "/proc", "--dev", "/dev", "--bind", str(cage / "shm"), "/dev/shm", "--bind", str(cage / "tmp"), "/tmp"]
    for path in spec["read_only"]:
        for at in dict.fromkeys((path, os.path.realpath(path))):
            args += ["--ro-bind", path, at]
    for rel, source in spec["trees"].items():
        args += ["--ro-bind", source, f"{TREES}/{rel}"]
    args += ["--ro-bind", work, STAGE, "--bind", str(cage / "work"), work, "--remount-ro", "/dev", "--remount-ro", "/", "--chdir", spec["cwd"]]
    for key, value in spec["env"].items():
        args += ["--setenv", key, value]
    return [*args, "--", PRLIMIT, f"--nproc={spec['caps']['tasks']}", "--", *spec["argv"]]


def stop(proc: subprocess.Popen) -> None:
    """Ask the contained run of `proc`, started with `stoppable` and a pipe as stdin, to end and copy its files back."""
    if proc.stdin:
        try:
            proc.stdin.close()
        except OSError:
            pass


def report_path(work: Path) -> Path:
    """Where the holder of the run of `work` writes what the run used and which caps it hit."""
    return Path(work) / REPORT


def usage(work: Path) -> dict | None:
    """The holder's report on the last run of `work`, None when it left none."""
    try:
        report = json.loads(report_path(work).read_text())
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) and isinstance(report.get("hit"), list) else None


def outcome(work: Path) -> str | None:
    """None when the last contained run of `work` ended within its caps, else why it is a fault of the host."""
    report = usage(work)
    if report is None:
        return f"{CAP_REASON} or was cut off: it left no report of its caps"
    return f"{CAP_REASON}: {', '.join(report['hit'])}" if report["hit"] else None


def check(probe: list[str] | None = None) -> None:
    """Refuse (raise Refused) unless `probe` (default: `wine --version`, so a Wine the container can't see is refused) runs through `command`."""
    global _checked
    if _checked:
        return
    with tempfile.TemporaryDirectory(prefix="contain-") as top:
        work = Path(top) / "work"
        work.mkdir()
        cmd, env = command(WINE_PROBE if probe is None else probe, work)
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Refused(f"the container did not start: {e}") from None
        problem = outcome(work)
    if r.returncode != 0 or problem:
        raise Refused(f"the container did not start (exit {r.returncode}): {(r.stdout + r.stderr).strip()[-300:] or problem}")
    _checked = True


def open_below(root: Path, rel: str | Path, flags: int) -> int:
    """Open `rel` below the directory `root` following no link in any component; a regular file or a directory only."""
    parts = Path(rel).parts
    if not parts or any(p in ("..", "/") for p in parts):
        raise OSError(f"{rel}: not a path below the work directory")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)


def read_file(root: Path, rel: str | Path, cap: int = FILE_CAP) -> bytes | None:
    """The bytes of the regular file `rel` below `root`; None when it is not there, is a link or is not a regular file; TooBig over `cap`."""
    try:
        fd = open_below(root, rel, os.O_RDONLY)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode):
            return None
        data = f.read(cap + 1)
    if len(data) > cap:
        raise TooBig(f"{rel} is over {cap} bytes")
    return data


def read_range(root: Path, rel: str | Path, offset: int, cap: int = FILE_CAP) -> bytes | None:
    """The bytes of the regular file `rel` below `root` from `offset` on, as read_file reads; TooBig when the file is over `cap`."""
    try:
        fd = open_below(root, rel, os.O_RDONLY)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode):
            return None
        if info.st_size > cap:
            raise TooBig(f"{rel} is over {cap} bytes")
        f.seek(offset)
        return f.read(cap + 1 - offset)


def copy_file(root: Path, rel: str | Path, dest: Path, cap: int = COPY_CAP) -> bool:
    """Copy the regular file `rel` below `root` to `dest`, as read_file reads; False when there is no such file."""
    try:
        fd = open_below(root, rel, os.O_RDONLY)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        done = 0
        with dest.open("wb") as out:
            while chunk := src.read(1 << 20):
                done += len(chunk)
                if done > cap:
                    out.close()
                    dest.unlink(missing_ok=True)
                    raise TooBig(f"{rel} is over {cap} bytes")
                out.write(chunk)
    return True


def copy_tree(root: Path, rel: str | Path, dest: Path, cap: int = FILE_CAP, total: int = TREE_CAP) -> bool:
    """Copy the regular files of the directory `rel` below `root` to `dest`, keeping their layout, and nothing else (no link, no device)."""
    try:
        top = open_below(root, rel, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return False
    used = 0

    def walk(fd: int, here: Path, out: Path) -> None:
        nonlocal used
        with os.scandir(fd) as it:
            entries = sorted(it, key=lambda e: e.name)
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                try:
                    sub = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except OSError:
                    continue
                try:
                    walk(sub, here / entry.name, out / entry.name)
                finally:
                    os.close(sub)
            elif entry.is_file(follow_symlinks=False):
                try:
                    file = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                except OSError:
                    continue
                with os.fdopen(file, "rb") as src:
                    if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                        continue
                    out.mkdir(parents=True, exist_ok=True)
                    size = 0
                    with (out / entry.name).open("wb") as target:
                        while chunk := src.read(1 << 20):
                            size += len(chunk)
                            used += len(chunk)
                            if size > cap or used > total:
                                raise TooBig(f"{here / entry.name} or the tree is over its cap")
                            target.write(chunk)

    try:
        dest.mkdir(parents=True, exist_ok=True)
        walk(top, Path(rel), dest)
    finally:
        os.close(top)
    return True


def cage_of(work: Path) -> Path:
    """The empty host directory the holder of `work` mounts its tmpfs on."""
    return work.parent / f".{work.name}.cage"


def mount_tmpfs(at: Path, size: int, inodes: int) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    options = f"size={size},nr_inodes={inodes},mode=700".encode()
    if libc.mount(b"tmpfs", os.fsencode(at), b"tmpfs", 2 | 4, options) != 0:
        raise OSError(ctypes.get_errno(), f"cannot mount a tmpfs of {size} bytes on {at}")


def drop_capabilities() -> None:
    """Give up every capability, as the contained bubblewrap needs and nothing after the mount does."""
    libc = ctypes.CDLL(None, use_errno=True)

    class Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]

    if libc.prctl(47, 4, 0, 0, 0) != 0 or libc.capset(ctypes.byref(Header(0x20080522, 0)), (Data * 2)()) != 0:
        raise OSError(ctypes.get_errno(), "cannot drop the capabilities")


def stage(work: Path, tree: Path, link: Iterable[str], writable: Iterable[str], trees: Mapping[str, str]) -> None:
    """Make `tree` the process's copy of `work` and of the directories of `trees` at their paths below it: new directories,
    the same links, copies of the files below LINK_SIZE and of `writable`, and links to the source as mounted (`work` at
    STAGE, a tree below TREES) for the others and for every file under a directory of `link`."""
    linked = tuple(f"{d}/" for d in link)
    written = set(writable)
    tree.mkdir()
    sources = [("", work, STAGE), *((top, Path(source), f"{TREES}/{top}") for top, source in trees.items())]
    for top, root, mounted in sources:
        if top:
            (tree / top).mkdir(parents=True)
        for here, dirs, files in os.walk(root):
            rel = Path(here).relative_to(root)
            for name in [*dirs, *files]:
                source, own = Path(here) / name, (rel / name).as_posix()
                part = (Path(top) / own).as_posix()
                if part == REPORT:
                    continue
                if source.is_symlink():
                    os.symlink(os.readlink(source), tree / part)
                elif source.is_dir():
                    (tree / part).mkdir()
                elif source.is_file():
                    if part in written or (source.stat().st_size < LINK_SIZE and not part.startswith(linked)):
                        shutil.copy2(source, tree / part)
                    else:
                        os.symlink(f"{mounted}/{own}", tree / part)


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


class Keeper:
    """Copies the files a contained run keeps from its tmpfs into `work`, never more than `cap` bytes of them together."""

    def __init__(self, tree: Path, work: Path, cap: int):
        self.tree = tree
        self.work = work
        self.cap = cap
        self.sizes: dict[str, int] = {}

    def total(self) -> int:
        return sum(self.sizes.values())

    def open(self, rel: str) -> int | None:
        """A descriptor of the regular file or directory `rel` of the tmpfs, None when there is none or it is a link."""
        try:
            fd = open_below(self.tree, rel, os.O_RDONLY)
        except OSError:
            return None
        mode = os.fstat(fd).st_mode
        if stat.S_ISREG(mode) or stat.S_ISDIR(mode):
            return fd
        os.close(fd)
        return None

    def gone(self, rel: str) -> None:
        """Remove the host's `rel` when the process removed or replaced it; a file it was only linked to stays."""
        try:
            if os.readlink(self.tree / rel) == f"{STAGE}/{rel}":
                return
        except OSError:
            pass
        remove(self.work / rel)
        self.sizes.pop(rel, None)

    def append(self, rel: str, fd: int, start: int) -> None:
        """Copy the open file `fd` from `start` on to the host's `rel`, which is made anew when `start` is 0."""
        dest = self.work / rel
        size = os.fstat(fd).st_size
        if self.total() - self.sizes.get(rel, 0) + size > self.cap:
            raise TooBig(f"the files kept are over {self.cap} bytes at {rel}")
        if start == 0:
            dest.parent.mkdir(parents=True, exist_ok=True)
            remove(dest)
        flags = os.O_WRONLY | os.O_NOFOLLOW | (os.O_CREAT | os.O_EXCL if start == 0 else 0)
        with os.fdopen(os.open(dest, flags, 0o644), "wb") as out:
            out.seek(start)
            os.lseek(fd, start, os.SEEK_SET)
            done = start
            while done < size and (chunk := os.read(fd, min(1 << 20, size - done))):
                out.write(chunk)
                done += len(chunk)
        self.sizes[rel] = done

    def follow(self, rel: str) -> None:
        """Bring the host's copy of the growing file `rel` up to date."""
        fd = self.open(rel)
        if fd is None:
            return
        try:
            info = os.fstat(fd)
            had = self.sizes.get(rel)
            if stat.S_ISREG(info.st_mode) and info.st_size != had:
                self.append(rel, fd, had if had is not None and had < info.st_size else 0)
        finally:
            os.close(fd)

    def collect(self, rel: str) -> None:
        """Copy the file or directory `rel` back whole."""
        fd = self.open(rel)
        if fd is None:
            self.gone(rel)
            return
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.append(rel, fd, 0)
                return
        finally:
            os.close(fd)
        dest = self.work / rel
        remove(dest)
        self.sizes[rel] = 0
        copy_tree(self.tree, rel, dest, cap=self.cap, total=self.cap - self.total())
        self.sizes[rel] = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())

    def discard(self) -> None:
        """Remove from the host everything copied back."""
        for rel in list(self.sizes):
            remove(self.work / rel)
        self.sizes.clear()


def count_tasks(skip: set[int]) -> int:
    """The processes and threads of this pid namespace but those of `skip`."""
    total = 0
    for name in os.listdir("/proc"):
        if name.isdigit() and int(name) not in skip:
            try:
                total += len(os.listdir(f"/proc/{name}/task"))
            except OSError:
                pass
    return total


class Holder:
    """One contained run, seen from the trusted container around it."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.caps = Caps(**spec["caps"])
        self.work = Path(spec["work"])
        self.cage = cage_of(self.work)
        self.keeper = Keeper(self.cage / "work", self.work, self.caps.kept)
        self.hits: dict[str, str] = {}
        self.peak = {"bytes": 0, "files": 0, "tasks": 0, "output": 0, "kept": 0}
        self.stopping = False

    def hit(self, name: str, text: str) -> None:
        self.hits.setdefault(name, text)

    def look_at_tmpfs(self) -> None:
        info = os.statvfs(self.cage)
        self.peak["bytes"] = max(self.peak["bytes"], (info.f_blocks - info.f_bfree) * info.f_frsize)
        self.peak["files"] = max(self.peak["files"], info.f_files - info.f_ffree)
        if info.f_bavail == 0:
            self.hit("disk", f"it filled its {self.caps.work} bytes of work directory and /tmp")
        if info.f_ffree == 0:
            self.hit("files", f"it made its {self.caps.inodes} files")

    def look_at_tasks(self, skip: set[int]) -> None:
        tasks = count_tasks(skip)
        self.peak["tasks"] = max(self.peak["tasks"], tasks)
        if tasks >= self.caps.tasks - TASK_SLACK:
            self.hit("processes", f"it reached its {self.caps.tasks} processes and threads")

    def pump(self, source: int) -> None:
        """Pass the contained process's output on, up to the cap; read the rest and drop it."""
        out = sys.stdout.buffer
        while chunk := os.read(source, 1 << 16):
            room = self.caps.output - self.peak["output"]
            self.peak["output"] += len(chunk)
            if len(chunk) > room:
                self.hit("output", f"it wrote over {self.caps.output} bytes of stdout and stderr")
            if room > 0:
                try:
                    out.write(chunk[:room])
                    out.flush()
                except OSError:
                    pass

    def keeping(self, action, rel: str) -> None:
        try:
            action(rel)
        except TooBig:
            self.hit("kept", f"its files to copy back are over {self.caps.kept} bytes")
        self.peak["kept"] = max(self.peak["kept"], self.keeper.total())

    def asked_to_stop(self, wait: float) -> bool:
        if not self.spec["stoppable"]:
            time.sleep(wait)
        elif select.select([0], [], [], wait)[0] and not os.read(0, 4096):
            self.stopping = True
        return self.stopping

    def watch(self, proc: subprocess.Popen) -> None:
        """Look at the run until it ends, hits a cap or is asked to stop; then end it."""
        followed = 0.0
        skip = {1, os.getpid(), proc.pid}
        while proc.poll() is None:
            self.look_at_tmpfs()
            self.look_at_tasks(skip)
            if time.monotonic() - followed >= FOLLOW_SECONDS:
                followed = time.monotonic()
                for rel in self.spec["live"]:
                    self.keeping(self.keeper.follow, rel)
            if self.hits or self.asked_to_stop(LOOK_SECONDS):
                break
        if proc.poll() is None:
            proc.kill()
        proc.wait()

    def run(self) -> int:
        def interrupt(*_args) -> None:
            self.stopping = True

        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, interrupt)
        self.cage.mkdir(exist_ok=True)
        mount_tmpfs(self.cage, self.caps.work, self.caps.inodes)
        drop_capabilities()
        code = 1
        try:
            (self.cage / "tmp").mkdir()
            (self.cage / "shm").mkdir()
            stage(self.work, self.cage / "work", self.spec["link"], self.spec["writable"], self.spec["trees"])
        except OSError:
            self.look_at_tmpfs()
            if not self.hits:
                raise
        else:
            proc = subprocess.Popen(inner_command(self.spec, self.cage), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            pump = threading.Thread(target=self.pump, args=(proc.stdout.fileno(),), daemon=True)
            pump.start()
            self.watch(proc)
            pump.join(30)
            if pump.is_alive():
                raise OSError("the contained process's output did not end")
            self.look_at_tmpfs()
            code = proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
        if not self.hits:
            for rel in dict.fromkeys([*self.spec["keep"], *self.spec["live"]]):
                self.keeping(self.keeper.collect, rel)
        if self.hits:
            self.keeper.discard()
            code = CAP_EXIT
            print(f"contain: {CAP_REASON}: {', '.join(self.hits.values())}", flush=True)
        report = {"hit": list(self.hits.values()), "peak": self.peak, "stopped": self.stopping, "exit": code}
        new = report_path(self.work).with_suffix(".new")
        new.unlink(missing_ok=True)
        new.write_text(json.dumps(report) + "\n")
        os.replace(new, report_path(self.work))
        return code


if __name__ == "__main__":
    if sys.argv[1:2] != ["--hold"] or len(sys.argv) != 3:
        sys.exit("contain.py is imported by the gates; --hold SPEC is the holder it starts")
    sys.exit(Holder(json.loads(sys.argv[2])).run())
