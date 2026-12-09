"""Política local da ponte: terminais, pastas e argv fechados; nenhuma criação ou shell."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from central_ia.claude_usage import read_coordinator_turns
from central_ia.maestri_wire import FORBIDDEN, OFF, WireClient, WireError, load_wire

APPROVE_UNAVAILABLE = (
    "aprovação remota indisponível: o Wire não identifica o prompt; aprove no Maestri"
)
_OPTIONS = {
    "claude": {"--permission-mode": {"default", "plan", "acceptEdits"}},
    "codex": {
        "--sandbox": {"read-only", "workspace-write"},
        "--ask-for-approval": {"untrusted", "on-request"},
    },
    "agy": {"--mode": {"plan"}},
}


def _argv(command: object) -> list[str]:
    """Aceita somente CLI conhecido com modos explícitos e sem sintaxe de shell."""
    if (
        not isinstance(command, str)
        or not command.isascii()
        or re.search(r"[;&|<>`$\x00-\x08\x0a-\x1f\x7f]|dangerously|--yolo|bypass", command, re.I)
    ):
        raise WireError("comando do terminal recusado")
    # A gramática fechada não admite quoting/escapes: shlex é POSIX, o host é Windows.
    args = command.split()
    if not args or args[0] not in _OPTIONS or len(args) % 2 != 1:
        raise WireError("comando do terminal recusado")
    options = _OPTIONS[args[0]]
    seen = set()
    for flag, value in zip(args[1::2], args[2::2], strict=True):
        if flag in seen:
            raise WireError("comando do terminal recusado")
        seen.add(flag)
        if flag in {"--model", "--effort"}:
            valid = (
                value in {"low", "medium", "high"}
                if flag == "--effort"
                else bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}", value))
            )
        else:
            valid = value in options.get(flag, set())
        if not valid:
            raise WireError("comando do terminal recusado")
    if not set(options).issubset(seen):
        raise WireError("modo de permissão explícito obrigatório")
    return args


def _canonical(value: object) -> Path:
    """Resolve pasta local existente sem symlink/junction em nenhum componente."""
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise WireError("pasta do terminal recusada")
    path = Path(value)
    for part in (path, *path.parents):
        if (
            part.is_symlink()
            or getattr(part.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise WireError("pasta do terminal recusada")
    resolved = path.resolve(strict=True)
    if not resolved.is_dir():
        raise WireError("pasta do terminal recusada")
    return resolved


def _id(value: object) -> str:
    """Valida UUID sem reformatação dos ids Wire."""
    if not isinstance(value, str):
        raise WireError("metadados Wire inválidos")
    try:
        uuid.UUID(value)
    except ValueError:
        raise WireError("metadados Wire inválidos") from None
    return value


def _permission_preview(preview: Any) -> str:
    """Texto do pedido de permissão aberto no terminal, lido do `preview`; vazio se não houver.

    O Maestri nem sempre marca o item como `pendingPrompt` (Claude Code em modo padrão aparece como
    terminal `idle`); a tela, porém, mostra "Do you want to proceed?" com as opções numeradas.
    """
    if not isinstance(preview, list) or len(preview) > 200:
        return ""
    lines = [line for line in preview if isinstance(line, str)]
    text = "\n".join(lines)
    asks = "Do you want to proceed?" in text or "requires approval" in text
    options = any(
        line.strip().lstrip("❯ ").startswith(("1. Yes", "4. No", "2. No")) for line in lines
    )
    return text[-1500:] if asks and options else ""


class WireSessions:
    """Ações limitadas por configuração local; revalida tudo antes de cada mutação."""

    def __init__(
        self,
        client: WireClient | None,
        names: Path = Path(".env/maestri-sessoes.txt"),
        roots: Path = Path(".env/maestri-pastas.txt"),
        commands: Path = Path(".env/maestri-comandos.json"),
        transcripts: Path = Path(".env/maestri-transcritos.json"),
        projects_root: Path | None = None,
    ) -> None:
        """Arquivos só no PC; nomes e caminhos nunca vêm do conteúdo do agente."""
        self._client, self._names, self._roots, self._commands = client, names, roots, commands
        self.transcripts = transcripts
        self.projects_root = projects_root or Path.home() / ".claude/projects"

    def names(self) -> list[str]:
        """Lista pequena de nomes exatos configurados pelo operador."""
        try:
            values = self._names.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        if len(values) > 32 or any(len(name) > 100 or not name.strip() for name in values):
            raise WireError("lista de terminais inválida")
        return list(dict.fromkeys(name.strip() for name in values))

    def _info(self) -> dict[str, Any]:
        if self._client is None:
            raise WireError(OFF)
        info = self._client.request("GET", "/api/info")
        if info.get("protocolVersion") != 1 or not {"feedSnapshots", "terminalChat"}.issubset(
            info.get("capabilities", [])
        ):
            raise WireError("versão ou capacidades Wire incompatíveis")
        return info

    def _terminal(self, name: str) -> tuple[dict[str, Any], dict[str, Any], str]:
        if name not in self.names():
            raise WireError("terminal fora da lista permitida")
        matches = []
        for workspace in self._client.request("GET", "/api/workspaces").get("workspaces", []):
            ws = _id(workspace.get("id"))
            try:
                items = self._client.request("GET", f"/api/workspaces/{ws}/feed").get("items", [])
            except WireError as error:
                if str(error) == FORBIDDEN:  # workspace que o Wire não abre a este dispositivo
                    continue
                raise
            for item in items:
                card = item.get("terminal", {})
                if card.get("name") == name:
                    asked = _permission_preview(card.get("preview"))
                    matches.append(
                        (
                            card,
                            item.get("prompt") or asked or "",
                            item.get("kind") == "pendingPrompt",
                        )
                    )
        if len(matches) != 1:
            raise WireError("terminal ausente ou nome ambíguo")
        card, prompt, pending_prompt = matches[0]
        terminal = _id(card.get("id"))
        settings = self._client.request("GET", f"/api/terminals/{terminal}/settings")
        command = _argv(settings.get("command"))
        approved = json.loads(self._commands.read_text(encoding="utf-8"))
        if command != _argv(approved.get(name)):
            raise WireError("argv não aprovado para este terminal")
        presets = self._client.request("GET", "/api/agent-presets").get("presets")
        if not isinstance(presets, list):
            raise WireError("presets Wire indisponíveis")
        if "livre" in str(card.get("presetName", "")).casefold():
            raise WireError("preset Livre recusado")
        for preset in presets:
            if "livre" not in str(preset.get("name", "")).casefold():
                continue
            try:
                same_command = shlex.split(preset.get("command", "")) == command
            except (ValueError, TypeError, AttributeError):
                same_command = False
            if same_command or (card.get("presetId") and preset.get("id") == card["presetId"]):
                raise WireError("preset Livre recusado")
        allowed = {
            _canonical(line.strip())
            for line in self._roots.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        folder = _canonical(settings.get("workingDirectory"))
        if folder not in allowed:
            raise WireError("pasta fora da lista permitida")
        target = hashlib.sha256(json.dumps([terminal, str(folder), command]).encode()).hexdigest()
        return (
            {
                **card,
                "prompt": prompt,
                "pending_prompt": pending_prompt,
                "on_screen": bool(prompt) and not pending_prompt,
            },
            settings,
            target,
        )

    def _only_pending(self) -> str:
        """Nome do único terminal permitido com pedido de permissão pendente (`/recusar` sem nome)."""
        pending = []
        for terminal_name in self.names():
            try:
                if self._terminal(terminal_name)[0]["pending_prompt"]:
                    pending.append(terminal_name)
            except WireError:
                continue
        if len(pending) != 1:
            raise WireError(
                "Nenhum pedido de permissão pendente."
                if not pending
                else "Mais de um pedido pendente; use: /recusar <nome>."
            )
        return pending[0]

    def handle(
        self, action: str, name: str = "", text: str = "", *, expected: str = ""
    ) -> dict[str, Any]:
        """Lista/lê/envia/recusa/encerra; aprovação sem condição atômica é impossível."""
        try:
            if action == "usage":
                return {"text": self._usage()}
            if self._client is None:
                return {"text": OFF, "refused": True}
            info = self._info()
            if action == "list":
                rows = []
                for terminal_name in self.names():
                    try:
                        card, _, _ = self._terminal(terminal_name)
                        rows.append(f"{terminal_name}: {card.get('status', 'indisponível')}")
                    except WireError as error:
                        rows.append(f"{terminal_name}: {error}")
                return {
                    "text": "\n".join(rows) or "Nenhum terminal permitido.",
                    "names": self.names(),
                }
            if action not in {"read", "inspect", "send", "approve", "reject", "kill"}:
                raise WireError("ação Wire inválida")
            if not name and action in {"approve", "reject"}:
                name = self._only_pending()
            card, settings, target = self._terminal(name)
            if expected and expected != target:
                raise WireError("destino mudou; faça um novo pedido")
            agent = {
                "claude": "Claude",
                "codex": "Codex",
                "agy": "Antigravity",
                "antigravity": "Antigravity",
            }.get(card.get("agentType"), "Agente")
            header = f"{agent} · {name}"
            for key in ("model", "effort"):
                value = settings.get(key, card.get(key))
                if isinstance(value, str) and value:
                    header += f" · {key} {value[:100]}"
            path = f"/api/terminals/{_id(card['id'])}"
            if action in {"read", "approve"}:
                chat = self._client.request("GET", path + "/chat")
                entries = chat.get("entries", [])
                tail = "\n".join(
                    entry["text"]
                    for entry in entries[-20:]
                    if entry.get("role") == "agent" and isinstance(entry.get("text"), str)
                )[-6000:]
                pending = card.get("prompt")
                if isinstance(pending, str) and pending:
                    tail += "\nPedido pendente: " + pending[:2000]
                if action == "approve":
                    tail = APPROVE_UNAVAILABLE + "\n" + tail
                return {"text": header + "\n\n" + (tail or "Sem respostas registradas.")}
            if action == "inspect":
                return {"text": header, "target": target}
            if info.get("role") != "owner":
                raise WireError("Wire recusou: papel sem permissão")
            if action in {"send", "kill"} and not expected:
                raise WireError("destino confirmado obrigatório")
            if action == "send" and card["pending_prompt"]:
                raise WireError(APPROVE_UNAVAILABLE)
            if action == "send" and (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 2000
                or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text)
            ):
                raise WireError(
                    "texto vazio, acima de 2000 caracteres ou com controles de terminal"
                )
            if action == "reject" and card["on_screen"]:
                return {
                    "text": f"{header}\n\nHá um pedido de permissão aberto na tela do terminal, mas o "
                    "Maestri não o expõe para recusa remota. Recuse na tela do terminal ou use "
                    "/encerrar para encerrar o agente."
                }
            if action == "reject" and not card["pending_prompt"]:
                return {
                    "text": f"{header}\n\nNenhum pedido de permissão pendente; nada foi recusado."
                }
            route = {"send": "prompt", "reject": "reject", "kill": "kill"}[action]
            result = self._client.request(
                "POST", path + "/" + route, {"text": text} if action == "send" else {}
            )
            if result.get("ok") is not True:
                raise WireError("Wire não confirmou a ação")
            return {"text": header + "\nAção concluída. Use /sessao para ler a resposta."}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise WireError("configuração ou metadados de sessão inválidos") from None

    def _usage(self) -> str:
        try:
            bindings = json.loads(self.transcripts.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "Tokens sessões Wire: indisponível."
        now = datetime.now().astimezone()
        periods = {
            "Hoje": now.replace(hour=0, minute=0, second=0, microsecond=0),
            "7 dias": now - timedelta(days=7),
            "Mês": now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
        }
        totals = dict.fromkeys(periods, 0)
        seen, missing = set(), []
        messages = set()
        for name in self.names():
            try:
                path = Path(bindings[name]).resolve(strict=True)
                if (
                    not path.is_relative_to(self.projects_root.resolve(strict=True))
                    or path.suffix != ".jsonl"
                    or path in seen
                ):
                    raise ValueError
                turns = read_coordinator_turns(
                    path, min(periods.values()), now + timedelta(seconds=1)
                )
                if not turns:
                    raise ValueError
                seen.add(path)
                turns = [turn for turn in turns if turn.message_id not in messages]
                messages.update(turn.message_id for turn in turns)
                for label, since in periods.items():
                    totals[label] += sum(
                        turn.total_tokens for turn in turns if turn.timestamp >= since
                    )
            except (OSError, ValueError, KeyError, TypeError):
                missing.append(name)
        lines = ["Tokens sessões Wire (transcritos medidos, separados das consultas):"]
        lines.extend(
            f"{label}: {value}" for label, value in totals.items()
        ) if seen else lines.append("indisponível")
        if missing:
            lines.append("indisponível: " + ", ".join(missing))
        return "\n".join(lines)


def load_sessions(environ: Mapping[str, str] | None = None) -> WireSessions:
    """Configuração Wire somente no processo da ponte do PC."""
    return WireSessions(load_wire(environ if environ is not None else os.environ))
