"""Servidor de desenvolvimento da janela do Chargar: dublês de `say` e `decision`.

Não fala com o Telegram nem com o modelo. Sobe só em 127.0.0.1 e aceita as frases de teste:
- `pensar`: estado pensando, depois a fala e o estado ocioso;
- `cartao`: cartão de escrita sintético (id 7);
- `fila`: derruba a conexão da janela e enfileira uma fala (entregue na reconexão);
- qualquer outro texto: fala `Eco: <texto>`, literal.

Uso: python scripts/janela-dev.py [--porta 8765] [--token TOKEN]
Sem `--token`, gera um token novo e o mostra no log. Só para testes com dados sintéticos.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import secrets
import socket
import sys
import threading
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_RAIZ))

from central_ia.avatar_ws import AvatarHub, create_avatar_server  # noqa: E402

_LOGGER = logging.getLogger("janela-dev")
_HOST = "127.0.0.1"
_CARTAO = 7
_PAR_DO_PC = "127.0.0.1"  # mesmo papel do AVATAR_DECISION_PEER de produção


class _Dublês:
    """Respostas fixas para o servidor de desenvolvimento."""

    def __init__(self, hub: AvatarHub) -> None:
        """Guarda o hub por onde saem os eventos."""
        self._hub = hub
        self._cartao_pendente = False

    def say(self, texto: str) -> None:
        """Trata um texto da janela conforme as frases de teste."""
        if texto == "pensar":
            self._hub.emit({"type": "state", "value": "thinking"})
            threading.Timer(3.0, self._responder_pensamento).start()
        elif texto == "cartao":
            self._cartao_pendente = True
            self._hub.emit({"type": "card", "card": _CARTAO, "text": "Escrita sintética de teste."})
        elif texto == "fila":
            self._derrubar_janela()
        else:
            self._hub.emit({"type": "speak", "text": f"Eco: {texto}"})

    def _responder_pensamento(self) -> None:
        self._hub.emit({"type": "speak", "text": "Pensei e respondi."})
        self._hub.emit({"type": "state", "value": "idle"})

    def _derrubar_janela(self) -> None:
        """Simula queda: tira as janelas do hub e fecha o socket; a fala vai à fila."""
        for conexao in list(self._hub._clients):  # acesso interno: só desenvolvimento
            self._hub.remove(conexao)
            # close() sozinho não fecha a conexão enquanto rfile/wfile a mantêm aberta.
            with contextlib.suppress(OSError):
                conexao._sock.shutdown(socket.SHUT_RDWR)
            conexao.close_socket()
        self._hub.emit({"type": "speak", "text": "Evento enfileirado"})

    def decision(self, card: int, confirm: bool, peer: str) -> str | None:
        """Aprova ou recusa só o cartão pendente, e só do par configurado."""
        _LOGGER.info("decisão recebida: cartão=%s confirmar=%s", card, confirm)
        if peer != _PAR_DO_PC or card != _CARTAO or not self._cartao_pendente:
            return None
        self._cartao_pendente = False
        resultado = "Gravado (sintético)" if confirm else "Recusado (sintético)"
        self._hub.emit({"type": "decided", "card": card, "result": resultado})
        return resultado

    def cancel(self) -> None:
        """Três decisões inválidas seguidas: cancela o cartão pendente."""
        _LOGGER.info("cartão cancelado após decisões inválidas")
        self._cartao_pendente = False


def main() -> int:
    """Sobe o servidor de desenvolvimento e espera Ctrl+C."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--porta", type=int, default=8765)
    parser.add_argument("--token", default="")
    args = parser.parse_args()
    token = args.token or secrets.token_urlsafe(24)
    hub = AvatarHub()
    dublês = _Dublês(hub)
    server = create_avatar_server(
        _HOST,
        args.porta,
        hub,
        token,
        on_say=dublês.say,
        on_decision=dublês.decision,
        on_cancel=dublês.cancel,
    )
    # Token efêmero de desenvolvimento: vai ao terminal de quem roda o script, não a um log.
    sys.stdout.write(f"janela de desenvolvimento em http://{_HOST}:{args.porta}/ token: {token}\n")
    _LOGGER.info("janela de desenvolvimento no ar em %s:%d", _HOST, args.porta)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _LOGGER.info("encerrado")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
