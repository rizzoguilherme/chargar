"""Cliente mínimo e parsing seguro para a Bot API do Telegram, em modo polling."""

from __future__ import annotations

import http.client
import json
import logging
import mimetypes
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from uuid import uuid4

from central_ia.telegram_format import split_message, split_plain_message

_LOG = logging.getLogger(__name__)
_HOST = "api.telegram.org"
_TOKEN = re.compile(r"^[0-9]{6,12}:[A-Za-z0-9_-]{30,64}$")
_USER_ID = re.compile(r"^[1-9][0-9]{0,14}$")
_FILENAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_MAX_TEXT_CHARS = 4096
_MAX_CAPTION_CHARS = 1024
_MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
_MAX_PHOTO_BYTES = 5 * 1024 * 1024
_PHOTO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}\.(?:png|jpe?g|webp)$", re.IGNORECASE)
_PHOTO_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_UPDATES = 100
_MAX_POLL_TIMEOUT = 50
_DOCUMENT_EXTRA_WAIT = 45.0


class TelegramError(RuntimeError):
    """Erro operacional sanitizado da integração com o Telegram."""

    def __init__(
        self, message: str, *, api_code: int | None = None, delivery_unknown: bool = False
    ) -> None:
        """Preserva só o código numérico da API, nunca a descrição externa."""
        super().__init__(message)
        self.api_code = api_code if type(api_code) is int and 0 <= api_code <= 2**31 - 1 else None
        self.delivery_unknown = delivery_unknown


@dataclass(frozen=True)
class _HttpRequest:
    """Requisição mínima usada pelo cliente e pelos dublês de teste.

    O caminho carrega o token do bot, por isso fica fora do `repr`.
    """

    path: str = field(repr=False)
    data: bytes = field(repr=False)
    headers: Mapping[str, str]
    method: str

    def get_header(self, name: str) -> str | None:
        """Retorna um cabeçalho sem expor o conteúdo da requisição."""
        wanted = name.lower()
        return next((value for key, value in self.headers.items() if key.lower() == wanted), None)


@dataclass(frozen=True)
class TelegramConfig:
    """Configuração do bot; o token nunca aparece em `repr` nem em mensagens de erro."""

    bot_token: str = field(repr=False)
    owner_id: int

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "TelegramConfig":
        """Carrega `TELEGRAM_BOT_TOKEN` e `TELEGRAM_OWNER_ID` sem ecoar os valores."""
        values = environ if environ is not None else os.environ
        token = values.get("TELEGRAM_BOT_TOKEN", "").strip()
        owner = values.get("TELEGRAM_OWNER_ID", "").strip()
        if not token or not owner:
            raise TelegramError("TELEGRAM_BOT_TOKEN e TELEGRAM_OWNER_ID são obrigatórios")
        if not _TOKEN.fullmatch(token):
            raise TelegramError("TELEGRAM_BOT_TOKEN com formato inválido")
        if not _USER_ID.fullmatch(owner):
            raise TelegramError("TELEGRAM_OWNER_ID inválido")
        return cls(token, int(owner))


