"""Entrada do Chargar completo no PC: o pipeline da e5 com o modelo local, sem polling do Telegram.

Monta `telegram_runtime.build_poller` com a janela (`AvatarHub`), serve `/voz` e a janela só em
`127.0.0.1` e mantém o processo vivo. O bot do Telegram tem um consumidor só (a e5): aqui nunca
roda `run_forever`. Escritas passam pelo cartão da janela; sem janela aberta, nada é gravado.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import threading

from central_ia.avatar_ws import AvatarHub
from central_ia.telegram_runtime import _serve_window, _window_settings, build_poller
from central_ia.whatsapp_runtime import load_dotenv

_LOGGER = logging.getLogger(__name__)
_LOOPBACK = "127.0.0.1"
_VOICE_PORT = "8086"
_PC_ENV_FILE = Path(".env/chargar-pc.env")


@dataclass(frozen=True)
class ChargarPcConfig:
    """Ambiente validado do `chargar_pc` e as definições da janela (host, porta, token)."""

    values: dict[str, str]
    window: tuple[str, int, str]


def _exigir_loopback(values: Mapping[str, str], name: str) -> None:
    """Recusa `name` definido com endereço diferente de `127.0.0.1`."""
    valor = values.get(name, "").strip()
    if valor and valor != _LOOPBACK:
        raise ValueError(f"{name} precisa ser {_LOOPBACK} no chargar_pc")


def _exigir_casa(values: Mapping[str, str]) -> None:
    """O MCP `casa` com `token_file` existente é obrigatório: sem ele não há ferramentas do PC."""
    arquivo = values.get("MCP_SERVERS_FILE", "").strip()
    try:
        servidores = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("MCP_SERVERS_FILE ilegível: o servidor casa é obrigatório") from None
    casa = next((s for s in servidores if isinstance(s, dict) and s.get("name") == "casa"), None)
    token_file = casa.get("token_file") if casa else None
    if not isinstance(token_file, str) or not Path(token_file).is_file():
        raise ValueError("servidor casa ausente ou token_file inexistente em MCP_SERVERS_FILE")


def config_chargar_pc(values: Mapping[str, str]) -> ChargarPcConfig:
    """Valida o ambiente e fixa loopback para voz, janela e origem das decisões."""
    for name in ("CHARGAR_VOICE_HOST", "AVATAR_HOST", "AVATAR_DECISION_PEER"):
        _exigir_loopback(values, name)
    _exigir_casa(values)
    final = {
        **values,
        "CHARGAR_VOICE_HOST": _LOOPBACK,
        "CHARGAR_VOICE_PORT": values.get("CHARGAR_VOICE_PORT", "").strip() or _VOICE_PORT,
        "AVATAR_HOST": _LOOPBACK,
        "AVATAR_DECISION_PEER": _LOOPBACK,
    }
    settings = _window_settings(final)
    if settings is None:
        raise ValueError("AVATAR_TOKEN_FILE é obrigatório: sem janela não há cartão de escrita")
    return ChargarPcConfig(values=final, window=settings)


def _carregar_ambiente() -> Mapping[str, str]:
    """Carrega só `.env/chargar-pc.env` (bot de teste): o token de produção não entra no PC."""
    load_dotenv(_PC_ENV_FILE)
    return os.environ


def main(argv: list[str] | None = None, *, wait: Callable[[], object] | None = None) -> int:
    """Sobe o pipeline no PC e segura o processo; `wait` é injetável para teste."""
    del argv
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = config_chargar_pc(_carregar_ambiente())
    except ValueError as error:
        _LOGGER.error("chargar_pc recusado: %s", error)
        return 2
    hub = AvatarHub()
    poller = build_poller(config.values, background_chat=True, window=hub)
    _serve_window(config.window, hub, poller)
    _LOGGER.info("Chargar no PC no ar (sem polling do Telegram)")
    try:
        (wait or threading.Event().wait)()
    except KeyboardInterrupt:
        _LOGGER.info("Chargar no PC encerrado")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
