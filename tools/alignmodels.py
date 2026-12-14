"""Check that no unit model of the install reaches a corner case of Align (#1781).

    uv run tools/alignmodels.py [--game-dir DIR]

Align(u) reads the first face of the root node of the unit's model: the face that `firstFace` selects, and its
first four indices. A `firstFace` below 0 ends Align at once, as the spec says. The cases left are a `firstFace` at or
above the node's `faceCount` (a node with no faces, `faceCount` 0 and `firstFace` 0) and a first face with fewer than 4
indices (a triangle), which Align reads past. The tool reads the .hpi, .ufo, .ccx and .gp3 archives of DIR (default
~/.ta) and loose files below it, takes each unit file's `Objectname`, and for every copy of the model that any archive
holds (not only the one the game mounts first) classifies the root node. It exits 1 when a unit's model is in a corner
case, and 0 when none is. Nothing is written.
"""

import argparse
import re
import struct
import sys
import zlib
from pathlib import Path

import tdfnumbers

ARCHIVES = (".hpi", ".ufo", ".ccx", ".gp3")
OBJECT = re.compile(rb"\bobjectname\s*=\s*([^;]*);", re.IGNORECASE)
NODE_SIZE = 52
FACE_SIZE = 32


def sources(game_dir: Path):
    """Yield (origin, name, bytes) for every file of the units/ and objects3d/ directories, loose or archived."""
    for path in sorted(game_dir.rglob("*")):
        suffix = path.suffix.lower()
        if suffix in ARCHIVES and path.is_file():
            try:
                hpi = tdfnumbers.Hpi(path)
                for name, offset, size, method in hpi.files():
                    low = name.lower().replace("\\", "/")
                    if (low.startswith("units/") and low.endswith(".fbi")) or (low.startswith("objects3d/") and low.endswith(".3do")):
                        yield path.name, low, hpi.read(offset, size, method)
            except (ValueError, struct.error, zlib.error, IndexError) as err:
                print(f"alignmodels: skipped {path.name}: {err}", file=sys.stderr)
        elif path.is_file() and suffix in (".fbi", ".3do"):
            low = path.relative_to(game_dir).as_posix().lower()
            if low.startswith(("units/", "objects3d/")):
                yield "loose", low, path.read_bytes()


def classify(model: bytes) -> str:
    """`ok`, `stops` (firstFace below 0: Align returns) or the corner case of the root node's first face."""
    if len(model) < NODE_SIZE:
        return "short file"
    face_count, first_face, _x, _y, _z, _name, _unused, _verts, faces = struct.unpack_from("<iiiiiIIII", model, 8)
    if first_face < 0:
        return "stops"
    if first_face >= face_count:
        return f"firstFace {first_face} not below faceCount {face_count}"
    at = faces + FACE_SIZE * first_face
    if at + FACE_SIZE > len(model):
        return "first face outside the file"
    indices = struct.unpack_from("<i", model, at + 4)[0]
    if indices < 4:
        return f"first face has {indices} indices"
    return "ok"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--game-dir", type=Path, default=Path.home() / ".ta")
    args = parser.parse_args()
    objects: dict[str, set[str]] = {}
    models: dict[str, list[tuple[str, bytes]]] = {}
    for origin, name, data in sources(args.game_dir):
        if name.endswith(".fbi"):
            found = OBJECT.search(data)
            if found:
                objects.setdefault(name, set()).add(found.group(1).strip().decode("latin-1").lower())
        else:
            models.setdefault(name, []).append((origin, data))
    counts: dict[str, int] = {}
    corners: list[str] = []
    for unit in sorted(objects):
        for model in sorted(objects[unit]):
            copies = models.get(f"objects3d/{model}.3do")
            if not copies:
                counts["no model"] = counts.get("no model", 0) + 1
            for origin, data in copies or []:
                kind = classify(data)
                key = "corner case" if kind not in ("ok", "stops") else kind
                counts[key] = counts.get(key, 0) + 1
                if key == "corner case":
                    corners.append(f"{unit} ({model}.3do in {origin}): {kind}")
    print(f"alignmodels: {len(objects)} unit files, {len(models)} models: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for line in corners:
        print(f"alignmodels: {line}")
    return 1 if corners else 0


if __name__ == "__main__":
    sys.exit(main())
