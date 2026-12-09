"""Varredura de configurações do llama.cpp na GPU do PC (para o operador rodar depois).

Para cada combinação roda `llama-bench`, mede o pico de VRAM com `nvidia-smi` e grava um CSV.
Aborta a combinação (e a varredura do modelo) se a VRAM passar de 15,5 GB (15872 MiB).
Uso: python scripts/lab_pc/varredura.py --bench C:/dev/llama-cpp/llama-bench.exe \
    --modelo C:/dev/llama-cpp/models/x.gguf --saida var/lab/varredura.csv
"""

from __future__ import annotations

import argparse
import csv
import itertools
import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

TETO_VRAM_MIB = 15872  # 15,5 GB
_LOGGER = logging.getLogger(__name__)
GRADE_PADRAO: dict[str, list[Any]] = {
    "n_cpu_moe": [0, 8, 10, 16, 24],
    "n_gpu_layers": [99],
    "threads": [8, 16],
    "ubatch": [256, 512],
    "flash_attn": [0, 1],
    "ctk": ["f16", "q8_0", "q4_0"],
}
_FLAGS = {
    "n_cpu_moe": "--n-cpu-moe",
    "n_gpu_layers": "-ngl",
    "threads": "-t",
    "ubatch": "-ub",
    "flash_attn": "-fa",
    "ctk": "-ctk",
}


def excede_teto(vram_mib: int) -> bool:
    """Verdadeiro se o uso de VRAM passou do teto de 15,5 GB."""
    return vram_mib > TETO_VRAM_MIB


def grade(opcoes: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """Produto cartesiano das opções, como lista de dicionários."""
    chaves = list(opcoes)
    return [
        dict(zip(chaves, valores, strict=True)) for valores in itertools.product(*opcoes.values())
    ]


def montar_comando(bench: Path, modelo: Path, config: dict[str, Any]) -> list[str]:
    """Linha de comando do `llama-bench` (lista de argumentos, nunca shell)."""
    comando = [str(bench), "-m", str(modelo), "-p", "512", "-n", "128", "-o", "csv"]
    for chave, valor in config.items():
        comando += [_FLAGS[chave], str(valor)]
        if chave == "ctk":  # V acompanha K, salvo variação explícita
            comando += ["-ctv", str(valor)]
    return comando


def _vram_mib() -> int:
    smi = shutil.which("nvidia-smi")
    if smi is None:
        raise FileNotFoundError("nvidia-smi não encontrado")
    saida = subprocess.run(  # noqa: S603 - argumentos fixos
        [smi, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(saida.stdout.strip().splitlines()[0])


def _medir(comando: list[str]) -> tuple[str, int]:
    """Roda o comando amostrando a VRAM; mata o processo se passar do teto."""
    pico = 0
    processo = subprocess.Popen(comando, stdout=subprocess.PIPE, text=True)  # noqa: S603
    saida: list[str] = []
    leitor = threading.Thread(target=lambda: saida.append(processo.stdout.read()), daemon=True)
    leitor.start()
    while processo.poll() is None:
        pico = max(pico, _vram_mib())
        if excede_teto(pico):
            processo.kill()
            raise MemoryError(f"VRAM {pico} MiB acima do teto")
        time.sleep(0.5)
    leitor.join()
    return "".join(saida), pico


def main() -> None:
    """Interface de linha de comando."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--modelo", type=Path, required=True)
    parser.add_argument("--saida", type=Path, default=Path("var/lab/varredura.csv"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with args.saida.open("a", newline="", encoding="utf-8") as arquivo:
        escritor = csv.writer(arquivo)
        for config in grade(GRADE_PADRAO):
            try:
                texto, pico = _medir(montar_comando(args.bench, args.modelo, config))
                escritor.writerow(
                    [args.modelo.name, config, pico, "ok", texto.replace("\n", " | ")]
                )
            except MemoryError as erro:
                _LOGGER.warning("config %s abortada: %s", config, erro)
                escritor.writerow([args.modelo.name, config, "", "abortada_vram", str(erro)])
            arquivo.flush()


if __name__ == "__main__":
    main()
