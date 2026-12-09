"""Testa o comando forçado `deploy/e2-ops.sh` com binários falsos: só as 4 operações passam."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "e2-ops.sh"
_FAKE = '#!/bin/sh\necho "$(basename "$0") $*" >> "$FAKE_LOG"\necho ok\n'


def _find_bash() -> str | None:
    """Prefere o bash do Git; `which` no Windows acha o launcher do WSL em System32, sem distro."""
    git_bash = Path("C:/Program Files/Git/bin/bash.exe")
    if git_bash.exists():
        return git_bash.as_posix()
    found = shutil.which("bash")
    return None if not found or "system32" in found.lower() else found


_BASH = _find_bash()


@unittest.skipUnless(_BASH, "bash indisponível (só o launcher do WSL em System32, se houver)")
class E2OpsTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.bin = Path(self._dir.name)
        self.log = self.bin / "calls.log"
        for name in ("systemctl", "journalctl", "free", "sudo", "sleep"):
            path = self.bin / name
            path.write_text(_FAKE, encoding="utf-8", newline="\n")
            path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def _run(self, original):
        env = {
            "PATH": f"{self.bin.as_posix()}:/usr/bin:/bin",
            "FAKE_LOG": self.log.as_posix(),
            "SSH_ORIGINAL_COMMAND": original,
        }
        result = subprocess.run(  # noqa: S603
            [_BASH, _SCRIPT.as_posix()],  # noqa: S607
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        calls = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        return result, calls

    def test_allowed_operations_call_only_the_worker_unit(self):
        for command in ("status", "logs", "memoria", "restart"):
            result, _ = self._run(command)
            self.assertEqual(result.returncode, 0, command)
        calls = self.log.read_text(encoding="utf-8")
        self.assertIn("systemctl is-active central-ia-gru-worker", calls)
        self.assertIn("journalctl -u central-ia-gru-worker -n 100 --no-pager", calls)
        self.assertIn("sudo systemctl restart central-ia-gru-worker", calls)

    def test_everything_else_is_refused_without_running_anything(self):
        for command in (
            "",
            "cat /etc/passwd",
            "status; id",
            "status && reboot",
            "restart central-ia-gateway",
            "$(id)",
            "logs\nid",
            "STATUS",
        ):
            result, calls = self._run(command)
            self.assertEqual(result.returncode, 2, repr(command))
            self.assertEqual(calls, "", repr(command))


if __name__ == "__main__":
    unittest.main()
