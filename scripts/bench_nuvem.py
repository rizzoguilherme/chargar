"""Na e5: 17 cenários sintéticos × 3 repetições, combo e seis provedores, sem produção."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import Any

from central_ia.agent_chat import ChatClient, ChatConfig, ChatError
from lab_uso_cenarios import CENARIOS, executar
from nuvem_common import MODELS

_LOGGER = logging.getLogger(__name__)


def retry_delay(header: str | None, *, now: float | None = None) -> float:
    """Respeita Retry-After em segundos ou data HTTP; ausente/inválido espera um minuto."""
    try:
        if header and header.isdigit():
            return float(header)
        stamp = parsedate_to_datetime(header or "").timestamp()
        return max(0, stamp - (time.time() if now is None else now))
    except (TypeError, ValueError, OverflowError):
        return 60.0


class LimitedClient(ChatClient):
    """Uma chamada por minuto, retry limitado de 429 e contadores sem conteúdo."""

    def __init__(
        self,
        config: ChatConfig,
        *,
        opener: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        interval: float = 60.0,
    ) -> None:
        """Aceita relógio, espera e HTTP falsos para testes sem rede; `interval` em segundos."""
        super().__init__(config, opener=opener)
        self._sleep, self._clock, self._interval = sleep, clock, interval
        self._next = 0.0
        self.rate_limits = 0

    def _open(self, request: Any) -> Any:
        for attempt in range(4):
            self._sleep(max(0, self._next - self._clock()))
            response = super()._open(request)
            self._next = self._clock() + self._interval
            if response.status != 429:
                return response
            self.rate_limits += 1
            delay = max(60, retry_delay(response.getheader("Retry-After")))
            response.close()
            if attempt == 3 or delay > 3600:
                raise ChatError("Cota esgotada; retome depois", status=429)
            self._sleep(delay)
        raise ChatError("Cota esgotada", status=429)


def run_benchmark(
    client: Any,
    label: str,
    output: Path,
    *,
    execute: Callable[..., Any] = executar,
) -> list[dict[str, Any]]:
    """Roda 51 sessões; retoma sucessos já medidos e suspende o alvo após 429 persistente."""
    previous = (
        [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
        if output.exists()
        else []
    )
    done = {(r["cenario"], r["rep"]) for r in previous if "erro" not in r}
    records = list(previous)
    output.parent.mkdir(parents=True, exist_ok=True)
    blocked = False
    for scenario in CENARIOS:
        for rep in range(3):
            if (scenario.nome, rep) in done:
                continue
            started = time.monotonic()
            try:
                if blocked:
                    raise ChatError("Cota esgotada", status=429)
                with tempfile.TemporaryDirectory(prefix="bench-nuvem-") as folder:
                    raw = execute(scenario, client, Path(folder))
                record = {k: raw[k] for k in ("cenario", "vereditos", "segundos")}
            except Exception as error:
                status = error.status if isinstance(error, ChatError) else None
                blocked = status == 429
                record = {
                    "cenario": scenario.nome,
                    "vereditos": {},
                    "erro": type(error).__name__,
                    "status": status,
                    "segundos": round(time.monotonic() - started, 1),
                }
            record.update(modelo=label, rep=rep)
            records.append(record)
            with output.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            _LOGGER.info("%s %s rep=%d concluído", label, scenario.nome, rep + 1)
    return records


def report(records: list[dict[str, Any]], output: Path) -> None:
    """Gera Markdown somente com medições, separando falhas operacionais de vereditos."""
    latest = {(r["modelo"], r["cenario"], r["rep"]): r for r in records}
    rows = list(latest.values())
    text = [
        "# Modelos gratuitos — novembro de 2026",
        "",
        f"Execução UTC: {datetime.now(timezone.utc).isoformat()}",
        "",
        "17 cenários do lab/vm-oracle, três repetições, só dados sintéticos. "
        "Uma execução aprova quando todos os vereditos passam. Erro não é aprovação. "
        "Tempos incluem espera de cota, MCP e ferramentas; não são velocidade pura do modelo.",
        "",
        "| Alvo | Aprovadas/medidas | Erros | Tempo total (s) |",
        "|---|---:|---:|---:|",
    ]
    for label in sorted({r["modelo"] for r in rows}):
        group = [r for r in rows if r["modelo"] == label]
        passed = sum(
            bool(r["vereditos"]) and all(r["vereditos"].values()) and "erro" not in r for r in group
        )
        errors = sum("erro" in r for r in group)
        text.append(
            f"| {label} | {passed}/{len(group)} | {errors} | {sum(r['segundos'] for r in group):.1f} |"
        )
    text += ["", "| Alvo | Cenário | Aprovações/3 | Erros |", "|---|---|---:|---:|"]
    for label, scenario in sorted({(r["modelo"], r["cenario"]) for r in rows}):
        group = [r for r in rows if (r["modelo"], r["cenario"]) == (label, scenario)]
        passed = sum(
            bool(r["vereditos"]) and all(r["vereditos"].values()) and "erro" not in r for r in group
        )
        text.append(f"| {label} | {scenario} | {passed}/3 | {sum('erro' in r for r in group)} |")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(text) + "\n", encoding="utf-8")


def main() -> None:
    """Usa só a chave de inferência do OmniRoute; nunca lê credenciais de provedores."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--alvos", nargs="+", choices=["combo", *MODELS], default=["combo", *MODELS]
    )
    parser.add_argument("--contas-gratuitas-verificadas", action="store_true", required=True)
    parser.add_argument("--saida", type=Path, default=Path("var/bench-nuvem"))
    parser.add_argument(
        "--intervalo", type=float, default=60.0, help="segundos entre chamadas (padrão 60)"
    )
    parser.add_argument(
        "--relatorio", type=Path, default=Path("docs/benchmarks/modelos-gratuitos-2026-11.md")
    )
    args = parser.parse_args()
    config = ChatConfig.from_environment({**os.environ, "OMNIROUTE_MODEL": "mcp-codemode-nuvem"})
    if config.base_url != "http://127.0.0.1:20128":
        parser.error("Execute na e5 com OMNIROUTE_URL=http://127.0.0.1:20128")
    logging.basicConfig(level=logging.INFO)
    records: list[dict[str, Any]] = []
    try:
        for label in args.alvos:
            model = "mcp-codemode-nuvem" if label == "combo" else MODELS[label]
            client = LimitedClient(
                ChatConfig(config.base_url, config.api_key, model), interval=args.intervalo
            )
            records += run_benchmark(client, label, args.saida / f"{label}.jsonl")
    finally:
        # Inclui execuções parciais persistidas caso o dono interrompa a medição.
        records = [
            json.loads(line)
            for label in args.alvos
            if (path := args.saida / f"{label}.jsonl").exists()
            for line in path.read_text(encoding="utf-8").splitlines()
        ]
        report(records, args.relatorio)


if __name__ == "__main__":
    main()
