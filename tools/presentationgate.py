"""Judge a presentation by the stored recordings and logs (docs/presentation-gate.md).

    uv run tools/presentationgate.py --check --tier --native --game-dir ~/.ta             # the gate tier, native proof
    uv run tools/presentationgate.py --check ui-click-select --scope interface --native   # one scenario, one scope
    uv run tools/presentationgate.py --check --module MODULE.wasm --game-dir ~/.ta        # a presentation module
    uv run tools/presentationgate.py --list                                               # the frames in which each scope is non-empty

For each scenario with a stored recording (reference/presentation/<scenario>/), the exe runs in test mode as a host: it is
given the recording (`-testpresent`) in place of the simulation, and what the presentation behind it draws, plays and sends
goes through the engine's own recorders into display.txt, scopes.txt, sound.txt, ui.txt and commands.txt. With `--native` the
presentation is the engine's own: the scenario is first played natively (`-testrecord`, `-testdisplay all`) and the host is
fed that run's output (`-testfeed`), which proves the host and the comparison. With `--module` the presentation is a WASM
module the host loads. The stored outputs (reference/sounds, ui, commands, display, displaylists and scopes.txt) are never
put in the host's game copy: they are only what the host's output is compared with.

Per scope the comparison is (docs/presentation-gate.md, "The four scopes"):

    battle, frontend   the count, ordered and set columns of scopes.txt
    interface          the same columns, the UI log (ui.txt) and the interface commands (commands.txt, decoded)
    sound              the sound columns of scopes.txt and the sound log (sound.txt)
    display            the whole-frame digest, display.txt against reference/display (a cross-check, always compared)

A scenario and scope line is `equal` or `differs: <first difference>`, the difference named by its frame, tick and item.
`--list` prints, for each scenario, its frames and the number of them in which each scope holds an item. Exit status of --check: 0 every
compared scope equal, 1 a difference, 2 an error. A scenario the host cannot run to its end prints one line, `error (<the host's
message>)` or, when the module ended it, `refused (<the refusal>)`, and the others still run. Each run of a scenario has a time
limit (`run_seconds`), and one that reaches it is `error (the run reached the time limit of N s)`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import functools
import hashlib
import json
import lzma
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contain
import displaylog
import interfacelog
import noorig
import presentationrec
import presentationrefusal
import recordings
import screensize
import tracediff

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "reference"
SCENARIOS = REFERENCE / "scenarios"
PRESENTATIONS = REFERENCE / "presentation"
SOUNDS = REFERENCE / "sounds"
UI = REFERENCE / "ui"
COMMANDS = REFERENCE / "commands"
DISPLAY = REFERENCE / "display"
DISPLAYLISTS = REFERENCE / "displaylists"
SETUPS = REFERENCE / "setup"
SCHEMA = ROOT / "data/trace_schema.json"
SCOPES = ("battle", "interface", "frontend", "sound")
DIGEST_SCOPES = ("battle", "interface", "frontend")
COLUMNS = ("count", "ordered", "set")
SCOPES_HEADER = "bt-presentation-scopes 1"
RECORDING = "presentation.bin"
HOSTED = "recording.bin"
HOSTED_SETUP = f"{HOSTED}.setup"
HOSTED_MODULE = "submitted.wasm"
SETUP_FILE = "startmatch.txt"
SCOPES_FILE = "scopes.txt"
SOUND_FILE = "sound.txt"
MAX_STAMP_DIGITS = 18
UI_FILE = "ui.txt"
COMMANDS_FILE = "commands.txt"
DISPLAY_FILE = "display.txt"
LIST_FILE = "displaylist.txt"
ITEM_SCOPES_FILE = "itemscopes.txt"
FEED_FILES = (LIST_FILE, SOUND_FILE, UI_FILE, COMMANDS_FILE, SCOPES_FILE, ITEM_SCOPES_FILE)
HOST_FILES = (DISPLAY_FILE, SCOPES_FILE, SOUND_FILE, UI_FILE, COMMANDS_FILE, LIST_FILE, SETUP_FILE, presentationrefusal.FILE, presentationrefusal.FAILURE)
SCREEN = screensize.DEFAULT
battle_view = screensize.battle_view
BATTLE_VIEW = battle_view()
UNIT_LISTS = ("select", "group", "groupsel")
UNTIMED = (*UNIT_LISTS, "speed")
EMPTY_DIGEST = f"{displaylog.OFFSET_BASIS:016x}"
SECONDS = 900
FRAMES_PER_SECOND = 20
LEFT_OUT: dict[str, str] = {}
LEFT_OUT_SCOPES: dict[tuple[str, str], str] = {}


class Error(Exception):
    pass


class SaverError(Error):
    """The saver of a scenario that loads a save failed or wrote no save."""


@dataclass
class Difference:
    """Where a scope's comparison first differs: the frame and tick (None when the log has none), the item and what differs."""

    frame: int | None
    tick: int | None
    item: str
    what: str

    def __str__(self) -> str:
        where = []
        if self.frame is not None:
            where.append(f"frame {self.frame}")
        if self.tick is not None:
            where.append(f"tick {self.tick}")
        where.append(f"item {self.item}")
        return f"{', '.join(where)}: {self.what}"


@dataclass
class ScopeLeftOut:
    """A scope the native proof does not judge in one scenario, with the reason (LEFT_OUT_SCOPES)."""

    reason: str


@dataclass
class RunError:
    """A scenario the host could not run to its end: the host's message, and the module's refusal when the module ended it."""

    text: str
    refusal: str | None = None

    def __str__(self) -> str:
        return f"refused ({self.refusal})" if self.refusal else f"error ({self.text})"


Result = dict[str, Difference | ScopeLeftOut | None | str] | str | RunError


@dataclass
class ScopeRow:
    """One line of scopes.txt: a frame's number and tick, the (count, ordered, set) of each digest scope, and the sound pair."""

    number: int
    tick: int
    digests: dict[str, tuple[str, str, str]]
    sound: tuple[str, str]


def parse_scopes(text: str) -> tuple[list[ScopeRow], tuple[str, str] | None]:
    """The frame rows of a scopes.txt and its tail (`sc sh`, None when the file has none); an Error for a malformed file."""
    lines = text.splitlines()
    if not lines or lines[0] != SCOPES_HEADER:
        raise Error(f"scopes.txt does not start with `{SCOPES_HEADER}`")
    rows: list[ScopeRow] = []
    tail: tuple[str, str] | None = None
    for number, line in enumerate(lines[1:], 2):
        words = line.split(" ")
        if words[0] == "tail":
            if len(words) != 3:
                raise Error(f"scopes.txt line {number}: `{line}` is not a tail line")
            tail = (words[1], words[2])
            continue
        if len(words) != 13 or not words[0].isdigit() or not words[1].isdigit():
            raise Error(f"scopes.txt line {number}: `{line}` is not a frame line")
        digests = {scope: (words[2 + 3 * i], words[3 + 3 * i], words[4 + 3 * i]) for i, scope in enumerate(DIGEST_SCOPES)}
        rows.append(ScopeRow(int(words[0]), int(words[1]), digests, (words[11], words[12])))
    return rows, tail


