"""Testes do servidor de ASR local: contrato multipart, erros e recusas, sem carregar o Whisper."""

import http.client
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from central_ia.asr_server import AsrError, check_duration, extract_file, make_handler

BOUNDARY = "----teste"
TOKEN = "-".join(["token", "de", "teste"])


def _multipart(audio: bytes, field: str = "file") -> tuple[bytes, str]:
    body = (
        (
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="model"\r\n\r\nx\r\n'
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{field}"; filename="a.ogg"\r\n'
            "Content-Type: audio/ogg\r\n\r\n"
        ).encode()
        + audio
        + f"\r\n--{BOUNDARY}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={BOUNDARY}"


def test_extract_file_returns_exact_bytes():
    audio = b"OggS\x00\xff\r\n--binario"
    body, ctype = _multipart(audio)
    assert extract_file(ctype, body) == audio


@pytest.mark.parametrize("ctype", ["application/json", "text/plain"])
def test_extract_file_rejects_non_multipart(ctype):
    with pytest.raises(AsrError):
        extract_file(ctype, b"{}")


def test_extract_file_rejects_missing_file_field():
    body, ctype = _multipart(b"abc", field="outro")
    with pytest.raises(AsrError):
        extract_file(ctype, body)


@pytest.fixture
def server():
    calls: list[bytes] = []

    def fake(audio: bytes) -> str:
        calls.append(audio)
        if audio == b"boom":
            raise RuntimeError("segredo-do-modelo")
        return "olá mundo"

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(fake, TOKEN))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}", calls
    httpd.shutdown()
    httpd.server_close()


def _post(
    url: str, path: str, body: bytes, ctype: str, token: str | None = TOKEN
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=5)
    try:
        headers = {"Content-Type": ctype}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection.request("POST", path, body, headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_transcription_returns_json_text(server):
    url, calls = server
    body, ctype = _multipart(b"OggS-audio")
    status, payload = _post(url, "/v1/audio/transcriptions", body, ctype)
    assert status == 200 and "olá mundo".encode() in payload
    assert calls == [b"OggS-audio"]


def test_unknown_route_and_bad_requests_never_reach_the_model(server):
    url, calls = server
    body, ctype = _multipart(b"x")
    assert _post(url, "/v1/outra", body, ctype)[0] == 404
    assert _post(url, "/v1/audio/transcriptions", b"{}", "application/json")[0] == 400
    assert calls == []


def test_internal_error_is_500_without_leaking_details(server):
    url, _ = server
    body, ctype = _multipart(b"boom")
    status, payload = _post(url, "/v1/audio/transcriptions", body, ctype)
    assert status == 500 and b"segredo-do-modelo" not in payload


@pytest.mark.parametrize("token", [None, "errado", ""])
def test_missing_or_wrong_token_is_401_before_the_model(server, token):
    url, calls = server
    body, ctype = _multipart(b"x")
    assert _post(url, "/v1/audio/transcriptions", body, ctype, token)[0] == 401
    assert calls == []


def test_handler_refuses_empty_token():
    with pytest.raises(ValueError):
        make_handler(lambda audio: "", "")


def _wav(seconds: float) -> bytes:
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(bytes(2) * int(8000 * seconds))
    return buffer.getvalue()


def test_check_duration_accepts_short_and_rejects_long_or_garbage():
    check_duration(_wav(1))
    with pytest.raises(AsrError):
        check_duration(_wav(301))
    with pytest.raises(AsrError):
        check_duration(b"isto nao e audio")


def _flac_declaring_one_second() -> bytes:
    """FLAC de 301 s de silêncio com o total de amostras do STREAMINFO adulterado para 1 s."""
    import io

    import av

    buffer = io.BytesIO()
    with av.open(buffer, "w", format="flac") as out:
        stream = out.add_stream("flac", rate=8000)
        stream.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=8000)
        frame.sample_rate = 8000
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for index in range(301):
            frame.pts = index * 8000
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    data = bytearray(buffer.getvalue())
    info = data.index(b"fLaC") + 8  # início do STREAMINFO
    data[info + 13] &= 0xF0  # nibble alto do total de amostras (36 bits) fica; baixo zera
    data[info + 14 : info + 18] = (8000).to_bytes(4, "big")
    return bytes(data)


def test_check_duration_counts_decoded_audio_not_declared_duration():
    with pytest.raises(AsrError):
        check_duration(_flac_declaring_one_second())


def test_log_has_only_the_exception_type(server, caplog):
    url, _ = server
    body, ctype = _multipart(b"boom")
    with caplog.at_level("ERROR"):
        _post(url, "/v1/audio/transcriptions", body, ctype)
    assert "RuntimeError" in caplog.text and "segredo-do-modelo" not in caplog.text


def test_slow_client_does_not_block_other_requests(server):
    import socket

    url, _ = server
    host, port = url.removeprefix("http://").split(":")
    slow = socket.create_connection((host, int(port)))
    slow.sendall(b"POST /v1/audio/transcriptions HTTP/1.1\r\nHost: x\r\n")  # cabeçalhos incompletos
    try:
        body, ctype = _multipart(b"ok")
        assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == 200
    finally:
        slow.close()


