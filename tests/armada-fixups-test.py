import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader(
    "armada_fixups", str(ROOT / "system_files/usr/libexec/armada/armada-fixups")
)
spec = importlib.util.spec_from_loader(loader.name, loader)
fixups = importlib.util.module_from_spec(spec)
loader.exec_module(fixups)

FALLBACK = "# This is the fallback locale configuration provided by systemd.\n\nLANG=\"C.UTF-8\"\n"


class DefaultLocaleTest(unittest.TestCase):
    def migrate(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "locale.conf"
            conf.write_text(text)
            with patch.object(fixups, "LOCALE_CONF", conf):
                fixups.migrate_default_locale()
            return conf.read_text()

    def test_fallback_is_replaced(self):
        self.assertEqual(self.migrate(FALLBACK), "LANG=en_US.UTF-8\n")

    def test_chosen_language_is_kept(self):
        for text in ("LANG=C.UTF-8\n", "LANG=de_DE.UTF-8\n", FALLBACK + "LC_TIME=de_DE.UTF-8\n"):
            with self.subTest(text=text):
                self.assertEqual(self.migrate(text), text)


    def test_missing_locale_conf_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "locale.conf"
            with patch.object(fixups, "LOCALE_CONF", conf):
                fixups.migrate_default_locale()
            self.assertEqual(list(Path(tmp).iterdir()), [])


class CompatWildcardTest(unittest.TestCase):
    def test_planted_temp_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.vdf"
            config.write_text('"Steam" { "0" { } }\n')
            sentinel = root / "sentinel"
            sentinel.write_text("untouched")
            try:
                (root / ".config.vdf.armada-fixup").symlink_to(sentinel)
            except OSError:
                self.skipTest("symlinks unavailable")
            with patch.object(fixups, "STEAM_CONFIGS", (config,)), \
                    patch.object(fixups, "FIXUP_STATE_DIR", root / "state"), \
                    patch.object(fixups, "strip_compat_wildcard_block", lambda text: ('"Steam" { }\n', True)), \
                    patch.object(fixups.os, "fchown", lambda *a: None, create=True), \
                    patch.object(fixups.os, "fchmod", lambda *a: None, create=True):
                fixups.strip_compat_wildcard()
            self.assertEqual(sentinel.read_text(), "untouched")
            self.assertEqual(config.read_text(), '"Steam" { }\n')
            self.assertFalse((root / ".config.vdf.armada-fixup").exists())
            self.assertTrue((root / "state/compat-wildcard-stripped-v2").exists())


if __name__ == "__main__":
    unittest.main()
