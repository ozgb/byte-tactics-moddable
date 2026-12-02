"""The stamp that marks an exe linked with BT_NO_ORIG, and the refusal to play one.

With BT_NO_ORIG, tools/aliases.py reads no orig/TotalA.exe and places every
`ENTRY:` alias at offset 0 of its function, so the exe links and runs but calls
the wrong code (issue #1479). The link step writes `TotalA.exe.noorig` beside
the exe; every tool that plays an exe calls refuse() first.
"""

import sys
from pathlib import Path

STAMP = ".noorig"


def stamp_path(exe: Path | str) -> Path:
    """The marker file beside exe."""
    exe = Path(exe)
    return exe.with_name(exe.name + STAMP)


def problem(exe: Path | str) -> str | None:
    """The refusal message when exe was linked with BT_NO_ORIG, else None."""
    stamp = stamp_path(exe)
    if not stamp.is_file():
        return None
    return (f"{exe} was linked with BT_NO_ORIG set ({stamp.name} is beside it): its ENTRY: aliases sit at "
            f"offset 0 of their functions, so it runs the wrong code. Rebuild without BT_NO_ORIG "
            f"(unset it, delete aliases.obj in the build directory, and build again)")


def refuse(exe: Path | str) -> None:
    """Exit with the refusal message when exe was linked with BT_NO_ORIG."""
    message = problem(exe)
    if message is not None:
        sys.exit(f"refusing to play: {message}")


def write_stamp(out_dir: Path, placeholder: bool) -> None:
    """Write the stamp beside the exe linked in out_dir when placeholder, else remove a stale one."""
    stamp = out_dir / ("TotalA.exe" + STAMP)
    if placeholder:
        stamp.write_text("BT_NO_ORIG: ENTRY aliases at offset 0; do not play this exe\n")
    else:
        stamp.unlink(missing_ok=True)
