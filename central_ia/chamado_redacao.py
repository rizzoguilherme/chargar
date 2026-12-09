"""Redator de Chamados: tira dado pessoal e segredo do texto antes de ele ir ao GitHub.

Cobre CPF, CNPJ, e-mail, IPv4/IPv6, chaves com prefixo conhecido, token do Telegram, JWT, Bearer,
Basic/Digest, credencial em URL, chave privada, strings longas aleatórias e frases do tipo
"a senha é X". Nomes próprios ficam de fora de propósito (lista não confiável): o Chamado é escrito
pelo Chargar só com comando, módulo e sintoma. Depois de redigir, uma rede de checagens
independentes e mais largas confere o resultado; se sobrar padrão sensível ou o texto não tiver
conteúdo próprio, levanta `RedactionError` e o chamado não sai (prefere recusar a vazar).
"""

from __future__ import annotations

import logging
import re

_LOGGER = logging.getLogger(__name__)

_DASH = r"\-\u2010-\u2015\u2212"  # hífen ASCII, U+2010..U+2015 e sinal de menos
_SEP = rf"[\s./{_DASH}]*"  # qualquer corrida de separadores entre grupos de dígitos
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
)
_URL_CREDENTIALS = re.compile(r"(?<=://)[^\s@/:]+(?::[^\s/]*)?@")
# `Token X` fica com a regra de palavra-chave (que pega também "token é X").
_AUTH_HEADER = re.compile(r"\b(?:Bearer|Basic|Digest)\s+\S+", re.IGNORECASE)
_JWT = re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*")
_PREFIXED_KEY = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}|AIza[\w-]{30,})"
    r"|\b\d{8,10}:[A-Za-z0-9_-]{30,}(?![\w-])"  # token de bot do Telegram
)
# Palavra-chave de credencial: mascara TUDO até o fim da oração (`.`/`;`/`,` seguido de espaço ou
# fim, quebra de linha ou fim do texto). Exagero deliberado: lista de palavras de ligação sempre
# deixa vazar o segredo atrás de uma palavra nova; perder o resto da oração é o lado seguro.
# Aspas viram um bloco só (pontuação dentro delas não encerra); aspas sem fechar vão até o fim da linha.
_CLAUSE = (
    r"""(?:"[^"\n]*(?:"|(?=\n)|\Z)|'[^'\n]*(?:'|(?=\n)|\Z)|“[^”\n]*(?:”|(?=\n)|\Z)"""
    r"""|[^\n.;,"'“]|[.;,](?!\s|\Z))+"""
)
# Palavra colada a `_`/`-` ou no plural também vale (GITHUB_TOKEN, access_token, senhas). Logo após a
# palavra, espaço da mesma linha e `,;:=-` são pulados; o valor começa no primeiro caractere fora
# deles. Sem valor na linha, nada muda.
_KEY_SEP = rf",;:={_DASH}"
_PASSWORD = re.compile(
    r"((?<![^\W_])(?:senha|password|passwd|pwd|secret|segredo|token|api[ _-]?key)s?(?![^\W_])"
    rf"(?:[^\S\n]|[{_KEY_SEP}])*)(?=[^\s{_KEY_SEP}])({_CLAUSE})",
    re.IGNORECASE,
)
# Marcador interno das trocas que rodam antes de `_PASSWORD`: sem letra, não colide com palavra-chave
# (o `[SEGREDO]` escrito no texto continua sendo palavra-chave e é mascarado).
_MARK = "\x00"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*")
_CNPJ = re.compile(rf"(?<!\d)\d{{2}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{4}}{_SEP}\d{{2}}(?!\d)")
_CPF = re.compile(rf"(?<!\d)\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}(?!\d)")
_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_IPV4 = re.compile(rf"(?<!\d)(?<!\d\.)(?:{_OCTET}\.){{3}}{_OCTET}(?!\.?\d)")
_IPV6 = re.compile(
    r"(?<![\w:])(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
    r"|(?=:*[0-9A-Fa-f])(?:[0-9A-Fa-f]{1,4}:){0,7}:(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6})?)(?![\w:])"
)
_LONG_TOKEN = re.compile(r"(?<![\w-])[A-Za-z0-9_-]{32,}(?![\w-])")
_PLACEHOLDER = re.compile(r"\[(?:CPF|CNPJ|EMAIL|IP|SEGREDO)\]")
# Rede final: checagens independentes e mais largas que as regras acima.
_DIGIT_RUN = re.compile(rf"\d(?:[\d\s./{_DASH}]*\d)?")
_LEFTOVER = (
    re.compile(r"\d{9,}"),
    re.compile(r"\d{8,10}:[\w-]{30,}"),
    re.compile(r"eyJ"),
    re.compile(r"://(?!\[SEGREDO\]@)\S*@"),
    re.compile(r"\b(?:Bearer|Basic|Digest|Token)\s+(?!\[SEGREDO\])\S", re.IGNORECASE),
    re.compile(r"BEGIN .*PRIVATE KEY"),
)


class RedactionError(ValueError):
    """O texto ainda tem padrão sensível depois de redigir, ou não sobrou conteúdo próprio."""


def _mask_long_token(match: re.Match[str]) -> str:
    """Mascara só strings longas com letra e dígito (token); nome de função comprido passa."""
    word = match.group(0)
    if any(c.isdigit() for c in word) and any(c.isalpha() for c in word):
        return "[SEGREDO]"
    return word


def _has_leftover(text: str) -> bool:
    """Rede final: padrão sensível que as regras de troca não pegaram."""
    if any(p.search(text) for p in _LEFTOVER):
        return True
    # Dígitos separados por qualquer coisa: 11 (CPF) ou 14 (CNPJ) no total é recusa.
    return any(len(re.sub(r"\D", "", m.group(0))) in (11, 14) for m in _DIGIT_RUN.finditer(text))


def redact(text: str) -> str:
    """Devolve `text` com dado pessoal e segredo trocados por marcadores.

    Raises:
        RedactionError: sobrou padrão sensível ou o texto ficou sem conteúdo próprio.
    """
    out = _PRIVATE_KEY.sub(_MARK, text)
    out = _URL_CREDENTIALS.sub(_MARK + "@", out)
    out = _AUTH_HEADER.sub(_MARK, out)
    out = _JWT.sub(_MARK, out)
    out = _PREFIXED_KEY.sub(_MARK, out)
    out = _PASSWORD.sub(rf"\1{_MARK}", out)
    out = out.replace(_MARK, "[SEGREDO]")  # NUL vindo do próprio texto também vira marcador
    out = _EMAIL.sub("[EMAIL]", out)
    out = _IPV6.sub("[IP]", out)
    out = _IPV4.sub("[IP]", out)
    out = _CNPJ.sub("[CNPJ]", out)
    out = _CPF.sub("[CPF]", out)
    out = _LONG_TOKEN.sub(_mask_long_token, out)
    if _has_leftover(out):
        _LOGGER.error("redator: padrão sensível sobrou após a redação")
        raise RedactionError("padrão sensível sobrou após a redação")
    if not re.sub(r"\W+", "", _PLACEHOLDER.sub("", out)):
        raise RedactionError("texto vazio depois de redigir")
    return out
