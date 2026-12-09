"""Print da tela do PC em PNG, só com a biblioteca padrão (GDI por `ctypes` e `zlib`).

Roda na sessão do dono (tarefa "Central IA - Abrir"): o MCP em S4U não enxerga a área de
trabalho. Captura todas as telas (tela virtual). Acima de `MAX_BYTES`, reduz pela metade.
"""

from __future__ import annotations

import struct
import zlib

MAX_BYTES = 5 * 1024 * 1024  # limite do sendPhoto do Telegram usado pelo Chargar


def png(width: int, height: int, bgra: bytes, *, step: int = 1) -> bytes:
    """Codifica pixels BGRA de cima para baixo em PNG RGB, pegando 1 de cada `step` pixels."""
    if width <= 0 or height <= 0 or len(bgra) != width * height * 4 or step < 1:
        raise ValueError("pixels inconsistentes com o tamanho")
    linhas = []
    for y in range(0, height, step):
        linha = bgra[y * width * 4 : (y + 1) * width * 4]
        rgb = bytearray(len(linha) // 4 * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = linha[2::4], linha[1::4], linha[0::4]
        if step > 1:
            rgb = b"".join(rgb[x * 3 : x * 3 + 3] for x in range(0, width, step))
        linhas.append(b"\x00" + bytes(rgb))
    largura = len(range(0, width, step))
    altura = len(linhas)

    def bloco(tipo: bytes, dados: bytes) -> bytes:
        corpo = tipo + dados
        return struct.pack(">I", len(dados)) + corpo + struct.pack(">I", zlib.crc32(corpo))

    cabecalho = struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + bloco(b"IHDR", cabecalho)
        + bloco(b"IDAT", zlib.compress(b"".join(linhas), 6))
        + bloco(b"IEND", b"")
    )


def capturar() -> bytes:  # pragma: no cover - precisa de Windows com área de trabalho
    """Captura a tela virtual inteira e devolve o PNG (reduzido se passar de `MAX_BYTES`)."""
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.SetProcessDPIAware()  # sem isso, tela com escala sai cortada
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    tela = user32.GetDC(0)
    memoria = gdi32.CreateCompatibleDC(tela)
    bitmap = gdi32.CreateCompatibleBitmap(tela, width, height)
    try:
        gdi32.SelectObject(memoria, bitmap)
        if not gdi32.BitBlt(memoria, 0, 0, width, height, tela, x, y, 0x00CC0020):  # SRCCOPY
            raise OSError("BitBlt falhou")

        class _Header(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]  # fmt: skip

        header = _Header(ctypes.sizeof(_Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memoria, bitmap, 0, height, buffer, ctypes.byref(header), 0):
            raise OSError("GetDIBits falhou")
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memoria)
        user32.ReleaseDC(0, tela)
    for step in (1, 2, 3, 4):
        imagem = png(width, height, buffer.raw, step=step)
        if len(imagem) <= MAX_BYTES:
            return imagem
    raise OSError("print grande demais mesmo reduzido")
