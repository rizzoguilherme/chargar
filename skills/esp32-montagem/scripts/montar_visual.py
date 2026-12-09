"""Gera o HTML animado de montagem a partir de um circuito JSON (ver circuits/mic-teste.json)."""

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CAMPOS = ("titulo", "partes", "fios", "passos", "lista")
# ids da ESP32-S3-DevKitC-1 desenhada no template (J1 e J3); manter igual às listas J1 e J3 de assets/template.html
ESP_PINOS = (
    "3V3 3V3b RST G4 G5 G6 G7 G15 G16 G17 G18 G8 G3 G46 G9 G10 G11 G12 G13 G14 5V GND "
    "GNDa TX RX G1 G2 G42 G41 G40 G39 G38 G37 G36 G35 G0 G45 G48 G47 G21 G20 G19 GNDb GNDc"
).split()


def validar(d: dict) -> None:
    """Falha cedo com mensagem objetiva: pino inexistente, fio fora de passo ou campo faltando."""
    faltam = [c for c in CAMPOS if c not in d]
    if faltam:
        raise ValueError(f"circuito sem os campos: {', '.join(faltam)}")
    pinos = {f"{p['id']}.{n['id']}" for p in d["partes"] for n in p["pinos"]}
    pinos |= {
        f"{p['id']}.{n}"
        for p in d["partes"]
        if p.get("tipo") == "esp32s3-devkitc1"
        for n in ESP_PINOS
    }
    for i, f in enumerate(d["fios"]):
        for ponta in (f["de"], f["para"]):
            if ponta not in pinos:
                raise ValueError(f"fio {i}: pino inexistente '{ponta}'")
    usados = [j for s in d["passos"] for j in s.get("fios", [])]
    sem_passo = sorted(set(range(len(d["fios"]))) - set(usados))
    if sem_passo:
        raise ValueError(f"fios que nenhum passo desenha: {sem_passo}")
    if any(j >= len(d["fios"]) for j in usados):
        raise ValueError("passo aponta para fio que não existe")


def gerar(circuito: Path, saida: Path) -> None:
    """Valida o circuito e grava o HTML autocontido em `saida`."""
    dados = json.loads(circuito.read_text(encoding="utf-8"))
    validar(dados)
    texto = (RAIZ / "assets" / "template.html").read_text(encoding="utf-8")
    js = json.dumps(dados, ensure_ascii=False).replace("</", "<\\/")
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(texto.replace("__DADOS__", js), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("uso: python montar_visual.py circuito.json saida.html")
    gerar(Path(sys.argv[1]), Path(sys.argv[2]))
    sys.stdout.write(f"{sys.argv[2]}\n")
