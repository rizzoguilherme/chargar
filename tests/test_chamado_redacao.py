"""Testes do redator de chamados: nada sensível pode sair para o GitHub."""

from __future__ import annotations

import pytest

from central_ia.chamado_redacao import RedactionError, redact

# Segredos falsos montados por concatenação para não virarem achado do gitleaks.
_GHP = "ghp" + "_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
_SK = "sk" + "-" + "proj" + "-" + "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2Ji1Hg0Fe"
_LONGO = "9f8e7d6c5b4a39281706f5e4d3c2b1a0"


def test_cpf_com_e_sem_pontuacao() -> None:
    assert redact("falha com 123.456.789-09 no boleto") == "falha com [CPF] no boleto"
    assert redact("falha com 12345678909 no boleto") == "falha com [CPF] no boleto"


def test_cnpj() -> None:
    assert redact("empresa 12.345.678/0001-95 caiu") == "empresa [CNPJ] caiu"
    assert redact("empresa 12345678000195 caiu") == "empresa [CNPJ] caiu"


def test_email() -> None:
    assert (
        redact("erro ao enviar para fulano.x+1@exemplo.com.br hoje")
        == "erro ao enviar para [EMAIL] hoje"
    )


def test_ipv4() -> None:
    assert redact("timeout em 192.168.0.10 e 10.0.0.1") == "timeout em [IP] e [IP]"


def test_token_longo_e_chave_com_prefixo() -> None:
    out = redact(f"usei {_GHP} e {_SK} e {_LONGO} no comando /claude")
    assert out == "usei [SEGREDO] e [SEGREDO] e [SEGREDO] no comando /claude"


def test_senha_em_frase() -> None:
    # Mascara até o fim da oração (over-masking deliberado): o resto da frase também some.
    assert redact("a senha é hunter2 e o módulo travou") == "a senha [SEGREDO]"
    assert redact("password: abc123xyz falhou") == "password: [SEGREDO]"


def test_texto_limpo_passa_igual() -> None:
    texto = "O comando /claude no módulo central_ia.agent_chat devolve markdown cru."
    assert redact(texto) == texto


def test_nome_de_funcao_longo_nao_vira_segredo() -> None:
    texto = "falha em central_ia_agent_chat_handle_decision_callback"
    assert redact(texto) == texto


@pytest.mark.parametrize("texto", ["", "   ", "123.456.789-09", "a@b.co 10.0.0.1"])
def test_texto_so_sensivel_levanta_RedactionError(texto: str) -> None:
    with pytest.raises(RedactionError):
        redact(texto)


@pytest.mark.parametrize(
    ("texto", "vazou"),
    [
        ("a senha hunter2 falhou", "hunter2"),
        ("password hunter2 falhou", "hunter2"),
        ("senha do wifi é hunter2 ok", "hunter2"),
        ("senha do ESP32 é 12345678 hoje", "12345678"),
        ("a senha dele e hunter2 ok", "hunter2"),
        ("pwd: abc123 ok", "abc123"),
        ("secret=abc123 ok", "abc123"),
        ('senha é "my secret pass" ok', "pass"),
    ],
)
def test_senha_com_palavras_no_meio_e_sem_separador(texto: str, vazou: str) -> None:
    out = redact(texto)
    assert vazou not in out
    assert "[SEGREDO]" in out


def test_ip_antes_de_pontuacao_e_ipv6() -> None:
    assert redact("falhou em 10.0.0.1.") == "falhou em [IP]."
    assert redact("falhou em (10.0.0.1), ok") == "falhou em ([IP]), ok"
    assert redact("rota fe80::1 e 2001:db8::1 caiu") == "rota [IP] e [IP] caiu"
    assert redact("hora 12:30:45 caiu") == "hora 12:30:45 caiu"


@pytest.mark.parametrize(
    "doc",
    [
        "123 456 789 09",
        "123.456.789 09",
        "123456789-09",
        "123.456.78909",
        "123.456.789" + "\u2011" + "09",
    ],
)
def test_cpf_com_separadores_estranhos(doc: str) -> None:
    assert redact(f"cliente {doc} falhou") == "cliente [CPF] falhou"


@pytest.mark.parametrize("doc", ["12 345 678 0001 95", "12.345.678/000195", "12345678/0001-95"])
def test_cnpj_com_separadores_estranhos(doc: str) -> None:
    assert redact(f"empresa {doc} caiu") == "empresa [CNPJ] caiu"


