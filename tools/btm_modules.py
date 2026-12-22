"""Build every clean-room module of a checkout of ozgb/btm, in the clean-room VM, for the game to load (docs/module-abi.md, 5.1).

    uv run tools/btm_modules.py build BTM_DIR OUT_DIR --kit KIT --image IMAGE [--game-dir DIR]

BTM_DIR is a clean clone of ozgb/btm (the VM mounts it read-write as /work), KIT a data kit export (`uv run tools/oraclekit.py
export KIT --untagged --build-dir build/datack`, read-only as /data) and IMAGE the VM image (`tools/cleanroom/build-image.sh`). The
build is `tools/cleanroom/launch.py` running each module's own `build.sh`, unchanged, as the sandbox's implementer does: the crates'
build scripts and linker wrappers run in the VM, never on this host. Only the `module.wasm` of each module (players: `players.wasm`)
and the commit, `btm.txt`, are copied to OUT_DIR as NAME.wasm. A module that does not build is a finding for btm's build files, and is
named, not worked around.

Then `cmake -DBT_CLEANROOM_MODULES=OUT_DIR build/modern` and `cmake --build build/modern --target wasm_runtime` put the modules
beside the exe, where the loader finds a blocked entry's module.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import wasm_modules

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = {"players": "players.wasm"}
MARKER = "btm.txt"
DONE = "btm_modules: built"
SCRIPT = 'cd /work && for m in {names}; do if sh "$m/build.sh" > /tmp/$m.log 2>&1; then echo "{done} $m"; else echo "btm_modules: FAILED $m"; tail -15 /tmp/$m.log; fi; done'


def module_names() -> list[str]:
    """The manifest's modules, less the presentation and the engine module, which the game never loads."""
    return [e["name"] for e in wasm_modules.game_manifest()["modules"] if e["name"] not in wasm_modules.NEVER_LOADED]


def git(btm: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(btm), *args], capture_output=True, text=True, check=True).stdout


def prepare_out(out: Path, names: list[str]) -> None:
    """Make OUT_DIR ready: new, or the directory of an earlier build (it has btm.txt), emptied of the files this tool writes and of nothing else."""
    if out.exists():
        if not out.is_dir() or not (out / MARKER).is_file():
            raise SystemExit(f"btm_modules: {out} exists and holds no {MARKER}, so it is not the output of an earlier build: not touching it")
        for name in [MARKER, *(f"{n}.wasm" for n in names)]:
            (out / name).unlink(missing_ok=True)
    else:
        out.mkdir(parents=True)


def build(btm: Path, out: Path, kit: Path, image: Path, game_dir: str | None) -> int:
    names = module_names()
    if git(btm, "status", "--porcelain", "--untracked-files=all").strip():
        print(f"btm_modules: {btm} has uncommitted or untracked files", file=sys.stderr)
        return 1
    head = git(btm, "rev-parse", "HEAD").strip()
    prepare_out(out, names)
    command = [sys.executable, str(ROOT / "tools/cleanroom/launch.py"), "--tree", str(btm), "--datakit", str(kit), "--image", str(image),
               *(["--game-dir", game_dir] if game_dir else []), "--", "sh", "-c", SCRIPT.format(names=" ".join(names), done=DONE)]
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    failed = []
    for name in names:
        built = btm / name / OUTPUT.get(name, "module.wasm")
        if f"{DONE} {name}" not in result.stdout or not built.is_file():
            failed.append(name)
            continue
        shutil.copyfile(built, out / f"{name}.wasm")
        print(f"{name}: {built.stat().st_size} bytes")
    (out / MARKER).write_text(f"{head}\n")
    print(f"btm {head}")
    if result.returncode != 0 and not failed:
        print(f"btm_modules: launch.py exited {result.returncode}\n{result.stderr[-1500:]}", file=sys.stderr)
        return 1
    if failed:
        print(f"btm_modules: did not build in the VM: {', '.join(failed)}\n{result.stderr[-1500:]}", file=sys.stderr)
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["build"])
    ap.add_argument("btm", type=Path, help="a clean clone of ozgb/btm")
    ap.add_argument("out", type=Path, help="the directory to write NAME.wasm and btm.txt into (new, or an earlier output of this tool)")
    ap.add_argument("--kit", type=Path, required=True, help="a data kit export, the VM's /data")
    ap.add_argument("--image", type=Path, required=True, help="the clean-room VM image (.smolmachine)")
    ap.add_argument("--game-dir", help="the game directory launch.py's gate plays on")
    args = ap.parse_args()
    return build(args.btm.resolve(), args.out.resolve(), args.kit.resolve(), args.image.resolve(), args.game_dir)


if __name__ == "__main__":
    sys.exit(main())
