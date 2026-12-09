"""Lógica pura da varredura de GPU do PC: grade de configurações e teto de VRAM."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lab_pc"))

from varredura import TETO_VRAM_MIB, excede_teto, grade, montar_comando  # noqa: E402


def test_teto_de_vram_15_5_gb() -> None:
    assert TETO_VRAM_MIB == 15872
    assert excede_teto(15873) is True
    assert excede_teto(15872) is False


def test_grade_e_produto_cartesiano() -> None:
    g = grade({"n_cpu_moe": [10, 24], "flash_attn": [0, 1], "ctk": ["f16"]})
    assert len(g) == 4
    assert {"n_cpu_moe": 24, "flash_attn": 1, "ctk": "f16"} in g


def test_comando_llama_bench_sem_shell() -> None:
    cmd = montar_comando(
        Path("llama-bench.exe"), Path("m.gguf"), {"n_cpu_moe": 10, "flash_attn": 1, "ctk": "q8_0"}
    )
    assert isinstance(cmd, list)
    assert cmd[:3] == ["llama-bench.exe", "-m", "m.gguf"]
    assert "--n-cpu-moe" in cmd and "10" in cmd
    assert "-fa" in cmd and "-ctk" in cmd and "q8_0" in cmd
