"""Contagem persistente das cotas mensais dos servidores MCP de nuvem."""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

DEFAULT_LIMITS: dict[str, int] = {
    "tavily": 1400,
    "firecrawl": 900,
    "context7": 900,
    "exa": 500,
    "zapier": 900,  # shortcut: trial Pro (1000 tasks) até 17/11/2026; depois volta ao plano de 100, use 80
    "brave": 200,  # shortcut: teto de US$5/mês (~200 buscas pagas); reveja se o preço mudar
    "segunda_opiniao": 30,  # limite diário de chamadas ao modelo de nuvem pela ferramenta segunda_opiniao
}


class BudgetExceeded(RuntimeError):
    """A cota mensal do servidor acabou."""


class MonthlyBudget:
    """Mantém em JSON o uso mensal e avisa uma vez ao alcançar 80% da cota."""

    def __init__(
        self,
        path: Path,
        limits: Mapping[str, int],
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        on_warn: Callable[[str, int, int], None] | None = None,
    ) -> None:
        """Cria o contador para `path`, com limites positivos e relógio substituível."""
        if any(
            not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0
            for limit in limits.values()
        ):
            raise ValueError("limites de orçamento devem ser inteiros positivos")
        self._path = path
        self._limits = dict(limits)
        self._clock = clock
        self._on_warn = on_warn
        self._lock = threading.Lock()

    def remaining(self, server: str) -> int:
        """Devolve chamadas restantes no mês corrente."""
        with self._lock:
            limit = self.limit(server)
            month = self._month()
            saved_month, counts, _ = self._read(month)
            used = counts.get(server, 0) if saved_month >= month else 0
            return max(0, limit - used)

    def charge(self, server: str, amount: int = 1) -> None:
        """Registra `amount` unidades; recusa excedentes e falha fechado com JSON inválido."""
        warning: tuple[str, int, int] | None = None
        with self._lock:
            limit = self.limit(server)
            month = self._month()
            saved_month, counts, warned = self._read(month)
            month = max(saved_month, month)
            if saved_month < month:
                counts, warned = {}, set()
            used = counts.get(server, 0)
            if amount < 1 or used + amount > limit:
                raise BudgetExceeded(f"cota do mês de {server} esgotada")

            counts[server] = used + amount
            if counts[server] >= math.ceil(limit * 0.8) and server not in warned:
                warned.add(server)
                warning = (server, counts[server], limit)
            self._write(month, counts, warned)

        if warning is not None:
            _LOGGER.warning("orçamento MCP de %s alcançou 80%% da cota mensal", server)
            if self._on_warn is not None:
                try:
                    self._on_warn(*warning)
                except Exception:
                    _LOGGER.warning("callback de aviso do orçamento MCP falhou")

    def charge_daily(self, server: str) -> None:
        """Cobra uma unidade da cota diária persistida separada das cotas mensais."""
        path = self._path.with_name(f"{self._path.stem}-daily{self._path.suffix}")
        with self._lock:
            limit = self.limit(server)
            now = self._clock()
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            day = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                saved = {"day": day, "counts": {}}
            except (OSError, UnicodeError, json.JSONDecodeError):
                raise BudgetExceeded("orçamento diário indisponível") from None
            if (
                not isinstance(saved, dict)
                or not isinstance(saved.get("day"), str)
                or not isinstance(saved.get("counts"), dict)
                or any(
                    not isinstance(key, str)
                    or not isinstance(value, int)
                    or isinstance(value, bool)
                    or value < 0
                    for key, value in saved["counts"].items()
                )
            ):
                raise BudgetExceeded("orçamento diário indisponível")
            counts = saved["counts"] if saved["day"] == day else {}
            used = counts.get(server, 0)
            if used >= limit:
                raise BudgetExceeded(f"cota diária de {server} esgotada")
            counts[server] = used + 1
            self._write_daily(path, day, counts)

    @staticmethod
    def _write_daily(path: Path, day: str, counts: dict[str, int]) -> None:
        """Grava a cota diária com substituição atômica."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = temporary.name
                json.dump({"day": day, "counts": counts}, temporary)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None and os.path.exists(temporary_path):
                os.unlink(temporary_path)

    def limit(self, server: str) -> int:
        """Retorna o limite configurado ou recusa um servidor desconhecido."""
        try:
            return self._limits[server]
        except KeyError:
            raise ValueError("servidor sem limite de orçamento configurado") from None

    def _month(self) -> str:
        """Formata o mês do relógio injetado em UTC; valores ingênuos são tratados como UTC."""
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc).strftime("%Y-%m")

    def _read(self, current_month: str) -> tuple[str, dict[str, int], set[str]]:
        """Lê e valida o estado; arquivo presente e inválido nunca libera chamadas."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return current_month, {}, set()
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise BudgetExceeded("orçamento indisponível") from None
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("month"), str)
            or not isinstance(raw.get("counts"), dict)
            or not isinstance(raw.get("warned"), list)
            or any(
                not isinstance(key, str)
                or not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
                for key, value in raw["counts"].items()
            )
            or any(not isinstance(server, str) for server in raw["warned"])
        ):
            raise BudgetExceeded("orçamento indisponível")
        return raw["month"], raw["counts"], set(raw["warned"])

    def _write(self, month: str, counts: dict[str, int], warned: set[str]) -> None:
        """Grava com fsync em temporário único e substitui o estado atomicamente."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = temporary.name
                temporary.write(
                    json.dumps({"month": month, "counts": counts, "warned": sorted(warned)})
                )
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, self._path)
        finally:
            if temporary_path is not None and os.path.exists(temporary_path):
                os.unlink(temporary_path)


class BudgetWarning:
    """Aviso de 80% ao operador; `bind` liga o envio depois que o Telegram existe."""

    def __init__(self) -> None:
        """Começa sem destino: o aviso fica só no log até o `bind`."""
        self._notify: Callable[[str], None] | None = None

    def bind(self, notify: Callable[[str], None]) -> None:
        """Define como avisar o operador."""
        self._notify = notify

    def __call__(self, server: str, used: int, limit: int) -> None:
        """Usável como `on_warn` do `MonthlyBudget`."""
        if self._notify is not None:
            self._notify(f"Aviso: {server} chegou a 80% da cota do mês ({used}/{limit}).")