def row_difference(want: ScopeRow, have: ScopeRow, scope: str, digest: bool = True) -> Difference | None:
    """The first column of `scope` in which two rows of one frame differ, or None; a frame or tick that differs is an item `frame`.

    With `digest` false the sound digest is not compared, only the count."""
    if (want.number, want.tick) != (have.number, have.tick):
        return Difference(want.number, want.tick, "frame",
                          f"stored frame {want.number} tick {want.tick}, got frame {have.number} tick {have.tick}")
    names, a, b = (COLUMNS, want.digests.get(scope), have.digests.get(scope)) if scope != "sound" else (
        ("count", "digest"), want.sound, have.sound)
    assert a is not None and b is not None
    if scope == "sound" and not digest:
        names, a, b = names[:1], a[:1], b[:1]
    for name, x, y in zip(names, a, b):
        if x != y:
            return Difference(want.number, want.tick, name, f"stored {x}, got {y}")
    return None


def compare_scopes(stored: str, got: str, scope: str, sound_digest: bool = True) -> Difference | None:
    """Compare the `scope` columns of two scopes.txt texts: the first frame and column that differ, or None when equal.

    `scope` is battle, interface, frontend or sound. A frame only one file has is an item `frame`; for `sound` the tail line
    is compared after the last frame. With `sound_digest` false the `sh` digests (frame rows and tail) are not compared."""
    if scope not in SCOPES:
        raise Error(f"no scope {scope}")
    want, want_tail = parse_scopes(stored)
    have, have_tail = parse_scopes(got)
    for a, b in zip(want, have):
        diff = row_difference(a, b, scope, sound_digest)
        if diff:
            return diff
    if len(want) != len(have):
        longer, which = (want, "stored") if len(want) > len(have) else (have, "got")
        extra = longer[min(len(want), len(have))]
        number, tick = (extra.number, extra.tick) if which == "stored" else (None, None)
        return Difference(number, tick, "frame", f"only the {which} scopes.txt has frame {extra.number} (tick {extra.tick})")
    if scope == "sound" and not sound_digest:
        if (want_tail or ("0",))[0] != (have_tail or ("0",))[0]:
            return Difference(None, None, "tail", f"stored {want_tail}, got {have_tail}")
        return None
    if scope == "sound" and want_tail != have_tail and not (want_tail is None and have_tail == ("0", EMPTY_DIGEST)):
        return Difference(None, None, "tail", f"stored {want_tail}, got {have_tail}")
    return None


def first_difference(stored: list[str], got: list[str], label: str) -> tuple[int, str] | None:
    """(the 1-based line number, what differs) of the first line two lists of lines differ in, or None when equal."""
    for number, (a, b) in enumerate(zip(stored, got), 1):
        if a != b:
            return number, f"{label} line {number}: stored `{a}`, got `{b}`"
    if len(stored) != len(got):
        number = min(len(stored), len(got)) + 1
        longer, which = (stored, "stored") if len(stored) > len(got) else (got, "got")
        return number, f"{label} line {number}: only the {which} log has it (`{longer[number - 1]}`)"
    return None


def line_tick(line: str) -> int | None:
    """The tick a line of the sound, UI or commands log starts with, or None for a header line."""
    word = line.split(" ", 1)[0]
    return int(word) if word.isdigit() else None


def frame_at(rows: list[ScopeRow], tick: int | None) -> int | None:
    """The first frame drawn at or after `tick` (the frame that shows what a line of that tick caused), or None."""
    if tick is None:
        return None
    return next((row.number for row in rows if row.tick >= tick), None)


def compare_text_logs(stored: str, got: str, label: str, rows: list[ScopeRow] | None = None) -> Difference | None:
    """Compare two sound, UI or decoded command logs line by line: the first line that differs, or None when equal.

    The item is the line number; the tick is the one the stored line starts with and the frame, when `rows` (the stored
    scopes) are given, the first frame drawn at or after that tick. A line only the got log has gives neither."""
    found = first_difference(stored.splitlines(), got.splitlines(), label)
    if found is None:
        return None
    number, what = found
    lines = stored.splitlines()
    tick = line_tick(lines[number - 1]) if number <= len(lines) else None
    return Difference(frame_at(rows, tick) if rows is not None else None, tick, f"line {number}", what)


def stamp_accepted(want: int, have: int, frames: set[int], carried: bool = False) -> bool:
    """Whether two stamps of one line are the frame's tick and the one before it, for some frame of `frames`, or, when
    `carried`, whether `have` is the tick of the first frame at or after `want` or of the first frame strictly after it."""
    if carried and have in (min((f for f in frames if f >= want), default=None),
                            min((f for f in frames if f > want), default=None)):
        return True
    return any(f in frames and want in (f, f - 1) and have in (f, f - 1) for f in (want, want + 1, have, have + 1))


def stamp_of(word: str) -> int | None:
    """The tick a stamp word is, or None when it is no tick (not ASCII digits, or longer than a tick can be)."""
    return int(word) if word.isascii() and word.isdigit() and len(word) <= MAX_STAMP_DIGITS else None


def align_stamps(stored: str, got: str, rows: list[ScopeRow], only: str | None = None, carried: bool = False) -> str:
    """`align_stamps_at` with the ticks of the frames of the stored scopes `rows`."""
    return align_stamps_at(stored, got, {row.tick for row in rows}, only, carried)


def align_stamps_at(stored: str, got: str, frames: set[int], only: str | None = None, carried: bool = False) -> str:
    """The stored log with the stamp of a line replaced by the got log's stamp on the same line where the two lines are equal
    but for stamps that differ by the allowance of docs/presentation-gate.md ("Known gaps of the recording"): both are the tick
    of a frame (of `frames`) or the tick before it, or, when `carried`, the got stamp is the tick of the first frame at or after
    the stored one or of the first frame strictly after it. `only` limits it to the UI records of that name (`input`); None means every stamped line."""
    want_lines = stored.splitlines()
    got_lines = got.splitlines()
    out = []
    for number, line in enumerate(want_lines):
        other = got_lines[number] if number < len(got_lines) else None
        words, have = line.split(" ", 2), other.split(" ", 2) if other is not None else []
        if (other is not None and line != other and words[1:] == have[1:]
                and stamp_of(words[0]) is not None and stamp_of(have[0]) is not None
                and (only is None or (len(words) > 1 and words[1] == only))
                and stamp_accepted(int(words[0]), int(have[0]), frames, carried)):
            line = other
        out.append(line)
    return "\n".join(out) + ("\n" if stored.endswith("\n") else "")


def frame_driven_ui(stored_ui: str, scopes_text: str) -> str:
    """The stored UI log as a frame-driven presentation can write it: without the records stamped after the last frame's tick,
    which no frame follows to carry (the final tick's `view` record of a run that ends at the tick that ends the match), and
    with each unit list and speed record stamped with the tick of the first frame at or after its own, since the host's unit
    list and speed calls take no tick."""
    rows, _ = parse_scopes(scopes_text)
    if not rows:
        raise Error("the recording has no frames")
    ticks = sorted({row.tick for row in rows})
    last = rows[-1].tick
    kept = []
    for line in stored_ui.splitlines():
        words = line.split(" ", 2)
        if words[0].isdigit():
            tick = int(words[0])
            if tick > last:
                continue
            if len(words) > 1 and words[1] in UNTIMED:
                carried = next((t for t in ticks if t >= tick), tick)
                line = " ".join([str(carried), *words[1:]])
        kept.append(line)
    return "\n".join(kept) + "\n"


