"""Run a detached, AST-only Graphify rebuild after a successful commit."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Sequence

_LOG_RELATIVE_PATH = Path(".central-ia") / "graphify-post-commit.log"
_SOURCE_SUFFIXES = {".py", ".md"}
_GIT_CONFIG_NAMES = {".gitignore", ".graphifyignore"}
_LOGGER_NAME = "central_ia.graphify_post_commit"


def _run_git(repo_root: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    """Run fixed Git subcommands without a shell using a resolved executable path."""
    git_executable = shutil.which("git")
    if git_executable is None:
        raise FileNotFoundError("Git executable is unavailable")
    return subprocess.run(  # noqa: S603 -- executable is resolved; arguments are internal constants.
        [git_executable, *arguments],
        cwd=repo_root,
        check=True,
        capture_output=True,
        shell=False,
    )


def get_tracked_files(repo_root: Path) -> list[str]:
    """Return the NUL-delimited paths currently tracked by Git."""
    result = _run_git(repo_root, "ls-files", "-z")
    return [os.fsdecode(path) for path in result.stdout.split(b"\0") if path]


def copy_tracked_sources(repo_root: Path, snapshot_root: Path, tracked_files: Sequence[str]) -> int:
    """Copy tracked Python, Markdown, and ignore files into a clean snapshot."""
    resolved_root = repo_root.resolve()
    snapshot_root.mkdir(parents=True, exist_ok=True)
    copied = 0
    for tracked_file in tracked_files:
        relative = PurePosixPath(tracked_file)
        if relative.is_absolute() or ".." in relative.parts:
            continue
        if not relative.parts:
            continue
        source = repo_root.joinpath(*relative.parts)
        if source.is_symlink():
            continue
        try:
            resolved_source = source.resolve(strict=True)
        except OSError:
            continue
        if not resolved_source.is_relative_to(resolved_root) or not resolved_source.is_file():
            continue
        if (
            resolved_source.suffix.lower() not in _SOURCE_SUFFIXES
            and resolved_source.name not in _GIT_CONFIG_NAMES
        ):
            continue
        destination = snapshot_root.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolved_source, destination)
        copied += 1
    return copied


def find_graphify(repo_root: Path) -> str | None:
    """Find the repository-local Graphify CLI."""
    candidates = (
        repo_root / ".central-ia" / "venvs" / "graphify" / "Scripts" / "graphify.exe",
        repo_root / ".central-ia" / "venvs" / "graphify" / "bin" / "graphify",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    return None


def _commit_id(repo_root: Path) -> str:
    """Return the current short commit id, or a safe placeholder."""
    try:
        result = _run_git(repo_root, "rev-parse", "--short", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return os.fsdecode(result.stdout).strip() or "unknown"


def _log_event(log_path: Path, commit: str, status: str, detail: str = "") -> None:
    """Append one local status record without logging source contents."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    try:
        logger.info("commit=%s status=%s%s", commit, status, detail)
    finally:
        logger.removeHandler(handler)
        handler.close()


def run_build(repo_root: Path) -> None:
    """Rebuild the local graph from tracked Python and Markdown only."""
    state_dir = repo_root / ".central-ia"
    log_path = repo_root / _LOG_RELATIVE_PATH
    commit = _commit_id(repo_root)
    try:
        _log_event(log_path, commit, "started")
        graphify = find_graphify(repo_root)
        if graphify is None:
            _log_event(log_path, commit, "skipped", " reason=graphify-not-found")
            return
        state_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="graphify-ast-", dir=state_dir) as temporary:
            snapshot = Path(temporary) / "source"
            tracked_files = get_tracked_files(repo_root)
            copy_tracked_sources(repo_root, snapshot, tracked_files)
            environment = os.environ.copy()
            environment["GRAPHIFY_BACKEND"] = "none"
            environment["GRAPHIFY_OUT"] = "graphify-out"
            environment["PYTHONUTF8"] = "1"
            environment["PYTHONHASHSEED"] = "0"
            for name in (
                "GEMINI_API_KEY",
                "GOOGLE_API_KEY",
                "OPENAI_API_KEY",
                "ANTHROPIC_API_KEY",
                "DEEPSEEK_API_KEY",
                "KIMI_API_KEY",
            ):
                environment.pop(name, None)
            result = subprocess.run(  # noqa: S603 -- Graphify is pinned to the local venv; argv is fixed.
                [
                    graphify,
                    "extract",
                    str(snapshot),
                    "--code-only",
                    "--force",
                    "--max-workers",
                    "1",
                    "--out",
                    str(repo_root),
                ],
                cwd=repo_root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=600,
                shell=False,
            )
        graph_path = repo_root / "graphify-out" / "graph.json"
        if result.returncode == 0 and graph_path.is_file():
            _log_event(log_path, commit, "ok", f" graph_bytes={graph_path.stat().st_size}")
        else:
            _log_event(log_path, commit, "error", f" exit_code={result.returncode}")
    except Exception as error:
        try:
            _log_event(log_path, commit, "error", f" error_type={type(error).__name__}")
        except OSError:
            return


def _repo_root(cwd: Path) -> Path:
    """Resolve the current Git worktree root."""
    result = _run_git(cwd, "rev-parse", "--show-toplevel")
    return Path(os.fsdecode(result.stdout).strip()).resolve()


def launch_worker(repo_root: Path) -> None:
    """Start the rebuild in a detached process so the commit hook returns fast."""
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(repo_root)]
    options: dict[str, int | bool] = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
    else:
        options["start_new_session"] = True
    command[0] = str(Path(sys.executable).resolve())
    subprocess.Popen(  # noqa: S603 -- sys.executable and script path are resolved locally.
        command,
        cwd=repo_root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        shell=False,
        **options,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the detached worker and always return success to Git."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(arguments) == 2 and arguments[0] == "--worker":
            run_build(Path(arguments[1]).resolve())
        else:
            launch_worker(_repo_root(Path.cwd()))
    except Exception as error:
        root = (
            Path(arguments[1]).resolve()
            if len(arguments) == 2 and arguments[0] == "--worker"
            else Path.cwd()
        )
        try:
            _log_event(
                root / _LOG_RELATIVE_PATH,
                _commit_id(root),
                "error",
                f" error_type={type(error).__name__}",
            )
        except OSError:
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
