"""Mede a latência do Chargar pela janela (WebSocket), em três grupos, sem tocar no Telegram.

Uso: python scripts/medir_cache_prompt.py [--idle 600] > medicao.json
Lê o IP da e5 de `.env/hosts-tailscale.txt` e a chave de `.env/janela.key` (nunca imprime a chave).
Só mensagens de leitura; qualquer cartão de aprovação é recusado. Usa /zerar no começo e no fim.
"""

# ruff: noqa: D101, D102, D103, ANN201, T201
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8765
PATH = "/ws/avatar"

GROUPS: dict[str, list[str]] = {
    "estavel": [
        "oi",
        "tudo bem?",
        "qual a capital da França?",
        "obrigado",
        "diga uma palavra bonita",
        "conte até três",
        "valeu",
    ],
    "alternado": [
        "oi",
        "o que tem na minha agenda hoje?",
        "oi de novo",
        "pesquise a cotação do dólar hoje",
        "valeu",
        "quais são minhas tarefas?",
        "obrigado",
    ],
    "pos_ocioso": ["que horas são no PC?", "oi"],
}


def _frame(payload: bytes) -> bytes:
    """Frame de texto mascarado (cliente -> servidor), payload < 64 KiB."""
    mask = os.urandom(4)
    head = bytes([0x81])
    size = len(payload)
    head += bytes([0x80 | size]) if size < 126 else bytes([0x80 | 126]) + struct.pack(">H", size)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def _read_frame(sock: socket.socket) -> tuple[int, bytes] | None:
    def exact(n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("conexão encerrada")
            data += chunk
        return data

    try:
        first, second = exact(2)
    except socket.timeout:
        return None
    size = second & 0x7F
    if size == 126:
        size = struct.unpack(">H", exact(2))[0]
    elif size == 127:
        size = struct.unpack(">Q", exact(8))[0]
    return first & 0x0F, exact(size)


class Window:
    def __init__(self, host: str, token: str) -> None:
        self.host, self.token = host, token
        self.connect()

    def connect(self) -> None:
        host, token = self.host, self.token
        self.sock = socket.create_connection((host, PORT), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                f"GET {PATH} HTTP/1.1\r\nHost: {host}:{PORT}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        reply = b""
        while b"\r\n\r\n" not in reply:
            reply += self.sock.recv(1024)
        if b" 101 " not in reply.split(b"\r\n")[0]:
            raise RuntimeError("upgrade recusado")
        self.send({"type": "auth", "token": token})
        self.sock.settimeout(2)
        self.wait("ready", 10)

    def send(self, message: dict) -> None:
        self.sock.sendall(_frame(json.dumps(message, ensure_ascii=False).encode()))

    def events(self, timeout: float):
        """Eventos JSON recebidos até `timeout`; ignora ping/pong."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frame = _read_frame(self.sock)
            if frame is None:
                continue
            opcode, payload = frame
            if opcode == 0x9:
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
            elif opcode == 0x8:
                raise ConnectionError("servidor fechou a conexão")
            elif opcode == 0x1:
                yield json.loads(payload.decode("utf-8"))

    def idle(self, seconds: float) -> None:
        """Fica parado respondendo ping, para a conexão não cair."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                for _ in self.events(end - time.monotonic()):
                    pass
            except (ConnectionError, OSError):
                print("conexão caiu no ocioso; reconectando", file=sys.stderr)
                self.connect()

    def wait(self, kind: str, timeout: float) -> dict:
        for event in self.events(timeout):
            if event.get("type") == kind:
                return event
        raise TimeoutError(kind)

    def ask(self, text: str, timeout: float = 150) -> dict:
        """Como `_ask`, mas reconecta uma vez se a conexão caiu entre as mensagens."""
        try:
            result = self._ask(text, timeout)
        except (ConnectionError, OSError):
            self.connect()
            result = self._ask(text, timeout)
        print(json.dumps(result, ensure_ascii=False), file=sys.stderr, flush=True)
        return result

    def _ask(self, text: str, timeout: float) -> dict:
        """Envia `say` e espera a primeira fala; recusa cartões; mede o tempo na parede."""
        time.sleep(1.3)  # o servidor recusa dois `say` com menos de 1 s de intervalo
        started = time.monotonic()
        self.send({"type": "say", "text": text})
        refused = 0
        for event in self.events(timeout):
            kind = event.get("type")
            if kind == "card":
                refused += 1
                self.send({"type": "decision", "id": event.get("id"), "confirm": False})
            elif kind in {"speak", "error"}:
                return {
                    "mensagem": text,
                    "tipo": kind,
                    "segundos": round(time.monotonic() - started, 2),
                    "cartoes_recusados": refused,
                }
        return {
            "mensagem": text,
            "tipo": "timeout",
            "segundos": timeout,
            "cartoes_recusados": refused,
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--idle", type=int, default=600, help="segundos parado antes do 3º grupo")
    args = parser.parse_args()
    hosts = (ROOT / ".env/hosts-tailscale.txt").read_text(encoding="utf-8").splitlines()
    host = next(
        m.group(0)
        for line in hosts
        if re.search(r"\bE5\b", line, re.I)
        for m in [re.search(r"\d+\.\d+\.\d+\.\d+", line)]
        if m
    )
    token = (ROOT / ".env/janela.key").read_text(encoding="utf-8").strip()
    window = Window(host, token)
    result: dict[str, object] = {"inicio_utc": time.strftime("%H:%M:%S", time.gmtime())}
    window.ask("/zerar", 30)
    window.idle(25)  # aquecimento do prefixo depois do /zerar
    for name in ("estavel", "alternado"):
        result[name] = [window.ask(text) for text in GROUPS[name]]
        window.ask("/zerar", 30)
        window.idle(25)
    print(f"ocioso {args.idle}s...", file=sys.stderr)
    window.idle(args.idle)
    result["pos_ocioso"] = [window.ask(text) for text in GROUPS["pos_ocioso"]]
    window.ask("/zerar", 30)
    result["fim_utc"] = time.strftime("%H:%M:%S", time.gmtime())
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