def test_rede_final_levanta_RedactionError() -> None:
    # Nenhuma regra de troca pega estes casos; só a rede final.
    with pytest.raises(RedactionError, match="sobrou"):
        redact("pedido 123456789 falhou no módulo")
    with pytest.raises(RedactionError, match="sobrou"):
        redact("cabeçalho eyJabc falhou")


def test_token_telegram() -> None:
    bot = "123456789" + ":" + "AAH3k2j4L5m6N7o8P9q0R1s2T3u4V5w6X7y"
    out = redact(f"bot {bot} caiu")
    assert out == "bot [SEGREDO] caiu"
    solto = "123456789" + ":" + "abcdefghijklmnopqrstuvwxyzabcdefghi"  # 35 letras, sem dígito
    assert redact(f"bot {solto} caiu") == "bot [SEGREDO] caiu"


def test_jwt_e_bearer() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "abcDEF_sig-123"
    assert (
        redact(f"header Authorization: Bearer {jwt} falhou")
        == "header Authorization: [SEGREDO] falhou"
    )
    assert redact(f"cookie {jwt} falhou") == "cookie [SEGREDO] falhou"


def test_credencial_em_url() -> None:
    assert (
        redact("conn " + "postgres://u" + ":pw@db/x" + " caiu")
        == "conn postgres://[SEGREDO]@db/x caiu"
    )
    assert redact("abri https://user" + ":pass@host/x ok") == "abri https://[SEGREDO]@host/x ok"


def test_chave_privada_e_email_sem_ponto() -> None:
    pem = "-----BEGIN " + "PRIVATE KEY-----"
    assert redact(f"falha {pem}") == "falha [SEGREDO]"
    bloco = f"{pem}\nMIIEvQIBADANBgkq\n-----END " + "PRIVATE KEY-----"
    assert redact(f"falha {bloco} fim") == "falha [SEGREDO] fim"
    assert redact("enviar para joao@localhost hoje") == "enviar para [EMAIL] hoje"


@pytest.mark.parametrize(
    "texto",
    [
        "senha do ESP32 é: hunter2 ok",
        "senha é = hunter2 ok",
        "senha do ESP32 dele é hunter2 ok",
        "sua senha foi alterada para hunter2 ok",
    ],
)
def test_senha_com_dois_pontos_e_conectivos_encadeados(texto: str) -> None:
    out = redact(texto)
    assert "hunter2" not in out
    assert "[SEGREDO]" in out


def test_senha_sem_valor_fica_igual() -> None:
    texto = "o /ligar ligou o PC mas nao digitou a senha"
    assert redact(texto) == texto


@pytest.mark.parametrize("doc", ["123-456-789-09", "123/456/789/09", "123.456.789.09"])
def test_cpf_com_qualquer_separador(doc: str) -> None:
    assert redact(f"cliente {doc} falhou") == "cliente [CPF] falhou"


def test_cnpj_com_hifens_em_todo_lugar() -> None:
    assert redact("empresa 12-345-678-0001-95 caiu") == "empresa [CNPJ] caiu"


def test_rede_final_recusa_11_ou_14_digitos_separados() -> None:
    with pytest.raises(RedactionError, match="sobrou"):
        redact("ref 12 34 56 78 90 1 falhou")  # 11 dígitos em grupos que nenhuma regra pega
    with pytest.raises(RedactionError, match="sobrou"):
        redact("ref 1 2 3 4 5 6 7 8 9 0 1 2 3 4 falhou")  # 14 dígitos


def test_url_com_senha_contendo_arroba_e_dois_pontos() -> None:
    url = "https://user" + ":p@ss" + ":w0rd@host/x"
    assert redact(f"abri {url} ok") == "abri https://[SEGREDO]@host/x ok"
    assert redact("abri https://user@host/x ok") == "abri https://[SEGREDO]@host/x ok"


def test_authorization_basic_digest() -> None:
    assert redact("Authorization: Basic dXNlcjpwYXNz falhou") == "Authorization: [SEGREDO] falhou"
    assert redact("Authorization: Digest abc123def falhou") == "Authorization: [SEGREDO] falhou"


