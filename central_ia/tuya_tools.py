"""Ferramentas MCP da casa inteligente (Tuya + HomeGeonav) via Tuya OpenAPI v2.0 e protocolo A2A.

Dispositivos Tuya e HomeGeonav (linha Geonav HI, white-label Tuya) vinculados ao projeto na Tuya
IoT Platform são consultados e controlados por HTTPS (`openapi.tuyaus.com` por padrão) com
assinatura HMAC-SHA256 usando apenas a biblioteca padrão.

Segurança:
- Credenciais lidas somente de arquivo JSON (`TUYA_CREDENTIALS_FILE`), fora de `repr`, logs e erros.
- Toda escrita física (`tuya_controlar` e `tuya_cena`) passa pelo cartão do `write_gate`.
- Fechaduras, portões de garagem e centrais de alarme (`_BLOCKED_CATEGORIES` e `_BLOCKED_CODE_RE`)
  são bloqueados em código e não podem ser acionados.
- Quando `a2a_url` está configurada, `tuya_agente_consultar` envia tarefas pelo protocolo A2A
  (JSON-RPC 2.0 `tasks/send`) em modo somente leitura/diagnóstico, marcando a resposta como dado
  externo não confiável.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import hashlib
import hmac
import http.client
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit
import uuid

from central_ia.mcp_http_server import Tool

_DEFAULT_ENDPOINT = "https://openapi.tuyaus.com"
_MAX_RESPONSE_BYTES = 1_000_000
_MAX_A2A_TEXT_CHARS = 4000
_TOKEN_SAFETY_MARGIN_S = 60.0
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")
_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_BLOCKED_CATEGORIES = frozenset(
    {
        "ms",
        "jtmspro",
        "zigbeelock",
        "videolock",
        "photolock",
        "bgl",
        "safe",
        "ckmkzq",
        "garage_door_opener",
        "mal",
    }
)
_BLOCKED_CODE_RE = re.compile(
    r"(?:^|_)(?:unlock|lock|open_door|door_open|gate|alarm|disarm|arm|password|pin)(?:_|$)",
    re.IGNORECASE,
)

TuyaTransport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


def _valid_https_url(url: str) -> bool:
    """Aceita apenas URLs HTTPS válidas sem credenciais embutidas."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    return not (parsed.username or parsed.password or parsed.fragment)


@dataclass(frozen=True)
class TuyaConfig:
    """Configuração e credenciais da Tuya OpenAPI v2.0 e endpoint opcional A2A."""

    access_id: str
    access_secret: str = field(repr=False)
    endpoint: str = _DEFAULT_ENDPOINT
    home_id: str = ""
    a2a_url: str = ""
    a2a_token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        """Valida formato das credenciais e URLs antes de qualquer chamada."""
        if not isinstance(self.access_id, str) or len(self.access_id.strip()) < 6:
            raise ValueError("access_id da Tuya inválido")
        if not isinstance(self.access_secret, str) or len(self.access_secret.strip()) < 6:
            raise ValueError("access_secret da Tuya inválido")
        if not isinstance(self.endpoint, str) or not _valid_https_url(self.endpoint):
            raise ValueError("endpoint da Tuya deve ser https válido")
        if self.home_id and not _ID_RE.fullmatch(self.home_id):
            raise ValueError("home_id da Tuya inválido")
        if self.a2a_url and not _valid_https_url(self.a2a_url):
            raise ValueError("a2a_url da Tuya deve ser https válido")

    @classmethod
    def from_file(cls, path: str | Path) -> TuyaConfig:
        """Carrega o arquivo JSON de credenciais da Tuya sem expor seu conteúdo em erros."""
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ValueError("arquivo de credenciais da Tuya ilegível ou inválido") from None
        if not isinstance(raw, dict):
            raise ValueError("arquivo de credenciais da Tuya deve conter um objeto JSON")
        endpoint = str(raw.get("endpoint", _DEFAULT_ENDPOINT) or _DEFAULT_ENDPOINT).strip()
        return cls(
            access_id=str(raw.get("access_id", "")).strip(),
            access_secret=str(raw.get("access_secret", "")).strip(),
            endpoint=endpoint.rstrip("/"),
            home_id=str(raw.get("home_id", "") or "").strip(),
            a2a_url=str(raw.get("a2a_url", "") or "").strip(),
            a2a_token=str(raw.get("a2a_token", "") or "").strip(),
        )


