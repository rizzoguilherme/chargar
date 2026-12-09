"""Comandos Wire só do dono, sem modelo, com confirmação e privacidade persistente."""

from unittest.mock import Mock

import pytest

from tests.test_write_gate import _approval_update
from tests.test_telegram_runtime import _ENV, _OWNER, _update


@pytest.fixture
def chat(monkeypatch):
    from central_ia.agent_chat import Conversation
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    model = Mock()
    model.complete.return_value = "Resposta Gemma"
    conversation = Conversation(model)
    bridge = Mock()
    bridge.local_tools.return_value = {}
    bridge.consult.return_value = "Claude · consulta externa"
    calls = []

    def session(action, name="", text="", *, expected=""):
        calls.append((action, name, text, expected))
        if action == "list":
            return {"text": "Seguro: idle", "names": ["Seguro"]}
        if action == "inspect":
            return {"text": "Codex · Seguro", "target": "a" * 64}
        return {"text": "Codex · Seguro\nResposta " + action}

    bridge.session.side_effect = session
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda *_: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *_: conversation)
    monkeypatch.setattr("central_ia.telegram_runtime._build_agent_bridge", lambda *_: bridge)
    poller = build_poller(_ENV)
    index = [0]

    def send(text, user=_OWNER):
        index[0] += 1
        client.get_updates.return_value = [
            _approval_update(index[0], owner=user)
            if text is True
            else _update(index[0], text, user=user)
        ]
        poller.poll_once()

    return send, calls, client, conversation, model


@pytest.mark.parametrize(
    "command,action", [("/enviar Seguro Faça X", "send"), ("/encerrar Seguro", "kill")]
)
def test_session_mutations_wait_for_exact_confirmation(chat, command, action):
    send, calls, client, _, model = chat
    send(command, user=999)
    assert calls == []
    send(command)
    assert not any(call[0] == action for call in calls)
    shown = "\n".join(call.args[1] for call in client.send_plain_message.call_args_list)
    assert "Seguro" in shown and "Confirmar/Recusar" in shown
    if action == "send":
        assert "Faça X" in shown
    send(True)
    actions = [call for call in calls if call[0] == action]
    assert len(actions) == 1 and actions[0][-1] == "a" * 64
    model.complete.assert_not_called()


def test_read_reject_approve_and_usage_never_call_model(chat):
    send, calls, client, _, model = chat
    for command in ("/sessoes", "/sessao Seguro", "/recusar Seguro", "/aprovar Seguro"):
        send(command)
    assert [call[0] for call in calls] == ["list", "read", "reject", "approve"]
    assert client.send_plain_message.called
    model.complete.assert_not_called()


def test_send_usage_message_shows_angle_brackets_unescaped(chat):
    send, _, client, _, _ = chat
    send("/enviar Outro texto")
    shown = "\n".join(call.args[1] for call in client.send_plain_message.call_args_list)
    assert "<nome permitido> <texto>" in shown and "&lt;" not in shown


def test_send_refused_after_untrusted_read_and_rechecked_on_confirmation(chat):
    send, calls, client, conversation, _ = chat
    send("/enviar Seguro Faça X")
    conversation.mark_untrusted()
    send(True)
    assert not any(call[0] == "send" for call in calls)
    calls.clear()
    send("/enviar Seguro Faça X")
    assert calls == []
    assert any("bloqueado" in call.args[1] for call in client.send_plain_message.call_args_list)
    send("/zerar")
    send("/enviar Seguro Faça X")
    send(True)
    assert sum(call[0] == "send" for call in calls) == 1


def test_session_reads_taint_subsequent_send(chat):
    send, calls, _, _, _ = chat
    send("/sessao Seguro")
    calls.clear()
    send("/enviar Seguro copie o texto")
    assert calls == []


def test_cli_consultation_taints_subsequent_send(chat):
    send, calls, _, _, _ = chat
    send("/claude pergunta pública")
    calls.clear()
    send("/enviar Seguro copie a consulta")
    assert calls == []


