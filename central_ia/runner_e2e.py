"""Runner de E2E no PC: comentário `/e2e` num PR `chamado/<n>` vira teste contra o Bot de teste.

A sessão cloud não alcança o PC; o Runner consulta o GitHub a cada 60 s, roda um cenário do registro
fixo no Telegram Web (perfil dedicado, conta de teste) e comenta o resultado no PR. Comentário, PR e
resposta do bot são dado não confiável: nunca viram comando, caminho, URL nem nome de cenário livre.
Só o Bot de teste é falado; recusa se for o @SeuBot de produção. Tokens vêm de arquivo em `.env/`
e nunca entram em log, exceção nem `repr`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from central_ia.chamado_redacao import RedactionError, redact
from central_ia.chamados import _token_from_file, _urllib_http

_BRANCH = re.compile(r"chamado/\d+")
_LOGGER = logging.getLogger(__name__)
_MARKER = "<!-- e2e -->"
_OMITTED = "resumo omitido (dado sensível)"
_REQUEST = re.compile(r"/e2e(?: ([a-z0-9_-]{1,32}))?")
_USERNAME = re.compile(r"[A-Za-z0-9_]{3,32}")

# (bot, texto) -> resposta do bot; o navegador real é uma implementação, os testes usam fakes.
BrowserFn = Callable[[str, str], str]


class BrowserUnavailable(RuntimeError):
    """O navegador de teste não pode ser aberto (Playwright não instalado)."""


class RateLimited(RuntimeError):
    """O GitHub respondeu 403 ou 429: o laço recua antes da próxima volta."""


@dataclass(frozen=True)
class E2EResult:
    """Resultado de um cenário: `passou`, resumo curto e, se houver, o print salvo no PC."""

    passou: bool
    resumo: str
    print_path: Path | None = None


def _smoke(browser: BrowserFn, bot: str) -> E2EResult:
    """Manda `/start` ao Bot de teste e espera resposta não vazia."""
    if not browser(bot, "/start").strip():
        return E2EResult(False, "fumaça: o Bot de teste não respondeu ao /start")
    return E2EResult(True, "fumaça: o Bot de teste respondeu ao /start")


_SCENARIOS: dict[str, Callable[[BrowserFn, str], E2EResult]] = {"fumaca": _smoke}


def _handle(username: str) -> str:
    """Nome de usuário sem `@` e sem diferenciar maiúsculas."""
    return username.strip().removeprefix("@").lower()


def run_scenario(name: str, browser: BrowserFn, bot: str, prod_bot: str) -> E2EResult:
    """Roda um cenário do registro fixo contra `bot`; nunca propaga exceção do navegador.

    Recusa sem chamar o navegador se `bot` não for um usuário válido terminado em `bot`, se
    `prod_bot` estiver vazio ou se forem o mesmo bot.
    """
    scenario = _SCENARIOS.get(name)
    if scenario is None:
        return E2EResult(False, "cenário desconhecido")
    test_handle = _handle(bot)
    if (
        not _USERNAME.fullmatch(test_handle)
        or not test_handle.endswith("bot")
        or not _handle(prod_bot)
        or test_handle == _handle(prod_bot)
    ):
        return E2EResult(False, "recusado: Bot de teste inválido, ausente ou igual ao de produção")
    try:
        return scenario(browser, bot.strip())
    except BrowserUnavailable:
        return E2EResult(False, "playwright ausente")
    except Exception as error:  # noqa: BLE001 - qualquer falha do navegador vira resultado
        _LOGGER.warning("cenário %s falhou: %s", name, type(error).__name__)
        return E2EResult(False, f"falha no navegador ({type(error).__name__})")


def post_result(pr: int, result: E2EResult, post: Callable[[int, str], None]) -> None:
    """Comenta o resultado no PR; o resumo passa pelo redator e o caminho do print não sai do PC."""
    try:
        summary = redact(result.resumo)
    except RedactionError:
        summary = _OMITTED
    state = "passou" if result.passou else "falhou"
    post(pr, f"{_MARKER}\nE2E {state}\n\n{summary}")


def pending_requests(
    comments: Sequence[Mapping[str, object]], handled: set[int], owner: str
) -> list[int]:
    """Ids novos de comentários `/e2e` ou `/e2e <nome>` do `owner` em PR de branch `chamado/*`."""
    found: list[int] = []
    for comment in comments:
        cid = comment.get("id")
        user = comment.get("user")
        login = user.get("login") if isinstance(user, Mapping) else None
        if (
            isinstance(cid, int)
            and cid not in handled
            and cid not in found
            and _BRANCH.fullmatch(str(comment.get("head_ref", "")))
            and isinstance(login, str)
            and login.lower() == owner.lower()
            and _REQUEST.fullmatch(str(comment.get("body", "")))
        ):
            found.append(cid)
    return found


# (método, URL, token, corpo) -> (status HTTP, JSON); lista JSON vem como {"items": [...]}.
HttpFn = Callable[[str, str, str, dict | None], tuple[int, dict]]
_API = "https://api.github.com"
_PAGE = 100
_PAGES = 3  # shortcut: só os 300 primeiros PRs/comentários; subir se passar disso.
_DEFAULT_SCENARIO = "fumaca"
_INTERVAL_SECONDS = 60
_MAX_BACKOFF_SECONDS = 900
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Settings:
    """Configuração do Runner; os tokens ficam fora do `repr`."""

    repo: str
    read_token: str = field(repr=False)
    write_token: str = field(repr=False)
    owner: str
    bot: str
    prod_bot: str

    def __post_init__(self) -> None:
        """Repo mal formado levanta `ValueError` (vai para a URL da API)."""
        if not _REPO.fullmatch(self.repo):
            raise ValueError("repo deve ser dono/repositorio")


def _get_items(http: HttpFn, url: str, token: str) -> list[dict]:
    """Páginas de uma listagem; status diferente de 200 levanta `RuntimeError` sem token."""
    items: list[dict] = []
    for page in range(1, _PAGES + 1):
        status, payload = http(
            "GET", f"{url}{'&' if '?' in url else '?'}per_page={_PAGE}&page={page}", token, None
        )
        if status in (403, 429):
            raise RateLimited(f"GitHub respondeu {status} ao listar")
        if status != 200:
            raise RuntimeError(f"GitHub respondeu {status} ao listar")
        batch = [item for item in payload.get("items", []) if isinstance(item, dict)]
        items += batch
        if len(batch) < _PAGE:
            break
    return items


def _answered(comments: Sequence[Mapping[str, object]]) -> set[int]:
    """Ids de pedidos `/e2e` que têm, depois deles no mesmo PR, um comentário com o marcador."""
    last_marker: dict[object, int] = {}
    for index, comment in enumerate(comments):
        if _MARKER in str(comment.get("body", "")):
            last_marker[comment.get("pr")] = index
    return {
        c["id"]
        for index, c in enumerate(comments)
        if isinstance(c.get("id"), int)
        and _REQUEST.fullmatch(str(c.get("body", "")))
        and index < last_marker.get(c.get("pr"), -1)
    }


def _load_handled(path: Path, comments: Sequence[Mapping[str, object]]) -> set[int]:
    """Ids já tratados.

    Arquivo ausente ou com JSON inválido: reconstrói pelos comentários já respondidos (nunca
    reprocessa tudo). Arquivo que existe mas não abre levanta `RuntimeError`.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _answered(comments)
    except OSError:
        raise RuntimeError("runner_e2e_handled.json ilegível; ciclo interrompido") from None
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, list):
        return _answered(comments)
    return {i for i in data if isinstance(i, int)}


