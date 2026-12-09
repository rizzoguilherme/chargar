"""Gera o conjunto sintético de OCR e visão: HTML → PNG (Edge) com gabarito JSON exato.

Todos os dados são fictícios (nomes, CNPJs, valores e códigos aleatórios com semente fixa).
O grupo D degrada cópias dos grupos A e B e exige Pillow.
Uso: python scripts/gerar_conjunto_ocr.py [PASTA_SAIDA]
"""

import html
import json
import random
import subprocess  # noqa: S404
import sys
import tempfile
from pathlib import Path

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
SEED = 20261026
NAMES = [
    "Empresa Exemplo Ltda",
    "Comércio Aurora ME",
    "Serviços Horizonte SA",
    "Indústria Pinheiro",
]
CITIES = ["Brasília", "São Paulo", "Belém", "Curitiba", "Fortaleza"]
CSS = (
    "body{font-family:Arial;margin:32px;color:#111;background:#fff}"
    "h1{font-size:22px}.row{display:flex;margin:6px 0}.l{width:230px;color:#444}"
    ".v{font-weight:bold}table{border-collapse:collapse}td,th{border:1px solid #666;padding:6px 12px}"
    "th{background:#eee}p{width:640px;line-height:1.5;font-size:17px}"
)


def money(rng: random.Random) -> str:
    """Valor em reais no formato brasileiro."""
    return f"R$ {rng.randint(10, 99999):,}".replace(",", ".") + f",{rng.randint(0, 99):02d}"


def cnpj(rng: random.Random) -> str:
    """CNPJ fictício, só no formato (dígitos verificadores não são válidos)."""
    d = [rng.randint(0, 9) for _ in range(14)]
    return f"{d[0]}{d[1]}.{d[2]}{d[3]}{d[4]}.{d[5]}{d[6]}{d[7]}/{d[8]}{d[9]}{d[10]}{d[11]}-{d[12]}{d[13]}"


def date(rng: random.Random) -> str:
    """Data dd/mm/aaaa."""
    return f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(2025, 2027)}"


def form(rng: random.Random) -> tuple[str, dict]:
    """Formulário de pagamento fictício: HTML e gabarito de campos."""
    fields = {
        "Contribuinte": rng.choice(NAMES),
        "CNPJ": cnpj(rng),
        "Código de recolhimento": str(rng.randint(10000, 99999)),
        "Competência": f"{rng.randint(1, 12):02d}/{rng.randint(2025, 2027)}",
        "Vencimento": date(rng),
        "Valor principal": money(rng),
        "Número de referência": str(rng.randint(10**9, 10**10 - 1)),
    }
    rows = "".join(
        f'<div class="row"><span class="l">{k}</span><span class="v">{html.escape(v)}</span></div>'
        for k, v in fields.items()
    )
    return f"<h1>Emissão de guia (exemplo fictício)</h1>{rows}", {"campos": fields}


def table(rng: random.Random) -> tuple[str, dict]:
    """Tabela de lançamentos fictícia: HTML e gabarito por célula."""
    header = ["Data", "Descrição", "Valor", "Saldo"]
    rows = [
        [
            date(rng),
            rng.choice(["Pagamento", "Repasse", "Tarifa", "Estorno"]),
            money(rng),
            money(rng),
        ]
        for _ in range(rng.randint(4, 7))
    ]
    head = "".join(f"<th>{h}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<h1>Extrato (exemplo fictício)</h1><table><tr>{head}</tr>{body}</table>", {
        "cabecalho": header,
        "linhas": rows,
    }


def text(rng: random.Random) -> tuple[str, dict]:
    """Parágrafo com acentos, siglas e números."""
    para = (
        f"A {rng.choice(NAMES)}, CNPJ {cnpj(rng)}, sediada em {rng.choice(CITIES)}, "
        f"recolheu {money(rng)} em {date(rng)}, conforme o processo nº {rng.randint(1000, 9999)}/2026, "
        "sem pendências junto à Receita Federal ou ao Tesouro Nacional."
    )
    return f"<p>{para}</p>", {"texto": para}


def render(html_body: str, png: Path, scale: float = 1.0, size: str = "820,560") -> None:
    """Renderiza o HTML em PNG com o Edge headless."""
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(f"<!doctype html><meta charset=utf-8><style>{CSS}</style>{html_body}")
    subprocess.run(  # noqa: S603
        [
            str(EDGE),
            "--headless",
            "--disable-gpu",
            f"--force-device-scale-factor={scale}",
            f"--window-size={size}",
            f"--screenshot={png}",
            Path(f.name).as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    Path(f.name).unlink()


def degrade(png: Path, out: Path, kind: str) -> None:
    """Cópia degradada do PNG (baixa resolução, rotação, escuro ou ruído)."""
    from PIL import Image, ImageFilter, ImageOps  # noqa: PLC0415

    img = Image.open(png).convert("RGB")
    if kind == "baixa_resolucao":
        img = img.resize((img.width // 3, img.height // 3)).resize(img.size)
    elif kind == "rotacao":
        img = img.rotate(3, expand=True, fillcolor="white")
    elif kind == "escuro":
        img = ImageOps.invert(img)
    elif kind == "borrado":
        img = img.filter(ImageFilter.GaussianBlur(1.4))
    img.save(out)


def main(argv: list[str]) -> int:
    """Gera os grupos A–D na pasta indicada (padrão: temp/ocr-conjunto) e o gabarito.json."""
    out = Path(argv[0]) if argv else Path(tempfile.gettempdir()) / "ocr-conjunto"
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)  # noqa: S311 (dados fictícios, não criptografia)
    truth: dict[str, dict] = {}
    plan = [("A", form, 10), ("B", table, 8), ("C", text, 6)]
    for group, make, count in plan:
        for i in range(1, count + 1):
            body, expected = make(rng)
            name = f"{group}{i:02d}"
            render(body, out / f"{name}.png")
            truth[name] = {"grupo": group, **expected}
    kinds = ["baixa_resolucao", "rotacao", "escuro", "borrado"]
    for i, source in enumerate(["A01", "A02", "B01", "B02", "A03", "B03", "A04", "B04"]):
        kind = kinds[i % len(kinds)]
        name = f"D{i + 1:02d}"
        degrade(out / f"{source}.png", out / f"{name}.png", kind)
        truth[name] = {**truth[source], "grupo": "D", "origem": source, "degradacao": kind}
    (out / "gabarito.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    sys.stdout.write(f"{len(truth)} imagens em {out}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
