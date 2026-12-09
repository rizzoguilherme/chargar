"""Gera os sprites da janela do Chargar a partir de `assets/janela/ChargarWindows.jpg`.

Ferramenta de autor, roda no PC com Pillow (fora dos requisitos do Chargar). Gera:
- `assets/janela/chargar-recorte.webp`: personagem sem o fundo branco;
- `assets/janela/chargar-linhas.webp`: só as linhas verdes, extraídas por matiz.
Depois embute os dois como data URI em `central_ia/janela_client.html`.
"""

from __future__ import annotations

import base64
import logging
import re
import sys
from pathlib import Path

from PIL import Image

_RAIZ = Path(__file__).resolve().parents[1]
_FONTE = _RAIZ / "assets" / "janela" / "ChargarWindows.jpg"
_SAIDA = _RAIZ / "assets" / "janela"
_PAGINA = _RAIZ / "central_ia" / "janela_client.html"
_LADO = 720  # lado do sprite final, em pixels
_LIMITE_BYTES = 200 * 1024
_LOGGER = logging.getLogger("gerar-sprites-janela")


def _recorte(imagem: Image.Image) -> Image.Image:
    """Tira o fundo quase branco: pixel claro e sem cor vira transparente, com borda suave."""
    rgba = imagem.convert("RGBA")
    pixels = rgba.load()
    for y in range(rgba.height):
        for x in range(rgba.width):
            r, g, b, _ = pixels[x, y]
            claridade = min(r, g, b)
            cor = max(r, g, b) - claridade
            if claridade >= 238 and cor <= 12:
                pixels[x, y] = (r, g, b, 0)
            elif claridade >= 220 and cor <= 12:
                pixels[x, y] = (r, g, b, int((238 - claridade) / 18 * 255))
    return rgba


def _linhas(imagem: Image.Image) -> Image.Image:
    """Mantém só o verde das linhas (verde domina vermelho e azul); o resto fica transparente."""
    rgba = imagem.convert("RGBA")
    pixels = rgba.load()
    for y in range(rgba.height):
        for x in range(rgba.width):
            r, g, b, _ = pixels[x, y]
            forca = g - max(r, b)
            if g >= 110 and forca >= 35:
                pixels[x, y] = (r, g, b, min(255, forca * 3))
            else:
                pixels[x, y] = (0, 0, 0, 0)
    return rgba


def _enquadrar(imagem: Image.Image, caixa: tuple[int, int, int, int]) -> Image.Image:
    recortada = imagem.crop(caixa)
    escala = _LADO / max(recortada.size)
    tamanho = (round(recortada.width * escala), round(recortada.height * escala))
    return recortada.resize(tamanho, Image.Resampling.LANCZOS)


def _salvar_webp(imagem: Image.Image, destino: Path) -> int:
    for qualidade in (90, 80, 70, 60):
        imagem.save(destino, "WEBP", quality=qualidade, method=6)
        if destino.stat().st_size <= _LIMITE_BYTES:
            break
    tamanho = destino.stat().st_size
    if tamanho > _LIMITE_BYTES:
        raise SystemExit(f"{destino.name} passou de 200 KB ({tamanho} bytes)")
    return tamanho


def _embutir(pagina: str, identificador: str, arquivo: Path) -> str:
    uri = "data:image/webp;base64," + base64.b64encode(arquivo.read_bytes()).decode("ascii")
    padrao = re.compile(rf'(<img id="{identificador}"[^>]*?src=")[^"]*(")')
    novo, n = padrao.subn(lambda m: m.group(1) + uri + m.group(2), pagina)
    if n != 1:
        raise SystemExit(f"marcador <img id={identificador!r}> não encontrado uma vez")
    return novo


def main() -> int:
    """Gera os dois WebP e atualiza a página com eles."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    original = Image.open(_FONTE).convert("RGB")
    recorte = _recorte(original)
    linhas = _linhas(original)
    caixa = recorte.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if caixa is None:
        raise SystemExit("não achei o personagem na imagem")
    margem = 12
    caixa = (
        max(0, caixa[0] - margem),
        max(0, caixa[1] - margem),
        min(original.width, caixa[2] + margem),
        min(original.height, caixa[3] + margem),
    )
    saida_recorte = _SAIDA / "chargar-recorte.webp"
    saida_linhas = _SAIDA / "chargar-linhas.webp"
    tamanhos = (
        _salvar_webp(_enquadrar(recorte, caixa), saida_recorte),
        _salvar_webp(_enquadrar(linhas, caixa), saida_linhas),
    )
    _LOGGER.info("sprites gerados: %s bytes", tamanhos)
    pagina = _PAGINA.read_text(encoding="utf-8")
    pagina = _embutir(pagina, "recorte", saida_recorte)
    pagina = _embutir(pagina, "linhas", saida_linhas)
    _PAGINA.write_text(pagina, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
