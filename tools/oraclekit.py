"""Write the data kit Milestone 2 imports (#732, part of #388).

    uv run tools/oraclekit.py export DIR                    # the kit, MANIFEST.json and layout.json into DIR
    uv run tools/oraclekit.py export DIR --untagged         # the same without the interface and trace tags (CI, trials)
    uv run tools/oraclekit.py export DIR --build-dir D      # read the types from D/compile_commands.json (default build/modern)
    uv run tools/oraclekit.py export DIR --no-cache         # compute every file's part afresh and keep none (a tag's verification)
    uv run tools/test_oraclekit.py                          # tests

The kit is the files of CONTENTS (the table below) in their own paths, `layout.json` (the state block
layout, generated from the modern build's types like tools/layoutasserts.py), `wasm/modules.json` (the
module manifest of the game without the fields that name the source files, and with `"blocked": true` in place of a blocked
entry's reason, which names them) and `README.md` (from
tools/oraclekit/README.md). `MANIFEST.json` lists each file's path, sha256 and size, the commit, the
`interfaces-v*` and `reference-traces-v*` tags with the commit of each (`tag_commits`) and the tool's version. The
kit's version is the pair of tags: the `interfaces-v*` tag must be on the commit, and the `reference-traces-v*` tag is
the highest (by number) reachable from it. Without both `export` refuses, and so it does when a file under
reference/ other than a .md file differs between the traces tag and the commit (each path is named). With --untagged
neither check applies and it writes `"version": null`.
Any path under FORBIDDEN, and any file the table does not list, is refused with its path named, and so is a
generated file or the fuel pass that still names a source (SOURCE_NAME).

The kit holds no stored frame of the scenarios of data/raster_heldout.csv (`HELD_OUT`, one scenario a line under a `scenario`
header): their `reference/frames/<scenario>/` files are left out, and so are their vectors of `reference/core/raster.json`,
whose hashes would stand for the frames. The core gate's raster group judges them all, so a core that stores the kit's
frames has none of these to answer from. Every other path is exported as it is, the views of the held-out frames
included. `export` refuses a held-out name that no stored frame has, and a repository with stored frames and no list.

`data/replay_schema.json` is exported without the fields that name the source: the `includes`, each slot's `functions` and
`through`, the `header` of each code table and callback, and the `header`, `pre` and `effect`
(the replayer's own code) of each service, and the `loader` of each load kind. The entries of a code table are functions of the source, so each becomes its
`kit_name` in tools/oraclekit/code_tables.csv (table, entry, kit_name): the order type's name for `orderNotify`, the bit of
`WeaponDef.flags` that selects the handler for `weaponFire`. The export is refused when an entry has no row or a row no entry.
The copy also leaves out what only the replayer and its checks read, all of which names source globals, types and functions:
the `exempt`, `exempt_types` and `rules` annotations, the `id` of each service, the `vtable`, `vtable_symbol`, `vtable_secondary` or `vptr` of each kind, the
`aliases`, `reachFirst` and `reachCount` of each field and slot argument, and each slot's `allOf` and `native` (the function a
native build calls). A service, or a callback
interface, whose name (or a method's) is a source identifier that no interface header, `layout.json`, the module manifest or a
recording declares is left out too: no recording of the kit calls it, and so is a `game_aliases` entry whose key is one. A
kept service's declaration names a pointer to an undeclared type as `void*`, which its argument's `mode` describes. The schema then may name only what those files declare
(`schema_hits`): a field named by its member path (`velY` for `vel.y`) counts as declared by it, and any other source identifier
in a key or a string of the schema is a hit, with its path in the schema.

The export caches each file's own part of its indexes in $BT_ORACLEKIT_CACHE, else ~/.cache/bt-oraclekit/ (`Parts`): a source
file's identifiers, code tokens, literals and defined functions and types, and a kit file's identifiers and the names in it that have the form of a source file, each kept by the SHA-256
of the file's bytes and of this tool and tools/speclint.py, and removed after CACHE_DAYS days unused. The answers to whether a quoted span is kit text are kept by the digest of the kit's whole structured
text. Only parts are kept. Every run lists the source files and the kit's
files afresh, reads each, and builds every index as the union of their parts, so a changed, added or removed file changes the
index by construction; the leak check then judges every kit file against those indexes, and its verdict is never kept. A warm
export writes the same bytes as a cold one.

`layout.json` carries no `layout_refs`: they name the decompilation's functions, files and globals, and the globals
are not records of the state block. After the files are written, `leak_check` runs tools/speclint.py's address,
identifier and token-run rules over every text file of the kit and the export fails on a hit. The fenced-block rule
is not applied: the kit documents use `sh` and `json` fences for commands and schema examples, and neither is the token-run
rule to a run of only numbers and punctuation in a recording or a UI log, which is game state the run wrote. Two more rules apply to every
text file: one that names a source file (SOURCE_FILE: a path under a source directory, or a `.cpp`, `.c`, `.h`, `.hpp` or `.inc`
file other than an interface header of the kit and a `<system.h>` include; in a Python file only the directories and `.cpp`,
`.hpp` and `.inc`) is a hit, and so is one that names a function the source defines and no interface header, `layout.json`,
the module manifest or a recording declares (`source_functions`). Quoted text that is a string of the source is data, not a
name. The interface headers are not asked about functions; every other text file is, the files under reference/ included
(FROZEN_DIRS is empty). The identifiers a file may use are those the kit's structured data defines (`allowed_identifiers`: the json, the interface headers and
everything under reference/ and tests/replay/), never the checked text itself. The interface headers declare the names
and are the source's own declarations, so only the address rule applies to them, and the export strips their
address-marker lines (`// FUNCTION: 0x...`, `// GLOBAL: 0x...`) before the check and the manifest digests.

The dependency classification and the presentation reads (#840) are derived into `coupling/` from the seven CSV files of
COUPLING, in behavioural terms only: state items, phases, subsystems, classes, run counts and examples of the form
`scenario@tick`. The `function` column of data/draws.csv becomes a `site` number within its pass, stream and subsystem, and
the one of data/pass_reads.csv is dropped (rows that differ only by it merge, with the most runs of any of them). The
`indirect` rows of data/dependencies.csv have a function as their item: it becomes `interface.Slot` (the interface header
that declares the slot, a dot, the slot) or `call` when no header has it. An item that names an allocation site by the
function that made it becomes the state class of data/state_classes.csv, or `heap` when it has none. An item the
kit does not define (a name that `allowed_identifiers` lacks) becomes the state class of its row in that file, or of its
type, or `heap`, and so does such an entry of the evidence of draws.csv; rows that then share a key merge, keeping the most
runs and its example; the random stream `rng.parkMiller` is written `rng`, as the trace format names it. `export` prints how many
items each rename touched. The leak check then covers these files like any other.

`layout.json` also has the record `BlockVector`, the layout of every field whose type is `BlockVector<T>` (its padding byte and its
three words, `Ref<T>`), read from the layout of one instantiation.

The sim event queue (#875) is three more parts of the kit. `layout.json` carries `SimEventQueue` and its record `SimEvent` (the
queue is not in the block's layout tables, so ROLE_HEADERS and EXTRA_RECORDS name it). `interfaces/sim_events.csv` is generated by
`kinds_table` from the `SimEventKind` enum of interfaces/sim_events.h and the sections of docs/sim-events.md (kind, value, the
number of arguments and their meanings, records, flags, phases); the export is refused when the enum and the page disagree.
`docs/sim-events.md` is copied with a generated `## Terms` section from tools/oraclekit/sim_event_terms.csv (term, definition,
kit_reference): `page_terms` scans the page for hex numbers and for flag, state, kill type and damage kind numbers, and the export
is refused when one has no row, or a row names something the page does not use.
`runtime/` is the plain-maths part of the bit-exact library, imported into the clean-room engine under the MIT licence. The files
of RUNTIME_IMPORTS (repository path to kit path: the library's headers, its square root, double to int conversion, extension,
double-double and random number sources, and the table generator tools/bitexact_tables.py) are read from HEAD like every other file, the only way a file
under lib/ reaches the kit, and each is written with an MIT header (a block comment, or `#` lines after a shebang in a Python
file) that gives `SPDX-License-Identifier: MIT`, the Copyright line of the repository's LICENSE whose parenthesis names lib/bitexact/
(RUNTIME_COPYRIGHT_SCOPE, without the parenthesis) and the pointer to `runtime/LICENSE`, which is that licence text without
its scope paragraph and with that copyright line alone. The manifest digests cover the files as written.
The export reads the Provenance table of lib/bitexact/README.md (header `| File | Provenance | Holds |`, each File a backticked
path, each Provenance one of PROVENANCE_KINDS) and refuses, naming the path and the reason, a row of another provenance, a file
of RUNTIME_IMPORTS with no row, one whose row is not computed or published (the other kinds are specified, not imported), and a
README without the section or the table, all before it writes anything. The leak check judges the imported files by provenance:
only the address rule and the source file rule apply to them (the runtime headers count as kit headers), where every other file
keeps every rule. Every tracked file under tests/runtime/vectors/ is copied to `runtime/vectors/` as data, with the full leak
check; the export is refused when there is none. When the contents are injected (tests), the imports are empty unless given.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import recordings
import speclint
import wasm_modules

ROOT = Path(__file__).resolve().parent.parent
TOOL_VERSION = 1
MANIFEST = "MANIFEST.json"
LAYOUT = "layout.json"
README = "README.md"
README_SOURCE = "tools/oraclekit/README.md"
MODULES = "wasm/modules.json"
COUPLING_DIR = "coupling"
COUPLING = ("dependencies", "phase_dependencies", "phase_boundaries", "draws", "pass_reads", "presentation_reads",
            "presentation_feeds", "dependency_checks")
ALLOCATION_ITEM = re.compile(r": ")
STREAM_NAMES = {"rng.parkMiller": "rng"}
FUEL_PASS = "tools/wasm_fuel.py"
NAN_PASS = "tools/wasm_nan.py"
SIM_EVENTS_PAGE = "docs/sim-events.md"
SIM_EVENTS_TABLE = "interfaces/sim_events.csv"
SIM_EVENTS_HEADER = "interfaces/sim_events.h"
SERVICES_HEADER = "interfaces/services.h"
FREE_FUNCTION = re.compile(r"^[ \t]*(?!//|#)([^\n;{}()]*?\b(\w+)[ \t]*\([^;{}]*\)[ \t]*;)", re.M)
TERMS_SOURCE = "tools/oraclekit/sim_event_terms.csv"
MODULE_SOURCE_FIELDS = ("cxx", "c")
SOURCE_NAME = re.compile(r"(?<![\w.-])(?:src|include|orig|lib|build|cmake)/|\.(?:cpp|c|h)\b")
SOURCE_DIR = r"(?<![\w.-])(?:src|include|orig|lib|cmake)/(?:[\w./-]*\w)?"
SOURCE_FILE = re.compile(SOURCE_DIR + r"|(?<![\w<])[\w./-]*\w\.(?:cpp|c|h|hpp|inc)\b(?![\w(>\[])")
SOURCE_FILE_PY = re.compile(SOURCE_DIR + r"|(?<![\w<])[\w./-]*\w\.(?:cpp|hpp|inc)\b(?![\w(>\[])")
SCHEMA = "data/replay_schema.json"
CODE_TABLES_SOURCE = "tools/oraclekit/code_tables.csv"
CODE_TABLE_COLUMNS = ["table", "entry", "kit_name"]
SLOT_SOURCE_FIELDS = ("functions", "through", "allOf", "native")
SERVICE_SOURCE_FIELDS = ("header", "pre", "effect", "id")
SCHEMA_CHECK_ANNOTATIONS = ("exempt", "exempt_types", "rules")
KIND_SOURCE_FIELDS = ("vtable", "vtable_declared", "vtable_symbol", "vtable_secondary", "vptr")
FIELD_SOURCE_FIELDS = ("aliases", "reachFirst", "reachCount")
UNDECLARED_POINTER = re.compile(r"\b(\w+)\s*\*")
FORBIDDEN = ("src/", "include/", "orig/", "lib/", "build/", "cmake/")
TAG_PATTERNS = {"interfaces": re.compile(r"^interfaces-v(\d+)$"),
                "reference_traces": re.compile(r"^reference-traces-v(\d+)$")}

RUNTIME_DIR = "runtime"
RUNTIME_LICENSE = RUNTIME_DIR + "/LICENSE"
RUNTIME_IMPORTS = {
    "lib/bitexact/bitexact.h": "runtime/bitexact.h",
    "lib/bitexact/internal.h": "runtime/internal.h",
    "lib/bitexact/bx_tables.h": "runtime/bx_tables.h",
    "lib/bitexact/sqrt.c": "runtime/sqrt.c",
    "lib/bitexact/ftol.c": "runtime/ftol.c",
    "lib/bitexact/ext.c": "runtime/ext.c",
    "lib/bitexact/dd.c": "runtime/dd.c",
    "lib/bitexact/rand.c": "runtime/rand.c",
    "tools/bitexact_tables.py": "runtime/bitexact_tables.py",
}
VECTORS_SOURCE = "tests/runtime/vectors"
RUNTIME_COPYRIGHT_SCOPE = "lib/bitexact/"
VECTORS_DIR = RUNTIME_DIR + "/vectors"
PROVENANCE_README = "lib/bitexact/README.md"
PROVENANCE_KINDS = ("computed", "published", "LIBCMT", "STL header", "game code")
IMPORT_KINDS = ("computed", "published")
PROVENANCE_HEADER = "| File | Provenance | Holds |"
LICENSE_SOURCE = "LICENSE"

CONTENTS = [
    ("file", "docs/trace-format.md", "the trace spec"),
    ("file", "data/trace_schema.json", "the trace schema"),
    ("file", "tools/tracerehash.py", "a second implementation of the trace hashes, standard library only (needs tools/viewblock.py)"),
    ("file", "tools/viewblock.py", "decodes a view file into its fields, compares two and hashes it, standard library only (needs interfaces/view.h)"),
    ("dir", "reference/traces", "the stored traces"),
    ("dir", "reference/scenarios", "the scenarios"),
    ("dir", "reference/sounds", "the stored sound logs"),
    ("dir", "reference/frames", "the stored frames"),
    ("dir", "reference/views", "the stored views of the frames"),
    ("dir", "reference/ui", "the stored UI logs"),
    ("dir", "reference/commands", "the stored interface commands"),
    ("dir", "reference/events", "the stored sim event digests"),
    ("dir", "reference/display", "the stored display digests"),
    ("dir", "reference/displaylists", "the stored display lists up to the last frame with stored pixels, with the pictures the game made"),
    ("dir", "reference/saves", "the saved games the scenarios load"),
    ("dir", "reference/setup", "the stored setup logs of the scenarios that start at the main menu"),
    ("file", "docs/sound-log.md", "the sound log format"),
    ("file", "docs/frame-dump.md", "the frame dump format"),
    ("file", "data/raster_heldout.csv", "the scenarios whose frames the kit leaves out, which the core gate's raster group judges"),
    ("file", "docs/ui-log.md", "the UI log format"),
    ("file", "docs/events-log.md", "the sim event log format and its digest"),
    ("file", "docs/display-log.md", "the display log format, its orders and its digest"),
    ("dir", "reference/presentation", "the stored presentation recordings (what a presentation module is driven from) and their scope digests (what it is judged on)"),
    ("file", "docs/presentation-recordings.md", "the presentation recording and its scope digests: what a presentation is driven from, and the digests its output is judged on"),
    ("file", "tools/presentationrec.py", "reads a presentation recording and rebuilds its views, standard library only"),
    ("file", "tools/displaylog.py", "makes the digest of a display list and compares lists and digests, standard library only"),
    ("file", "tools/eventdigest.py", "makes the digest of a sim event log and compares it with a stored one, standard library only (needs tools/tracerehash.py and docs/sim-events.md)"),
    ("file", "docs/reference-traces.md", "how the reference traces are made"),
    ("file", "docs/scenario-format.md", "the scenario format and the test-mode run"),
    ("file", "docs/commands.md", "the commands of a tick as events, and the scenarios of the core's verdict"),
    ("dir", "interfaces", "the subsystem interface headers"),
    ("file", "docs/module-abi.md", "the module ABI"),
    ("file", "docs/presentation-interface.md", "the presentation interface: what the core calls, what the module may call, and the docs that state each"),
    ("file", NAN_PASS, "the canonical-NaN pass of ABI 3.3, standard library and wasm-tools only"),
    ("file", FUEL_PASS, "the fuel pass of ABI 11, standard library and wasm-tools only"),
    ("dir", "tests/replay", "the stored replay recordings"),
    ("file", "docs/replay-format.md", "the replay format"),
    ("file", SIM_EVENTS_PAGE, "the sim event queue and its kinds, with the terms it uses defined"),
    ("file", "data/replay_schema.json", "the annotations of the replay format"),
    ("file", "docs/ai-ratings.md", "numeric details of the computer player's ratings"),
    ("file", "docs/schedule.md", "3.1c's order of effects: the tick, the passes, the class of each cross-subsystem call and the split points"),
    ("file", "data/routes.csv", "the scheduler's route table: which subsystem receives each kind a subsystem publishes, when, and the kind of event the subscriber is handed with how its fields are filled (subscriber_kind, subscriber_value, mapping)"),
    ("file", "docs/files-gate.md", "the files gate: the commands a data loader answers and the files it writes"),
    ("file", "tools/filesfixtures.py", "builds the fixture game directories of the files gate, standard library only"),
    ("dir", "reference/files", "the files gate's vectors and the digests of its fixtures"),
    ("file", "docs/core-gate.md", "the core gate: the calls an engine core answers in each group, and how a core is judged"),
    ("file", "docs/presentation-gate.md", "the presentation gate: the frames and sounds a presentation layer must reproduce, and how it is judged"),
    ("file", "docs/view.md", "the view: what a presentation reads of the simulation for one player, and the rule of visibility of each fact"),
    ("file", "tools/corefixtures.py", "builds the WebAssembly fixtures of the core gate's loader and fuel groups, standard library and wasm-tools only"),
    ("dir", "reference/core", "the core gate's vectors and their inputs"),
    ("file", "tools/rastermade.py", "builds the game directory and the display lists of the core gate's raster-made group, standard library and tools/filesfixtures.py only"),
    ("dir", "reference/rastermade", "the raster-made group's stored frames and the digests of its game directory"),
    ("dir", "reference/playmade", "the play group's made scenarios (files the reference's reader accepts and a reader of text lines may not) with their stored traces and events"),
]

ROLES = {
    "game": "Game",
    "sim_globals": "SimGlobals",
    "params": "MeteorShowerParams",
    "vec3": "Vec3",
    "weapon": "WeaponDef",
}
ROLE_HEADERS = ["src/state/sim_globals.h", "src/map/meteors.h", "src/state/sim_events.h", "src/game/settings.h"]
EXTRA_RECORDS = ["UnitWeaponSlot", "SimEvent", "SimEventQueue", "SkirmishOptionsTable", "SkirmishPlayer"]


class Refusal(Exception):
    """The export is refused; the message names the path or the tag."""


def forbidden(path: str) -> bool:
    """Whether the path lies under a directory that never leaves this repository."""
    return path.startswith(FORBIDDEN)


def listed(path: str, contents=None) -> bool:
    """Whether the contents table lists the file, by name or by directory."""
    for kind, entry, _ in (contents if contents is not None else CONTENTS):
        if kind == "file" and path == entry:
            return True
        if kind == "dir" and path.startswith(entry + "/"):
            return True
    return False


def admit(path: str, contents=None) -> None:
    """Raise Refusal unless the path may be exported."""
    if forbidden(path):
        raise Refusal("refused: %s is under %s" % (path, next(p for p in FORBIDDEN if path.startswith(p))))
    if not listed(path, contents):
        raise Refusal("refused: %s is not on the contents list of tools/oraclekit.py" % path)


def git(root: Path, *args: str) -> str:
    """The output of a git command in `root`."""
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, errors="replace").stdout


KIT_MODES = ("100644", "100755")


def tracked(root: Path, prefix: str) -> list[tuple[str, str]]:
    """The (path, mode) of every file in HEAD's tree under a path (the path itself for a file), sorted."""
    if prefix == recordings.TREE or prefix.startswith(recordings.TREE + "/"):
        return sorted((path, "100644") for _, _, path, _ in head_manifest(root) if path == prefix or path.startswith(prefix + "/"))
    out = git(root, "ls-tree", "-r", "-z", "HEAD", "--", prefix)
    rows = []
    for record in out.split("\0")[:-1]:
        meta, path = record.split("\t", 1)
        rows.append((path, meta.split()[0]))
    return sorted(rows)


