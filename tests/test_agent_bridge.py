"""Testes HTTP da ponte de agentes, sem executar CLIs reais."""

from __future__ import annotations

import base64
import http.client
import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest

from central_ia.agent_bridge import make_handler
from central_ia.bridge_client import BridgeClient
from central_ia.bridge_types import BridgeError, BridgeFile, TaskResult

TOKEN = "token-de-teste"  # noqa: S105


@contextmanager
def server(tmp_path: Path, run, **limits):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(run, TOKEN, tmp_path, **limits))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def post(url: str, body: bytes, *, token: str | None = TOKEN, length: int | None = None):
    connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=4)
    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(body) if length is None else length),
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    connection.request("POST", "/v1/tasks", body, headers)
    response = connection.getresponse()
    result = response.status, json.loads(response.read() or b"{}")
    connection.close()
    return result


def body(kind: str = "imagem", prompt: str = "pedido", agente: object = None) -> bytes:
    data = {"kind": kind, "prompt": prompt, "timeout_s": 2}
    if agente is not None:
        data["agente"] = agente
    return json.dumps(data).encode()


def test_sem_token_401_antes_do_corpo(tmp_path):
    with server(tmp_path, lambda *_: pytest.fail("runner chamado")) as url:
        assert post(url, b"", token=None, length=1000)[0] == 401


@pytest.mark.parametrize(
    "payload, status",
    [
        pytest.param(body("outro"), 400, id="kind-invalido"),
        pytest.param(body("pesquisa"), 400, id="kind-pesquisa-recusado"),
        pytest.param(body("geral"), 400, id="kind-geral-recusado"),
        pytest.param(body("consulta"), 400, id="consulta-sem-agente"),
        pytest.param(body("consulta", agente="gemini"), 400, id="consulta-agente-desconhecido"),
        pytest.param(body("consulta", agente=7), 400, id="consulta-agente-nao-texto"),
        pytest.param(body(prompt="x" * 8001), 400, id="prompt-8001"),
        pytest.param(b"x" * 65537, 413, id="corpo-65537"),
    ],
)
def test_rejeita_entrada_invalida(tmp_path, payload, status):
    with server(tmp_path, lambda *_: pytest.fail("runner chamado")) as url:
        assert post(url, payload)[0] == status


def test_timeout_acima_do_teto_400(tmp_path):
    with server(tmp_path, lambda *_: pytest.fail("runner chamado")) as url:
        assert post(url, body().replace(b'"timeout_s": 2', b'"timeout_s": 601'))[0] == 400


def test_ok_devolve_texto_e_arquivos_em_b64(tmp_path):
    def run(request, out):
        file = out / "foto.png"
        file.write_bytes(b"png")
        return TaskResult("feito", (BridgeFile(file.name, str(file), 3),))

    with server(tmp_path, run) as url:
        status, result = post(url, body())
    assert status == 200
    assert result["text"] == "feito"
    assert result["files"][0]["b64"] == base64.b64encode(b"png").decode()


def test_tarefa_video_valida_modo_e_devolve_medicao(tmp_path):
    seen = []

    def run(request, _):
        seen.append(request)
        return TaskResult("resumo", video_mode="B", video_tokens=9, video_seconds=2.5)

    data = json.dumps(
        {"kind": "video", "prompt": "https://instagram.com/reel/abc/", "video_mode": "gemma"}
    ).encode()
    with server(tmp_path, run) as url:
        status, result = post(url, data)
        invalid = json.dumps({"kind": "video", "prompt": "url", "video_mode": "invalido"}).encode()
        invalid_status, _ = post(url, invalid)

    assert status == 200 and invalid_status == 400
    assert seen[0].kind == "video" and seen[0].video_mode == "gemma"
    assert (result["video_mode"], result["video_tokens"], result["video_seconds"]) == (
        "B",
        9,
        2.5,
    )


