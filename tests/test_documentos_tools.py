"""Testes das ferramentas de documentos (PDF, docx, pptx, txt, md), com arquivos gerados em tmp_path."""

import os
import zipfile
from pathlib import Path

import pytest

from central_ia import documentos_tools as dt
from central_ia.code_mode import CallRefused, _guarded_call, _RunState
from central_ia.documentos_tools import DocumentosTools
from central_ia.mcp_http_server import _optional_modules
from central_ia.write_gate import is_write_tool

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def make_docx(path: Path, paragraphs: list[str], extra: str = "") -> None:
    """Docx mínimo: só o `word/document.xml`."""
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0"?>{extra}<w:document {_W}><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)


def make_pptx(path: Path, slides: list[str]) -> None:
    """Pptx mínimo: um `ppt/slides/slideN.xml` por texto."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for number, text in enumerate(slides, 1):
            xml = f"<p:sld {_A} xmlns:p='p'><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>"
            archive.writestr(f"ppt/slides/slide{number}.xml", xml)


def make_pdf(path: Path, pages: list[str]) -> None:
    """PDF mínimo com uma página por texto (Helvetica), xref correto."""
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    kids = []
    for text in pages:
        page_id = len(objects) + 1
        kids.append(f"{page_id} 0 R")
        stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {page_id + 1} 0 R "
            f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> "
            f">> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    path.write_bytes(bytes(out))


@pytest.fixture
def base(tmp_path: Path) -> Path:
    folder = tmp_path / "docs"
    (folder / "a" / "b" / "c").mkdir(parents=True)
    (folder / ".oculta").mkdir()
    make_docx(folder / "a" / "carta.docx", ["Olá mundo", "segunda linha"])
    make_pptx(folder / "slides.pptx", ["Título um", "Título dois"])
    (folder / "nota.md").write_bytes(b"# Nota\ncorpo")
    (folder / "a" / "b" / "fundo.txt").write_text("fundo", encoding="utf-8")
    (folder / "a" / "b" / "c" / "fundo3.txt").write_text("profundo demais", encoding="utf-8")
    (folder / ".oculta" / "segredo.txt").write_text("oculto", encoding="utf-8")
    (folder / "planilha.xlsx").write_bytes(b"x")
    (folder / "script.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "fora.txt").write_text("segredo fora", encoding="utf-8")
    return folder


@pytest.fixture
def tools(base: Path) -> DocumentosTools:
    return DocumentosTools(base)


def test_list_shows_allowed_types_up_to_depth_two(tools):
    lines = tools.list({}).splitlines()
    assert [line.split(" (")[0] for line in lines] == [
        "a/b/fundo.txt",
        "a/carta.docx",
        "nota.md",
        "planilha.xlsx",
        "slides.pptx",
    ]
    assert "(docx, 1 KB)" in lines[1]


def test_list_empty_folder(tmp_path):
    assert DocumentosTools(tmp_path).list({}) == "nenhum documento encontrado"


def test_read_docx_pptx_md(tools):
    assert "Olá mundo\nsegunda linha" in tools.read({"arquivo": "a/carta.docx"})
    slides = tools.read({"arquivo": "slides.pptx"})
    assert "[slide 1]\nTítulo um" in slides and "[slide 2]\nTítulo dois" in slides
    assert "# Nota\ncorpo" in tools.read({"arquivo": "nota.md"})
    assert tools.read({"arquivo": "nota.md"}).endswith("[fim do documento]")


def test_read_pdf_with_paging(tools, base):
    pytest.importorskip("pypdf")
    make_pdf(base / "relatorio.pdf", [f"pagina numero {n}" for n in range(1, 4)])
    first = tools.read({"arquivo": "relatorio.pdf"})
    assert "pagina numero 1" in first and "páginas 1-3 de 3" in first
    later = tools.read({"arquivo": "relatorio.pdf", "pagina_inicial": "3"})
    assert "pagina numero 3" in later and "pagina numero 1" not in later


def test_read_pdf_page_cap_and_bad_files(tools, base, monkeypatch):
    pytest.importorskip("pypdf")
    make_pdf(base / "tres.pdf", ["a", "b", "c"])
    monkeypatch.setattr(dt, "_MAX_PDF_PAGES", 2)
    with pytest.raises(ValueError, match="mais de 2 páginas"):
        tools.read({"arquivo": "tres.pdf"})
    (base / "ruim.pdf").write_bytes(b"isto nao e pdf")
    with pytest.raises(ValueError, match="ilegível"):
        tools.read({"arquivo": "ruim.pdf"})


def test_long_text_is_capped_and_paged(tools, base):
    (base / "longo.txt").write_text("x" * 14_000, encoding="utf-8")
    first = tools.read({"arquivo": "longo.txt"})
    assert len(first) < 6_300
    assert "trechos 1-1 de 3" in first and "restam 2 trechos" in first
    assert "~8000 caracteres" in first and "pagina_inicial=2" in first
    last = tools.read({"arquivo": "longo.txt", "pagina_inicial": 3})
    assert last.endswith("[fim do documento]")


def test_pptx_slides_fill_budget_then_continue(tools, base):
    make_pptx(base / "muitos.pptx", ["s" * 2500] * 5)
    answer = tools.read({"arquivo": "muitos.pptx"})
    assert "slides 1-2 de 5" in answer and "restam 3 slides" in answer
    assert len(answer) < 6_400


@pytest.mark.parametrize(
    "name",
    [
        "../fora.txt",
        "a/../../fora.txt",
        "..\\fora.txt",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "C:/x.txt",
        "\\\\servidor\\s\\x.txt",
        ".oculta/segredo.txt",
        "a/b/c/fundo3.txt",
        "nota.md\x00.pdf",
        "no\x7fta.md",
        "no\nta.md",
        "nota.md:stream",
        "script.py",
        "planilha.xlsx",
        "semextensao",
        "inexistente.pdf",
        "a",
        "",
    ],
)
def test_read_refuses_bad_names(tools, name):
    with pytest.raises(ValueError):
        tools.read({"arquivo": name})


@pytest.mark.parametrize("bad", [None, 3, ["nota.md"], {"a": 1}])
def test_read_refuses_non_string_name(tools, bad):
    with pytest.raises(ValueError):
        tools.read({"arquivo": bad})


@pytest.mark.parametrize("page", [0, -1, "x", 1.5, True, [1]])
def test_read_refuses_bad_page(tools, page):
    with pytest.raises(ValueError):
        tools.read({"arquivo": "nota.md", "pagina_inicial": page})


def test_read_page_past_end(tools):
    with pytest.raises(ValueError, match="fora do intervalo"):
        tools.read({"arquivo": "nota.md", "pagina_inicial": 2})


def test_symlink_escaping_is_refused_and_not_listed(tools, base, tmp_path):
    try:
        os.symlink(tmp_path / "fora.txt", base / "atalho.txt")
        os.symlink(tmp_path, base / "pasta-fora", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("sem permissão para criar links simbólicos")
    for name in ("atalho.txt", "pasta-fora/fora.txt"):
        with pytest.raises(ValueError):
            tools.read({"arquivo": name})
    listing = tools.list({})
    assert "atalho" not in listing and "fora.txt" not in listing


def test_big_file_is_refused(tools, base):
    (base / "enorme.txt").write_bytes(b"0" * (dt._MAX_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="grande demais"):
        tools.read({"arquivo": "enorme.txt"})


def test_zip_bomb_docx_is_refused(tools, base, monkeypatch):
    make_docx(base / "bomba.docx", ["a" * 100_000])
    monkeypatch.setattr(dt, "_MAX_UNZIPPED_BYTES", 10_000)
    with pytest.raises(ValueError, match="grande demais"):
        tools.read({"arquivo": "bomba.docx"})


def test_zip_member_limit_is_enforced_on_real_bytes(tmp_path, monkeypatch):
    path = tmp_path / "x.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("m.xml", "a" * 50_000)
    with zipfile.ZipFile(path) as archive, pytest.raises(ValueError, match="grande demais"):
        dt._read_xml_member(archive, "m.xml", 1_000)


def test_docx_with_entities_is_refused(tools, base):
    make_docx(base / "xxe.docx", ["oi"], extra='<!DOCTYPE d [<!ENTITY e "boom">]>')
    with pytest.raises(ValueError, match="não permitido"):
        tools.read({"arquivo": "xxe.docx"})


def test_broken_office_files(tools, base):
    (base / "ruim.docx").write_bytes(b"nao e zip")
    with zipfile.ZipFile(base / "vazio.docx", "w") as archive:
        archive.writestr("outro.txt", "x")
    for name in ("ruim.docx", "vazio.docx"):
        with pytest.raises(ValueError, match="ilegível"):
            tools.read({"arquivo": name})


def test_macro_parts_are_never_read(tools, base):
    make_docx(base / "macro.docx", ["texto visível"])
    with zipfile.ZipFile(base / "macro.docx", "a") as archive:
        archive.writestr("word/vbaProject.bin", "MACRO-SECRETA")
    answer = tools.read({"arquivo": "macro.docx"})
    assert "texto visível" in answer and "MACRO" not in answer


def test_tools_are_read_only_and_loaded_by_env(base):
    names = set(DocumentosTools(base).tools())
    assert names == {"documentos_listar", "documentos_ler"}
    assert not any(is_write_tool(name) for name in names)
    assert "não confiável" in DocumentosTools(base).tools()["documentos_ler"].description
    assert names <= set(_optional_modules({"DOCUMENTOS_DIR": str(base)}))
    assert "documentos_ler" not in _optional_modules({})


def test_not_a_folder_is_refused(tmp_path):
    (tmp_path / "f.txt").write_text("x")
    with pytest.raises(ValueError):
        DocumentosTools(tmp_path / "f.txt")


class _LocalCatalog:
    """Catálogo de dublê: servidor local (não é nuvem nem fonte privada de nuvem)."""

    def is_cloud(self, server):
        return False

    def is_private_source(self, server):
        return False

    def pc_online(self):
        return True

    def call(self, server, tool, arguments):
        return "texto"


def test_reading_documents_marks_private_and_blocks_cloud():
    state = _RunState()
    _guarded_call(_LocalCatalog(), "casa", "documentos_ler", {"arquivo": "a.md"}, state)
    assert state.read_private is True

    class Cloud(_LocalCatalog):
        def is_cloud(self, server):
            return True

    with pytest.raises(CallRefused):
        _guarded_call(Cloud(), "tavily", "tavily_search", {"query": "x"}, state)


def test_xlsx_sem_openpyxl_da_erro_claro(tools, monkeypatch):
    def sem_openpyxl(path):
        raise ImportError("openpyxl")

    monkeypatch.setattr("central_ia.planilha_tools.sheet_lines", sem_openpyxl)
    with pytest.raises(ValueError, match="openpyxl não instalado"):
        tools.read({"arquivo": "planilha.xlsx"})
