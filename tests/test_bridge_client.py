"""Testes do cliente da ponte: transporte injetado, nunca rede nem o servidor real."""

import base64
import json

import pytest

from central_ia.bridge_client import BridgeBusy, BridgeClient, BridgeUnavailable
from central_ia.bridge_types import BridgeError, TaskRequest

TOKEN = "-".join(["token", "de", "teste"])
_REQ = TaskRequest(kind="imagem", prompt="um gato")


def _client(status=200, payload=None, error=None):
    seen = []

    def transport(url, headers, body, timeout):
        seen.append((url, headers, body, timeout))
        if error is not None:
            raise error
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, raw

    return BridgeClient("http://ponte.invalido:8082", TOKEN, transport=transport), seen


def _file(name="a.png", data=b"\x89PNG", b64=True):
    encoded = base64.b64encode(data).decode() if b64 else None
    return {"name": name, "path": "C:/x/" + name, "b64": encoded}


def test_submit_decodifica_arquivos():
    client, seen = _client(payload={"text": "pronto", "files": [_file()]})
    result = client.submit(_REQ)
    url, headers, body, timeout = seen[0]
    assert url == "http://ponte.invalido:8082/v1/tasks"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(body) == {"kind": "imagem", "prompt": "um gato", "timeout_s": 300.0}
    assert timeout > 300
    assert result.text == "pronto"
    assert (result.files[0].name, result.files[0].data, result.files[0].size) == (
        "a.png",
        b"\x89PNG",
        4,
    )


def test_arquivo_sem_b64_chega_sem_bytes():
    client, _ = _client(payload={"text": "", "files": [_file(b64=False)]})
    assert client.submit(_REQ).files[0].data is None


def test_ponte_fora_do_ar_pede_ligar():
    client, _ = _client(error=OSError("recusou"))
    with pytest.raises(BridgeUnavailable):
        client.submit(_REQ)


def test_503_ocupado_mensagem_curta():
    client, _ = _client(status=503, payload={"error": "ocupado"})
    with pytest.raises(BridgeBusy):
        client.submit(_REQ)


@pytest.mark.parametrize("status", [401, 400, 413, 500])
def test_outros_status_viram_bridge_error_fixo(status):
    client, _ = _client(status=status, payload={"error": "SEGREDO"})
    with pytest.raises(BridgeError) as info:
        client.submit(_REQ)
    assert "SEGREDO" not in str(info.value)


@pytest.mark.parametrize(
    "payload",
    [
        b"nao e json",
        {"text": 1, "files": []},
        {"text": "x", "files": "y"},
        {"text": "x", "files": [{"name": "a.png", "path": "p", "b64": "@@@"}]},
    ],
)
def test_resposta_malformada_bridge_error(payload):
    client, _ = _client(payload=payload)
    with pytest.raises(BridgeError):
        client.submit(_REQ)


def test_url_invalida_recusada():
    with pytest.raises(ValueError):
        BridgeClient("ftp://x", TOKEN)


def test_timeout_nao_e_ponte_fora_do_ar():
    from central_ia.bridge_client import BridgeTimeout

    client, _ = _client(error=TimeoutError("timed out"))
    with pytest.raises(BridgeTimeout) as info:
        client.submit(_REQ)
    assert not isinstance(info.value, BridgeUnavailable)


def test_submit_video_serializa_modo_e_le_metadados():
    request = TaskRequest(
        kind="video", prompt="https://instagram.com/reel/abc/", video_mode="gemma"
    )
    payload = {
        "text": "resumo",
        "files": [],
        "video_mode": "B",
        "video_tokens": 12,
        "video_seconds": 3.5,
        "video_warning": "quadros não analisados",
        "fallback_notice": "Claude indisponível",
    }
    client, seen = _client(payload=payload)

    result = client.submit(request)

    assert json.loads(seen[0][2])["video_mode"] == "gemma"
    assert (result.video_mode, result.video_tokens, result.video_seconds) == ("B", 12, 3.5)
    assert result.video_warning == "quadros não analisados"
    assert result.fallback_notice == "Claude indisponível"


def test_conexao_recusada_continua_sendo_ponte_fora_do_ar():
    client, _ = _client(error=ConnectionRefusedError("recusada"))
    with pytest.raises(BridgeUnavailable):
        client.submit(_REQ)


def test_prazo_padrao_cobre_fila_execucao_e_folga():
    from central_ia.bridge_client import DEFAULT_TIMEOUT_S

    assert DEFAULT_TIMEOUT_S >= 120.0 + _REQ.timeout_s + 30.0


def test_host_mudo_na_conexao_vira_ponte_fora_do_ar_rapido(monkeypatch):
    import time

    from central_ia import bridge_client

    monkeypatch.setattr(bridge_client, "_CONNECT_TIMEOUT_S", 0.3)
    client = BridgeClient("http://192.0.2.1:8082", TOKEN, timeout=30.0)  # TEST-NET-1: sem resposta
    inicio = time.monotonic()
    with pytest.raises(BridgeUnavailable):
        client.submit(_REQ)
    assert time.monotonic() - inicio < 5


def test_timeout_de_conexao_nao_vira_timeout_de_leitura(monkeypatch):
    import http.client

    from central_ia.bridge_client import BridgeTimeout

    def connect(self):
        raise TimeoutError("connect")

    monkeypatch.setattr(http.client.HTTPConnection, "connect", connect)
    with pytest.raises(BridgeUnavailable) as info:
        BridgeClient("http://ponte.invalido:8082", TOKEN).submit(_REQ)
    assert not isinstance(info.value, BridgeTimeout)


def test_ponte_que_aceita_e_nao_responde_e_timeout_de_leitura():
    import socket
    import time

    from central_ia.bridge_client import BridgeTimeout

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)  # a conexão entra na fila, mas ninguém responde
        client = BridgeClient(f"http://127.0.0.1:{server.getsockname()[1]}", TOKEN, timeout=0.5)
        inicio = time.monotonic()
        with pytest.raises(BridgeTimeout):
            client.submit(_REQ)
        assert time.monotonic() - inicio < 5


def test_arquivo_com_nome_invalido_e_ignorado_sem_derrubar_o_resto():
    nomes = ["../x.png", "ok.png"]
    payload = {"text": "feito", "files": [_file(name=n) for n in nomes]}
    client, _ = _client(payload=payload)
    result = client.submit(_REQ)
    assert result.text == "feito"
    assert [f.name for f in result.files] == ["ok.png"]


def test_nome_nao_textual_tambem_e_ignorado():
    payload = {"text": "feito", "files": [{"name": 7, "path": "p", "b64": None}, _file()]}
    client, _ = _client(payload=payload)
    assert [f.name for f in client.submit(_REQ).files] == ["a.png"]


def test_consulta_envia_o_agente_no_corpo():
    seen = []

    def transport(url, headers, body, timeout):
        seen.append(json.loads(body))
        return 200, b'{"text": "ok", "files": []}'

    client = BridgeClient("http://ponte.invalida:8082", "t", transport=transport)
    client.submit(TaskRequest(kind="consulta", prompt="oi", agent="codex"))
    assert seen == [
        {
            "kind": "consulta",
            "prompt": "oi",
            "timeout_s": 300.0,
            "agente": "codex",
            "model": "sonnet",
            "effort": "medium",
        }
    ]