def test_runner_pode_devolver_caminho_relativo_completo(tmp_path):
    def run(_, out):
        file = out / "foto.png"
        file.write_bytes(b"png")
        relative_path = os.path.relpath(file, Path.cwd())
        return TaskResult("feito", (BridgeFile(file.name, relative_path, 3),))

    with server(tmp_path, run) as url:
        status, result = post(url, body())
    assert status == 200
    assert result["files"][0]["b64"] == base64.b64encode(b"png").decode()


def test_quarta_requisicao_503(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def run(*_):
        entered.set()
        release.wait(3)
        return TaskResult("ok")

    with server(tmp_path, run) as url:
        connections = [
            http.client.HTTPConnection(url.removeprefix("http://"), timeout=3) for _ in range(4)
        ]
        try:
            for connection in connections[:3]:
                data = body()
                connection.request(
                    "POST",
                    "/v1/tasks",
                    data,
                    {
                        "Authorization": f"Bearer {TOKEN}",
                        "Content-Type": "application/json",
                        "Content-Length": str(len(data)),
                    },
                )
            assert entered.wait(1)
            fourth = connections[3]
            fourth.putrequest("POST", "/v1/tasks")
            fourth.putheader("Authorization", f"Bearer {TOKEN}")
            fourth.putheader("Content-Length", "1000")
            fourth.endheaders()
            assert fourth.getresponse().status == 503
        finally:
            release.set()
            for connection in connections:
                connection.close()


def test_espera_acima_do_prazo_503(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def run(*_):
        entered.set()
        release.wait(3)
        return TaskResult("ok")

    with server(tmp_path, run, max_pending=2, queue_wait_s=0.05) as url:
        first = threading.Thread(target=post, args=(url, body()))
        first.start()
        assert entered.wait(1)
        assert post(url, body())[0] == 503
        release.set()
        first.join(3)


def test_vaga_liberada_apos_erro(tmp_path):
    def run(request, _):
        if request.prompt == "erro":
            raise RuntimeError("detalhe secreto")
        return TaskResult("ok")

    with server(tmp_path, run, max_pending=1) as url:
        assert post(url, body(prompt="erro"))[0] == 500
        assert post(url, body())[0] == 200


def test_bridge_error_vira_500_sem_detalhe(tmp_path):
    with server(tmp_path, lambda *_: (_ for _ in ()).throw(BridgeError("prompt secreto"))) as url:
        status, result = post(url, body(prompt="prompt privado"))
    assert status == 500
    assert "secreto" not in json.dumps(result)


def test_log_nao_contem_prompt_nem_saida(tmp_path, caplog):
    with (
        server(tmp_path, lambda *_: TaskResult("saida privada")) as url,
        caplog.at_level(logging.INFO),
    ):
        post(url, body(prompt="prompt privado"))
    assert "prompt privado" not in caplog.text
    assert "saida privada" not in caplog.text


@pytest.mark.parametrize("invalid_file", ["fora", "extensao", "tamanho", "symlink"])
def test_arquivo_do_runner_e_revalidado(tmp_path, invalid_file, monkeypatch):
    from central_ia.bridge_types import MAX_FILE_BYTES

    ran = threading.Event()

    def run(_, out):
        ran.set()
        if invalid_file == "fora":
            path = tmp_path / "fora.png"
        elif invalid_file == "extensao":
            path = out / "arquivo.txt"
        elif invalid_file == "symlink":
            path = out / "alias.png"
            path.write_bytes(b"x")
            target = out / "target.png"
            target.write_bytes(b"x")
            original_is_symlink = Path.is_symlink

            def marked_symlink(candidate):
                return candidate == path or original_is_symlink(candidate)

            monkeypatch.setattr(Path, "is_symlink", marked_symlink)
        else:
            path = out / "grande.png"
        path.write_bytes(b"x" * (MAX_FILE_BYTES + 1 if invalid_file == "tamanho" else 1))
        return TaskResult("ok", (BridgeFile(path.name, str(path), 1),))

    out_root = tmp_path / "out"
    out_root.mkdir()
    with server(out_root, run) as url:
        status, result = post(url, body())
    assert ran.is_set()
    if invalid_file == "tamanho":
        assert status == 200
        assert result["files"][0]["b64"] is None
    else:
        assert status == 500
        assert "arquivo" not in json.dumps(result)


def test_main_importa_dispatch_sem_dependencia_no_modulo_real(tmp_path, monkeypatch):
    from central_ia import agent_bridge

    token_file = tmp_path / "token"
    token_file.write_text("token", encoding="utf-8")
    monkeypatch.setenv("BRIDGE_HOST", "127.0.0.1")
    monkeypatch.setenv("BRIDGE_PORT", "8082")
    monkeypatch.setenv("BRIDGE_TOKEN_FILE", str(token_file))
    out_root = tmp_path / "out"
    out_root.mkdir()
    old_task = out_root / "00000000-0000-0000-0000-000000000001"
    recent_task = out_root / "00000000-0000-0000-0000-000000000002"
    unrelated = out_root / "cache"
    old_task.mkdir()
    recent_task.mkdir()
    unrelated.mkdir()
    old_time = time.time() - 25 * 60 * 60
    os.utime(old_task, (old_time, old_time))
    monkeypatch.setattr(agent_bridge, "IMAGE_ROOT", out_root)
    monkeypatch.setenv("BRIDGE_OUT_DIR", str(out_root))
    dispatch = lambda *_: TaskResult("ok")
    bridge_runners = ModuleType("central_ia.bridge_runners")
    bridge_runners.dispatch = dispatch
    monkeypatch.setitem(sys.modules, "central_ia.bridge_runners", bridge_runners)
    seen = {}

    def make_handler(run, token, out_root, *, sessions=None):
        seen["run"] = run
        assert sessions is not None
        return object

    class FakeServer:
        def __init__(self, address, handler):
            seen["address"] = address
            seen["handler"] = handler

        def serve_forever(self):
            seen["served"] = True

    monkeypatch.setattr(agent_bridge, "make_handler", make_handler)
    monkeypatch.setattr(agent_bridge, "ThreadingHTTPServer", FakeServer)
    agent_bridge.main()
    assert seen["run"] is dispatch
    assert seen["served"] is True
    assert not old_task.exists()
    assert recent_task.is_dir()
    assert unrelated.is_dir()


def test_main_recusa_out_root_diferente_da_raiz_de_imagens(tmp_path, monkeypatch):
    from central_ia import agent_bridge

    token_file = tmp_path / "token"
    token_file.write_text("token", encoding="utf-8")
    monkeypatch.setenv("BRIDGE_HOST", "127.0.0.1")
    monkeypatch.setenv("BRIDGE_TOKEN_FILE", str(token_file))
    monkeypatch.setattr(agent_bridge, "IMAGE_ROOT", tmp_path / "canonical")
    monkeypatch.setenv("BRIDGE_OUT_DIR", str(tmp_path / "other"))
    with pytest.raises(SystemExit, match="BRIDGE_OUT_DIR.*IMAGE_ROOT"):
        agent_bridge.main()
    assert not (tmp_path / "other").exists()


def test_lock_e_liberado_antes_de_enviar_resposta(tmp_path, monkeypatch):
    first_response, release_response, second_ran = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )
    calls = 0

    def run(_, __):
        nonlocal calls
        calls += 1
        if calls == 2:
            second_ran.set()
        return TaskResult("ok")

    handler = make_handler(run, TOKEN, tmp_path, max_pending=3, queue_wait_s=0.5)
    original_send = handler._send

    def slow_send(self, status, payload):
        if status == 200 and not first_response.is_set():
            first_response.set()
            assert release_response.wait(3)
        original_send(self, status, payload)

    monkeypatch.setattr(handler, "_send", slow_send)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{httpd.server_port}"
    first = threading.Thread(target=post, args=(url, body()))
    second = threading.Thread(target=post, args=(url, body()))
    try:
        first.start()
        assert first_response.wait(2)
        second.start()
        assert second_ran.wait(1)
    finally:
        release_response.set()
        first.join(4)
        second.join(4)
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("agente", ["claude", "codex", "agy"])
def test_consulta_chega_ao_runner_com_o_agente(tmp_path, agente):
    seen = []

    def run(request, out_dir):
        seen.append(request)
        return TaskResult("resposta", ())

    with server(tmp_path, run) as url:
        status, data = post(url, body("consulta", "pergunta", agente))
    assert status == 200 and data["text"] == "resposta" and data["files"] == []
    assert (seen[0].kind, seen[0].prompt, seen[0].agent) == ("consulta", "pergunta", agente)


def test_imagem_ignora_agente_enviado(tmp_path):
    seen = []

    def run(request, out_dir):
        seen.append(request)
        return TaskResult("ok", ())

    with server(tmp_path, run) as url:
        assert post(url, body("imagem", "x", "claude"))[0] == 200
    assert seen[0].agent == ""


def test_usage_endpoint_requires_token_and_returns_only_aggregates(tmp_path, monkeypatch):
    from central_ia import agent_bridge

    usage_file = tmp_path / "claude-usage.jsonl"
    usage_file.write_text(
        f'{{"timestamp":"{datetime.now().astimezone().isoformat()}","model":"claude-sonnet-4-5",'
        '"effort":"medium","input":10,"output":4,"cache_creation":2,'
        '"cache_read":3,"cost_usd":0.25}\nnot-json\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(agent_bridge, "USAGE_FILE", usage_file)
    with server(tmp_path, lambda *_: TaskResult("unused")) as url:
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=4)
        connection.request("GET", "/usage")
        assert connection.getresponse().status == 401
        connection.close()
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=4)
        connection.request("GET", "/usage", headers={"Authorization": f"Bearer {TOKEN}"})
        response = connection.getresponse()
        data = json.loads(response.read())
        connection.close()
    assert response.status == 200
    assert data["periods"]["today"]["claude-sonnet-4-5"] == {
        "input": 10,
        "output": 4,
        "cache_creation": 2,
        "cache_read": 3,
        "cost_usd": 0.25,
        "calls": 1,
    }
    assert "prompt" not in json.dumps(data) and str(usage_file) not in json.dumps(data)


