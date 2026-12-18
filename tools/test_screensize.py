"""Tests for tools/screensize.py: the `screen` key of a scenario.

    uv run tools/test_screensize.py
"""

import unittest

import screensize


class ScreenKey(unittest.TestCase):
    def test_no_key_is_640_by_480(self) -> None:
        self.assertEqual(screensize.screen_of("map x\nticks 5\n"), (640, 480))

    def test_a_size_3_1c_offers(self) -> None:
        for size in screensize.SIZES:
            self.assertEqual(screensize.screen_of("map x\nscreen %d %d\n" % size), size)
        self.assertEqual(screensize.screen_of("# screen 800 600\nscreen 0x400 768\n"), (1024, 768))

    def test_a_size_it_does_not_offer_is_refused(self) -> None:
        for text in ("screen 1000 700", "screen 640 481", "screen 800", "screen 800 600 1", "screen a b",
                     "screen 640 480\nscreen 800 600"):
            with self.assertRaises(screensize.Error, msg=text):
                screensize.screen_of(text)

    def test_a_screen_line_with_frontend_1_is_refused(self) -> None:
        with self.assertRaises(screensize.Error):
            screensize.screen_of("frontend 1\nscreen 800 600\n")
        self.assertEqual(screensize.screen_of("frontend 0\nscreen 800 600\n"), (800, 600))

    def test_a_screen_line_with_a_load_line_is_refused(self) -> None:
        with self.assertRaises(screensize.Error):
            screensize.screen_of("load save-midgame\nscreen 800 600\n")

    def test_a_number_the_harness_refuses_is_refused(self) -> None:
        for text in ("screen 8_00 600", "screen +800 600", "screen 800 6e2", "screen 0b1 600"):
            with self.assertRaises(screensize.Error, msg=text):
                screensize.screen_of(text)

    def test_the_battle_view_is_the_screen_less_the_bars(self) -> None:
        self.assertEqual(screensize.battle_view(), (128, 32, 640, 448))
        self.assertEqual(screensize.battle_view((1600, 1200)), (128, 32, 1600, 1168))


if __name__ == "__main__":
    unittest.main()
