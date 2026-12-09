"""Cliente HTTP da ponte de agentes, usado pelo Chargar (e5) para falar com o PC.

Envia `POST /v1/tasks` com token Bearer e decodifica os arquivos em base64. Toda falha vira um
`BridgeError` de mensagem fixa: nem o corpo da resposta nem o prompt aparecem em erro ou log.
"""

from __future__ import annotations

import base64
import binascii
import http.client
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from central_ia.bridge_types import MAX_FILES, BridgeError, BridgeFile, TaskRequest, TaskResult

_LOGGER = logging.getLogger(__name__)
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
# Fila da ponte (120 s) + execução (300 s, `TaskRequest.timeout_s`) + folga.
DEFAULT_TIMEOUT_S = 120.0 + 300.0 + 30.0
_CONNECT_TIMEOUT_S = 8.0  # só a conexão; a leitura usa `timeout`
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


class BridgeUnavailable(BridgeError):
    """A ponte não respondeu (PC desligado ou fora da Tailscale)."""


class BridgeTimeout(BridgeError):
    """A ponte aceitou o pedido mas não respondeu a tempo; ela pode ainda estar trabalhando."""


class BridgeBusy(BridgeError):
    """A ponte recusou por excesso de tarefas pendentes (HTTP 503)."""


@dataclass(frozen=True)
class DeliveredFile(BridgeFile):
    """Arquivo da ponte com o conteúdo decodificado; `data` é `None` se passou de 5 MiB."""

    data: bytes | None = None