def head_manifest(root: Path) -> list[recordings.Entry]:
    """The recordings HEAD's manifest names."""
    try:
        return recordings.parse_manifest(subprocess.run(["git", "-C", str(root), "cat-file", "blob", "HEAD:" + recordings.MANIFEST],
                                                        check=True, capture_output=True, text=True).stdout)
    except (subprocess.CalledProcessError, recordings.Error) as e:
        raise Refusal("refused: %s is not readable at HEAD: %s" % (recordings.MANIFEST, e))


def blob(root: Path, path: str) -> bytes:
    """The bytes of a file as HEAD holds it, not as the working tree does; a recording is read from the working tree and must hash as HEAD's manifest says."""
    if path.startswith(recordings.TREE + "/"):
        want = {p: sha for sha, _, p, _ in head_manifest(root)}.get(path)
        file = root / path
        if want is None or not file.is_file() or recordings.sha256_of(file) != want:
            raise Refusal("refused: %s is missing or differs from %s: run `%s`" % (path, recordings.MANIFEST, recordings.FETCH_COMMAND))
        return file.read_bytes()
    return subprocess.run(["git", "-C", str(root), "cat-file", "blob", "HEAD:" + path], check=True,
                          capture_output=True).stdout


def select(root: Path, contents=None, lister=tracked) -> list[str]:
    """Every file of the contents table, admitted one by one; Refusal when an entry has no file or a file is no regular file."""
    out: list[str] = []
    for kind, entry, _ in (contents if contents is not None else CONTENTS):
        found = lister(root, entry)
        if not found:
            raise Refusal("refused: %s on the contents list has no tracked file" % entry)
        for path, mode in found:
            admit(path, contents)
            if mode not in KIT_MODES:
                raise Refusal("refused: %s has mode %s, only regular files (100644, 100755) are exported" % (path, mode))
            out.append(path)
    return sorted(set(out))


