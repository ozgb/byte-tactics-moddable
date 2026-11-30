"""Keep one wineserver up while a gate makes many `wine` calls (#1363).

    with wineserver.persistent(loader):
        ...

When the loader runs under wine and no server is up on the prefix, `wineserver -p` starts one that stays up between
calls, so no call can reach a server that is shutting down. On the way out the server it started is killed
(`wineserver -k`, then `-w`); a server that was already up (`-p` exits 2) is left to its owner, and nothing is done
for a loader that is not wine.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path


def is_wine(argv: list[str]) -> bool:
    return bool(argv) and Path(argv[0]).name == "wine"


def command() -> list[str]:
    return [os.environ.get("WINESERVER", "wineserver")]


def run(server: list[str], flag: str) -> int | None:
    try:
        return subprocess.run(server + [flag], stdin=subprocess.DEVNULL).returncode
    except OSError:
        return None


@contextlib.contextmanager
def persistent(argv: list[str], server: list[str] | None = None):
    if not is_wine(argv):
        yield False
        return
    server = server or command()
    Path(os.environ.get("WINEPREFIX", Path.home() / ".wine")).mkdir(parents=True, exist_ok=True)
    started = run(server, "-p") == 0
    try:
        yield started
    finally:
        if started:
            run(server, "-k")
            run(server, "-w")