def _default_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:
    """Envia um `POST` e devolve status e corpo, com limite de tamanho."""
    parsed = urlsplit(url)
    factory = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    connection = factory(parsed.netloc, timeout=_CONNECT_TIMEOUT_S)
    try:
        try:
            connection.connect()
        except OSError:  # inclui o timeout da conexão: host mudo é PC desligado, não demora
            raise BridgeUnavailable("a ponte do PC não respondeu") from None
        connection.sock.settimeout(timeout)  # daqui em diante vale o prazo de leitura
        connection.request("POST", parsed.path or "/", body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(_MAX_RESPONSE_BYTES + 1)
    finally:
        connection.close()


class BridgeClient:
    """Entrega tarefas à ponte e devolve o texto e os arquivos."""

    def __init__(
        self,
        url: str,
        token: str,
        *,
        transport: Transport | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        """Valida a URL base; `transport` existe para testes sem rede."""
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("BRIDGE_URL deve ser http(s)://host:porta")
        if not token:
            raise ValueError("token da ponte vazio")
        self._endpoint = url.rstrip("/") + "/v1/tasks"
        self._usage_endpoint = url.rstrip("/") + "/usage"
        self._sessions_endpoint = url.rstrip("/") + "/v1/sessions"
        self._token = token
        self._transport = transport or _default_transport
        self._timeout = timeout

    def submit(self, request: TaskRequest) -> TaskResult:
        """Executa a tarefa na ponte; falhas viram `BridgeUnavailable`, `BridgeTimeout`, `BridgeBusy` ou `BridgeError`."""
        payload: dict[str, object] = {
            "kind": request.kind,
            "prompt": request.prompt,
            "timeout_s": request.timeout_s,
        }
        if request.agent:
            payload["agente"] = request.agent
        if request.kind == "consulta":
            payload["model"] = request.model
            payload["effort"] = request.effort
        elif request.kind == "video":
            payload["video_mode"] = request.video_mode
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        try:
            status, raw = self._transport(self._endpoint, headers, body, self._timeout)
        except TimeoutError:
            _LOGGER.warning("ponte: sem resposta no prazo (kind=%s)", request.kind)
            raise BridgeTimeout("a ponte demorou para responder") from None
        except (OSError, http.client.HTTPException):
            _LOGGER.info("ponte: sem resposta (kind=%s)", request.kind)
            raise BridgeUnavailable("a ponte do PC não respondeu") from None
        if status == 503:
            raise BridgeBusy("a ponte está ocupada")
        if status != 200:
            _LOGGER.warning("ponte: HTTP %d (kind=%s)", status, request.kind)
            raise BridgeError("a ponte recusou ou falhou")
        return _parse(raw)

    def get_usage(self) -> dict[str, object]:
        """Busca agregados sanitizados de uso na ponte do PC."""
        parsed = urlsplit(self._usage_endpoint)
        factory = (
            http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        )
        connection = factory(parsed.netloc, timeout=_CONNECT_TIMEOUT_S)
        try:
            connection.request(
                "GET", parsed.path, headers={"Authorization": f"Bearer {self._token}"}
            )
            response = connection.getresponse()
            raw = response.read(64 * 1024)
        except (OSError, http.client.HTTPException, TimeoutError):
            raise BridgeUnavailable("a ponte do PC não respondeu") from None
        finally:
            connection.close()
        if response.status != 200:
            raise BridgeError("a ponte recusou ou falhou")
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("periods"), dict):
                raise ValueError
        except (ValueError, json.JSONDecodeError, TypeError):
            raise BridgeError("resposta inválida da ponte") from None
        return data

    def sessions(self) -> dict[str, object]:
        """Lista somente os terminais autorizados pela ponte do PC."""
        return self.session("list")

    def session(
        self, action: str, name: str = "", text: str = "", *, expected: str = ""
    ) -> dict[str, object]:
        """Ação Wire pela ponte: nenhum token Wire ou acesso direto na e5."""
        body = json.dumps(
            {"action": action, "name": name, "text": text, "expected": expected}
        ).encode()
        try:
            status, raw = self._transport(
                self._sessions_endpoint,
                {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
                body,
                30,
            )
        except (OSError, http.client.HTTPException):
            raise BridgeUnavailable("Wire do Maestri desligado") from None
        if status != 200 or len(raw) > 64 * 1024:
            raise BridgeError("ponte recusou a sessão")
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("text"), str):
                raise ValueError
        except (ValueError, UnicodeError):
            raise BridgeError("resposta de sessão inválida") from None
        return data


def _parse(raw: bytes) -> TaskResult:
    """Valida a resposta 200 e decodifica os arquivos; qualquer desvio é `BridgeError`."""
    try:
        data = json.loads(raw)
        text, items = data["text"], data["files"]
        if not isinstance(text, str) or not isinstance(items, list) or len(items) > MAX_FILES:
            raise ValueError
        files = tuple(file for file in map(_file, items) if file is not None)
        model = data.get("model", "")
        effort = data.get("effort", "")
        usage = data.get("usage")
        cost_usd = data.get("cost_usd")
        video_mode = data.get("video_mode", "")
        video_tokens = data.get("video_tokens", 0)
        video_seconds = data.get("video_seconds", 0.0)
        video_warning = data.get("video_warning", "")
        fallback_notice = data.get("fallback_notice", "")
        if not isinstance(model, str) or not isinstance(effort, str):
            raise ValueError
        if usage is not None and (
            not isinstance(usage, dict)
            or any(not isinstance(value, int) for value in usage.values())
        ):
            raise ValueError
        if cost_usd is not None and not isinstance(cost_usd, (int, float)):
            raise ValueError
        if (
            not isinstance(video_mode, str)
            or not isinstance(video_tokens, int)
            or not isinstance(video_seconds, (int, float))
            or not isinstance(video_warning, str)
            or not isinstance(fallback_notice, str)
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise BridgeError("resposta inválida da ponte") from None
    return TaskResult(
        text=text,
        files=files,
        model=model,
        effort=effort,
        usage=usage,
        cost_usd=cost_usd,
        video_mode=video_mode,
        video_tokens=video_tokens,
        video_seconds=video_seconds,
        video_warning=video_warning,
        fallback_notice=fallback_notice,
    )


def _file(item: object) -> DeliveredFile | None:
    """Um item `{"name", "path", "b64"}` da resposta; nome fora do padrão é ignorado (`None`)."""
    if not isinstance(item, dict):
        raise ValueError
    name, path, b64 = item["name"], item["path"], item["b64"]
    if not isinstance(path, str):
        raise ValueError
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        _LOGGER.warning("ponte: arquivo com nome inválido ignorado")
        return None
    content = None if b64 is None else base64.b64decode(b64, validate=True)
    return DeliveredFile(name=name, path=path, size=len(content or b""), data=content)
