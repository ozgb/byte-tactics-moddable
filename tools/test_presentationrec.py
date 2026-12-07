"""Tests for tools/presentationrec.py on recordings made here.

    uv run tools/test_presentationrec.py
"""

import struct
import unittest

import presentationrec as rec

HEADER = b"BTPR" + struct.pack("<HBBIHHIIii", 4, 2, 4, 7, 640, 480, 9, 1, -3, 4) + b"Coast to Coast".ljust(256, b"\0") + struct.pack("<BBHI", 1, 1, 0, 2) + struct.pack("<HHHH", 5, 3, 9, 0xf).ljust(5001 * 4, b"\0")


def frame(number: int, tick: int, mode: int, view: bytes = b"", inputs=(), events=(), match: int = 0, radar=(), poses=()) -> bytes:
    out = b"F" + bytes([match, mode, 0]) + struct.pack("<IIIIIII", number, tick, 1, len(inputs), len(events), len(radar), len(poses))
    for item in inputs:
        out += struct.pack("<iii", *item)
    for tick_of, message in events:
        out += struct.pack("<i", tick_of) + message
    for tick_of, kind, snapshot in radar:
        out += struct.pack("<iHHI", tick_of, kind, 0, len(snapshot)) + snapshot
    for pose in poses:
        out += struct.pack("<iIhhhH", *pose)
    return out + view


def whole(data: bytes) -> bytes:
    return struct.pack("<I", len(data)) + data


def delta(size: int, runs) -> bytes:
    out = struct.pack("<II", size, len(runs))
    for offset, data in runs:
        out += struct.pack("<II", offset, len(data)) + data
    return out


class Recording(unittest.TestCase):
    def test_header(self) -> None:
        head = rec.header(HEADER)
        self.assertEqual(len(HEADER), 20300)
        self.assertEqual((head.view_seed, head.width, head.height), (7, 640, 480))
        self.assertEqual((head.crt_seed, head.from_save, head.camera_x, head.camera_z, head.map), (9, 1, -3, 4, "Coast to Coast"))
        self.assertEqual((head.interface_type, head.page_bit_count, head.page_bits), (1, 2, [(5, 3), (9, 15)]))
        self.assertEqual((head.difficulty, head.side, head.debug_keys), (2, 4, 1))
        with self.assertRaisesRegex(rec.Error, "debug keys 2"):
            rec.header(HEADER[:289] + struct.pack("<B", 2) + HEADER[290:])
        with self.assertRaisesRegex(rec.Error, "reserved"):
            rec.header(HEADER[:290] + struct.pack("<B", 1) + HEADER[291:])
        with self.assertRaises(rec.Error):
            rec.header(HEADER[:4] + struct.pack("<H", 1) + HEADER[6:])
        with self.assertRaisesRegex(rec.Error, "difficulty 3"):
            rec.header(HEADER[:6] + struct.pack("<B", 3) + HEADER[7:])
        with self.assertRaisesRegex(rec.Error, "side 5"):
            rec.header(HEADER[:7] + struct.pack("<B", 5) + HEADER[8:])
        with self.assertRaises(rec.Error):
            rec.header(HEADER[:20299])
        with self.assertRaises(rec.Error):
            rec.header(b"BTPX" + HEADER[4:])

    def test_older_versions_are_refused(self) -> None:
        with self.assertRaisesRegex(rec.Error, "version 3, not 4"):
            rec.header(b"BTPR" + struct.pack("<HH", 3, 0) + bytes(20300))
        with self.assertRaisesRegex(rec.Error, "version 2, not 4"):
            rec.header(b"BTPR" + struct.pack("<HH", 2, 0) + bytes(20300))
        old = b"BTPR" + struct.pack("<HHIHH", 1, 0, 7, 640, 480)
        with self.assertRaisesRegex(rec.Error, "version 1, not 4"):
            rec.header(old)
        with self.assertRaisesRegex(rec.Error, "version 1, not 4"):
            list(rec.frames(old + frame(1, 0, 0)))

    def test_views_are_rebuilt(self) -> None:
        data = (HEADER
                + frame(1, 0, 0)
                + frame(2, 1, 1, whole(b"abcdef"), inputs=[(5, 3, 4)], events=[(1, bytes(28))], match=1)
                + frame(3, 2, 2, delta(8, [(1, b"XY"), (6, b"zz")]))
                + frame(4, 2, 3)
                + frame(5, 3, 2, delta(4, [])))
        frames = list(rec.frames(data))
        self.assertEqual([f.view for f in frames], [None, b"abcdef", b"aXYdefzz", b"aXYdefzz", b"aXYd"])
        self.assertEqual(frames[1].inputs, [(5, 3, 4)])
        self.assertEqual(len(frames[1].events), 1)
        self.assertEqual(frames[1].match_event, 1)
        self.assertEqual(frames[-1].end, len(data))

    def test_radar_snapshots_are_read(self) -> None:
        radar_event = struct.pack("<HH6I", 34, 0, 0, 0, 0, 0, 0, 0)
        data = HEADER + frame(1, 1, 1, whole(b"ab"), events=[(0, bytes(28)), (1, radar_event)],
                              radar=[(1, 34, struct.pack("<II", 0, 0))], match=1)
        first = list(rec.frames(data))[0]
        self.assertEqual(first.radar, [(1, 34, bytes(8))])
        self.assertEqual(first.events[0][0], 0)
        self.assertEqual(first.view, b"ab")
        with self.assertRaises(rec.Error):
            list(rec.frames(data[:-9]))

    def test_poses_are_read(self) -> None:
        data = HEADER + frame(1, 1, 1, whole(b"ab"), poses=[(1, 7, -3, 16384, 5, 1)], match=1)
        first = list(rec.frames(data))[0]
        self.assertEqual(first.poses, [(1, 7, -3, 16384, 5, 1)])
        self.assertEqual(first.view, b"ab")
        with self.assertRaises(rec.Error):
            list(rec.frames(data[:-10]))

    def test_extension_is_zero_filled(self) -> None:
        data = HEADER + frame(1, 1, 1, whole(b"ab")) + frame(2, 2, 2, delta(5, [(4, b"z")]))
        self.assertEqual(list(rec.frames(data))[1].view, b"ab\0\0z")

    def test_damage_is_named(self) -> None:
        for bad in (HEADER + frame(2, 0, 0),
                    HEADER + frame(1, 1, 1, whole(b"ab")) + frame(2, 2, 2, delta(2, [(1, b"xyz")])),
                    HEADER + frame(1, 1, 3),
                    HEADER + frame(1, 1, 1, whole(b"ab"))[:-1]):
            with self.assertRaises(rec.Error):
                list(rec.frames(bad))


if __name__ == "__main__":
    unittest.main()