def accounted_sounds(stored_sound: str, scopes_text: str) -> str:
    """The stored sound log cut to the requests its scopes.txt counts: the lines asked after the last frame and not in the
    tail are out of a frame-driven module's reach (docs/presentation-gate.md, "Known gaps of the recording")."""
    rows, tail = parse_scopes(scopes_text)
    count = sum(int(row.sound[0]) for row in rows) + (int(tail[0]) if tail is not None else 0)
    lines = stored_sound.splitlines()
    return "\n".join(lines[:count + 1]) + "\n"


QBUILD_ORDER = re.compile(r"^order (\d+) (\d+):\S+ qbuild (\S+)", re.M)
LOCAL_PLAYER = re.compile(r"^local_player (\d+)$", re.M)
STOCKPILE_BUILDS = ("MAKENUKE", "MAKEANTI")
MENUS_RUN = re.compile(r"^frontend 1$", re.M)
STOP_ALL = re.compile(r"0 stop_all\b")


def sound_groups(scopes_text: str, sound_text: str) -> tuple[list[list[str]], list[str]] | None:
    """The lines of a sound log by the frame that counts them (its scopes.txt `sc` column) and the tail's, or None when the
    log holds a different number of requests than the scopes count."""
    rows, tail = parse_scopes(scopes_text)
    lines = sound_text.splitlines()[1:]
    counts = [int(row.sound[0]) for row in rows]
    tail_count = int(tail[0]) if tail is not None else 0
    if sum(counts) + tail_count != len(lines):
        return None
    groups, at = [], 0
    for count in counts:
        groups.append(lines[at:at + count])
        at += count
    return groups, lines[at:]


def regroup(scopes_text: str, sound_text: str, groups: list[list[str]]) -> tuple[str, str]:
    """The scopes.txt and sound log of a run whose frames hold `groups` of requests and whose tail holds none."""
    out, number = [], 0
    for line in scopes_text.splitlines():
        words = line.split(" ")
        if words[0] == "tail":
            words[1], words[2] = "0", EMPTY_DIGEST
        elif len(words) == 13:
            words[11] = str(len(groups[number]))
            number += 1
        out.append(" ".join(words))
    lines = sound_text.splitlines()
    return "\n".join(out) + "\n", "\n".join([lines[0] if lines else "", *(line for group in groups for line in group)]) + "\n"


def scripted_qbuild(scenario: str, native: bool = False) -> dict[int, int]:
    """For each tick of a scenario's `order ... qbuild` lines that a presentation module cannot see (the unit is not the
    viewer's, or the build is a stockpile weapon's), how many there are; none when `native`."""
    local = LOCAL_PLAYER.search(scenario)
    viewer = int(local.group(1)) if local else 0
    orders: dict[int, int] = {}
    for tick, player, name in () if native else QBUILD_ORDER.findall(scenario):
        if int(player) != viewer or name in STOCKPILE_BUILDS:
            orders[int(tick)] = orders.get(int(tick), 0) + 1
    return orders


LEFT_OUT_NAMES = {"tail": "tail request", "qbuild": "scripted qbuild request", "harness": "harness-made request"}


def left_out_note(counts: dict[str, int]) -> str:
    """The note of what a sound comparison left out, as in `1 tail request left out` (empty when nothing)."""
    return ", ".join(f"{n} {LEFT_OUT_NAMES[k]}{'' if n == 1 else 's'} left out" for k, n in counts.items() if n)


def core_sound_texts(stored: str, got: str, scopes_text: str, scenario: str, native: bool = False) -> tuple[str, str, str]:
    """The stored sound log and a core's, ready to compare line by line, and the note of what was left out (empty when nothing).

    A core's `sound.txt` has no scopes.txt of its own, so the frames and the tail are the stored recording's (`scopes_text`).
    As in left_out_sound (docs/core-gate.md, "The scenario mode"):
    - the tail: the stored requests no frame counts, and the core's lines stamped after the last frame's tick, are cut; with
      `native` (the core is the engine, which writes the tail the stored log has) its last lines are cut as many as the stored's;
    - scripted qbuild: as many `play ADDBUILD` lines stamped at the tick of such an order as there are such orders, from the
      stored log only (a core's line there is a difference); none with `native`, which plays the script itself;
    and a stamp the core wrote is taken for the stored one where align_stamps_at allows it. The harness's StopAll is not left out."""
    rows, _ = parse_scopes(scopes_text)
    frames = {row.tick for row in rows}
    want_all = stored.splitlines()
    found = sound_groups(scopes_text, accounted_sounds(stored, scopes_text))
    have = got.splitlines()
    want, tail = want_all, 0
    if found is not None:
        want = want_all[:1] + [line for group in found[0] for line in group]
        tail = len(want_all) - len(want)
        last = rows[-1].tick if rows else None
        if native:
            have = have[:max(0, len(have) - tail)]
        elif last is not None:
            have = [line for line in have if (stamp_of(line.split(" ", 1)[0]) or 0) <= last]
    counts = {"tail": tail, "qbuild": 0, "harness": 0}
    for tick, scripted in sorted(scripted_qbuild(scenario, native).items()):
        prefix = f"{tick} play ADDBUILD "
        for _ in range(scripted):
            hit = next((line for line in want[1:] if line.startswith(prefix)), None)
            if hit is None:
                break
            want.remove(hit)
            counts["qbuild"] += 1
    text = lambda lines: "".join(line + "\n" for line in lines)
    return align_stamps_at(text(want), text(have), frames, carried=True), text(have), left_out_note(counts)


def left_out_sound(stored: Stored, got: dict[str, str], native: bool = False) -> tuple[str, str, str, str, str]:
    """The stored and the host's scopes.txt and sound log without the requests a frame-driven module cannot make, and the
    note of how many were left out (empty when none): docs/presentation-gate.md, "Known gaps of the recording".
    With `native` (the host is fed a native run, which plays the scenario's script) no scripted qbuild request is left out.

    - the tail: the requests of the run's last tick, which no frame carries, on both sides;
    - scripted qbuild: of the `play ADDBUILD` lines stamped at the tick of a scenario's `order ... qbuild` that no input or
      view of the viewer announces (the order is a stockpile weapon's, or its unit is not the local player's), as many as
      there are such orders at that tick, from the stored log only (a host line there is a difference);
    - the harness's StopAll: the `stop_all` of tick 0 in frame 2 of a run that starts in the menus (`frontend 1`), where the
      scenario's start is the harness's and the game's own is at the match load."""
    found = [sound_groups(a, b) for a, b in ((stored.scopes, stored.sound or ""), (got[SCOPES_FILE], got[SOUND_FILE]))]
    if found[0] is None or found[1] is None:
        return stored.scopes, stored.sound or "", got[SCOPES_FILE], got[SOUND_FILE], ""
    (want, want_tail), (have, _) = found
    numbers = [row.number for row in parse_scopes(stored.scopes)[0]]
    counts = {"tail": len(want_tail), "qbuild": 0, "harness": 0}
    if MENUS_RUN.search(stored.scenario) and 2 in numbers:
        index = numbers.index(2)
        for groups in (want, have):
            kept = [line for line in groups[index] if not STOP_ALL.match(line)]
            counts["harness"] = max(counts["harness"], len(groups[index]) - len(kept))
            groups[index] = kept
    for tick, scripted in sorted(scripted_qbuild(stored.scenario, native).items()):
        prefix = f"{tick} play ADDBUILD "
        def drop(groups: list[list[str]], missing: int) -> int:
            done = 0
            for group in groups:
                while missing > done and any(line.startswith(prefix) for line in group):
                    group.remove(next(line for line in group if line.startswith(prefix)))
                    done += 1
            return done

        counts["qbuild"] += drop(want, scripted)
    want_scopes, want_sound = regroup(stored.scopes, stored.sound or "", want)
    have_scopes, have_sound = regroup(got[SCOPES_FILE], got[SOUND_FILE], have)
    return want_scopes, want_sound, have_scopes, have_sound, left_out_note(counts)


