"""Comandos fixos do PC; o Chargar exige confirmação antes de desligar."""

from __future__ import annotations

import csv
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

from central_ia.mcp_http_server import Tool

Runner = Callable[..., subprocess.CompletedProcess[str]]


class PcTools:
    """Desliga, cancela desligamento e abre o Maestri sem argumentos externos."""

    def __init__(
        self,
        run: Runner = subprocess.run,
        is_maestri_running: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Injeta fronteiras de sistema e relógio para testes sem efeitos reais."""
        self._run = run
        self._is_running = is_maestri_running or self._maestri_running
        self._clock = clock
        self._open_until = 0.0
        self._shutdown_until = 0.0
        self._lock = threading.Lock()

    def tools(self) -> dict[str, Tool]:
        """Catálogo do servidor MCP, com esquemas sem parâmetros."""
        return {
            name: Tool(name, description, {"type": "object", "properties": {}}, handler)
            for name, description, handler in (
                (
                    "pc_desligar",
                    "Desliga o PC em 60 s; agentes em andamento morrem. Exige confirmação.",
                    self.shutdown,
                ),
                (
                    "pc_cancelar_desligamento",
                    "Cancela o desligamento pendente do PC.",
                    self.cancel_shutdown,
                ),
                (
                    "maestri_abrir",
                    "Abre o Maestri sem elevação; se já aberto não cria outra instância.",
                    self.open_maestri,
                ),
            )
        }

    def shutdown(self, arguments: dict[str, Any]) -> str:
        """Agenda uma única vez por janela de 60 segundos."""
        del arguments
        with self._lock:
            if self._clock() < self._shutdown_until:
                return "Já há desligamento pendente. Use /cancelar_desligar para cancelar."
            result = self._command(
                ["shutdown", "/s", "/t", "60", "/c", "Desligar pedido pelo Chargar"]
            )
            if result.returncode != 0:
                raise ValueError("Não consegui agendar o desligamento.")
            self._shutdown_until = self._clock() + 60
        return "PC desligará em 60 segundos. Use /cancelar_desligar para cancelar."

    def cancel_shutdown(self, arguments: dict[str, Any]) -> str:
        """Cancela pelo sistema; ausência de desligamento é uma resposta normal."""
        del arguments
        with self._lock:
            result = self._command(["shutdown", "/a"])
            if result.returncode == 1116:
                self._shutdown_until = 0.0
                return "Não há desligamento pendente."
            if result.returncode != 0:
                raise ValueError("Não consegui cancelar o desligamento.")
            self._shutdown_until = 0.0
        return "Desligamento cancelado."

    def open_maestri(self, arguments: dict[str, Any]) -> str:
        """Executa a tarefa limitada, no máximo uma vez a cada 120 segundos."""
        del arguments
        with self._lock:
            if self._is_running():
                return "Maestri já aberto."
            if self._clock() < self._open_until:
                return "Aguarde 120 segundos entre pedidos para abrir o Maestri."
            self._open_until = self._clock() + 120
            result = self._command(["schtasks", "/run", "/tn", "Central IA - Maestri"])
            if result.returncode != 0:
                return "Não consegui abrir o Maestri. Confira a tarefa agendada."
        return "Abertura do Maestri solicitada."

    def _maestri_running(self) -> bool:
        result = self._command(["tasklist", "/fi", "IMAGENAME eq Maestri.exe", "/fo", "csv", "/nh"])
        if result.returncode != 0:
            raise ValueError("Não consegui consultar o Maestri.")
        return any(
            row and row[0].casefold() == "maestri.exe"
            for row in csv.reader(result.stdout.splitlines())
        )

    def _command(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return self._run(
                command, capture_output=True, text=True, timeout=10, check=False, shell=False
            )
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Comando do PC indisponível.") from None
