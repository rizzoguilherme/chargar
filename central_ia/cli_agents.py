"""Descoberta e normalização de CLIs oficiais; ativação exige contenção comprovada."""

import json
import os
import shutil
import subprocess
import platform
from collections.abc import Callable
from pathlib import Path

from central_ia.adapters import AgentReply


class ProcessUnconfirmed(subprocess.TimeoutExpired):
    """Não foi possível comprovar término de toda a árvore de processos."""


class AgentUnavailable(ValueError):
    """Pré-condição de ativação ausente, com código operacional sem dados brutos."""

    def __init__(self, code: str) -> None:
        """Registra somente código fixado pela implementação."""
        super().__init__(code)
        self.code = code


class OutputLimitExceeded(ValueError):
    """Saída combinada do processo excedeu o limite permitido."""


def discover_commands() -> dict[str, tuple[str, ...]]:
    """Resolve executáveis nativos ou entrypoints npm conhecidos, sem executar shells."""
    commands = {}
    claude = shutil.which("claude.exe" if os.name == "nt" else "claude")
    if claude:
        commands["claude"] = (claude,)
    node = shutil.which("node.exe" if os.name == "nt" else "node")
    for name, package, fallback in [
        ("codex", "@openai/codex", "bin/codex.js"),
        ("gemini", "@google/gemini-cli", "bundle/gemini.js"),
    ]:
        shim = shutil.which(name + ".cmd" if os.name == "nt" else name)
        if node and shim:
            entry = Path(shim).parent / "node_modules" / package / fallback
            if entry.is_file():
                native = None
                if name == "codex" and os.name == "nt":
                    arch = "arm64" if platform.machine().lower() == "arm64" else "x64"
                    triple = "aarch64" if arch == "arm64" else "x86_64"
                    package = entry.parent.parent
                    vendors = [
                        package / "node_modules/@openai" / ("codex-win32-" + arch) / "vendor",
                        package.parent / ("codex-win32-" + arch) / "vendor",
                        package / "vendor",
                    ]
                    native = next(
                        (
                            root / (triple + "-pc-windows-msvc") / "bin/codex.exe"
                            for root in vendors
                            if (root / (triple + "-pc-windows-msvc") / "bin/codex.exe").is_file()
                        ),
                        None,
                    )
                commands[name] = (str(native),) if native else (node, str(entry))
    return commands


class CliAgent:
    """Adapta saídas; runner real fica desabilitado até validar contenção e políticas."""

    def __init__(
        self,
        name: str,
        command: tuple[str, ...],
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        """Recebe entrypoint do operador e transporte falso ou previamente contido."""
        if name not in {"codex", "claude", "gemini"}:
            raise ValueError("Agente inválido")
        self.name, self.command, self.runner = name, command, runner

    def _arguments(self) -> tuple[str, ...]:
        if self.name == "codex":
            return (
                *self.command,
                "-a",
                "never",
                "exec",
                "--json",
                "--sandbox",
                "read-only",
                "--ephemeral",
                "--ignore-user-config",
                "--strict-config",
                *[
                    item
                    for feature in (
                        "hooks",
                        "shell_tool",
                        "shell_snapshot",
                        "apps",
                        "plugins",
                        "remote_plugin",
                        "browser_use",
                        "browser_use_external",
                        "browser_use_full_cdp_access",
                        "in_app_browser",
                        "multi_agent",
                        "sleep_tool",
                        "skill_mcp_dependency_install",
                        "memories",
                        "view_image",
                        "image_generation",
                        "code_mode_host",
                        "code_mode",
                        "tool_suggest",
                    )
                    for item in ("--disable", feature)
                ],
                "-c",
                'web_search="disabled"',
                "-c",
                "mcp_servers={}",
                "-",
            )
        if self.name == "claude":
            return (
                *self.command,
                "--print",
                "--output-format",
                "json",
                "--safe-mode",
                "--tools",
                "",
                "--disallowedTools",
                "mcp__*",
                "--strict-mcp-config",
                "--mcp-config",
                '{"mcpServers":{}}',
                "--no-session-persistence",
                "--settings",
                '{"disableAllHooks":true}',
                "--setting-sources",
                "",
            )
        return (
            *self.command,
            "--prompt",
            "Responder somente ao contexto em stdin",
            "--output-format",
            "json",
            "--approval-mode",
            "plan",
            "--extensions",
            "none",
            "--allowed-mcp-server-names",
            "central-ia-no-mcp",
            "--policy",
            "responses-only.toml",
        )

    def invoke(self, prompt: str, timeout: float) -> AgentReply:
        """Não inicia CLI real sem transporte explicitamente validado pelo operador."""
        if self.runner is None:
            return AgentReply("unavailable", error_code="containment_unverified")
        if not 0 < timeout <= 300:
            return AgentReply("unknown", error_code="invalid_timeout")
        try:
            result = self.runner(self._arguments(), input=prompt, timeout=timeout, shell=False)
            if len(result.stdout.encode("utf-8")) > 262144:
                return AgentReply("unknown", error_code="output_limit")
            return self._normalize(result)
        except ProcessUnconfirmed:
            return AgentReply("unknown", error_code="process_unconfirmed", terminated=False)
        except AgentUnavailable as error:
            return AgentReply("unavailable", error_code=error.code)
        except OutputLimitExceeded:
            return AgentReply("unknown", error_code="output_limit")
        except subprocess.TimeoutExpired:
            return AgentReply("unknown", error_code="timeout")
        except FileNotFoundError:
            return AgentReply("unavailable", error_code="not_installed")
        except PermissionError:
            return AgentReply("permission_denied", error_code="permission_denied")
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            return AgentReply("unknown", error_code="invalid_response")

    def _normalize(self, result: subprocess.CompletedProcess[str]) -> AgentReply:
        session = None
        if self.name == "gemini" and result.returncode == 55:
            return AgentReply("permission_denied", error_code="workspace_untrusted")
        if self.name == "codex":
            events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
            if events and events[-1].get("type") == "turn.failed":
                # Sinal real observado no Codex 0.162.1: "usage limit" em turn.failed.
                if "usage limit" in str(events[-1].get("error", "")).lower():
                    return AgentReply("limited", error_code="usage_limit")
            if not events or events[-1].get("type") != "turn.completed":
                return AgentReply("unknown", error_code="incomplete_turn")
            texts = [
                event["item"]["text"]
                for event in events
                if event.get("type") == "item.completed"
                and event.get("item", {}).get("type") == "agent_message"
            ]
            session = next(
                (
                    event.get("thread_id")
                    for event in events
                    if event.get("type") == "thread.started"
                ),
                None,
            )
            text = texts[-1] if texts else None
        else:
            data = json.loads(result.stdout)
            # Fixture normalizada; não representa sinal comprovado de quota nativa.
            if data.get("error") == "permission_denied":
                return AgentReply("permission_denied", error_code="permission_denied")
            text = data.get("result" if self.name == "claude" else "response")
            session = data.get("session_id")
            if data.get("is_error") or data.get("error"):
                return AgentReply("unknown", error_code="cli_error")
        if result.returncode != 0 or not isinstance(text, str) or not text.strip():
            return AgentReply("unknown", error_code="empty_or_failed")
        return AgentReply("available", text, session if isinstance(session, str) else None)
