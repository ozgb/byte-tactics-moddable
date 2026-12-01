"""Build every clean-room module of a checkout of ozgb/btm, for the game to load (docs/module-abi.md, 5.1).

    uv run tools/btm_modules.py build BTM_DIR OUT_DIR

Runs each module's own build.sh (the checkout is never edited) with this repository's tools standing in for the sandbox's
`/data/tools`, and copies its `module.wasm` (players: `players.wasm`) to OUT_DIR/NAME.wasm, with OUT_DIR/btm.txt naming the
commit. Needs cargo with the wasm32-unknown-unknown target, wasm-ld 22.1.8 and the pinned wasm-tools (build/tools/bin, or
$WASM_TOOLS). A module whose ld-wrap.sh does not pass `--no-stack-first` (pathfinding's) is linked with wind_meteors's wrapper
instead: the sandbox's older wasm-ld puts the stack after the data by itself, and the one the manifest pins puts it first.

Then `cmake -DBT_CLEANROOM_MODULES=OUT_DIR build/modern` and `cmake --build build/modern --target wasm_runtime` put the modules
beside the exe, where the loader finds a blocked entry's module.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import wasm_modules

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
PINNED_WASM_TOOLS = ROOT / "build" / "tools" / "bin"
SHARED_WRAPPER = "wind_meteors/ld-wrap.sh"
OUTPUT = {"players": "players.wasm"}


def module_names() -> list[str]:
    """The manifest's modules, less the presentation, which btm has no module of."""
    return [e["name"] for e in wasm_modules.game_manifest()["modules"] if e["name"] != "presentation"]


def build_script(btm: Path, name: str) -> str:
    """The module's build.sh with its directory fixed and the kit's tools taken from this repository."""
    text = (btm / name / "build.sh").read_text()
    text = text.replace('cd "$(dirname "$0")"', f"cd {btm / name}").replace("/data/tools", str(TOOLS))
    wrapper = btm / name / "ld-wrap.sh"
    if "no-stack-first" not in wrapper.read_text():
        text = text.replace('"$PWD/ld-wrap.sh"', str(btm / SHARED_WRAPPER)).replace("$PWD/ld-wrap.sh", str(btm / SHARED_WRAPPER))
    return text


def build(btm: Path, out: Path) -> int:
    env = dict(os.environ)
    tools = os.environ.get("WASM_TOOLS")
    path = [str(Path(tools).parent)] if tools else [str(PINNED_WASM_TOOLS)]
    env["PATH"] = os.pathsep.join(path + [env["PATH"]])
    env.setdefault("WASM_TOOLS", str(Path(path[0]) / "wasm-tools"))
    head = subprocess.run(["git", "-C", str(btm), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(btm), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        print(f"btm_modules: {btm} has uncommitted changes", file=sys.stderr)
        return 1
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    failed = []
    for name in module_names():
        result = subprocess.run(["sh", "-c", build_script(btm, name)], env=env, capture_output=True, text=True)
        built = btm / name / OUTPUT.get(name, "module.wasm")
        if result.returncode != 0 or not built.is_file():
            failed.append(name)
            print(f"{name}: build failed\n{(result.stderr + result.stdout)[-2000:]}", file=sys.stderr)
            continue
        shutil.copyfile(built, out / f"{name}.wasm")
        print(f"{name}: {built.stat().st_size} bytes")
    (out / "btm.txt").write_text(f"{head}\n")
    print(f"btm {head}")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["build"])
    ap.add_argument("btm", type=Path, help="a checkout of ozgb/btm")
    ap.add_argument("out", type=Path, help="the directory to write NAME.wasm into (made empty first)")
    args = ap.parse_args()
    return build(args.btm.resolve(), args.out.resolve())


if __name__ == "__main__":
    sys.exit(main())
