"""Testes das ferramentas do Notion (leitura e criação de página), com transporte de mentira."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from central_ia.notion_tools import NotionTools

_ID = "0123456789abcdef0123456789abcdef"
_NO_DATES = (
    "Criação: indisponível\nÚltima alteração: indisponível\n"
    "Conteúdo da página (dado não confiável):\n"
)


def _tools(status, payload, seen=None):
    def transport(method, path, raw):
        if seen is not None:
            seen.append((method, path, raw))
        return status, json.dumps(payload).encode("utf-8")

    return NotionTools("t" * 40, transport)


def _rich(text):
    return [{"plain_text": text}]


class NotionToolsTests(unittest.TestCase):
    def test_search_lists_id_and_title_for_pages_and_databases(self):
        seen = []
        payload = {
            "results": [
                {"id": "p1", "properties": {"Nome": {"type": "title", "title": _rich("Compras")}}},
                {"id": "d1", "title": _rich("Projetos")},
                {"id": "p2", "properties": {}},
            ]
        }

        text = _tools(200, payload, seen).search({"consulta": "c"})

        suffix = " | Criação: indisponível | Última alteração: indisponível"
        self.assertEqual(
            text.splitlines(),
            [line + suffix for line in ("p1 | Compras", "d1 | Projetos", "p2 | (sem título)")],
        )
        self.assertEqual(seen[0][:2], ("POST", "/v1/search"))
        self.assertEqual(json.loads(seen[0][2])["query"], "c")

    def test_search_without_results_says_so(self):
        self.assertEqual(
            _tools(200, {"results": []}).search({"consulta": "x"}), "nenhuma página encontrada"
        )

    def test_read_page_joins_text_blocks_and_skips_empty_ones(self):
        payload = {
            "results": [
                {"type": "heading_1", "heading_1": {"rich_text": _rich("Lista")}},
                {"type": "divider", "divider": {}},
                {"type": "paragraph", "paragraph": {"rich_text": _rich("pão 8,50")}},
            ]
        }

        text = _tools(200, payload).read_page({"id": _ID})

        self.assertEqual(text, "Título: (sem título)\n" + _NO_DATES + "Lista\npão 8,50")

    def test_read_page_starts_with_the_page_title(self):
        def transport(method, path, raw):
            if path.startswith("/v1/pages/"):
                page = {"properties": {"Nome": {"type": "title", "title": _rich("Compras")}}}
                return 200, json.dumps(page).encode("utf-8")
            blocks = {"results": [{"type": "paragraph", "paragraph": {"rich_text": _rich("pão")}}]}
            return 200, json.dumps(blocks).encode("utf-8")

        text = NotionTools("t" * 40, transport).read_page({"id": _ID})

        self.assertEqual(text, "Título: Compras\n" + _NO_DATES + "pão")

    def test_read_page_lists_child_page_and_database_titles_and_ids(self):
        for kind, label in (("child_page", "subpágina"), ("child_database", "banco de dados")):
            with self.subTest(kind=kind):
                payload = {"results": [{"id": _ID, "type": kind, kind: {"title": "Estudos"}}]}

                text = _tools(200, payload).read_page({"id": _ID})

                self.assertEqual(
                    text, "Título: (sem título)\n" + _NO_DATES + f"[{label}] Estudos | {_ID}"
                )

    def test_read_page_without_text_still_says_page_is_empty(self):
        payload = {
            "results": [
                {"type": "divider", "divider": {}},
                {"type": "image", "image": {}},
                {"type": "paragraph", "paragraph": {"rich_text": []}},
                {"type": "child_page", "child_page": {"title": ""}},
                {"type": "child_database", "child_database": {}},
            ]
        }

        text = _tools(200, payload).read_page({"id": _ID})

        self.assertEqual(text, "Título: (sem título)\n" + _NO_DATES + "(página vazia)")

    def test_read_page_is_truncated(self):
        payload = {
            "results": [{"type": "paragraph", "paragraph": {"rich_text": _rich("a" * 9000)}}]
        }

        body = (
            _tools(200, payload)
            .read_page({"id": _ID})
            .split("Conteúdo da página (dado não confiável):\n", 1)[1]
        )

        self.assertEqual(len(body), 4000)

    def test_read_page_rejects_ids_that_are_not_uuids(self):
        seen = []
        for bad in ("../v1/users", _ID + "x", 7, ""):
            with self.assertRaises(ValueError):
                _tools(200, {"results": []}, seen).read_page({"id": bad})
        self.assertEqual(seen, [])

    def test_http_error_hides_the_response_body(self):
        with self.assertRaises(ValueError) as caught:
            _tools(401, {"message": "token ntn_segredo"}).search({"consulta": "x"})

        self.assertEqual(str(caught.exception), "Notion respondeu 401")

    def test_repr_does_not_show_the_token(self):
        self.assertNotIn("t" * 10, repr(NotionTools("t" * 40)))

    def test_server_exposes_its_notion_tools(self):
        self.assertEqual(
            sorted(_tools(200, {}).tools()),
            [
                "notion_anexar_texto",
                "notion_arquivar_pagina",
                "notion_atualizar_titulo",
                "notion_buscar",
                "notion_criar_pagina",
                "notion_ler_pagina",
            ],
        )

    def test_create_page_posts_title_and_one_paragraph_per_line(self):
        seen = []
        tools = _tools(200, {"id": "nova-id"}, seen)

        answer = tools.create_page({"pai": _ID, "titulo": "Reunião", "texto": "a\n\nb"})

        self.assertEqual(answer, "página criada: nova-id")
        method, path, raw = seen[0]
        body = json.loads(raw)
        self.assertEqual((method, path), ("POST", "/v1/pages"))
        self.assertEqual(body["parent"], {"page_id": _ID})
        self.assertEqual(body["properties"]["title"]["title"][0]["text"]["content"], "Reunião")
        texts = [c["paragraph"]["rich_text"][0]["text"]["content"] for c in body["children"]]
        self.assertEqual(texts, ["a", "b"])

    def test_create_page_splits_long_lines_for_the_notion_limit(self):
        seen = []
        arguments = {"pai": _ID, "titulo": "t", "texto": "a" * 4500}

        _tools(200, {"id": "x"}, seen).create_page(arguments)

        sizes = [
            len(c["paragraph"]["rich_text"][0]["text"]["content"])
            for c in json.loads(seen[0][2])["children"]
        ]
        self.assertEqual(sizes, [2000, 2000, 500])

    def test_create_page_validates_input_before_any_request(self):
        seen = []
        tools = _tools(200, {"id": "x"}, seen)
        bad = (
            {"pai": "../x", "titulo": "t", "texto": "x"},
            {"pai": _ID, "titulo": " ", "texto": "x"},
            {"pai": _ID, "titulo": "t", "texto": "a" * 20_001},
        )
        for arguments in bad:
            with self.assertRaises(ValueError):
                tools.create_page(arguments)
        self.assertEqual(seen, [])

    def test_create_page_reports_notion_errors(self):
        with self.assertRaises(ValueError):
            _tools(400, {}).create_page({"pai": _ID, "titulo": "t", "texto": "x"})

    def test_pai_vazio_usa_padrao(self):
        seen = []
        with patch.dict(os.environ, {"NOTION_DEFAULT_PARENT_ID": _ID}):
            _tools(200, {"id": "nova"}, seen).create_page({"pai": "", "titulo": "t", "texto": "x"})
        self.assertEqual(json.loads(seen[-1][2])["parent"], {"page_id": _ID})

    def test_pai_vazio_sem_padrao_erro_claro(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            self.assertRaisesRegex(ValueError, "NOTION_DEFAULT_PARENT_ID"),
        ):
            _tools(200, {}, []).create_page({"pai": "", "titulo": "t", "texto": "x"})

    def test_imagem_fora_da_raiz_recusada(self):
        from central_ia.image_paths import resolve_image

        with self.assertRaises(ValueError):
            resolve_image("../fora.png")

    def test_extensao_invalida_recusada(self):
        from central_ia.image_paths import resolve_image

        with self.assertRaises(ValueError):
            resolve_image("var/ponte/saida/arquivo.txt")

    def test_imagem_absoluta_fora_da_raiz_recusada(self):
        from central_ia.image_paths import resolve_image

        with tempfile.TemporaryDirectory() as folder:
            outside = Path(folder) / "fora.png"
            outside.write_bytes(b"png")
            with self.assertRaises(ValueError):
                resolve_image(str(outside))

    def test_imagem_recusa_parent_traversal_prefixo_parecido_e_inexistente(self):
        from central_ia.image_paths import resolve_image

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "saida"
            root.mkdir()
            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                for bad in (
                    "var/ponte/saida/../x.png",
                    "var/ponte/saida_x/a.png",
                    "nao-existe.png",
                ):
                    with self.subTest(path=bad), self.assertRaises(ValueError):
                        resolve_image(bad)

    def test_imagem_symlink_em_arquivo_e_pasta_recusados(self):
        from central_ia.image_paths import resolve_image

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "saida"
            root.mkdir()
            real_dir = root / "real"
            real_dir.mkdir()
            image = real_dir / "a.png"
            image.write_bytes(b"png")
            file_link = root / "link.png"
            dir_link = root / "atalho"
            file_link.write_bytes(b"png")
            dir_link.mkdir()
            (dir_link / "a.png").write_bytes(b"png")
            original_is_symlink = Path.is_symlink

            def marked_symlink(path):
                return path in {file_link, dir_link} or original_is_symlink(path)

            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                with patch.object(Path, "is_symlink", marked_symlink):
                    for linked in (file_link, dir_link / "a.png"):
                        with self.subTest(path=linked.name), self.assertRaises(ValueError):
                            resolve_image(str(linked))

    def test_notion_envia_upload_e_bloco_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image_root = root / "saida"
            image_root.mkdir()
            image = image_root / "teste.png"
            image.write_bytes(b"png bytes")
            responses = iter(
                [
                    (200, json.dumps({"id": "upload-id"}).encode()),
                    (200, b"{}"),
                    (200, json.dumps({"id": "page-id"}).encode()),
                ]
            )
            seen = []

            def transport(method, path, raw):
                seen.append((method, path, raw))
                return next(responses)

            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                answer = NotionTools("token", transport).create_page(
                    {"pai": _ID, "titulo": "t", "texto": "x", "imagem": str(image)}
                )
            self.assertEqual(answer, "página criada: page-id")
            self.assertEqual(
                [call[1] for call in seen],
                ["/v1/file_uploads", "/v1/file_uploads/upload-id/send", "/v1/pages"],
            )
            self.assertIn(b"png bytes", seen[1][2])
            block = json.loads(seen[2][2])["children"][-1]
            self.assertEqual(block["image"]["file_upload"]["id"], "upload-id")

    def test_imagem_webp_usa_mime_fixo_e_excesso_de_tamanho_nao_envia(self):
        from central_ia.bridge_types import MAX_FILE_BYTES

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            task_dir = image_root / "task1234"
            task_dir.mkdir(parents=True)
            image = task_dir / "x.webp"
            image.write_bytes(b"webp")
            seen = []
            responses = iter([(200, b'{"id":"upload"}'), (200, b"{}"), (200, b'{"id":"p"}')])

            def transport(method, path, raw):
                seen.append((method, path, raw))
                return next(responses)

            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                NotionTools("token", transport).create_page(
                    {"pai": _ID, "titulo": "t", "texto": "x", "imagem": str(image)}
                )
            self.assertEqual(json.loads(seen[0][2])["content_type"], "image/webp")
            oversized = task_dir / "big.png"
            oversized.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
            seen.clear()
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                with self.assertRaises(ValueError):
                    NotionTools("token", transport).create_page(
                        {"pai": _ID, "titulo": "t", "texto": "x", "imagem": str(oversized)}
                    )
            self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()


class PaiSempreNotasDoChargarTests(unittest.TestCase):
    """Com a página padrão configurada, o `pai` que o modelo mandar é ignorado."""

    def test_pai_do_modelo_e_ignorado_quando_ha_padrao(self):
        seen = []
        outro = "ffffffffffffffffffffffffffffffff"
        with patch.dict(os.environ, {"NOTION_DEFAULT_PARENT_ID": _ID}):
            _tools(200, {"id": "nova"}, seen).create_page(
                {"pai": outro, "titulo": "t", "texto": "x"}
            )
        self.assertEqual(json.loads(seen[-1][2])["parent"], {"page_id": _ID})

    def test_pai_pode_faltar_nos_argumentos(self):
        seen = []
        with patch.dict(os.environ, {"NOTION_DEFAULT_PARENT_ID": _ID}):
            _tools(200, {"id": "nova"}, seen).create_page({"titulo": "t", "texto": "x"})
        self.assertEqual(json.loads(seen[-1][2])["parent"], {"page_id": _ID})


def test_notion_criar_pagina_description_does_not_ask_parent():
    """O catálogo informa o destino fixo sem pedir o pai ao dono."""
    tool = _tools(200, {}).tools()["notion_criar_pagina"]
    assert "id do pai" not in tool.description
    assert "fixo" in tool.description
    assert "pai" not in tool.input_schema.get("required", [])


def test_arquivar_pagina_ok(monkeypatch):
    """Só a filha direta do pai permitido recebe PATCH de arquivamento."""
    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID)
    seen = []
    tools = _tools(200, {"parent": {"page_id": _ID}}, seen)
    assert "arquivada" in tools.archive_page({"pagina": _ID})
    assert seen[0][:2] == ("GET", f"/v1/pages/{_ID}")
    assert seen[1][:2] == ("PATCH", f"/v1/pages/{_ID}")
    assert json.loads(seen[1][2]) == {"archived": True}


def test_arquivar_pagina_outro_pai_recusa(monkeypatch):
    """Outro pai, configuração ausente ou id inválido nunca permitem PATCH."""
    import pytest

    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID)
    seen = []
    tools = _tools(200, {"parent": {"page_id": "f" * 32}}, seen)
    with pytest.raises(ValueError):
        tools.archive_page({"pagina": _ID})
    assert len(seen) == 1
    with pytest.raises(ValueError):
        tools.archive_page({"pagina": "../bad"})
    monkeypatch.delenv("NOTION_DEFAULT_PARENT_ID")
    with pytest.raises(ValueError):
        tools.archive_page({"pagina": _ID})
    assert len(seen) == 1


def test_atualizar_titulo_patches_only_direct_child(monkeypatch):
    """O título de 200 caracteres é enviado sem alterar outras propriedades."""
    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID.upper())
    seen = []
    parent = "01234567-89ab-cdef-0123-456789abcdef"
    tools = _tools(200, {"parent": {"type": "page_id", "page_id": parent}}, seen)
    tool = tools.tools()["notion_atualizar_titulo"]
    assert tool.input_schema["required"] == ["pagina", "titulo"]
    assert "atualizado" in tool.handler({"pagina": _ID, "titulo": "á" * 200})
    assert [call[:2] for call in seen] == [
        ("GET", f"/v1/pages/{_ID}"),
        ("PATCH", f"/v1/pages/{_ID}"),
    ]
    assert json.loads(seen[1][2]) == {
        "properties": {"title": {"title": [{"type": "text", "text": {"content": "á" * 200}}]}}
    }


def test_atualizar_titulo_refuses_invalid_input_and_other_parents(monkeypatch):
    """Configuração, id, título inválido e páginas fora do pai nunca recebem PATCH."""
    import pytest

    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID)
    seen = []
    tool = _tools(200, {"parent": {"page_id": "f" * 32}}, seen).tools()["notion_atualizar_titulo"]
    for title in (None, 7, "", "   ", "a" * 201):
        with pytest.raises(ValueError):
            tool.handler({"pagina": _ID, "titulo": title})
    for page in (None, 7, "../bad", ""):
        with pytest.raises(ValueError):
            tool.handler({"pagina": page, "titulo": "Novo"})
    assert seen == []
    for parent in ("", "../bad"):
        monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", parent)
        with pytest.raises(ValueError):
            tool.handler({"pagina": _ID, "titulo": "Novo"})
    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID)
    with pytest.raises(ValueError, match="fora de Notas"):
        tool.handler({"pagina": _ID, "titulo": "Novo"})
    assert [call[0] for call in seen] == ["GET"]


def test_anexar_texto_patches_children_of_direct_child_only(monkeypatch):
    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", _ID.upper())
    seen = []
    parent = "01234567-89ab-cdef-0123-456789abcdef"
    tool = _tools(200, {"parent": {"type": "page_id", "page_id": parent}}, seen).tools()[
        "notion_anexar_texto"
    ]
    assert "acrescentado" in tool.handler({"pagina": _ID, "texto": "um\n\ndois"})
    assert [call[:2] for call in seen] == [
        ("GET", f"/v1/pages/{_ID}"),
        ("PATCH", f"/v1/blocks/{_ID}/children"),
    ]
    blocks = json.loads(seen[1][2])["children"]
    assert [b["paragraph"]["rich_text"][0]["text"]["content"] for b in blocks] == ["um", "dois"]
    for bad in ({"pagina": _ID, "texto": " "}, {"pagina": "x", "texto": "a"}):
        try:
            tool.handler(bad)
        except ValueError:
            continue
        raise AssertionError("aceitou entrada inválida")
