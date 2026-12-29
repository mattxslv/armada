#!/usr/bin/env python3
"""Games exec'd by the Python launchers must not inherit Python's ignored SIGPIPE/SIGXFSZ."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "system_files/usr/lib/armada"
LAUNCHERS = (LIB / "armada_appimage.py", ROOT / "system_files/usr/libexec/armada/armada-game-launch")


class SignalDefaultsTest(unittest.TestCase):
    def test_every_exec_goes_through_the_helper(self):
        for path in LAUNCHERS:
            text = path.read_text(encoding="utf-8")
            allowed = 1 if path.name == "armada_appimage.py" else 0  # the helper itself
            self.assertEqual(text.count("os.execv("), allowed, path.name)

    @unittest.skipUnless(sys.platform.startswith("linux"), "SIGPIPE is POSIX-only")
    def test_failed_exec_keeps_this_process_signals(self):
        sys.path.insert(0, str(LIB))
        import armada_appimage
        import signal
        before = signal.getsignal(signal.SIGPIPE)
        with self.assertRaises(OSError):
            armada_appimage.execv_default_signals("/nonexistent/armada-test", ["x"])
        self.assertEqual(signal.getsignal(signal.SIGPIPE), before)

    @unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc/self/status")
    def test_exec_target_sees_default_sigpipe(self):
        code = (f"import os, sys; sys.path.insert(0, {str(LIB)!r}); import armada_appimage;"
                "armada_appimage.execv_default_signals('/bin/sh', ['/bin/sh', '-c', 'grep SigIgn /proc/self/status'])")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
        ignored = int(re.search(r"SigIgn:\s*([0-9a-f]+)", out)[1], 16)
        for signum in (13, 25):  # SIGPIPE, SIGXFSZ
            self.assertFalse(ignored & (1 << (signum - 1)), f"signal {signum} still ignored")


if __name__ == "__main__":
    unittest.main()
