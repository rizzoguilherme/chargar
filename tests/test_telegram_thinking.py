"""Regressão de aviso tardio: relógio controlado, threads reais e APIs bloqueadas."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from central_ia import telegram_runtime as runtime
from central_ia.telegram import TelegramClient
from tests.test_telegram_runtime import _ENV, _update


@pytest.mark.parametrize("background", [False, True], ids=["sync", "queue"])
@pytest.mark.parametrize("kind", ["claude", "confirmation", "command"])
@pytest.mark.parametrize("boundary", ["typing", "thinking"])
def test_no_thinking_notice_after_response(background, kind, boundary, monkeypatch):
    now = [0.0]
    paused, release, finished = threading.Event(), threading.Event(), threading.Event()
    trace = []

    class StopEvent:
        def __init__(self):
            self.event = threading.Event()

        def wait(self, seconds=None):
            if seconds is None:
                return self.event.wait()
            if self.event.is_set():
                return True
            now[0] = 5.0
            return False

        def set(self):
            self.event.set()
            release.set()

    client = Mock(spec=TelegramClient)
    typing = [0]

    def action(sender):
        typing[0] += 1
        if boundary == "typing" and typing[0] == 2:
            paused.set()
            assert release.wait(2), "o indicador não foi encerrado"

    def send(sender, text):
        if text == "Pensando…":
            if boundary == "thinking":
                paused.set()
                assert release.wait(2), "o envio do aviso não foi aguardado"
            trace.append("thinking")
        else:
            trace.append("answer")

    def work(*args):
        assert paused.wait(2), "a fronteira concorrente não foi exercitada"
        return "resposta"

    bridge = Mock()
    bridge.local_tools.return_value = {}
    bridge.consult.side_effect = work
    gate = Mock()
    gate.local_tools.return_value = {}
    gate.handle_reply.side_effect = lambda text: work() if text == "CONFIRMO ESCRITA" else None
    client.send_chat_action.side_effect = action
    client.send_message.side_effect = send
    client.send_plain_message.side_effect = send
    client.set_reaction.side_effect = lambda sender, mid, emoji=None: (
        finished.set() if emoji in {"👍", "👎"} else None
    )
    command = {
        "claude": "/claude pergunta",
        "confirmation": "CONFIRMO ESCRITA",
        "command": "/maestri",
    }[kind]
    client.get_updates.return_value = [_update(1, command)]
    # Só o runtime usa o evento controlado; Thread e ThreadPoolExecutor mantêm eventos reais.
    monkeypatch.setattr(
        runtime,
        "threading",
        SimpleNamespace(Event=StopEvent, Thread=threading.Thread, Lock=threading.Lock),
    )
    monkeypatch.setattr(runtime.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(runtime, "TelegramClient", lambda config: client)
    monkeypatch.setattr(runtime, "_build_conversation", lambda *args: None)
    monkeypatch.setattr(runtime, "_build_agent_bridge", lambda *args: bridge)
    monkeypatch.setattr(runtime, "WriteGate", lambda: gate)
    monkeypatch.setattr(runtime, "_call_pc_tool", work)
    poller = runtime.build_poller(_ENV, background_chat=background)
    try:
        poller.poll_once()
        assert finished.wait(2), "o pedido não terminou"
    finally:
        release.set()
    assert trace.count("answer") == 1
    assert trace[-1] == "answer", trace
    if boundary == "typing":
        assert "thinking" not in trace
