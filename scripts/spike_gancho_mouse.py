"""Spike: o gancho de mouse de baixo nível marca como injetado o clique do `cua-driver`?

Imprime posição e a flag `LLMHF_INJECTED` de cada clique esquerdo por N segundos (padrão 25).
Só registra x, y e a flag; nunca teclas. Descartável.
"""

# ruff: noqa: T201
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
LLMHF_INJECTED = 0x01


class MSLLHOOKSTRUCT(ctypes.Structure):
    """Estrutura entregue ao gancho de mouse de baixo nível."""

    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]  # fmt: skip


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


def main(segundos: float) -> None:
    """Instala o gancho, imprime cliques até acabar o tempo e o remove."""
    user32 = ctypes.windll.user32
    user32.CallNextHookEx.argtypes = [
        wintypes.HHOOK,
        ctypes.c_int,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK

    def proc(code: int, wparam: int, lparam: int) -> int:
        if code >= 0 and wparam == WM_LBUTTONDOWN:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            injetado = bool(info.flags & LLMHF_INJECTED)
            print(f"clique x={info.pt.x} y={info.pt.y} injetado={injetado}", flush=True)
        return user32.CallNextHookEx(None, code, wparam, lparam)

    callback = HOOKPROC(proc)  # referência viva até o fim
    gancho = user32.SetWindowsHookExW(WH_MOUSE_LL, callback, None, 0)
    if not gancho:
        raise OSError("SetWindowsHookExW falhou")
    print("gancho instalado", flush=True)
    msg = wintypes.MSG()
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        else:
            time.sleep(0.01)
    user32.UnhookWindowsHookEx(gancho)
    print("gancho removido", flush=True)


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 25.0)