def test_senha_is_dois_pontos_e_aspas_sem_fechar() -> None:
    assert "hunter2" not in redact("password is: hunter2 ok")
    out = redact('senha é "my secret pass\nlinha seguinte')
    assert "pass" not in out
    assert out.endswith("\nlinha seguinte")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("senha antiga era hunter2", "senha [SEGREDO]"),
        ("senha correta é hunter2", "senha [SEGREDO]"),
        ("senha temporária é hunter2", "senha [SEGREDO]"),
        ("senha pro ESP32 é hunter2", "senha [SEGREDO]"),
        ("password was hunter2", "password [SEGREDO]"),
        ("senha é é é é é é é hunter2", "senha [SEGREDO]"),
        ("senha - hunter2", "senha - [SEGREDO]"),
    ],
)
def test_senha_mascara_ate_o_fim_da_oracao(texto: str, esperado: str) -> None:
    assert redact(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "[senha: hunter2]",
        "config[secret]=hunter2",
        "[senha] hunter2",
        "[SEGREDO] hunter2",
        "[segredo] hunter2",
    ],
)
def test_palavra_chave_entre_colchetes_nao_esconde_segredo(texto: str) -> None:
    out = redact(texto)
    assert "hunter2" not in out
    assert "[SEGREDO]" in out


@pytest.mark.parametrize(
    "texto",
    [
        "token é hunter2",
        "o token é hunter2",
        "token was hunter2",
        "token antigo era hunter2",
        "Authorization: Token hunter2 ok",
    ],
)
def test_token_com_conectivo_e_mascarado(texto: str) -> None:
    out = redact(texto)
    assert "hunter2" not in out
    assert "[SEGREDO]" in out


@pytest.mark.parametrize(
    "texto",
    ["senha, hunter2", "senha; hunter2", "senha: - hunter2", "senha ,; hunter2", "senha—hunter2"],
)
def test_pontuacao_logo_apos_a_palavra_chave_nao_encerra_a_oracao(texto: str) -> None:
    out = redact(texto)
    assert "hunter2" not in out
    assert "[SEGREDO]" in out


@pytest.mark.parametrize(
    "texto",
    [
        "GITHUB_" + "TOKEN=abc123",
        "OPENAI_API_" + "KEY=hunter2",
        "access_" + "token: hunter2",
        "senhas: hunter2",
        "passwords: hunter2",
        "tokens: hunter2",
    ],
)
def test_palavra_chave_com_sublinhado_ou_plural(texto: str) -> None:
    out = redact(texto)
    assert "hunter2" not in out
    assert "abc123" not in out
    assert "[SEGREDO]" in out


@pytest.mark.parametrize(
    "texto", ["senha ", "senha:", "a senha \nfoo", "senha:\nfoo", "senha, \nfoo"]
)
def test_palavra_chave_sem_valor_na_linha_fica_igual(texto: str) -> None:
    # Valor na linha seguinte fica fora da oração (regra da oração); aqui só não pode haver marcador.
    assert redact(texto) == texto


def test_senha_para_na_oracao_e_nao_toca_o_resto() -> None:
    assert redact("a senha é hunter2. O módulo travou") == "a senha [SEGREDO]. O módulo travou"
    assert redact("senha hunter2, depois reiniciei; ok") == "senha [SEGREDO], depois reiniciei; ok"
    assert redact("senha é hunter2\nlinha seguinte") == "senha [SEGREDO]\nlinha seguinte"
    assert redact('senha "a, b. c" fim, ok') == "senha [SEGREDO], ok"


def test_senha_sem_valor_na_oracao_fica_igual() -> None:
    assert redact("nao digitou a senha. Depois falhou") == "nao digitou a senha. Depois falhou"
    # Vírgula logo após a palavra-chave não encerra a oração (pode vir o valor): o resto some.
    assert redact("sem senha, falhou") == "sem senha, [SEGREDO]"


def test_senha_repetida_em_50kb_e_linear() -> None:
    import time

    for texto in (
        "senha " * 8500,
        "senha, " * 7000,
        "senha. x" * 6000,
        'senha "' * 7000,
        "senha\n" * 9000,
        "[senha " * 7000,
        "token " * 8500,
        "_token" * 8500,
        "senha . " * 6000,
        "senha" + " " * 50000 + ".",
        "senha" + ", " * 25000,
    ):
        t0 = time.perf_counter()
        try:
            redact(texto)
        except RedactionError:
            pass
        assert time.perf_counter() - t0 < 1.0
