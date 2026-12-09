"""Roteador de modelo por capacidade: regras determinísticas, classificador opcional e tabela função → modelos."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePath

CODE, VISION, LONG_CONTEXT, SUMMARY, SEARCH, SPEECH = (
    "code",
    "vision",
    "long_context",
    "summary",
    "search",
    "speech",
)

LONG_CONTEXT_TOKENS = 48_000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".pdf"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
CODE_HINTS = (
    "```",
    "def ",
    "class ",
    ".py",
    ".js",
    ".ts",
    "pytest",
    "bug",
    "refator",
    "implemente",
)

# Nomes dos combos do OmniRoute, do mais ao menos preferido. Listas vazias ainda não têm modelo
# definido: preencher com os resultados dos testes de docs/plano-testes-por-funcao.md.
DEFAULT_TABLE: dict[str, list[str]] = {
    CODE: ["local-gptoss-64k"],
    LONG_CONTEXT: ["local-gptoss-128k"],
    SUMMARY: ["local-gptoss-64k"],
    SEARCH: [],
    VISION: [],
    SPEECH: [],
}


@dataclass
class Request:
    """Pedido a rotear: texto, anexos, tamanho estimado e uma dica opcional de quem chamou."""

    text: str = ""
    attachments: list[str] = field(default_factory=list)
    est_tokens: int = 0
    kind: str | None = None  # "title", "summary" ou "search", quando o chamador sabe


@dataclass
class Route:
    """Decisão: capacidade, modelo escolhido (None se a tabela está vazia) e o motivo."""

    capability: str
    model: str | None
    reason: str


def classify(request: Request) -> str | None:
    """Capacidade pedida por regras fixas, ou None quando a regra não decide."""
    suffixes = {PurePath(a).suffix.lower() for a in request.attachments}
    if suffixes & IMAGE_SUFFIXES:
        return VISION
    if suffixes & AUDIO_SUFFIXES:
        return SPEECH
    if request.kind in ("title", "summary"):
        return SUMMARY
    if request.kind == "search":
        return SEARCH
    if request.est_tokens > LONG_CONTEXT_TOKENS:
        return LONG_CONTEXT
    text = request.text.lower()
    if any(hint in text for hint in CODE_HINTS):
        return CODE
    return None


def pick_model(models: list[str], loaded: str | None = None, tolerance: int = 1) -> str | None:
    """Primeiro da lista, mas mantém o *loaded* se ele estiver até *tolerance* posições atrás."""
    if not models:
        return None
    if loaded in models and models.index(loaded) <= tolerance:
        return loaded
    return models[0]


def route(
    request: Request,
    loaded: str | None = None,
    table: dict[str, list[str]] | None = None,
    fallback: Callable[[Request], str] | None = None,
) -> Route:
    """Escolhe o modelo: regras, depois *fallback* (classificador), e por fim o executor de código."""
    capability = classify(request)
    reason = "regra"
    if capability is None and fallback is not None:
        capability, reason = fallback(request), "classificador"
    if capability is None:
        capability, reason = CODE, "padrão"
    models = (table or DEFAULT_TABLE).get(capability, [])
    model = pick_model(models, loaded)
    return Route(capability, model, reason if model else f"{reason}; sem modelo definido")
