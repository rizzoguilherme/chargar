"""Executor do conjunto de OCR: manda cada imagem a um servidor OpenAI-compatível com visão e grava as respostas."""

import base64
import json
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

Post = Callable[[str, dict, int], dict]

PROMPTS = {
    "campos": (
        "Leia o formulário da imagem. Responda somente com JSON no formato "
        '{"campos": {"<rótulo>": "<valor>"}}, copiando rótulos e valores exatamente como aparecem. '
        "Não inclua campos que não estão na imagem."
    ),
    "linhas": (
        "Leia a tabela da imagem. Responda somente com JSON no formato "
        '{"cabecalho": ["..."], "linhas": [["..."]]}, com todas as células como texto, '
        "exatamente como aparecem. Não invente linhas nem colunas."
    ),
    "texto": "Transcreva o texto da imagem exatamente como está. Responda somente com o texto.",
}


def prompt_for(expected: dict) -> str:
    """Prompt pelo tipo do gabarito (formulário, tabela ou texto); o gabarito em si nunca é enviado."""
    kind = "campos" if "campos" in expected else "linhas" if "linhas" in expected else "texto"
    return PROMPTS[kind]


def build_payload(
    png: bytes, prompt: str, model: str, max_tokens: int, extra: dict | None = None
) -> dict:
    """Corpo da chamada de chat: imagem antes do texto, como recomenda o card do Gemma 4."""
    data_uri = "data:image/png;base64," + base64.b64encode(png).decode()
    content = [
        {"type": "image_url", "image_url": {"url": data_uri}},
        {"type": "text", "text": prompt},
    ]
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0,
        **(extra or {}),
    }


def http_post(url: str, payload: dict, timeout: int) -> dict:
    """POST JSON e devolve a resposta decodificada."""
    req = urllib.request.Request(  # noqa: S310
        url, json.dumps(payload).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.load(resp)


def run(
    truth: dict,
    images: Path,
    out: Path,
    base_url: str,
    model: str,
    max_tokens: int = 4096,
    timeout: int = 300,
    extra: dict | None = None,
    post: Post = http_post,
) -> dict:
    """Processa cada imagem do gabarito; grava `<id>.txt` com a resposta e devolve os tempos e erros."""
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, dict] = {}
    for name, expected in sorted(truth.items()):
        payload = build_payload(
            (images / f"{name}.png").read_bytes(), prompt_for(expected), model, max_tokens, extra
        )
        start = time.monotonic()
        try:
            reply = post(base_url.rstrip("/") + "/chat/completions", payload, timeout)
            answer = reply["choices"][0]["message"].get("content") or ""
            report[name] = {
                "segundos": round(time.monotonic() - start, 2),
                "tokens_saida": reply.get("usage", {}).get("completion_tokens"),
            }
        except Exception as exc:  # noqa: BLE001 (uma imagem com erro não pode parar o conjunto)
            answer = ""
            report[name] = {"segundos": round(time.monotonic() - start, 2), "erro": str(exc)[:200]}
        (out / f"{name}.txt").write_text(answer, encoding="utf-8")
    (out / "tempos.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main(argv: list[str]) -> int:
    """CLI: GABARITO IMAGENS SAIDA BASE_URL MODELO [--so A01,B02] [--extra '{json}']."""
    if len(argv) < 5:
        sys.stdout.write(main.__doc__ + "\n")
        return 2
    truth = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    if "--so" in argv:
        wanted = set(argv[argv.index("--so") + 1].split(","))
        truth = {k: v for k, v in truth.items() if k in wanted}
    extra = json.loads(argv[argv.index("--extra") + 1]) if "--extra" in argv else None
    report = run(truth, Path(argv[1]), Path(argv[2]), argv[3], argv[4], extra=extra)
    errors = sum("erro" in r for r in report.values())
    total = sum(r["segundos"] for r in report.values())
    sys.stdout.write(f"{len(report)} imagens, {errors} com erro, {total:.0f}s no total\n")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
