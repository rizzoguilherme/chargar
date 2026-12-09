"""Liga o PC (Wake-on-LAN) a pedido do operador, pelo tablet com Termux que fica na rede de casa.

O Chargar (e5) não está na rede da casa, então pede ao tablet por SSH, pela Tailscale, usando uma
chave restrita cujo comando forçado (`command="…/wake-send"` no `authorized_keys` do Termux) só
dispara o pacote mágico: nenhum texto vindo do modelo chega ao comando. Ligar o PC não é destrutivo, então não
há confirmação; há um intervalo entre pedidos (texto malicioso não deve gerar pedidos em série).
Depois de enviar, uma thread testa a porta do servidor MCP do PC (que só sobe após o logon) e avisa
o operador quando ela responde. A senha do Windows nunca passa por aqui.
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from central_ia.code_mode import LocalTool

_LOGGER = logging.getLogger(__name__)
_HOST = re.compile(r"^[a-z_][a-z0-9_-]{0,31}@[0-9A-Za-z][0-9A-Za-z.-]{0,252}$")
_SSH_TIMEOUT_SECONDS = 20
_COOLDOWN_SECONDS = 120.0
_POLL_SECONDS = 10.0
_WAIT_SECONDS = 240.0
_REQUEST_PHRASES = frozenset({"/ligar", "ligar pc", "ligar o pc", "liga o pc", "liga pc"})
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _start_thread(target: Callable[[], None]) -> None:
    """Roda `target` numa thread de fundo."""
    threading.Thread(target=target, daemon=True).start()


class PcWake:
    """`pc_ligar`: manda o pacote pelo tablet e avisa quando o PC responde."""

    def __init__(
        self,
        host: str,
        key_file: Path,
        *,
        port: int = 8022,
        is_online: Callable[[], bool] = lambda: False,
        run: Runner = subprocess.run,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        start: Callable[[Callable[[], None]], None] = _start_thread,
    ) -> None:
        """Valida `usuário@host` do tablet, a porta e a chave; o resto existe para os testes."""
        if not _HOST.fullmatch(host):
            raise ValueError("WAKE_HOST deve ser usuario@host")
        if not 0 < port < 65536:
            raise ValueError("WAKE_PORT inválida")
        if not key_file.is_file():
            raise ValueError("chave SSH do tablet não encontrada")
        self._host = host
        self._port = port
        self._key = key_file
        self._is_online = is_online
        self._run = run
        self._clock = clock
        self._sleep = sleep
        self._start = start
        self._notify: Callable[[str], None] | None = None
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def bind(self, notify: Callable[[str], None]) -> None:
        """Define como avisar o operador; sem isso nenhum pedido é aceito."""
        self._notify = notify

    def local_tools(self) -> dict[str, LocalTool]:
        """A ferramenta que o modelo vê: ligar o PC, sem argumentos."""
        return {
            "pc_ligar": (
                "Liga o PC do operador (Wake-on-LAN). Use quando o operador pedir para ligar o "
                "PC; o aviso de que ele está online chega depois, pelo Telegram.",
                {"type": "object", "properties": {}},
                self.request,
            )
        }

    def request(self, arguments: dict[str, Any]) -> str:
        """Envia o pacote pelo tablet; os argumentos do modelo nunca chegam ao comando."""
        del arguments
        notify = self._notify
        if notify is None:
            return "Ligar o PC está indisponível agora."
        if self._is_online():
            return "O PC já está online."
        now = self._clock()
        with self._lock:
            if now < self._blocked_until:
                return "O pacote foi enviado há pouco; aguarde antes de pedir de novo."
            self._blocked_until = now + _COOLDOWN_SECONDS
        if not self._send_wake():
            with self._lock:
                self._blocked_until = 0.0
            return "Não consegui falar com o tablet; o PC não foi ligado."
        _LOGGER.info("pacote de Wake-on-LAN enviado pelo tablet")
        self._start(lambda: self._watch(notify))
        return "Pacote enviado. Aviso quando o PC estiver online."

    def handle_reply(self, text: str) -> str | None:
        """Resposta ao operador se o texto for uma frase exata de ligar; senão `None`."""
        if text.strip().lower() not in _REQUEST_PHRASES:
            return None
        return self.request({})

    def _send_wake(self) -> bool:
        """Roda `wake` no tablet sem shell; falha vira `False`, sem detalhes da rede."""
        command = [
            "ssh",
            "-i",
            str(self._key),
            "-p",
            str(self._port),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=8",
            self._host,
            "wake",
        ]
        try:
            result = self._run(  # noqa: S603 - lista fixa; só o host validado e o texto fixo `wake`
                command, capture_output=True, text=True, timeout=_SSH_TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def _watch(self, notify: Callable[[str], None]) -> None:
        """Espera o PC responder e avisa; desiste depois de `_WAIT_SECONDS`."""
        message = "O PC ligou, mas não respondeu a tempo. Veja se o Windows está na tela de senha."
        for _ in range(int(_WAIT_SECONDS / _POLL_SECONDS)):
            if self._is_online():
                message = "PC online (logon feito, servidor MCP no ar)."
                break
            self._sleep(_POLL_SECONDS)
        try:
            notify(message)
        except Exception as error:  # falha de envio não pode derrubar a thread com traço
            _LOGGER.warning("falha ao avisar que o PC ligou: %s", type(error).__name__)


def _tcp_probe(address: str) -> Callable[[], bool]:
    """Teste de porta `host:porta` com prazo curto; qualquer erro de rede conta como offline."""
    host, _, port = address.rpartition(":")
    if not host or not port.isdigit():
        raise ValueError("PC_CHECK_ADDR deve ser host:porta")

    def probe() -> bool:
        try:
            with socket.create_connection((host, int(port)), timeout=3):
                return True
        except OSError:
            return False

    return probe


def wake_from_environment(values: Mapping[str, str]) -> PcWake | None:
    """`PcWake` se `WAKE_HOST` existir; `ValueError` se a configuração for inválida."""
    host = values.get("WAKE_HOST", "").strip()
    if not host:
        return None
    port = values.get("WAKE_PORT", "8022").strip()
    if not port.isdigit():
        raise ValueError("WAKE_PORT inválida")
    return PcWake(
        host,
        Path(values.get("WAKE_KEY", "")),
        port=int(port),
        is_online=_tcp_probe(values.get("PC_CHECK_ADDR", "")),
    )
