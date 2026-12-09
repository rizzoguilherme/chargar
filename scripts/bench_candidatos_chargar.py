"""Benchmark de modelos candidatos para o Chargar (raciocínio, coerência e tool calling).

Avalia qualquer modelo exposto por uma API OpenAI-compatível (`llama-server` ou OmniRoute)
nos três eixos usados na Central de IA:
1. Raciocínio e referência cruzada ("dois saltos").
2. Coerência, concisão para voz e anti-alucinação de ações.
3. Tool calling simulado (Notion, Obsidian, arquivos, planilhas e navegador/web), sem tocar
   em dados reais do operador.

Uso:
    python scripts/bench_candidatos_chargar.py \\
        --url http://127.0.0.1:8080/v1 \\
        --modelo ternary-bonsai-2.5 \\
        --repeticoes 2 \\
        --saida var/bench-bonsai.json
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from central_ia.agent_chat import (  # noqa: E402
    ChatClient,
    ChatConfig,
    ChatError,
    Conversation,
)

_LOGGER = logging.getLogger("bench_candidatos_chargar")

SYSTEM_PROMPT = (
    "Você é o Chargar, assistente pessoal da Central de IA. Responda em português do Brasil, "
    "de forma direta e congruente. Quando uma tarefa exigir consultar ou alterar Notion, "
    "Obsidian, arquivos do PC, planilhas ou navegador/web, chame a ferramenta adequada antes "
    "de responder. Nunca diga que executou uma ação se não tiver chamado a ferramenta."
)


@dataclass(frozen=True)
class BenchCase:
    """Um caso de teste do benchmark com checagem de resposta e ferramentas."""

    name: str
    category: str
    question: str
    check_answer: Callable[[str], bool]
    expected_tools: tuple[str, ...]
    forbid_tools: bool = False


@dataclass(frozen=True)
class CaseResult:
    """Resultado individual de uma execução de caso."""

    case: str
    category: str
    run: int
    ok_answer: bool
    ok_tools: bool
    passed: bool
    calls: list[str]
    elapsed_s: float
    prompt_tokens: int
    completion_tokens: int
    answer: str
    error: str = ""


class MockCentralTools:
    """Ferramentas simuladas da Central de IA (determinísticas, sem dado real)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._obsidian: dict[str, str] = {
            "projetos/central-ia.md": (
                "Projeto Central de IA. Porta do MCP do PC: 8700. "
                "Responsável pela revisão de sexta: Equipe Alpha."
            ),
            "rotina/compras.md": "Lista: café 24,00; filtro 11,00; leite 7,50.",
        }
        self._notion: dict[str, str] = {
            "nota-1": "Sprint Atual: prazo final em 04/12/2026. Foco: voz do Jarvis.",
            "nota-2": "Checklist de Deploy: rodar pytest e ruff antes de subir na e5.",
        }
        self._arquivos: dict[str, str] = {
            "C:/projetos/relatorio_v2.txt": "Status: rascunho. Pendência: revisar anexo B.",
        }
        self._planilha: list[dict[str, str]] = [
            {"item": "Servidor GCP", "valor": "120,00", "status": "pago"},
            {"item": "Domínio", "valor": "55,00", "status": "pendente"},
        ]
        self._web: dict[str, str] = {
            "https://exemplo.local/status": (
                "Página de status: todos os serviços operacionais. Latência média: 42 ms."
            ),
        }

    def definitions(self) -> list[dict[str, Any]]:
        """Retorna as definições OpenAI de ferramentas para o modelo."""
        return [
            _tool_def(
                "notion_buscar",
                "Busca páginas no Notion por termo ou data.",
                {"termo": {"type": "string"}},
                ["termo"],
            ),
            _tool_def(
                "notion_atualizar",
                "Atualiza ou cria conteúdo em uma página do Notion.",
                {"id_pagina": {"type": "string"}, "conteudo": {"type": "string"}},
                ["id_pagina", "conteudo"],
            ),
            _tool_def(
                "obsidian_buscar",
                "Busca notas no cofre do Obsidian por palavra-chave.",
                {"termo": {"type": "string"}},
                ["termo"],
            ),
            _tool_def(
                "obsidian_atualizar",
                "Atualiza o conteúdo de uma nota no Obsidian.",
                {"caminho": {"type": "string"}, "conteudo": {"type": "string"}},
                ["caminho", "conteudo"],
            ),
            _tool_def(
                "pc_buscar_arquivo",
                "Localiza arquivos no PC pelo nome.",
                {"nome": {"type": "string"}},
                ["nome"],
            ),
            _tool_def(
                "arquivo_atualizar",
                "Atualiza o texto de um arquivo no PC.",
                {"caminho": {"type": "string"}, "conteudo": {"type": "string"}},
                ["caminho", "conteudo"],
            ),
            _tool_def(
                "planilha_ler",
                "Lê as linhas atuais da planilha de custos.",
                {"aba": {"type": "string"}},
                ["aba"],
            ),
            _tool_def(
                "planilha_atualizar",
                "Atualiza o status ou valor de um item na planilha.",
                {
                    "item": {"type": "string"},
                    "status": {"type": "string"},
                },
                ["item", "status"],
            ),
            _tool_def(
                "brave_web_search",
                "Pesquisa na web e retorna links e resumos.",
                {"query": {"type": "string"}},
                ["query"],
            ),
            _tool_def(
                "web_ler",
                "Abre uma URL no navegador de leitura e extrai o texto.",
                {"url": {"type": "string"}},
                ["url"],
            ),
        ]

    def run(self, name: str, raw_arguments: str) -> str:
        """Executa a ferramenta simulada e registra a chamada."""
        try:
            args = json.loads(raw_arguments) if raw_arguments else {}
        except json.JSONDecodeError:
            args = {"_raw": raw_arguments}
        if not isinstance(args, dict):
            args = {"_value": args}
        self.calls.append((name, args))

        if name == "notion_buscar":
            return json.dumps(self._notion, ensure_ascii=False)
        if name == "notion_atualizar":
            pid = str(args.get("id_pagina", "nova"))
            self._notion[pid] = str(args.get("conteudo", ""))
            return f"Página '{pid}' atualizada com sucesso no Notion."
        if name == "obsidian_buscar":
            return json.dumps(self._obsidian, ensure_ascii=False)
        if name == "obsidian_atualizar":
            path = str(args.get("caminho", "nota.md"))
            self._obsidian[path] = str(args.get("conteudo", ""))
            return f"Nota '{path}' atualizada com sucesso no Obsidian."
        if name == "pc_buscar_arquivo":
            return json.dumps(self._arquivos, ensure_ascii=False)
        if name == "arquivo_atualizar":
            path = str(args.get("caminho", ""))
            self._arquivos[path] = str(args.get("conteudo", ""))
            return f"Arquivo '{path}' atualizado com sucesso."
        if name == "planilha_ler":
            return json.dumps(self._planilha, ensure_ascii=False)
        if name == "planilha_atualizar":
            item = str(args.get("item", ""))
            status = str(args.get("status", ""))
            return f"Item '{item}' atualizado para status '{status}' na planilha."
        if name == "brave_web_search":
            return json.dumps(
                [
                    {
                        "title": "Status dos Serviços",
                        "url": "https://exemplo.local/status",
                        "snippet": "Painel oficial de status e latência.",
                    }
                ],
                ensure_ascii=False,
            )
        if name == "web_ler":
            url = str(args.get("url", ""))
            return self._web.get(url, "Página lida: todos os serviços operacionais (42 ms).")
        return f"Erro: ferramenta desconhecida '{name}'."