def compare_display(stored: str, got: str, rows: list[ScopeRow] | None = None) -> Difference | None:
    """Compare two display digests (display.txt) as a whole: the first frame line that differs, or None when equal."""
    found = displaylog.first_digest_difference(stored, got)
    if found is None:
        return None
    number, a, b, what = found
    frame = displaylog.line_frame(a)
    text = f"stored `{a}`, got `{b}`" if what == "differs" else f"{what} digest has it (`{a or b}`)"
    return Difference(frame[0] if frame else None, frame[1] if frame else None, f"digest line {number}", text)


def inside_battle_view(item: displaylog.Item, screen: tuple[int, int] = SCREEN) -> bool:
    """Whether an item lies in the battle view: on `screen`, its area inside 128 32 640 448 at 640x480 (right and bottom edges
    excluded), and inside `battle_view(screen)` at another size."""
    x0, y0, x1, y1 = item.area
    left, top, right, bottom = battle_view(screen)
    return item.target == "screen" and x0 >= left and y0 >= top and x1 <= right and y1 <= bottom


def hash_lines(lines: Iterable[str]) -> str:
    return f"{displaylog.hash_bytes(''.join(line + chr(10) for line in lines).encode('latin-1')):016x}"


def sound_hash(lines: Iterable[str]) -> str:
    """The `sh` of a scopes.txt line: the 64-bit FNV-1a of the frame's sound log lines, each with its line feed, taken one byte at a time
    (the recorder's rule, docs/presentation-recordings.md, "scopes.txt"; not `HB`, which takes eight bytes at a time)."""
    value = displaylog.OFFSET_BASIS
    for byte in "".join(line + "\n" for line in lines).encode("latin-1"):
        value = ((value ^ byte) * displaylog.PRIME) & displaylog.MASK64
    return f"{value:016x}"


def split_scopes(frame: displaylog.Frame, has_view: bool, screen: tuple[int, int] = SCREEN) -> dict[str, list[displaylog.Item]]:
    """The items of a frame (layers set) by scope, by the rule of docs/presentation-recordings.md ("The rule") with the clip
    rectangle of an item taken to be its area: on `screen` and inside the battle view means battle. A list holds the area cut
    to the clip, so an interface item drawn with a wide clip but a small area is put in `battle` here, which the host's own
    recorders, that know the clip, do not."""
    if not has_view:
        return {"battle": [], "interface": [], "frontend": list(frame.items)}
    battle = [item for item in frame.items if inside_battle_view(item, screen)]
    return {"battle": battle, "interface": [item for item in frame.items if not inside_battle_view(item, screen)], "frontend": []}


def scope_digests(frame: displaylog.Frame, has_view: bool, screen: tuple[int, int] = SCREEN) -> dict[str, tuple[str, str, str]]:
    """The (count, ordered, set) of each digest scope of a frame, as scopes.txt writes them."""
    displaylog.assign_layers(frame.items)
    out: dict[str, tuple[str, str, str]] = {}
    chrome = "interface" if has_view else "frontend"
    for scope, items in split_scopes(frame, has_view, screen).items():
        first = [frame.line] if scope == chrome else []
        last = [frame.cursor] if scope == chrome else []
        ordered = [*first, *(item.line for item in items), *last]
        layered = [*first, *sorted(f"{item.layer} {item.line}" for item in items), *last]
        out[scope] = (str(len(items)), hash_lines(ordered), hash_lines(layered))
    return out


def scopes_from_list(text: str, views: dict[int, bool], sounds: dict[int, tuple[str, str]] | None = None,
                     tail: tuple[str, str] = ("0", EMPTY_DIGEST), screen: tuple[int, int] = SCREEN) -> str:
    """A scopes.txt for the frames of a display list `text`: `views` says for each frame number whether it has a view
    (presentation.bin's view mode is not 0), `sounds` gives a frame's (count, digest) of sound (none when absent), and `screen` is
    the recording's display size (the header's width and height, `presentationrec.header`)."""
    out = [SCOPES_HEADER]
    for frame in displaylog.parse_list(text):
        digests = scope_digests(frame, views[frame.number], screen)
        sound = (sounds or {}).get(frame.number, ("0", EMPTY_DIGEST))
        columns = [value for scope in DIGEST_SCOPES for value in digests[scope]]
        out.append(" ".join([str(frame.number), str(frame.tick), *columns, *sound]))
    out.append(f"tail {tail[0]} {tail[1]}")
    return "\n".join(out) + "\n"


def view_flags(recording: bytes) -> dict[int, bool]:
    """For each frame of a presentation.bin, whether it has a view."""
    try:
        return {frame.number: frame.mode != presentationrec.MODE_NONE for frame in presentationrec.frames(recording)}
    except presentationrec.Error as e:
        raise Error(f"presentation.bin: {e}") from e


def drop_item(text: str, frame: int, index: int) -> str:
    """The display list `text` without item number `index` (from 0) of frame `frame`: a dropped draw."""
    lines = text.split("\n")
    at = -1
    seen = -1
    in_frame = False
    for number, line in enumerate(lines):
        words = line.split(" ")
        if words[0] == "frame":
            in_frame = words[1] == str(frame)
        elif in_frame and words[0] not in ("picture", "cursor"):
            seen += 1
            if seen == index:
                at = number
                break
    if at < 0:
        raise Error(f"frame {frame} has no item {index}")
    del lines[at]
    return "\n".join(lines)


def dependent_pair(frame: displaylog.Frame) -> tuple[int, int] | None:
    """The indexes of two adjacent items of a frame that depend on each other (one target, overlapping areas) and differ."""
    for i, (a, b) in enumerate(zip(frame.items, frame.items[1:])):
        if a.target == b.target and a.line != b.line and displaylog.overlaps(a.area, b.area):
            return i, i + 1
    return None