class TelegramClient:
    """Cliente síncrono para polling, texto e envio de PDF."""

    def __init__(
        self,
        config: TelegramConfig,
        *,
        opener: Callable[..., Any] | None = None,
        timeout: float = 15.0,
    ) -> None:
        """Cria o cliente; `opener` existe para testes sem rede."""
        self._config = config
        self._opener = opener
        self._timeout = timeout

    def get_updates(self, offset: int | None = None, poll_timeout: int = 30) -> list[Any]:
        """Pergunta ao Telegram por mensagens novas, com espera longa de `poll_timeout` s."""
        if type(poll_timeout) is not int or not 0 <= poll_timeout <= _MAX_POLL_TIMEOUT:
            raise TelegramError("Tempo de espera do polling inválido")
        payload: dict[str, Any] = {
            "timeout": poll_timeout,
            "limit": 20,
            "allowed_updates": ["message", "message_reaction", "callback_query"],
        }
        if offset is not None:
            if type(offset) is not int or offset < 0:
                raise TelegramError("Offset de polling inválido")
            payload["offset"] = offset
        result = self._post_json("getUpdates", payload, wait=poll_timeout)
        updates = result.get("result")
        if not isinstance(updates, list) or len(updates) > _MAX_UPDATES:
            raise TelegramError("Resposta de polling inválida")
        return updates

    def send_message(self, chat_id: str, text: str) -> int:
        """Envia blocos HTML a um chat privado e retorna o identificador do último."""
        return self._send_text(chat_id, text, literal=False)

    def send_plain_message(
        self, chat_id: str, text: str, *, buttons: list[tuple[str, str]] | None = None
    ) -> int:
        """Envia texto literal; `buttons` (rótulo, dado) ficam sob o último bloco."""
        return self._send_text(chat_id, text, literal=True, buttons=buttons)

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        """Fecha o toque num botão (some o relógio de espera)."""
        if not isinstance(callback_id, str) or not re.fullmatch(
            r"[0-9A-Za-z_-]{1,64}", callback_id
        ):
            raise TelegramError("Identificador de callback inválido")
        self._post_json(
            "answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:180]}
        )

    def clear_buttons(self, chat_id: str, message_id: int) -> None:
        """Remove os botões de uma mensagem já decidida."""
        _validate_chat_id(chat_id)
        if type(message_id) is not int or message_id <= 0:
            raise TelegramError("Identificador de mensagem inválido")
        self._post_json(
            "editMessageReplyMarkup",
            {
                "chat_id": int(chat_id),
                "message_id": message_id,
                "reply_markup": {"inline_keyboard": []},
            },
        )

    def _send_text(
        self,
        chat_id: str,
        text: str,
        *,
        literal: bool,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int:
        _validate_chat_id(chat_id)
        if not isinstance(text, str) or not text.strip():
            raise TelegramError("Texto vazio")
        split = split_plain_message if literal else split_message
        blocks = split(text, limit=_MAX_TEXT_CHARS)
        for index, block in enumerate(blocks):
            payload: dict[str, Any] = {
                "chat_id": int(chat_id),
                "text": block,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            }
            if buttons and index == len(blocks) - 1:
                payload["reply_markup"] = {
                    "inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]
                }
            for attempt in range(3):
                try:
                    message_id = self._message_id(self._post_json("sendMessage", payload))
                except TelegramError as error:
                    transient = error.api_code is None or 500 <= error.api_code < 600
                    if error.delivery_unknown or not transient or attempt == 2:
                        _LOG.warning(
                            "envio de texto interrompido: tentativas=%d código=%s entrega_incerta=%s",
                            attempt + 1,
                            error.api_code,
                            error.delivery_unknown,
                        )
                        raise
                    time.sleep(0.25 * (attempt + 1))
                else:
                    break
        return message_id

    def download_file(self, file_id: str, max_bytes: int) -> bytes:
        """Baixa mídia em RAM, limitando metadados e leitura, sem seguir URLs externas."""
        if not isinstance(file_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", file_id):
            raise TelegramError("Identificador de arquivo inválido")
        if type(max_bytes) is not int or not 0 < max_bytes <= _MAX_DOCUMENT_BYTES:
            raise TelegramError("Limite de arquivo inválido")
        result = self._post_json("getFile", {"file_id": file_id}).get("result")
        if not isinstance(result, Mapping):
            raise TelegramError("Metadados de arquivo inválidos")
        path, size = result.get("file_path"), result.get("file_size")
        if (
            not isinstance(path, str)
            or len(path) > 512
            or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+", path)
            or any(part in {".", ".."} for part in path.split("/"))
        ):
            raise TelegramError("Caminho de arquivo inválido")
        if type(size) is not int or not 0 < size <= max_bytes:
            raise TelegramError("Arquivo acima do limite ou tamanho inválido")
        request = _HttpRequest(f"/file/bot{self._config.bot_token}/{path}", b"", {}, "GET")
        response = self._open(request, self._timeout)
        try:
            if getattr(response, "status", 200) != 200:
                raise TelegramError("Falha ao baixar arquivo")
            content = response.read(max_bytes + 1)
        except (OSError, http.client.HTTPException):
            raise TelegramError("Falha ao baixar arquivo") from None
        finally:
            response.close()
        if not content or len(content) > max_bytes or len(content) != size:
            raise TelegramError("Arquivo acima do limite ou tamanho inválido")
        return content

    def send_document(
        self,
        chat_id: str,
        path: Path,
        filename: str | None = None,
        caption: str | None = None,
    ) -> int:
        """Envia um PDF local e retorna o identificador da mensagem."""
        _validate_chat_id(chat_id)
        if not isinstance(path, Path) or not path.is_file():
            raise TelegramError("PDF inexistente")
        size = path.stat().st_size
        if size <= 0 or size > _MAX_DOCUMENT_BYTES:
            raise TelegramError("PDF acima do limite permitido")
        name = filename if filename is not None else path.name
        if not isinstance(name, str) or not _FILENAME.fullmatch(name):
            raise TelegramError("Nome de arquivo inválido")
        if caption is not None and (
            not isinstance(caption, str) or len(caption) > _MAX_CAPTION_CHARS
        ):
            raise TelegramError("Legenda acima do limite")
        content_type = mimetypes.guess_type(name)[0] or "application/pdf"
        boundary = "----central-ia-" + uuid4().hex
        fields = {"chat_id": chat_id}
        if caption is not None:
            fields["caption"] = caption
        data = _multipart_body(boundary, fields, name, content_type, path.read_bytes())
        request = _HttpRequest(
            self._path("sendDocument"),
            data=data,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        # Upload de PDF pode levar mais que as chamadas JSON; com 15 s ele estourava na e5.
        return self._message_id(
            self._read_json(self._open(request, self._timeout + _DOCUMENT_EXTRA_WAIT))
        )

    def send_document_bytes(
        self,
        chat_id: str,
        name: str,
        data: bytes,
        caption: str | None = None,
    ) -> int:
        """Envia um arquivo em memória (até 20 MiB) ao chat privado; devolve o id da mensagem."""
        _validate_chat_id(chat_id)
        if not isinstance(name, str) or not _FILENAME.fullmatch(name):
            raise TelegramError("Nome de arquivo inválido")
        if not isinstance(data, bytes) or not 0 < len(data) <= _MAX_DOCUMENT_BYTES:
            raise TelegramError("Arquivo vazio ou acima do limite permitido")
        if caption is not None and (
            not isinstance(caption, str) or len(caption) > _MAX_CAPTION_CHARS
        ):
            raise TelegramError("Legenda acima do limite")
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        boundary = "----central-ia-" + uuid4().hex
        fields = {"chat_id": chat_id}
        if caption is not None:
            fields["caption"] = caption
        body = _multipart_body(boundary, fields, name, content_type, data)
        request = _HttpRequest(
            self._path("sendDocument"),
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        return self._message_id(
            self._read_json(self._open(request, self._timeout + _DOCUMENT_EXTRA_WAIT))
        )

    def send_photo(self, chat_id: str, name: str, data: bytes) -> int:
        """Envia uma imagem (png, jpg ou webp, até 5 MiB) ao chat privado; devolve a mensagem."""
        _validate_chat_id(chat_id)
        if not isinstance(name, str) or not _PHOTO_NAME.fullmatch(name):
            raise TelegramError("Nome de imagem inválido")
        if not isinstance(data, bytes) or not 0 < len(data) <= _MAX_PHOTO_BYTES:
            raise TelegramError("Imagem vazia ou acima do limite de 5 MiB")
        boundary = "----central-ia-" + uuid4().hex
        content_type = _PHOTO_MIME[name.rsplit(".", 1)[1].lower()]
        body = _multipart_body(boundary, {"chat_id": chat_id}, name, content_type, data, "photo")
        request = _HttpRequest(
            self._path("sendPhoto"),
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        return self._message_id(
            self._read_json(self._open(request, self._timeout + _DOCUMENT_EXTRA_WAIT))
        )

    def send_chat_action(self, chat_id: str) -> None:
        """Sinaliza que o bot está trabalhando no chat privado."""
        _validate_chat_id(chat_id)
        self._post_json("sendChatAction", {"chat_id": int(chat_id), "action": "typing"})

    def send_animation(
        self, chat_id: str, path: Path, *, on_start: Callable[[], None] | None = None
    ) -> int:
        """Envia GIF de até 5 MiB; `on_start` libera a trava de início antes de qualquer I/O."""
        if on_start is not None:
            on_start()
        _validate_chat_id(chat_id)
        if (
            not isinstance(path, Path)
            or not path.is_file()
            or path.suffix.lower() != ".gif"
            or not _FILENAME.fullmatch(path.name)
        ):
            raise TelegramError("Arquivo GIF inválido")
        with path.open("rb") as source:
            content = source.read(_MAX_PHOTO_BYTES + 1)
        if not 0 < len(content) <= _MAX_PHOTO_BYTES or not content.startswith(
            (b"GIF87a", b"GIF89a")
        ):
            raise TelegramError("GIF inválido ou acima do limite de 5 MiB")
        boundary = "----chargar-" + uuid4().hex
        body = _multipart_body(
            boundary, {"chat_id": chat_id}, path.name, "image/gif", content, "animation"
        )
        request = _HttpRequest(
            self._path("sendAnimation"),
            body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
            "POST",
        )
        return self._message_id(self._read_json(self._open(request, self._timeout)))

    def delete_message(self, chat_id: str, message_id: int) -> None:
        """Apaga uma mensagem pelo identificador devolvido pela API."""
        _validate_chat_id(chat_id)
        if type(message_id) is not int or message_id < 0:
            raise TelegramError("Identificador de mensagem inválido")
        self._post_json("deleteMessage", {"chat_id": int(chat_id), "message_id": message_id})

    def send_voice(self, chat_id: str, audio: bytes) -> int:
        """Envia voz Ogg/Opus limitada a 2 MiB, sem gravar arquivo."""
        _validate_chat_id(chat_id)
        if (
            not isinstance(audio, bytes)
            or not 0 < len(audio) <= 2 * 1024 * 1024
            or not audio.startswith(b"OggS")
            or b"OpusHead" not in audio[:256]
        ):
            raise TelegramError("Voz deve ser Ogg/Opus de até 2 MiB")
        boundary = "----chargar-" + uuid4().hex
        body = _multipart_body(
            boundary, {"chat_id": chat_id}, "resposta.ogg", "audio/ogg", audio, "voice"
        )
        request = _HttpRequest(
            self._path("sendVoice"),
            body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
            "POST",
        )
        return self._message_id(
            self._read_json(self._open(request, self._timeout + _DOCUMENT_EXTRA_WAIT))
        )

    def set_reaction(self, chat_id: str, message_id: int, emoji: str = "👀") -> None:
        """Reage a uma mensagem do chat privado; reação é só aviso de recebido, nunca aprovação."""
        _validate_chat_id(chat_id)
        if type(message_id) is not int or message_id < 0:
            raise TelegramError("Identificador de mensagem inválido")
        payload = {
            "chat_id": int(chat_id),
            "message_id": message_id,
            "reaction": [{"type": "emoji", "emoji": emoji}],
        }
        self._post_json("setMessageReaction", payload)

    def _path(self, method: str) -> str:
        return f"/bot{self._config.bot_token}/{method}"

    def _post_json(
        self, method: str, payload: Mapping[str, Any], *, wait: int = 0
    ) -> dict[str, Any]:
        request = _HttpRequest(
            self._path(method),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return self._read_json(self._open(request, self._timeout + wait))

    def _open(self, request: _HttpRequest, timeout: float) -> Any:
        if self._opener is not None:
            try:
                return self._opener(request, timeout=timeout)
            except (http.client.HTTPException, OSError):
                raise TelegramError(
                    "Falha na chamada à API do Telegram", delivery_unknown=True
                ) from None
        connection = http.client.HTTPSConnection(_HOST, timeout=timeout)
        try:
            connection.connect()
        except (http.client.HTTPException, OSError):
            connection.close()
            raise TelegramError("Falha ao conectar à API do Telegram") from None
        try:
            connection.request(
                request.method, request.path, body=request.data, headers=dict(request.headers)
            )
            return connection.getresponse()
        except (http.client.HTTPException, OSError):
            connection.close()
            raise TelegramError(
                "Falha na chamada à API do Telegram", delivery_unknown=True
            ) from None

    @staticmethod
    def _message_id(result: Mapping[str, Any]) -> int:
        message = result.get("result")
        message_id = message.get("message_id") if isinstance(message, Mapping) else None
        if type(message_id) is not int or message_id < 0:
            raise TelegramError(
                "Resposta da API sem identificador de mensagem", delivery_unknown=True
            )
        return message_id

    @staticmethod
    def _read_json(response: Any) -> dict[str, Any]:
        try:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
            if hasattr(response, "close"):
                response.close()
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise TelegramError("Resposta da API acima do limite", delivery_unknown=True)
            result = json.loads(raw.decode("utf-8"))
        except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError):
            raise TelegramError(
                "Resposta inválida da API do Telegram", delivery_unknown=True
            ) from None
        if not isinstance(result, dict):
            raise TelegramError("Resposta inválida da API do Telegram", delivery_unknown=True)
        if result.get("ok") is not True:
            raise TelegramError(
                "A API do Telegram recusou a operação",
                api_code=result.get("error_code"),
                delivery_unknown=result.get("ok") is not False
                or type(result.get("error_code")) is not int,
            )
        return result


_MAX_QUOTED_MESSAGE_CHARS = 4096
"""Teto da mensagem com citação (igual ao _MAX_USER_CHARS da Conversation): a citação cede espaço
ao texto do dono, que nunca é cortado."""
_MIN_REPLY_QUOTE_CHARS = 100


def extract_owner_messages(updates: Any, owner_id: int) -> list[tuple[int, str, str]]:
    """Extrai `(update_id, remetente, texto)` só de textos do dono em chat privado.

    Ignora qualquer outro remetente, grupos, bots, mídia e textos vazios ou longos.
    Se a mensagem for um reply (campo ``reply_to_message``), o texto citado é
    prefixado como ``[Em resposta a: «...»]`` para que o modelo tenha contexto da
    conversa anterior, inclusive da resposta que descreveu uma foto.
    """
    if not isinstance(updates, list) or len(updates) > _MAX_UPDATES:
        return []
    messages: list[tuple[int, str, str]] = []
    for update in updates:
        if not isinstance(update, Mapping) or not _is_update_id(update.get("update_id")):
            continue
        message = update.get("message")
        if not isinstance(message, Mapping):
            continue
        sender, chat, text = message.get("from"), message.get("chat"), message.get("text")
        if (
            isinstance(sender, Mapping)
            and type(sender.get("id")) is int
            and sender["id"] == owner_id
            and sender.get("is_bot") is not True
            and isinstance(chat, Mapping)
            and chat.get("type") == "private"
            and chat.get("id") == owner_id
            and isinstance(text, str)
            and text.strip()
            and len(text) <= _MAX_TEXT_CHARS
        ):
            full_text = _prepend_reply_quote(message, text)
            messages.append((update["update_id"], str(owner_id), full_text))
    return messages


def _prepend_reply_quote(message: Mapping[str, Any], text: str) -> str:
    """Prefixa o texto com a citação de ``reply_to_message``, se houver texto nele."""
    # Comandos e confirmações usam somente o texto novo digitado pelo dono.
    if text.lstrip().startswith("/") or re.match(
        r"^\s*(?:CONFIRMO|CANCELAR)\s+ESCRITA\b", text, re.IGNORECASE
    ):
        return text
    reply = message.get("reply_to_message")
    if not isinstance(reply, Mapping):
        return text
    quoted = reply.get("text")
    if not isinstance(quoted, str) or not quoted.strip():
        return text
    room = _MAX_QUOTED_MESSAGE_CHARS - len(text) - len("[Em resposta a: «»]\n")
    if room < _MIN_REPLY_QUOTE_CHARS:
        return text
    return f"[Em resposta a: «{quoted.strip()[:room]}»]\n{text}"


def extract_owner_media(updates: Any, owner_id: int) -> list[tuple[int, str, Mapping[str, Any]]]:
    """Extrai mídia do dono; legenda e texto misturado jamais viram comandos digitados."""
    if not isinstance(updates, list) or len(updates) > _MAX_UPDATES:
        return []
    result = []
    for update in updates:
        if not isinstance(update, Mapping) or not _is_update_id(update.get("update_id")):
            continue
        message = update.get("message")
        if not isinstance(message, Mapping):
            continue
        sender, chat = message.get("from"), message.get("chat")
        if (
            isinstance(sender, Mapping)
            and type(sender.get("id")) is int
            and sender["id"] == owner_id
            and sender.get("is_bot") is not True
            and isinstance(chat, Mapping)
            and type(chat.get("id")) is int
            and chat["id"] == owner_id
            and chat.get("type") == "private"
            and any(kind in message for kind in ("photo", "voice", "audio", "document"))
        ):
            result.append((update["update_id"], str(owner_id), message))
    return result


class TelegramPoller:
    """Consome mensagens do dono por polling e as entrega a um tratador.

    O `offset` avança antes de qualquer tratador rodar: uma mensagem nunca é entregue
    duas vezes, mesmo que o tratador falhe (efeito externo incerto exige conferência humana).
    """

    def __init__(
        self,
        client: TelegramClient,
        owner_id: int,
        handler: Callable[[str, str], None],
        *,
        media_handler: Callable[[str, Mapping[str, Any]], None] | None = None,
        message_handler: Callable[[str, str | Mapping[str, Any], int | None], None] | None = None,
        decision_handler: Callable[[int, bool], str | None] | None = None,
        after_decision: Callable[[], None] | None = None,
    ) -> None:
        """Cria o poller; `handler(remetente, texto)` recebe só mensagens do dono."""
        self._client = client
        self._owner_id = owner_id
        self._handler = handler
        self._media_handler = media_handler
        self._message_handler = message_handler
        self._decision_handler = decision_handler
        self._after_decision = after_decision
        self._offset: int | None = None
        # Hooks da janela do Chargar; `build_poller` os liga quando a janela existe.
        self.window_say: Callable[[str], None] | None = None
        self.window_decision: Callable[[int, bool, str], str | None] | None = None
        self.window_cancel: Callable[[], None] | None = None

    def poll_once(self, poll_timeout: int = 30) -> int:
        """Faz uma rodada de polling e retorna quantas mensagens do dono foram tratadas."""
        previous = self._offset or 0
        updates = self._client.get_updates(self._offset, poll_timeout)
        ids = [
            update["update_id"]
            for update in updates
            if isinstance(update, Mapping) and _is_update_id(update.get("update_id"))
        ]
        if ids:
            self._offset = max(ids) + 1
        handled = 0
        for update in updates:
            if not isinstance(update, Mapping):
                continue
            update_id = update.get("update_id")
            if _is_update_id(update_id) and update_id >= previous:
                handled += self._decide_callback(update.get("callback_query"))
            reaction = update.get("message_reaction")
            if (
                not _is_update_id(update_id)
                or update_id < previous
                or not isinstance(reaction, Mapping)
            ):
                continue
            user, chat = reaction.get("user"), reaction.get("chat")
            if (
                isinstance(user, Mapping)
                and type(user.get("id")) is int
                and user["id"] == self._owner_id
                and user.get("is_bot") is False
                and isinstance(chat, Mapping)
                and type(chat.get("id")) is int
                and chat["id"] == self._owner_id
                and chat.get("type") == "private"
                and type(reaction.get("message_id")) is int
                and reaction["message_id"] > 0
                and isinstance(reaction.get("new_reaction"), list)
                and len(reaction["new_reaction"]) <= 20
            ):
                # Reação nunca entra no tratador de texto; só 👍/👎 no cartão pendente decidem.
                _LOG.info("reação do dono recebida")
                handled += 1
                emojis = [
                    r.get("emoji")
                    for r in reaction["new_reaction"]
                    if isinstance(r, Mapping) and r.get("type") == "emoji"
                ]
                if len(reaction["new_reaction"]) == 1 and emojis in (["👍"], ["👎"]):
                    self._decide(reaction["message_id"], emojis == ["👍"])
        media = extract_owner_media(updates, self._owner_id)
        media_ids = {item[0] for item in media}
        entries = [
            item
            for item in extract_owner_messages(updates, self._owner_id)
            if item[0] not in media_ids
        ]
        if self._media_handler is not None:
            entries += media
        message_ids = {
            update["update_id"]: update["message"].get("message_id")
            for update in updates
            if isinstance(update, Mapping)
            and isinstance(update.get("message"), Mapping)
            and _is_update_id(update.get("update_id"))
        }
        for update_id, sender, content in sorted(entries, key=lambda item: item[0]):
            if update_id < previous:
                continue
            handled += 1
            if type(message_ids.get(update_id)) is int:
                self._acknowledge(sender, message_ids[update_id])
            try:
                if self._message_handler is not None:
                    message_id = message_ids.get(update_id)
                    self._message_handler(
                        sender, content, message_id if type(message_id) is int else None
                    )
                elif isinstance(content, Mapping):
                    self._media_handler(sender, content)
                else:
                    self._handler(sender, content)
            except Exception as error:  # uma falha do tratador não pode derrubar o bot
                # TelegramError já é sanitizado (texto fixo e código); outras exceções, só o tipo.
                detail = (
                    f"{error} (código {error.api_code})" if isinstance(error, TelegramError) else ""
                )
                _LOG.error(
                    "Falha ao tratar mensagem do Telegram: %s %s", type(error).__name__, detail
                )
        return handled

    def _decide(self, message_id: int, confirm: bool) -> bool:
        """Decisão de botão ou reação; `True` se o portão a aceitou."""
        return self.decide(message_id, confirm) is not None

    def decide(self, message_id: int, confirm: bool, *, via_telegram: bool = True) -> str | None:
        """Entrega a decisão ao portão; responde ao dono, tira os botões e segue a continuação.

        Com `via_telegram=False` (cartão da janela do PC) nada é escrito no chat do Telegram.
        Devolve o texto do resultado, ou `None` se a decisão não valeu (cartão errado ou sem portão).
        """
        if self._decision_handler is None:
            return None
        chat = str(self._owner_id)
        result: str | None = None
        try:
            result = self._decision_handler(message_id, confirm)
            if result is None:
                return None
            if via_telegram:
                self._client.send_plain_message(chat, result)
                self._client.clear_buttons(chat, message_id)
            if self._after_decision is not None:
                self._after_decision()
        except Exception as error:  # falha ao responder não pode derrubar o polling
            _LOG.warning("falha ao tratar decisão do Telegram: %s", type(error).__name__)
        return result

    def _decide_callback(self, query: Any) -> int:
        """Toque do dono num botão do cartão; outro remetente, chat ou dado é ignorado."""
        if not isinstance(query, Mapping):
            return 0
        user, message = query.get("from"), query.get("message")
        chat = message.get("chat") if isinstance(message, Mapping) else None
        if not (
            isinstance(user, Mapping)
            and type(user.get("id")) is int
            and user["id"] == self._owner_id
            and user.get("is_bot") is False
            and isinstance(chat, Mapping)
            and chat.get("id") == self._owner_id
            and chat.get("type") == "private"
            and type(message.get("message_id")) is int
            and query.get("data") in {"wg:ok", "wg:no"}
        ):
            return 0
        try:
            self._client.answer_callback(str(query.get("id")))
        except Exception as error:  # só tira o relógio do botão
            _LOG.warning("falha ao responder o toque: %s", type(error).__name__)
        self._decide(message["message_id"], query["data"] == "wg:ok")
        return 1

    def _acknowledge(self, chat_id: str, message_id: Any) -> None:
        """Reage 👀 à mensagem do dono; qualquer falha é ignorada (só o tipo vai ao log)."""
        try:
            self._client.set_reaction(chat_id, message_id)
        except Exception as error:  # a reação é cortesia; não pode atrapalhar a conversa
            _LOG.warning("Falha ao reagir à mensagem do Telegram: %s", type(error).__name__)

    def run_forever(
        self,
        should_stop: Callable[[], bool],
        *,
        poll_timeout: int = 30,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Repete o polling até `should_stop()`, com recuo exponencial após falhas da API."""
        failures = 0
        while not should_stop():
            try:
                self.poll_once(poll_timeout)
                failures = 0
            except TelegramError as error:
                failures += 1
                _LOG.warning("Falha no polling do Telegram (código %s)", error.api_code)
                sleep(min(2.0**failures, 60.0))


def _is_update_id(value: Any) -> bool:
    return type(value) is int and 0 <= value <= 2**53


def _validate_chat_id(chat_id: str) -> None:
    if not isinstance(chat_id, str) or not _USER_ID.fullmatch(chat_id):
        raise TelegramError("Identificador de chat inválido")


def _multipart_body(
    boundary: str,
    fields: Mapping[str, str],
    filename: str,
    content_type: str,
    content: bytes,
    field: str = "document",
) -> bytes:
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts)
