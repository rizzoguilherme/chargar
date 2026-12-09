"""Install the minimal project-local Graphify post-commit hook."""

from __future__ import annotations

import logging
import os
import stat
import shutil
import subprocess
import tempfile
from pathlib import Path

_START_MARKER = "# >>> central-ia graphify post-commit >>>"
_END_MARKER = "# <<< central-ia graphify post-commit <<<"
_LOGGER = logging.getLogger(__name__)


def _hook_block(newline: str) -> str:
    """Return the shell block that invokes the versioned hook script."""
    lines = (
        _START_MARKER,
        "_repo_root=$(git rev-parse --show-toplevel 2>/dev/null) || _repo_root=",
        'if [ -n "$_repo_root" ]; then',
        '  python "$_repo_root/scripts/graphify_post_commit.py" >/dev/null 2>&1 || :',
        "fi",
        "unset _repo_root",
        _END_MARKER,
    )
    return newline.join(lines) + newline


def install_hook(hook_path: Path) -> None:
    """Insert or replace the marked block while preserving other hook commands."""
    if hook_path.is_symlink():
        raise ValueError("Refusing to replace a symbolic-link hook")
    exists = hook_path.exists()
    original_bytes = hook_path.read_bytes() if exists else b"#!/bin/sh\n"
    original = original_bytes.decode("utf-8")
    newline = "\r\n" if "\r\n" in original else "\n"
    block = _hook_block(newline)
    start_count = original.count(_START_MARKER)
    end_count = original.count(_END_MARKER)
    if start_count or end_count:
        if start_count != 1 or end_count != 1:
            raise ValueError("The existing Graphify hook markers are malformed")
        start = original.index(_START_MARKER)
        end_marker = original.index(_END_MARKER, start) + len(_END_MARKER)
        endline = original.find("\n", end_marker)
        end = len(original) if endline < 0 else endline + 1
        updated = original[:start] + block + original[end:]
    elif original.startswith("#!"):
        first_line_end = original.find("\n")
        if first_line_end >= 0:
            insertion = first_line_end + 1
            updated = original[:insertion] + block + original[insertion:]
        else:
            updated = original + newline + block
    else:
        updated = block + original
    if updated.encode("utf-8") == original_bytes:
        return
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(hook_path.stat().st_mode) if exists else 0o755
    with tempfile.NamedTemporaryFile(
        dir=hook_path.parent, prefix="post-commit-", delete=False
    ) as temporary:
        temporary.write(updated.encode("utf-8"))
        temporary_path = Path(temporary.name)
    try:
        os.replace(temporary_path, hook_path)
        hook_path.chmod(mode | 0o111)
    finally:
        temporary_path.unlink(missing_ok=True)


def _git_output(repo_root: Path, *arguments: str) -> str:
    """Run Git without a shell and return one UTF-8 path or value."""
    git_executable = shutil.which("git")
    if git_executable is None:
        raise FileNotFoundError("Git executable is unavailable")
    result = subprocess.run(  # noqa: S603 -- executable is resolved; arguments are internal constants.
        [git_executable, *arguments],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=False,
    )
    return result.stdout.strip()


def install_from_repository() -> Path:
    """Install only from a regular checkout, never from a linked worktree."""
    cwd = Path.cwd()
    repo_root = Path(_git_output(cwd, "rev-parse", "--show-toplevel")).resolve()
    git_dir = Path(_git_output(repo_root, "rev-parse", "--absolute-git-dir")).resolve()
    common_value = Path(_git_output(repo_root, "rev-parse", "--git-common-dir"))
    common_dir = (
        common_value if common_value.is_absolute() else repo_root / common_value
    ).resolve()
    if git_dir != common_dir:
        raise RuntimeError("Run the installer from the principal checkout, not a linked worktree")
    hook_value = Path(_git_output(repo_root, "rev-parse", "--git-path", "hooks/post-commit"))
    hook_path = (hook_value if hook_value.is_absolute() else repo_root / hook_value).resolve()
    install_hook(hook_path)
    return hook_path


def main() -> int:
    """Install the hook and report only a concise local status."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        install_from_repository()
    except (OSError, RuntimeError, UnicodeError, subprocess.SubprocessError, ValueError) as error:
        _LOGGER.error("Graphify hook installation failed (%s)", type(error).__name__)
        return 1
    _LOGGER.info("Graphify post-commit hook installed or already current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
