"""Codex nativo em modo resposta com ferramentas e hooks desativados por flags oficiais."""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from central_ia.claude_transport import _present
from central_ia.cli_agents import AgentUnavailable, CliAgent
from central_ia.windows_process import WindowsRunner


def managed_policy_present() -> bool:
    """Não tentar sobrepor fontes gerenciadas ou configuração de projeto não auditada."""
    roots = {
        Path("C:/ProgramData/OpenAI/Codex"),
        Path(os.environ.get("ProgramData", "C:/ProgramData")) / "OpenAI/Codex",
    }
    files = [
        root / name
        for root in roots
        for name in ("config.toml", "requirements.toml", "managed_config.toml")
    ]
    files.extend(
        [
            Path.home() / ".codex/managed_config.toml",
            Path(__file__).resolve().parents[1] / ".codex/config.toml",
        ]
    )
    return os.name != "nt" or any(_present(path) for path in files)


class CodexRunner:
    """Aceita apenas executável nativo validado e login oficial via ChatGPT."""

    def __init__(
        self,
        command: tuple[str, ...],
        cwd: Path,
        *,
        policy_check: Callable[[], bool] = managed_policy_present,
        process_factory: Callable[..., object] = WindowsRunner,
    ) -> None:
        """Configura transportes de pré-voo e modelo sem expor saídas de autenticação."""
        self.command, self.cwd = command, cwd
        self.policy_check, self.process_factory = policy_check, process_factory

    def __call__(
        self, command: tuple[str, ...], *, input: str, timeout: float, shell: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Cada chamada revalida versão e método; a sandbox nativa continua read-only."""
        expected = CliAgent("codex", self.command)._arguments()
        if (
            command != expected
            or shell is not False
            or not 0 < timeout <= 300
            or len(self.command) != 1
        ):
            raise ValueError("invalid_codex_command")
        if self.policy_check():
            raise AgentUnavailable("managed_policy_unverified")
        deadline = time.monotonic() + timeout

        def invoke(args: tuple[str, ...], prompt: str = "", auth: bool = False) -> object:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("cli", timeout)
            return self.process_factory(args, self.cwd, capture_stderr=auth)(
                args,
                input=prompt,
                timeout=min(remaining, 30 if auth or not prompt else 300),
                shell=False,
            )

        version = invoke((*self.command, "--version"))
        if version.returncode or version.stdout.strip() != "codex-cli 0.162.1":
            raise AgentUnavailable("unsupported_cli_version")
        auth = invoke((*self.command, "login", "status"), auth=True)
        if (
            auth.returncode
            or "Logged in using ChatGPT" not in (auth.stdout + "\n" + auth.stderr).splitlines()
        ):
            raise AgentUnavailable("chatgpt_login_required")
        if self.policy_check():
            raise AgentUnavailable("managed_policy_unverified")
        result = invoke(expected, input)
        if self.policy_check():
            raise AgentUnavailable("managed_policy_changed")
        return result
