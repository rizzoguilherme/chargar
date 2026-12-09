"""Perfil nuvem opt-in: só o destino do modelo muda; ferramentas mantêm seus portões."""

from dataclasses import replace
import http.client
import json
import time
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

from central_ia.agent_chat import (
    ChatClient,
    ChatConfig,
    ChatError,
    _HttpRequest,
    _MAX_RESPONSE_BYTES,
)

LOCAL = "mcp-codemode"
CLOUD = "mcp-codemode-nuvem"


def _merge_delta(
    message: dict[str, Any], calls: dict[int, dict[str, Any]], delta: dict[str, Any]
) -> bool:
    """Acumula texto e funções por índice; papel, id e keepalive não contam como token."""
    started = False
    for field in ("content", "reasoning_content"):
        text = delta.get(field)
        if text is not None:
            if not isinstance(text, str):
                raise ValueError("delta inválido")
            message[field] = message.get(field, "") + text
            started |= bool(text)
    fragments = delta.get("tool_calls") or []
    if not isinstance(fragments, list):
        raise ValueError("tool_calls inválidas")
    for position, fragment in enumerate(fragments):
        index = fragment.get("index", position)
        if type(index) is not int or not 0 <= index < 128:
            raise ValueError("índice inválido")
        call = calls.setdefault(
            index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
        )
        if "id" in fragment:
            if not isinstance(fragment["id"], str):
                raise ValueError("id inválido")
            call["id"] += fragment["id"]
        function = fragment.get("function", {})
        for field in ("name", "arguments"):
            if field in function:
                if not isinstance(function[field], str):
                    raise ValueError("função inválida")
                call["function"][field] += function[field]
                started |= bool(function[field])
    return started


class _LocalStreamingClient(ChatClient):
    """SSE só no perfil nuvem: 60 s até conteúdo e 120 s totais, sem expor resposta parcial."""

    _stream = True

    def _read_result(self, request: _HttpRequest) -> dict[str, Any]:
        started = time.monotonic()
        first_token = False
        connection = response = sock = None

        def remaining() -> float:
            # A avaliação inicial do prompt Gemma pode levar cerca de 45 s.
            left = (120.0 if first_token else 60.0) - (time.monotonic() - started)
            if left <= 0:
                raise TimeoutError
            if sock is not None:
                sock.settimeout(left)
            return left

        try:
            if self._opener is not None:
                response = self._opener(request, timeout=remaining())
            else:
                parsed = urlsplit(request.url)
                factory = (
                    http.client.HTTPSConnection
                    if parsed.scheme == "https"
                    else http.client.HTTPConnection
                )
                connection = factory(parsed.netloc, timeout=remaining())
                connection.connect()
                sock = connection.sock
                remaining()
                connection.request(
                    request.method, parsed.path, body=request.data, headers=dict(request.headers)
                )
                remaining()
                response = connection.getresponse()
            if response.status != 200:
                raise ChatError("O OmniRoute recusou a chamada", status=response.status)
            message: dict[str, Any] = {"role": "assistant", "content": ""}
            result: dict[str, Any] = {"choices": [{"message": message}]}
            calls: dict[int, dict[str, Any]] = {}
            buffer = b""
            data: list[bytes] = []
            size = 0
            done = False
            while not done:
                remaining()
                chunk = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - size))
                remaining()
                if not chunk:
                    if not buffer and not data:
                        raise ValueError("stream incompleto")
                    buffer += b"\n\n"  # o llama-server pode encerrar [DONE] sem linha em branco
                else:
                    size += len(chunk)
                    if size > _MAX_RESPONSE_BYTES:
                        raise ValueError("stream grande demais")
                    buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    line = line.rstrip(b"\r")
                    if line.startswith(b"data:"):
                        data.append(line[5:].lstrip(b" "))
                    elif not line and data:
                        payload = b"\n".join(data)
                        data.clear()
                        if payload == b"[DONE]":
                            done = True
                            break
                        packet = json.loads(payload)
                        if "error" in packet:
                            error = packet["error"]
                            status = (
                                error.get("status", error.get("code"))
                                if isinstance(error, dict)
                                else None
                            )
                            raise ChatError(
                                "O OmniRoute recusou a chamada",
                                status=status if type(status) is int else None,
                            )
                        for field in ("model", "usage"):
                            if field in packet:
                                result[field] = packet[field]
                        for choice in packet.get("choices", []):
                            if choice.get("index", 0) == 0:
                                first_token |= _merge_delta(message, calls, choice.get("delta", {}))
            if not first_token or any(
                not c["id"] or not c["function"]["name"] for c in calls.values()
            ):
                raise ValueError("stream sem mensagem completa")
            if calls:
                message["tool_calls"] = [calls[index] for index in sorted(calls)]
            return result
        except (
            http.client.HTTPException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            raise ChatError("Falha na resposta em streaming do modelo local") from None
        finally:
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()


def enabled(values: Mapping[str, str]) -> bool:
    """Ativa exclusivamente com a autorização explícita no ambiente."""
    return values.get("CHARGAR_MODO_NUVEM") == "1"


class CloudChatClient(ChatClient):
    """Escolhe o PC a cada chamada e tenta nuvem em falha de disponibilidade local."""

    def __init__(
        self,
        config: ChatConfig,
        *,
        is_online: Callable[[], bool],
        notify: Callable[[str], None],
        opener: Callable[..., Any] | None = None,
    ) -> None:
        """Recebe a sonda curta do PC e o aviso privado ao dono."""
        super().__init__(config)
        self._local = _LocalStreamingClient(replace(config, model=LOCAL), opener=opener, timeout=60)
        self._cloud = ChatClient(replace(config, model=CLOUD), opener=opener)
        self._online = is_online
        self._notify = notify
        self._notified = False

    def _cloud_client(self) -> ChatClient:
        if not self._notified:
            try:
                self._notify(
                    "PC sem resposta: ativei o perfil nuvem (mcp-codemode-nuvem). "
                    "O histórico e dados privados, inclusive documentos, GRU, CPF, e-mails e arquivos "
                    "do Google, podem ir às APIs gratuitas e ser usados para treino."
                )
            except Exception:
                raise ChatError("Não consegui avisar sobre a troca para nuvem") from None
            self._notified = True
        return self._cloud

    def warm(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> None:
        """Aquece só o modelo local, e só se o PC responde: nunca aciona nuvem nem aviso."""
        if self._online():
            self._local.warm(messages, tools)

    def complete_message(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 700,
        tool_choice: str | None = None,
    ) -> dict[str, Any]:
        """Repete só a chamada do modelo, nunca a execução de ferramentas ou a conversa."""
        target = self._local if self._online() else self._cloud_client()
        try:
            result = target.complete_message(messages, tools, max_tokens, tool_choice)
        except ChatError as error:
            if target is not self._local or error.status not in {None, 500, 502, 503, 504}:
                raise
            target = self._cloud_client()
            result = target.complete_message(messages, tools, max_tokens, tool_choice)
        self.last_model, self.last_usage = target.last_model, target.last_usage
        return result
