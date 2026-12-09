"""GIF de espera: contrato da API, relógio controlado e falhas sem bloquear texto."""

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from central_ia import telegram_runtime as runtime
from central_ia.telegram import TelegramClient, TelegramError
from tests.test_telegram import _OWNER, _client
from tests.test_telegram_runtime import _ENV, _update


def test_send_animation_uploads_gif_and_returns_message_id(tmp_path):
    """O GIF deve usar o campo animation, com MIME correto e ID para exclusão."""
    gif = tmp_path / "espera.gif"
    gif.write_bytes(b"GIF89a" + b"\x00" * 10)
    client, seen = _client({"ok": True, "result": {"message_id": 701}})

    assert client.send_animation(str(_OWNER), gif) == 701
    request = seen[0][0]
    assert request.path.endswith("/sendAnimation")
    assert b'name="animation"; filename="espera.gif"' in request.data
    assert b"Content-Type: image/gif" in request.data
    assert gif.read_bytes() in request.data
    assert str(_OWNER).encode() in request.data


@pytest.mark.parametrize("content", [b"", b"not a GIF", b"GIF89a" + b"x" * (5 * 1024 * 1024)])
def test_send_animation_rejects_invalid_gif_before_network(tmp_path, content):
    """Arquivos inválidos não chegam à API."""
    gif = tmp_path / "espera.gif"
    gif.write_bytes(content)
    client, seen = _client()
    with pytest.raises(TelegramError):
        client.send_animation(str(_OWNER), gif)
    assert seen == []


def test_delete_message_uses_the_saved_identifier():
    """Excluir o GIF deve preservar chat e ID devolvido pelo envio."""
    client, seen = _client({"ok": True, "result": True})
    client.delete_message(str(_OWNER), 701)
    assert seen[0][0].path.endswith("/deleteMessage")
    assert json.loads(seen[0][0].data) == {"chat_id": _OWNER, "message_id": 701}


@pytest.mark.parametrize("message_id", [True, -1, "701"])
def test_delete_message_rejects_invalid_identifier(message_id):
    """IDs inválidos são recusados antes da chamada externa."""
    client, seen = _client()
    with pytest.raises(TelegramError):
        client.delete_message(str(_OWNER), message_id)
    assert seen == []