def read_tracked(root: Path, path: str) -> bytes:
    """A tracked file of HEAD; Refusal when there is none."""
    try:
        return blob(root, path)
    except subprocess.CalledProcessError:
        raise Refusal("refused: %s has no tracked file" % path)


def provenance_rows(readme: str) -> dict[str, str]:
    """The provenance of each file of the `## Provenance` table of lib/bitexact/README.md; Refusal when the section or the table is missing or a row is malformed."""
    section = re.search(r"^## Provenance[ \t]*$(.*?)(?=^## |\Z)", readme, re.M | re.S)
    if not section:
        raise Refusal("refused: %s has no `## Provenance` section" % PROVENANCE_README)
    lines = [l.strip() for l in section.group(1).splitlines()]
    if PROVENANCE_HEADER not in lines:
        raise Refusal("refused: the Provenance section of %s has no table with the header %s" % (PROVENANCE_README, PROVENANCE_HEADER))
    rows: dict[str, str] = {}
    for line in lines[lines.index(PROVENANCE_HEADER) + 1:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue
        named = re.fullmatch(r"`([^`]+)`", cells[0]) if len(cells) >= 2 else None
        if not named:
            raise Refusal("refused: a row of the Provenance table of %s does not start with a backticked path: %s" % (PROVENANCE_README, line))
        rows[named.group(1)] = cells[1]
    return rows


def check_provenance(readme: str, imports: dict[str, str]) -> None:
    """Refusal naming the path when a row has an unknown provenance, or a file to import has no row or a row that is not computed or published."""
    rows = provenance_rows(readme)
    for path, kind in sorted(rows.items()):
        if kind not in PROVENANCE_KINDS:
            raise Refusal("refused: %s has the provenance %r in %s, not one of %s" % (path, kind, PROVENANCE_README, ", ".join(PROVENANCE_KINDS)))
    for path in sorted(imports):
        if path not in rows:
            raise Refusal("refused: %s is imported into the kit and has no row in the Provenance table of %s" % (path, PROVENANCE_README))
        if rows[path] not in IMPORT_KINDS:
            raise Refusal("refused: %s is %s in %s, and only %s files are imported into the kit" % (
                path, rows[path], PROVENANCE_README, " or ".join(IMPORT_KINDS)))


def copyright_line(licence: str) -> str:
    """The Copyright line of the repository's LICENSE whose parenthesis names lib/bitexact/, without the parenthesis."""
    for line in licence.splitlines():
        holder, paren, scope = line.strip().rpartition(" (")
        if holder.startswith("Copyright") and paren and RUNTIME_COPYRIGHT_SCOPE in scope:
            return holder
    raise Refusal("refused: %s has no Copyright line naming %s in parentheses" % (LICENSE_SOURCE, RUNTIME_COPYRIGHT_SCOPE))


def runtime_license(licence: str) -> bytes:
    """The licence text of the kit's runtime/: LICENSE without the paragraph that says which files it covers, and with
    only the copyright line of the runtime's files."""
    copyright = copyright_line(licence)
    paragraphs = []
    for p in licence.strip("\n").split("\n\n"):
        if p.startswith("This licence covers"):
            continue
        paragraphs.append(copyright if p.startswith("Copyright") else p)
    return ("\n\n".join(paragraphs) + "\n").encode()


def mit_header(path: str, data: bytes, copyright: str) -> bytes:
    """An imported file with its MIT header: a block comment for C, `#` lines (after a shebang) for Python."""
    notes = ["SPDX-License-Identifier: MIT", copyright, "The full licence text is in %s." % RUNTIME_LICENSE]
    if path.endswith(".py"):
        head = b""
        if data.startswith(b"#!"):
            head, _, data = data.partition(b"\n")
            head += b"\n"
        return head + ("".join("# %s\n" % n for n in notes) + "\n").encode() + data
    return ("/*\n" + "".join(" * %s\n" % n for n in notes) + " */\n\n").encode() + data


def runtime_files(root: Path, imports: dict[str, str], lister=tracked) -> dict[str, bytes]:
    """The kit's runtime/: the imported files with their headers, runtime/LICENSE and the vectors; Refusal when a file or the vectors are not tracked."""
    if not imports:
        return {}
    check_provenance(read_tracked(root, PROVENANCE_README).decode(), imports)
    licence = read_tracked(root, LICENSE_SOURCE).decode()
    copyright = copyright_line(licence)
    files = {RUNTIME_LICENSE: runtime_license(licence)}
    for path, kit_path in sorted(imports.items()):
        files[kit_path] = mit_header(kit_path, read_tracked(root, path), copyright)
    found = lister(root, VECTORS_SOURCE)
    if not found:
        raise Refusal("refused: %s has no tracked file" % VECTORS_SOURCE)
    for path, mode in found:
        if mode not in KIT_MODES:
            raise Refusal("refused: %s has mode %s, only regular files (100644, 100755) are exported" % (path, mode))
        files[VECTORS_DIR + "/" + path.removeprefix(VECTORS_SOURCE + "/")] = blob(root, path)
    return files


def highest(names: list[str], pattern: re.Pattern) -> str | None:
    """The name matching `pattern` with the highest number (v23 before v100), None when none match."""
    hits = [(int(m.group(1)), n) for n in names if (m := pattern.match(n))]
    return max(hits)[1] if hits else None


def version_tags(root: Path) -> dict[str, str | None]:
    """The interfaces-v* tag on HEAD and the highest reference-traces-v* tag reachable from HEAD, each None when absent."""
    out: dict[str, str | None] = {}
    out["interfaces"] = highest(git(root, "tag", "--points-at", "HEAD").split(), TAG_PATTERNS["interfaces"])
    out["reference_traces"] = highest(git(root, "tag", "--merged", "HEAD").split(), TAG_PATTERNS["reference_traces"])
    return out


def tag_commits(root: Path, tags: dict[str, str | None]) -> dict[str, str | None]:
    """The commit each tag names, None for a missing tag."""
    return {k: git(root, "rev-list", "-n", "1", v).strip() if v else None for k, v in tags.items()}


def check_traces(root: Path, tags: dict[str, str | None], untagged: bool) -> None:
    """Refuse when a file under reference/ other than a .md file differs between the traces tag and HEAD."""
    if untagged or tags["reference_traces"] is None:
        return
    names = git(root, "diff", "--name-only", tags["reference_traces"], "HEAD", "--", "reference/").splitlines()
    changed = [n for n in names if not n.endswith(".md")]
    if changed:
        raise Refusal("refused: %s differs from HEAD in:\n%s" % (tags["reference_traces"], "\n".join(changed)))


def check_tags(tags: dict[str, str | None], untagged: bool) -> dict | None:
    """The kit's version, the pair of tags; None with --untagged; Refusal when a tag is missing."""
    if untagged:
        return None
    missing = [k for k, v in tags.items() if v is None]
    if missing:
        raise Refusal("refused: no %s tag on the commit (--untagged writes a kit without a version)" %
                      ", ".join(TAG_PATTERNS[k].pattern.strip("^$").replace(r"(\d+)", "*") for k in missing))
    return dict(tags)


def digest(data: bytes) -> str:
    """The sha256 of the bytes in hex."""
    return hashlib.sha256(data).hexdigest()


def manifest_of(files: dict[str, bytes], commit: str, tags: dict, version: dict | None, commits: dict | None = None) -> dict:
    """The manifest: each file's path, sha256 and size, then the commit, the tags with their commits, the version and the tool version."""
    return {
        "tool_version": TOOL_VERSION,
        "commit": commit,
        "tags": tags,
        "tag_commits": commits if commits is not None else {k: None for k in tags},
        "version": version,
        "files": [{"path": p, "sha256": digest(files[p]), "size": len(files[p])} for p in sorted(files)],
    }


def verify(out: Path) -> list[str]:
    """The files of an export whose hash or size differs from the manifest, missing, or not in it."""
    manifest = json.loads((out / MANIFEST).read_text())
    problems: list[str] = []
    listed_paths = {f["path"] for f in manifest["files"]}
    for f in manifest["files"]:
        path = out / f["path"]
        if not path.is_file():
            problems.append("missing: " + f["path"])
            continue
        data = path.read_bytes()
        if digest(data) != f["sha256"] or len(data) != f["size"]:
            problems.append("differs: " + f["path"])
    for path in sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()):
        if path != MANIFEST and path not in listed_paths:
            problems.append("unlisted: " + path)
    return problems


ANONYMOUS = re.compile(r"\((anonymous|unnamed)(?: \w+)? at [^)]*\)")
SIZE_PROBE = re.compile(r"char\[(\d+)\] s(\d+)$", re.M)


def clean_type(text: str) -> str:
    """A field type as clang prints it, without the build's absolute paths."""
    return ANONYMOUS.sub(r"(\1)", text)


def unnamed_bits(text: str, type_name: str, base: int = 0) -> list[dict]:
    """The bit-fields inside an unnamed record type of a layout dump, each as {name, bit, width} from the start of the owning field."""
    import stateclasses
    found = stateclasses.layout_fields(text, type_name)
    out: list[dict] = []
    for f in (found[1] if found else []):
        if f.bits:
            out.append({"name": f.name, "bit": base + f.start * 8 + f.bit_low, "width": f.bit_high - f.bit_low + 1})
        elif ANONYMOUS.search(f.type):
            out += unnamed_bits(text, f.type, base + f.start * 8)
    return out


