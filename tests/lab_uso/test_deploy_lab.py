"""Testes do provisionamento do laboratório (custo, TTL, livro-caixa)."""

import importlib.util
import json
from pathlib import Path

import pytest

_CAMINHO = Path(__file__).resolve().parents[2] / "deploy" / "lab" / "provisionar.py"
_spec = importlib.util.spec_from_file_location("provisionar", _CAMINHO)
provisionar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(provisionar)


def test_pior_caso_brl_vm_5_32_72h() -> None:
    esperado = (5 * 0.03 + 32 * 0.002) * 6.0 * 72 * 1.3
    assert provisionar.pior_caso_brl(5, 32, 72) == pytest.approx(esperado)


def test_pior_caso_rejeita_horas_negativas() -> None:
    with pytest.raises(ValueError):
        provisionar.pior_caso_brl(5, 32, -1)


def test_cloud_init_rejeita_ttl_acima_de_72h() -> None:
    with pytest.raises(ValueError):
        provisionar.renderizar_cloud_init(73, "ocid1.compartment.oc1..x")


def test_cloud_init_tem_dead_man_e_reserva() -> None:
    texto = provisionar.renderizar_cloud_init(72, "ocid1.compartment.oc1..x")
    assert "instance_principal" in texto
    assert "shutdown -h" in texto
    assert "72" in texto


def test_autorizar_recusa_acima_do_teto() -> None:
    assert provisionar.autorizar(acumulado_brl=0.0, novo_pior_caso_brl=240.0) is True
    assert provisionar.autorizar(acumulado_brl=800.0, novo_pior_caso_brl=240.0) is False


def test_registrar_custo_acrescenta_linha_json(tmp_path: Path) -> None:
    arq = tmp_path / "custos.jsonl"
    provisionar.registrar_custo({"evento": "criacao"}, arq)
    provisionar.registrar_custo({"evento": "encerramento"}, arq)
    linhas = [json.loads(x) for x in arq.read_text(encoding="utf-8").splitlines()]
    assert [x["evento"] for x in linhas] == ["criacao", "encerramento"]
    assert all("utc" in x for x in linhas)