def test_audio_near_the_client_limit_is_accepted(server):
    from central_ia.asr_server import MAX_AUDIO_BYTES

    url, calls = server
    body, ctype = _multipart(b"a" * MAX_AUDIO_BYTES)
    assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == 200
    assert len(calls[0]) == MAX_AUDIO_BYTES


@contextmanager
def _running_server(transcribe, **limits):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(transcribe, TOKEN, **limits))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _pending_request(url, audio):
    connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=3)
    body, ctype = _multipart(audio)
    connection.request(
        "POST",
        "/v1/audio/transcriptions",
        body,
        {"Content-Type": ctype, "Authorization": f"Bearer {TOKEN}"},
    )
    return connection


def _observe_queued(monkeypatch):
    """Sincroniza o teste após a leitura do segundo áudio, antes de disputar o modelo."""
    from central_ia import asr_server

    queued = threading.Event()

    def extract(ctype, body):
        audio = extract_file(ctype, body)
        if audio == b"queued":
            queued.set()
        return audio

    monkeypatch.setattr(asr_server, "extract_file", extract)
    return queued


def test_quinta_requisicao_recebe_503_sem_ler_corpo(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    queued = _observe_queued(monkeypatch)
    calls = []

    def transcribe(audio):
        calls.append(audio)
        entered.set()
        assert release.wait(5)
        return "ok"

    with _running_server(transcribe, max_pending=2) as url:
        first = _pending_request(url, b"first")
        second = None
        excess = http.client.HTTPConnection(url.removeprefix("http://"), timeout=1)
        try:
            assert entered.wait(2)
            second = _pending_request(url, b"queued")
            assert queued.wait(2)
            excess.putrequest("POST", "/v1/audio/transcriptions")
            excess.putheader("Authorization", f"Bearer {TOKEN}")
            excess.putheader("Content-Length", "1000")
            excess.endheaders()  # nenhum byte do corpo: só a admissão pode responder
            response = excess.getresponse()
            assert response.status == 503
            assert json.loads(response.read()) == {"error": "ocupado"}
            assert calls == [b"first"]
            release.set()
            assert first.getresponse().status == 200
            assert second.getresponse().status == 200
            assert calls == [b"first", b"queued"]
        finally:
            release.set()
            first.close()
            if second:
                second.close()
            excess.close()


def test_espera_acima_do_prazo_recebe_503(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    queued = _observe_queued(monkeypatch)
    calls = []

    def transcribe(audio):
        calls.append(audio)
        entered.set()
        assert release.wait(5)
        return "ok"

    with _running_server(transcribe, max_pending=2, queue_wait_s=0.2) as url:
        first = _pending_request(url, b"first")
        second = None
        try:
            assert entered.wait(2)
            second = _pending_request(url, b"queued")
            assert queued.wait(2)
            response = second.getresponse()
            assert response.status == 503
            assert json.loads(response.read()) == {"error": "ocupado"}
            assert calls == [b"first"]
            release.set()
            assert first.getresponse().status == 200
            body, ctype = _multipart(b"after")
            assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == 200
        finally:
            release.set()
            first.close()
            if second:
                second.close()


@pytest.mark.parametrize(
    "error, status", [(RuntimeError("interno"), 500), (AsrError("inválido"), 400)]
)
def test_vaga_liberada_apos_erro_e_apos_desconexao(error, status):
    def transcribe(audio):
        if audio == b"bad":
            raise error
        return "ok"

    with _running_server(transcribe, max_pending=1) as url:
        body, ctype = _multipart(b"bad")
        assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == status
        body, ctype = _multipart(b"good")
        assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == 200


def test_desconexao_na_fila_libera_vaga_no_prazo(monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    queued = _observe_queued(monkeypatch)
    calls = []
    original_finish = BaseHTTPRequestHandler.finish

    def finish(self):
        try:
            original_finish(self)
        finally:
            finished.set()

    # Observa a saída da thread HTTP, sem substituir a admissão nem o lock.
    monkeypatch.setattr("http.server.BaseHTTPRequestHandler.finish", finish)

    def transcribe(audio):
        calls.append(audio)
        entered.set()
        assert release.wait(5)
        return "ok"

    with _running_server(transcribe, max_pending=2, queue_wait_s=0.2) as url:
        first = _pending_request(url, b"first")
        second = None
        try:
            assert entered.wait(2)
            second = _pending_request(url, b"queued")
            assert queued.wait(2)
            second.close()
            assert finished.wait(2)
            # Com a primeira ainda ocupada, uma entrada inválida obtém 400, não 503.
            assert _post(url, "/v1/audio/transcriptions", b"{}", "application/json")[0] == 400
            assert calls == [b"first"]
        finally:
            release.set()
            first.close()
            if second:
                second.close()


@pytest.mark.parametrize("length, expected", [("inválido", 411), ("0", 413), ("999999999", 413)])
def test_admissao_liberada_apos_recusa_do_cabecalho(length, expected):
    with _running_server(lambda audio: "ok", max_pending=1) as url:
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=3)
        try:
            connection.putrequest("POST", "/v1/audio/transcriptions")
            connection.putheader("Authorization", f"Bearer {TOKEN}")
            connection.putheader("Content-Length", length)
            connection.endheaders()
            response = connection.getresponse()
            assert response.status == expected
            response.read()
            body, ctype = _multipart(b"good")
            assert _post(url, "/v1/audio/transcriptions", body, ctype)[0] == 200
        finally:
            connection.close()
