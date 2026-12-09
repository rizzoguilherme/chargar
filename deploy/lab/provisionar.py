"""Cálculo de custo, TTL e livro-caixa do laboratório em VMs Oracle (sem segredos)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

USD_OCPU_H = 0.03
USD_GB_H = 0.002
CAMBIO_MINIMO = 6.0
MARGEM = 1.3
TETO_LAB_BRL = 900.0
TTL_MAX_H = 72

_MODELO = Path(__file__).with_name("cloud-init.yaml.tpl")


def pior_caso_brl(ocpus: int, mem_gb: int, horas: float, cambio: float = CAMBIO_MINIMO) -> float:
    """Custo máximo estimado (com margem de 30%) de uma VM E5.Flex por `horas`."""
    if horas < 0 or ocpus <= 0 or mem_gb <= 0:
        raise ValueError("ocpus, mem_gb devem ser positivos e horas >= 0")
    return (ocpus * USD_OCPU_H + mem_gb * USD_GB_H) * max(cambio, CAMBIO_MINIMO) * horas * MARGEM


def autorizar(
    acumulado_brl: float, novo_pior_caso_brl: float, teto_brl: float = TETO_LAB_BRL
) -> bool:
    """Diz se criar/prorrogar uma VM cabe no teto do laboratório."""
    return acumulado_brl + novo_pior_caso_brl <= teto_brl


def renderizar_cloud_init(ttl_horas: int, ocid_compartimento: str) -> str:
    """Gera o cloud-init com o dead-man switch; recusa TTL acima de 72 h."""
    if not 0 < ttl_horas <= TTL_MAX_H:
        raise ValueError(f"TTL deve estar entre 1 e {TTL_MAX_H} horas")
    texto = _MODELO.read_text(encoding="utf-8")
    return (
        texto.replace("__TTL_SEGUNDOS__", str(ttl_horas * 3600))
        .replace("__TTL_HORAS__", str(ttl_horas))
        .replace("__COMPARTIMENTO__", ocid_compartimento)
    )


def registrar_custo(evento: dict, caminho: Path) -> None:
    """Acrescenta uma linha UTC ao livro-caixa JSONL."""
    linha = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **evento}
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a", encoding="utf-8") as f:
        f.write(json.dumps(linha, ensure_ascii=False) + "\n")
