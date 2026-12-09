"""Testes do Runner de E2E: pedidos `/e2e` confiáveis, Bot de teste e resultado sem dado sensível."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

from central_ia.chamados import ChamadoError, _urllib_http
from central_ia.runner_e2e import (
    BrowserUnavailable,
    E2EResult,
    RateLimited,
    Settings,
    pending_requests,
    poll_once,
    post_result,
    run_scenario,
    serve,
    settings_from_environment,
)

OWNER = "dono"


def _c(cid: int, body: str = "/e2e", user: str = OWNER, ref: str = "chamado/7") -> dict:
    return {"id": cid, "body": body, "user": {"login": user}, "pr": 7, "head_ref": ref}


def test_pede_e2e_do_dono_em_pr_de_chamado() -> None:
    assert pending_requests([_c(1), _c(2, "/e2e fumaca")], set(), OWNER) == [1, 2]


def test_ignora_comentario_ja_tratado() -> None:
    assert pending_requests([_c(1), _c(2)], {1}, OWNER) == [2]


def test_ignora_pr_fora_de_chamado() -> None:
    assert pending_requests([_c(1, ref="feature/x"), _c(2, ref="xchamado/7")], set(), OWNER) == []


def test_ignora_autor_que_nao_e_o_dono() -> None:
    assert pending_requests([_c(1, user="outro"), _c(2, user="DONO")], set(), OWNER) == [2]


def test_so_aceita_corpo_exato() -> None:
    corpos = ["/e2e; rm -rf", "/e2e ", "/e2e a b", "/e2e FUMACA", "oi /e2e", "/e2e " + "a" * 33]
    assert pending_requests([_c(i, b) for i, b in enumerate(corpos)], set(), OWNER) == []


def test_sem_duplicata() -> None:
    assert pending_requests([_c(1), _c(1)], set(), OWNER) == [1]


BOT = "@BotDeTeste_bot"
PROD = "@SeuBot"


def _browser(reply: str = "Oi!", calls: list | None = None):  # noqa: ANN202
    def browser(bot: str, text: str) -> str:
        if calls is not None:
            calls.append((bot, text))
        return reply

    return browser


def test_fumaca_manda_start_ao_bot_de_teste_e_passa() -> None:
    calls: list = []
    result = run_scenario("fumaca", _browser("Olá", calls), BOT, PROD)
    assert result.passou is True
    assert calls == [(BOT, "/start")]


def test_fumaca_resposta_vazia_falha() -> None:
    assert run_scenario("fumaca", _browser("  "), BOT, PROD).passou is False


def test_cenario_fora_do_registro_nao_roda() -> None:
    calls: list = []
    result = run_scenario("rm-rf", _browser(calls=calls), BOT, PROD)
    assert (result.passou, calls) == (False, [])


def test_recusa_bot_de_producao_ou_vazio_sem_chamar_navegador() -> None:
    for bot, prod in [("seubot", PROD), ("@SEUBOT", "@seubot"), ("", PROD), (BOT, "")]:
        calls: list = []
        result = run_scenario("fumaca", _browser(calls=calls), bot, prod)
        assert (result.passou, calls) == (False, []), (bot, prod)


def test_falha_do_navegador_vira_falhou_nao_excecao() -> None:
    def quebrado(bot: str, text: str) -> str:
        raise TimeoutError("token=segredo123")

    result = run_scenario("fumaca", quebrado, BOT, PROD)
    assert isinstance(result, E2EResult)
    assert result.passou is False
    assert "TimeoutError" in result.resumo
    assert "segredo123" not in result.resumo


def test_comentario_tem_marcador_e_estado() -> None:
    posted: list = []
    post_result(7, E2EResult(True, "fumaça ok"), lambda pr, body: posted.append((pr, body)))
    pr, body = posted[0]
    assert pr == 7
    assert body.startswith("<!-- e2e -->")
    assert "passou" in body
    assert "fumaça ok" in body


def test_resultado_sem_dado_pessoal() -> None:
    posted: list = []
    result = E2EResult(False, "erro com 111.444.777-35 e a@b.com")
    post_result(7, result, lambda pr, body: posted.append(body))
    assert "111.444.777-35" not in posted[0]
    assert "a@b.com" not in posted[0]


def test_resumo_so_sensivel_vira_generico() -> None:
    posted: list = []
    post_result(7, E2EResult(False, "111.444.777-35"), lambda pr, body: posted.append(body))
    assert "resumo omitido (dado sensível)" in posted[0]
    assert "111.444.777-35" not in posted[0]


REPO = "dono/central-ia"
READ = "falso-leitura-0001"
WRITE = "falso-escrita-0002"
SETTINGS = Settings(REPO, READ, WRITE, OWNER, BOT, PROD)


class FakeGitHub:
    """GitHub falso: PRs abertos e comentários por PR; guarda o que foi postado."""

    def __init__(self, prs: list, comments: dict) -> None:
        self.prs, self.comments, self.calls = prs, comments, []
        self.post_status = 201

    def __call__(self, method: str, url: str, token: str, body: dict | None):  # noqa: ANN204
        self.calls.append((method, url, token, body))
        base = f"https://api.github.com/repos/{REPO}"
        if method == "GET" and url.startswith(f"{base}/pulls?"):
            return 200, {"items": self.prs}
        if method == "GET" and "/issues/" in url and "/comments?" in url:
            number = int(url.split("/issues/")[1].split("/")[0])
            return 200, {"items": self.comments.get(number, [])}
        if method == "POST" and url.endswith("/comments"):
            return self.post_status, {}
        return 404, {"message": "nao"}

    def posts(self) -> list:
        return [c for c in self.calls if c[0] == "POST"]


def _pr(number: int = 7, ref: str = "chamado/7", repo: str = REPO) -> dict:
    return {"number": number, "head": {"ref": ref, "repo": {"full_name": repo}}}


def _gh_comment(cid: int, body: str = "/e2e", login: str = OWNER) -> dict:
    return {"id": cid, "body": body, "user": {"login": login}}


def test_poll_roda_e_comenta_com_token_de_escrita(tmp_path: Path) -> None:
    http = FakeGitHub([_pr()], {7: [_gh_comment(11)]})
    handled = tmp_path / "handled.json"
    poll_once(SETTINGS, http, _browser("Olá"), handled)
    ((method, url, token, body),) = http.posts()
    assert url == f"https://api.github.com/repos/{REPO}/issues/7/comments"
    assert token == WRITE
    assert body is not None and body["body"].startswith("<!-- e2e -->")
    assert all(c[2] == READ for c in http.calls if c[0] == "GET")
    assert json.loads(handled.read_text(encoding="utf-8")) == [11]


def test_poll_nao_repete_comentario_ja_tratado(tmp_path: Path) -> None:
    http = FakeGitHub([_pr()], {7: [_gh_comment(11)]})
    handled = tmp_path / "handled.json"
    poll_once(SETTINGS, http, _browser(), handled)
    poll_once(SETTINGS, http, _browser(), handled)
    assert len(http.posts()) == 1


def test_poll_grava_handled_antes_de_comentar(tmp_path: Path) -> None:
    http = FakeGitHub([_pr()], {7: [_gh_comment(11)]})
    handled = tmp_path / "handled.json"
    seen: list = []

    def browser(bot: str, text: str) -> str:
        seen.append(json.loads(handled.read_text(encoding="utf-8")))
        return "ok"

    poll_once(SETTINGS, http, browser, handled)
    assert seen == [[11]]


def test_poll_ignora_pr_de_outra_branch_fork_e_autor(tmp_path: Path) -> None:
    prs = [_pr(1, "feature/x"), _pr(2, "chamado/2", "fork/central-ia"), _pr(3, "chamado/3")]
    comments = {n: [_gh_comment(n * 10)] for n in (1, 2)}
    comments[3] = [_gh_comment(30, login="outro")]
    http = FakeGitHub(prs, comments)
    poll_once(SETTINGS, http, _browser(), tmp_path / "h.json")
    assert http.posts() == []


def test_poll_cenario_do_comentario_vem_do_registro(tmp_path: Path) -> None:
    http = FakeGitHub([_pr()], {7: [_gh_comment(11, "/e2e inexistente")]})
    calls: list = []
    poll_once(SETTINGS, http, _browser(calls=calls), tmp_path / "h.json")
    assert calls == []
    assert "falhou" in http.posts()[0][3]["body"]


def test_poll_erro_de_rede_do_http_real_nao_traz_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cai(*args: object, **kwargs: object) -> None:
        raise urllib.error.URLError(f"falha {READ}")

    monkeypatch.setattr("central_ia.chamados._OPENER.open", cai)
    with pytest.raises(ChamadoError) as error:
        poll_once(SETTINGS, _urllib_http, _browser(), tmp_path / "h.json")
    assert READ not in str(error.value)
    assert READ not in repr(error.value)


def test_poll_403_levanta_rate_limited(tmp_path: Path) -> None:
    def limitado(method: str, url: str, token: str, body: dict | None):  # noqa: ANN202
        return 403, {}

    with pytest.raises(RateLimited):
        poll_once(SETTINGS, limitado, _browser(), tmp_path / "h.json")


def test_ignora_head_ref_fora_do_padrao() -> None:
    refs = ["chamado/", "chamado/abc", "chamado/7/x", "chamado/7 ", "chamado/-1"]
    assert pending_requests([_c(i, ref=r) for i, r in enumerate(refs)], set(), OWNER) == []


def test_recusa_bot_que_nao_termina_em_bot_ou_malformado() -> None:
    for bot in ["BotDeTeste", "@@x_bot", "a b_bot", "x bot", "  ", "ab", "@x_bot/../y"]:
        calls: list = []
        result = run_scenario("fumaca", _browser(calls=calls), bot, PROD)
        assert (result.passou, calls) == (False, []), bot


def test_bot_com_maiusculas_e_arroba_unico_passa() -> None:
    calls: list = []
    assert run_scenario("fumaca", _browser(calls=calls), "@MeuTESTE_BOT", PROD).passou is True


def test_post_que_falha_loga_pr_e_pedido_sem_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    http = FakeGitHub([_pr()], {7: [_gh_comment(11)]})
    http.post_status = 500
    handled = tmp_path / "h.json"
    with caplog.at_level("WARNING"):
        poll_once(SETTINGS, http, _browser(), handled)
    assert "pr=7" in caplog.text and "pedido=11" in caplog.text
    assert WRITE not in caplog.text and READ not in caplog.text
    assert json.loads(handled.read_text(encoding="utf-8")) == [11]


def _pedido_e_marcador() -> dict:
    return {
        7: [
            _gh_comment(11),
            _gh_comment(12, "<!-- e2e -->\nE2E passou\n\nok", login="bot"),
            _gh_comment(13),
        ]
    }


def test_handled_ausente_reconstroi_pelos_marcadores(tmp_path: Path) -> None:
    http = FakeGitHub([_pr()], _pedido_e_marcador())
    calls: list = []
    poll_once(SETTINGS, http, _browser(calls=calls), tmp_path / "h.json")
    assert len(calls) == 1 and len(http.posts()) == 1  # só o 13; o 11 já tem resposta


def test_handled_corrompido_reconstroi_em_vez_de_reprocessar_tudo(tmp_path: Path) -> None:
    handled = tmp_path / "h.json"
    handled.write_text("{nao json", encoding="utf-8")
    http = FakeGitHub([_pr()], _pedido_e_marcador())
    poll_once(SETTINGS, http, _browser(), handled)
    assert len(http.posts()) == 1
    assert json.loads(handled.read_text(encoding="utf-8")) == [11, 13]


def test_handled_ilegivel_para_o_ciclo_sem_rodar_nada(tmp_path: Path) -> None:
    handled = tmp_path / "h.json"
    handled.mkdir()  # existe, mas não dá para ler como arquivo
    http = FakeGitHub([_pr()], {7: [_gh_comment(11)]})
    calls: list = []
    with pytest.raises(RuntimeError):
        poll_once(SETTINGS, http, _browser(calls=calls), handled)
    assert calls == [] and http.posts() == []


def test_full_name_sem_diferenciar_maiusculas(tmp_path: Path) -> None:
    http = FakeGitHub([_pr(repo="DONO/Central-IA")], {7: [_gh_comment(11)]})
    poll_once(SETTINGS, http, _browser(), tmp_path / "h.json")
    assert len(http.posts()) == 1


def test_repr_de_settings_nao_vaza_token() -> None:
    assert READ not in repr(SETTINGS)
    assert WRITE not in repr(SETTINGS)


def test_playwright_ausente_vira_resultado() -> None:
    def sem_playwright(bot: str, text: str) -> str:
        raise BrowserUnavailable

    result = run_scenario("fumaca", sem_playwright, BOT, PROD)
    assert (result.passou, result.resumo) == (False, "playwright ausente")


def test_settings_do_ambiente_le_tokens_de_arquivo(tmp_path: Path) -> None:
    (tmp_path / "r").write_text(READ + " ", encoding="utf-8")
    (tmp_path / "w").write_text(WRITE, encoding="utf-8")
    values = {
        "GITHUB_CHAMADOS_REPO": REPO,
        "GITHUB_CHAMADOS_READ_TOKEN_FILE": str(tmp_path / "r"),
        "GITHUB_CHAMADOS_WRITE_TOKEN_FILE": str(tmp_path / "w"),
        "E2E_OWNER_LOGIN": OWNER,
        "E2E_BOT_USERNAME": BOT,
        "E2E_PROD_BOT_USERNAME": PROD,
    }
    assert settings_from_environment(values) == SETTINGS


def test_settings_do_ambiente_sem_variavel_ou_token_igual_e_none(tmp_path: Path) -> None:
    (tmp_path / "t").write_text(READ, encoding="utf-8")
    base = {
        "GITHUB_CHAMADOS_REPO": REPO,
        "GITHUB_CHAMADOS_READ_TOKEN_FILE": str(tmp_path / "t"),
        "GITHUB_CHAMADOS_WRITE_TOKEN_FILE": str(tmp_path / "t"),
        "E2E_OWNER_LOGIN": OWNER,
        "E2E_BOT_USERNAME": BOT,
        "E2E_PROD_BOT_USERNAME": PROD,
    }
    assert settings_from_environment(base) is None
    assert settings_from_environment({}) is None


def test_settings_do_ambiente_repo_mal_formado_levanta(tmp_path: Path) -> None:
    (tmp_path / "r").write_text(READ, encoding="utf-8")
    (tmp_path / "w").write_text(WRITE, encoding="utf-8")
    for repo in ["dono", "dono/central ia", "dono/a/b", "../x/y"]:
        values = {
            "GITHUB_CHAMADOS_REPO": repo,
            "GITHUB_CHAMADOS_READ_TOKEN_FILE": str(tmp_path / "r"),
            "GITHUB_CHAMADOS_WRITE_TOKEN_FILE": str(tmp_path / "w"),
            "E2E_OWNER_LOGIN": OWNER,
            "E2E_BOT_USERNAME": BOT,
            "E2E_PROD_BOT_USERNAME": PROD,
        }
        with pytest.raises(ValueError):
            settings_from_environment(values)


def test_serve_nao_morre_por_erro_e_espera_60s(caplog: pytest.LogCaptureFixture) -> None:
    steps: list = []
    sleeps: list = []

    def step() -> None:
        steps.append(1)
        if len(steps) == 1:
            raise OSError("rede caiu")

    with caplog.at_level("WARNING"):
        serve(step, sleeps.append, rounds=2)
    assert (len(steps), sleeps) == (2, [60, 60])
    assert "OSError" in caplog.text and "rede caiu" in caplog.text


def test_serve_recua_em_rate_limit_e_volta_a_60s_apos_sucesso() -> None:
    sleeps: list = []
    falhas = [RateLimited("GitHub respondeu 429 ao listar")] * 2

    def step() -> None:
        if falhas:
            raise falhas.pop()

    serve(step, sleeps.append, rounds=3)
    assert sleeps == [120, 240, 60]


def test_serve_recuo_tem_teto_de_15_minutos() -> None:
    sleeps: list = []

    def step() -> None:
        raise RateLimited("GitHub respondeu 403 ao listar")

    serve(step, sleeps.append, rounds=6)
    assert sleeps == [120, 240, 480, 900, 900, 900]
