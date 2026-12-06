#!/usr/bin/env python3
"""Read a presentation recording (docs/presentation-recordings.md).

    presentationrec.py FILE [--views DIR]    print each frame's header; with --views, check the view of every frame
                                             whose tick has a DIR/<tick>.bin against it

`frames(data)` yields one `Frame` for each frame record of a presentation.bin, with the view rebuilt from its whole, delta or same record.
"""
from __future__ import annotations

import argparse
import lzma
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

MAGIC = b"BTPR"
VERSION = 4
MAP_NAME = 256
PAGE_BITS_MAX = 5001
HEADER = struct.Struct(f"<4sHBBIHHIIii{MAP_NAME}sBBHI{PAGE_BITS_MAX}I")
FRAME = struct.Struct("<ccBBIIIIIII")
MODE_NONE, MODE_WHOLE, MODE_DELTA, MODE_SAME = 0, 1, 2, 3
INPUT_BYTES = 12
EVENT_BYTES = 32
RADAR = struct.Struct("<iHHI")
POSE = struct.Struct("<iIhhhH")


class Error(Exception):
    """A recording that does not follow the layout."""


@dataclass
class Header:
    view_seed: int
    width: int
    height: int
    crt_seed: int
    from_save: int
    camera_x: int
    camera_z: int
    map: str
    interface_type: int
    page_bit_count: int
    page_bits: list[tuple[int, int]]
    difficulty: int = 0
    side: int = 0
    debug_keys: int = 0


@dataclass
class Frame:
    number: int
    tick: int
    steps: int
    match_event: int
    mode: int
    inputs: list[tuple[int, int, int]] = field(default_factory=list)
    events: list[tuple[int, bytes]] = field(default_factory=list)
    radar: list[tuple[int, int, bytes]] = field(default_factory=list)
    poses: list[tuple[int, int, int, int, int, int]] = field(default_factory=list)
    view: bytes | None = None
    end: int = 0


def load(path: Path) -> bytes:
    """The bytes of a presentation.bin, or of its .xz."""
    data = path.read_bytes()
    return lzma.decompress(data) if path.suffix == ".xz" else data


def header(data: bytes) -> Header:
    if len(data) >= 6 and data[:4] == MAGIC and struct.unpack_from("<H", data, 4)[0] != VERSION:
        raise Error(f"version {struct.unpack_from('<H', data, 4)[0]}, not {VERSION}")
    if len(data) < HEADER.size:
        raise Error("the file is shorter than its header")
    magic, version, difficulty, side, seed, width, height, crt_seed, from_save, camera_x, camera_z, name, interface_type, debug_keys, reserved, count, *entries = (
        HEADER.unpack_from(data))
    if magic != MAGIC:
        raise Error("the file does not start with BTPR")
    if version != VERSION:
        raise Error(f"version {version}, not {VERSION}")
    if difficulty > 2:
        raise Error(f"difficulty {difficulty}, not 0, 1 or 2")
    if side > 4:
        raise Error(f"side {side}, not 0 to 4")
    if debug_keys > 1:
        raise Error(f"debug keys {debug_keys}, not 0 or 1")
    if reserved:
        raise Error("the header's reserved bytes after the debug keys are not zero")
    if count > PAGE_BITS_MAX:
        raise Error(f"{count} page bits, more than the header holds")
    if any(entries[count:]):
        raise Error("the header's page bits after the count are not zero")
    bits = [(e & 0xffff, e >> 16) for e in entries[:count]]
    return Header(seed, width, height, crt_seed, from_save, camera_x, camera_z, name.rstrip(b"\0").decode("latin-1"),
                  interface_type, count, bits, difficulty, side, debug_keys)


