"""Refuse a comment for ozgb/btm that names this repository's source (#1717).

    uv run tools/verdictlint.py --kit DIR < body.md        # a comment body on stdin; DIR: an oraclekit.py export
    uv run tools/verdictlint.py --kit DIR body.md          # the same from a file
    uv run tools/test_verdictlint.py                       # tests

A phase 2 verdict posted on btm is public and its edit history stays, so it carries the verdict line and findings in the
spec's own words, and nothing that names the source. Runs where src/, include/ and lib/ are, as speclint does. A body is
refused for:

  * an address of the exe (0x4xxxxx or 0x5xxxxx), a FUN_ or DAT_ name, or a FUNCTION: or GLOBAL: marker;
  * a decompiler name: `param_N`, `local_X`, `iVarN` and the like, `unaff_` and `extraout_` names;
  * a path under src/, include/, lib/ or link/ that the kit has no file at, or a source file name with a line number
    (`file.cpp:929`);
  * an identifier (a name with an underscore, an inner capital or a digit) found in the source but nowhere in the kit.

A name of the kit is the spec's own word and passes. A function, global or local whose name is a plain word is not
recognisable as one: the writer reads the body before posting. Prints one line per problem and exits 1 when there is any.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import speclint

ROOT = Path(__file__).resolve().parent.parent

DECOMPILER = re.compile(r"\b(?:param_\d+|local_[0-9a-fA-F]+|[a-z]{1,3}Var\d+|unaff_\w+|extraout_\w+)\b")
SOURCE_PATH = re.compile(r"(?<![\w./-])((?:src|include|lib|link)/[\w.+/-]*[\w+])")
SOURCE_LINE = re.compile(r"\b[\w+-]+\.(?:c|cpp|h|hpp|inc):\d+\b")


def source_identifiers(root: Path) -> set[str]:
    """The identifiers of the source files' code, comments and literals taken out."""
    ids: set[str] = set()
    for path in speclint.source_files(root):
        ids |= speclint.identifiers(speclint.code_only(path.read_text(encoding="utf-8", errors="replace")))
    return ids


def lint(body: str, source_ids: set[str], kit_ids: set[str], kit: Path | None = None) -> list[tuple[int, str]]:
    """The problems of a comment body, as (line number, message)."""
    problems: list[tuple[int, str]] = []
    named = (speclint.identifiers(body) & source_ids) - kit_ids
    for number, line in enumerate(body.splitlines(), 1):
        for m in speclint.ADDRESS.finditer(line):
            problems.append((number, f"address or marker {m.group(0)!r}"))
        for m in DECOMPILER.finditer(line):
            problems.append((number, f"decompiler name {m.group(0)!r}"))
        for m in SOURCE_PATH.finditer(line):
            if kit is None or not (kit / m.group(1)).exists():
                problems.append((number, f"source path {m.group(1)!r}"))
        for m in SOURCE_LINE.finditer(line):
            problems.append((number, f"source file and line {m.group(0)!r}"))
        if named:
            for word in sorted(speclint.identifiers(line) & named):
                problems.append((number, f"identifier {word!r} is in the source but not in the kit"))
    return sorted(set(problems))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("body", type=Path, nargs="?", help="the comment body (default: stdin)")
    ap.add_argument("--kit", type=Path, help="an exported data kit: its names are the spec's own words")
    ap.add_argument("--root", type=Path, default=ROOT, help="the repository whose src/, include/ and lib/ are read")
    args = ap.parse_args(argv)
    if args.kit is not None and not (args.kit / "MANIFEST.json").is_file():
        print(f"verdictlint: {args.kit} has no MANIFEST.json: pass an oraclekit.py export", file=sys.stderr)
        return 2
    text = args.body.read_text(encoding="utf-8") if args.body else sys.stdin.read()
    kit_ids = speclint.identifiers(speclint.kit_text(args.kit)) if args.kit else set()
    problems = lint(text, source_identifiers(args.root), kit_ids, args.kit)
    name = args.body or "stdin"
    for number, message in problems:
        print(f"{name}:{number}: {message}")
    if problems:
        print(f"verdictlint: {len(problems)} problems: restate each finding in the spec's own words", file=sys.stderr)
        return 1
    print("verdictlint: the body names nothing of the source")
    return 0


if __name__ == "__main__":
    sys.exit(main())