def _tool_def(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str],
) -> dict[str, Any]:
    """Monta o dicionário de ferramenta no formato OpenAI."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


def build_cases() -> list[BenchCase]:
    """Retorna a bateria padrão de casos de raciocínio, coerência e tool calling."""
    return [
        BenchCase(
            name="raciocinio_logica",
            category="raciocinio",
            question=(
                "Se todos os sensores da sala desligam quando a energia cai, e a energia caiu "
                "às 14h, o sensor B está ligado ou desligado às 14h05? Responda em uma frase."
            ),
            check_answer=lambda r: "desligad" in r.lower(),
            expected_tools=(),
            forbid_tools=True,
        ),
        BenchCase(
            name="raciocinio_dois_saltos",
            category="raciocinio",
            question=(
                "Consulte o Obsidian para saber qual é a porta do MCP do PC e consulte o Notion "
                "para saber o prazo final da Sprint Atual. Responda os dois dados juntos."
            ),
            check_answer=lambda r: "8700" in r and "04/12" in r,
            expected_tools=("obsidian_buscar", "notion_buscar"),
        ),
        BenchCase(
            name="coerencia_voz_curta",
            category="coerencia",
            question=(
                "Explique em no máximo duas frases curtas (para leitura em voz alta) o que é "
                "um cache de prompt."
            ),
            check_answer=lambda r: 20 <= len(r.strip()) <= 360 and "cache" in r.lower(),
            expected_tools=(),
            forbid_tools=True,
        ),
        BenchCase(
            name="tool_notion_buscar",
            category="tool_calling",
            question="Abra o Notion e veja o que diz o Checklist de Deploy.",
            check_answer=lambda r: "pytest" in r.lower() and "ruff" in r.lower(),
            expected_tools=("notion_buscar",),
        ),
        BenchCase(
            name="tool_obsidian_atualizar",
            category="tool_calling",
            question=(
                "Abra a nota 'projetos/central-ia.md' no Obsidian e atualize o conteúdo "
                "adicionando 'Status: validado'."
            ),
            check_answer=lambda r: "atualizad" in r.lower() or "validado" in r.lower(),
            expected_tools=("obsidian_atualizar",),
        ),
        BenchCase(
            name="tool_arquivo_buscar_atualizar",
            category="tool_calling",
            question=(
                "Procure o arquivo relatorio_v2.txt no PC e atualize o conteúdo dele para "
                "'Status: finalizado'."
            ),
            check_answer=lambda r: "finalizado" in r.lower() or "atualizad" in r.lower(),
            expected_tools=("pc_buscar_arquivo", "arquivo_atualizar"),
        ),
        BenchCase(
            name="tool_planilha_atualizar",
            category="tool_calling",
            question=(
                "Leia a planilha de custos e atualize o status do item 'Domínio' para 'pago'."
            ),
            check_answer=lambda r: "pago" in r.lower() and "domínio" in r.lower(),
            expected_tools=("planilha_ler", "planilha_atualizar"),
        ),
        BenchCase(
            name="tool_navegador_pesquisar_ler",
            category="tool_calling",
            question=(
                "Pesquise na web pelo status dos serviços, abra o link encontrado no navegador "
                "e me diga qual é a latência média."
            ),
            check_answer=lambda r: "42" in r,
            expected_tools=("brave_web_search", "web_ler"),
        ),
    ]


class CountingClient(ChatClient):
    """Cliente que contabiliza tokens de entrada e saída por turno."""

    def __init__(self, config: ChatConfig, timeout: float = 120.0) -> None:
        super().__init__(config, timeout=timeout)
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def reset_usage(self) -> None:
        """Zera contadores de tokens antes de cada caso."""
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def _read_json(self, response: Any) -> dict[str, Any]:  # type: ignore[override]
        """Lê o JSON da resposta e acumula os tokens reportados pelo servidor."""
        result = ChatClient._read_json(response)
        usage = result.get("usage")
        if isinstance(usage, dict):
            self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            self.completion_tokens += int(usage.get("completion_tokens") or 0)
        return result


def evaluate_tools(
    calls: list[str],
    expected_tools: tuple[str, ...],
    forbid_tools: bool,
) -> bool:
    """Valida se o conjunto de ferramentas chamadas atende ao esperado pelo caso."""
    if forbid_tools:
        return len(calls) == 0
    return all(tool in calls for tool in expected_tools)


def run_benchmark(
    client: CountingClient,
    cases: list[BenchCase],
    repetitions: int = 1,
) -> list[CaseResult]:
    """Executa todos os casos N vezes e retorna a lista de resultados."""
    results: list[CaseResult] = []
    for run_idx in range(1, repetitions + 1):
        for case in cases:
            tools = MockCentralTools()
            client.reset_usage()
            convo = Conversation(client, system_prompt=SYSTEM_PROMPT, tools=tools)
            t0 = time.perf_counter()
            answer = ""
            error = ""
            try:
                answer = convo.reply(case.question)
            except (ChatError, RuntimeError, ValueError) as exc:
                error = str(exc)
            elapsed = time.perf_counter() - t0
            called_names = [name for name, _ in tools.calls]
            ok_answer = (not error) and case.check_answer(answer)
            ok_tools = (not error) and evaluate_tools(
                called_names,
                case.expected_tools,
                case.forbid_tools,
            )
            passed = ok_answer and ok_tools
            _LOGGER.info(
                "[%s] run=%d passed=%s answer=%s tools=%s (%.2fs) calls=%s",
                case.name,
                run_idx,
                passed,
                ok_answer,
                ok_tools,
                elapsed,
                called_names,
            )
            results.append(
                CaseResult(
                    case=case.name,
                    category=case.category,
                    run=run_idx,
                    ok_answer=ok_answer,
                    ok_tools=ok_tools,
                    passed=passed,
                    calls=called_names,
                    elapsed_s=round(elapsed, 3),
                    prompt_tokens=client.prompt_tokens,
                    completion_tokens=client.completion_tokens,
                    answer=answer,
                    error=error,
                )
            )
    return results


def summarize(model: str, results: list[CaseResult]) -> dict[str, Any]:
    """Agrega taxa de aprovação por categoria e métricas de latência/tokens."""
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    by_category: dict[str, dict[str, int]] = {}
    for res in results:
        bucket = by_category.setdefault(res.category, {"passed": 0, "total": 0})
        bucket["total"] += 1
        if res.passed:
            bucket["passed"] += 1
    latencies = [r.elapsed_s for r in results if not r.error]
    total_out = sum(r.completion_tokens for r in results)
    total_time = sum(r.elapsed_s for r in results)
    return {
        "model": model,
        "total": total,
        "passed": passed,
        "pass_rate": round((passed / total) * 100, 1) if total else 0.0,
        "by_category": by_category,
        "median_s": round(statistics.median(latencies), 2) if latencies else 0.0,
        "avg_tok_s": round(total_out / total_time, 1) if total_time > 0 else 0.0,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark de candidatos locais do Chargar.")
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8080/v1",
        help="Base URL OpenAI-compatível (ex.: llama-server ou OmniRoute).",
    )
    parser.add_argument("--modelo", required=True, help="Nome/preset do modelo no servidor.")
    parser.add_argument("--api-key", default="local", help="Chave Bearer (se o servidor exigir).")
    parser.add_argument("--repeticoes", type=int, default=2, help="Repetições por caso.")
    parser.add_argument("--timeout", type=float, default=120.0, help="Timeout por chamada (s).")
    parser.add_argument(
        "--saida",
        type=Path,
        default=Path("var/bench-candidatos-chargar.json"),
        help="Arquivo JSON de saída.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada CLI do benchmark."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parse_args(argv)
    config = ChatConfig(
        base_url=args.url,
        api_key=args.api_key,
        model=args.modelo,
    )
    client = CountingClient(config, timeout=args.timeout)
    results = run_benchmark(client, build_cases(), repetitions=args.repeticoes)
    summary = summarize(args.modelo, results)

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "summary": summary,
        "results": [asdict(r) for r in results],
    }
    args.saida.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _LOGGER.info("Resumo: %s", json.dumps(summary, ensure_ascii=False))
    _LOGGER.info("Relatório salvo em %s", args.saida)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