def test_usage_endpoint_missing_file_has_zero_spend(tmp_path, monkeypatch):
    from central_ia import agent_bridge

    monkeypatch.setattr(agent_bridge, "USAGE_FILE", tmp_path / "missing.jsonl")
    with server(tmp_path, lambda *_: TaskResult("unused")) as url:
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=4)
        connection.request("GET", "/usage", headers={"Authorization": f"Bearer {TOKEN}"})
        response = connection.getresponse()
        data = json.loads(response.read())
        connection.close()
    assert response.status == 200 and data["periods"]["today"] == {}
    assert data["today_cost_usd"] == 0


def test_bridge_client_busca_agregados_usage(tmp_path, monkeypatch):
    from central_ia import agent_bridge

    monkeypatch.setattr(agent_bridge, "USAGE_FILE", tmp_path / "missing.jsonl")
    with server(tmp_path, lambda *_: TaskResult("unused")) as url:
        assert BridgeClient(url, TOKEN).get_usage()["today_cost_usd"] == 0


@pytest.mark.parametrize("value", ["", "0", "not-a-number", "nan", "inf"])
def test_teto_diario_invalido_desliga_com_aviso(caplog, value):
    from central_ia.claude_usage_store import daily_limit

    with caplog.at_level(logging.WARNING):
        assert daily_limit({"CHARGAR_CLAUDE_DAILY_USD": value}) is None
    assert "teto diário" in caplog.text
