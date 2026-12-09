"""Testes do gerador de guia visual (skills/esp32-montagem)."""

import importlib.util
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent / "skills" / "esp32-montagem"
_spec = importlib.util.spec_from_file_location(
    "montar_visual", RAIZ / "scripts" / "montar_visual.py"
)
montar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(montar)


def _circuito() -> dict:
    return json.loads((RAIZ / "circuits" / "mic-teste.json").read_text(encoding="utf-8"))


def test_circuito_do_microfone_gera_html(tmp_path):
    saida = tmp_path / "mic.html"
    montar.gerar(RAIZ / "circuits" / "mic-teste.json", saida)
    html = saida.read_text(encoding="utf-8")
    assert "__DADOS__" not in html and "Microfone redondo" in html


def test_pino_inexistente_falha():
    d = _circuito()
    d["fios"][0]["para"] = "mic.XYZ"
    with pytest.raises(ValueError, match="pino inexistente"):
        montar.validar(d)


def test_fio_sem_passo_falha():
    d = _circuito()
    d["passos"][1]["fios"] = []
    with pytest.raises(ValueError, match="nenhum passo"):
        montar.validar(d)