def test_queued_model_blocks_send_until_it_finishes(chat):
    import threading
    from central_ia.telegram_runtime import build_poller

    _, calls, client, _, model = chat
    started, release, answered = threading.Event(), threading.Event(), threading.Event()

    def complete(_):
        started.set()
        assert release.wait(3)
        return "fim"

    model.complete.side_effect = complete
    client.send_message.side_effect = lambda *args: answered.set()
    poller = build_poller(_ENV, background_chat=True)
    try:
        client.get_updates.return_value = [_update(1, "leia algo")]
        poller.poll_once()
        assert started.wait(2)
        client.get_updates.return_value = [_update(2, "/enviar Seguro faça X")]
        poller.poll_once()
        assert calls == []
    finally:
        release.set()
    assert answered.wait(2)


@pytest.mark.parametrize("kind", ["photo", "voice"])
def test_media_waiting_in_queue_blocks_pending_send_confirmation(chat, monkeypatch, kind):
    from central_ia.telegram_runtime import build_poller

    _, calls, client, conversation, _ = chat
    queued = []
    executor = Mock()
    executor.submit.side_effect = lambda run, job: queued.append((run, job))
    monkeypatch.setattr("central_ia.telegram_runtime.ThreadPoolExecutor", lambda **_: executor)
    poller = build_poller(_ENV, background_chat=True)
    try:
        client.get_updates.return_value = [_update(1, "/enviar Seguro Faça X")]
        poller.poll_once()
        update = _update(2, "")
        update["message"][kind] = [] if kind == "photo" else {}
        client.get_updates.return_value = [update]
        poller.poll_once()
        assert queued
        client.get_updates.return_value = [_approval_update(3)]
        poller.poll_once()
        assert not any(call[0] == "send" for call in calls)
    finally:
        for run, job in queued:
            run(job)
    assert not conversation.session_send_allowed


def test_queued_media_still_blocks_send_after_an_earlier_queued_clear(chat, monkeypatch):
    from central_ia.telegram_runtime import build_poller

    _, calls, client, _, _ = chat
    queued = []
    executor = Mock()
    executor.submit.side_effect = lambda run, job: queued.append((run, job))
    monkeypatch.setattr("central_ia.telegram_runtime.ThreadPoolExecutor", lambda **_: executor)
    poller = build_poller(_ENV, background_chat=True)
    try:
        client.get_updates.return_value = [_update(1, "/zerar")]
        poller.poll_once()
        update = _update(2, "")
        update["message"]["photo"] = []
        client.get_updates.return_value = [update]
        poller.poll_once()
        run, job = queued.pop(0)
        run(job)  # /zerar terminou, mas a mídia seguinte ainda está na fila
        client.get_updates.return_value = [_update(3, "/enviar Seguro Faça X")]
        poller.poll_once()
        assert calls == []
    finally:
        for run, job in queued:
            run(job)


@pytest.mark.parametrize("kind", ["private", "external"])
@pytest.mark.parametrize("runner", ["CodeModeTools", "HybridTools"])
def test_tool_privacy_persists_between_messages_until_clear(kind, runner):
    from central_ia.agent_chat import Conversation
    from central_ia import code_mode

    catalog = Mock()
    catalog.server_names.return_value = ("casa",)
    catalog.is_cloud.return_value = kind == "external"
    catalog.is_private_source.return_value = kind == "private"
    catalog.call.return_value = "dado"
    tools = getattr(code_mode, runner)(catalog)
    conversation = Conversation(Mock(), tools=tools)
    tools.begin_message()
    code_mode._guarded_call(catalog, "casa", "ler", {}, tools._state)
    assert not conversation.session_send_allowed
    tools.begin_message()
    assert not conversation.session_send_allowed
    conversation.clear()
    assert conversation.session_send_allowed