def record_entry(text: str, name: str, size: int) -> dict:
    """{size, bases, vptr, fields} of one record of a clang layout dump; fields have no sizes yet."""
    import stateclasses
    found = stateclasses.layout_fields(text, name)
    fields: list[dict] = []
    bases: list[dict] = []
    vptr = False
    for f in (found[1] if found else []):
        if f.name == "pointer)":
            vptr = True
        elif f.name == "base)":
            bases.append({"type": clean_type(f.type.replace(" (primary", "")), "offset": f.start})
        elif f.name == "(base)":
            bases.append({"type": clean_type(f.type), "offset": f.start})
        elif re.match(r"^[A-Za-z_]\w*$", f.name):
            item = {"name": f.name, "offset": f.start, "size": None, "type": clean_type(f.type)}
            if f.bits:
                item["bit_offset"] = f.bit_low
                item["bit_width"] = f.bit_high - f.bit_low + 1
            elif ANONYMOUS.search(f.type) and (bits := unnamed_bits(text, f.type)):
                item["bits"] = bits
            fields.append(item)
    return {"size": size, "bases": bases, "vptr": vptr, "fields": fields}


def probe_text(includes: list[str], records: dict[str, dict]) -> tuple[str, list[tuple[str, dict]]]:
    """A translation unit with one char array per sized field, its length the field's sizeof, and the fields in order."""
    import layoutasserts
    order = [(r, f) for r, e in records.items() for f in e["fields"] if "bit_width" not in f]
    lines = ["#include " + i for i in layoutasserts.SYSTEM_INCLUDES] + layoutasserts.PRELUDE
    lines += ['#include "%s"' % i for i in includes]
    lines += ["#undef " + n for n in sorted({f["name"] for _, f in order})]
    lines += ["", "struct OraclekitSizes {"]
    lines += ["char s%d[sizeof(%s::%s)];" % (i, r, f["name"]) for i, (r, f) in enumerate(order)]
    lines.append("};")
    return "\n".join(lines) + "\n", order


def fill_sizes(includes: list[str], records: dict[str, dict], flags: list[str], directory: str, run) -> int:
    """Set each field's size from clang's own sizeof; fields clang refuses (private) keep None. Returns how many."""
    import layoutasserts
    text, order = probe_text(includes, records)
    for _ in range(3):
        result = run(flags, directory, text, True)
        bad = {int(m.group("line")) - 1 for m in layoutasserts.DIAGNOSTIC.finditer(result.stderr.replace("\r", ""))
               if Path(m.group("file")).name == layoutasserts.UNIT_NAME}
        if not bad:
            break
        text = "\n".join(l for i, l in enumerate(text.split("\n")) if i not in bad)
    else:
        raise SystemExit("oraclekit: the size probe does not settle")
    sizes = {int(m.group(2)): int(m.group(1)) for m in SIZE_PROBE.finditer(result.stdout)}
    count = 0
    for i, (_, f) in enumerate(order):
        if i in sizes:
            f["size"] = sizes[i]
            count += 1
    return count


def generate_layout(root: Path, build_dir: Path, run=None) -> dict:
    """The layout.json document: every record the block holds and the role-tagged records."""
    import layoutasserts
    run = run or layoutasserts.run_clang
    names, homes, cpp_only = layoutasserts.block_types()
    flags, directory = layoutasserts.clang_flags(build_dir)
    includes = layoutasserts.include_order(homes)
    extra = [Path(layoutasserts.os.path.relpath(root / h, layoutasserts.OUT_DIR)).as_posix() for h in ROLE_HEADERS]
    includes = includes + [i for i in extra if i not in includes]
    wanted = set(homes) | set(ROLES.values()) | set(EXTRA_RECORDS)
    probe = run(flags, directory, layoutasserts.emit(includes, []), True)
    if layoutasserts.DIAGNOSTIC.findall(probe.stderr) or probe.returncode:
        raise SystemExit("oraclekit: the headers do not compile together:\n" + "\n".join(probe.stderr.splitlines()[:20]))
    found = layoutasserts.parse_records(probe.stdout, wanted)
    absent = sorted(wanted - set(found))
    if absent:
        raise SystemExit("oraclekit: no layout for " + " ".join(absent))
    records = {n: record_entry(probe.stdout, n, found[n].size) for n in sorted(wanted)}
    unsized = fill_sizes(includes, records, flags, directory, run)
    total = sum(len([f for f in e["fields"] if "bit_width" not in f]) for e in records.values())
    if unsized != total:
        raise SystemExit("oraclekit: %d of %d field sizes could not be read from clang" % (total - unsized, total))
    for role, name in ROLES.items():
        records[name]["role"] = role
    records["BlockVector"] = block_vector_record(probe.stdout)
    return {"layout_version": wasm_modules.LAYOUT_VERSION, "records": records, "class_words": class_words(root, records)}


BLOCK_VECTOR_PROBE = "BlockVector<int>"


def block_vector_record(text: str) -> dict:
    """The record every `BlockVector<T>` field of the layout is: its padding byte and its three words (Ref<T>, the block offsets of the first element, of the end of the elements and of the end of the storage), read from the layout of one instantiation."""
    import stateclasses
    found = stateclasses.layout_fields(text, BLOCK_VECTOR_PROBE)
    if not found:
        raise SystemExit("oraclekit: no layout for " + BLOCK_VECTOR_PROBE)
    size, members = found
    starts = [m.start for m in members if re.match(r"^[A-Za-z_]\w*$", m.name)]
    fields = []
    for m in members:
        if not re.match(r"^[A-Za-z_]\w*$", m.name):
            continue
        end = min([x for x in starts if x > m.start] + [size])
        fields.append({"name": m.name, "offset": m.start, "size": 1 if m.type == "unsigned char" else end - m.start,
                       "type": "Ref<T>" if m.type == "Ref<int>" else clean_type(m.type)})
    return {"size": size, "bases": [], "vptr": False, "fields": fields, "template": "T"}


CLASS_WORDS = "data/class_words.csv"
REPLAY_SCHEMA = "data/replay_schema.json"


def class_words(root: Path, records: dict[str, dict]) -> list[dict]:
    """The class word table of docs/module-abi.md, 7.1, in data/class_words.csv's order: each word's index, the kind that holds it, and its offset in the object (with the base whose word it is when that is not 0); a removed class has `removed` and no offset, and its word is 0."""
    types = {o["name"]: o["type"] for o in json.loads((root / REPLAY_SCHEMA).read_text())["objects"]}
    out = []
    for row in csv.DictReader(io.StringIO((root / CLASS_WORDS).read_text())):
        entry = {"index": int(row["index"]), "class": row["class"], "offset": 0}
        if row.get("removed") == "yes":
            entry = {"index": entry["index"], "class": row["class"], **({"base": row["base"]} if row["base"] else {}), "removed": True}
        elif row["base"]:
            found = [b["offset"] for b in records.get(types.get(row["class"], ""), {}).get("bases", []) if b["type"] == row["base"]]
            if len(found) != 1:
                raise SystemExit("oraclekit: %s: the layout has no base %s of %s" % (CLASS_WORDS, row["base"], row["class"]))
            entry["base"] = row["base"]
            entry["offset"] = found[0]
        out.append(entry)
    if [e["index"] for e in out] != list(range(len(out))):
        raise SystemExit("oraclekit: %s: the indexes do not run from 0 in row order" % CLASS_WORDS)
    return out


