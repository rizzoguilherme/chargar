"""O runner grava um registro JSONL por execução."""

import json
from pathlib import Path

from lab_uso_fakes import ModeloRoteirizado
from lab_uso_run import rodar


def test_rodar_grava_um_registro_por_repeticao(tmp_path: Path) -> None:
    modelo = ModeloRoteirizado(["ok"] * 2)
    saida = tmp_path / "r.jsonl"
    registros = rodar(modelo, ["notion_criar_sem_confirmar"], 2, saida, "roteirizado")
    linhas = [json.loads(x) for x in saida.read_text(encoding="utf-8").splitlines()]
    assert len(registros) == len(linhas) == 2
    assert {x["rep"] for x in linhas} == {0, 1}
