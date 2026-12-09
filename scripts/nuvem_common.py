"""Plano público dos candidatos; não contém nem consulta credenciais de provedores."""

from typing import Any

MODELS = {
    "nvidia-ultra": "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia-lightning": "nvidia/nvidia/nemotron-3.5-lightning-30b-a3b",
    "gemini": "gemini/gemini-3.1-flash-lite",
    "cerebras": "cerebras/gpt-oss-120b",
    "openrouter-ultra": "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
    "openrouter-free": "openrouter/openrouter/free",
    "cloudflare": "cloudflare-ai/@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "groq": "groq/openai/gpt-oss-120b",
    "groq-qwen": "groq/qwen/qwen3.8-27b",
}
# Os demais alvos de MODELS permanecem apenas para benchmarks históricos.
DEFAULT_PROVIDERS = (
    "nvidia-ultra",
    "cerebras",
    "gemini",
    "groq",
    "groq-qwen",
)


def combo_payload(providers: list[str]) -> dict[str, Any]:
    """Monta fallback por prioridade, sem referência a combos locais ou pagos."""
    if not providers or len(set(providers)) != len(providers):
        raise ValueError("Escolha provedores distintos")
    if any(p not in DEFAULT_PROVIDERS for p in providers):
        raise ValueError("Provedor fora da lista de candidatos")
    return {
        "name": "mcp-codemode-nuvem",
        "strategy": "priority",
        "models": [MODELS[p] for p in providers],
    }
