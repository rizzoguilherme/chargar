"""Regras de formato do Telegram que a ponte entrega ao agente de consulta a cada pedido."""

_RULES = (
    "Sua resposta será lida no Telegram, que não exibe Markdown.",
    "Escreva texto simples: nunca use asteriscos, # de título, crases nem tabelas;"
    " sem negrito nem itálico.",
    'Para listar, use poucas linhas começando com "- ".',
    "Seja breve e responda em português do Brasil.",
)


def telegram_rules() -> str:
    """Texto das regras de formato, montado a partir de `_RULES`."""
    return " ".join(_RULES)
