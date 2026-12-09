"""Heartbeat do Chargar: rotinas (ex.: resumo da manhã) que entram na fila do modelo.

Cada rotina tem nome, hora local `HH:MM`, dias da semana (vazio = todo dia) e um pedido em texto.
No horário, o pedido é tratado como se o dono o tivesse enviado: o modelo responde ao dono e
qualquer escrita ainda passa pelo cartão do `write_gate`. Uma rotina roda no máximo uma vez por
dia; se o serviço estava fora do ar além da janela de tolerância, o dia é pulado. O arquivo é
relido a cada verificação, então rotina criada pelo chat (`rotina_tools`) vale sem reiniciar.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAYS = ("seg", "ter", "qua", "qui", "sex", "sab", "dom")  # índice = datetime.weekday()
GRACE = timedelta(minutes=15)
_POLL_SECONDS = 30.0


class RoutineError(ValueError):
    """Arquivo de rotinas com item inválido."""


@dataclass(frozen=True)
class Routine:
    """Pedido recorrente: `at` é a hora local `HH:MM`; `days` são índices de weekday (vazio = todo dia)."""

    name: str
    at: str
    request: str
    days: tuple[int, ...] = ()


def load_routines(path: Path) -> list[Routine]:
    """Lê o JSON de rotinas; arquivo ausente significa nenhuma rotina."""
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RoutineError("arquivo de rotinas não é JSON válido") from error
    if not isinstance(items, list):
        raise RoutineError("arquivo de rotinas deve ser uma lista")
    routines: list[Routine] = []
    for item in items:
        name = str(item.get("nome", "")).strip() if isinstance(item, dict) else ""
        at = str(item.get("hora", "")) if isinstance(item, dict) else ""
        request = str(item.get("pedido", "")).strip() if isinstance(item, dict) else ""
        if not name or not request or not _TIME.match(at):
            raise RoutineError("rotina precisa de nome, hora HH:MM e pedido")
        raw_days = item.get("dias", []) if isinstance(item, dict) else []
        try:
            days = tuple(sorted({DAYS.index(str(day).strip().lower()) for day in raw_days}))
        except (ValueError, TypeError) as error:
            raise RoutineError("dias devem ser seg, ter, qua, qui, sex, sab ou dom") from error
        routines.append(Routine(name, at, request, days))
    return routines


def state_path(path: Path) -> Path:
    """Arquivo do que já rodou hoje, ao lado do arquivo de rotinas."""
    return path.with_name("rotinas-estado.json")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def save_routines(path: Path, routines: list[Routine]) -> None:
    """Grava a lista inteira (gravação atômica)."""
    items = [
        {"nome": r.name, "hora": r.at, "pedido": r.request}
        | ({"dias": [DAYS[d] for d in r.days]} if r.days else {})
        for r in routines
    ]
    _atomic_write(path, json.dumps(items, ensure_ascii=False, indent=2))


def add_routine(path: Path, routine: Routine, now: datetime) -> None:
    """Cria ou troca a rotina de mesmo nome. Hora que já passou hoje só vale a partir de amanhã."""
    if not routine.name or not routine.request or not _TIME.match(routine.at):
        raise RoutineError("rotina precisa de nome, hora HH:MM e pedido")
    others = [r for r in load_routines(path) if r.name != routine.name]
    save_routines(path, [*others, routine])
    hour, minute = (int(part) for part in routine.at.split(":"))
    if now.replace(hour=hour, minute=minute, second=0, microsecond=0) <= now:
        done = _read_state(state_path(path))
        done[routine.name] = now.date().isoformat()
        _atomic_write(state_path(path), json.dumps(done))


def remove_routine(path: Path, name: str) -> bool:
    """Apaga a rotina pelo nome; `False` se não existia."""
    routines = load_routines(path)
    kept = [r for r in routines if r.name != name]
    if len(kept) == len(routines):
        return False
    save_routines(path, kept)
    return True


def _read_state(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def due_routines(routines: list[Routine], now: datetime, done: dict[str, str]) -> list[Routine]:
    """Rotinas cuja hora passou há no máximo `GRACE` e que ainda não rodaram hoje."""
    today = now.date().isoformat()
    due: list[Routine] = []
    for routine in routines:
        if routine.days and now.weekday() not in routine.days:
            continue
        hour, minute = (int(part) for part in routine.at.split(":"))
        start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if start <= now <= start + GRACE and done.get(routine.name) != today:
            due.append(routine)
    return due


class Heartbeat:
    """Verifica a cada 30 s as rotinas devidas e entrega o pedido a `submit`."""

    def __init__(
        self,
        routines_path: Path,
        submit: Callable[[str], None],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._path = routines_path
        self._submit = submit
        self._state_path = state_path(routines_path)
        self._clock = clock
        self._stop = threading.Event()

    def tick(self) -> None:
        """Relê o arquivo e dispara as rotinas devidas; só marca como feita se a entrega não falhou."""
        try:
            routines = load_routines(self._path)
        except RoutineError as error:
            _LOGGER.warning("rotinas ignoradas: %s", error)
            return
        done = _read_state(self._state_path)
        for routine in due_routines(routines, self._clock(), done):
            try:
                self._submit(routine.request)
            except Exception as error:  # a próxima verificação tenta de novo, dentro da janela
                _LOGGER.warning(
                    "falha ao disparar rotina %s: %s", routine.name, type(error).__name__
                )
                continue
            done[routine.name] = self._clock().date().isoformat()
            _atomic_write(self._state_path, json.dumps(done))
            _LOGGER.info("rotina %s disparada", routine.name)

    def start(self) -> threading.Thread:
        """Sobe a thread daemon do heartbeat."""

        def loop() -> None:
            while not self._stop.wait(_POLL_SECONDS):
                try:
                    self.tick()
                except Exception as error:  # o heartbeat nunca derruba o bot
                    _LOGGER.error("falha no heartbeat: %s", type(error).__name__)

        thread = threading.Thread(target=loop, name="heartbeat", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        """Pede o fim da thread."""
        self._stop.set()


def routines_file(values: Mapping[str, str]) -> Path:
    """`CHARGAR_ROTINAS_FILE` (padrão `var/rotinas.json`)."""
    return Path(values.get("CHARGAR_ROTINAS_FILE", "").strip() or "var/rotinas.json")


def sao_paulo_now() -> datetime:
    """Agora em São Paulo (sem fuso), não o relógio da VM."""
    return datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None)


def heartbeat_from_env(values: Mapping[str, str], submit: Callable[[str], None]) -> Heartbeat:
    """Heartbeat sobre o arquivo de rotinas, que pode nascer depois, pelo chat."""
    return Heartbeat(routines_file(values), submit, clock=sao_paulo_now)
