"""Tests for the local Graphify post-commit hook."""

from __future__ import annotations

import subprocess
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from scripts.graphify_post_commit import copy_tracked_sources, get_tracked_files, main, run_build
from scripts.install_graphify_hook import install_hook


def git(repo: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    """Run a fixed Git command in a temporary test repository."""
    executable = shutil.which("git")
    if executable is None:
        raise FileNotFoundError("Git executable is unavailable")
    return subprocess.run(  # noqa: S603 -- resolved Git executable and test-controlled args.
        [executable, *arguments], cwd=repo, check=True, capture_output=True, shell=False
    )


class GraphifyHookTests(unittest.TestCase):
    """Check tracked-source selection and safe hook installation."""

    def test_snapshot_contains_only_tracked_graphify_inputs(self) -> None:
        """Copy tracked Python and Markdown while excluding operator files."""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repo = root / "repo"
            repo.mkdir()
            (repo / "central_ia").mkdir()
            (repo / "tests").mkdir()
            (repo / "docs").mkdir()
            (repo / "bench-local").mkdir()
            (repo / "var").mkdir()
            (repo / ".graphifyignore").write_text(
                "*\n!central_ia/\n!central_ia/*.py\n", encoding="utf-8"
            )
            (repo / ".gitignore").write_text("", encoding="utf-8")
            (repo / "central_ia" / "kept.py").write_text("def kept(): pass\n", encoding="utf-8")
            (repo / "central_ia" / "tracked with space.py").write_text(
                "def named(): pass\n", encoding="utf-8"
            )
            (repo / "docs" / "graphify.md").write_text("# Graphify\n", encoding="utf-8")
            (repo / "central_ia" / "whatsapp.py").write_text(
                "def private(): pass\n", encoding="utf-8"
            )
            (repo / "tests" / "test_whatsapp.py").write_text(
                "def test_private(): pass\n", encoding="utf-8"
            )
            (repo / "bench-local" / "sample.py").write_text(
                "def benchmark(): pass\n", encoding="utf-8"
            )
            (repo / "var" / "sample.py").write_text("def local_data(): pass\n", encoding="utf-8")
            git(repo, "init", "--quiet")
            git(
                repo,
                "add",
                ".graphifyignore",
                ".gitignore",
                "central_ia/kept.py",
                "central_ia/tracked with space.py",
                "docs/graphify.md",
            )

            tracked = get_tracked_files(repo)
            snapshot = root / "snapshot"
            copy_tracked_sources(repo, snapshot, tracked)

            self.assertTrue((snapshot / "central_ia" / "kept.py").is_file())
            self.assertTrue((snapshot / "central_ia" / "tracked with space.py").is_file())
            self.assertTrue((snapshot / "docs" / "graphify.md").is_file())
            self.assertTrue((snapshot / ".graphifyignore").is_file())
            self.assertFalse((snapshot / "central_ia" / "whatsapp.py").exists())
            self.assertFalse((snapshot / "tests" / "test_whatsapp.py").exists())
            self.assertFalse((snapshot / "bench-local" / "sample.py").exists())
            self.assertFalse((snapshot / "var" / "sample.py").exists())

    def test_hook_always_returns_success_if_worker_cannot_start(self) -> None:
        """Keep Git commits successful when detached worker startup fails."""
        with (
            patch("scripts.graphify_post_commit._repo_root", return_value=Path.cwd()),
            patch("scripts.graphify_post_commit.launch_worker", side_effect=OSError),
            patch("scripts.graphify_post_commit._log_event"),
        ):
            self.assertEqual(main([]), 0)

    def test_graphify_failure_is_logged_without_raising(self) -> None:
        """Record a failed rebuild locally without propagating it to Git."""
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = Path(temp_dir)
            (repo / "tracked.py").write_text("def tracked(): pass\n", encoding="utf-8")
            git(repo, "init", "--quiet")
            git(repo, "add", "tracked.py")

            with patch("scripts.graphify_post_commit.find_graphify", return_value=sys.executable):
                run_build(repo)

            log = (repo / ".central-ia" / "graphify-post-commit.log").read_text(encoding="utf-8")
            self.assertIn("status=error exit_code=2", log)

    def test_installer_puts_block_before_commands_without_shebang(self) -> None:
        """Run the Graphify block before an existing hook that has no shebang."""
        with tempfile.TemporaryDirectory() as temp_dir:
            hook = Path(temp_dir) / "hooks" / "post-commit"
            hook.parent.mkdir()
            hook.write_text("exit 0\n", encoding="utf-8")

            install_hook(hook)

            content = hook.read_text(encoding="utf-8")
            self.assertLess(
                content.index("central-ia graphify post-commit"), content.index("exit 0")
            )

    def test_installer_keeps_shebang_without_final_newline(self) -> None:
        """Keep an existing shebang as the first line even without a newline."""
        with tempfile.TemporaryDirectory() as temp_dir:
            hook = Path(temp_dir) / "hooks" / "post-commit"
            hook.parent.mkdir()
            hook.write_text("#!/bin/sh", encoding="utf-8")

            install_hook(hook)

            self.assertTrue(hook.read_text(encoding="utf-8").startswith("#!/bin/sh\n"))

    def test_installer_preserves_hook_and_is_idempotent(self) -> None:
        """Insert the hook before existing commands and make repeat installs stable."""
        with tempfile.TemporaryDirectory() as temp_dir:
            hook = Path(temp_dir) / "hooks" / "post-commit"
            hook.parent.mkdir()
            hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            install_hook(hook)
            first_install = hook.read_bytes()
            install_hook(hook)

            self.assertEqual(hook.read_bytes(), first_install)
            content = first_install.decode("utf-8")
            self.assertTrue(content.startswith("#!/bin/sh"))
            self.assertIn("central-ia graphify post-commit", content)
            self.assertLess(
                content.index("central-ia graphify post-commit"), content.index("exit 0")
            )


if __name__ == "__main__":
    unittest.main()
