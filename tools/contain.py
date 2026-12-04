"""Run a gate's process in a bubblewrap container, and read what it left without trusting it (#1574).

    cmd, env = contain.command(["wine", exe, ...], work=DIR, read_only=[GAME_DIR], env={"WINEPREFIX": ...})
    subprocess.Popen(cmd, env=env, cwd=DIR)

The command runs with no network (a namespace holding only a loopback of its own), a pid, ipc and uts namespace of its
own, an empty environment but the variables given, and the filesystem of the system's `/usr` and a few files of `/etc`,
read-only. It sees `work` read-write and each of `read_only` read-only, each at its own path, and nothing else of the
host: not the repository, a clone, a worktree, the home directory, the user's runtime directory or the other runs' files.
A container that cannot be set up is a `Refused`, and the caller runs nothing.

What the process wrote is read through the `work` directory alone, by `read_file`, `copy_file` and `copy_tree`: each opens
every component of the path without following a link, takes a regular file only and stops at a size cap.

`BT_CONTAIN=1` in the environment of the gate's tools makes every game and replayer run of a submitted module contained
(tools/playtest.py reads it); `tools/oraclegate.py` and `tools/presentationgate.py --module` set it.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

FLAG = "BT_CONTAIN"
FILE_CAP = 1 << 30
TREE_CAP = 4 << 30
CRASH_CAP = 64 << 10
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
            cwd: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """The argv that runs `argv` in the container and the environment to start it with.

    `work` is the one writable directory (it is HOME), `read_only` the inputs, `env` the variables the process gets besides
    PATH, LANG, TMPDIR and HOME; none of the host's. `cwd` defaults to `work`."""
    work = Path(work).resolve()
    args = [program(), "--unshare-all", "--unshare-user", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL", "--disable-userns"]
    for path in SYSTEM:
        args += ["--ro-bind", path, path]
    for path in SYSTEM_LINKS:
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]
    for name in ETC:
        args += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for path in read_only:
        real = Path(path).resolve()
        args += ["--ro-bind", str(real), str(real)]
    args += ["--bind", str(work), str(work), "--chdir", str(Path(cwd).resolve() if cwd else work)]
    for key, value in {**BASE_ENV, "HOME": str(work), **(env or {})}.items():
        args += ["--setenv", key, value]
    return [*args, "--", *argv], {"PATH": os.environ.get("PATH", "/usr/bin")}


def check(probe: list[str] | None = None) -> None:
    """Refuse (raise Refused) unless `probe` (default: `wine --version`, so a Wine the container can't see is refused) runs through `command`."""
    global _checked
    if _checked:
        return
    with tempfile.TemporaryDirectory(prefix="contain-") as work:
        cmd, env = command(WINE_PROBE if probe is None else probe, Path(work))
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Refused(f"the container did not start: {e}") from None
    if r.returncode != 0:
        raise Refused(f"the container did not start (bwrap exit {r.returncode}): {r.stderr.strip()[-300:]}")
    _checked = True


def reflink_copy(src: Path, dst: Path) -> None:
    """A real copy of the tree `src` at `dst` (sharing blocks where the filesystem can), never a hard link: the process may write it."""
    subprocess.run(["cp", "-a", "--reflink=auto", str(src), str(dst)], check=True)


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


def copy_file(root: Path, rel: str | Path, dest: Path, cap: int = FILE_CAP) -> bool:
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
