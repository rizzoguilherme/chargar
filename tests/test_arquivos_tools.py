"""Arquivos do PC: bloqueio, leitura, escrita sem sobrescrever, Lixeira e abrir."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import pytest

from central_ia import arquivos_tools as mod
from central_ia.arquivos_tools import ArquivosTools, Recusa, bloqueado, checar_caminho, validar_alvo
from central_ia.pc_abrir_fila import processar
from central_ia.write_gate import is_write_tool

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="caminhos do Windows")


@pytest.fixture
def livre(monkeypatch: pytest.MonkeyPatch) -> None:
    """O tmp_path do pytest fica em AppData; libera só essa pasta nos testes de operação."""
    monkeypatch.setattr(mod, "_BLOCKED_PARTS", mod._BLOCKED_PARTS - {"appdata"})


def _ok(*_: object, **__: object) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, "", "")


@pytest.mark.parametrize(
    "path",
    [
        "C:/Windows/System32/x.dll",
        "C:/Program Files/app/a.txt",
        "C:/Users/u/.ssh/config",
        "C:/Users/u/.oci/keys/asr.key",
        "C:/dev/central-ia/.env/hosts.env",
        "C:/dev/proj/.env",
        "C:/dev/proj/.env.local",
        "C:/Users/u/AppData/Roaming/x.json",
        "D:/backup/chave.pem",
        "C:/Users/u/senhas.kdbx",
        "C:/dev/repo/.git/config",
        "C:/Users/u/id_ed25519",
    ],
)
def test_bloqueio(path: str) -> None:
    assert bloqueado(PureWindowsPath(path))
    with pytest.raises(Recusa):
        checar_caminho(path, existir=False)


@pytest.mark.parametrize("path", ["C:/dev/OpenMontage/projects/renders/final_v5.mp4", "D:/fotos"])
def test_caminho_comum_livre(path: str) -> None:
    assert not bloqueado(PureWindowsPath(path))


@pytest.mark.parametrize(
    "path", ["relativo/a.txt", "C:/dev/../Windows/x", "//servidor/pasta/a", "", 3]
)
def test_recusa_relativo_rede_e_ponto_ponto(path: object) -> None:
    with pytest.raises(Recusa):
        checar_caminho(path, existir=False)


def test_link_para_pasta_bloqueada_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: Path("C:/Users/u/.ssh/id"))
    with pytest.raises(Recusa, match="protegido"):
        checar_caminho("C:/dev/atalho/id", existir=False)


def test_listar_e_ler(tmp_path: Path, livre: None) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("olá", encoding="utf-8")
    (tmp_path / "chave.key").write_text("x")
    tools = ArquivosTools().tools()
    listing = tools["arquivos_listar"].handler({"pasta": str(tmp_path)})
    assert "[pasta]" in listing and "a.txt" in listing and "chave.key" not in listing
    assert tools["arquivos_ler"].handler({"caminho": str(tmp_path / "a.txt")}) == "olá"
    (tmp_path / "b.bin").write_bytes(b"\x00\x01")
    assert (
        tools["arquivos_ler"].handler({"caminho": str(tmp_path / "b.bin")}).startswith("Recusado")
    )
    (tmp_path / "g.txt").write_bytes(b"a" * (mod.MAX_READ_BYTES + 1))
    assert "200 KB" in tools["arquivos_ler"].handler({"caminho": str(tmp_path / "g.txt")})


def test_buscar_com_everything_filtra_bloqueados(tmp_path: Path) -> None:
    saida = "C:\\dev\\x\\projects\\renders\\final_v5.mp4\nC:\\Users\\u\\.ssh\\v5_final\n"
    chamadas: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        chamadas.append(argv)
        return subprocess.CompletedProcess(argv, 0, saida, "")

    tools = ArquivosTools(run=run, which=lambda n: "es.exe" if n == "es.exe" else None).tools()
    result = tools["arquivos_buscar"].handler({"texto": "final v5"})
    assert "final_v5.mp4" in result and ".ssh" not in result
    assert chamadas[0][:3] == ["es.exe", "-n", "100"]


def test_buscar_pelo_http_do_everything_sem_chamar_es() -> None:
    """Regressão de 12/11: MCP em S4U não alcança o es.exe; a busca caía no rg (30 s)."""
    corpo = {
        "results": [
            {"type": "file", "name": "final_v5.mp4", "path": "C:\\dev\\x\\renders"},
            {"type": "file", "name": "v5_final", "path": "C:\\Users\\u\\.ssh"},
        ]
    }
    urls: list[str] = []

    def get(url: str) -> bytes:
        urls.append(url)
        return json.dumps(corpo).encode()

    tools = ArquivosTools(
        everything_url="http://127.0.0.1:8714", http_get=get, which=lambda n: pytest.fail(n)
    ).tools()
    result = tools["arquivos_buscar"].handler({"texto": "final v5", "pasta": "C:/dev"})
    assert "final_v5.mp4" in result and ".ssh" not in result
    assert urls[0].startswith("http://127.0.0.1:8714/?search=") and "json=1" in urls[0]


def test_buscar_cai_no_rg_quando_http_do_everything_falha() -> None:
    class _Proc:
        stdout = io.StringIO("C:\\dev\\p\\final_v5.mp4\n")

        def kill(self) -> None:
            pass

    def get(url: str) -> bytes:
        raise OSError("recusado")

    tools = ArquivosTools(
        everything_url="http://127.0.0.1:8714",
        http_get=get,
        popen=lambda argv, **_: _Proc(),
        which=lambda n: "rg" if n == "rg" else None,
    ).tools()
    assert "final_v5.mp4" in tools["arquivos_buscar"].handler({"texto": "final v5"})


def test_buscar_com_rg_quando_sem_everything() -> None:
    linhas = "C:\\dev\\p\\renders\\final_v5.mp4\nC:\\dev\\p\\renders\\v4.mp4\n"

    class _Proc:
        stdout = io.StringIO(linhas)

        def kill(self) -> None:
            pass

    argvs: list[list[str]] = []

    def popen(argv: list[str], **_: object) -> _Proc:
        argvs.append(argv)
        return _Proc()

    tools = ArquivosTools(popen=popen, which=lambda n: "rg" if n == "rg" else None).tools()
    result = tools["arquivos_buscar"].handler({"texto": "v5 final"})
    assert "final_v5.mp4" in result and "v4.mp4" not in result
    assert "--iglob" in argvs[0] and "C:\\" in argvs[0][-1]


def test_buscar_sem_ferramenta_e_texto_invalido() -> None:
    tools = ArquivosTools(which=lambda n: None).tools()
    assert "indisponível" in tools["arquivos_buscar"].handler({"texto": "v5"})
    assert tools["arquivos_buscar"].handler({"texto": "regex:.*"}).startswith("Recusado")


def test_copiar_mover_renomear_nunca_sobrescrevem(tmp_path: Path, livre: None) -> None:
    origem = tmp_path / "v5.mp4"
    origem.write_bytes(b"video")
    destino = tmp_path / "OneDrive"
    destino.mkdir()
    tools = ArquivosTools().tools()
    assert "Copiado" in tools["arquivos_copiar"].handler(
        {"origem": str(origem), "destino": str(destino)}
    )
    assert (destino / "v5.mp4").read_bytes() == b"video"
    again = tools["arquivos_copiar"].handler({"origem": str(origem), "destino": str(destino)})
    assert again.startswith("Recusado") and "sobrescrito" in again
    assert (
        tools["arquivos_renomear"]
        .handler({"caminho": str(origem), "novo_nome": "a/b"})
        .startswith("Recusado")
    )
    assert "Renomeado" in tools["arquivos_renomear"].handler(
        {"caminho": str(origem), "novo_nome": "final.mp4"}
    )
    pasta = tmp_path / "p"
    pasta.mkdir()
    assert "dela mesma" in tools["arquivos_mover"].handler(
        {"origem": str(pasta), "destino": str(pasta / "q")}
    )
    assert "Movido" in tools["arquivos_mover"].handler(
        {"origem": str(tmp_path / "final.mp4"), "destino": str(pasta)}
    )
    assert (pasta / "final.mp4").exists()


def test_apagar_vai_para_lixeira(tmp_path: Path, livre: None) -> None:
    alvo = tmp_path / "a.txt"
    alvo.write_text("x")
    enviados: list[Path] = []
    tools = ArquivosTools(trash=enviados.append).tools()
    assert "Lixeira" in tools["arquivos_apagar"].handler({"caminho": str(alvo)})
    assert enviados == [alvo.resolve()]


def test_abrir_enfileira_e_recusa_executavel(tmp_path: Path, livre: None) -> None:
    fila = tmp_path / "fila"
    tools = ArquivosTools(run=_ok, queue_dir=fila).tools()
    assert "Abrindo" in tools["pc_abrir"].handler({"alvo": "https://www.youtube.com/"})
    assert json.loads(next(fila.glob("*.json")).read_text())["alvo"] == "https://www.youtube.com/"
    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    assert tools["pc_abrir"].handler({"alvo": str(exe)}).startswith("Recusado")
    assert tools["pc_abrir"].handler({"alvo": "http://exemplo.com"}).startswith("Recusado")
    with pytest.raises(Recusa):
        validar_alvo("https://a b")


def test_alias_do_navegador_abre_chrome() -> None:
    esperado = validar_alvo("app:chrome")
    for nome in ("app:google", "app:Google Chrome", "app:navegador"):
        assert validar_alvo(nome) == esperado


def test_abrir_app_da_lista_fechada(tmp_path: Path) -> None:
    fila = tmp_path / "fila"
    tools = ArquivosTools(run=_ok, queue_dir=fila).tools()
    assert "Abrindo" in tools["pc_abrir"].handler({"alvo": "app: WhatsApp"})
    assert json.loads(next(fila.glob("*.json")).read_text())["alvo"] == "app: WhatsApp"
    assert validar_alvo("app:whatsapp") == "shell:AppsFolder\\" + mod.APPS["whatsapp"]
    for fora in ("app:terminal", "app:cmd", "app:..\\x", "app:"):
        assert tools["pc_abrir"].handler({"alvo": fora}).startswith("Recusado")
    abertos: list[str] = []
    assert processar(fila, abertos.append) == 1
    assert abertos == ["shell:AppsFolder\\" + mod.APPS["whatsapp"]]


def test_caminho_inexistente_sugere_parecidos(tmp_path: Path, livre: None) -> None:
    (tmp_path / "chargar-sessoes-teste").mkdir()
    with pytest.raises(Recusa, match="parecidos: .*chargar-sessoes-teste"):
        checar_caminho(str(tmp_path / "chargar-sessoes -teste"))
    with pytest.raises(Recusa, match="não encontrado$"):
        checar_caminho(str(tmp_path / "zzz"))


def test_fila_abre_valido_descarta_velho_e_limpa(tmp_path: Path, livre: None) -> None:
    (tmp_path / "1.json").write_text(json.dumps({"alvo": "https://youtube.com"}))
    (tmp_path / "2.json").write_text(json.dumps({"alvo": "C:/Windows/notepad.exe"}))
    abertos: list[str] = []
    assert processar(tmp_path, abertos.append) == 1
    assert abertos == ["https://youtube.com"] and not list(tmp_path.glob("*.json"))
    (tmp_path / "3.json").write_text(json.dumps({"alvo": "https://youtube.com"}))
    assert processar(tmp_path, abertos.append, now=lambda: 10**12) == 0


@pytest.mark.parametrize(
    "name",
    ["arquivos_copiar", "arquivos_mover", "arquivos_renomear", "arquivos_apagar", "pc_abrir"],
)
def test_escritas_passam_pelo_cartao(name: str) -> None:
    assert is_write_tool(name)


@pytest.mark.parametrize(
    "name", ["arquivos_buscar", "arquivos_listar", "arquivos_ler", "maestri_abrir"]
)
def test_leituras_sem_cartao(name: str) -> None:
    assert not is_write_tool(name)


def test_everything_fora_do_ar_cai_no_rg() -> None:
    """es.exe instalado mas sem o Everything respondendo (Error 8, ou MCP em S4U): usa o rg."""

    class _Proc:
        stdout = io.StringIO("C:/dev/p/final_v5.mp4\n")

        def kill(self) -> None:
            pass

    tools = ArquivosTools(
        run=lambda argv, **_: subprocess.CompletedProcess(argv, 8, "", ""),
        popen=lambda argv, **_: _Proc(),
        which=lambda n: n if n in {"es.exe", "rg"} else None,
    ).tools()
    assert "final_v5.mp4" in tools["arquivos_buscar"].handler({"texto": "v5"})


def test_openbot_e_claude_estao_na_lista_de_apps() -> None:
    from central_ia import arquivos_tools as mod

    assert mod.validar_alvo("app:openbot") == mod._APP_PREFIX + "app.openbot.desktop"
    assert mod.validar_alvo("app:claude") == mod._APP_PREFIX + mod.APPS["claude"]
    desc = ArquivosTools().tools()["pc_abrir"].description
    assert "app:openbot" in desc[:150]


def test_pc_anexar_arquivo_devolve_tool_file_e_bloqueia_env(livre: None, tmp_path: Path) -> None:
    from central_ia.mcp_http_server import ToolFile

    planilha = tmp_path / "teste.xlsx"
    planilha.write_bytes(b"PK\x03\x04conteudo")
    tools = ArquivosTools().tools()
    out = tools["pc_anexar_arquivo"].handler({"caminho": str(planilha)})
    assert isinstance(out, ToolFile)
    assert out.name == "teste.xlsx"
    assert out.data == b"PK\x03\x04conteudo"

    segredo = tmp_path / ".env"
    segredo.write_text("SECRET=1", encoding="utf-8")
    recusa = tools["pc_anexar_arquivo"].handler({"caminho": str(segredo)})
    assert isinstance(recusa, str) and recusa.startswith("Recusado:")
