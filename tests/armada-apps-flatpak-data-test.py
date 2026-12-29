#!/usr/bin/env python3
"""Replacing a Flatpak moves its own folders to where the replacement reads them, never overwriting."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "decky/shared/armada-apps/py_modules"))
HOME = tempfile.mkdtemp()
os.environ["DECKY_USER_HOME"] = HOME
os.environ.setdefault("DECKY_PLUGIN_DIR", str(ROOT / "decky/armada-emulation"))

from armada_apps import catalog, installers  # noqa: E402

REF = "org.duckstation.DuckStation"


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class AdoptFlatpakDataTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(HOME)
        for child in self.home.iterdir():
            os.system(f"rm -rf '{child}'")
        self.app = self.home / ".var/app" / REF

    def test_moves_the_apps_folders(self):
        write(self.app / "data/duckstation/memcards/card1.mcd", "save")
        write(self.app / "config/duckstation/settings.ini")
        moved = installers.adopt_flatpak_data(REF, ["data/duckstation", "config/duckstation"])
        self.assertEqual(moved, ["data/duckstation", "config/duckstation"])
        self.assertEqual((self.home / ".local/share/duckstation/memcards/card1.mcd").read_text(), "save")
        self.assertTrue((self.home / ".config/duckstation/settings.ini").exists())
        self.assertFalse((self.app / "data/duckstation").exists())

    def test_never_overwrites_and_leaves_other_folders(self):
        write(self.app / "data/duckstation/memcards/card1.mcd", "old")
        write(self.app / "config/kdeglobals")
        write(self.home / ".local/share/duckstation/memcards/card1.mcd", "new")
        self.assertEqual(installers.adopt_flatpak_data(REF, ["data/duckstation"]), [])
        self.assertEqual((self.home / ".local/share/duckstation/memcards/card1.mcd").read_text(), "new")
        self.assertTrue((self.app / "data/duckstation/memcards/card1.mcd").exists())
        self.assertFalse((self.home / ".config/kdeglobals").exists())

    def test_a_remaining_per_user_install_keeps_its_data(self):
        write(self.app / "data/duckstation/memcards/card1.mcd")
        (self.home / ".local/share/flatpak/app" / REF).mkdir(parents=True)
        self.assertEqual(installers.adopt_flatpak_data(REF, ["data/duckstation"]), [])
        self.assertTrue((self.app / "data/duckstation/memcards/card1.mcd").exists())

    def test_missing_flatpak_data_is_a_no_op(self):
        self.assertEqual(installers.adopt_flatpak_data(REF, ["data/duckstation"]), [])
        self.assertEqual(installers.adopt_flatpak_data(REF, None), [])

    def test_symlinks_are_not_followed(self):
        outside = Path(tempfile.mkdtemp())
        write(outside / "duckstation/secret")
        (self.app / "data").mkdir(parents=True)
        os.symlink(outside / "duckstation", self.app / "data/duckstation")
        self.assertEqual(installers.adopt_flatpak_data(REF, ["data/duckstation"]), [])
        self.assertTrue((outside / "duckstation/secret").exists())
        os.unlink(self.app / "data/duckstation")
        write(self.app / "data/duckstation/memcards/card1.mcd")
        (self.home / ".local").mkdir()
        os.symlink(outside, self.home / ".local/share")
        self.assertEqual(installers.adopt_flatpak_data(REF, ["data/duckstation"]), [])
        self.assertFalse((outside / "duckstation/memcards").exists())


class UserDataFieldTest(unittest.TestCase):
    def test_shipped_catalog_entries_validate(self):
        doc = json.loads((ROOT / "decky/armada-emulation/catalog.json").read_text(encoding="utf-8"))
        with_data = [app for app in doc["apps"] if any("userData" in c for c in app.get("conflicts") or [])]
        self.assertTrue(with_data)
        for app in with_data:
            problem = catalog.entry_problem(app, removal=True)
            self.assertIsNone(problem, app["id"])

    def test_bad_values_are_refused(self):
        for value in (["../x"], ["cache/x"], ["config/a/b"], ["config/.."], "config/x", [1]):
            self.assertFalse(catalog._user_data(value), value)
        self.assertTrue(catalog._user_data(["config/rpcs3", "data/azahar-emu"]))
        self.assertTrue(catalog._user_data(None))


if __name__ == "__main__":
    unittest.main()
