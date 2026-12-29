#!/usr/bin/env python3
"""Shipped emulator templates: hotkeys never share a controller button with a game input."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MELONDS = ROOT / "decky/armada-emulation/templates/melonds/melonDS.toml"


def joystick_bindings(text):
    section = re.search(r"^\[Instance0\.Joystick\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)[1]
    return {key: int(value) for key, value in re.findall(r"^(\w+) = (-?\d+)$", section, re.M)}


def plain_button(value):
    # melonDS packs a button (low 16 bits, 0xFFFF = none; 0x100 marks a hat) and an optional
    # axis (bit 16) into one value, and fires on either.
    low = value & 0xFFFF
    if value < 0 or low == 0xFFFF or low & 0x100:
        return None
    return low


class MelonDSTemplateTest(unittest.TestCase):
    def test_hotkeys_do_not_share_a_button_with_ds_inputs(self):
        bindings = joystick_bindings(MELONDS.read_text(encoding="utf-8"))
        game = {plain_button(v): k for k, v in bindings.items() if not k.startswith("HK_")}
        for key, value in bindings.items():
            if key.startswith("HK_") and plain_button(value) is not None:
                self.assertNotIn(plain_button(value), game, f"{key} also presses {game.get(plain_button(value))}")

    def test_fast_forward_is_the_right_trigger(self):
        value = joystick_bindings(MELONDS.read_text(encoding="utf-8"))["HK_FastForward"]
        self.assertEqual(value & 0xFFFF, 0xFFFF)
        self.assertTrue(value & 0x10000)
        self.assertEqual((value >> 24) & 0xF, 5)


if __name__ == "__main__":
    unittest.main()
