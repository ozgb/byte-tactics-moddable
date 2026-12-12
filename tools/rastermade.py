"""Build the game directory and the display lists of the core gate's raster-made group (#1318), standard library only.

    python3 tools/rastermade.py build DIR     # the fixture game directory in DIR, and the lists in DIR/lists/
    python3 tools/rastermade.py check DIR     # exit 1 when a built file differs from reference/rastermade/fixture.json
    python3 tools/rastermade.py digests       # print the digests that reference/rastermade/fixture.json holds

The raster group draws the lists that scenarios stored, with the retail game data. The cases those lists do not reach
need a list made here and a game directory made here: a palette and its tables, 3DO models, texture archives (GAF) and
a model whose name holds a byte of 0x80 or more. Every byte is made from the text of this file, with no retail byte: the
palette and the tables are built by the rules of the display spec, the models and pictures by tools/filesfixtures.py.
The output depends only on these two files, so a rebuild anywhere gives the same bytes.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filesfixtures as ff

ROOT = Path(__file__).resolve().parent.parent
DIGESTS = ROOT / "reference" / "rastermade" / "fixture.json"
OFFSET_BASIS = 0xCBF29CE484222325
PRIME = 0x100000001B3
MASK64 = (1 << 64) - 1
TICK = 20
STEPS = 20
UNIT = 65536
HIGH_NAME = b"caf\xe9"


def palette() -> list[tuple[int, int, int]]:
    """The 256 colours: entry 0 black, entry 255 white, the others spread over the cube so that every brightness has a neighbour."""
    entries = [(0, 0, 0)]
    for i in range(1, 255):
        entries.append(((i * 5 + 40 * (i // 51)) & 255, (i * 11 + 17 * (i // 37)) & 255, (i * 23 + 9 * (i // 29)) & 255))
    entries.append((255, 255, 255))
    return entries


def palette_bytes(entries: list[tuple[int, int, int]]) -> bytes:
    return b"".join(bytes(e) + b"\0" for e in entries)


def hash_bytes(data: bytes) -> int:
    """HB(data) of docs/trace-format.md, section 3, applied once to the bytes."""
    h = OFFSET_BASIS
    i = 0
    while len(data) - i >= 8:
        h = ((h ^ int.from_bytes(data[i:i + 8], "little")) * PRIME) & MASK64
        i += 8
    while i < len(data):
        h = ((h ^ data[i]) * PRIME) & MASK64
        i += 1
    return h


class Nearest:
    """Nearest(r, g, b) of the display spec, "Constructing the tables": the brightness order and the search in it."""

    def __init__(self, entries: list[tuple[int, int, int]]) -> None:
        self.entries = entries
        index = list(range(256))
        sums = [sum(e) for e in entries]
        for left in range(256):
            for right in range(left + 1, 256):
                if sums[left] > sums[right]:
                    index[left], index[right] = index[right], index[left]
                    sums[left], sums[right] = sums[right], sums[left]
        self.index, self.sums = index, sums
        self.fallbacks = 0

    def __call__(self, r: int, g: int, b: int) -> int:
        s = r + g + b
        lo = bisect.bisect_left(self.sums, s - 40)
        hi = bisect.bisect_right(self.sums, s + 40)
        if lo == hi:
            self.fallbacks += 1
            return self.index[hi]
        best, answer = None, 0
        for p in range(lo, hi):
            R, G, B = self.entries[self.index[p]]
            d = (R - r) ** 2 + (G - g) ** 2 + (B - b) ** 2
            if best is None or d < best:
                best, answer = d, self.index[p]
        return answer


def tables(entries: list[tuple[int, int, int]]) -> tuple[bytes, bytes, bytes, int]:
    """(blend, shade, light, the number of searches that found no colour in range) by the rules of the display spec."""
    nearest = Nearest(entries)
    blend = bytearray(65536)
    for a in range(256):
        blend[a * 257] = a
        for b in range(a + 1, 256):
            c = nearest(*((entries[a][k] + entries[b][k]) // 2 for k in range(3)))
            blend[a * 256 + b] = blend[b * 256 + a] = c
    light = bytearray()
    for r in range(32):
        factor = 1.0 + r * 0.03333333333333333
        for i in range(256):
            light.append(nearest(*(min(255, int(c * factor)) for c in entries[i])))
    shade = bytearray()
    factor = 0.0
    for r in range(32):
        for i in range(256):
            shade.append(nearest(*(min(255, int(c * factor)) for c in entries[i])))
        factor += 0.06875
    return bytes(blend), bytes(shade), bytes(light), nearest.fallbacks


def texture(width: int, height: int, seed: int) -> list[list[int]]:
    """A picture of palette indices that no two seeds share, with no pixel of the transparent index 0."""
    return [[1 + (x * 3 + y * 5 + seed * 29 + (x * y >> 3)) % 254 for x in range(width)] for y in range(height)]


def gaf_files() -> dict[str, bytes]:
    """The texture archives: stills, an animation of three frames, a texture 128 wide, and one entry in two files."""
    def one(width: int, seed: int) -> ff.Frame:
        return ff.Frame(width, 64, 0, 0, 0, rows=texture(width, 64, seed))
    solid = lambda value: ff.Frame(64, 64, 0, 0, 0, rows=[[value] * 64 for _ in range(64)])
    return {
        "textures/madetex.gaf": ff.gaf([
            ("madestill", 0, [(one(64, 1), 1)]),
            ("madeanim", 1, [(one(64, 2), 3), (one(64, 3), 2), (one(64, 4), 4)]),
            ("madewide", 0, [(one(128, 5), 1)]),
        ]),
        "textures/armx.gaf": ff.gaf([("madedup", 0, [(solid(70), 1)])]),
        "textures/arm_x.gaf": ff.gaf([("madedup", 0, [(solid(200), 1)])]),
    }


def stored_order_archive() -> bytes:
    """An archive whose `textures` directory stores `zord.gaf` before `aord.gaf`, both holding the entry `madeord` (a
    different picture in each), so that the order of its listing, the order it stores, and the order of the names differ."""
    solid = lambda value: ff.Frame(64, 64, 0, 0, 0, rows=[[value] * 64 for _ in range(64)])
    stored = [("zord.gaf", 90), ("aord.gaf", 160)]
    return ff.archive([ff.Dir("textures", [ff.File(name, ff.gaf([("madeord", 0, [(solid(value), 1)])]))
                                           for name, value in stored])], key=0x07)


def box(name: str, w: int, d: int, h: int, colours: tuple[int, int, int, int], children=(), offset=(0, 0, 0),
        textured: tuple[str | None, str | None] = (None, None)) -> ff.Piece:
    """A box of half-width w, half-depth d and height h (pixels): four side faces, the top and a triangle on it.

    Vertex y is the height, z the depth. `textured` names the textures of the front face and of the top face."""
    s = UNIT
    verts = [(-w * s, 0, -d * s), (w * s, 0, -d * s), (w * s, 0, d * s), (-w * s, 0, d * s),
             (-w * s, h * s, -d * s), (w * s, h * s, -d * s), (w * s, h * s, d * s), (-w * s, h * s, d * s),
             (0, (h + 6) * s, 0)]
    faces = [(colours[0], [0, 1, 5, 4], textured[0]), (colours[1], [1, 2, 6, 5], None),
             (colours[2], [4, 5, 6, 7], textured[1]), (colours[3], [7, 6, 8], None), (colours[1], [3, 0, 4, 7], None)]
    return ff.Piece(name, tuple(c * s for c in offset), verts, faces, children=children)


def model(pieces: list[ff.Piece]) -> bytes:
    """filesfixtures.model with the last word of each primitive set to 1 for a flat face (the game reads it as the flag
    that says no texture is drawn), and 0 for a textured one."""
    b = ff.Blob()

    def chain(rest: list[ff.Piece]) -> int:
        if not rest:
            return 0
        p = rest[0]
        at = b.take(52)
        name = 0 if p.name is None else b.string(p.name)
        verts = b.put(b"".join(struct.pack("<iii", *v) for v in p.vertices))
        prims = b.take(32 * len(p.primitives))
        for i, (colour, indices, tex_name) in enumerate(p.primitives):
            idx = b.put(struct.pack("<%dH" % len(indices), *indices))
            tex = 0 if tex_name is None else b.string(tex_name)
            struct.pack_into("<8i", b.data, prims + 32 * i, colour, len(indices), 0, idx, tex, 0, 0,
                             1 if tex_name is None else 0)
        child = chain(p.children)
        sibling = chain(rest[1:])
        struct.pack_into("<13i", b.data, at, 1, len(p.vertices), len(p.primitives), p.selection, *p.offset, name, 0,
                         verts, prims, sibling, child)
        return at

    chain(pieces)
    return bytes(b.data)


def models() -> dict[bytes, bytes]:
    """The 3DO files of the group by file name (without directory or extension)."""
    flat = model([box("base", 24, 16, 20, (52, 130, 94, 180), children=[
        box("turret", 8, 6, 8, (210, 33, 77, 150), offset=(2, 20, 0))])])
    still = model([box("base", 22, 14, 18, (60, 120, 90, 170), textured=("madestill", "madestill"))])
    anim = model([box("base", 18, 12, 14, (60, 120, 90, 170), children=[
        box("flag", 10, 8, 10, (33, 66, 99, 132), offset=(0, 14, 0), textured=("madeanim", "madeanim"))])])
    wide = model([box("base", 26, 14, 16, (60, 120, 90, 170), textured=("madewide", "madewide"))])
    dup = model([box("base", 20, 14, 16, (60, 120, 90, 170), textured=("madedup", "madedup"))])
    order = model([box("base", 20, 14, 16, (60, 120, 90, 170), textured=("madeord", "madeord"))])
    return {b"madeflat": flat, b"madestill": still, b"madeanim": anim, b"madewide": wide, b"madedup": dup,
            b"madeorder": order}


def build_files() -> dict[bytes, bytes]:
    """Every file of the fixture directory by its path. The model whose name holds a byte of 0x80 is inside an archive, which stores names as bytes: a disk file of that name has no one spelling on every host."""
    entries = palette()
    blend, shade, light, fallbacks = tables(entries)
    if fallbacks:
        raise AssertionError("the palette leaves %d searches with no colour in range" % fallbacks)
    files: dict[bytes, bytes] = {b"palettes/PALETTE.PAL": palette_bytes(entries), b"palettes/PALETTE.ALP": blend,
                                 b"palettes/PALETTE.SHD": shade, b"palettes/PALETTE.LHT": light}
    for name, data in models().items():
        files[b"objects3d/" + name + b".3do"] = data
    files[b"made.ufo"] = ff.archive([ff.Dir("objects3d", [ff.File(HIGH_NAME.decode("latin-1") + ".3do", models()[b"madeflat"])])],
                                    key=0x07)
    files[b"made2.ufo"] = stored_order_archive()
    for path, data in sorted(gaf_files().items(), reverse=True):
        files[path.encode()] = data
    return files


def build(out: Path) -> dict[str, str]:
    """Write the fixture directory into `out` (files made in reverse name order, so that directory order is not name order)."""
    digests = {}
    for path, data in build_files().items():
        full = out / path.decode()
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        digests[path.decode("latin-1")] = hashlib.sha256(data).hexdigest()
    return digests


def escaped(name: bytes) -> str:
    return "".join("%%%02X" % b if b < 0x21 or b > 0x7E or chr(b) in "%,#" else chr(b) for b in name)


def pieces(*fields: tuple[str, int], moves: dict[str, tuple[int, int, int]] | None = None) -> list[str]:
    return ["%s,%d,0,0,0,%d,%d,%d" % (*f, *[v * UNIT for v in (moves or {}).get(f[0], (0, 0, 0))]) for f in fields]


LIGHT = "bf4ccccd,3f800000,3e800000"


def light_text(x: float, y: float, z: float) -> str:
    """The `light` field for a direction: three IEEE 754 singles as 8 hexadecimal digits each."""
    return ",".join("%08x" % struct.unpack("<I", struct.pack("<f", v))[0] for v in (x, y, z))


def model_line(model: bytes, kind: str, x: int, y: int, key: str, draw: str, cache: str, flags: list[tuple[str, int]],
               turn: tuple[int, int, int] = (0, 0, 0), cloak: int = 0, build: str = "00000000", light: str = LIGHT,
               height: int = 0, moves: dict[str, tuple[int, int, int]] | None = None) -> str:
    """A `model` item whose scroll is zero: the world position is (x - 128, height, y - 32) pixels, so the live pieces of a
    model with no depth plane land where the item's own x y put the kept picture. `moves` gives a piece's move in pixels."""
    fields = [kind, "screen", "128", "32", "640", "448", "made", escaped(model), str(x), str(y),
              str((x - 128) * UNIT), str(height * UNIT), str((y - 32) * UNIT), *map(str, turn), "1", build, str(cloak), light,
              key, cache, draw, *pieces(*flags, moves=moves)]
    return " ".join(fields)


def frame_text(items: list[str], pictures: list[str] = ()) -> str:
    """One frame at tick 20 whose clock is 20 steps: clear the screen, the items, no cursor."""
    head = ["bt-display 1.2", "frame 1 %d %d %016x" % (TICK, STEPS, hash_bytes(palette_bytes(palette())))]
    return "\n".join([*head, *pictures, "clear screen 0 0 640 480 3", *items, "cursor - - -"]) + "\n"


FLAT = [("base", 3), ("turret", 3)]
FLAT_LIVE = [("base", 1), ("turret", 1)]
FLAT_MIXED = [("base", 3), ("turret", 1)]


def lists() -> dict[str, str]:
    """The made display lists by name: one frame each, at tick 20."""
    m = model_line
    flat, still, anim, wide, dup, order = b"madeflat", b"madestill", b"madeanim", b"madewide", b"madedup", b"madeorder"
    out = {
        "model-noz-unit": [m(flat, "model", 200, 240, "1", "-", "n", FLAT_MIXED),
                           m(flat, "model", 400, 240, "2", "-", "n", FLAT_LIVE, turn=(0, 8192, 0))],
        "model-noz-structure": [m(flat, "model", 200, 240, "s1", "s", "n", FLAT_MIXED),
                                m(flat, "model", 400, 240, "s2", "s", "n", FLAT_LIVE, turn=(0, 16384, 0))],
        "model-noz-moving": [m(flat, "model", 200, 240, "3", "m", "n", FLAT_MIXED),
                             m(flat, "model", 400, 240, "s3", "sm", "n", FLAT_MIXED)],
        "model-noz-structure-h": [m(flat, "model", 200, 240, "s4", "sh", "n", FLAT_MIXED),
                                  m(flat, "model", 400, 240, "4", "h", "n", FLAT_MIXED)],
        "model-noz-cache": [m(flat, "model", 200, 240, "5", "-", "-", FLAT_MIXED),
                            m(flat, "model", 400, 240, "6", "-", "n", FLAT_MIXED),
                            m(flat, "model", 400, 240, "6", "-", "k", FLAT_MIXED)],
        "model-noz-cloak": [m(flat, "model", 200, 240, "7", "-", "n", FLAT_MIXED, cloak=1),
                            m(flat, "model", 400, 240, "s5", "s", "n", FLAT_MIXED, cloak=1)],
        "model-noz-animated": [m(anim, "model", 200, 240, "8", "m", "n", [("base", 3), ("flag", 1)]),
                               m(anim, "model", 400, 240, "9", "-", "n", [("base", 3), ("flag", 1)])],
        "model-noz-lit-textured": [m(still, "model", 200, 240, "s6", "s", "n", [("base", 3)]),
                                   m(still, "model", 400, 240, "s7", "s", "n", [("base", 1)])],
        "model-noz-wide": [m(wide, "model", 200, 240, "10", "-", "n", [("base", 3)]),
                           m(wide, "model", 400, 240, "11", "-", "n", [("base", 1)]),
                           m(wide, "model", 300, 340, "s8", "s", "n", [("base", 1)])],
        "model-noz-cargo": [m(flat, "model", 200, 240, "12", "-", "n", FLAT_MIXED),
                            m(flat, "cargo", 230, 220, "13", "-", "n", FLAT_LIVE)],
        "model-disk-order": [m(dup, "model", 200, 240, "14", "-", "n", [("base", 3)]),
                             m(dup, "model", 400, 240, "15", "-", "n", [("base", 1)])],
        "model-high-byte-name": [m(HIGH_NAME, "model", 300, 240, "16", "-", "n", FLAT_MIXED)],
        "wrap-polygon": ["polygon screen 0 100 640 401 90 -40000,100 40000,100 0,400",
                         "polygon screen 0 0 640 480 150 -40000,-100 20,479 700,-200"],
        "wrap-line": ["line screen 0 0 640 480 -32000 -31000 33000 30000 120",
                      "line screen 0 100 640 141 -50000 100 50000 140 200"],
        "wrap-circle": ["circle screen 300 0 640 480 50000 240 49700 90", "circle screen 0 0 301 480 -50000 240 50300 160",
                        "circle_dashed screen 0 200 640 480 320 40000 39800 100 90 3"],
    }
    out.update(more_lists())
    out.update(host_rule_lists())
    out.update(letter_lists())
    out.update(path_telling_lists())
    return {name: frame_text(items) for name, items in out.items()}


def more_lists() -> dict[str, list[str]]:
    """The lists of #1342: what the first lists leave out (the texture archives of one directory, `hv`, a lit textured fill
    whose shade row is not 15, a polygon whose corners miss the area, a `dither` wider than its target)."""
    m = model_line
    flat, still, wide, order = b"madeflat", b"madestill", b"madewide", b"madeorder"
    hv = [m(flat, "model", 170 + 140 * (i % 4), 100 + 130 * (i // 4), "hv%d" % i, kind, "n", pieces)
          for i, (kind, pieces) in enumerate(
              [(k, FLAT_MIXED) for k in ("shv", "sh", "sv", "s")] + [(k, [("base", 7), ("turret", 7)]) for k in ("shv", "sh", "sv", "s")]
              + [(k, FLAT_MIXED) for k in ("hv", "h", "v", "-")])]
    lights = [light_text(1, 0, 0), light_text(0, 0, 1), LIGHT, light_text(0.3, 0.9, -0.4)]
    rows = [m((still, wide)[i // 6], "model", 170 + 140 * (i % 4), 100 + 130 * (i // 4), "lit%d" % i, "s", "n",
              [("base", 7)], turn=(0, (3000, 9000, 20000)[i % 3], 0), light=lights[(i + i // 3) % 4])
            for i in range(12)]
    dither = ["dither screen %d %d %d %d %d" % (x0, 20 + 50 * i, x1, 32 + 50 * i, i & 1)
              for i, (x0, x1) in enumerate([(0, 641), (1, 642), (2, 643), (3, 644), (4, 645), (7, 700), (5, 960), (0, 1000)])]
    return {
        "model-noz-structure-hv": hv,
        "model-noz-lit-rows": rows,
        "model-archive-order": [m(order, "model", 200, 240, "17", "-", "n", [("base", 3)]),
                                m(order, "model", 400, 240, "18", "-", "n", [("base", 1)])],
        "wrap-polygon-outside": ["polygon screen 0 100 640 301 90 -61729,130 -54545,253 -11085,241",
                                 "polygon screen 0 100 640 301 120 61729,130 54545,253 11085,241",
                                 "polygon screen 0 100 640 301 150 -61729,130 -54545,253 400,241"],
        "dither-wide": dither,
    }


def box_area(corners: list[tuple[int, int]]) -> str:
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return "%d %d %d %d" % (min(xs), min(ys), max(xs) + 1, max(ys) + 1)


def corner_text(corners: list[tuple[int, int]]) -> str:
    return " ".join("%d,%d" % c for c in corners)


TURNING_POLYGON = [(200, 100), (260, 200), (220, 170), (140, 200), (160, 130), (140, 160)]
TURNING_QUAD = [(450, 100), (530, 190), (460, 140), (400, 160)]
FLAT_SHARDS = [
    "shard screen 128 32 640 448 #200 22423502 303018 15210363 717 23 -689 -256833,-119372,1281296 "
    "-129577,145187,1183741 182266,145187,-1176781 84710,-119372,-1304037 144427,-145187,-1296148 "
    "241983,119372,-1168892 -69860,119372,1191630 -197116,-145187,1289185",
    "shard screen 128 32 640 448 #33 22512805 332714 15254368 -717 46 300 -1262562,-119372,-254358 "
    "-1165006,145187,-127102 1158046,145187,179791 1285303,-119372,82234 1277414,-145187,141951 "
    "1150157,119372,239508 -1172895,119372,-67385 -1270451,-145187,-194641",
]


def host_rule_lists() -> dict[str, list[str]]:
    """The lists of #1622: rules of the host that no stored list and no earlier made list reaches (a shadow made again at
    an `r` item, with and without `p`; a side of a two-sided fill that turns back; a model with no picture and a build,
    with its cargo; a flat shard)."""
    m = model_line
    flat = b"madeflat"
    turned = (0, 16384, 0)
    out = {
        name: [m(flat, "model", 150, 240, "s1", "s", "n", FLAT_MIXED),
               m(flat, "model", 250, 240, "s1", "s", "k", FLAT_MIXED),
               m(flat, "model", 350, 240, "s1", letters, "k", FLAT_MIXED, turn=turned),
               m(flat, "model", 450, 240, "s1", "s", "k", FLAT_MIXED)]
        for name, letters in (("model-structure-shadow-again", "sr"), ("model-structure-picture-again", "srp"))
    }
    out["polygon-side-turns-back"] = ["polygon screen %s 150 %s" % (box_area(TURNING_POLYGON), corner_text(TURNING_POLYGON))]
    out["quad-side-turns-back"] = ["quad screen %s textures/madetex.gaf:madestill:0 %s -"
                                   % (box_area(TURNING_QUAD), corner_text(TURNING_QUAD))]
    out["model-noz-cache-build"] = [m(flat, "model", 200, 240, "19", "-", "-", FLAT_MIXED, build="3f000000"),
                                    m(flat, "cargo", 230, 220, "20", "-", "n", FLAT_LIVE),
                                    m(flat, "model", 400, 240, "21", "-", "-", FLAT_MIXED, build="3e4ccccd"),
                                    m(flat, "cargo", 430, 220, "22", "-", "n", FLAT_LIVE)]
    out["shard-flat"] = FLAT_SHARDS
    return out


def draw_letters(letters: str) -> str:
    """The `draw` field for these letters, in the order of the display spec ("The `draw` letters")."""
    return "".join(c for c in "smtzunhvrpla" if c in letters) or "-"


def column(i: int, per_row: int = 5) -> int:
    return 170 + 100 * (i % per_row)


LETTER_SETS = (("l", "sl"), ("lz", "slz"), ("a", "sa"), ("az", "saz"), ("la", "sla"), ("laz", "slaz"))
LETTER_MODELS = (
    (b"madeflat", [("base", 7), ("turret", 5)]),
    (b"madestill", [("base", 3)]),
    (b"madestill", [("base", 7)]),
    (b"madewide", [("base", 3)]),
    (b"madewide", [("base", 7)]),
)


def letter_lists() -> dict[str, list[str]]:
    """The lists of #1715: the draw letters `l` and `a` of a structure (a picture that is plain, own size, or both, with and
    without a depth plane), the picture made again with them, a `k` item over a picture of the other path, a picture a
    `cargo` item made, and a build."""
    m = model_line
    out: dict[str, list[str]] = {}
    turn = (0, 9000, 0)
    for name, letters in LETTER_SETS:
        other = "sz" if "z" in letters else "s"
        items = []
        for j, (model_name, flags) in enumerate(LETTER_MODELS):
            key, x = "%s%d" % (name, j), column(j)
            items += [m(model_name, "model", x, 110, key, draw_letters(letters), "n", flags, turn=turn),
                      m(model_name, "model", x, 250, key, draw_letters(letters), "k", flags, turn=turn),
                      m(model_name, "model", x, 390, key, draw_letters(other), "k", flags, turn=turn)]
        out["model-letters-" + name] = items
    pairs = (("", "l"), ("", "a"), ("", "la"), ("l", ""), ("a", ""), ("la", ""), ("l", "a"), ("a", "l"))
    rows = {"noz": [], "z": []}
    for z in ("", "z"):
        for first, second in pairs:
            for model_name, flags in ((b"madestill", [("base", 7)]), (b"madewide", [("base", 7)])):
                if z and model_name == b"madewide":
                    continue
                if model_name == b"madewide" and "a" not in first + second:
                    continue
                rows["z" if z else "noz"].append((z, first, second, model_name, flags))
    for variant, again in (("r", "r"), ("p", "rp")):
        for path, chosen in rows.items():
            if variant == "r":
                chosen = [row for row in chosen if (row[1], row[2]) in (("", "la"), ("la", ""), ("a", "l")) and row[3] == b"madestill"]
            for part in range(0, len(chosen), 6):
                items = []
                for k, (z, first, second, model_name, flags) in enumerate(chosen[part:part + 6]):
                    y, key = 85 + 68 * k, "%s%s%d" % (variant, path[0], part + k)
                    before, after = draw_letters("s" + z + first), draw_letters("s" + z + again + second)
                    items += [m(model_name, "model", 180, y, key, before, "n", flags, turn=(0, 3000, 0)),
                              m(model_name, "model", 280, y, key, before, "k", flags, turn=(0, 3000, 0)),
                              m(model_name, "model", 380, y, key, after, "k", flags, turn=(0, 20000, 0)),
                              m(model_name, "model", 480, y, key, before, "k", flags, turn=(0, 3000, 0))]
                out["model-again-%s-%s-%d" % (variant, path, part // 6 + 1)] = items
    out.update(path_lists())
    return out


def path_lists() -> dict[str, list[str]]:
    """The picture a `k` item draws made by an item of the other path (with and without a depth plane), the picture a
    `cargo` item made, and the letters `l` and `a` with a `build`."""
    m = model_line
    flat, still, wide = b"madeflat", b"madestill", b"madewide"
    mixed, kept = [("base", 7), ("turret", 5)], [("base", 3), ("turret", 3)]
    turn = (0, 9000, 0)
    mismatch = []
    for r, (model_name, flags) in enumerate(((flat, mixed), (still, [("base", 7)]))):
        for c, (made, drawn) in enumerate((("sz", "s"), ("s", "sz"), ("z", "-"), ("-", "z"))):
            key, y, x = "x%d%d" % (r, c), 100 + 90 * (2 * r + c // 2), 180 + 230 * (c % 2)
            mismatch += [m(model_name, "model", x, y, key, draw_letters(made), "n", flags, turn=turn),
                         m(model_name, "model", x + 100, y, key, draw_letters(drawn), "k", flags, turn=turn)]
    cargo = []
    for r, (carrier, drawn) in enumerate((("z", ("z", "-")), ("sz", ("sz", "s")))):
        y = 120 + 150 * r
        cargo += [m(flat, "model", 180, y, "c%d" % (2 * r), carrier, "n", mixed, turn=turn),
                  m(flat, "cargo", 210, y - 20, "c%d" % (2 * r + 1), "-", "n", FLAT_LIVE, turn=turn)]
        cargo += [m(flat, "model", 330 + 130 * k, y, "c%d" % (2 * r + 1), letters, "k", kept, turn=turn)
                  for k, letters in enumerate(map(draw_letters, drawn))]
    built = []
    cells = [(mdl, flg, "3f000000", letters) for mdl, flg in ((flat, mixed), (still, [("base", 7)]), (wide, [("base", 7)]))
             for letters in ("sl", "sa", "sla")] + [(still, [("base", 7)], "3e4ccccd", letters) for letters in ("sl", "sa", "sla")]
    for i, (model_name, flags, b, letters) in enumerate(cells):
        key, y, x = "b%d" % i, 85 + 68 * (i // 2), 170 + 230 * (i % 2)
        built += [m(model_name, "model", x + 100 * k, y, key, draw_letters(letters), c, flags, turn=turn, build=b)
                  for k, c in enumerate("nk")]
    return {"model-k-other-path": mismatch, "model-k-over-cargo": cargo, "model-letters-build": built}


DIRECTIONS = (("sz", "s"), ("s", "sz"), ("z", "-"), ("-", "z"))
SINKING = {"turret": (0, -14, 0)}
HIDDEN = {"turret": (0, -4, -12)}


def path_telling_lists() -> dict[str, list[str]]:
    """The lists of #1735: a `k` item over a picture of the other path or one a `cargo` item made, whose frame differs between
    the two paths (a live piece that sinks into the kept picture, which the depth plane hides and the other path draws on
    top, and a model below the sea level, which only the depth plane path cuts or tints), and a `cargo` item with `cache`
    `n` that drops the shadow picture its key had."""
    m = model_line
    flat = b"madeflat"
    turn = (0, 9000, 0)
    live, kept = [("base", 7), ("turret", 5)], [("base", 7), ("turret", 7)]
    out: dict[str, list[str]] = {}
    for name, flags, variants in (("model-k-path-live", live, ((0, SINKING, ""), (0, HIDDEN, ""))),
                                  ("model-k-path-sea", kept, ((-6, None, ""), (-10, None, "t")))):
        items = []
        for r, (height, moves, own) in enumerate(variants):
            for c, (made, drawn) in enumerate(DIRECTIONS):
                key, y, x = "k%d%d" % (r, c), 100 + 90 * (2 * r + c // 2), 180 + 230 * (c % 2)
                items += [m(flat, "model", x, y, key, draw_letters(made + own), "n", flags, turn=turn, height=height, moves=moves),
                          m(flat, "model", x + 100, y, key, draw_letters(drawn + own), "k", flags, turn=turn, height=height,
                            moves=moves)]
        out[name] = items
    sinking, sunk = [("base", 3), ("turret", 1)], [("base", 3), ("turret", 3)]
    cells = (("z", ("z", "-"), sinking, 0, SINKING), ("sz", ("sz", "s"), sinking, 0, SINKING),
             ("z", ("z", "-"), sunk, -6, None), ("sz", ("sz", "s"), sunk, -6, None))
    items = []
    for r, (carrier, drawn, flags, height, moves) in enumerate(cells):
        key, y = "c%d" % r, 90 + 105 * r
        items += [m(flat, "model", 180, y, key + "a", carrier, "n", live, turn=turn),
                  m(flat, "cargo", 210, y - 20, key, "-", "n", FLAT_LIVE, turn=turn)]
        items += [m(flat, "model", 330 + 130 * k, y, key, draw_letters(letters), "k", flags, turn=turn, height=height, moves=moves)
                  for k, letters in enumerate(drawn)]
    out["model-k-cargo-path"] = items
    shadow, dropped = (0, 3000, 0), (0, 20000, 0)
    items = []
    for r, (carrier, cargo) in enumerate((("z", True), ("sz", True), ("z", False))):
        y, key = 90 + 100 * r, "d%d" % r
        items.append(m(flat, "model", 180, y, key, "s", "n", kept, turn=shadow))
        if cargo:
            items += [m(flat, "model", 310, y, key + "a", carrier, "n", live, turn=turn),
                      m(flat, "cargo", 340, y - 20, key, "-", "n", FLAT_LIVE, turn=turn)]
        items.append(m(flat, "model", 480, y, key, "s", "k", [("base", 3), ("turret", 3)], turn=dropped))
    out["model-cargo-drops-shadow"] = items
    return out


def check(out: Path) -> list[str]:
    """The files of `out` that differ from the stored digests (the problems, one a line)."""
    stored = json.loads(DIGESTS.read_text())["files"]
    problems = []
    built = build(out)
    for path in sorted(set(stored) | set(built)):
        if stored.get(path) != built.get(path):
            problems.append("%s: %s" % (path, "not stored" if path not in stored else "not built" if path not in built else "differs"))
    return problems


def digests() -> dict:
    files = build_files()
    return {"files": {p.decode("latin-1"): hashlib.sha256(d).hexdigest() for p, d in files.items()}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("build", "check", "digests"))
    parser.add_argument("out", nargs="?", type=Path)
    args = parser.parse_args()
    if args.command == "digests":
        print(json.dumps(digests(), indent=1, sort_keys=True))
        return
    if args.out is None:
        parser.error("%s needs DIR" % args.command)
    if args.command == "build":
        build(args.out)
        lists_dir = args.out / "lists"
        lists_dir.mkdir(parents=True, exist_ok=True)
        for name, text in lists().items():
            (lists_dir / (name + ".txt")).write_text(text, newline="")
        return
    problems = check(args.out)
    for line in problems:
        print(line)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