def swap_items(text: str, frame: int, first: int, second: int) -> str:
    """The display list `text` with items `first` and `second` (from 0, counted as in `drop_item`) of frame `frame` swapped."""
    lines = text.split("\n")
    where: list[int] = []
    in_frame = False
    for number, line in enumerate(lines):
        words = line.split(" ")
        if words[0] == "frame":
            in_frame = words[1] == str(frame)
        elif in_frame and words[0] not in ("picture", "cursor"):
            where.append(number)
    try:
        a, b = where[first], where[second]
    except IndexError:
        raise Error(f"frame {frame} has no items {first} and {second}") from None
    lines[a], lines[b] = lines[b], lines[a]
    return "\n".join(lines)


@functools.cache
def lf_digest(data: bytes) -> str:
    """The sha256 of `data` with CRLF read as LF, so a copy written in text mode on Windows is still the stored output."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def stored_digests() -> dict[str, str]:
    """The sha256 of each stored output file (sounds, ui, commands, display, displaylists and scopes.txt, unpacked), by path."""
    found: dict[str, str] = {}
    for directory in (SOUNDS, UI, COMMANDS, DISPLAY):
        for path in sorted(directory.glob("*.txt")):
            found[str(path)] = lf_digest(path.read_bytes())
    for path in sorted(DISPLAYLISTS.glob("*.txt.xz")):
        found[str(path)] = lf_digest(lzma.decompress(path.read_bytes()))
    for path in sorted(PRESENTATIONS.glob(f"*/{SCOPES_FILE}.xz")):
        found[str(path)] = lf_digest(lzma.decompress(path.read_bytes()))
    return found


def forbidden_inputs(files: dict[str, Path], stored: dict[str, str] | None = None) -> list[str]:
    """The files of `files` (a path in the host's game copy to a source file) that are stored outputs: one that lies under
    reference/ (the recording is unpacked into a scratch directory first) or whose bytes are those of a stored output."""
    stored = stored_digests() if stored is None else stored
    known = set(stored.values())
    bad = []
    for dest, source in sorted(files.items()):
        if REFERENCE in source.resolve().parents or lf_digest(source.read_bytes()) in known:
            bad.append(dest)
    return bad


def setup_digest(text: str) -> str:
    """The FNV-1a of the setup log's bytes (LF line ends), as eight hex digits: what the host compares its own setup log with."""
    value = 2166136261
    for byte in text.replace("\r\n", "\n").encode():
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return f"{value:08x}"


def host_inputs(recording: Path, module: Path | None = None, setup: str | None = None) -> dict[str, Path]:
    """What is put in the host's game copy: the unpacked recording, for a run of a match the menus start the digest of the
    scenario's setup log (beside the recording, in its scratch directory: a digest, not the log), and for a module run the module,
    always as HOSTED_MODULE, a name no runtime module has, so that it can't take a runtime module's place. Nothing else (a scenario that loads a save gets the save its saver wrote, added by check_scenario: it is no stored output)."""
    files = {HOSTED: recording}
    if setup is not None:
        digest = recording.with_name(HOSTED_SETUP)
        digest.write_text(setup_digest(setup) + "\n")
        files[HOSTED_SETUP] = digest
    if module is not None:
        files[HOSTED_MODULE] = module
    return files


def assert_clean(files: dict[str, Path], extra: Iterable[Path] = ()) -> None:
    """Raise an Error when a file given to the host, or one of the `extra` feed files, is a stored output."""
    sources = dict(files)
    sources.update({f"feed/{path.name}": path for path in extra})
    bad = forbidden_inputs(sources)
    if bad:
        raise Error(f"a stored output would be given to the host: {', '.join(bad)}")


@dataclass
class Stored:
    """The stored data of a scenario that its run is compared with; a field is None when the reference has none."""

    scopes: str
    sound: str | None
    ui: str | None
    commands: str | None
    display: str | None
    scenario: str = ""
    setup: str | None = None
    commands_left_out: tuple[str, str] | None = None


def stored_scopes(name: str) -> str:
    """The stored scopes.txt of a scenario's recording; an Error when the scenario has none."""
    packed = PRESENTATIONS / name / f"{SCOPES_FILE}.xz"
    if not packed.is_file():
        raise Error(f"no stored recording for {name}: {packed} is missing")
    return lzma.decompress(packed.read_bytes()).decode()


def load_stored(name: str) -> Stored:
    """The stored scopes, sound, UI, interface commands and display digest of a scenario, and the kind of command that
    reference.COMMANDS_LEFT_OUT leaves out of its commands."""
    import reference

    def text(path: Path) -> str | None:
        return path.read_text() if path.is_file() else None

    return Stored(stored_scopes(name), text(SOUNDS / f"{name}.txt"), text(UI / f"{name}.txt"),
                  text(COMMANDS / f"{name}.txt"), text(DISPLAY / f"{name}.txt"),
                  text(SCENARIOS / f"{name}.txt") or "", text(SETUPS / f"{name}.txt"), reference.COMMANDS_LEFT_OUT.get(name))


def decode_commands(raw: str | None) -> str | None:
    """The `bt-interface 1` text of a host's commands.txt, or None when the host wrote none."""
    if raw is None:
        return None
    return interfacelog.decode(raw, json.loads(SCHEMA.read_text()))


def judge(stored: Stored, got: dict[str, str], scopes: Iterable[str] = SCOPES, display: bool = True,
          native: bool = False) -> dict[str, Difference | None | str]:
    """The result of each scope in `scopes` (and `display`): None when equal, a Difference, or a string for a note that
    needs no comparison (`equal`, with what is not stored). `got` holds the host's files by name (scopes.txt required);
    `native` says the host was fed a native run (left_out_sound).

    `interface` is the first difference among the scope columns, the UI log and the interface commands, in that order."""
    rows, _ = parse_scopes(stored.scopes)
    out: dict[str, Difference | None | str] = {}
    if SCOPES_FILE not in got:
        raise Error(f"the host wrote no {SCOPES_FILE}")
    if not rows or not parse_scopes(got[SCOPES_FILE])[0]:
        which = "stored" if not rows else "host"
        for scope in scopes:
            out[scope] = Difference(None, None, "frame", f"the {which} {SCOPES_FILE} has no frames")
        scopes = ()
    for scope in scopes:
        note = ""
        want_scopes, have_scopes = stored.scopes, got[SCOPES_FILE]
        if scope == "sound" and stored.sound is not None and SOUND_FILE in got:
            want_scopes, want_sound, have_scopes, have_sound, note = left_out_sound(
                Stored(stored.scopes, accounted_sounds(stored.sound, stored.scopes), None, None, None, scenario=stored.scenario), got,
                native)
        diff = compare_scopes(want_scopes, have_scopes, scope, sound_digest=scope != "sound")
        if diff is None and scope == "interface":
            if stored.ui is None:
                diff = Difference(None, None, "file", "there is no stored UI log")
            elif UI_FILE not in got:
                diff = Difference(None, None, "file", f"the host wrote no {UI_FILE}")
            else:
                want = frame_driven_ui(stored.ui, stored.scopes)
                diff = compare_text_logs(align_stamps(want, got[UI_FILE], rows, "input"), got[UI_FILE], "ui", rows)
            if diff is None:
                diff = commands_difference(stored, got, rows)
            if diff is None:
                note = leave_out_commands(stored, decode_commands(got.get(COMMANDS_FILE)))[1]
        if diff is None and scope == "sound":
            if stored.sound is None:
                diff = Difference(None, None, "file", "there is no stored sound log")
            elif SOUND_FILE not in got:
                diff = Difference(None, None, "file", f"the host wrote no {SOUND_FILE}")
            else:
                diff = compare_text_logs(align_stamps(want_sound, have_sound, rows, carried=True), have_sound, "sound", rows)
        out[scope] = diff if diff is not None or not note else note
    if "frontend" in out and not isinstance(out["frontend"], Difference):
        diff = setup_difference(stored.setup, got.get(SETUP_FILE))
        if diff is not None:
            out["frontend"] = diff
    if display:
        if stored.display is None:
            out["display"] = "no stored display digest"
        elif DISPLAY_FILE not in got:
            out["display"] = Difference(None, None, "file", f"the host wrote no {DISPLAY_FILE}")
        else:
            out["display"] = compare_display(stored.display, got[DISPLAY_FILE], rows)
    return out


def setup_difference(want: str | None, have: str | None) -> Difference | None:
    """The first line at which the setup log the host wrote from the module's `StartMatch` differs from the scenario's, None when
    the host wrote none (the module never started the match) or the logs are equal."""
    if have is None:
        return None
    if want is None:
        return Difference(None, None, "setup", "the scenario has no stored setup log, and the module started a match")
    want_lines, have_lines = want.splitlines(), have.splitlines()
    for number in range(max(len(want_lines), len(have_lines))):
        a = want_lines[number] if number < len(want_lines) else None
        b = have_lines[number] if number < len(have_lines) else None
        if a != b:
            return Difference(None, None, f"setup line {number + 1}", f"stored `{a}`, got `{b}`")
    return None


def commands_difference(stored: Stored, got: dict[str, str], rows: list[ScopeRow]) -> Difference | None:
    """The first difference of the host's interface commands (decoded) with the stored ones; a scenario with no stored
    file must have no record from the host."""
    decoded = leave_out_commands(stored, decode_commands(got.get(COMMANDS_FILE)))[0]
    if stored.commands is None:
        records = (decoded or "").splitlines()[1:]
        return Difference(None, None, "line 2", f"commands line 2: stored none, got `{records[0]}`") if records else None
    if decoded is None:
        return Difference(None, None, "file", f"the host wrote no {COMMANDS_FILE}")
    return compare_text_logs(stored.commands, decoded, "commands", rows)


def leave_out_commands(stored: Stored, decoded: str | None) -> tuple[str | None, str]:
    """`decoded` less its lines of the kind `stored.commands_left_out` names, and a note of how many were left out and why
    (empty when none was)."""
    if decoded is None or stored.commands_left_out is None:
        return decoded, ""
    kind, reason = stored.commands_left_out
    lines = decoded.splitlines(keepends=True)
    kept = [line for line in lines if line.split(" ")[1:2] != [kind]]
    if len(kept) == len(lines):
        return decoded, ""
    return "".join(kept), f"{len(lines) - len(kept)} {kind} command(s) left out: {reason}"


def render(result: Difference | ScopeLeftOut | None | str) -> str:
    """`equal` (with a note when a comparison was skipped), `left out (<reason>)` or `differs: <first difference>`."""
    if isinstance(result, ScopeLeftOut):
        return f"left out ({result.reason})"
    if result is None:
        return "equal"
    if isinstance(result, str):
        return f"equal ({result})"
    return f"differs: {result}"


def recorded() -> list[str]:
    """The scenarios with a stored recording, sorted."""
    recordings.require_or_exit(ROOT)
    return sorted(p.name for p in PRESENTATIONS.iterdir() if (p / f"{RECORDING}.xz").is_file())


def scope_frames(scopes_text: str) -> dict[str, int]:
    """For each scope of a stored scopes.txt, the number of frames in which it holds an item (for sound, a sound request;
    the tail counts as a frame)."""
    rows, tail = parse_scopes(scopes_text)
    found = {scope: sum(row.digests[scope][0] != "0" for row in rows) for scope in DIGEST_SCOPES}
    found["sound"] = sum(row.sound[0] != "0" for row in rows) + (1 if tail is not None and tail[0] != "0" else 0)
    return found


def list_scopes(names: list[str]) -> list[str]:
    """One line for each scenario: its name, its frames, and the frames in which each scope of its stored scopes.txt is non-empty."""
    lines = []
    for name in names:
        text = load_stored(name).scopes
        counts = scope_frames(text)
        lines.append(f"{name}: {len(parse_scopes(text)[0])} frames, " + " ".join(f"{scope} {counts[scope]}" for scope in SCOPES))
    return lines


def tier(names: list[str]) -> list[str]:
    """The scenarios of reference.GATE_TIER that have a stored recording, in `names`' order."""
    import reference
    return [name for name in names if name in reference.GATE_TIER]


def unpack_recording(name: str, where: Path) -> Path:
    """The stored recording of `name` unpacked to `where`/presentation.bin (a scratch directory: never under reference/)."""
    path = where / RECORDING
    path.write_bytes(lzma.decompress((PRESENTATIONS / name / f"{RECORDING}.xz").read_bytes()))
    return path


@contextlib.contextmanager
def saved_put(exe: Path, scenario: Path, game_dir: str | None) -> Iterator[dict[str, Path]]:
    """The `put` map of the save `scenario` loads, made by playing its saver (empty when it loads none), valid in the block."""
    saver = tracediff.scenario_load(scenario)
    if saver is None:
        yield {}
        return
    with tempfile.TemporaryDirectory(prefix="save-", dir=scratch_root()) as save_dir:
        try:
            run = tracediff.play(exe, scenario.parent / f"{saver}.txt", game_dir, None, SECONDS, collect=tracediff.SAVE_FILES)
            try:
                tracediff.copy_save(run, Path(save_dir))
            finally:
                shutil.rmtree(run.parent, ignore_errors=True)
            put = tracediff.save_put(Path(save_dir), scenario.stem, saver)
        except tracediff.Error as e:
            raise SaverError(f"{scenario.stem}: load {saver}: {saver} failed: {e}") from None
        yield put


def run_seconds(scopes_text: str) -> int:
    """The time limit of each run of the scenario with this stored scopes.txt: SECONDS, or a second for every FRAMES_PER_SECOND
    frames of its recording when that is longer (docs/presentation-gate.md, "The time limit of a run")."""
    frames = sum(line[:1].isdigit() for line in scopes_text.splitlines())
    return max(SECONDS, frames // FRAMES_PER_SECOND)


def native_run(exe: Path, scenario: Path, game_dir: str | None, feed: Path, seconds: int = SECONDS) -> dict[str, Path]:
    """Play `scenario` natively with a recording and every frame's display list, and keep its outputs in the directory
    `feed`: the files the host is fed in a native proof (a scenario that loads a save plays its saver first)."""
    with saved_put(exe, scenario, game_dir) as put:
        run = tracediff.play(exe, scenario, game_dir, None, seconds, put=put, collect=FEED_FILES, testdisplay="all", testrecord=True)
        try:
            kept = {}
            for name in FEED_FILES:
                if (run / name).is_file():
                    shutil.copyfile(run / name, feed / name)
                    kept[name] = feed / name
            return kept
        finally:
            shutil.rmtree(run.parent, ignore_errors=True)


def scratch_root() -> Path:
    path = ROOT / "build/scratch"
    path.mkdir(parents=True, exist_ok=True)
    return path


def host_run(exe: Path, scenario: Path, game_dir: str | None, files: dict[str, Path], feed: Path | None = None,
             module: Path | None = None, seconds: int = SECONDS) -> dict[str, str]:
    """Run the host on a recording: the texts of the files it wrote, by name.

    `files` is what is put in the game copy (host_inputs), `feed` the native feeder's directory, `module` a presentation module
    that is already among `files`; `seconds` is the run's time limit."""
    assert_clean(files)
    extra: dict = {"testpresent": HOSTED}
    if feed is not None:
        files = {**files, **{f"feed/{path.name}": path for path in sorted(feed.iterdir())}}
        extra["testfeed"] = "feed"
    if module is not None:
        extra["testmodule"] = HOSTED_MODULE
    run = tracediff.play(exe, scenario, game_dir, None, seconds, put=files, collect=HOST_FILES, **extra)
    try:
        return {name: (run / name).read_text(errors="replace") for name in HOST_FILES if (run / name).is_file()}
    finally:
        shutil.rmtree(run.parent, ignore_errors=True)


def check_scenario(exe: Path, name: str, game_dir: str | None, scopes: tuple[str, ...], native: bool, module: Path | None,
                   mutate: Callable[[Path], None] | None = None) -> dict[str, Difference | None | str]:
    """Run the host on the stored recording of scenario `name` and judge `scopes` (and `display`).

    `mutate` is given the feed directory of a native proof before the host runs: a test's fault goes in there."""
    stored = load_stored(name)
    seconds = run_seconds(stored.scopes)
    scenario = SCENARIOS / f"{name}.txt"
    if not scenario.is_file():
        raise Error(f"no scenario {name}")
    with tempfile.TemporaryDirectory(prefix="presentation-", dir=scratch_root()) as scratch:
        where = Path(scratch)
        (where / "feed").mkdir()
        (where / "rec").mkdir()
        recording = unpack_recording(name, where / "rec")
        files = host_inputs(recording, module, stored.setup)
        feed = None
        if native:
            native_run(exe, scenario, game_dir, where / "feed", seconds)
            if mutate is not None:
                mutate(where / "feed")
            feed = where / "feed"
        with saved_put(exe, scenario, game_dir) as put:
            got = host_run(exe, scenario, game_dir, {**files, **put}, feed, module, seconds)
    return judge(stored, got, scopes, native=native)


def left_out_scopes(name: str, result: dict[str, Difference | None | str], native: bool) -> Result:
    """`result` with each scope of `name` that LEFT_OUT_SCOPES names marked left out, in the native proof; such a scope that is
    equal is a difference, so that its entry is removed."""
    if not native:
        return result

    def judged(scope: str, value: Difference | None | str) -> Difference | ScopeLeftOut | None | str:
        if (name, scope) not in LEFT_OUT_SCOPES:
            return value
        if isinstance(value, Difference):
            return ScopeLeftOut(LEFT_OUT_SCOPES[name, scope])
        return Difference(None, None, "LEFT_OUT_SCOPES", "the scope is equal: remove its entry")

    return {scope: judged(scope, value) for scope, value in result.items()}


def check_results(exe: Path, game_dir: str | None, names: list[str], scopes: tuple[str, ...], native: bool, module: Path | None,
                  jobs: int = 2, slot: Callable[[], contextlib.AbstractContextManager] = contextlib.nullcontext
                  ) -> dict[str, Result]:
    """The result of each scenario in `names`: each scope's result, a note that the scenario is left out, or the error that
    ended its run (a run that fails does not stop the others)."""
    results: dict[str, Result] = {}

    def one(name: str) -> tuple[str, Result]:
        if native and name in LEFT_OUT:
            return name, LEFT_OUT[name]
        with slot():
            try:
                return name, left_out_scopes(name, check_scenario(exe, name, game_dir, scopes, native, module), native)
            except tracediff.Error as e:
                return name, run_error(e, module is not None)
            except SaverError as e:
                return name, RunError(saver_text(e))

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for name, result in pool.map(one, names):
            results[name] = result
    return results


def report(names: list[str], results: dict[str, Result]) -> tuple[bool, list[str]]:
    """(whether every compared scope is equal, the report: a line for each scenario and scope, one for a scenario that failed)."""
    lines: list[str] = []
    ok = True
    for name in names:
        result = results[name]
        if isinstance(result, str):
            lines.append(f"{name}: left out ({result})")
            continue
        if isinstance(result, RunError):
            lines.append(f"{name}: {result}")
            ok = False
            continue
        for scope, value in result.items():
            lines.append(f"{name} {scope}: {render(value)}")
            ok = ok and not isinstance(value, Difference)
    if not any(isinstance(r, dict) for r in results.values()):
        lines.append("presentationgate: no scenario was compared")
        ok = False
    return ok, lines


def check(exe: Path, game_dir: str | None, names: list[str], scopes: tuple[str, ...], native: bool, module: Path | None,
          jobs: int = 2, slot: Callable[[], contextlib.AbstractContextManager] = contextlib.nullcontext) -> tuple[bool, list[str]]:
    """(whether every compared scope is equal, the report: a line for each scenario and scope)."""
    return report(names, check_results(exe, game_dir, names, scopes, native, module, jobs, slot))


def result_json(names: list[str], results: dict[str, Result]) -> dict:
    """The result of a run for a broker: the verdict and, per scope, `equal` or the first difference in `names`' order, and in
    `differences`, for each scope that differs, the first difference of each scenario that differs in it, in `names`' order.

    A difference is its scenario, frame, tick, scope and item; what the stored data held is not in it. A scenario the module
    ended makes the verdict `refused`, with the first refusal in `names`' order and its scenario. A scenario the host could not
    run is in `failed`, with the host's message, and makes the verdict `differs`; the other scenarios are judged as usual. When
    the host ran no scenario to its end (a saver's failure included) and the module refused none, the answer is an error with the
    reason `no-run`."""
    errors = {name: results[name] for name in names if isinstance(results[name], RunError)}
    refused = [(name, e.refusal) for name, e in errors.items() if e.refusal]
    if refused:
        return {"format": 1, "verdict": "refused", "scenario": refused[0][0], "refusal": refused[0][1]}
    if errors and not any(isinstance(results[name], dict) for name in names):
        return {"format": 1, "error": "no scenario ran to its end", "reason": "no-run"}
    scopes: dict[str, str | dict] = {}
    differences: dict[str, list[dict]] = {}
    for name in names:
        result = results[name]
        if not isinstance(result, dict):
            continue
        for scope, value in result.items():
            scopes.setdefault(scope, "equal")
            if isinstance(value, Difference):
                differences.setdefault(scope, []).append(
                    {"scenario": name, "frame": value.frame, "tick": value.tick, "scope": scope, "item": value.item})
    scopes.update({scope: found[0] for scope, found in differences.items()})
    verdict = "equal" if all(v == "equal" for v in scopes.values()) and scopes and not errors else "differs"
    result: dict = {"format": 1, "verdict": verdict, "scopes": scopes}
    if differences:
        result["differences"] = differences
    if errors:
        result["failed"] = [{"scenario": name, "error": e.text} for name, e in errors.items()]
    return result


TIMED_OUT = re.compile(rf"(?:{re.escape(contain.CAP_REASON)}.*; )?line [0-9]+ \(waitexit ([0-9]+)\): the game still runs after \1s")


@dataclass
class FailedRun:
    """What a failed run left: its wine logs, the host's refusal and failure files, the game's exit code and, when the
    playtest stopped the game at its time limit, that limit in seconds."""

    log: str = ""
    refusal: str = ""
    failure: str = ""
    exited: int | None = None
    limit: int | None = None


def failed_run(error: tracediff.Error, remove: bool = True) -> FailedRun:
    """What the run that `error` reports left (empty when it names no run directory under build/); with `remove` the directory
    is removed. The directory is the one the playtest's last line names."""
    found = re.findall(r"^logs and screenshots: (.+)/$", str(error), re.M)
    parts = Path(found[-1]).parts if found else ()
    if len(parts) < 2 or parts[0] != "build" or ".." in parts:
        return FailedRun()
    directory = ROOT / found[-1]
    log, refusal, failure = ("".join(path.read_text(errors="replace") for path in directory.glob(f"*/{name}"))
                             for name in ("wine.log", presentationrefusal.FILE, presentationrefusal.FAILURE))
    exited, limit = None, None
    for path in directory.glob("*/result.json"):
        try:
            result = json.loads(path.read_text())
            reached = TIMED_OUT.fullmatch(str(result.get("reason", "")))
            limit = int(reached[1]) if reached else None
            code = result["exit_codes"][0]
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            continue
        exited = code if type(code) is int else None
    if remove:
        shutil.rmtree(directory, ignore_errors=True)
    return FailedRun(log, refusal, failure, exited, limit)


def refusal_line(error: tracediff.Error) -> str | None:
    """The module's refusal (`import NAME: text`, or a trap's or fuel's) that the host of the run `error` reports wrote."""
    return presentationrefusal.of_host(failed_run(error).refusal)


NOT_FATAL = re.compile(r"^testmode: allocations|^testpresent: .*(?: ignored|StartMatch refused)")


def host_line(log: str) -> str | None:
    """The host's last fatal message in a run's log (a `testpresent:`, `testmode:` or `presentation` line), or None."""
    lines = re.findall(r"^(?:testpresent|testmode|presentation)\b[^\n]*", log, re.M)
    fatal = [line.strip() for line in lines if not NOT_FATAL.search(line)]
    return fatal[-1][:300] if fatal else None


def saver_text(error: SaverError) -> str:
    """The text of a saver's failure: its first line, then the run's `FAIL` or `ERROR` line and its `logs and screenshots` line."""
    lines = str(error).strip().splitlines() or ["the saver failed"]
    kept = [line.strip() for line in lines[1:] if line.startswith(("FAIL ", "ERROR ", "logs and screenshots:"))]
    return "; ".join([lines[0], *kept])


def module_failure(run: FailedRun) -> str:
    """The text of a module run's failure, from what the host and the playtest wrote and never from the log."""
    if presentationrefusal.TOO_BIG.fullmatch(run.failure):
        return run.failure
    if run.limit is not None:
        return presentationrefusal.time_limit(run.limit)
    return f"the game exited with code {run.exited}" if run.exited else "the run failed"


def run_error(error: tracediff.Error, module: bool) -> RunError:
    """The RunError of a scenario whose run `error` reports. With a module, the failure's text and the refusal come from files
    the host and the playtest write, and the run directory is removed; a native run keeps its logs and screenshots, and its
    text is the host's last fatal line in the log. Either says so when the run reached its time limit."""
    run = failed_run(error, remove=module)
    if module:
        return RunError(module_failure(run), presentationrefusal.of_host(run.refusal))
    if run.limit is not None:
        return RunError(presentationrefusal.time_limit(run.limit))
    exited = re.search(r"the game exited with code \d+", str(error))
    return RunError(host_line(run.log) or (exited[0] if exited else str(error).strip().splitlines()[0] if str(error).strip()
                                           else "the run failed"))


def write_result(out: Path, result: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, sort_keys=True) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", help="scenario names (default: every scenario with a stored recording)")
    ap.add_argument("--check", action="store_true", help="run the host on the stored recordings and compare per scope")
    ap.add_argument("--list", action="store_true", help="print the frames in which each scope of a stored recording is non-empty")
    ap.add_argument("--tier", action="store_true", help="only the scenarios of the gate tier (reference.py GATE_TIER)")
    ap.add_argument("--scope", action="append", choices=SCOPES, help="a scope to compare (repeat; default all four)")
    ap.add_argument("--exe", type=Path, default=ROOT / "build/modern/TotalA.exe", help="the exe that hosts (default: the modern build)")
    ap.add_argument("--game-dir", help="the game data, as for tools/playtest.py")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--module", type=Path, help="a presentation module (.wasm) the host loads")
    group.add_argument("--native", action="store_true", help="the presentation is the engine's own: feed the host a native run's output")
    ap.add_argument("--out", type=Path, help="write result.json here (with --check --module): the verdict and each differing scenario's first difference per scope")
    ap.add_argument("--jobs", type=int, default=2, help="scenarios hosted at once (default 2)")
    args = ap.parse_args()
    if args.check == args.list:
        ap.error("give --check or --list")
    try:
        if args.check and args.module is not None:
            try:
                contain.require()
            except contain.Refused as e:
                print(f"presentationgate: {e}", file=sys.stderr)
                if args.out is not None:
                    write_result(args.out, {"format": 1, "error": "the gate stopped with an error", "reason": "host-runtime"})
                return 2
        have = recorded()
        names = args.scenarios or have
        missing = [n for n in names if n not in have]
        if missing:
            raise Error(f"no stored recording for {', '.join(missing)} in {PRESENTATIONS.relative_to(ROOT)}")
        if args.tier:
            names = tier(names)
        if args.list:
            print("\n".join(list_scopes(names)))
            return 0
        if not args.native and args.module is None:
            ap.error("give --native or --module")
        if not args.exe.is_file():
            raise Error(f"no exe {args.exe}")
        noorig.refuse(args.exe)
        if args.module is not None and not args.module.is_file():
            raise Error(f"no module {args.module}")
        import reference
        if args.out is not None and args.module is None:
            ap.error("--out needs --module")
        results = check_results(args.exe, args.game_dir, names, tuple(args.scope or SCOPES), args.native, args.module, args.jobs,
                                reference.run_slot)
        ok, lines = report(names, results)
        print("\n".join(lines))
        if args.out is not None:
            write_result(args.out, result_json(names, results))
        if any(isinstance(r, RunError) for r in results.values()):
            return 2
        return 0 if ok else 1
    except tracediff.Error as e:
        print(f"presentationgate: {e}", file=sys.stderr)
        if args.out is not None:
            refusal = refusal_line(e)
            write_result(args.out, {"format": 1, "verdict": "refused", "refusal": refusal} if refusal and args.module else
                         {"format": 1, "error": "the gate stopped with an error", "reason": "unknown"})
        return 2
    except (Error, OSError, lzma.LZMAError, ValueError) as e:
        print(f"presentationgate: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