@pytest.mark.parametrize(
    "case, kind",
    [
        (case, "text")
        for case in (
            "fast",
            "slow",
            "send_error",
            "send_unknown",
            "delete_once",
            "delete_error",
            "send_blocked",
            "delete_blocked",
        )
    ]
    + [("slow", "photo"), ("slow", "voice")],
)
def test_wait_animation_lifecycle_never_blocks_answer(case, kind, monkeypatch, caplog):
    """Aos oito segundos envia uma vez; a resposta não aguarda upload nem exclusão."""
    now = [0.0]
    due, waiting, attempted, answered, deleting, release = (threading.Event() for _ in range(6))
    threads, trace, deadlines, deletions = [], [], [], []

    class StopEvent:
        def __init__(self):
            self.event = threading.Event()

        def wait(self, timeout=None):
            if timeout is not None and timeout > 4:
                deadlines.append(now[0] + timeout)
                waiting.set()
                assert due.wait(5)
                return self.event.is_set()
            return self.event.wait(timeout)

        def set(self):
            self.event.set()
            due.set()

    def thread(**kwargs):
        result = threading.Thread(**kwargs)
        threads.append(result)
        return result

    def animate(sender, path, *, on_start=None):
        if on_start is not None:
            on_start()
        trace.append((now[0], "gif"))
        attempted.set()
        if case == "send_error":
            raise TelegramError("detalhe privado")
        if case == "send_unknown":
            raise TelegramError("detalhe privado", delivery_unknown=True)
        if case == "send_blocked":
            assert release.wait(5)
        return 701

    def delete(sender, message_id):
        deletions.append(message_id)
        deleting.set()
        if case == "delete_blocked":
            assert release.wait(5)
        if case == "delete_error" or (case == "delete_once" and len(deletions) == 1):
            raise TelegramError("detalhe privado")
        trace.append((now[0], "delete"))

    def send(sender, text):
        if text == "resposta":
            trace.append((now[0], "answer"))
            answered.set()

    def work(*args):
        assert waiting.wait(2)
        now[0] = 7.99 if case == "fast" else 8.0
        if case != "fast":
            due.set()
            assert attempted.wait(2)
        return "resposta"

    client = Mock(spec=TelegramClient)
    client.send_animation = Mock(side_effect=animate)
    client.delete_message = Mock(side_effect=delete)
    client.send_message.side_effect = send
    client.set_reaction.side_effect = lambda sender, mid, emoji="👀": trace.append((now[0], emoji))
    model = Mock()
    model.reply.side_effect = work if kind == "text" else lambda text: "resposta"
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    media = Mock()
    media.describe.side_effect = work
    media.transcribe.side_effect = work
    monkeypatch.setattr(
        runtime, "threading", SimpleNamespace(Event=StopEvent, Thread=thread, Lock=threading.Lock)
    )
    monkeypatch.setattr(runtime.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(runtime, "TelegramClient", lambda config: client)
    monkeypatch.setattr(runtime, "_build_conversation", lambda *args: model)
    monkeypatch.setattr(runtime, "LocalMedia", lambda values: media)
    monkeypatch.setattr(runtime, "download_media", lambda *args: (kind, b"x", "x"))
    update = _update(1, "pergunta")
    if kind != "text":
        del update["message"]["text"]
        update["message"][kind] = [] if kind == "photo" else {}
    client.get_updates.return_value = [update]
    poller = runtime.build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"})
    driver = threading.Thread(target=poller.poll_once)
    try:
        driver.start()
        assert answered.wait(2), "o GIF não pode atrasar a resposta"
        if case == "delete_blocked":
            assert deleting.wait(2)
    finally:
        release.set()
        due.set()
        driver.join(3)
        for worker in threads:
            worker.join(3)

    assert not driver.is_alive() and all(not worker.is_alive() for worker in threads)
    assert deadlines == [8.0]
    assert trace[0] == (0.0, "👀")
    if case == "fast":
        client.send_animation.assert_not_called()
        client.delete_message.assert_not_called()
    else:
        assert client.send_animation.call_count == 1
        assert client.send_animation.call_args.args == (
            str(_OWNER),
            Path(runtime.__file__).resolve().parents[1] / "assets/chargar-espera.gif",
        )
        assert (8.0, "gif") in trace
        if case in {"send_error", "send_unknown"}:
            client.delete_message.assert_not_called()
        else:
            assert client.delete_message.call_count == (
                2 if case in {"delete_once", "delete_error"} else 1
            )
            assert all(
                call.args == (str(_OWNER), 701) for call in client.delete_message.call_args_list
            )
    assert trace.count((now[0], "answer")) == 1
    if case in {"send_error", "send_unknown", "delete_once", "delete_error"}:
        assert "WARNING" in caplog.text
        assert "detalhe privado" not in caplog.text
    assert ("entrega incerta" in caplog.text) == (case == "send_unknown")


def test_send_animation_announces_entry_before_any_http(tmp_path, monkeypatch):
    """A trava de início deve ser liberada antes de uma chamada de rede bloqueante."""
    gif = tmp_path / "espera.gif"
    gif.write_bytes(b"GIF89a" + b"\x00" * 10)
    client, _ = _client({"ok": True, "result": {"message_id": 701}})
    started = []
    original = client._opener

    def opener(request, timeout):
        assert started == [True]
        return original(request, timeout)

    monkeypatch.setattr(client, "_opener", opener)
    assert client.send_animation(str(_OWNER), gif, on_start=lambda: started.append(True)) == 701


def test_answer_wins_between_stop_check_and_animation_call(monkeypatch):
    """Pausa após ler o evento real: a resposta sai antes de liberar o envio do GIF."""
    due, checked, resume, answered = (threading.Event() for _ in range(4))
    workers = []

    class StopEvent:
        def __init__(self):
            self.event = threading.Event()

        def wait(self, timeout=None):
            if timeout is not None and timeout > 4:
                assert due.wait(3)
                return self.event.is_set()
            result = self.event.wait(timeout)
            if (
                timeout == 0
                and not result
                and not checked.is_set()
                and threading.current_thread().name == "telegram-wait-animation"
            ):
                checked.set()
                assert resume.wait(3)
            return result

        def set(self):
            self.event.set()

    def thread(**kwargs):
        result = threading.Thread(**kwargs)
        workers.append(result)
        return result

    def reply(text):
        due.set()
        assert checked.wait(2)
        return "resposta"

    client = Mock(spec=TelegramClient)
    client.send_message.side_effect = lambda sender, text: answered.set()
    client.get_updates.return_value = [_update(1, "pergunta")]
    model = Mock()
    model.reply.side_effect = reply
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    monkeypatch.setattr(
        runtime, "threading", SimpleNamespace(Event=StopEvent, Thread=thread, Lock=threading.Lock)
    )
    monkeypatch.setattr(runtime, "TelegramClient", lambda config: client)
    monkeypatch.setattr(runtime, "_build_conversation", lambda *args: model)
    poller = runtime.build_poller(_ENV)
    driver = threading.Thread(target=poller.poll_once)
    try:
        driver.start()
        assert answered.wait(2), "a resposta precisa vencer antes de liberar a thread do GIF"
    finally:
        resume.set()
        due.set()
        driver.join(3)
        for worker in workers:
            worker.join(3)
    assert not driver.is_alive() and all(not worker.is_alive() for worker in workers)
    client.send_animation.assert_not_called()