def _save_handled(path: Path, handled: set[int]) -> None:
    """Escrita atômica (arquivo temporário e `os.replace`)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(sorted(handled)), encoding="utf-8")
    os.replace(tmp, path)


def _collect(settings: Settings, http: HttpFn) -> list[dict]:
    """Comentários de PRs abertos `chamado/*` deste repo, já com `pr` e `head_ref`."""
    base = f"{_API}/repos/{settings.repo}"
    collected: list[dict] = []
    for pr in _get_items(http, f"{base}/pulls?state=open", settings.read_token):
        head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
        repo = head.get("repo") if isinstance(head.get("repo"), dict) else {}
        number, ref = pr.get("number"), head.get("ref")
        if not (isinstance(number, int) and isinstance(ref, str)):
            continue
        full_name = repo.get("full_name")
        if not _BRANCH.fullmatch(ref) or str(full_name).lower() != settings.repo.lower():
            continue
        for comment in _get_items(http, f"{base}/issues/{number}/comments?", settings.read_token):
            collected.append({**comment, "pr": number, "head_ref": ref})
    return collected


def poll_once(settings: Settings, http: HttpFn, browser: BrowserFn, handled_path: Path) -> None:
    """Uma volta: acha pedidos `/e2e` novos, marca como tratados, roda e comenta o resultado."""
    comments = _collect(settings, http)
    handled = _load_handled(handled_path, comments)
    by_id = {c["id"]: c for c in comments}

    def post(pr: int, body: str) -> None:
        url = f"{_API}/repos/{settings.repo}/issues/{pr}/comments"
        status, _ = http("POST", url, settings.write_token, {"body": body})
        if status not in (200, 201):
            raise RuntimeError(f"GitHub respondeu {status} ao comentar")

    for cid in pending_requests(comments, handled, settings.owner):
        comment = by_id[cid]
        handled.add(cid)
        _save_handled(handled_path, handled)  # antes de comentar: falha depois não repete
        match = _REQUEST.fullmatch(str(comment["body"]))
        name = (match.group(1) if match else None) or _DEFAULT_SCENARIO
        result = run_scenario(name, browser, settings.bot, settings.prod_bot)
        try:
            post_result(comment["pr"], result, post)
        except Exception as error:  # noqa: BLE001 - o pedido já está marcado; só registra a perda
            _LOGGER.warning(
                "resultado não comentado: pr=%s pedido=%s (%s: %s)",
                comment["pr"],
                cid,
                type(error).__name__,
                error,
            )


def settings_from_environment(values: Mapping[str, str]) -> Settings | None:
    """`Settings` se tudo estiver preenchido e os tokens (arquivos) forem diferentes; senão `None`.

    Variáveis: `GITHUB_CHAMADOS_REPO`, `GITHUB_CHAMADOS_READ_TOKEN_FILE`,
    `GITHUB_CHAMADOS_WRITE_TOKEN_FILE`, `E2E_OWNER_LOGIN`, `E2E_BOT_USERNAME` e
    `E2E_PROD_BOT_USERNAME`. Repo mal formado levanta `ValueError`.
    """
    read = _token_from_file(values.get("GITHUB_CHAMADOS_READ_TOKEN_FILE", ""))
    write = _token_from_file(values.get("GITHUB_CHAMADOS_WRITE_TOKEN_FILE", ""))
    fields = [
        values.get(name, "").strip()
        for name in (
            "GITHUB_CHAMADOS_REPO",
            "E2E_OWNER_LOGIN",
            "E2E_BOT_USERNAME",
            "E2E_PROD_BOT_USERNAME",
        )
    ]
    if not (read and write and all(fields)) or read == write:
        _LOGGER.warning("runner e2e desligado: variável ou arquivo de token ausente ou repetido")
        return None
    repo, owner, bot, prod_bot = fields
    return Settings(repo, read, write, owner, bot, prod_bot)


_WAIT_MS = 30_000
_REPLY_POLL_MS = 500
# Textos (sem o horário) das bolhas recebidas depois da última bolha enviada pelo teste.
_REPLIES_JS = """() => {
  const bubbles = [...document.querySelectorAll('.bubble')];
  const lastOut = bubbles.map((b) => b.classList.contains('is-out')).lastIndexOf(true);
  return bubbles.slice(lastOut + 1).filter((b) => !b.classList.contains('is-out'))
    .map((b) => { const m = b.querySelector('.translatable-message'); return m ? m.innerText : ''; });
}"""


def playwright_browser(profile_dir: Path) -> BrowserFn:
    """`BrowserFn` real: Telegram Web num perfil persistente dedicado (login feito pelo operador)."""

    def browser(bot: str, text: str) -> str:
        username = _handle(bot)
        if not _USERNAME.fullmatch(username):
            raise ValueError("nome do bot inválido")
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415 - import tardio
        except ImportError:
            raise BrowserUnavailable from None
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(profile_dir), headless=False
            )
            try:
                page = context.new_page()
                page.goto(f"https://web.telegram.org/k/#@{username}")
                box = page.locator("div.input-message-input[contenteditable='true']").first
                box.wait_for(timeout=_WAIT_MS)
                bubbles, sent = page.locator(".bubble"), page.locator(".bubble.is-out")
                settled = -1
                for _ in range(_WAIT_MS // _REPLY_POLL_MS):  # histórico assentado: contagem estável
                    page.wait_for_timeout(_REPLY_POLL_MS)
                    count = bubbles.count()
                    if count == settled:
                        break
                    settled = count
                before = sent.count()
                box.click()
                box.press_sequentially(text)
                box.press("Enter")
                for _ in range(_WAIT_MS // _REPLY_POLL_MS):
                    page.wait_for_timeout(_REPLY_POLL_MS)
                    if sent.count() <= before:
                        continue  # a mensagem enviada ainda não apareceu
                    replies = [t for t in page.evaluate(_REPLIES_JS) if t.strip()]
                    if replies:
                        return replies[-1]
                return ""
            finally:
                context.close()

    return browser


def serve(
    step: Callable[[], None], sleep: Callable[[float], None], rounds: int | None = None
) -> None:
    """Repete `step` a cada 60 s; erro (rede, GitHub, disco) é logado e a volta seguinte segue.

    Em 403/429 (`RateLimited`) a espera dobra até 15 min e volta a 60 s após uma volta sem erro.
    """
    done, wait = 0, _INTERVAL_SECONDS
    while rounds is None or done < rounds:
        try:
            step()
            wait = _INTERVAL_SECONDS
        except Exception as error:  # noqa: BLE001 - o Runner não morre por erro de rede
            _LOGGER.warning("volta do runner falhou: %s: %s", type(error).__name__, error)
            if isinstance(error, RateLimited):
                wait = min(wait * 2, _MAX_BACKOFF_SECONDS)
        done += 1
        sleep(wait)


def _env_values(path: Path) -> dict[str, str]:
    """`CHAVE=valor` de um arquivo `.env` (sem comentários), sobreposto pelo ambiente do processo."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    return {**values, **os.environ}


def main() -> int:
    """Ponto de entrada (`python -m central_ia.runner_e2e`): consulta o GitHub a cada 60 s."""
    root = Path(__file__).resolve().parent.parent
    (root / "var").mkdir(exist_ok=True)
    # pythonw não tem stderr: o log vai para arquivo.
    logging.basicConfig(
        level=logging.INFO,
        handlers=[logging.FileHandler(root / "var" / "runner_e2e.log", encoding="utf-8")],
    )
    settings = settings_from_environment(_env_values(root / ".env" / "runner-e2e.env"))
    if settings is None:
        return 1
    browser = playwright_browser(root / "var" / "e2e-profile")
    handled = root / "var" / "runner_e2e_handled.json"
    serve(lambda: poll_once(settings, _urllib_http, browser, handled), time.sleep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
