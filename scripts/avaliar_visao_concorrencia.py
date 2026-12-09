"""Débito 48: visão do Qwen (mmproj) em prints reais e concorrência no roteador local.

Três etapas, todas contra o `llama-server` em modo roteador (`--models-max 1`):
- `capturar`: tira N prints reais da tela do PC pela ferramenta `pc_print` do MCP `casa` (cliente do projeto;
  o token vem do `token_file`). Os PNG ficam em `var/visao-prints/` (fora do git: mostram a tela do dono).
- `visao`: manda cada print ao Gemma e ao Qwen com a mesma pergunta e grava texto e tempo para revisão humana.
- `concorrencia`: dois pedidos ao mesmo tempo (Telegram + Jarvis) em três cenários, medindo latência e erro.
Usa a GPU: rodar em terminal próprio, fora da sessão do agente.

Uso: `$env:PYTHONPATH='.'; $env:MCP_SERVERS_FILE='.env/mcp-servers-pc.json'; python scripts/avaliar_visao_concorrencia.py capturar`
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from central_ia.agent_chat import ChatClient, ChatConfig, ChatError  # noqa: E402
from central_ia.code_mode import load_servers  # noqa: E402
from central_ia.mcp_client import McpError, McpHttpClient  # noqa: E402

_LOGGER = logging.getLogger("avaliar_visao_concorrencia")
PRINTS = Path("var/visao-prints")
PERGUNTA = "Descreva a tela: janelas, textos e botões visíveis."
GEMMA, QWEN = "gemma-64k", "qwen3.5-9b-abliterated"
_TEXTO = [{"role": "user", "content": "Em duas frases, explique o que é um relé."}]


def capturar(quantidade: int, intervalo: float) -> int:
    """Tira `quantidade` prints pelo MCP `casa`; devolve quantos foram salvos."""
    servidor = next((s for s in load_servers() if s.name == "casa"), None)
    if servidor is None:
        sys.stderr.write("MCP_SERVERS_FILE sem o servidor `casa`\n")
        return 0
    cliente = McpHttpClient(servidor, call_timeout=60.0)
    PRINTS.mkdir(parents=True, exist_ok=True)
    salvos = 0
    for indice in range(1, quantidade + 1):
        try:
            texto, imagens = cliente.call_tool_parts("pc_print", {})
        except McpError as erro:
            _LOGGER.warning("print %d falhou: %s", indice, erro)
            continue
        if not imagens:
            _LOGGER.warning("print %d sem imagem: %s", indice, texto[:120])
            continue
        (PRINTS / f"print-{indice:02d}.png").write_bytes(imagens[0])
        salvos += 1
        _LOGGER.info("print %d salvo (%d KB)", indice, len(imagens[0]) // 1024)
        time.sleep(intervalo)
    return salvos


def _imagem(dados: bytes, pergunta: str = PERGUNTA) -> list[dict[str, Any]]:
    """Mensagem de visão no mesmo formato de `LocalMedia.describe`."""
    codificada = base64.b64encode(dados).decode("ascii")
    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": pergunta},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{codificada}"}},
            ],
        }
    ]


def _cliente(url: str, modelo: str, timeout: float) -> ChatClient:
    return ChatClient(ChatConfig(url, "", modelo), timeout=timeout)


def _medir(cliente: ChatClient, mensagens: list[dict[str, Any]]) -> dict[str, Any]:
    """Uma chamada: texto, segundos e erro."""
    inicio = time.perf_counter()
    try:
        texto, erro = cliente.complete(mensagens), ""
    except (ChatError, OSError) as exc:
        texto, erro = "", str(exc)
    return {"s": round(time.perf_counter() - inicio, 2), "texto": texto, "erro": erro}


def visao(
    url: str,
    saida: Path,
    timeout: float,
    pergunta: str = PERGUNTA,
    modelos: tuple[str, ...] = (QWEN, GEMMA),
) -> None:
    """Cada print em cada modelo; o texto vai para revisão humana (sem verdade-base automática)."""
    resultados = []
    for modelo in modelos:
        cliente = _cliente(url, modelo, timeout)
        for png in sorted(PRINTS.glob("print-*.png")):
            medida = _medir(cliente, _imagem(png.read_bytes(), pergunta))
            resultados.append({"modelo": modelo, "print": png.name, **medida})
            _LOGGER.info(
                "%s %s %.1fs erro=%s", modelo, png.name, medida["s"], medida["erro"] or "-"
            )
    saida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")


def concorrencia(url: str, saida: Path, timeout: float, rodadas: int) -> None:
    """Dois pedidos simultâneos: texto+texto no Qwen, texto+visão no Qwen e texto no Qwen+visão no Gemma."""
    prints = sorted(PRINTS.glob("print-*.png"))
    foto = _imagem(prints[0].read_bytes()) if prints else _TEXTO
    qwen, gemma = _cliente(url, QWEN, timeout), _cliente(url, GEMMA, timeout)
    cenarios = {
        "qwen_texto+qwen_texto": ((qwen, _TEXTO), (qwen, _TEXTO)),
        "qwen_texto+qwen_visao": ((qwen, _TEXTO), (qwen, foto)),
        "qwen_texto+gemma_visao": ((qwen, _TEXTO), (gemma, foto)),
    }
    resultados: dict[str, list[Any]] = {}
    for nome, pedidos in cenarios.items():
        _medir(qwen, _TEXTO)  # começa com o Qwen carregado
        for rodada in range(rodadas):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futuros = [pool.submit(_medir, cliente, msgs) for cliente, msgs in pedidos]
                medidas = [f.result() for f in futuros]
            resultados.setdefault(nome, []).append(
                [{"s": m["s"], "erro": m["erro"]} for m in medidas]
            )
            _LOGGER.info(
                "%s r%d: %s", nome, rodada + 1, [(m["s"], m["erro"] or "ok") for m in medidas]
            )
    saida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """CLI das três etapas."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("etapa", choices=("capturar", "visao", "concorrencia"))
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--quantidade", type=int, default=4)
    parser.add_argument("--intervalo", type=float, default=11.0)
    parser.add_argument("--rodadas", type=int, default=3)
    parser.add_argument("--pergunta", default=PERGUNTA)
    parser.add_argument("--modelos", default=f"{QWEN},{GEMMA}", help="Nomes separados por vírgula.")
    parser.add_argument("--saida", type=Path)
    args = parser.parse_args(argv)
    if args.etapa == "capturar":
        return 0 if capturar(args.quantidade, args.intervalo) else 1
    saida = args.saida or Path(f"var/{args.etapa}-qwen.json")
    if args.etapa == "visao":
        visao(args.url, saida, args.timeout, args.pergunta, tuple(args.modelos.split(",")))
    else:
        concorrencia(args.url, saida, args.timeout, args.rodadas)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