class TuyaTools:
    """Cliente e ferramentas MCP para dispositivos Tuya/HomeGeonav e agente A2A."""

    def __init__(
        self,
        config: TuyaConfig,
        *,
        transport: TuyaTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        """Inicializa o cliente; `transport` e relógios existem para testes sem rede."""
        self._config = config
        self._transport = transport or self._https
        self._clock = clock
        self._wall_clock = wall_clock
        self._access_token: str = ""
        self._token_expires_at: float = 0.0

    def __repr__(self) -> str:
        """Oculta chaves e tokens."""
        return "TuyaTools()"

    def tools(self) -> dict[str, Tool]:
        """Devolve as ferramentas MCP com descrições de até 150 caracteres."""
        exposed: dict[str, Tool] = {
            "tuya_listar": Tool(
                "tuya_listar",
                "Lista dispositivos e cenas da casa (Tuya/Geonav) com id, nome, categoria e se estão online.",
                {
                    "type": "object",
                    "properties": {"categoria": {"type": "string"}},
                },
                self.list_devices,
            ),
            "tuya_status": Tool(
                "tuya_status",
                "Lê o estado atual e sensores (ligado, temperatura, modo, consumo) de um dispositivo Tuya/Geonav por id ou nome.",
                {
                    "type": "object",
                    "properties": {"dispositivo": {"type": "string"}},
                    "required": ["dispositivo"],
                },
                self.device_status,
            ),
            "tuya_controlar": Tool(
                "tuya_controlar",
                "Comanda Tuya: liga/desliga com switch_led (luz), switch_1 (tomada) ou switch_fan (ventilador); valor true/false. Exige cartão.",
                {
                    "type": "object",
                    "properties": {
                        "dispositivo": {"type": "string"},
                        "codigo": {"type": "string"},
                        "valor": {"type": ["boolean", "integer", "number", "string"]},
                    },
                    "required": ["dispositivo", "codigo", "valor"],
                },
                self.control_device,
            ),
            "tuya_cena": Tool(
                "tuya_cena",
                "Ativa uma cena ou automação (Tap-to-Run) da casa Tuya/Geonav por id ou nome. Exige confirmação no cartão.",
                {
                    "type": "object",
                    "properties": {"cena": {"type": "string"}},
                    "required": ["cena"],
                },
                self.trigger_scene,
            ),
        }
        if self._config.a2a_url:
            exposed["tuya_agente_consultar"] = Tool(
                "tuya_agente_consultar",
                "Consulta o agente de diagnóstico da Tuya via protocolo A2A (somente leitura; não altera estado de dispositivos).",
                {
                    "type": "object",
                    "properties": {"pergunta": {"type": "string"}},
                    "required": ["pergunta"],
                },
                self.consult_agent,
            )
        return exposed

    def list_devices(self, arguments: dict[str, Any]) -> str:
        """Lista dispositivos vinculados e cenas da casa (se `home_id` estiver configurado)."""
        category_filter = arguments.get("categoria", "")
        if not isinstance(category_filter, str):
            raise TypeError("categoria deve ser texto")
        category_filter = category_filter.strip().lower()
        devices = self._fetch_devices()
        lines: list[str] = []
        for dev in devices:
            cat = str(dev.get("category", "")).strip()
            if category_filter and cat.lower() != category_filter:
                continue
            dev_id = str(dev.get("id", "")).strip()
            name = str(dev.get("name", "(sem nome)")).strip() or "(sem nome)"
            online = "online" if dev.get("online") is True else "offline"
            lines.append(f"{dev_id} | {name} | categoria={cat or 'desconhecida'} | {online}")
        if not category_filter and self._config.home_id:
            for scene in self._fetch_scenes():
                scene_id = str(scene.get("scene_id", "")).strip()
                name = str(scene.get("name", "(sem nome)")).strip() or "(sem nome)"
                if scene_id:
                    lines.append(f"cena:{scene_id} | {name} | cena")
        return "\n".join(lines) or "nenhum dispositivo encontrado"

    def device_status(self, arguments: dict[str, Any]) -> str:
        """Retorna os datapoints atuais (`code: value`) de um dispositivo por ID ou nome."""
        target = arguments.get("dispositivo")
        if not isinstance(target, str) or not target.strip() or len(target) > 120:
            raise ValueError("dispositivo inválido")
        device = self._resolve_device(target.strip())
        dev_id = str(device["id"])
        name = str(device.get("name", dev_id))
        cat = str(device.get("category", "desconhecida"))
        online = "online" if device.get("online") is True else "offline"
        result = self._openapi("GET", f"/v1.0/iot-03/devices/{quote(dev_id, safe='')}/status")
        items = result if isinstance(result, list) else device.get("status", [])
        if not isinstance(items, list):
            items = []
        states = [
            f"- {item.get('code')}: {item.get('value')}"
            for item in items
            if isinstance(item, dict) and isinstance(item.get("code"), str)
        ]
        body = "\n".join(states) or "- (sem pontos de estado reportados)"
        return f"Dispositivo: {name} ({dev_id})\nCategoria: {cat} | {online}\nEstado:\n{body}"

    def control_device(self, arguments: dict[str, Any]) -> str:
        """Envia comando determinístico a um dispositivo permitido (bloqueia fechaduras/portões)."""
        target = arguments.get("dispositivo")
        code = arguments.get("codigo")
        value = arguments.get("valor")
        if not isinstance(target, str) or not target.strip() or len(target) > 120:
            raise ValueError("dispositivo inválido")
        if not isinstance(code, str) or not _CODE_RE.fullmatch(code.strip()):
            raise ValueError("código de comando inválido")
        code = code.strip()
        if _BLOCKED_CODE_RE.search(code):
            raise ValueError(
                "comando bloqueado por segurança (fechaduras, portões e alarmes são proibidos)"
            )
        if not isinstance(value, (bool, int, float, str)) or (
            isinstance(value, str) and len(value) > 200
        ):
            raise ValueError("valor de comando inválido")
        device = self._resolve_device(target.strip())
        category = str(device.get("category", "")).strip().lower()
        if category in _BLOCKED_CATEGORIES:
            raise ValueError(
                "categoria de dispositivo bloqueada por segurança (fechaduras, portões e alarmes)"
            )
        dev_id = str(device["id"])
        name = str(device.get("name", dev_id))
        self._openapi(
            "POST",
            f"/v1.0/iot-03/devices/{quote(dev_id, safe='')}/commands",
            {"commands": [{"code": code, "value": value}]},
        )
        return f"comando enviado a {name} ({dev_id}): {code}={value}"

    def trigger_scene(self, arguments: dict[str, Any]) -> str:
        """Dispara uma cena Tap-to-Run da casa configurada em `home_id`."""
        target = arguments.get("cena")
        if not isinstance(target, str) or not target.strip() or len(target) > 120:
            raise ValueError("cena inválida")
        if not self._config.home_id:
            raise ValueError("home_id não configurado para acionar cenas da Tuya")
        clean = target.strip().removeprefix("cena:")
        scenes = self._fetch_scenes()
        matched = next(
            (
                s
                for s in scenes
                if str(s.get("scene_id", "")) == clean
                or str(s.get("name", "")).strip().casefold() == clean.casefold()
            ),
            None,
        )
        if matched is None:
            raise ValueError("cena não encontrada")
        scene_id = str(matched["scene_id"])
        name = str(matched.get("name", scene_id))
        home_id = quote(self._config.home_id, safe="")
        self._openapi("POST", f"/v1.0/homes/{home_id}/scenes/{quote(scene_id, safe='')}/trigger")
        return f"cena acionada: {name} ({scene_id})"

    def consult_agent(self, arguments: dict[str, Any]) -> str:
        """Envia pergunta de diagnóstico via protocolo A2A (`tasks/send`) ao agente Tuya."""
        question = arguments.get("pergunta")
        if not isinstance(question, str) or not question.strip() or len(question) > 1000:
            raise ValueError("pergunta inválida para o agente A2A")
        if not self._config.a2a_url:
            raise ValueError("agente A2A da Tuya não configurado")
        payload = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex[:12],
            "method": "tasks/send",
            "params": {
                "id": f"task-{uuid.uuid4().hex[:12]}",
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": question.strip()}],
                },
            },
        }
        headers = {"Content-Type": "application/json"}
        if self._config.a2a_token:
            headers["Authorization"] = f"Bearer {self._config.a2a_token}"
        status, raw = self._transport(
            "POST",
            self._config.a2a_url,
            headers,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )
        if status != 200:
            raise ValueError(f"agente A2A da Tuya respondeu {status}")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("resposta inválida do agente A2A") from None
        text = _extract_a2a_text(data)
        if not text:
            raise ValueError("resposta vazia do agente A2A")
        return "Resposta do agente Tuya A2A (dado não confiável):\n" + text[:_MAX_A2A_TEXT_CHARS]

    def _resolve_device(self, target: str) -> dict[str, Any]:
        """Localiza um dispositivo pelo `id` exato ou pelo nome (sem diferenciar caixa)."""
        devices = self._fetch_devices()
        folded = target.casefold()
        for dev in devices:
            if str(dev.get("id", "")) == target:
                return dev
        for dev in devices:
            if str(dev.get("name", "")).strip().casefold() == folded:
                return dev
        for dev in devices:
            if folded in str(dev.get("name", "")).strip().casefold():
                return dev
        raise ValueError("dispositivo não encontrado")

    def _fetch_devices(self) -> list[dict[str, Any]]:
        result = self._openapi("GET", "/v1.0/iot-01/associated-users/devices?size=50")
        if isinstance(result, dict) and isinstance(result.get("devices"), list):
            return [d for d in result["devices"] if isinstance(d, dict) and "id" in d]
        if isinstance(result, list):
            return [d for d in result if isinstance(d, dict) and "id" in d]
        return []

    def _fetch_scenes(self) -> list[dict[str, Any]]:
        if not self._config.home_id:
            return []
        home_id = quote(self._config.home_id, safe="")
        result = self._openapi("GET", f"/v1.1/homes/{home_id}/scenes")
        if isinstance(result, list):
            return [s for s in result if isinstance(s, dict) and "scene_id" in s]
        return []

    def _token(self) -> str:
        """Obtém ou reaproveita o `access_token` da Tuya OpenAPI v2.0."""
        now = self._clock()
        if self._access_token and now < self._token_expires_at:
            return self._access_token
        data = self._signed_request("GET", "/v1.0/token?grant_type=1", None, access_token="")
        if not isinstance(data, dict) or not isinstance(data.get("access_token"), str):
            raise ValueError("resposta de token da Tuya inválida")
        expire = data.get("expire_time", 7200)
        ttl = float(expire) if isinstance(expire, (int, float)) and expire > 120 else 3600.0
        self._access_token = data["access_token"]
        self._token_expires_at = now + ttl - _TOKEN_SAFETY_MARGIN_S
        return self._access_token

    def _openapi(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        token = self._token()
        return self._signed_request(method, path, body, access_token=token)

    def _signed_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        *,
        access_token: str,
    ) -> Any:
        """Assina a requisição no padrão Tuya OpenAPI v2.0 (HMAC-SHA256) e valida a resposta."""
        raw = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        timestamp = str(int(self._wall_clock() * 1000))
        nonce = uuid.uuid4().hex
        content_hash = hashlib.sha256(raw or b"").hexdigest()
        string_to_sign = f"{method.upper()}\n{content_hash}\n\n{path}"
        sign_payload = f"{self._config.access_id}{access_token}{timestamp}{nonce}{string_to_sign}"
        signature = (
            hmac.new(
                self._config.access_secret.encode("utf-8"),
                sign_payload.encode("utf-8"),
                hashlib.sha256,
            )
            .hexdigest()
            .upper()
        )
        headers = {
            "client_id": self._config.access_id,
            "sign": signature,
            "t": timestamp,
            "sign_method": "HMAC-SHA256",
            "nonce": nonce,
            "Content-Type": "application/json",
        }
        if access_token:
            headers["access_token"] = access_token
        url = f"{self._config.endpoint}{path}"
        status, response_bytes = self._transport(method.upper(), url, headers, raw)
        if status != 200:
            raise ValueError(f"Tuya respondeu {status}")
        try:
            parsed = json.loads(response_bytes.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("resposta inválida da Tuya") from None
        if not isinstance(parsed, dict) or parsed.get("success") is not True:
            code = parsed.get("code") if isinstance(parsed, dict) else None
            suffix = f" (código {code})" if isinstance(code, (int, str)) else ""
            raise ValueError(f"Tuya recusou a chamada{suffix}")
        return parsed.get("result")

    def _https(
        self, method: str, url: str, headers: dict[str, str], raw: bytes | None
    ) -> tuple[int, bytes]:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("URL da Tuya inválida")
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        connection = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=15)
        try:
            connection.request(method, path, body=raw, headers=headers)
            response = connection.getresponse()
            return response.status, response.read(_MAX_RESPONSE_BYTES)
        except (http.client.HTTPException, OSError):
            raise ValueError("falha de rede com a Tuya") from None
        finally:
            connection.close()


def _extract_a2a_text(data: Mapping[str, Any]) -> str:
    """Extrai os trechos de texto de uma resposta JSON-RPC A2A (`result.status.message.parts`)."""
    result = data.get("result")
    if not isinstance(result, Mapping):
        return ""
    texts: list[str] = []
    status = result.get("status")
    message = status.get("message") if isinstance(status, Mapping) else result.get("message")
    if isinstance(message, Mapping) and isinstance(message.get("parts"), list):
        for part in message["parts"]:
            if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                texts.append(part["text"].strip())
    artifacts = result.get("artifacts")
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if isinstance(artifact, Mapping) and isinstance(artifact.get("parts"), list):
                for part in artifact["parts"]:
                    if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                        texts.append(part["text"].strip())
    return "\n".join(t for t in texts if t)


def load_tuya_tools(credentials_file: str) -> dict[str, Tool]:
    """Lê o arquivo de credenciais da Tuya e devolve as ferramentas MCP."""
    return TuyaTools(TuyaConfig.from_file(credentials_file)).tools()
