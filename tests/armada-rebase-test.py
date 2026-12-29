#!/usr/bin/env python3
import builtins
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "system_files/usr/bin/armada-rebase"
STATE = "/var/lib/armada/update-channel"


def status(image="ghcr.io/armada-os/armada:beta"):
    return json.dumps({"status": {"booted": {"image": {"image": {"image": image}}}, "staged": None}}).encode()


class Exec(Exception):
    pass


class RebaseTest(unittest.TestCase):
    def run_script(self, args, status_result=None, switch_rc=0, state=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state_path = Path(tmp.name) / "update-channel"
        if state is not None:
            state_path.write_text(state + "\n", encoding="utf-8")
        calls = []
        real_open = builtins.open

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if cmd[:2] == ["bootc", "status"]:
                if isinstance(status_result, Exception):
                    raise status_result
                return status_result or subprocess.CompletedProcess(cmd, 0, status(), b"")
            return subprocess.CompletedProcess(cmd, switch_rc)

        def fake_open(path, *a, **k):
            return real_open(state_path if str(path) == STATE else path, *a, **k)

        def fake_execv(path, argv):
            calls.append(list(argv))
            raise Exec()

        out = io.StringIO()
        code = 0
        with mock.patch.object(sys, "argv", ["armada-rebase", *args]), \
                mock.patch.object(os, "getuid", lambda: 0, create=True), \
                mock.patch.object(subprocess, "run", fake_run), \
                mock.patch.object(os, "execv", fake_execv), \
                mock.patch.object(os, "makedirs", lambda *a, **k: None), \
                mock.patch.object(builtins, "open", fake_open), redirect_stdout(out):
            try:
                runpy.run_path(str(SCRIPT), run_name="__main__")
            except SystemExit as e:
                code = e.code or 0
            except Exec:
                code = "exec"
        written = state_path.read_text(encoding="utf-8").strip() if state_path.exists() else None
        return code, calls, written, out.getvalue()

    def test_status_spawn_failure_exits_cleanly(self):
        code, _, _, out = self.run_script(["testing"], status_result=OSError("no bootc"))
        self.assertEqual(code, 1)
        self.assertIn("failed to run", out)

    def test_status_warning_on_stderr_is_not_fatal(self):
        warn = subprocess.CompletedProcess(["bootc"], 0, status(), b"warning: something\n")
        code, calls, written, _ = self.run_script(["testing"], status_result=warn)
        self.assertEqual(code, 0)
        self.assertIn(["/usr/bin/bootc", "switch", "ghcr.io/armada-os/armada:testing"], calls)
        self.assertEqual(written, "testing")

    def test_status_failure_exits_with_bootc_code(self):
        failed = subprocess.CompletedProcess(["bootc"], 3, b"", b"error\n")
        code, calls, _, _ = self.run_script(["testing"], status_result=failed)
        self.assertEqual(code, 3)
        self.assertEqual(len(calls), 1)

    def test_channel_switch_records_channel(self):
        code, _, written, _ = self.run_script(["testing"], state="beta")
        self.assertEqual(code, 0)
        self.assertEqual(written, "testing")

    def test_failed_switch_keeps_recorded_channel(self):
        code, _, written, _ = self.run_script(["testing"], switch_rc=1, state="beta")
        self.assertEqual(code, 1)
        self.assertEqual(written, "beta")

    def test_pr_and_fork_targets_leave_channel_alone(self):
        for target in ("pr-955", "someone:testing"):
            code, calls, written, _ = self.run_script([target], state="beta")
            self.assertEqual(code, 0)
            self.assertEqual(written, "beta", target)
        self.assertIn(["/usr/bin/bootc", "switch", "ghcr.io/someone/armada:testing"], calls)

    def test_non_channel_tag_leaves_channel_alone(self):
        code, _, written, _ = self.run_script(["20261228.681b46a"], state="beta")
        self.assertEqual(code, 0)
        self.assertEqual(written, "beta")

    def test_reboot_happens_only_after_successful_switch(self):
        code, calls, written, _ = self.run_script(["stable", "-r"])
        self.assertEqual(code, "exec")
        self.assertEqual(calls[-1], ["/usr/bin/systemctl", "reboot"])
        self.assertNotIn("--apply", calls[1])
        self.assertEqual(written, "stable")
        code, calls, _, _ = self.run_script(["stable", "-r"], switch_rc=1)
        self.assertEqual(code, 1)
        self.assertNotIn(["/usr/bin/systemctl", "reboot"], calls)


if __name__ == "__main__":
    unittest.main()
