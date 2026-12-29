#!/usr/bin/env python3
"""Reset Configuration keeps the user's real config as .bak, even after repeated or sibling resets."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMU = ROOT / "decky/armada-emulation"
sys.path[:0] = [str(ROOT / "decky/shared/armada-apps/py_modules"), str(EMU / "py_modules")]
HOME = tempfile.mkdtemp()
os.environ["DECKY_USER_HOME"] = HOME
os.environ["DECKY_PLUGIN_DIR"] = str(EMU)

from armada_emulation import setup  # noqa: E402

CONFIG = Path(HOME) / ".config/azahar-emu/qt-config.ini"
BACKUP = CONFIG.with_name("qt-config.ini.bak")
AZAHAR = (EMU / "templates/azahar/qt-config.ini").read_bytes()
AZAHAR_RF = (EMU / "templates/azahar-rf/qt-config.ini").read_bytes()


class ResetBackupTest(unittest.TestCase):
    def setUp(self):
        for path in (CONFIG, BACKUP):
            path.unlink(missing_ok=True)
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_bytes(b"[mine]\nedited=true\n")

    def test_reset_twice_keeps_the_users_backup(self):
        setup.reset_config("azahar")
        self.assertEqual(CONFIG.read_bytes(), AZAHAR)
        self.assertEqual(BACKUP.read_bytes(), b"[mine]\nedited=true\n")
        setup.reset_config("azahar")
        self.assertEqual(BACKUP.read_bytes(), b"[mine]\nedited=true\n")

    def test_resetting_the_sibling_app_keeps_the_users_backup(self):
        setup.reset_config("azahar")
        setup.reset_config("azahar-rf")
        self.assertEqual(CONFIG.read_bytes(), AZAHAR_RF)
        self.assertEqual(BACKUP.read_bytes(), b"[mine]\nedited=true\n")

    def test_a_later_edit_is_backed_up(self):
        setup.reset_config("azahar")
        CONFIG.write_bytes(AZAHAR + b"\n# tweak\n")
        setup.reset_config("azahar")
        self.assertEqual(BACKUP.read_bytes(), AZAHAR + b"\n# tweak\n")
        self.assertEqual(CONFIG.read_bytes(), AZAHAR)

    def test_install_still_never_touches_an_existing_config(self):
        setup.seed_config("azahar")
        self.assertEqual(CONFIG.read_bytes(), b"[mine]\nedited=true\n")
        self.assertFalse(BACKUP.exists())


if __name__ == "__main__":
    unittest.main()
