"""Ferramentas locais do Chargar sobre rotinas: `rotina_criar`, `rotina_apagar` (cartão) e `rotina_listar`.

O dono diz "todo dia às 7h me resuma a agenda" e o Chargar grava a rotina em `var/rotinas.json`; o
heartbeat (`rotinas.py`) a relê a cada 30 s. O pedido da rotina roda depois como mensagem do dono,
então escrita dentro dele ainda passa pelo cartão do `write_gate`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from central_ia.code_mode import LocalTool
from central_ia.rotinas import (
    DAYS,
    Routine,
    RoutineError,
    add_routine,
    load_routines,
    remove_routine,
    routines_file,
    sao_paulo_now,
)

_LOGGER = logging.getLogger(__name__)
_TEXT = {"type": "string"}
_MAX_REQUEST = 600


class RotinaTools:
    """Expõe o arquivo de rotinas ao modelo como três ferramentas locais."""

    def __init__(self, path: Path, clock: Callable[[], datetime] = sao_paulo_now) -> None:
        """`path` é o arquivo de rotinas; `clock` devolve a hora local de São Paulo."""
        self._path = path
        self._clock = clock

    def local_tools(self) -> dict[str, LocalTool]:
        """`rotina_criar` e `rotina_apagar` (pelo cartão) e `rotina_listar` (sem cartão)."""
        return {
            "rotina_criar": (
                "Cria ou troca uma rotina: na hora dada (HH:MM, São Paulo) o Chargar executa o "
                "pedido como se o dono o enviasse. Passa pelo cartão.",
                {
                    "type": "object",
                    "properties": {
                        "nome": {**_TEXT, "description": "Nome curto, ex.: manha"},
                        "hora": {**_TEXT, "description": "HH:MM, 24 h"},
                        "pedido": {**_TEXT, "description": "O que o Chargar deve fazer na hora"},
                        "dias": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(DAYS)},
                            "description": "Vazio ou ausente = todo dia",
                        },
                    },
                    "required": ["nome", "hora", "pedido"],
                    "additionalProperties": False,
                },
                self.criar,
            ),
            "rotina_listar": (
                "Lista as rotinas gravadas: nome, hora, dias e pedido.",
                {"type": "object", "properties": {}, "additionalProperties": False},
                self.listar,
            ),
            "rotina_apagar": (
                "Apaga uma rotina pelo nome. Passa pelo cartão.",
                {
                    "type": "object",
                    "properties": {"nome": _TEXT},
                    "required": ["nome"],
                    "additionalProperties": False,
                },
                self.apagar,
            ),
        }

    def criar(self, arguments: dict[str, Any]) -> str:
        """Grava a rotina; só roda depois do cartão. Hora que já passou hoje vale de amanhã."""
        days = arguments.get("dias") or []
        pedido = " ".join(str(arguments.get("pedido", "")).split())
        if len(pedido) > _MAX_REQUEST:
            return f"Não gravei a rotina: pedido com mais de {_MAX_REQUEST} caracteres."
        try:
            routine = Routine(
                str(arguments.get("nome", "")).strip(),
                str(arguments.get("hora", "")),
                pedido,
                self._days(days),
            )
            # valida pelo mesmo caminho do carregamento (nome, hora e pedido)
            add_routine(self._path, routine, self._clock())
        except (RoutineError, ValueError, TypeError) as error:
            return f"Não gravei a rotina: {error}"
        _LOGGER.info("rotina %s gravada", routine.name)
        return f"Rotina {routine.name} gravada: {self._describe(routine)}."

    def apagar(self, arguments: dict[str, Any]) -> str:
        """Apaga a rotina; só roda depois do cartão."""
        nome = str(arguments.get("nome", "")).strip()
        try:
            found = remove_routine(self._path, nome)
        except RoutineError as error:
            return f"Não apaguei: {error}"
        return f"Rotina {nome} apagada." if found else f"Não existe rotina chamada {nome}."

    def listar(self, arguments: dict[str, Any]) -> str:
        """Uma linha por rotina."""
        try:
            routines = load_routines(self._path)
        except RoutineError as error:
            return f"Não consegui ler as rotinas: {error}"
        if not routines:
            return "Nenhuma rotina gravada."
        return "\n".join(f"{r.name}: {self._describe(r)}" for r in routines)

    @staticmethod
    def _days(days: Any) -> tuple[int, ...]:
        if not isinstance(days, list):
            raise ValueError("dias deve ser uma lista")
        try:
            return tuple(sorted({DAYS.index(str(day).strip().lower()) for day in days}))
        except ValueError as error:
            raise ValueError("dias devem ser seg, ter, qua, qui, sex, sab ou dom") from error

    @staticmethod
    def _describe(routine: Routine) -> str:
        dias = ", ".join(DAYS[d] for d in routine.days) if routine.days else "todo dia"
        return f"{routine.at} ({dias}): {routine.request}"


def rotina_tools_from_environment(values: Mapping[str, str]) -> RotinaTools:
    """Ferramentas sobre `CHARGAR_ROTINAS_FILE` (padrão `var/rotinas.json`)."""
    return RotinaTools(routines_file(values))
