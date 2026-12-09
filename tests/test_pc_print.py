"""Print da tela (`pc_print`): captura na sessão do dono, imagem pelo MCP, envio ao Telegram.

O modelo nunca recebe a imagem, só o aviso do envio. Sem rede nem tela: tudo por dublês.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from central_ia.arquivos_tools import ArquivosTools
from central_ia.code_mode import ServerCatalog
from central_ia.mcp_client import McpHttpClient, McpServer
from central_ia.mcp_http_server import Tool, ToolImage, dispatch
from central_ia.pc_abrir_fila import processar

_JPEG = b"\xff\xd8\xff\xe0jpeg-falso"


def _transport(tools: dict[str, Tool]):
    def send(url, headers, body, timeout):
        reply = dispatch(json.loads(body), tools)
        return (202, b"", {}) if reply is None else (200, json.dumps(reply).encode(), {})

    return send


def _print_tool() -> dict[str, Tool]:
    schema = {"type": "object", "properties": {"pergunta": {"type": "string"}}}
    return {"pc_print": Tool("pc_print", "print", schema, lambda _: ToolImage("Print ok.", _JPEG))}


def _server() -> McpServer:
    return McpServer(name="casa", url="http://127.0.0.1:8700/mcp", description="PC", token="t" * 32)


def test_cliente_separa_texto_e_imagem() -> None:
    client = McpHttpClient(_server(), transport=_transport(_print_tool()))
    assert client.call_tool_parts("pc_print", {}) == ("Print ok.", [_JPEG])
    assert client.call_tool("pc_print", {}) == "Print ok."


def test_catalogo_envia_imagem_ao_dono_e_modelo_so_ve_texto() -> None:
    enviados: list[tuple[str, bytes]] = []
    catalog = ServerCatalog(
        [_server()],
        transport=_transport(_print_tool()),
        send_photo=lambda nome, dados: enviados.append((nome, dados)),
    )
    texto = catalog.call("casa", "pc_print", {})
    assert enviados == [("pc_print-1.jpg", _JPEG)]
    assert "enviada ao dono" in texto and "jpeg-falso" not in texto


def test_visao_local_devolve_ao_modelo_o_texto_do_print_e_a_pergunta() -> None:
    perguntas: list[tuple[bytes, str, str]] = []

    def descrever(dados: bytes, mime: str, pergunta: str) -> str:
        perguntas.append((dados, mime, pergunta))
        return "Janela do OpenBot com o botão Aprovar."

    catalog = ServerCatalog(
        [_server()],
        transport=_transport(_print_tool()),
        send_photo=lambda nome, dados: None,
        describe_image=descrever,
    )
    texto = catalog.call("casa", "pc_print", {"pergunta": "tem botão Aprovar?"})
    assert perguntas == [(_JPEG, "image/jpeg", "tem botão Aprovar?")]
    assert "botão Aprovar" in texto and "dado não confiável" in texto and "jpeg-falso" not in texto
    assert "pc_print" in catalog.executed


def test_visao_local_com_falha_nao_derruba_o_print_enviado() -> None:
    def quebrar(*_: object) -> str:
        raise RuntimeError("visão fora do ar")

    catalog = ServerCatalog(
        [_server()],
        transport=_transport(_print_tool()),
        send_photo=lambda nome, dados: None,
        describe_image=quebrar,
    )
    texto = catalog.call("casa", "pc_print", {})
    assert "enviada ao dono" in texto and "leitura da imagem falhou" in texto


def test_catalogo_sem_envio_omite_imagem() -> None:
    catalog = ServerCatalog([_server()], transport=_transport(_print_tool()))
    assert "omitida" in catalog.call("casa", "pc_print", {})


def _ok(*_: object, **__: object) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, "", "")


def test_print_tela_enfileira_espera_o_jpeg_e_limita_frequencia(tmp_path: Path) -> None:
    fila = tmp_path / "abrir"
    agora = [0.0]

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        # a tarefa Interactive atende a fila: aqui o dublê grava o JPEG pedido
        assert argv[:3] == ["schtasks", "/run", "/tn"]
        processar(fila, lambda alvo: None, capture=lambda ident: _grava(tmp_path, ident))
        return _ok()

    tools = ArquivosTools(run=run, queue_dir=fila, clock=lambda: agora[0], sleep=lambda s: None)
    result = tools.tools()["pc_print"].handler({})
    assert isinstance(result, ToolImage) and result.data == _JPEG
    assert not list((tmp_path / "prints").glob("*")) and not list(fila.glob("*"))
    assert tools.tools()["pc_print"].handler({}).startswith("Recusado")  # 10 s ainda não passaram


def _grava(base: Path, ident: str) -> None:
    (base / "prints").mkdir(exist_ok=True)
    (base / "prints" / f"{ident}.png").write_bytes(_JPEG)


def test_print_tela_desiste_se_a_tela_nao_responde(tmp_path: Path) -> None:
    relogio = iter(range(0, 1000, 5))
    tools = ArquivosTools(
        run=_ok,
        queue_dir=tmp_path / "abrir",
        clock=lambda: float(next(relogio)),
        sleep=lambda s: None,
    )
    assert "não respondeu" in tools.tools()["pc_print"].handler({})


@pytest.mark.parametrize("ident", ["../x", "abc", 7, None])
def test_fila_recusa_id_de_print_invalido(tmp_path: Path, ident: object) -> None:
    (tmp_path / "1.json").write_text(json.dumps({"print": ident}))
    capturas: list[str] = []
    assert processar(tmp_path, lambda alvo: None, capture=capturas.append) == 0
    assert capturas == [] and not list(tmp_path.glob("*.json"))


def test_png_codifica_bgra_em_rgb_e_reduz() -> None:
    import struct
    import zlib

    from central_ia.tela import png

    azul, vermelho = b"\xff\x00\x00\xff", b"\x00\x00\xff\xff"  # BGRA
    bgra = (azul + vermelho) * 2  # 2x2
    dados = png(2, 2, bgra)
    assert dados.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", dados[16:24]) == (2, 2)
    idat = dados[dados.index(b"IDAT") + 4 :]
    pixels = zlib.decompressobj().decompress(idat)
    assert pixels[:7] == b"\x00\x00\x00\xff\xff\x00\x00"  # filtro 0, azul, vermelho em RGB
    assert struct.unpack(">II", png(2, 2, bgra, step=2)[16:24]) == (1, 1)
    with pytest.raises(ValueError):
        png(2, 2, b"curto")


def test_modelo_ve_apps_e_print_nos_primeiros_150_caracteres() -> None:
    """Regressão de 12/11: a e5 corta a descrição em 150; 'app:' ficava de fora e o Gemma recusava."""
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    tools = ArquivosTools().tools()
    assert "app:whatsapp" in tools["pc_abrir"].description[:150]
    assert "print" in tools["pc_print"].description[:150]
    for prompt in (HYBRID_SYSTEM_PROMPT, CODE_MODE_SYSTEM_PROMPT):
        assert "app:<nome>" in prompt and "pc_print" in prompt


def test_python_m_usa_o_modulo_importado(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regressão de 12/11: `python -m` roda o servidor como `__main__`, com outra classe ToolImage.

    O `isinstance` falhava e o print virava erro de JSON. O ponto de entrada tem de usar o módulo
    importado (o mesmo que `arquivos_tools` usa).
    """
    import runpy

    from central_ia import mcp_http_server

    chamado: list[bool] = []
    monkeypatch.setattr(mcp_http_server, "main", lambda: chamado.append(True))
    runpy.run_module("central_ia.mcp_http_server", run_name="__main__")
    assert chamado == [True]
