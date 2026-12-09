"""Testes do heartbeat de rotinas do Chargar."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from central_ia.rotinas import (
    Heartbeat,
    Routine,
    RoutineError,
    add_routine,
    due_routines,
    heartbeat_from_env,
    load_routines,
    remove_routine,
    save_routines,
)

MORNING = Routine(name="manha", at="07:30", request="Resuma minha agenda de hoje.")


def test_due_inside_grace_window_and_not_done_today() -> None:
    now = datetime(2026, 12, 5, 7, 40)
    assert due_routines([MORNING], now, {}) == [MORNING]


def test_not_due_before_time() -> None:
    assert due_routines([MORNING], datetime(2026, 12, 5, 7, 29), {}) == []


def test_not_due_after_grace_window() -> None:
    """Serviço fora do ar até depois da janela: pula, não dispara resumo velho."""
    now = datetime(2026, 12, 5, 7, 30) + timedelta(minutes=16)
    assert due_routines([MORNING], now, {}) == []


def test_not_due_when_already_ran_today() -> None:
    now = datetime(2026, 12, 5, 7, 31)
    assert due_routines([MORNING], now, {"manha": "2026-12-05"}) == []


def test_due_again_next_day() -> None:
    now = datetime(2026, 12, 6, 7, 31)
    assert due_routines([MORNING], now, {"manha": "2026-12-05"}) == [MORNING]


def test_load_routines_reads_file(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    path.write_text(
        json.dumps([{"nome": "manha", "hora": "07:30", "pedido": "Oi"}]), encoding="utf-8"
    )
    assert load_routines(path) == [Routine("manha", "07:30", "Oi")]


def test_load_routines_missing_file_is_empty(tmp_path: Path) -> None:
    assert load_routines(tmp_path / "nao-existe.json") == []


@pytest.mark.parametrize(
    "item",
    [
        {"nome": "x", "hora": "25:00", "pedido": "Oi"},
        {"nome": "x", "hora": "7h", "pedido": "Oi"},
        {"nome": "", "hora": "07:30", "pedido": "Oi"},
        {"nome": "x", "hora": "07:30", "pedido": " "},
    ],
)
def test_load_routines_rejects_invalid(tmp_path: Path, item: dict[str, str]) -> None:
    path = tmp_path / "rotinas.json"
    path.write_text(json.dumps([item]), encoding="utf-8")
    with pytest.raises(RoutineError):
        load_routines(path)


def _beat(tmp_path: Path, sent: list, now: datetime, routines=(MORNING,)) -> Heartbeat:
    path = tmp_path / "rotinas.json"
    save_routines(path, list(routines))
    return Heartbeat(path, sent.append, clock=lambda: now)


def test_tick_submits_once_and_persists_state(tmp_path: Path) -> None:
    sent: list[str] = []
    beat = _beat(tmp_path, sent, datetime(2026, 12, 5, 7, 31))
    beat.tick()
    beat.tick()
    assert sent == ["Resuma minha agenda de hoje."]
    # Reinício do serviço no mesmo dia não repete.
    again = Heartbeat(
        tmp_path / "rotinas.json", sent.append, clock=lambda: datetime(2026, 12, 5, 7, 35)
    )
    again.tick()
    assert len(sent) == 1


def test_tick_failure_does_not_mark_done(tmp_path: Path) -> None:
    calls: list[str] = []

    def flaky(text: str) -> None:
        calls.append(text)
        if len(calls) == 1:
            raise OSError("fila indisponível")

    path = tmp_path / "rotinas.json"
    save_routines(path, [MORNING])
    beat = Heartbeat(path, flaky, clock=lambda: datetime(2026, 12, 5, 7, 31))
    beat.tick()
    beat.tick()
    assert len(calls) == 2


def test_tick_rereads_file_so_new_routine_needs_no_restart(tmp_path: Path) -> None:
    sent: list[str] = []
    beat = Heartbeat(
        tmp_path / "rotinas.json", sent.append, clock=lambda: datetime(2026, 12, 5, 7, 31)
    )
    beat.tick()  # arquivo ainda não existe
    assert sent == []
    save_routines(tmp_path / "rotinas.json", [MORNING])
    beat.tick()
    assert sent == [MORNING.request]


def test_tick_with_corrupt_file_does_not_raise(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    path.write_text("{quebrado", encoding="utf-8")
    Heartbeat(path, print, clock=lambda: datetime(2026, 12, 5, 7, 31)).tick()


def test_days_restrict_weekdays() -> None:
    weekdays = Routine("util", "08:00", "Oi", days=(0, 1, 2, 3, 4))
    assert due_routines([weekdays], datetime(2026, 12, 7, 8, 1), {}) == [weekdays]  # segunda
    assert due_routines([weekdays], datetime(2026, 12, 6, 8, 1), {}) == []  # domingo


def test_days_roundtrip_through_file(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    save_routines(path, [Routine("util", "08:00", "Oi", days=(0, 4))])
    assert json.loads(path.read_text(encoding="utf-8"))[0]["dias"] == ["seg", "sex"]
    assert load_routines(path)[0].days == (0, 4)


def test_load_rejects_unknown_day(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    path.write_text(
        json.dumps([{"nome": "x", "hora": "07:30", "pedido": "Oi", "dias": ["segunda"]}]),
        encoding="utf-8",
    )
    with pytest.raises(RoutineError):
        load_routines(path)


def test_add_replaces_same_name_and_remove(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    now = datetime(2026, 12, 5, 6, 0)
    add_routine(path, MORNING, now)
    add_routine(path, Routine("manha", "08:00", "Outro"), now)
    assert load_routines(path) == [Routine("manha", "08:00", "Outro")]
    assert remove_routine(path, "manha") is True
    assert remove_routine(path, "manha") is False
    assert load_routines(path) == []


def test_add_rejects_invalid(tmp_path: Path) -> None:
    with pytest.raises(RoutineError):
        add_routine(tmp_path / "r.json", Routine("x", "7h", "Oi"), datetime(2026, 12, 5, 6, 0))


def test_add_with_time_already_passed_waits_until_tomorrow(tmp_path: Path) -> None:
    """Criar às 07:35 uma rotina das 07:30 não dispara na hora (ainda estaria na janela de 15 min)."""
    sent: list[str] = []
    path = tmp_path / "rotinas.json"
    add_routine(path, MORNING, datetime(2026, 12, 5, 7, 35))
    Heartbeat(path, sent.append, clock=lambda: datetime(2026, 12, 5, 7, 36)).tick()
    assert sent == []
    Heartbeat(path, sent.append, clock=lambda: datetime(2026, 12, 6, 7, 31)).tick()
    assert sent == [MORNING.request]


def test_heartbeat_from_env_uses_configured_file(tmp_path: Path) -> None:
    path = tmp_path / "rotinas.json"
    save_routines(path, [MORNING])
    assert heartbeat_from_env({"CHARGAR_ROTINAS_FILE": str(path)}, print) is not None
