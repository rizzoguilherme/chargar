"""Põe `scripts/` no caminho de importação para testar o harness do laboratório."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
