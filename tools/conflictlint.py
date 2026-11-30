"""Fail when a tracked text file holds a merge conflict marker.

    uv run tools/conflictlint.py     # scan every tracked text file
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALLOWED: frozenset[str] = frozenset()


def markers(text: str) -> list[tuple[int, str]]:
    """The (line number, line) pairs of text that open, split or close a conflict."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith(("<<<<<<< ", ">>>>>>> ")) or line == "=======":
            found.append((n, line))
    return found


def refuse_markers(path: Path) -> None:
    """Exit with the file and line of the first conflict marker in path, if it holds one."""
    found = markers(path.read_text(errors="replace"))
    if found:
        sys.exit("%s:%d: conflict marker %r; resolve the merge" % (path, found[0][0], found[0][1]))


def tracked(root: Path = ROOT) -> list[str]:
    """The tracked files of the repository at root."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def scan(root: Path = ROOT, files: list[str] | None = None) -> list[str]:
    """One "file:line: marker" report per marker in the tracked text files of root."""
    reports = []
    for name in tracked(root) if files is None else files:
        path = root / name
        if name in ALLOWED or not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        for n, line in markers(data.decode(errors="replace")):
            reports.append("%s:%d: conflict marker %r" % (name, n, line))
    return reports


def main() -> None:
    reports = scan()
    for r in reports:
        print(r)
    if reports:
        sys.exit("conflictlint: %d conflict marker lines in the tree" % len(reports))
    print("conflictlint: no conflict markers in the tracked text files")


if __name__ == "__main__":
    main()
