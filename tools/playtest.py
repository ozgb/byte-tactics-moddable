"""Play-test builds of TotalA.exe under Wine, each run fenced off from the rest.

    uv run tools/playtest.py --exe orig,modern --scenario full
    uv run tools/playtest.py --exe orig --exe modern --scenario arm,core --repeat 2 --parallel 4
    uv run tools/playtest.py --exe orig+modern --scenario mp
    uv run tools/playtest.py --list
    uv run tools/playtest.py --exe build/reference/HEAD/TotalA.exe --testmode reference/scenarios/skirmish2.txt

`--exe` takes `orig` (orig/TotalA.exe), `modern` (build/modern/TotalA.exe from
the CMake build) or the path of an exe; `orig+modern` runs orig in a scenario's
first instance and modern in the others. A scenario is a script in
tools/playtest/<name>.txt. Every pair of scenario and
exe is one run, and `--parallel` runs that many at once. `--trap-stubs` plays
a copy of an ordinary link whose stubs fault when reached (see stub_traps).

An exe built from this tree runs its modules in WASM and is given wasmtime_host.dll, modules.json and the .wasm of every module
that manifest builds from its directory (`cmake --build <dir> --target wasm_runtime` makes them); `--native-modules` runs it with
`-modules=native` instead. `--modules NAME[,NAME...]` (default: BT_MODULES) runs only the named modules in WASM and the rest as native code
(`-modules=NAME[,NAME...]`): the isolated check of one clean-room module, not a gate.

`--record <subsystem>[:first:last]` runs instance 1 of a scenario with the game's `-record` switch and copies the
`replay-<subsystem>.txt` it writes when it exits to the run's directory (docs/replay-format.md, "A play-test recording").

`--testmode <file>` instead runs each exe with `-testmode <file>` (a scenario of
reference/README.md) and passes when it exits with status 0 within
`--testmode-timeout` seconds. A `--testmode` run uses the game's headless host: no X server,
audio sink, screenshots or dialog checks, and only wine needs to be installed. The trace the exe writes (trace.txt, and dump.txt
with `--testdump <tick>`; display.txt and displaylist.txt, with `--testdisplay <tick>|all` adding that frame or every frame to the list) is copied to the run's directory. `--put DEST SRC` places a file in the run's game copy
before the exe starts, and `--collect PATH` copies a file the game wrote there (the `save` key's
`savegame/harness.sav`) to the run's directory, both with `--testmode`. `--testcommands FILE` places FILE, a `commands.txt`
that a run of the same scenario on the same exe wrote, in the game copy and runs the exe with `-testcommands`: the run
plays the file's commands instead of the scenario's `spawn`, `order`, `console` and `input` lines (docs/commands.md,
section 2.2). `--testrecord` runs the exe with `-testrecord`: it writes presentation.bin and scopes.txt (docs/presentation-recordings.md). Every `--testmode` run passes the game's
own `-memset=0` switch, which makes GameAlloc (and so operator new) zero new memory. `--poison` passes
`-memset=0xcdcdcdcd` instead, which fills it with 0xCD. `--blockscan` adds `-blockscan` (every tick) and copies
blockptrs.txt too; `--blockscan-every N` adds `-blockscan=N`;
`--blockscan-verify` adds `-blockscanverify`, a second plain scan whose rows must equal the fast scan's. `--windowed` passes the game's own `-d`
switch, which starts each game in a window instead of full screen (not with `--testmode`). `--xserver` gives each
`--testmode` game an invisible Xvfb display, which an exe built from the reference branch needs (it has no headless host
and exits at once without a display).

Each run has its own (except that a `--testmode` run has no X server or audio sink):

- X server: an invisible Xvfb display, so nothing opens on the desktop and
  its pointer and keyboard belong to nobody else (`--window` makes it a
  nested Xephyr window instead, to watch the game);
- Wine prefix: a hardlinked copy of a template made once with wineboot
  (build/playtest/prefix), by one run at a time (build/playtest/prefix.lock)
  while the others wait for it;
- game directory: the game's small files copied from the Steam (or GOG)
  install, its large archives linked;
- audio sink: a PulseAudio null sink, so the game is silent on the desktop
  and the run can measure what it plays;
- network: a run of two instances or with DirectPlay (`mp`) has its own
  network namespace (see NetNamespace), so its fixed DirectPlay ports never
  meet another run's and any number of play-tests and gates may run at once on
  one machine. This needs `unshare`, `nsenter` and `ip` (util-linux, iproute2)
  and unprivileged user namespaces.

The run's logs and screenshots go to build/playtest/<session>/<run>/:
steps.log (each step with its time), wine.log, audio.log (the sink's level
every second), files.log (the music files the game opened), the named
screenshots as PNG and the periodic ones as JPEG. Everything the run started
(the X server, Wine and its server, parec, the null sink) is stopped at the end,
also on Ctrl-C, and the prefix and game directory are deleted unless
`--keep` is given. The summary (build/playtest/<session>/summary.md) has one
line per run, PASS or FAIL with the reason, and how each named screenshot
compares with the original exe's.

`--framedump` starts each exe built from this tree with `-framedump`: the host then swallows Scroll Lock and
writes the frame last presented to frames/<n>.bin in the game directory (format: DUMP_MAGIC). A `shot <name>`
step then sends Scroll Lock too and moves the new file to <run>/<name>.bin (`shot <name> nodump` skips it).
When a scenario ran in two or more such runs, the summary says whether each named step's dump is
byte-identical to the first run's.
"""

import argparse
import atexit
import contextlib
import datetime
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import contain
import noorig
import screensize
import wasm_modules

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = ROOT / "tools/playtest"
OUT = ROOT / "build/playtest"
def wasm_runtime(directory):
    """The files an exe of directory needs to run its modules in WASM: the runtime, the manifest and every module it loads: the ones it builds, and the clean-room .wasm of a blocked entry that has one there."""
    manifest = directory / "modules.json"
    with open(manifest if manifest.is_file() else wasm_modules.GAME_MODULES) as f:
        game = json.load(f)
    return ["wasmtime_host.dll", "modules.json", *(f"{entry['name']}.wasm" for entry in wasm_modules.loaded_modules(game, directory))]


ACCESS_LOG_FILES = ("accesslog.attr", "accesslog.items", "accesslog.defer")
NATIVE_MODULES_SWITCH = "-modules=native"
MODULES_SWITCH = "-modules="
MODULE_NAME = re.compile(r"[A-Za-z0-9_]+")
ZERO_FILL_SWITCH = "-memset=0"
POISON_SWITCH = "-memset=0xcdcdcdcd"
TESTCOMMANDS_FILE = "testcommands.txt"
EXES = {
    "orig": ROOT / "orig/TotalA.exe",
    "modern": ROOT / "build/modern/TotalA.exe",
}
BUILD_HINTS = {
    "modern": "cmake -S . -B build/modern -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake"
    " && cmake --build build/modern",
}
GAME_DIRS = [
    Path.home() / ".local/share/Steam/steamapps/common/Total Annihilation",
    Path.home() / ".steam/steam/steamapps/common/Total Annihilation",
    Path.home() / "GOG Games/Total Annihilation",
]
LINK_SIZE = 4_000_000
CONTAINED_ENV = ("WINEPREFIX", "WINEARCH", "WINEDLLOVERRIDES", "WINEDEBUG")
CONTAINED_STOP_SECONDS = 60
REGKEY = r"HKEY_CURRENT_USER\Software\Cavedog Entertainment\Total Annihilation"
POLL = 1.0
SOUND_LEVEL = 200
PREFIX_WRITTEN = ("system.reg", "user.reg", "userdef.reg", ".update-timestamp")
TEMPLATE_REVISION = 2
PREFIX_LOCK = "prefix.lock"
WINE_STAMP = ".playtest-wine-version"
DIRECTPLAY_STAMP = ".playtest-directplay"
FRAMEDUMP_SWITCH = "-framedump"
RECORD_SWITCH = "-record"
FRAMEDUMP_KEY = "Scroll_Lock"
FRAMEDUMP_TIMEOUT = 10.0
FRAMEDUMP_RETRY = 2.5
DUMP_MAGIC = b"BTFR"
DUMP_HEADER = 16 + 256 * 4

NETNS_SCRIPT = (
    "ip link set lo up; ip link add dummy0 type dummy; ip addr add 10.77.0.1/24 dev dummy0; "
    "ip link set dummy0 up; ip route add default dev dummy0; echo ready; exec cat"
)
NETNS_TOOLS = ("unshare", "nsenter", "ip")

_live: list["Instance"] = []
_holders: list["NetNamespace"] = []
_live_lock = threading.Lock()
_interrupted = threading.Event()


def log_time(t0: float) -> str:
    s = time.time() - t0
    return f"{int(s // 60):3d}:{s % 60:05.2f}"


@dataclass
class Screen:
    """A known screen, recognised by a signature of one area of it."""

    name: str
    x: int
    y: int
    w: int
    h: int
    kind: str
    cell: int = 4
    tolerance: float = 8.0
    grid: list[int] = field(default_factory=list)
    bright: list[int] = field(default_factory=list)
    dark: list[int] = field(default_factory=list)

    def distance(self, img: "Gray") -> float:
        """Grid: mean difference per cell (0 to 255). Mask: share of mask pixels that disagree."""
        crop = img.crop(self.x, self.y, self.w, self.h)
        if crop is None:
            return 255.0
        if self.kind == "grid":
            cells = cell_means(crop, self.w, self.h, self.cell)
            return sum(abs(a - b) for a, b in zip(cells, self.grid)) / len(self.grid)
        bad_b = sum(1 for i in self.bright if crop[i] <= 120) / max(1, len(self.bright))
        bad_d = sum(1 for i in self.dark if crop[i] >= 70) / max(1, len(self.dark))
        return max(bad_b, bad_d)

    def matches(self, img: "Gray") -> bool:
        d = self.distance(img)
        return d <= (self.tolerance if self.kind == "grid" else 0.2)