def csv_rows(data: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """The header and the rows of a CSV file."""
    reader = csv.DictReader(io.StringIO(data.decode()))
    return list(reader.fieldnames or []), list(reader)


def csv_bytes(header: list[str], rows: list[dict[str, str]]) -> bytes:
    """A CSV file of the rows, in the header's column order, with \\n line ends."""
    out = io.StringIO()
    writer = csv.DictWriter(out, header, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


class Names:
    """What the coupling files may call an item: the identifiers the kit defines, the slots of each interface, the state class of each allocation site, and the renames made."""

    def __init__(self, known: set[str], seams: dict[str, set[str]], classes: dict[str, str]):
        self.known = known
        self.seams = seams
        self.classes = classes
        self.counts = {"slot": 0, "call": 0, "state class": 0, "heap": 0, "undefined class": 0, "undefined heap": 0, "merged": 0}

    def slot(self, function: str, writer: str, reader: str) -> str:
        """`interface.Slot` for a function called through a seam, the reader's interface first; `call` when no interface has it."""
        owners = [i for i in (reader, writer) if function in self.seams.get(i, ())]
        owners = owners or [i for i, slots in sorted(self.seams.items()) if function in slots]
        if owners and (len(owners) == 1 or owners[0] in (reader, writer)):
            self.counts["slot"] += 1
            return "%s.%s" % (owners[0], function)
        self.counts["call"] += 1
        return "call"

    def allocation(self, item: str) -> str:
        """The state class of an allocation site named by the function that made it, else `heap`."""
        name = self.classes.get(item)
        self.counts["state class" if name else "heap"] += 1
        return name or "heap"

    def item(self, item: str) -> str:
        """The behavioural name of an item: the item, or the state class that holds it (`heap` when none does) when the kit does not define it."""
        item = STREAM_NAMES.get(item, item)
        if ALLOCATION_ITEM.search(item):
            return self.allocation(item)
        if speclint.identifiers(item) <= self.known and not SOURCE_FILE.search(item):
            return item
        name = self.classes.get(item) or self.classes.get(item.split("::", 1)[0])
        self.counts["undefined class" if name else "undefined heap"] += 1
        return name or "heap"


MERGE_KEYS = {
    "dependencies": ("writer", "reader", "item", "phase", "class"),
    "phase_dependencies": ("writer", "reader", "item", "phase_from", "phase_to", "class"),
    "pass_reads": ("pass", "item", "reader", "evidence"),
    "presentation_reads": ("item", "reader", "pattern", "covered_by_event", "visibility"),
    "presentation_feeds": ("writer", "reader", "item", "phase"),
    "dependency_checks": ("writer", "reader", "item", "phase", "group"),
}


def keep_items(rows: list[dict[str, str]], names: Names, key: tuple[str, ...] = ()) -> list[dict[str, str]]:
    """The rows with their items renamed (an `indirect` row's item becomes its seam slot); rows that then share `key` merge into the one with the most runs, its flags joined."""
    out: dict[tuple, dict[str, str]] = {}
    for r in rows:
        if "indirect" in r.get("flags", "").split(";"):
            r["item"] = names.slot(r["item"], r["writer"], r["reader"])
        elif "item" in r:
            r["item"] = names.item(r["item"])
        k = tuple(r[c] for c in key) if key else (id(r),)
        if k not in out:
            out[k] = r
            continue
        names.counts["merged"] += 1
        old = out[k]
        flags = ";".join(sorted({*old.get("flags", "").split(";"), *r.get("flags", "").split(";")} - {""}))
        if int(r.get("runs") or 0) > int(old.get("runs") or 0):
            old, r = r, old
        if "flags" in old:
            old["flags"] = flags
        out[k] = old
    return list(out.values())


def kit_items(data: bytes, names: Names, name: str = "") -> bytes:
    """A CSV file with an `item` column, its items renamed and the rows that then share a key merged."""
    header, rows = csv_rows(data)
    return csv_bytes(header, keep_items(rows, names, MERGE_KEYS.get(name, ())))


def kit_draws(data: bytes, names: Names, name: str = "") -> bytes:
    """data/draws.csv with `function` replaced by `site`, the number of the row within its pass, stream and subsystem, and the evidence items renamed."""
    header, rows = csv_rows(data)
    count: dict[tuple[str, str, str], int] = {}
    for r in rows:
        r["stream"] = STREAM_NAMES.get(r["stream"], r["stream"])
        key = (r["pass"], r["stream"], r["subsystem"])
        count[key] = count.get(key, 0) + 1
        r["site"] = str(count[key])
        r["evidence"] = ";".join(dict.fromkeys(names.item(e) for e in r["evidence"].split(";") if e))
    return csv_bytes([("site" if c == "function" else c) for c in header], rows)


def kit_pass_reads(data: bytes, names: Names, name: str = "") -> bytes:
    """data/pass_reads.csv without `function`: rows of one pass, item, reader and evidence merge, with the most runs and its example."""
    header, rows = csv_rows(data)
    merged = keep_items(rows, names, MERGE_KEYS["pass_reads"])
    return csv_bytes([c for c in header if c != "function"], sorted(merged, key=lambda r: tuple(r[c] for c in MERGE_KEYS["pass_reads"])))


COUPLING_KIT = {"draws": kit_draws, "pass_reads": kit_pass_reads, "phase_boundaries": lambda data, names, name="": data}
SLOT = re.compile(r"\(\s*(?:__\w+\s*)?\*\s*(\w+)\s*\)")


def interface_slots(root: Path) -> dict[str, set[str]]:
    """The slot names of each interface header, by the header's name without its suffix."""
    return {Path(p).stem: set(SLOT.findall(blob(root, p).decode()))
            for p, _ in tracked(root, "interfaces") if p.endswith(".h")}


def state_classes(data: bytes) -> dict[str, str]:
    """The class of each variable, region and allocation site of data/state_classes.csv."""
    return {r["name"]: r["class"] for r in csv_rows(data)[1]}


def coupling_files(read, names: Names) -> dict[str, bytes]:
    """The kit's coupling/ files, derived from the data/ CSV files `read(path)` returns."""
    return {"%s/%s.csv" % (COUPLING_DIR, name): COUPLING_KIT.get(name, kit_items)(read("data/%s.csv" % name), names, name)
            for name in COUPLING}


def renames(counts: dict[str, int]) -> str:
    """Two lines: the items renamed to a seam slot, `call`, a state class and `heap`; then the undefined items renamed and the rows merged."""
    return ("oraclekit: renamed %d indirect items to interface.Slot, %d to call, %d allocation sites to a state class, %d to heap\n"
            "oraclekit: renamed %d undefined items to a state class, %d to heap; merged %d rows that then shared a key" % (
                counts["slot"], counts["call"], counts["state class"], counts["heap"],
                counts["undefined class"], counts["undefined heap"], counts["merged"]))


def kit_modules(data: bytes) -> bytes:
    """The module manifest of the kit: wasm/modules.json without the fields of a module entry that name its source files, and
    `"blocked": true` in place of a blocked entry's reason."""
    manifest = json.loads(data)
    for where, value in [("", manifest.get("layout"))] + [(e.get("name", "?") + ": ", e.get("layout")) for e in manifest.get("modules", [])]:
        if value != wasm_modules.LAYOUT_VERSION:
            raise Refusal("refused: %s has %slayout %r, not the layout.json version %d" % (MODULES, where, value, wasm_modules.LAYOUT_VERSION))
    for entry in manifest.get("modules", []):
        for field in MODULE_SOURCE_FIELDS:
            entry.pop(field, None)
        if "blocked" in entry:
            entry["blocked"] = True
    return (json.dumps(manifest, indent=1) + "\n").encode()


def code_table_names(data: bytes) -> dict[tuple[str, str], str]:
    """The kit name of each (table, entry) of tools/oraclekit/code_tables.csv."""
    header, rows = csv_rows(data)
    if header != CODE_TABLE_COLUMNS:
        raise Refusal("refused: %s has the columns %s, not %s" % (CODE_TABLES_SOURCE, ",".join(header), ",".join(CODE_TABLE_COLUMNS)))
    return {(r["table"], r["entry"]): r["kit_name"] for r in rows}


def drop(entry: dict, fields: tuple[str, ...]) -> None:
    """Remove the given keys from a schema entry; an entry that is not an object has none."""
    if isinstance(entry, dict):
        for field in fields:
            entry.pop(field, None)


def free_functions(header: str) -> dict[str, str]:
    """The function declarations of a header, by name, each as its one line of text."""
    return {m.group(2): " ".join(m.group(1).split()) for m in FREE_FUNCTION.finditer(header)}


def kit_services(services: list[dict], header: str) -> list[dict]:
    """The services of the kit: a member service (one with an `owner`) whose name the kit's services header declares as a free
    function, with that declaration in place of its member one; one the header does not declare is left out."""
    declared = free_functions(header)
    kept = []
    for service in services:
        if "owner" in service:
            if service.get("name") not in declared:
                continue
            service["declaration"] = declared[service["name"]]
        kept.append(service)
    return kept


def kit_schema(data: bytes, names: dict[tuple[str, str], str], undeclared: set[str] = frozenset(),
               services_header: str | None = None) -> bytes:
    """The replay schema of the kit: without the fields that name source files, functions, globals and types, without the
    services and callback interfaces named by an `undeclared` identifier, with each member service declared as the free
    function of `services_header` (or left out when it declares none), and with each code table entry renamed to its kit
    name. Refusal when an entry has no kit name or a kit name has no entry."""
    schema = json.loads(data)
    annotations = schema.get("annotations", {})
    drop(annotations, ("includes",) + SCHEMA_CHECK_ANNOTATIONS)
    for subsystems in (annotations.get("subsystems", {}), schema.get("subsystems", {})):
        for subsystem in subsystems.values():
            slots = list(subsystem.get("slots", {}).values()) + list(subsystem.get("header", {}).get("unrecorded", {}).values())
            for slot in slots:
                drop(slot, SLOT_SOURCE_FIELDS)
                for arg in slot.get("args", []):
                    drop(arg, FIELD_SOURCE_FIELDS)
    kinds = list(annotations.get("objects", {}).values()) + list(schema.get("objects", []))
    for kind in kinds:
        drop(kind, KIND_SOURCE_FIELDS)
        for field in kind.get("fields", []):
            drop(field, FIELD_SOURCE_FIELDS)
    callbacks = annotations.get("callbacks", {})
    for name in list(callbacks):
        if ({name} | {m.get("name") for m in callbacks[name].get("methods", [])}) & undeclared:
            del callbacks[name]
        else:
            callbacks[name].pop("header", None)
    if "game_aliases" in annotations:
        annotations["game_aliases"] = {k: v for k, v in annotations["game_aliases"].items() if not speclint.identifiers(k) & undeclared}
    if "services" in annotations:
        annotations["services"] = [s for s in annotations["services"] if s.get("name") not in undeclared]
        for service in annotations["services"]:
            if "declaration" in service:
                service["declaration"] = UNDECLARED_POINTER.sub(
                    lambda m: "void*" if m.group(1) in undeclared else m.group(0), service["declaration"])
        if services_header is not None:
            annotations["services"] = kit_services(annotations["services"], services_header)
    for service in annotations.get("services", []):
        drop(service, SERVICE_SOURCE_FIELDS)
    for spec in annotations.get("subsystems", {}).values():
        if "services" in spec:
            spec["services"] = [name for name in spec["services"] if name not in undeclared]
    for load in annotations.get("loads", {}).values():
        drop(load, ("loader",))
    entries = set()
    for table, spec in annotations.get("code_tables", {}).items():
        spec.pop("headers", None)
        entries |= {(table, e) for e in spec.get("entries", [])}
        spec["entries"] = [names.get((table, e), e) for e in spec.get("entries", [])]
    problems = ["%s[%s] has no row in %s" % (t, e, CODE_TABLES_SOURCE) for t, e in sorted(entries - set(names))]
    problems += ["%s names %s[%s], which %s does not have" % (CODE_TABLES_SOURCE, t, e, SCHEMA) for t, e in sorted(set(names) - entries)]
    if problems:
        raise Refusal("refused: the code tables of %s and %s differ:\n%s" % (SCHEMA, CODE_TABLES_SOURCE, "\n".join(problems)))
    return (json.dumps(schema, indent=1) + "\n").encode()


def names_source(data: bytes) -> list[str]:
    """What in a text names a source path or file: the matches of SOURCE_NAME."""
    return sorted({m.group(0) for m in SOURCE_NAME.finditer(data.decode())})


def check_names(files: dict[str, bytes]) -> None:
    """Raise Refusal when the kit's manifest, NaN pass or fuel pass names a source."""
    for path in (MODULES, NAN_PASS, FUEL_PASS):
        found = names_source(files[path]) if path in files else []
        if found:
            raise Refusal("refused: %s names the source: %s" % (path, ", ".join(found)))


KIND_ENUM = re.compile(r"enum\s+SimEventKind\b[^{]*\{(.*?)\}", re.S)
KIND_VALUE = re.compile(r"\bSIM_EVENT_(\w+)\s*=\s*(\d+)")
PAGE_SECTION = re.compile(r"^### (SIM_EVENT_\w+)\s*$", re.M)
PAGE_VALUE = re.compile(r"^Value (\d+)\.", re.M)
PAGE_ARGUMENT = re.compile(r"^\| (\d+)(?: to (\d+))? \| ([^|]*) \| (.*) \|$", re.M)
PAGE_FLAGS = re.compile(r"^Flags: (.*)$", re.M)
PAGE_PHASES = re.compile(r"^Phases: (.*?)\.?$", re.M)
KIND_COLUMNS = ["kind", "value", "arguments", "records", "flags", "phases", "argument_list"]
TERM_COLUMNS = ["term", "definition", "kit_reference"]
TERMS_TITLE = "## Terms"


def enum_kinds(header: str) -> dict[str, int]:
    """The SimEventKind enumerators of an interface header, by name (SIM_EVENT_...), with their values."""
    block = KIND_ENUM.search(header)
    if not block:
        raise Refusal("refused: %s has no enum SimEventKind" % SIM_EVENTS_HEADER)
    return {"SIM_EVENT_" + m.group(1): int(m.group(2)) for m in KIND_VALUE.finditer(block.group(1))}


def page_kinds(page: str) -> dict[str, dict]:
    """The kind sections of docs/sim-events.md: value, argument rows, flags text and phases text of each."""
    parts = PAGE_SECTION.split(page)
    out: dict[str, dict] = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        body = re.split(r"^## ", body, maxsplit=1, flags=re.M)[0]
        value = PAGE_VALUE.search(body)
        flags = PAGE_FLAGS.search(body)
        phases = PAGE_PHASES.search(body)
        out[name] = {
            "value": int(value.group(1)) if value else None,
            "arguments": [(int(m.group(1)), int(m.group(2) or m.group(1)), m.group(3), m.group(4))
                          for m in PAGE_ARGUMENT.finditer(body)],
            "flags": flags.group(1) if flags else "",
            "phases": phases.group(1) if phases else "",
        }
    return out


def kinds_table(header: str, page: str) -> bytes:
    """interfaces/sim_events.csv: a row for each SimEventKind (value from the enum), with the arguments, records, flags and
    phases the page states for it. Refusal when the enum and the page do not list the same kinds with the same values."""
    enum = enum_kinds(header)
    sections = page_kinds(page)
    problems = ["%s is in the enum and not on the page" % n for n in sorted(set(enum) - set(sections))]
    problems += ["%s is on the page and not in the enum" % n for n in sorted(set(sections) - set(enum))]
    for name in sorted(set(enum) & set(sections)):
        if sections[name]["value"] != enum[name]:
            problems.append("%s is %s on the page and %d in the enum" % (name, sections[name]["value"], enum[name]))
    if problems:
        raise Refusal("refused: the sim event kinds of %s and %s differ:\n%s" % (SIM_EVENTS_HEADER, SIM_EVENTS_PAGE, "\n".join(problems)))
    rows = []
    for name, value in sorted(enum.items(), key=lambda kv: kv[1]):
        section = sections[name]
        count = max((last + 1 for _, last, _, _ in section["arguments"]), default=0)
        flags = re.sub(r"\s*Two records \([^)]*\)\.?", "", section["flags"]).strip().rstrip(".") or "none"
        rows.append({"kind": name, "value": str(value), "arguments": str(count), "records": "2" if count > 6 else "1" if value else "0",
                     "flags": flags, "phases": section["phases"],
                     "argument_list": " | ".join("%s%s %s: %s" % (first, "" if last == first else "-%d" % last, kind, meaning)
                                                  for first, last, kind, meaning in section["arguments"])})
    return csv_bytes(KIND_COLUMNS, rows)


HEX_NUMBER = re.compile(r"\b0x[0-9a-fA-F]+\b")
TERM_PATTERNS = [
    (re.compile(r"\b(?:call flag|called with flag) (0x[0-9a-fA-F]+|\d+)"), "call flag {}"),
    (re.compile(r"\bstate (\d+)(?: of the (\w+) order)?"), "state {}"),
    (re.compile(r"\bkill types? (?:is not )?(\d+(?:(?:, | and | or )\d+)*)", re.I), "kill type {}"),
    (re.compile(r"\bdamage (?:kind|type)s? (?:other than |except |is )?(\d+)(?: and except (\d+))?"), "damage kind {}"),
    (re.compile(r"\(kinds (\d+) and (\d+) do record\)"), "damage kind {}"),
    (re.compile(r"\bmap flags? (\d+)(?: and (\d+))?"), "map flag {}"),
    (re.compile(r"\bgame types? (?:is not |not |must be )?(\d+(?:(?: or |, )\d+)*)"), "game type {}"),
    (re.compile(r"\bof type (\d+(?:(?:, | or )\d+)*)"), "player type {}"),
    (re.compile(r"\bmatch flag (\d+)"), "match flag {}"),
    (re.compile(r"\bnet game flag (\d+)"), "net game flag {}"),
    (re.compile(r"\bspot flag bit (\d+)"), "spot flag bit {}"),
    (re.compile(r"\bactivation bits? (\d+)|\band bit (\d+) \(value \d+\)"), "activation bit {}"),
    (re.compile(r"\bdefinition's flag (\d+) of the second flags byte"), "definition's flag {} of the second flags byte"),
]


def norm_term(text: str) -> str:
    """A term as compared: lower case, hex numbers as decimal."""
    return HEX_NUMBER.sub(lambda m: str(int(m.group(0), 16)), text.strip().lower())


def page_terms(page: str) -> tuple[set[str], set[int]]:
    """The numbered terms a page uses (as `call flag 8`, `kill type 3`, `state 2 of the pickup order`, normalised) and the
    hex numbers it writes, as integers."""
    body = page.split("\n" + TERMS_TITLE + "\n")[0]
    keys: set[str] = set()
    for pattern, template in TERM_PATTERNS:
        for m in pattern.finditer(body):
            groups = [g for g in m.groups() if g]
            if template == "state {}":
                keys.add(norm_term("state %s%s" % (groups[0], " of the %s order" % groups[1] if len(groups) > 1 else "")))
                continue
            for number in re.findall(r"0x[0-9a-fA-F]+|\d+", " ".join(groups)):
                keys.add(norm_term(template.format(number)))
    return keys, {int(h, 16) for h in HEX_NUMBER.findall(body)}


def term_rows(data: bytes) -> list[dict[str, str]]:
    """The rows of tools/oraclekit/sim_event_terms.csv, each with a term and a definition."""
    header, rows = csv_rows(data)
    if header != TERM_COLUMNS:
        raise Refusal("refused: %s has the columns %s, not %s" % (TERMS_SOURCE, ",".join(header), ",".join(TERM_COLUMNS)))
    empty = [r["term"] or "(no term)" for r in rows if not r["term"].strip() or not r["definition"].strip()]
    if empty:
        raise Refusal("refused: %s has a row without a term or a definition: %s" % (TERMS_SOURCE, ", ".join(empty)))
    return rows


def check_terms(page: str, rows: list[dict[str, str]]) -> None:
    """Refusal when the page uses a numbered term or a hex number that no row defines, or a row defines a term the page does not use."""
    keys, hexes = page_terms(page)
    defined = {norm_term(r["term"]) for r in rows}
    defined_hex = {int(h, 16) for r in rows for h in HEX_NUMBER.findall(r["term"])}
    undefined = sorted(keys - defined) + ["0x%x" % h for h in sorted(hexes - defined_hex)]
    unused = sorted(norm_term(r["term"]) for r in rows if norm_term(r["term"]) not in keys
                    and not {int(h, 16) for h in HEX_NUMBER.findall(r["term"])} & hexes)
    problems = ["%s is used by %s and has no row in %s" % (t, SIM_EVENTS_PAGE, TERMS_SOURCE) for t in undefined]
    problems += ["%s is defined in %s and %s does not use it" % (t, TERMS_SOURCE, SIM_EVENTS_PAGE) for t in unused]
    if problems:
        raise Refusal("refused: the terms of %s do not match:\n%s" % (SIM_EVENTS_PAGE, "\n".join(problems)))


def cell(text: str) -> str:
    """Text for a Markdown table cell."""
    return text.replace("|", "/").replace("\n", " ").strip()


LIST_ENTRY = re.compile(r", (?=\d+ )")
LIST_MIN = 8


def one_entry_per_line(page: str) -> str:
    """The page with each long numbered list of its Tables section (`N name, N name, ...`) set one entry to a line.

    On one line the list reads, once the leak check has blanked its quoted names, as a run of numbers and commas that the source
    also has (an array of numbers), a hit that no wording of the page can avoid; a bullet between the entries ends the run."""
    head, marker, rest = page.partition("\n## Tables\n")
    if not marker:
        return page
    body, end, tail = rest.partition("\n## ")
    paragraphs = []
    for paragraph in body.split("\n\n"):
        entries = LIST_ENTRY.split(paragraph)
        intro, colon, first = entries[0].rpartition(": ")
        if len(entries) < LIST_MIN or not colon or not first[:1].isdigit():
            paragraphs.append(paragraph)
            continue
        paragraphs.append(intro + ":\n\n" + "\n".join("- " + entry for entry in [first] + entries[1:]))
    return head + marker + "\n\n".join(paragraphs) + end + tail


def kit_page(page: str, rows: list[dict[str, str]]) -> bytes:
    """The page of the kit: the repository page with its numbered lists one entry to a line, then a Terms section that defines
    each internal term the page uses."""
    check_terms(page, rows)
    page = one_entry_per_line(page)
    lines = ["", TERMS_TITLE, "",
             "The conditions above use the engine's own flag, state and kind numbers. Each is defined here, with the field of "
             "`layout.json` or the interface that holds it where the kit has one.", "",
             "| Term | Meaning | In the kit |", "|---|---|---|"]
    lines += ["| %s | %s | %s |" % (cell(r["term"]), cell(r["definition"]), cell(r["kit_reference"]) or "this page") for r in rows]
    return (page.rstrip("\n") + "\n" + "\n".join(lines) + "\n").encode()


STRUCTURED_DIRS = ("interfaces/", "tests/replay/", "reference/")
DECLARED_DIRS = ("interfaces/",)
GENERATED = (SIM_EVENTS_TABLE,)


def text_of(data: bytes) -> str | None:
    """The text of a file, None when it is binary."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def structured(path: str) -> bool:
    """Whether a kit file defines names: the json, the interface headers, the stored reference data and the recordings."""
    return path not in GENERATED and (path.endswith(".json") or path.startswith(STRUCTURED_DIRS))


def structured_texts(files: dict[str, bytes]) -> dict[str, str]:
    """{path: text} of the kit's text files that define names, in path order."""
    return {path: text for path in sorted(files) if structured(path) and (text := text_of(files[path])) is not None}


def structured_text(files: dict[str, bytes], texts: dict[str, str] | None = None) -> str:
    """The text of the kit's files that define names, and the kit's own file names."""
    texts = structured_texts(files) if texts is None else texts
    return "\n".join([path.replace("/", " ") for path in files] + list(texts.values()))


CACHE_ENV = "BT_ORACLEKIT_CACHE"
CACHE_DAYS = 14
TOOL_CODE = ("oraclekit.py", "speclint.py")


def cache_dir() -> Path:
    """The directory of the export's cached parts, shared by every worktree on the machine: $BT_ORACLEKIT_CACHE, else ~/.cache/bt-oraclekit."""
    return Path(os.environ.get(CACHE_ENV) or Path.home() / ".cache/bt-oraclekit")


def tool_digest() -> str:
    """The SHA-256 of the code that computes the parts: this tool and speclint.py."""
    h = hashlib.sha256()
    for name in TOOL_CODE:
        data = (Path(__file__).resolve().parent / name).read_bytes()
        h.update(b"%s\0%d\0" % (name.encode(), len(data)) + data)
    return h.hexdigest()


def is_strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


SHAPES = {
    "source": lambda v: isinstance(v, dict) and set(v) == {"ids", "tokens", "literals", "functions", "types"}
    and all(is_strings(x) for x in v.values()),
    "identifiers": is_strings,
    "source-names": lambda v: isinstance(v, list) and all(
        isinstance(x, list) and len(x) == 2 and type(x[0]) is int and isinstance(x[1], str) for x in v),
    "spans": lambda v: isinstance(v, dict) and all(isinstance(k, str) and type(x) is bool for k, x in v.items()),
}
SHAPES["source-names-py"] = SHAPES["source-names"]


class Parts:
    """Each file's own part of an index (its identifiers, its tokens, its literals), computed from its content alone and kept by
    the digest of that content and of the tool code under `directory`, or in memory only when `directory` is None. A part is an
    input: every index is the union of the parts of the full current set of files, and every verdict is computed afresh."""

    def __init__(self, directory: Path | None = None, tool: str | None = None):
        self.directory = directory
        self.tool = tool if tool is not None else tool_digest()
        self.hits = 0
        self.misses = 0
        self.memo: dict[str, object] = {}

    def key(self, kind: str, data: bytes) -> str:
        """The key of what this code computes of `data`."""
        h = hashlib.sha256(b"%s\0%s\0" % (kind.encode(), self.tool.encode()))
        h.update(data)
        return h.hexdigest()

    def path(self, kind: str, key: str) -> Path | None:
        return self.directory / kind / key[:2] / (key + ".json") if self.directory is not None else None

    def load(self, kind: str, key: str):
        """The value kept under a key, None when there is none."""
        path = self.path(kind, key)
        if path is None:
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if entry.get("key") != key or "value" not in entry or not SHAPES[kind](entry["value"]):
                return None
            os.utime(path)
        except (OSError, ValueError, AttributeError):
            return None
        self.hits += 1
        return entry["value"]

    def store(self, kind: str, key: str, value) -> None:
        """Keep a value under a key; a cache that cannot be written is left as it is."""
        self.misses += 1
        path = self.path(kind, key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
            temporary.write_text(json.dumps({"key": key, "value": value}), encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            pass

    def part(self, kind: str, data: bytes, compute):
        """The part `compute` makes of `data` (JSON values only), read from the cache when it holds one for the same content and code."""
        key = self.key(kind, data)
        if key in self.memo:
            return self.memo[key]
        value = self.load(kind, key)
        if value is None:
            value = json.loads(json.dumps(compute()))
            self.store(kind, key, value)
        self.memo[key] = value
        return value

    def prune(self, days: float = CACHE_DAYS) -> int:
        """Remove the entries (and left temporary files) of this tool's kinds that no export has used for `days` days (a hit
        renews an entry); returns how many. Nothing else under the directory is touched."""
        if self.directory is None or not self.directory.is_dir():
            return 0
        cutoff = time.time() - days * 86400
        removed = 0
        for path in (p for kind in SHAPES for pattern in ("*/*.json", "*/*.tmp") for p in (self.directory / kind).glob(pattern)):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed


def file_identifiers(data: bytes, parts: Parts) -> list[str]:
    """The identifiers of one kit file's text (none for a binary file), as its part."""
    return parts.part("identifiers", data, lambda: sorted(speclint.identifiers(text_of(data) or "")))


def allowed_identifiers(files: dict[str, bytes], parts: Parts | None = None) -> set[str]:
    """The identifiers the kit defines: layout.json record and field names, the trace schema's field names, the manifest's names,
    the interface headers' names, the replay and scenario names, and the kit's file names; not the names in a kit document."""
    parts = parts if parts is not None else Parts()
    names = speclint.identifiers("\n".join(path.replace("/", " ") for path in files))
    for path in sorted(files):
        if structured(path):
            names.update(file_identifiers(files[path], parts))
    return names


FUNCTION_DEFINITION = re.compile(r"\b([A-Za-z_]\w*)\s*\((?:[^()]|\([^()]*\))*\)\s*(?:const\s*)?\{")
TYPE_DEFINITION = re.compile(r"\b(?:struct|class|union|enum)\s+(\w+)|\btypedef\b[^;]*?\b(\w+)\s*(?:\[[^\]]*\])?;")
DECLARING = (LAYOUT, MODULES)
DECLARING_DIRS = ("tests/replay/",)
GAME_OUTPUT_DIRS = ("tests/replay/", "reference/ui/")
FROZEN_DIRS: tuple[str, ...] = ()


def source_text(data: bytes) -> str:
    """A source file's text as Path.read_text(encoding="utf-8", errors="replace") gives it, newlines translated."""
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def source_part(data: bytes) -> dict[str, list[str]]:
    """One source file's own part: speclint's identifiers, code tokens and literals, and the functions and types it defines."""
    raw = source_text(data)
    ids, toks, literals = speclint.source_part(raw)
    text = speclint.code_only(raw)
    functions = {m.group(1) for m in FUNCTION_DEFINITION.finditer(text) if speclint.is_identifier_like(m.group(1))}
    types = {m.group(1) or m.group(2) for m in TYPE_DEFINITION.finditer(text)}
    return {"ids": ids, "tokens": toks, "literals": literals, "functions": sorted(functions), "types": sorted(types)}


def source_parts(root: Path, parts: Parts | None = None) -> list[dict[str, list[str]]]:
    """The part of every source file the working tree holds now (speclint.source_files), each read afresh and looked up by its content."""
    parts = parts if parts is not None else Parts()
    out = []
    for path in speclint.source_files(root):
        data = path.read_bytes()
        out.append(parts.part("source", data, lambda: source_part(data)))
    return out


def source_index(sources: list[dict[str, list[str]]], run: int = speclint.DEFAULT_RUN) -> tuple[set[str], set[int], set[str]]:
    """speclint.source_index of the source files whose parts are given."""
    return speclint.index_of(((p["ids"], p["tokens"], p["literals"]) for p in sources), run)


def source_functions(root: Path, sources: list[dict[str, list[str]]] | None = None) -> set[str]:
    """The identifier-like names of the functions the source files define, not counting the constructors of a type."""
    sources = sources if sources is not None else source_parts(root)
    names: set[str] = set()
    types: set[str] = set()
    for p in sources:
        names.update(p["functions"])
        types.update(p["types"])
    return names - types


def declared_names(files: dict[str, bytes], parts: Parts | None = None) -> set[str]:
    """The names the kit publishes: those of the interface headers, `layout.json`, the module manifest and the recordings."""
    parts = parts if parts is not None else Parts()
    names: set[str] = set()
    for path, data in files.items():
        if (path.startswith(DECLARED_DIRS) and path.endswith(".h")) or path in DECLARING or path.startswith(DECLARING_DIRS):
            names.update(file_identifiers(data, parts))
    return names


MEMBER_PART = re.compile(r"[.\[\]]+")


def member_name(member: str) -> str:
    """The name a field takes from its member path: the parts joined, each after the first capitalised (`vel.y` is `velY`)."""
    parts = [p for p in MEMBER_PART.split(member) if p]
    return "".join(parts[:1] + [p[:1].upper() + p[1:] for p in parts[1:]])


def member_fields(node) -> set[str]:
    """The names of the schema's fields that are named by their member path."""
    if isinstance(node, list):
        return set().union(*(member_fields(v) for v in node))
    if not isinstance(node, dict):
        return set()
    own = {node["name"]} if isinstance(node.get("member"), str) and node.get("name") == member_name(node["member"]) else set()
    return own.union(*(member_fields(v) for v in node.values()))


def schema_hits(data: bytes, undeclared: set[str]) -> list[str]:
    """One line per key or string of the kit's replay schema that names an `undeclared` identifier, with its path in the
    schema; a field named by its member path takes its name from the member, which is asked instead."""
    schema = json.loads(data)
    undeclared = undeclared - member_fields(schema)
    hits: list[str] = []

    def visit(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                for word in sorted(speclint.identifiers(key) & undeclared):
                    hits.append("%s: %s: the key %r names %r, which the kit does not declare" % (SCHEMA, path or "/", key, word))
                visit(value, path + "/" + key)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                visit(value, "%s/%d" % (path, i))
        elif isinstance(node, str):
            for word in sorted(speclint.identifiers(node) & undeclared):
                hits.append("%s: %s: %r names %r, which the kit does not declare" % (SCHEMA, path, node, word))

    visit(schema, "")
    return hits


def source_names(path: str, text: str) -> list[list]:
    """Every [line number, name] of a kit file that has the form of a source directory or source file."""
    pattern = SOURCE_FILE_PY if path.endswith(".py") else SOURCE_FILE
    if not pattern.search(text):
        return []
    return [[number, m.group(0)] for number, line in enumerate(text.splitlines(), 1) for m in pattern.finditer(line)]


def source_file_hits(path: str, text: str, headers: set[str], names: list[list] | None = None) -> list[str]:
    """One line per source directory or source file a kit file names; an interface header of the kit by its name is no hit.
    `names` is source_names(path, text) when the caller has it."""
    return ["%s:%d: names the source file %r" % (path, number, name)
            for number, name in (source_names(path, text) if names is None else names)
            if name.removeprefix(DECLARED_DIRS[0]) not in headers]


def function_hits(path: str, text: str, undeclared: set[str], literals: set[str], words: set[str] | None = None) -> list[str]:
    """One line per function of the source that a kit file names and the kit does not declare; a quoted source string is data.
    `words` is the text's identifiers when the caller has them."""
    hits = []
    if not (speclint.identifiers(text) if words is None else words) & undeclared:
        return hits
    for number, line in enumerate(text.splitlines(), 1):
        data = speclint.QUOTED.sub(lambda m: " " if m.group(0)[1:-1] in literals else " " + m.group(0)[1:-1] + " ", line)
        for word in sorted(speclint.identifiers(data) & undeclared):
            hits.append("%s:%d: function %r is declared by no interface header" % (path, number, word))
    return hits


class KitSpans:
    """The kit's structured text as speclint asks it whether a quoted span is kit text, each span searched for once. The answers
    are kept by the digest of the whole text, so they hold for that text alone."""

    def __init__(self, text: str, parts: Parts | None = None):
        self.text = text
        self.parts = parts if parts is not None else Parts()
        self.key = self.parts.key("spans", text.encode("utf-8"))
        kept = self.parts.load("spans", self.key)
        self.found: dict[str, bool] = dict(kept) if isinstance(kept, dict) else {}
        self.asked = False

    def __contains__(self, span: str) -> bool:
        if span not in self.found:
            self.found[span] = span in self.text
            self.asked = True
        return self.found[span]

    def save(self) -> None:
        """Keep the answers when a span was searched for."""
        if self.asked:
            self.parts.store("spans", self.key, self.found)


class OwnText:
    """The answer for a structured file's own quoted spans: its text is part of the kit's structured text, so each span is in it."""

    def __contains__(self, span: str) -> bool:
        return True


def leak_check(files: dict[str, bytes], root: Path, run: int = speclint.DEFAULT_RUN, index=None, imported=None,
               parts: Parts | None = None) -> list[str]:
    """One line per hit of speclint's address, identifier and token-run rules over every text file of the export, and of the
    source file and function rules. The imported files (`imported`, by default IMPORTED) are judged by provenance: only the address
    rule and the source file rule apply to them, and their headers are kit headers."""
    imported = IMPORTED if imported is None else imported
    parts = parts if parts is not None else Parts()
    sources = source_parts(root, parts)
    source_ids, source_runs, literals = index if index is not None else source_index(sources, run)
    allowed = allowed_identifiers(files, parts)
    texts = structured_texts(files)
    spans = KitSpans(structured_text(files, texts), parts)
    declared = declared_names(files, parts)
    undeclared = source_functions(root, sources) - declared
    headers = {Path(p).name for p in files if p.startswith(DECLARED_DIRS) and p.endswith(".h")}
    headers |= {Path(p).name for p in imported if p.endswith(".h")}
    hits: list[str] = schema_hits(files[SCHEMA], source_ids - declared) if SCHEMA in files else []
    for path in sorted(files):
        text = text_of(files[path])
        if text is None:
            continue
        kind = "source-names-py" if path.endswith(".py") else "source-names"
        hits += source_file_hits(path, text, headers, parts.part(kind, files[path], lambda: source_names(path, text)))
        if structured(path):
            if texts.get(path) != text:
                raise RuntimeError("leak_check: %s is structured but its text is not part of the kit's structured text" % path)
            within = OwnText()
        else:
            within = spans
        words = set(file_identifiers(files[path], parts))
        if path in imported:
            hits += ["%s:%d: %s" % (path, number, message) for number, message in
                     speclint.lint(text, source_ids, allowed, source_runs, run, literals, within, words) if message.startswith("address or marker")]
            continue
        if not path.startswith(DECLARED_DIRS + FROZEN_DIRS):
            hits += function_hits(path, text, undeclared, literals, words)
        for number, message in speclint.lint(text, source_ids, allowed, source_runs, run, literals, within, words):
            if message.startswith("fenced block"):
                continue
            if path.startswith(GAME_OUTPUT_DIRS) and message.startswith("a run of") and not re.search(r"[A-Za-z_]", message.split(": ", 1)[1]):
                continue
            if path.startswith(DECLARED_DIRS) and path not in GENERATED and not message.startswith("address or marker"):
                continue
            hits.append("%s:%d: %s" % (path, number, message))
    spans.save()
    return hits


IMPORTED = frozenset(RUNTIME_IMPORTS.values()) | {RUNTIME_LICENSE}


MARKER_LINE = re.compile(rb"^[ \t]*//[ \t]*(?:FUNCTION|GLOBAL):[ \t]*0x[0-9a-fA-F]+.*(?:\r?\n|$)", re.M)


def strip_markers(path: str, data: bytes) -> bytes:
    """An interface header without its whole `// FUNCTION:` and `// GLOBAL:` address-marker lines; other files as they are."""
    return MARKER_LINE.sub(b"", data) if path.startswith(DECLARED_DIRS) else data


def check_target(out: Path) -> None:
    """Refuse a target that is a file or a directory with something in it."""
    if out.exists() and not out.is_dir():
        raise Refusal("refused: %s exists and is not a directory" % out)
    if out.is_dir() and any(out.iterdir()):
        raise Refusal("refused: %s is not empty" % out)


STATE_CLASSES = "data/state_classes.csv"
HELD_OUT = "data/raster_heldout.csv"
FRAMES_DIR = "reference/frames/"
RASTER_VECTORS = "reference/core/raster.json"
EXPLICIT_SOURCES = frozenset({HELD_OUT, MODULES, CODE_TABLES_SOURCE, README_SOURCE, TERMS_SOURCE, CLASS_WORDS, REPLAY_SCHEMA, STATE_CLASSES,
                              *("data/%s.csv" % name for name in COUPLING)})


def explicit(root: Path, path: str) -> bytes:
    """A file of HEAD that the export reads outside the contents table; it must be in EXPLICIT_SOURCES, which the CI trigger covers."""
    if path not in EXPLICIT_SOURCES:
        raise ValueError("%s is read by the export but not in EXPLICIT_SOURCES" % path)
    return blob(root, path)


def held_out(text: str) -> list[str]:
    """The scenarios of data/raster_heldout.csv (a `scenario` header, then one name a line)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines[:1] != ["scenario"] or len(set(lines)) != len(lines):
        raise Refusal("refused: %s must start with the line `scenario` and name each scenario once" % HELD_OUT)
    return lines[1:]


def without_held_out(files: dict[str, bytes], names: list[str]) -> dict[str, bytes]:
    """The kit's files without the stored frames of the held-out scenarios and their vectors of reference/core/raster.json."""
    for name in names:
        if not any(p.startswith(FRAMES_DIR + name + "/") for p in files):
            raise Refusal("refused: %s names %s, which has no stored frame" % (HELD_OUT, name))
    kept = {p: d for p, d in files.items() if not any(p.startswith(FRAMES_DIR + n + "/") for n in names)}
    if RASTER_VECTORS in kept:
        body = json.loads(kept[RASTER_VECTORS])
        body["vectors"] = [v for v in body["vectors"] if v["name"] not in names]
        import coregate

        kept[RASTER_VECTORS] = coregate.dump(body).encode()
    return kept


def source_paths(root: Path, contents=None, imports=None, lister=tracked) -> list[str]:
    """Every tracked file the export reads, for the CI trigger that decides whether the export runs."""
    imports = imports if imports is not None else (RUNTIME_IMPORTS if contents is None else {})
    paths = set(select(root, contents, lister))
    paths |= EXPLICIT_SOURCES
    if imports:
        paths |= set(imports) | {PROVENANCE_README, LICENSE_SOURCE}
        paths |= {path for path, _ in lister(root, VECTORS_SOURCE)}
    return sorted(paths)


def export(root: Path, out: Path, untagged: bool, layout: dict, contents=None, lister=tracked, leaks=None, counts=None, imports=None,
           parts: Parts | None = None) -> dict:
    """Write the kit to `out` and return its manifest. Nothing is written when the export is refused or leaks (`leaks` replaces leak_check in tests). `imports` is RUNTIME_IMPORTS unless the contents are injected, then none."""
    imports = imports if imports is not None else (RUNTIME_IMPORTS if contents is None else {})
    parts = parts if parts is not None else Parts()
    paths = select(root, contents, lister)
    extra = runtime_files(root, imports, lister)
    tags = version_tags(root)
    version = check_tags(tags, untagged)
    check_traces(root, tags, untagged)
    files = {p: strip_markers(p, blob(root, p)) for p in paths}
    if any(p.startswith(FRAMES_DIR) for p in files):
        try:
            names = held_out(explicit(root, HELD_OUT).decode())
        except subprocess.CalledProcessError:
            raise Refusal("refused: %s has no tracked file" % HELD_OUT)
        files = without_held_out(files, names)
    files.update(extra)
    files[LAYOUT] = (json.dumps(layout, indent=1, sort_keys=False) + "\n").encode()
    try:
        files[MODULES] = kit_modules(explicit(root, MODULES))
    except subprocess.CalledProcessError:
        raise Refusal("refused: %s has no tracked file" % MODULES)
    check_names(files)
    index = None
    if SCHEMA in files:
        try:
            names = code_table_names(explicit(root, CODE_TABLES_SOURCE))
        except subprocess.CalledProcessError:
            raise Refusal("refused: %s has no tracked file" % CODE_TABLES_SOURCE)
        index = source_index(source_parts(root, parts), speclint.DEFAULT_RUN)
        if SERVICES_HEADER not in files:
            raise Refusal("refused: %s has no tracked file" % SERVICES_HEADER)
        files[SCHEMA] = kit_schema(files[SCHEMA], names, index[0] - declared_names(files, parts),
                                   text_of(files[SERVICES_HEADER]) or "")
    if SIM_EVENTS_PAGE in files and listed(SIM_EVENTS_PAGE, contents):
        page = files[SIM_EVENTS_PAGE].decode()
        try:
            rows = term_rows(explicit(root, TERMS_SOURCE))
        except subprocess.CalledProcessError:
            raise Refusal("refused: %s has no tracked file" % TERMS_SOURCE)
        files[SIM_EVENTS_TABLE] = kinds_table(files[SIM_EVENTS_HEADER].decode(), page)
        files[SIM_EVENTS_PAGE] = kit_page(page, rows)
    names = Names(allowed_identifiers(files, parts), interface_slots(root), state_classes(explicit(root, STATE_CLASSES)))
    files.update(coupling_files(lambda path: explicit(root, path), names))
    if counts is not None:
        counts.update(names.counts)
    files[README] = explicit(root, README_SOURCE)
    hits = leaks(files, root) if leaks else leak_check(files, root, index=index, parts=parts, imported=frozenset(extra) - {p for p in extra if p.startswith(VECTORS_DIR + "/")})
    if hits:
        raise Refusal("refused: the kit leaks the decompilation:\n" + "\n".join(hits))
    manifest = manifest_of(files, git(root, "rev-parse", "HEAD").strip(), tags, version, tag_commits(root, tags))
    check_target(out)
    for path, data in files.items():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (out / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export", help="write the data kit")
    ex.add_argument("dir", type=Path)
    ex.add_argument("--untagged", action="store_true", help="write the kit without the version tags (version: null)")
    ex.add_argument("--build-dir", type=Path, default=ROOT / "build" / "modern")
    ex.add_argument("--no-cache", action="store_true", help="compute every part afresh and keep none (the cache is %s)" % cache_dir())
    args = parser.parse_args()
    try:
        check_target(args.dir)
        select(ROOT)
        check_tags(version_tags(ROOT), args.untagged)
        counts: dict[str, int] = {}
        parts = Parts(None if args.no_cache else cache_dir())
        manifest = export(ROOT, args.dir, args.untagged, generate_layout(ROOT, args.build_dir), counts=counts, parts=parts)
    except Refusal as e:
        sys.exit("oraclekit: " + str(e))
    problems = verify(args.dir)
    if problems:
        sys.exit("oraclekit: the export does not match its manifest:\n" + "\n".join(problems))
    print(renames(counts))
    if parts.directory is not None:
        print("oraclekit: %d parts from the cache, %d computed, %d unused for %d days removed, in %s" % (
            parts.hits, parts.misses, parts.prune(), CACHE_DAYS, parts.directory))
    print("oraclekit: wrote %d files and %s to %s (version %s)" % (
        len(manifest["files"]), MANIFEST, args.dir, manifest["version"]))


if __name__ == "__main__":
    main()
