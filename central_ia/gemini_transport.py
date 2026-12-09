"""Gemini pessoal em modo resposta, com política deny-all e configuração controlada."""

import json
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from central_ia.claude_transport import _present
from central_ia.cli_agents import AgentUnavailable, CliAgent
from central_ia.windows_process import WindowsRunner
from central_ia.workspace import _plain

_AUTH = {"security": {"auth": {"selectedType": "oauth-personal"}}}
_POLICY = '[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n'
_SETTINGS = {
    **_AUTH,
    "hooksConfig": {"enabled": False},
    "skills": {"enabled": False},
    "mcp": {"allowed": ["central-ia-no-mcp"]},
    "tools": {"core": [], "discoveryCommand": "", "callCommand": ""},
    "telemetry": {"enabled": False, "logPrompts": False},
    "advanced": {"ignoreLocalEnv": True, "autoConfigureMemory": False},
    "context": {
        "fileName": "CENTRAL_IA_NO_NATIVE_CONTEXT.md",
        "loadMemoryFromIncludeDirectories": False,
    },
}


def preflight(user: Path, system_roots: tuple[Path, ...], cwd: Path) -> str | None:
    """Inspeciona configurações, nunca credenciais; recusa fontes não auditadas."""
    if any(_present(root) for root in system_roots):
        return "managed_policy_unverified"
    cwd = cwd.absolute()
    for root in (user, user.parent, *cwd.parents, cwd):
        candidates = (
            root / "policies",
            root / ".gemini/policies",
            root / ".env",
            root / ".gemini/.env",
            root / "CENTRAL_IA_NO_NATIVE_CONTEXT.md",
        )
        if any(_present(path) for path in candidates):
            return "user_configuration_unverified"
        workspace_settings = root / ".gemini/settings.json"
        if (
            root != cwd
            and workspace_settings != user / "settings.json"
            and _present(workspace_settings)
        ):
            return "user_configuration_unverified"
    workspace_settings = cwd / ".gemini/settings.json"
    if _present(workspace_settings) and not _matches(workspace_settings, _SETTINGS):
        return "user_configuration_unverified"
    path = user / "settings.json"
    if not _present(path):
        return "login_required"
    return None if _matches(path, _AUTH) else "user_configuration_unverified"


def _matches(path: Path, expected: dict[str, object]) -> bool:
    _plain(path)
    with path.open("rb") as stream:
        raw = stream.read(4097)
    try:
        return len(raw) <= 4096 and json.loads(raw) == expected
    except (ValueError, TypeError):
        return False


def configuration_status(cwd: Path) -> str | None:
    """Mantém políticas Windows existentes com precedência; não tenta sobrepô-las."""
    if os.name != "nt":
        return "windows_required"
    roots = {
        Path("C:/ProgramData/gemini-cli"),
        Path(os.environ.get("ProgramData", "C:/ProgramData")) / "gemini-cli",
    }
    return preflight(Path.home() / ".gemini", tuple(roots), cwd)


class GeminiRunner:
    """Usa a CLI oficial e seu OAuth; não lê nem copia arquivos de tokens."""

    def __init__(
        self,
        command: tuple[str, ...],
        cwd: Path,
        *,
        policy_check: Callable[[], str | None] | None = None,
        process_factory: Callable[..., object] = WindowsRunner,
    ) -> None:
        """Configura somente comando fixo, pré-voo e transporte contido."""
        self.command, self.cwd = command, cwd
        self.policy_check = policy_check or (lambda: configuration_status(cwd))
        self.process_factory = process_factory

    def __call__(
        self, command: tuple[str, ...], *, input: str, timeout: float, shell: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Confirma configuração, versão e ausência de uso de ferramentas por chamada."""
        expected = CliAgent("gemini", self.command)._arguments()
        if command != expected or shell is not False or not 0 < timeout <= 300:
            raise ValueError("invalid_gemini_command")
        reason = self.policy_check()
        if reason:
            raise AgentUnavailable(reason)
        settings = self.cwd / ".gemini/settings.json"
        policy = self.cwd / "responses-only.toml"
        for path in (settings, policy):
            _plain(path)
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps(_SETTINGS), encoding="utf-8")
        policy.write_text(_POLICY, encoding="utf-8")
        deadline = time.monotonic() + timeout

        def invoke(args: tuple[str, ...], prompt: str = "") -> object:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("cli", timeout)
            return self.process_factory(args, self.cwd)(
                args, input=prompt, timeout=min(remaining, 300 if prompt else 30), shell=False
            )

        version = invoke((*self.command, "--version"))
        if version.returncode or version.stdout.strip() != "0.64.0":
            raise AgentUnavailable("unsupported_cli_version")
        reason = self.policy_check()
        if reason:
            raise AgentUnavailable(reason)
        result = invoke(expected, input)
        if result.returncode == 41:
            raise AgentUnavailable("login_required")
        reason = self.policy_check()
        if reason:
            raise AgentUnavailable(reason)
        if result.returncode == 0:
            data = json.loads(result.stdout)
            if data.get("stats", {}).get("tools", {}).get("totalCalls") != 0:
                raise PermissionError("unexpected_tool_calls")
        return result