def cell_means(pixels: bytes, w: int, h: int, cell: int) -> list[int]:
    out = []
    for cy in range(0, h - cell + 1, cell):
        for cx in range(0, w - cell + 1, cell):
            s = 0
            for y in range(cy, cy + cell):
                row = y * w
                s += sum(pixels[row + cx:row + cx + cell])
            out.append(s // (cell * cell))
    return out


def load_screens() -> dict[str, Screen]:
    screens = {}
    for line in (SCENARIOS / "screens.txt").read_text().splitlines():
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        name, geo, kind = words[:3]
        m = re.fullmatch(r"(\d+)x(\d+)\+(\d+)\+(\d+)", geo)
        if not m:
            raise SystemExit(f"screens.txt: bad geometry {geo}")
        w, h, x, y = (int(v) for v in m.groups())
        s = Screen(name, x, y, w, h, kind)
        if kind == "grid":
            s.cell, s.tolerance = int(words[3]), float(words[4])
            s.grid = list(bytes.fromhex(words[5]))
        elif kind == "mask":
            s.bright = bits_to_indexes(words[3])
            s.dark = bits_to_indexes(words[4])
        else:
            raise SystemExit(f"screens.txt: unknown kind {kind}")
        screens[name] = s
    return screens


def bits_to_indexes(hexbits: str) -> list[int]:
    n = int(hexbits, 16) if hexbits != "-" else 0
    return [i for i in range(n.bit_length()) if n >> i & 1]


def indexes_to_bits(idx: list[int]) -> str:
    n = 0
    for i in idx:
        n |= 1 << i
    return f"{n:x}" if n else "-"


class Gray:
    """A greyscale screenshot."""

    def __init__(self, w: int, h: int, pixels: bytes):
        self.w, self.h, self.pixels = w, h, pixels

    @staticmethod
    def parse_pgm(data: bytes) -> "Gray | None":
        m = re.match(rb"P5\s+(?:#[^\n]*\n\s*)*(\d+)\s+(\d+)\s+(\d+)\s", data)
        if not m:
            return None
        w, h = int(m.group(1)), int(m.group(2))
        pixels = data[m.end():m.end() + w * h]
        return Gray(w, h, pixels) if len(pixels) == w * h else None

    @staticmethod
    def load(path: Path) -> "Gray":
        r = subprocess.run(["convert", str(path), "-colorspace", "Gray", "-depth", "8", "pgm:-"],
                           capture_output=True, check=True)
        img = Gray.parse_pgm(r.stdout)
        if img is None:
            raise SystemExit(f"cannot read {path}")
        return img

    def crop(self, x: int, y: int, w: int, h: int) -> bytes | None:
        if x + w > self.w or y + h > self.h:
            return None
        return b"".join(self.pixels[(y + r) * self.w + x:(y + r) * self.w + x + w] for r in range(h))


def make_signature(name: str, geo: str, images: list[Path], kind: str, cell: int, tolerance: float) -> str:
    """A screens.txt line for the area `geo` of screenshots of one screen (or of crops that size).

    A grid averages the screenshots. A mask keeps the pixels bright in every one
    of them that touch a pixel dark in every one, and the other way round: the
    text and its outline, not the terrain behind it, which differs between
    screenshots taken over different terrain.
    """
    m = re.fullmatch(r"(\d+)x(\d+)\+(\d+)\+(\d+)", geo)
    if not m:
        raise SystemExit(f"bad geometry {geo}")
    w, h, x, y = (int(v) for v in m.groups())
    crops = []
    for image in images:
        img = Gray.load(image)
        crop = img.pixels if (img.w, img.h) == (w, h) else img.crop(x, y, w, h)
        if crop is None:
            raise SystemExit(f"{geo} is outside {image}")
        crops.append(crop)
    if kind == "mask":
        bright = {i for i in range(w * h) if all(c[i] > 150 for c in crops)}
        dark = {i for i in range(w * h) if all(c[i] < 50 for c in crops)}

        def touches(i: int, other: set[int]) -> bool:
            px, py = i % w, i // w
            return any((px + dx, py + dy) != (px, py) and 0 <= px + dx < w and 0 <= py + dy < h
                       and (py + dy) * w + px + dx in other for dx in (-1, 0, 1) for dy in (-1, 0, 1))

        text = sorted(i for i in bright if touches(i, dark))
        outline = sorted(i for i in dark if touches(i, bright))
        return f"{name} {geo} mask {indexes_to_bits(text)} {indexes_to_bits(outline)}"
    grids = [cell_means(c, w, h, cell) for c in crops]
    mean = [sum(g[i] for g in grids) // len(grids) for i in range(len(grids[0]))]
    return f"{name} {geo} grid {cell} {tolerance:g} {bytes(mean).hex()}"


def find_game_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg).expanduser()
    for d in GAME_DIRS:
        if (d / "totala1.hpi").exists():
            return d
    raise SystemExit("no Total Annihilation install found: pass --game-dir")


class NetNamespace:
    """A private network namespace, kept alive by a holder process until stop()."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.pid = 0
        self.lock = threading.Lock()

    def start(self) -> None:
        missing = [t for t in NETNS_TOOLS if not shutil.which(t)]
        if missing:
            raise RuntimeError(f"{', '.join(missing)} not installed: a multiplayer run needs {', '.join(NETNS_TOOLS)}")
        self.proc = subprocess.Popen(["unshare", "-rn", "sh", "-c", NETNS_SCRIPT], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     start_new_session=True)
        self.pid = self.proc.pid
        with _live_lock:
            _holders.append(self)
        line = self.proc.stdout.readline().strip()
        if line != "ready":
            self.proc.poll()
            try:
                err = self.proc.stderr.read() if self.proc.poll() is not None else ""
            except OSError:
                err = ""
            self.stop()
            raise RuntimeError(f"the network namespace holder did not start ({err.strip() or 'no ready line'}): "
                               "unprivileged user namespaces must be enabled")

    def wrap(self, cmd: list[str]) -> list[str]:
        return ["nsenter", "-t", str(self.pid), "-U", "-n", "--preserve-credentials", "--", *cmd]

    def stop(self) -> None:
        with self.lock:
            proc, self.proc = self.proc, None
        with _live_lock:
            if self in _holders:
                _holders.remove(self)
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait()
        for f in (proc.stdout, proc.stderr):
            if f:
                f.close()


X_SOCKET_DIR = Path("/tmp/.X11-unix")


def x_socket_dir_read_only(socket_dir: Path = X_SOCKET_DIR) -> bool:
    return socket_dir.exists() and not os.access(socket_dir, os.W_OK)


def x_command(window: str | None, fd: int, socket_dir: Path = X_SOCKET_DIR, size: str = "640x480") -> list[str]:
    """The X server command: a Xephyr window titled `window`, or an invisible Xvfb of `size` when it is None.

    A read-only socket directory (WSLg's) leaves the server on Linux's abstract socket only.
    """
    if window is None:
        cmd = ["Xvfb", "-displayfd", str(fd), "-screen", "0", f"{size}x24", "-ac", "-br", "-noreset",
               "-nolisten", "tcp"]
    else:
        cmd = ["Xephyr", "-displayfd", str(fd), "-screen", "800x600x24", "-ac", "-br", "-noreset",
               "-title", window]
    if x_socket_dir_read_only(socket_dir):
        cmd += ["-nolisten", "unix"]
    return cmd


def x_screen_size(testmode: str | Path | None) -> str:
    """The size of the invisible X screen: the display size of the test-mode scenario (its `screen` line), else 640x480.

    An unreadable scenario, or one whose `screen` line the game refuses, gets the default and the game reports it.
    """
    if not testmode:
        return "640x480"
    try:
        width, height = screensize.screen_of(Path(testmode).read_text())
    except (screensize.Error, OSError, UnicodeDecodeError):
        return "640x480"
    return f"{width}x{height}"


def wine_game_command(exe: str, args: list[str], testmode: str | Path | None, display: str) -> list[str]:
    """The Wine command of a game: with an X display and a scenario at another size than 640x480, in a virtual desktop of that size.

    The exe built from the reference branch changes the display mode through DirectDraw, and an X screen with the
    one mode 640x480 gives it none to change to (it faults at start-up); a virtual desktop gives it the sizes.
    """
    size = x_screen_size(testmode)
    if display and size != "640x480":
        return ["wine", "explorer", f"/desktop=ta,{size}", exe, *args]
    return ["wine", exe, *args]


def wine_env(prefix: Path, display: str = "") -> dict[str, str]:
    env = dict(os.environ)
    env.update(WINEPREFIX=str(prefix), WINEARCH=os.environ.get("WINEARCH", "win32"), WINEDLLOVERRIDES="mscoree,mshtml=", WINEDEBUG="-all")
    env.pop("WAYLAND_DISPLAY", None)
    if display:
        env["DISPLAY"] = display
    else:
        env.pop("DISPLAY", None)
    return env


def shown(path: Path) -> str:
    """path relative to the tree when it is inside it, else as it is."""
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


@contextlib.contextmanager
def prefix_lock(out: Path):
    """Hold out/prefix.lock, the pt dir's lock on its template prefixes, for the body; a second process waits for it.

    The descriptor is not inheritable, so a wineserver started under the lock never holds it after this process lets go.
    """
    out.mkdir(parents=True, exist_ok=True)
    path = out / PREFIX_LOCK
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"waiting for another run to make the Wine prefix ({shown(path)})", flush=True)
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def made_prefix(path: Path, stamp: str, version: str, make) -> Path:
    """The prefix at path, made first by make(directory, log) when its stamp file is missing or names another version.

    Under prefix_lock, make builds into path.building with its output in path.log (a file, never a pipe a lingering
    wineserver could hold open), the stamp is written last, and only then is the directory renamed to path. A second
    run waits for the lock and finds the finished prefix, and an interrupted or failed build leaves no prefix at path.
    """
    with prefix_lock(path.parent):
        if (path / stamp).is_file() and (path / stamp).read_text() == version:
            return path
        print(f"making the Wine prefix {shown(path)} ({version})", flush=True)
        building = path.with_name(path.name + ".building")
        shutil.rmtree(building, ignore_errors=True)
        log_path = path.with_name(path.name + ".log")
        try:
            with open(log_path, "w") as log:
                make(building, log)
            if not building.is_dir():
                raise SystemExit(f"making {shown(path)} made no prefix; {shown(log_path)} ends:\n{log_path.read_text()[-2000:]}")
            (building / stamp).write_text(version)
            shutil.rmtree(path, ignore_errors=True)
            os.rename(building, path)
        except BaseException:
            shutil.rmtree(building, ignore_errors=True)
            raise
    return path


def make_template(path: Path, log) -> None:
    """Make a fresh prefix at path whose crashes print winedbg's backtrace to wine.log and end the process."""
    env = wine_env(path)
    subprocess.run(["wineboot", "-i"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    subprocess.run(["wine", "reg", "add", r"HKCU\Software\Wine\WineDbg", "/v", "ShowCrashDialog", "/t",
                    "REG_DWORD", "/d", "0", "/f"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    subprocess.run(["wineserver", "-w"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)


def template_prefix() -> Path:
    """build/playtest/prefix: a fresh 32-bit prefix, made again when Wine changes.

    A crash prints winedbg's backtrace to wine.log and ends the process, rather
    than waiting on Wine's crash dialog.
    """
    version = subprocess.run(["wine", "--version"], capture_output=True, text=True).stdout.strip()
    return made_prefix(OUT / "prefix", WINE_STAMP, f"{version} (template {TEMPLATE_REVISION})", make_template)


def directplay_prefix() -> Path:
    """build/playtest/prefix-directplay: the template with Microsoft's DirectPlay.

    Wine's own dpwsockx (the TCP/IP service provider) is a stub up to Wine 9 at
    least, so multiplayer needs the native DLLs: winetricks' directplay verb takes
    them from the DirectX June 2010 redistributable (from its cache, or downloaded).
    """
    base = template_prefix()
    version = (base / WINE_STAMP).read_text()

    def make(path: Path, log) -> None:
        if not shutil.which("winetricks"):
            raise SystemExit("multiplayer needs winetricks (sudo apt install winetricks) for native DirectPlay")
        subprocess.run(["cp", "-a", str(base), str(path)], check=True)
        env = wine_env(path)
        r = subprocess.run(["winetricks", "-q", "directplay"], env=env, stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT)
        subprocess.run(["wineserver", "-w"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        done = path / "winetricks.log"
        if r.returncode != 0 or not done.exists() or "directplay" not in done.read_text().split():
            log.flush()
            raise SystemExit(f"winetricks directplay failed:\n{Path(log.name).read_text()[-4000:]}")

    return made_prefix(OUT / "prefix-directplay", DIRECTPLAY_STAMP, version, make)


def link_prefix(template: Path, dst: Path) -> None:
    """Make dst a hardlinked copy of the template prefix, with real copies of the files Wine writes.

    Directories are new, so files Wine creates stay out of the template. The registry files
    are rewritten by Wine (found by diffing a run's prefix against the template: only
    system.reg and user.reg change, and drive_c/TotalA_log.txt is created), and
    userdef.reg and .update-timestamp are written when Wine updates a prefix. They are
    copied for real, so that nothing a run does reaches the template.
    """
    subprocess.run(["cp", "-al", str(template), str(dst)], check=True)
    for name in PREFIX_WRITTEN:
        if (template / name).is_file():
            (dst / name).unlink()
            shutil.copy2(template / name, dst / name)


def copy_game(src: Path, dst: Path) -> None:
    for d, dirs, files in os.walk(src):
        rel = Path(d).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            s = Path(d) / f
            if s.stat().st_size >= LINK_SIZE:
                (dst / rel / f).symlink_to(s)
            else:
                shutil.copy2(s, dst / rel / f)


class Instance:
    """One copy of the game: an X server, a prefix, a game directory and a null sink."""

    def __init__(self, run: "Run", index: int):
        self.run = run
        self.index = index
        self.suffix = "" if index == 1 else f"_{index}"
        self.base = run.work / f"i{index}"
        self.prefix = self.base / "prefix"
        self.game = self.base / "game"
        self.game_src = Path()
        self.display = ""
        self.xserver: subprocess.Popen | None = None
        self.x_in_netns = False
        self.wine: subprocess.Popen | None = None
        self.parec: subprocess.Popen | None = None
        self.sink = ""
        self.module = ""
        self.rc: int | None = None
        self.stop_threads = threading.Event()
        self.threads: list[threading.Thread] = []
        self.shot_every = 0.0
        self.shot_event = threading.Event()
        self.sound_seconds = 0
        self.music_seconds = 0
        self.loudest = 0
        self.music: dict[str, float] = {}
        self.music_open: set[str] = set()
        self.last_level = 0
        self.stop_lock = threading.Lock()
        self.stopped = False
        self.quit = False
        self.dumps = 0

    def env(self) -> dict[str, str]:
        env = wine_env(self.prefix, self.display)
        if self.sink:
            env["PULSE_SINK"] = self.sink
        return env

    def wrap(self, cmd: list[str]) -> list[str]:
        return self.run.netns.wrap(cmd) if self.run.netns else cmd

    def x_needs_netns(self, socket_dir: Path = X_SOCKET_DIR) -> bool:
        """Whether the X server and its clients must join the run's namespace: only its abstract socket is left."""
        return self.run.netns is not None and x_socket_dir_read_only(socket_dir)

    def confine(self, cmd: list[str], env: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        """`cmd` and `env` to start the game with: in the container of tools/contain.py (a capped copy of the run's directory is what it can write) when the run is contained."""
        if not getattr(self.run, "contained", False):
            return self.wrap(cmd), env
        kept = {k: v for k, v in env.items() if k in CONTAINED_ENV}
        files = [f"game/{name}" for name in self.kept_files()]
        return contain.command(cmd, work=self.base, read_only=[self.game_src], env=kept, cwd=self.game, keep=files,
                               live=[f for f in files if f.endswith(".txt")], link=("prefix/drive_c",),
                               writable=[f"prefix/{name}" for name in PREFIX_WRITTEN], stoppable=True)

    def kept_files(self) -> list[str]:
        """What the run's directory keeps of the game directory, as paths below it (`views` is a directory)."""
        names = list(self.run.recordings()) if self.index == 1 else []
        if self.run.testmode:
            names += [*TESTMODE_FILES, "views", *self.run.collect]
        return names

    def xwrap(self, cmd: list[str]) -> list[str]:
        return self.wrap(cmd) if self.x_in_netns else cmd

    def prepare(self, template: Path, game_src: Path, reg: list[str], files: dict[str, str]) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        self.game_src = game_src
        link_prefix(template, self.prefix)
        copy_game(game_src, self.game)
        for stale in ("trace.txt", "sound.txt", "display.txt", "displaylist.txt", "dump.txt", "blockptrs.txt", "commands.txt", *self.run.recordings()):
            (self.game / stale).unlink(missing_ok=True)
        shutil.rmtree(self.game / "frames", ignore_errors=True)
        shutil.rmtree(self.game / "views", ignore_errors=True)
        for dest, _ in self.run.put:
            (self.game / dest).unlink(missing_ok=True)
        for path in self.run.collect:
            (self.game / path).unlink(missing_ok=True)
        exe = self.run.exes[min(self.index, len(self.run.exes)) - 1]
        shutil.copy2(exe, self.game / "TotalA.exe")
        if runs_wasm_modules(exe) and not self.run.native_modules:
            for name in wasm_runtime(exe.parent):
                shutil.copy2(exe.parent / name, self.game / name)
        for name in ACCESS_LOG_FILES:
            if (exe.parent / name).is_file():
                shutil.copy2(exe.parent / name, self.game / name)
        if self.run.testmode:
            shutil.copyfile(self.run.testmode, self.game / "testmode.txt")
            commit = self.run.exes[min(self.index, len(self.run.exes)) - 1].parent / "commit.txt"
            if commit.is_file():
                shutil.copyfile(commit, self.game / "commit.txt")
            for dest, src in self.run.put:
                (self.game / dest).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, self.game / dest)
        for name, text in files.items():
            (self.game / name).write_text(text.replace("\\n", "\r\n"))
        if reg:
            regfile = self.base / "settings.reg"
            regfile.write_text("REGEDIT4\r\n\r\n" + "\r\n".join(reg) + "\r\n")
            env = wine_env(self.prefix)
            subprocess.run(self.wrap(["wine", "regedit", "/S", "Z:" + str(regfile).replace("/", "\\")]), env=env,
                           capture_output=True)
            subprocess.run(self.wrap(["wineserver", "-w"]), env=env)

    def start_x(self) -> None:
        if self.run.window and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            raise RuntimeError("Xephyr needs a desktop to open its window on (DISPLAY is not set)")
        self.x_in_netns = self.x_needs_netns()
        if self.run.window and self.x_in_netns:
            raise RuntimeError("--window can't show a multiplayer run on WSL, where /tmp/.X11-unix is read-only: "
                               "one instance's Xephyr could take :0 and the other's would open inside it")
        r, w = os.pipe()
        title = f"TA play test: {self.run.name}{self.suffix}" if self.run.window else None
        cmd = x_command(title, w, size=x_screen_size(self.run.testmode))
        self.xserver = subprocess.Popen(
            self.xwrap(cmd), pass_fds=(w,), stdout=(self.run.out / f"xserver{self.suffix}.log").open("w"),
            stderr=subprocess.STDOUT, start_new_session=True)
        os.close(w)
        with os.fdopen(r) as f:
            num = f.readline().strip()
        if not num.isdigit():
            raise RuntimeError(f"{cmd[0]} did not start (see xserver.log)")
        self.display = f":{num}"
        deadline = time.time() + 10
        while subprocess.run(self.xwrap(["xdpyinfo"]), env={**os.environ, "DISPLAY": self.display},
                             capture_output=True).returncode != 0:
            if time.time() > deadline:
                raise RuntimeError(f"X server {self.display} does not answer")
            time.sleep(0.2)

    def start_sink(self) -> None:
        name = f"bt_playtest_{os.getpid()}_{self.run.number}_{self.index}"
        r = subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={name}",
                            f"sink_properties=device.description={name}"], capture_output=True, text=True)
        if r.returncode != 0:
            self.run.note(f"no audio sink ({r.stderr.strip()}): the game's sound goes to the desktop")
            return
        self.module, self.sink = r.stdout.strip(), name
        self.parec = subprocess.Popen(
            ["parec", f"--device={name}.monitor", "--format=s16le", "--rate=8000", "--channels=1", "--raw"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        self.thread(self.audio_loop)

    def start(self, debug: str) -> None:
        with _live_lock:
            _live.append(self)
        if not self.run.testmode or self.run.xserver:
            self.start_x()
        if not self.run.testmode:
            self.start_sink()
        (self.run.out / f"exe{self.suffix}.sha256").write_text(
            subprocess.run(["sha256sum", str(self.game / "TotalA.exe")], capture_output=True,
                           text=True).stdout)
        env = self.env()
        env["WINEDEBUG"] = debug
        exe = "Z:" + str(self.game / "TotalA.exe").replace("/", "\\")
        args = ["-testmode", "testmode.txt"] if self.run.testmode else []
        if self.run.testmode and self.run.testdump is not None:
            args += ["-testdump", str(self.run.testdump)]
        if self.run.testmode and self.run.testdisplay is not None:
            args += ["-testdisplay", self.run.testdisplay]
        if self.run.testmode and self.run.testreplay is not None:
            args += ["-testreplay", self.run.testreplay]
        if self.run.testmode and self.run.testpresent is not None:
            args += ["-testpresent", self.run.testpresent]
        if self.run.testmode and self.run.testfeed is not None:
            args += ["-testfeed", self.run.testfeed]
        if self.run.testmode and self.run.testmodule is not None:
            args += ["-testmodule", self.run.testmodule]
        if self.run.testmode and self.run.testcommands:
            args += ["-testcommands", TESTCOMMANDS_FILE]
        if self.run.testmode and self.run.testrecord:
            args += ["-testrecord"]
        if self.run.testmode:
            args += [POISON_SWITCH if self.run.poison else ZERO_FILL_SWITCH]
        args += modules_switches(self.run.exes[min(self.index, len(self.run.exes)) - 1], self.run.native_modules, self.run.modules)
        if self.run.windowed:
            args += ["-d"]
        if self.dumps_frames():
            args += [FRAMEDUMP_SWITCH]
        if self.run.record and self.index == 1:
            args += [RECORD_SWITCH, self.run.record]
        if self.run.testmode and self.run.blockscan:
            args += ["-blockscan" if self.run.blockscan == 1 else f"-blockscan={self.run.blockscan}"]
            if self.run.blockscan_verify:
                args += ["-blockscanverify"]
        cmd, env = self.confine(wine_game_command(exe, args, self.run.testmode, self.display), env)
        stdin = subprocess.PIPE if getattr(self.run, "contained", False) else subprocess.DEVNULL
        self.wine = subprocess.Popen(cmd, cwd=self.game, env=env, start_new_session=True, stdin=stdin,
                                     stdout=(self.run.out / f"wine{self.suffix}.log").open("w"),
                                     stderr=subprocess.STDOUT)
        if self.run.testmode:
            self.run.note(f"  game{self.suffix} started headless, pid {self.wine.pid}")
        else:
            self.run.note(f"  game{self.suffix} started on display {self.display}, pid {self.wine.pid}"
                          + (f", sound to {self.sink}" if self.sink else ""))
        self.thread(self.files_loop)
        if not self.run.testmode:
            self.thread(self.shots_loop)

    def dumps_frames(self) -> bool:
        return self.run.framedump and runs_wasm_modules(self.run.exes[min(self.index, len(self.run.exes)) - 1])

    def dump(self, name: str) -> None:
        """Ask the host for a frame dump with its reserved key and move the file it writes to <run>/<name>.bin."""
        frames = self.game / "frames"
        src = frames / f"{self.dumps}.bin"
        deadline = time.time() + FRAMEDUMP_TIMEOUT
        while True:
            self.xdo("key", FRAMEDUMP_KEY)
            retry = time.time() + FRAMEDUMP_RETRY
            while time.time() < min(retry, deadline) and not complete_dump(src):
                self.run.check_alive()
                time.sleep(0.2)
            if complete_dump(src):
                break
            if time.time() >= deadline:
                raise StepFailed(f"no frame dump {src.name} within {FRAMEDUMP_TIMEOUT:g}s of {FRAMEDUMP_KEY}")
        shutil.move(str(src), self.run.out / f"{name}.bin")
        time.sleep(0.3)
        later = sorted(frames.glob("*.bin"), key=lambda f: int(f.stem))
        self.dumps = max([self.dumps + 1] + [int(f.stem) + 1 for f in later])
        for extra in later:
            extra.unlink(missing_ok=True)

    def thread(self, fn) -> None:
        t = threading.Thread(target=fn, daemon=True)
        t.start()
        self.threads.append(t)


    def alive(self) -> bool:
        """Is the game running? Notes its exit code when it has ended by itself."""
        if self.wine is None:
            return False
        if self.wine.poll() is None:
            return True
        if not self.stopped:
            self.rc = self.wine.returncode
        return False

    def audio_loop(self) -> None:
        log = (self.run.out / f"audio{self.suffix}.log").open("w")
        log.write("# second, RMS of the game's output (16-bit), music files open\n")
        n = 0
        while not self.stop_threads.is_set() and self.parec and self.parec.stdout:
            chunk = self.parec.stdout.read(16000)
            if not chunk:
                break
            samples = memoryview(chunk).cast("h") if len(chunk) % 2 == 0 else memoryview(chunk[:-1]).cast("h")
            rms = int((sum(s * s for s in samples) / max(1, len(samples))) ** 0.5)
            n += 1
            self.last_level = rms
            self.loudest = max(self.loudest, rms)
            if rms > SOUND_LEVEL:
                self.sound_seconds += 1
                if self.music_open:
                    self.music_seconds += 1
            log.write(f"{n} {rms} {' '.join(sorted(self.music_open))}\n")
            log.flush()

    def files_loop(self) -> None:
        """Note the music files the game's processes hold open (GOG's win32.dll plays them)."""
        log = (self.run.out / f"files{self.suffix}.log").open("w")
        prefix = str(self.prefix)
        server_pids: list[int] = []
        last_scan = 0.0
        while not self.stop_threads.wait(1.0):
            if time.time() - last_scan > 10:
                server_pids, last_scan = prefix_pids(prefix), time.time()
            pids = list(server_pids)
            if self.wine and self.wine.poll() is None:
                pids.append(self.wine.pid)
            now = set()
            for pid in pids:
                try:
                    fds = os.listdir(f"/proc/{pid}/fd")
                except OSError:
                    continue
                for fd in fds:
                    try:
                        target = os.readlink(f"/proc/{pid}/fd/{fd}")
                    except OSError:
                        continue
                    m = re.search(r"/music/([^/]+\.mp3)$", target, re.I)
                    if m:
                        now.add(m.group(1))
            for track in sorted(now - self.music_open):
                t = time.time() - self.run.t0
                self.music.setdefault(track, t)
                log.write(f"{t:8.1f}s opened music/{track}\n")
            for track in sorted(self.music_open - now):
                log.write(f"{time.time() - self.run.t0:8.1f}s closed music/{track}\n")
            log.flush()
            self.music_open = now

    def shots_loop(self) -> None:
        while not self.stop_threads.is_set():
            if self.shot_every <= 0:
                self.shot_event.wait(1.0)
                self.shot_event.clear()
                continue
            if self.stop_threads.wait(self.shot_every):
                break
            if self.shot_every > 0 and self.alive():
                self.shot(f"auto_{int(time.time() - self.run.t0):05d}{self.suffix}", jpeg=True)


    def xdo(self, *args: str) -> None:
        subprocess.run(self.xwrap(["xdotool", *args]), env={**os.environ, "DISPLAY": self.display}, capture_output=True)

    def grab(self) -> Gray | None:
        try:
            r = subprocess.run(self.xwrap(["import", "-window", "root", "-colorspace", "Gray", "-depth", "8", "pgm:-"]),
                               env={**os.environ, "DISPLAY": self.display}, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            return None
        return Gray.parse_pgm(r.stdout)

    def windows(self) -> list[tuple[str, int, int]]:
        """The (title, width, height) of each visible top-level window on this display."""
        env = {**os.environ, "DISPLAY": self.display}

        def xdo_out(*args: str) -> str:
            try:
                return subprocess.run(self.xwrap(["xdotool", *args]), env=env, capture_output=True, text=True,
                                      timeout=15).stdout
            except subprocess.TimeoutExpired:
                return ""

        found = []
        for wid in xdo_out("search", "--onlyvisible", "--maxdepth", "1", "--name", ".").split():
            geo = dict(l.split("=", 1) for l in xdo_out("getwindowgeometry", "--shell", wid).split() if "=" in l)
            if "WIDTH" in geo and "HEIGHT" in geo:
                found.append((xdo_out("getwindowname", wid).strip(), int(geo["WIDTH"]), int(geo["HEIGHT"])))
        return found

    def error_dialog(self) -> tuple[str, str, str] | None:
        """The (kind, title, text) of an error dialog this game shows, or None; the text is "" when wine.log has none."""
        try:
            data = contain.read_file(self.base, Path("game") / "trace.txt")
            started = ticks_started(data.decode(errors="replace")) if data is not None else False
        except OSError:
            started = False
        found = classify_dialog(self.windows(), started)
        if found is None:
            return None
        try:
            log = (self.run.out / f"wine{self.suffix}.log").read_text(errors="replace")
        except OSError:
            log = ""
        return found[0], found[1], dialog_text(log)

    def shot(self, name: str, jpeg: bool = False) -> None:
        if not self.display:
            return
        path = self.run.out / (name + (".jpg" if jpeg else ".png"))
        quality = ["-quality", "80"] if jpeg else []
        subprocess.run(self.xwrap(["import", "-window", "root", *quality, str(path)]), env={**os.environ, "DISPLAY": self.display},
                       capture_output=True, timeout=30)


    def stop(self) -> None:
        """Stop everything this instance started; safe to call twice and from two threads."""
        with self.stop_lock:
            if self.stopped:
                return
            self.stopped = True
            self._stop()

    def _stop(self) -> None:
        self.stop_threads.set()
        self.shot_event.set()
        if getattr(self.run, "contained", False) and self.wine and self.wine.poll() is None:
            contain.stop(self.wine)
            try:
                self.wine.wait(CONTAINED_STOP_SECONDS)
            except subprocess.TimeoutExpired:
                pass
        if self.prefix.exists():
            try:
                subprocess.run(self.wrap(["wineserver", "-k"]), env=wine_env(self.prefix), capture_output=True, timeout=30)
            except subprocess.TimeoutExpired:
                pass
        for p in (self.wine, self.parec, self.xserver):
            if p and p.poll() is None:
                try:
                    p.wait(3 if p is self.wine else 0.1)
                    continue
                except subprocess.TimeoutExpired:
                    pass
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except OSError:
                    pass
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except OSError:
                        pass
        for pid in prefix_pids(str(self.prefix)):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if self.module:
            subprocess.run(["pactl", "unload-module", self.module], capture_output=True)
            self.module = ""
        with _live_lock:
            if self in _live:
                _live.remove(self)

    def collect_traces(self) -> None:
        """Copy the files the game wrote to the run's directory, as contain.copy_file reads them (no link, regular files, capped)."""
        def keep(name: str) -> bool:
            if not contain.copy_file(self.base, Path("game") / name, self.run.out / name):
                return False
            self.run.notes.append(f"{name}: {self.run.out / name}")
            return True

        try:
            if self.index == 1:
                for name in self.run.recordings():
                    keep(name)
            if not self.run.testmode:
                return
            for name in TESTMODE_FILES:
                keep(name)
            if contain.copy_tree(self.base, Path("game") / "views", self.run.out / "views"):
                self.run.notes.append(f"views: {self.run.out / 'views'}")
            crash = contain.read_file(self.base, Path("game") / CRASH_FILE, contain.CRASH_CAP)
            if crash is not None:
                self.run.notes.append(f"{CRASH_FILE}{self.suffix}: " + "; ".join(crash.decode(errors="replace").split("\n")).strip("; "))
            for name in self.run.collect:
                keep(name)
        except contain.TooBig as e:
            self.run.notes.append(f"a file of the game is over its size cap: {e}")

    def clean(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)


def prefix_pids(prefix: str) -> list[int]:
    """The processes whose WINEPREFIX is this prefix."""
    want = f"WINEPREFIX={prefix}".encode()
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            env = Path(f"/proc/{d}/environ").read_bytes()
        except OSError:
            continue
        if want in env.split(b"\0"):
            out.append(int(d))
    return out


def stop_all(*_args) -> None:
    with _live_lock:
        live = list(_live)
        holders = list(_holders)
    for inst in live:
        try:
            inst.stop()
        except Exception:
            pass
    for holder in holders:
        holder.stop()


@dataclass
class Scenario:
    name: str
    lines: list[tuple[int, list[str]]]
    labels: dict[str, int]
    instances: int = 1
    directplay: bool = False
    reg: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)
    timeout: float = 3600.0


def load_scenario(name: str) -> Scenario:
    path = SCENARIOS / f"{name}.txt"
    if not path.exists():
        raise SystemExit(f"no scenario {path.relative_to(ROOT)} (see --list)")
    sc = Scenario(name, [], {})
    regs: dict[str, list[str]] = {}
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        words = raw.split("#", 1)[0].split()
        if not words:
            continue
        cmd = words[0]
        if cmd == "instances":
            sc.instances = int(words[1])
        elif cmd == "directplay":
            sc.directplay = True
        elif cmd == "timeout":
            sc.timeout = float(words[1]) * 60
        elif cmd == "reg":
            key, _, val_name = words[1].rpartition("/")
            full = REGKEY + ("\\" + key.replace("/", "\\") if key else "")
            if words[2] == "dword":
                value = f"dword:{int(words[3], 0):08x}"
            else:
                value = '"' + " ".join(words[3:]).replace("\\", "\\\\").replace('"', '\\"') + '"'
            regs.setdefault(full, []).append(f'"{val_name}"={value}')
        elif cmd == "file":
            sc.files[words[1]] = " ".join(words[2:])
        elif cmd == "label":
            sc.labels[words[1]] = len(sc.lines)
        else:
            sc.lines.append((n, words))
    for key, values in regs.items():
        sc.reg += [f"[{key}]", *values, ""]
    return sc


STEPS = {
    "start": 0, "sleep": 1, "click": 2, "sclick": 2, "dclick": 2, "hold": 2, "drag": 4, "move": 2,
    "key": 1, "keyhold": 2, "type": 1, "chat": 1, "shot": 1, "every": 1, "waitfor": 2, "trywait": 2,
    "until": 3, "ifmatch": 2, "ifnot": 2, "expect": 1, "repeat": 2, "alive": 0, "on": 2, "goto": 1,
    "waitexit": 1, "music": 1, "note": 1, "fail": 1, "stop": 0,
}
SCREEN_ARG = {"waitfor", "trywait", "until", "ifmatch", "ifnot", "expect", "on"}


def check_scenario(sc: Scenario, screens: dict[str, Screen]) -> None:
    """Refuse a scenario with a step, screen, label or instance that does not exist,
    before any run starts."""

    def check(n: int, words: list[str]) -> None:
        if words and words[0].startswith("@"):
            if not words[0][1:].isdigit() or not 1 <= int(words[0][1:]) <= sc.instances:
                raise SystemExit(f"{sc.name}.txt:{n}: no instance {words[0]}")
            words = words[1:]
        if not words or words[0] not in STEPS:
            raise SystemExit(f"{sc.name}.txt:{n}: unknown step {' '.join(words)!r}")
        cmd, args = words[0], words[1:]
        if len(args) < STEPS[cmd]:
            raise SystemExit(f"{sc.name}.txt:{n}: {cmd} needs {STEPS[cmd]} argument(s)")
        if cmd in SCREEN_ARG and args[0] not in screens:
            raise SystemExit(f"{sc.name}.txt:{n}: unknown screen {args[0]} (tools/playtest/screens.txt)")
        if cmd == "goto" or (cmd == "on" and args[1] != "off"):
            label = args[0] if cmd == "goto" else args[2] if len(args) > 2 else ""
            if label not in sc.labels:
                raise SystemExit(f"{sc.name}.txt:{n}: no label {label!r}")
        nested = {"until": 2, "repeat": 1, "ifmatch": 1, "ifnot": 1}.get(cmd)
        if nested is not None:
            for part in " ".join(args[nested:]).split(";"):
                if part.strip():
                    check(n, part.split())

    if not any(words == ["start"] or words[:1] == ["start"] for _, words in sc.lines):
        raise SystemExit(f"{sc.name}.txt: no start step")
    for n, words in sc.lines:
        check(n, words)


def list_scenarios() -> None:
    for path in sorted(SCENARIOS.glob("*.txt")):
        if path.name == "screens.txt":
            continue
        first = next((l[1:].strip() for l in path.read_text().splitlines() if l.startswith("#")), "")
        print(f"{path.stem:12} {first}")


class StepFailed(Exception):
    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind


CRASH_FILE = "crash.txt"
TESTMODE_FILES = ("trace.txt", "sound.txt", "display.txt", "displaylist.txt", "dump.txt", "blockptrs.txt", "commands.txt", "presentation.bin", "scopes.txt", CRASH_FILE)
DEBUG_SCREEN = "-all,err+seh,+msgbox"
DEBUG_TESTMODE = "-all,+seh,+msgbox"
DIALOG_POLL_SECONDS = 5
CRT_DIALOG_TITLE = "Microsoft Visual C++ Runtime Library"
FATAL_DIALOG_TITLE = "Cavedog"
DIALOG_SIZE = (100, 40, 420, 220)


def ticks_started(trace: str) -> bool:
    """Whether a trace.txt holds a tick row yet (a line `<tick> <phase> <hash>`)."""
    return re.search(r"^\d+ \S+ [0-9a-f]+$", trace, re.M) is not None


def classify_dialog(windows: list[tuple[str, int, int]], started: bool) -> tuple[str, str] | None:
    """The (kind, title) of an error dialog among visible top-level windows (title, width, height), or None.

    The CRT and fatal-error boxes are known by title. The DirectX box takes the game window's own
    title, so it is any dialog-sized window before the first tick; after that only the known titles count.
    """
    for title, _, _ in windows:
        if CRT_DIALOG_TITLE in title:
            return "dialog-crt", title
        if title == FATAL_DIALOG_TITLE:
            return "dialog-cavedog", title
    if not started:
        lo_w, lo_h, hi_w, hi_h = DIALOG_SIZE
        for title, w, h in windows:
            if lo_w <= w <= hi_w and lo_h <= h <= hi_h:
                return "dialog-directx", title
    return None


MSGBOX_TEXT = re.compile(r'trace:msgbox:MSGBOX_OnInit L"((?:[^"\\]|\\.)*)"')
DEBUGSTR_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def dialog_text(wine_log: str) -> str:
    """The text of the last message box in a wine.log taken with the msgbox channel on, whitespace collapsed; "" if none.

    Wine's debugstr_w writes the text as L"...", with \\n, \\", \\\\ and \\xxxx (four hex digits) escapes.
    """
    found = MSGBOX_TEXT.findall(wine_log)
    if not found:
        return ""
    text = re.sub(r"\\([nrt\"\\]|[0-9a-fA-F]{4})",
                  lambda m: DEBUGSTR_ESCAPES[m[1]] if m[1] in DEBUGSTR_ESCAPES else chr(int(m[1], 16)), found[-1])
    return " ".join(text.split())


class Interrupted(Exception):
    pass


class GotoLabel(Exception):
    def __init__(self, label: str):
        self.label = label


class Run:
    def __init__(self, number: int, name: str, scenario: Scenario, exes: list[Path], exe_tag: str, session: Path,
                 screens: dict[str, Screen], debug: str, window: bool = False, testmode: Path | None = None,
                 testdump: int | None = None, poison: bool = False, blockscan: int = 0,
                 windowed: bool = False, put: list[tuple[str, Path]] | None = None,
                 collect: list[str] | None = None, xserver: bool = False, native_modules: bool = False,
                 framedump: bool = False, blockscan_verify: bool = False, record: str | None = None,
                 testdisplay: str | None = None, testreplay: str | None = None, testcommands: bool = False,
                 testrecord: bool = False, testpresent: str | None = None, testfeed: str | None = None,
                 testmodule: str | None = None, modules: str | None = None):
        self.number = number
        self.name = name
        self.scenario = scenario
        self.exes = exes
        self.exe_tag = exe_tag
        self.out = session / name
        self.work = OUT / "work" / f"{session.name}-{name}"
        self.screens = screens
        self.debug = debug
        self.window = window
        self.testmode = testmode
        self.testdump = testdump
        self.testdisplay = testdisplay
        self.testreplay = testreplay
        self.testcommands = testcommands
        self.testrecord = testrecord
        self.testpresent = testpresent
        self.testfeed = testfeed
        self.testmodule = testmodule
        self.poison = poison
        self.blockscan = blockscan
        self.blockscan_verify = blockscan_verify
        self.windowed = windowed
        self.xserver = xserver
        self.native_modules = native_modules
        self.modules = modules
        self.framedump = framedump
        self.record = record
        self.put = put or []
        self.collect = collect or []
        self.instances = [Instance(self, i + 1) for i in range(scenario.instances)]
        self.netns: NetNamespace | None = None
        self.contained = contain.enabled()
        if self.contained:
            if testmode is None or self.needs_netns() or xserver:
                raise SystemExit("a contained run (BT_CONTAIN=1) is a single-instance test-mode run without a display")
            try:
                contain.check()
            except contain.Refused as e:
                raise SystemExit(f"contained run refused: {e}")
        self.t0 = time.time()
        self.log = None
        self.watch: dict[str, str] = {}
        self.result = "not run"
        self.reason = ""
        self.kind = ""
        self.notes: list[str] = []
        self.events: list[str] = []
        self.started = False
        self.duration = 0.0

    def recordings(self) -> list[str]:
        """The file the game writes for --record, as a list (empty without it)."""
        return [f"replay-{self.record.split(':')[0]}.txt"] if self.record else []

    def needs_netns(self) -> bool:
        return self.scenario.instances > 1 or self.scenario.directplay

    def note(self, text: str) -> None:
        line = f"{log_time(self.t0)} {text}"
        if self.log:
            self.log.write(line + "\n")
            self.log.flush()

    def inst(self, words: list[str], default: Instance | None) -> tuple[Instance, list[str]]:
        if words and words[0].startswith("@"):
            return self.instances[int(words[0][1:]) - 1], words[1:]
        return default or self.instances[0], words

    def screen(self, name: str) -> Screen:
        if name not in self.screens:
            raise SystemExit(f"{self.scenario.name}: unknown screen {name} (tools/playtest/screens.txt)")
        return self.screens[name]

    def on_screen(self, inst: Instance, name: str, img: Gray | None = None) -> bool:
        img = img or inst.grab()
        return bool(img) and self.screen(name).matches(img)

    def check_watch(self) -> None:
        """Jump to a watched screen's label when it shows (a victory screen, say)."""
        if not self.watch:
            return
        for inst in self.instances:
            if not inst.alive():
                continue
            img = inst.grab()
            if not img:
                continue
            for name, label in list(self.watch.items()):
                if self.screen(name).matches(img):
                    del self.watch[name]
                    self.note(f"  {name} on screen{inst.suffix}: goto {label}")
                    self.events.append(f"{name} at {log_time(self.t0).strip()}")
                    raise GotoLabel(label)

    def wait(self, seconds: float) -> None:
        end = time.time() + seconds
        while True:
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(POLL, left))
            self.check_watch()
            self.check_alive()

    def check_alive(self) -> None:
        if _interrupted.is_set():
            raise Interrupted()
        for inst in self.instances:
            if inst.wine is not None and not inst.stopped and not inst.quit and not inst.alive():
                raise StepFailed(f"the game{inst.suffix} exited unexpectedly (exit code {inst.rc})")

    def waitfor(self, inst: Instance, name: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            img = inst.grab()
            if img and self.screen(name).matches(img):
                self.note(f"  {name} on screen{inst.suffix}")
                return True
            self.check_watch()
            self.check_alive()
            time.sleep(0.5)
        self.note(f"  {name} not seen in {timeout:g}s")
        inst.shot(f"timeout_{name}{inst.suffix}")
        return False

    def step(self, words: list[str], default: Instance | None = None) -> None:
        """Run one step; `@<n>` before it picks the instance (default: the enclosing step's, or 1)."""
        inst, words = self.inst(words, default)
        cmd, args = words[0], words[1:]
        if cmd == "start":
            debug = args[0] if args else self.debug
            for i in self.instances:
                i.start(debug)
            self.started = True
        elif cmd == "sleep":
            self.wait(float(args[0]))
        elif cmd == "click":
            button = args[2] if len(args) > 2 else "1"
            inst.xdo("mousemove", args[0], args[1], "sleep", "0.15", "mousedown", button, "sleep", "0.12",
                     "mouseup", button)
        elif cmd == "sclick":
            inst.xdo("mousemove", args[0], args[1], "sleep", "0.15", "keydown", "shift", "sleep", "0.05",
                     "mousedown", "1", "sleep", "0.12", "mouseup", "1", "sleep", "0.05", "keyup", "shift")
        elif cmd == "dclick":
            inst.xdo("mousemove", args[0], args[1], "sleep", "0.15", "click", "--repeat", "2", "--delay", "120",
                     "1")
        elif cmd == "hold":
            inst.xdo("mousemove", args[0], args[1], "sleep", "0.15", "mousedown", "1", "sleep",
                     args[2] if len(args) > 2 else "0.5", "mouseup", "1")
        elif cmd == "drag":
            x1, y1, x2, y2 = (int(a) for a in args[:4])
            inst.xdo("mousemove", str(x1), str(y1), "sleep", "0.15", "mousedown", "1", "sleep", "0.2",
                     "mousemove", str((x1 + x2) // 2), str((y1 + y2) // 2), "sleep", "0.2",
                     "mousemove", str(x2), str(y2), "sleep", "0.3", "mouseup", "1")
        elif cmd == "move":
            inst.xdo("mousemove", args[0], args[1])
        elif cmd == "key":
            inst.xdo("key", "--delay", "100", *args)
        elif cmd == "keyhold":
            inst.xdo("keydown", args[0], "sleep", args[1], "keyup", args[0])
        elif cmd == "type":
            inst.xdo("type", "--delay", "100", " ".join(args))
        elif cmd == "chat":
            inst.xdo("key", "Return")
            time.sleep(0.4)
            inst.xdo("type", "--delay", "100", " ".join(args))
            time.sleep(0.2)
            inst.xdo("key", "Return")
            time.sleep(0.4)
        elif cmd == "shot":
            inst.shot(args[0] + inst.suffix)
            if inst.dumps_frames() and args[1:] != ["nodump"]:
                inst.dump(args[0] + inst.suffix)
        elif cmd == "every":
            inst.shot_every = float(args[0])
            inst.shot_event.set()
        elif cmd == "waitfor":
            if not self.waitfor(inst, args[0], float(args[1])):
                raise StepFailed(f"{args[0]} not seen in {args[1]}s")
        elif cmd == "trywait":
            self.waitfor(inst, args[0], float(args[1]))
        elif cmd == "until":
            deadline = time.time() + float(args[1])
            while not self.on_screen(inst, args[0]):
                if time.time() > deadline:
                    inst.shot(f"timeout_{args[0]}{inst.suffix}")
                    raise StepFailed(f"{args[0]} not seen in {args[1]}s")
                self.check_alive()
                for st in " ".join(args[2:]).split(";"):
                    if st.strip():
                        self.step(st.split(), inst)
            self.note(f"  {args[0]} on screen{inst.suffix}")
        elif cmd == "ifmatch":
            if self.on_screen(inst, args[0]):
                self.note(f"  {args[0]} on screen: {' '.join(args[1:])}")
                self.step(args[1:], inst)
            else:
                self.note(f"  {args[0]} not on screen")
        elif cmd == "ifnot":
            if not self.on_screen(inst, args[0]):
                self.note(f"  {args[0]} not on screen: {' '.join(args[1:])}")
                self.step(args[1:], inst)
            else:
                self.note(f"  {args[0]} on screen")
        elif cmd == "expect":
            if not self.on_screen(inst, args[0]):
                inst.shot(f"expect_{args[0]}{inst.suffix}")
                raise StepFailed(f"{args[0]} not on screen")
        elif cmd == "repeat":
            for _ in range(int(args[0])):
                for st in " ".join(args[1:]).split(";"):
                    if st.strip():
                        self.step(st.split(), inst)
        elif cmd == "alive":
            self.check_alive()
        elif cmd == "on":
            if args[1] == "off":
                self.watch.pop(args[0], None)
            else:
                self.screen(args[0])
                self.watch[args[0]] = args[2]
        elif cmd == "goto":
            raise GotoLabel(args[0])
        elif cmd == "waitexit":
            deadline = time.time() + float(args[0])
            next_poll = time.time() + DIALOG_POLL_SECONDS
            while time.time() < deadline and any(i.alive() for i in self.instances):
                time.sleep(0.5)
                if time.time() >= next_poll:
                    next_poll = time.time() + DIALOG_POLL_SECONDS
                    for i in self.instances:
                        found = not self.testmode and i.alive() and i.error_dialog()
                        if found:
                            self.note(f"  error dialog{i.suffix}: {found[0]}, window title \"{found[1]}\", text \"{found[2]}\"")
                            raise StepFailed(f"the game{i.suffix} shows an error dialog ({found[0]}, "
                                             f"window title \"{found[1]}\", text \"{found[2]}\")", found[0])
            for i in self.instances:
                if i.alive():
                    raise StepFailed(f"the game{i.suffix} still runs after {args[0]}s")
                self.note(f"  exited{i.suffix}, exit code {i.rc}")
                i.quit = True
                if i.rc != 0:
                    raise StepFailed(f"the game{i.suffix} exited with code {i.rc}")
        elif cmd == "music":
            self.music(inst, float(args[0]))
        elif cmd == "note":
            self.notes.append(" ".join(args))
        elif cmd == "fail":
            raise StepFailed(" ".join(args))
        elif cmd == "stop":
            for i in self.instances:
                i.alive()
                i.stop()
        else:
            raise SystemExit(f"{self.scenario.name}: unknown step {cmd}")

    def music(self, inst: Instance, timeout: float) -> None:
        """Wait until the game holds a music track open and its sink carries sound."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if inst.music_open and inst.last_level > SOUND_LEVEL:
                track = ", ".join(sorted(inst.music_open))
                self.note(f"  music: {track} open, level {inst.last_level}")
                self.events.append(f"heard {track} at {log_time(self.t0).strip()}")
                return
            self.check_alive()
            time.sleep(0.5)
        what = "no music file open" if not inst.music_open else f"{', '.join(inst.music_open)} open but silent"
        if not inst.sink:
            what += " (no audio sink to measure)"
        raise StepFailed(f"music: {what} after {timeout:g}s")

    def execute(self, template: Path, game_src: Path) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        self.log = (self.out / "steps.log").open("w")
        self.note(f"run {self.name}: {', '.join(map(str, self.exes))} ({self.exe_tag}), "
                  f"scenario {self.scenario.name}")
        try:
            if self.needs_netns():
                self.netns = NetNamespace()
                self.netns.start()
            for inst in self.instances:
                inst.prepare(template, game_src, self.scenario.reg, self.scenario.files)
            self.t0 = time.time()
            pc = 0
            lines = self.scenario.lines
            while pc < len(lines):
                n, words = lines[pc]
                pc += 1
                if time.time() - self.t0 > self.scenario.timeout:
                    raise StepFailed(f"the scenario's {self.scenario.timeout / 60:g} minutes are up")
                self.note(" ".join(words))
                try:
                    if self.started:
                        self.check_watch()
                    self.step(words)
                except GotoLabel as g:
                    if g.label not in self.scenario.labels:
                        raise SystemExit(f"{self.scenario.name}: no label {g.label}")
                    pc = self.scenario.labels[g.label]
                except StepFailed as e:
                    raise StepFailed(f"line {n} ({' '.join(words)}): {e}", e.kind) from None
            self.result = "PASS"
        except Interrupted:
            self.result, self.reason = "INTERRUPTED", "stopped by a signal"
        except StepFailed as e:
            self.result, self.reason, self.kind = "FAIL", str(e), e.kind
            for inst in self.instances:
                if inst.alive():
                    inst.shot(f"failed{inst.suffix}")
        except (Exception, SystemExit) as e:
            self.result, self.reason = "ERROR", f"{type(e).__name__}: {e}"
        finally:
            self.duration = time.time() - self.t0
            for inst in self.instances:
                inst.alive()
                inst.stop()
                inst.collect_traces()
            if self.netns:
                self.netns.stop()
            self.check_wine_logs()
            self.check_caps()
            self.note(f"result: {self.result} {self.reason}")
            self.log.close()
            self.write_result()

    def check_caps(self) -> None:
        """Fail a run whose contained game hit a cap, or left no report that it did not (tools/contain.py)."""
        if not getattr(self, "contained", False):
            return
        for inst in self.instances:
            if inst.wine is None:
                continue
            report = contain.usage(inst.base)
            if report:
                peak = report["peak"]
                self.notes.append(f"contained{inst.suffix}: peak {peak['bytes']} bytes in {peak['files']} files of work directory and /tmp, "
                                  f"{peak['tasks']} processes and threads, {peak['output']} bytes of output, {peak['kept']} bytes copied back")
            problem = contain.outcome(inst.base)
            if problem and self.result != "INTERRUPTED":
                self.reason = f"{problem}; {self.reason}" if self.reason and contain.CAP_REASON not in self.reason else problem
                self.result, self.kind = "FAIL", "cap"

    def check_wine_logs(self) -> None:
        for inst in self.instances:
            path = self.out / f"wine{inst.suffix}.log"
            if not path.exists():
                continue
            text = path.read_text(errors="replace")
            crash = re.findall(r"^.*(?:Unhandled exception|Unhandled page fault|page fault on).*$", text, re.M)
            errs = [l for l in text.splitlines() if re.match(r"^[0-9a-f]{4}:err:", l)]
            if crash:
                self.notes.append(f"wine{inst.suffix}: {crash[0].strip()}")
                if self.result == "PASS":
                    self.result, self.reason = "FAIL", f"crash: {crash[0].strip()}"
            if errs:
                self.notes.append(f"wine{inst.suffix}: {len(errs)} err lines, first: {errs[0].strip()}")

    def write_result(self) -> None:
        music = {}
        for inst in self.instances:
            music.update({f"{t}{inst.suffix}": round(v, 1) for t, v in inst.music.items()})
        data = {
            "run": self.name, "scenario": self.scenario.name, "exe": self.exe_tag,
            "paths": [str(e) for e in self.exes],
            "result": self.result, "reason": self.reason, "kind": self.kind, "seconds": round(self.duration, 1),
            "exit_codes": [i.rc for i in self.instances], "events": self.events, "notes": self.notes,
            "music": music, "sound_seconds": [i.sound_seconds for i in self.instances],
            "music_seconds": [i.music_seconds for i in self.instances],
            "loudest": [i.loudest for i in self.instances],
        }
        (self.out / "result.json").write_text(json.dumps(data, indent=1) + "\n")


def check_record(spec: str, known: set[str]) -> str | None:
    """Why spec is not a -record value (`<subsystem>` or `<subsystem>:<first tick>:<last tick>`), or None when it is."""
    parts = spec.split(":")
    if parts[0] not in known:
        return f"{parts[0]} is not a simulation subsystem"
    if len(parts) not in (1, 3) or (len(parts) == 3 and not (parts[1].isdigit() and parts[2].isdigit() and 1 <= int(parts[1]) <= int(parts[2]))):
        return "needs <subsystem> or <subsystem>:<first tick>:<last tick>, the first tick at least 1 and not after the last"
    return None


def check_modules(spec: str) -> str | None:
    """Why spec is not a --modules value (names joined by commas), or None when it is."""
    names = spec.split(",")
    if not all(MODULE_NAME.fullmatch(n) for n in names):
        return "takes module names joined by commas, such as features or features,players"
    if len(set(names)) != len(names):
        return "names a module twice"
    return None


def modules_switches(exe: Path, native_modules: bool, modules: str | None) -> list[str]:
    """The -modules switch of a game of exe: native for every module, or the named modules in WASM, or none (an exe that is not of this tree takes none)."""
    if not runs_wasm_modules(exe):
        return []
    if native_modules:
        return [NATIVE_MODULES_SWITCH]
    return [MODULES_SWITCH + modules] if modules else []


def runs_wasm_modules(exe: Path) -> bool:
    """Is exe a build of this tree (it has its CMake build directory beside it), which runs its modules in WASM unless told otherwise?"""
    return (exe.parent / "CMakeCache.txt").is_file()


def resolve_exes(values: list[str]) -> list[list[tuple[str, Path]]]:
    """Each --exe choice: the exe of each instance, `orig+modern` giving the
    first instance orig and the second (and any more) modern."""
    out = []
    for v in values:
        for choice in v.split(","):
            parts = []
            for item in choice.split("+"):
                if item in EXES:
                    path = EXES[item]
                    tag = item
                else:
                    path = Path(item).resolve()
                    tag = path.parent.name if path.name.lower() == "totala.exe" else path.stem
                if not path.exists():
                    hint = BUILD_HINTS.get(item)
                    raise SystemExit(f"{path} is missing" + (f": build it with {hint}" if hint else ""))
                noorig.refuse(path)
                parts.append((tag, path))
            out.append(parts)
    return out


def stub_traps(exe: Path, out: Path) -> str:
    """Write a copy of an ordinary link whose stubs fault when reached.

    A link fills the names nothing defines from stubs.obj: a
    function stub returns 0, and the data stub DAT_00000000 is a zero-filled
    word where the original reads address 0. In the copy every function stub
    starts with int3 and every reference to a data stub holds 0 again, so a
    run reports the stub it reached as a crash (at the stub's address, see the
    map) instead of carrying on without what the original would have done.
    """
    import pefile

    map_text = exe.with_suffix(".map").read_text(errors="replace")
    pe = pefile.PE(str(exe))
    base = pe.OPTIONAL_HEADER.ImageBase
    data = bytearray(exe.read_bytes())
    funcs = datas = refs = 0
    for line in map_text.splitlines():
        m = re.match(r"\s*[0-9a-f]{4}:[0-9a-f]{8}\s+(\S+)\s+([0-9a-f]{8})\s+(f\s+)?\S*stubs\.obj\s*$", line)
        if not m:
            continue
        va = int(m.group(2), 16)
        if m.group(3):
            off = pe.get_offset_from_rva(va - base)
            if data[off] != 0x31:
                raise SystemExit(f"{exe}: {m.group(1)} at {va:#x} is not a stub")
            data[off] = 0xCC
            funcs += 1
            continue
        datas += 1
        needle = va.to_bytes(4, "little")
        for sec in pe.sections:
            if not sec.Characteristics & 0x20000000:
                continue
            lo, hi = sec.PointerToRawData, sec.PointerToRawData + sec.SizeOfRawData
            i = data.find(needle, lo, hi)
            while i >= 0:
                data[i:i + 4] = bytes(4)
                refs += 1
                i = data.find(needle, i + 4, hi)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(data))
    return f"{funcs} function stubs trapped, {refs} references to {datas} data stubs pointed at 0"


def compare_shots(runs: list[Run], session: Path) -> dict[str, list[str]]:
    """Each run's named screenshots against the first original run of its
    scenario: a count for the summary, and every difference in screens.md."""
    out: dict[str, list[str]] = {}
    detail = [f"# Screenshots against the original's, {session.name}", ""]
    refs = {}
    for r in runs:
        if r.exe_tag == "orig" and r.scenario.name not in refs:
            refs[r.scenario.name] = r
    for r in runs:
        ref = refs.get(r.scenario.name)
        if ref is None or ref is r:
            continue
        same, differ = 0, []
        for shot in sorted(r.out.glob("*.png")):
            other = ref.out / shot.name
            if shot.name.startswith(("timeout_", "failed", "expect_")) or not other.exists():
                continue
            res = subprocess.run(["compare", "-metric", "AE", str(shot), str(other), "null:"],
                                 capture_output=True, text=True)
            try:
                diff = int(float(res.stderr.split()[0]))
            except (IndexError, ValueError):
                diff = -1
            if diff == 0:
                same += 1
            else:
                differ.append(f"{shot.stem} {diff}px")
        if same or differ:
            out[r.name] = [f"{same} of {same + len(differ)} screenshots identical to {ref.name}"]
            detail.append(f"- {r.name}: {same} of {same + len(differ)} identical to {ref.name}"
                          + (f"; pixels that differ: {', '.join(differ)}" if differ else ""))
    if len(detail) > 2:
        (session / "screens.md").write_text("\n".join(detail) + "\n")
    return out


def complete_dump(path: Path) -> bool:
    """Is path a whole frame dump: its header, then width x height bytes of pixels?"""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if len(data) < DUMP_HEADER or data[:4] != DUMP_MAGIC:
        return False
    width = int.from_bytes(data[6:8], "little")
    height = int.from_bytes(data[8:10], "little")
    return len(data) == DUMP_HEADER + width * height


def compare_dump_dirs(ref: Path, other: Path) -> tuple[list[str], list[str], list[str]]:
    """The named dumps (<name>.bin) of other against ref's: (identical, differing, missing from other)."""
    same, differ, missing = [], [], []
    for dump in sorted(ref.glob("*.bin")):
        mine = other / dump.name
        if not mine.is_file():
            missing.append(dump.stem)
        elif mine.read_bytes() == dump.read_bytes():
            same.append(dump.stem)
        else:
            differ.append(dump.stem)
    return same, differ, missing


def compare_dumps(runs: list["Run"]) -> dict[str, list[str]]:
    """Each run's frame dumps against the first run of its scenario that has any: a note per run for the summary."""
    out: dict[str, list[str]] = {}
    refs: dict[str, Run] = {}
    for r in runs:
        if not any(r.out.glob("*.bin")):
            continue
        ref = refs.setdefault(r.scenario.name, r)
        if ref is r:
            continue
        same, differ, missing = compare_dump_dirs(ref.out, r.out)
        note = f"{len(same)} of {len(same) + len(differ) + len(missing)} frame dumps identical to {ref.name}"
        if differ:
            note += f"; differ: {', '.join(differ)}"
        if missing:
            note += f"; missing: {', '.join(missing)}"
        out[r.name] = [note]
    return out


def summary(session: Path, runs: list[Run], shots: dict[str, list[str]]) -> str:
    lines = [f"# Play tests {session.name}", "",
             "| run | scenario | exe | result | time | exit | notes |",
             "| --- | --- | --- | --- | ---: | --- | --- |"]
    for r in runs:
        notes = []
        if r.reason:
            notes.append(r.reason)
        notes += r.events + r.notes + shots.get(r.name, [])
        tracks = sorted({t for i in r.instances for t in i.music}, key=lambda t: (len(t), t))
        if tracks:
            notes.append(f"tracks opened: {', '.join(tracks)}")
        sound = [i.sound_seconds for i in r.instances]
        if any(sound):
            with_music = [i.music_seconds for i in r.instances]
            notes.append(f"sound in {'/'.join(map(str, sound))} s ({'/'.join(map(str, with_music))} s with "
                         f"a track open)")
        rc = "/".join("-" if i.rc is None else str(i.rc) for i in r.instances)
        m, s = divmod(int(r.duration), 60)
        lines.append(f"| {r.name} | {r.scenario.name} | {r.exe_tag} | {r.result} | {m}:{s:02d} | {rc} | "
                     f"{'; '.join(notes)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", action="append", default=[],
                    help="orig, modern or a path (repeat, or commas); A+B: A in instance 1, B in the others")
    ap.add_argument("--scenario", action="append", default=[], help="a tools/playtest/ scenario (repeat, or commas)")
    ap.add_argument("--repeat", type=int, default=1, help="run each pair this many times")
    ap.add_argument("--parallel", type=int, default=0, help="runs at once (default: all of them, at most 3)")
    ap.add_argument("--game-dir", help="the game's install (default: Steam's)")
    ap.add_argument("--debug", default=None,
                    help=f"WINEDEBUG for the game (default {DEBUG_SCREEN}, with --testmode {DEBUG_TESTMODE})")
    ap.add_argument("--window", action="store_true",
                    help="show each game in a Xephyr window on the desktop (default: an invisible Xvfb display)")
    ap.add_argument("--keep", action="store_true", help="keep each run's prefix and game directory")
    ap.add_argument("--trap-stubs", action="store_true",
                    help="play copies of ordinary links (an exe with a map) whose stubs fault when reached")
    ap.add_argument("--testmode", metavar="FILE",
                    help="run each --exe with -testmode FILE (a reference/ scenario) and wait for it to exit")
    ap.add_argument("--testmode-timeout", type=float, default=900, metavar="SECONDS",
                    help="--testmode: fail when the game runs longer (default 900)")
    ap.add_argument("--testdump", type=int, metavar="TICK",
                    help="--testmode: also run with -testdump TICK, which writes dump.txt")
    ap.add_argument("--testdisplay", metavar="TICK|all",
                    help="--testmode: also run with -testdisplay TICK (or all), which writes that frame's items (every frame's) to displaylist.txt")
    ap.add_argument("--testreplay", metavar="PATH",
                    help="--testmode: run with -testreplay PATH (a display list in the game copy, placed with --put), which draws "
                         "the list's frames after the load, writes frames/<tick>.bin for the scenario's frames and exits")
    ap.add_argument("--testpresent", metavar="PATH",
                    help="--testmode: run with -testpresent PATH (a presentation.bin in the game copy, placed with --put), which hosts a "
                         "presentation module on the recording after the load instead of playing on, and exits")
    ap.add_argument("--testfeed", metavar="DIR",
                    help="--testpresent: run with -testfeed DIR (a directory of the game copy, filled with --put, holding displaylist.txt, "
                         "sound.txt, ui.txt, commands.txt and scopes.txt of one native run), the native feeder that stands in for a module")
    ap.add_argument("--testmodule", metavar="NAME",
                    help="--testpresent: run with -testmodule NAME (a .wasm in the game copy, placed with --put), a presentation module "
                         "the host loads and calls in place of the native feeder")
    ap.add_argument("--testcommands", metavar="FILE",
                    help="--testmode: play the commands of FILE (a run's commands.txt) instead of the scenario's (-testcommands)")
    ap.add_argument("--testrecord", action="store_true",
                    help="--testmode: run with -testrecord, which writes presentation.bin and scopes.txt (docs/presentation-recordings.md)")
    ap.add_argument("--poison", action="store_true",
                    help="--testmode: fill new game allocations with 0xCD (the game's -memset switch)")
    ap.add_argument("--blockscan", action="store_true",
                    help="--testmode: run with -blockscan, which writes blockptrs.txt (the pointers out of the block)")
    ap.add_argument("--blockscan-verify", action="store_true",
                    help="--blockscan: also scan every block byte by byte, and fail unless both scans find the same rows (-blockscanverify)")
    ap.add_argument("--blockscan-every", type=int, metavar="N", default=0,
                    help="--testmode: --blockscan on every Nth tick and each tick of the last 64 (-blockscan=N)")
    ap.add_argument("--xserver", action="store_true",
                    help="--testmode: start an invisible Xvfb display for each game (an exe built from the reference branch needs one)")
    ap.add_argument("--put", nargs=2, action="append", default=[], metavar=("DEST", "SRC"),
                    help="--testmode: copy the file SRC into the run's game copy at DEST (relative to the game directory) before the exe starts; repeatable")
    ap.add_argument("--collect", action="append", default=[], metavar="PATH",
                    help="--testmode: copy the file PATH of the run's game copy (relative to the game directory) to the same path in the run's directory when the run ends, if it exists; repeatable")
    ap.add_argument("--native-modules", action="store_true", default=os.environ.get("BT_NATIVE_MODULES") == "1",
                    help="run the exes of this tree with -modules=native: their modules run as native code, and the WASM runtime files are not needed (default on when BT_NATIVE_MODULES=1)")
    ap.add_argument("--modules", metavar="NAME[,NAME...]", default=None,
                    help="run the exes of this tree with -modules=NAME[,NAME...]: only the named modules run in WASM and the rest as native code (default: BT_MODULES; not a gate; not with --native-modules)")
    ap.add_argument("--framedump", action="store_true",
                    help="run the exes of this tree with -framedump: each `shot` step dumps the frame last presented to <run>/<name>.bin, and runs of one scenario are compared")
    ap.add_argument("--windowed", action="store_true",
                    help="start each game in windowed mode (the game's -d switch; default full screen)")
    ap.add_argument("--record", metavar="SUBSYSTEM[:FIRST:LAST]",
                    help="run instance 1 with -record, and copy the replay-<subsystem>.txt it writes at exit to the run's directory (an exe of this tree; docs/replay-format.md)")
    ap.add_argument("--list", action="store_true", help="list the scenarios")
    ap.add_argument("--signature", nargs="+", metavar="NAME GEOMETRY IMAGE",
                    help="print a screens.txt line for an area of screenshots of one screen")
    ap.add_argument("--mask", action="store_true", help="--signature: a text mask, for text over terrain")
    ap.add_argument("--cell", type=int, default=4)
    ap.add_argument("--tolerance", type=float, default=8)
    ap.add_argument("--match", nargs="+", metavar="IMAGE", help="which known screens these screenshots show")
    args = ap.parse_args()

    if args.list:
        list_scenarios()
        return
    if args.signature:
        if len(args.signature) < 3:
            ap.error("--signature NAME WxH+X+Y SCREENSHOT...")
        name, geo, *images = args.signature
        print(make_signature(name, geo, [Path(i) for i in images], "mask" if args.mask else "grid", args.cell,
                             args.tolerance))
        return
    screens = load_screens()
    if args.match:
        for image in args.match:
            img = Gray.load(Path(image))
            found = [f"{s.name}({s.distance(img):.2f})" for s in screens.values() if s.matches(img)]
            print(f"{image}: {' '.join(found) or '-'}")
        return
    if not args.exe or not (args.scenario or args.testmode):
        ap.error("--exe and --scenario (or --testmode) are required")
    if args.window and args.testmode:
        ap.error("--window cannot be used with --testmode (a test-mode run has no window)")
    if args.testdump is not None and not args.testmode:
        ap.error("--testdump needs --testmode")
    if args.record:
        if args.testmode:
            ap.error("--record does not apply to --testmode (a scenario has a record line)")
        problem = check_record(args.record, set(json.loads((ROOT / "data/replay_schema.json").read_text())["subsystems"]))
        if problem:
            ap.error(f"--record: {problem}")
    if (args.blockscan or args.blockscan_every) and not args.testmode:
        ap.error("--blockscan and --blockscan-every need --testmode")
    if args.blockscan_verify and not (args.blockscan or args.blockscan_every):
        ap.error("--blockscan-verify needs --blockscan or --blockscan-every")
    if args.blockscan_every < 0:
        ap.error("--blockscan-every needs 1 or more")
    scan_every = args.blockscan_every or int(args.blockscan)
    if args.poison and not args.testmode:
        ap.error("--poison needs --testmode")
    if args.windowed and args.testmode:
        ap.error("--windowed does not apply to --testmode (the headless host has no window)")
    if args.xserver and not args.testmode:
        ap.error("--xserver needs --testmode")
    if args.framedump and args.testmode:
        ap.error("--framedump does not apply to --testmode (a test-mode run has no window)")
    if (args.put or args.collect) and not args.testmode:
        ap.error("--put and --collect need --testmode")
    put = []
    for dest, src in args.put:
        if not Path(src).is_file():
            ap.error(f"--put: {src} is not a file")
        put.append((dest, Path(src).resolve()))
    if args.testcommands is not None:
        if not args.testmode:
            ap.error("--testcommands needs --testmode")
        if not Path(args.testcommands).is_file():
            ap.error(f"--testcommands: {args.testcommands} is not a file")
        put.append((TESTCOMMANDS_FILE, Path(args.testcommands).resolve()))
    for path in [d for d, _ in put] + args.collect:
        if Path(path).is_absolute() or ".." in Path(path).parts:
            ap.error(f"{path} must be a path inside the game directory")
    if args.testdump is not None and args.testdump < 0:
        ap.error("--testdump takes a tick of 0 or more")
    if args.testreplay is not None and (not args.testmode or Path(args.testreplay).is_absolute() or ".." in Path(args.testreplay).parts):
        ap.error("--testreplay needs --testmode and a path inside the game directory")
    for flag, value in (("--testpresent", args.testpresent), ("--testfeed", args.testfeed), ("--testmodule", args.testmodule)):
        if value is not None and (not args.testmode or Path(value).is_absolute() or ".." in Path(value).parts):
            ap.error(f"{flag} needs --testmode and a path inside the game directory")
    if (args.testfeed is not None or args.testmodule is not None) and args.testpresent is None:
        ap.error("--testfeed and --testmodule need --testpresent")
    if args.testfeed is not None and args.testmodule is not None:
        ap.error("--testfeed and --testmodule cannot be given together")
    if args.testpresent is not None and (args.testreplay is not None or args.testrecord or args.testcommands is not None):
        ap.error("--testpresent cannot be given with --testreplay, --testrecord or --testcommands")
    if args.testdisplay is not None and not args.testmode:
        ap.error("--testdisplay needs --testmode")
    if args.testdisplay is not None and args.testdisplay != "all" and not args.testdisplay.isdigit():
        ap.error("--testdisplay takes a tick of 0 or more, or all")
    if args.testmode and not Path(args.testmode).is_file():
        ap.error(f"{args.testmode} is not a file")
    tools = (("wine", "Xvfb", "xdpyinfo") if args.xserver else ("wine",)) if args.testmode and not args.scenario else ("Xephyr" if args.window else "Xvfb", "xdotool", "import", "wine", "pactl", "parec")
    for tool in tools:
        if not shutil.which(tool):
            raise SystemExit(f"{tool} is not installed")
    if args.modules is not None and args.native_modules:
        ap.error("--modules cannot be combined with --native-modules")
    modules = args.modules if args.modules is not None else os.environ.get("BT_MODULES") or None
    if args.native_modules:
        modules = None
    if modules is not None and (why := check_modules(modules)):
        ap.error(f"--modules {why}")
    exes = resolve_exes(args.exe)
    if not args.native_modules:
        for parts in exes:
            for _, path in parts:
                missing = [n for n in wasm_runtime(path.parent) if runs_wasm_modules(path) and not (path.parent / n).is_file()]
                if missing:
                    raise SystemExit(f"{path.parent}: {', '.join(missing)} missing: run `cmake --build {path.parent} --target wasm_runtime` "
                                     "(or pass --native-modules to run the modules as native code)")
    scenarios = [load_scenario(s) for v in args.scenario for s in v.split(",")]
    testmode = None
    if args.testmode:
        steps = [["start"], ["waitexit", f"{args.testmode_timeout:g}"]]
        testmode = Scenario(Path(args.testmode).stem, list(enumerate(steps, 1)), {})
        scenarios.append(testmode)
    for sc in scenarios:
        check_scenario(sc, screens)
    if any(sc.instances > 1 or sc.directplay for sc in scenarios):
        for tool in NETNS_TOOLS:
            if not shutil.which(tool):
                raise SystemExit(f"{tool} is not installed: a multiplayer run needs {', '.join(NETNS_TOOLS)}")
    game_src = find_game_dir(args.game_dir)

    session = OUT / (datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}")
    session.mkdir(parents=True, exist_ok=True)
    latest = OUT / "latest"
    try:
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(session.name)
    except OSError:
        pass
    if args.trap_stubs:
        copies: dict[Path, tuple[str, Path]] = {}
        for parts in exes:
            for i, (tag, path) in enumerate(parts):
                if path not in copies:
                    copies[path] = (tag, path)
                    map_path = path.with_suffix(".map")
                    if map_path.exists() and "stubs.obj" in map_path.read_text(errors="replace"):
                        copy = session / "exes" / f"{tag}-trap.exe"
                        print(f"{copy.relative_to(ROOT)}: {stub_traps(path, copy)}", flush=True)
                        copies[path] = (f"{tag}-trap", copy)
                parts[i] = copies[path]
    runs: list[Run] = []
    for sc in scenarios:
        for parts in exes:
            tag = "+".join(t for t, _ in parts)
            for k in range(args.repeat):
                name = f"{sc.name}-{tag}" + (f"-{k + 1}" if args.repeat > 1 else "")
                same_name = [r for r in runs if r.name == name or r.name.startswith(name + "-x")]
                if same_name:
                    name += f"-x{len(same_name) + 1}"
                runs.append(Run(len(runs) + 1, name, sc, [p for _, p in parts], tag, session, screens,
                                args.debug or (DEBUG_TESTMODE if args.testmode else DEBUG_SCREEN), args.window,
                                Path(args.testmode).resolve() if sc is testmode else None,
                                args.testdump if sc is testmode else None,
                                args.poison and sc is testmode, scan_every if sc is testmode else 0,
                                args.windowed, put if sc is testmode else None,
                                args.collect if sc is testmode else None, args.xserver and sc is testmode,
                                args.native_modules, args.framedump, args.blockscan_verify, args.record,
                                args.testdisplay if sc is testmode else None,
                                args.testreplay if sc is testmode else None, args.testcommands is not None and sc is testmode,
                                args.testrecord and sc is testmode,
                                args.testpresent if sc is testmode else None,
                                args.testfeed if sc is testmode else None,
                                args.testmodule if sc is testmode else None, modules))
    parallel = args.parallel or min(3, len(runs))
    template = template_prefix()
    dplay = directplay_prefix() if any(sc.directplay for sc in scenarios) else None

    atexit.register(stop_all)

    def interrupt(*_args) -> None:
        _interrupted.set()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)

    print(f"{len(runs)} run(s), {parallel} at a time, in {session.relative_to(ROOT)}", flush=True)
    pending = list(runs)
    active: list[threading.Thread] = []
    lock = threading.Lock()

    def work(run: Run) -> None:
        run.execute(dplay if run.scenario.directplay else template, game_src)
        if not args.keep:
            for inst in run.instances:
                inst.clean()
            shutil.rmtree(run.work, ignore_errors=True)
        with lock:
            m, s = divmod(int(run.duration), 60)
            print(f"{run.result:5} {run.name} ({m}:{s:02d}) {run.reason}", flush=True)

    while pending or active:
        active = [t for t in active if t.is_alive()]
        if _interrupted.is_set():
            for run in pending:
                run.result = "SKIPPED"
            pending = []
            stop_all()
        while pending and len(active) < parallel:
            t = threading.Thread(target=work, args=(pending.pop(0),))
            t.start()
            active.append(t)
            if pending:
                time.sleep(2)
        time.sleep(1)

    shots = compare_shots(runs, session)
    for name, notes in compare_dumps(runs).items():
        shots.setdefault(name, []).extend(notes)
    text = summary(session, runs, shots)
    (session / "summary.md").write_text(text)
    print()
    print(text, end="")
    print(f"\nlogs and screenshots: {session.relative_to(ROOT)}/")
    sys.exit(130 if _interrupted.is_set() else 0 if all(r.result == "PASS" for r in runs) else 1)


if __name__ == "__main__":
    main()
