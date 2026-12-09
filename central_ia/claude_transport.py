"""Ativação do Claude pessoal em modo resposta, após inventário de políticas."""

import json
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from central_ia.cli_agents import AgentUnavailable, CliAgent
from central_ia.windows_process import WindowsRunner


def _present(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def managed_policy_present() -> bool:
    """Inspeciona apenas presença de fontes oficiais, sem ler tokens ou seus valores."""
    if os.name != "nt":
        return True
    import winreg

    roots = {
        Path("C:/Program Files/ClaudeCode"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ClaudeCode",
    }
    files = [
        root / name
        for root in roots
        for name in ("managed-settings.json", "managed-settings.d", "managed-mcp.json")
    ]
    files.append(Path.home() / ".claude/remote-settings.json")
    if any(_present(path) for path in files):
        return True
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                    hive, r"SOFTWARE\Policies\ClaudeCode", 0, winreg.KEY_READ | view
                ):
                    return True
            except FileNotFoundError:
                continue
    return False


class ClaudeRunner:
    """Admite assinatura pessoal e comando fixo; organizações exigem auditoria própria."""

    def __init__(
        self,
        command: tuple[str, ...],
        cwd: Path,
        *,
        policy_check: Callable[[], bool] = managed_policy_present,
        process_factory: Callable[..., object] = WindowsRunner,
    ) -> None:
        """Injeta apenas as fronteiras de política e processo para testes sem modelo."""
        self.command, self.cwd = command, cwd
        self.policy_check, self.process_factory = policy_check, process_factory

    def __call__(
        self, command: tuple[str, ...], *, input: str, timeout: float, shell: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Revalida versão, política e login oficial antes de cada chamada de modelo."""
        expected = CliAgent("claude", self.command)._arguments()
        if command != expected or shell is not False or not 0 < timeout <= 300:
            raise ValueError("invalid_claude_command")
        if self.policy_check():
            raise AgentUnavailable("managed_policy_unverified")
        deadline = time.monotonic() + timeout

        def invoke(args: tuple[str, ...], prompt: str = "", cap: float = 30) -> object:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("cli", timeout)
            return self.process_factory(args, self.cwd)(
                args, input=prompt, timeout=min(remaining, cap), shell=False
            )

        version = invoke((*self.command, "--version"))
        if version.returncode or version.stdout.strip() != "2.1.300 (Claude Code)":
            raise AgentUnavailable("unsupported_cli_version")
        auth = invoke((*self.command, "--safe-mode", "auth", "status", "--json"))
        try:
            status = json.loads(auth.stdout)
        except (ValueError, TypeError):
            raise AgentUnavailable("auth_status_unknown") from None
        if not isinstance(status, dict) or auth.returncode or status.get("loggedIn") is not True:
            raise AgentUnavailable("login_required")
        if (
            status.get("authMethod") != "claude.ai"
            or status.get("apiProvider") != "firstParty"
            or status.get("subscriptionType") not in {"pro", "max"}
        ):
            raise AgentUnavailable("personal_subscription_required")
        # Pro/Max pessoal não recebe políticas remotas de Team/Enterprise. Se existir cache
        # ou política local, não tentar sobrescrevê-la por flags de menor precedência.
        if self.policy_check():
            raise AgentUnavailable("managed_policy_unverified")
        result = invoke(expected, input, 300)
        if self.policy_check():
            raise AgentUnavailable("managed_policy_changed")
        return result
