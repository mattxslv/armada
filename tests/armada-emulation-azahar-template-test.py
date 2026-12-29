#!/usr/bin/env python3
"""Azahar templates: every declared game directory exists (a missing one shows as a blank row)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = sorted((ROOT / "decky/armada-emulation/templates").glob("azahar*/qt-config.ini"))


class AzaharTemplateTest(unittest.TestCase):
    def test_gamedirs_size_matches_its_entries(self):
        self.assertTrue(TEMPLATES)
        for path in TEMPLATES:
            text = path.read_text(encoding="utf-8")
            size = int(re.search(r"^Paths\\gamedirs\\size=(\d+)$", text, re.M)[1])
            paths = set(re.findall(r"^Paths\\gamedirs\\(\d+)\\path=.+$", text, re.M))
            self.assertEqual(paths, {str(i) for i in range(1, size + 1)}, path.parent.name)


if __name__ == "__main__":
    unittest.main()
