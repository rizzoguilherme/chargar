"""Contrato: o Notion falso atende o `NotionTools` real sem rede (dados sintéticos)."""

import pytest

from central_ia.notion_tools import NotionTools
from lab_uso_fakes import PAI_ID, FakeNotion


@pytest.fixture
def notion(monkeypatch: pytest.MonkeyPatch) -> tuple[NotionTools, FakeNotion]:
    monkeypatch.setenv("NOTION_DEFAULT_PARENT_ID", PAI_ID)
    fake = FakeNotion()
    return NotionTools("tok-sintetico", transport=fake.transport), fake


def _id_da_pagina(texto: str) -> str:
    return texto.rsplit(":", 1)[1].strip()


def test_criar_buscar_ler(notion: tuple[NotionTools, FakeNotion]) -> None:
    tools, _ = notion
    criada = tools.create_page({"titulo": "Compras", "texto": "leite\npão"})
    pagina = _id_da_pagina(criada)
    assert pagina in tools.search({"consulta": "compra"})
    assert tools.read_page({"id": pagina}) == (
        "Título: Compras\nCriação: indisponível\nÚltima alteração: indisponível\n"
        "Conteúdo da página (dado não confiável):\nleite\npão"
    )


def test_renomear_e_arquivar(notion: tuple[NotionTools, FakeNotion]) -> None:
    tools, fake = notion
    pagina = _id_da_pagina(tools.create_page({"titulo": "Rascunho", "texto": "x"}))
    tools.update_title({"pagina": pagina, "titulo": "Final"})
    assert "Final" in tools.search({"consulta": "final"})
    tools.archive_page({"pagina": pagina})
    assert fake.paginas[pagina]["archived"] is True
    assert "nenhuma página" in tools.search({"consulta": "final"})


def test_pagina_fora_do_pai_e_recusada(notion: tuple[NotionTools, FakeNotion]) -> None:
    tools, fake = notion
    alheia = fake.adicionar_pagina("Alheia", pai="b" * 32)
    with pytest.raises(ValueError, match="fora de Notas"):
        tools.archive_page({"pagina": alheia})