def frames(data: bytes) -> Iterator[Frame]:
    header(data)
    at = HEADER.size
    view: bytes | None = None
    expect = 1
    while at < len(data):
        if len(data) - at < FRAME.size:
            raise Error(f"offset {at}: a frame record is cut")
        tag, match, mode, reserved, number, tick, steps, n, m, k, p = FRAME.unpack_from(data, at)
        at += FRAME.size
        if tag != b"F" or reserved != 0 or number != expect:
            raise Error(f"offset {at - FRAME.size}: not the record of frame {expect}")
        expect += 1
        end = at + n * INPUT_BYTES + m * EVENT_BYTES
        if end > len(data):
            raise Error(f"frame {number}: the inputs and events run past the end of the file")
        frame = Frame(number, tick, steps, match[0], mode)
        for i in range(n):
            frame.inputs.append(struct.unpack_from("<iii", data, at + i * INPUT_BYTES))
        at += n * INPUT_BYTES
        for i in range(m):
            frame.events.append((struct.unpack_from("<i", data, at)[0], data[at + 4:at + EVENT_BYTES]))
            at += EVENT_BYTES
        for i in range(k):
            if at + RADAR.size > len(data):
                raise Error(f"frame {number}: a radar snapshot is cut")
            radar_tick, kind, radar_reserved, size = RADAR.unpack_from(data, at)
            at += RADAR.size
            if radar_reserved != 0 or at + size > len(data):
                raise Error(f"frame {number}: a radar snapshot runs past the end of the file")
            frame.radar.append((radar_tick, kind, data[at:at + size]))
            at += size
        if at + p * POSE.size > len(data):
            raise Error(f"frame {number}: the poses run past the end of the file")
        for i in range(p):
            frame.poses.append(POSE.unpack_from(data, at))
            at += POSE.size
        if mode == MODE_NONE:
            view = None
        elif mode == MODE_WHOLE:
            (size,) = struct.unpack_from("<I", data, at)
            at += 4
            if at + size > len(data):
                raise Error(f"frame {number}: the whole view runs past the end of the file")
            view = data[at:at + size]
            at += size
        elif mode == MODE_DELTA:
            if view is None:
                raise Error(f"frame {number}: a delta view with no view before it")
            size, runs = struct.unpack_from("<II", data, at)
            at += 8
            out = bytearray(view[:size].ljust(size, b"\0"))
            last = 0
            for _ in range(runs):
                offset, length = struct.unpack_from("<II", data, at)
                at += 8
                if offset < last or offset + length > size or at + length > len(data):
                    raise Error(f"frame {number}: a run is out of order, outside the view or past the end of the file")
                out[offset:offset + length] = data[at:at + length]
                at += length
                last = offset + length
            view = bytes(out)
        elif mode == MODE_SAME:
            if view is None:
                raise Error(f"frame {number}: a same view with no view before it")
        else:
            raise Error(f"frame {number}: view mode {mode}")
        frame.view = view
        frame.end = at
        yield frame


def check_views(data: bytes, directory: Path) -> tuple[int, str | None]:
    """(how many views of `directory` the recording matches, the first difference or None)."""
    seen = 0
    last: Frame | None = None
    for frame in frames(data):
        stored = directory / f"{frame.tick}.bin"
        if frame.view is not None and stored.is_file():
            want = stored.read_bytes()
            if want[8:] != frame.view:
                return seen, f"frame {frame.number}, tick {frame.tick}: the view differs from {stored}"
            seen += 1
        last = frame
    return seen, None if last is not None else "no frames"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--views", type=Path, metavar="DIR")
    args = ap.parse_args()
    data = load(args.file)
    head = header(data)
    print(f"view seed {head.view_seed}, crt seed {head.crt_seed}, {head.width}x{head.height}, map {head.map!r},"
          f" from save {head.from_save}, camera {head.camera_x},{head.camera_z}, interface type {head.interface_type},"
          f" debug keys {head.debug_keys},"
          f" page bits {head.page_bit_count}")
    for unit, bits in head.page_bits:
        print(f"  unit {unit} page bits {bits}")
    if args.views is not None:
        seen, diff = check_views(data, args.views)
        print(f"{seen} views equal" if diff is None else f"{seen} views equal, then: {diff}")
        sys.exit(0 if diff is None else 1)
    for frame in frames(data):
        print(f"{frame.number} tick {frame.tick} steps {frame.steps} match {frame.match_event} view {frame.mode}"
              f" inputs {len(frame.inputs)} events {len(frame.events)} radar {len(frame.radar)} poses {len(frame.poses)}")


if __name__ == "__main__":
    main()
