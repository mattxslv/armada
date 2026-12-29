#!/usr/bin/env python3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "system_files/usr/lib/armada"))
import armada_ssh_guard as guard


def fake_crypt(password, setting):
    return "$fake$" + password if setting.startswith("$fake$") else "mismatch"


class SshGuardTest(unittest.TestCase):
    def shadow(self, *lines):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "shadow"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(path)

    def test_default_password_is_detected_and_refused(self):
        path = self.shadow("root:!:20000::::::", "armada:$fake$armada:20000:0:99999:7:::")
        self.assertTrue(guard.default_password_active(path, fake_crypt))
        with self.assertRaisesRegex(RuntimeError, "run passwd"):
            guard.ensure_ssh_allowed(path, fake_crypt)

    def test_changed_locked_or_missing_password_is_allowed(self):
        for entry in ("armada:$fake$other:20000::::::", "armada:!$fake$armada:20000::::::",
                      "armada:*:20000::::::", "armada::20000::::::", "someone:$fake$armada:1::::::"):
            path = self.shadow(entry)
            self.assertFalse(guard.default_password_active(path, fake_crypt), entry)
            guard.ensure_ssh_allowed(path, fake_crypt)

    def test_unreadable_shadow_or_crypt_failure_does_not_block(self):
        self.assertFalse(guard.default_password_active("/nonexistent/shadow", fake_crypt))

        def broken(password, setting):
            raise OSError("no libcrypt")

        self.assertFalse(guard.default_password_active(self.shadow("armada:$fake$armada:1::::::"), broken))

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs the system libcrypt")
    def test_system_crypt_matches_a_real_hash(self):
        stored = guard.system_crypt("armada", "$6$armadatest$")
        if not stored or not stored.startswith("$6$"):
            self.skipTest("libcrypt has no SHA-512 support")
        path = self.shadow(f"armada:{stored}:20000::::::")
        self.assertTrue(guard.default_password_active(path))
        changed = guard.system_crypt("something-else", "$6$armadatest$")
        self.assertFalse(guard.default_password_active(self.shadow(f"armada:{changed}:20000::::::")))


if __name__ == "__main__":
    unittest.main()
