"""Extrai blocos explícitos de aluguel do formato de mensagem combinado com o operador."""

import re
from datetime import datetime

_HEADER = re.compile(r"^\[[0-9]{1,2}:[0-9]{2}, ([0-9]{2}/[0-9]{2}/[0-9]{4})\] [^:\r\n]+:\s*(.*)$")
_COMPANY = re.compile(r"^Empresa(?:[.:]\s*|\s+)(.+)$", re.IGNORECASE)
_UTILITY = re.compile(r"^(?:água|agua|luz)\s*:", re.IGNORECASE)


def parse_gru_message(text: str) -> list[dict[str, str]]:
    """Extrai dados em memória; blocos incompletos ou ambíguos interrompem o lote inteiro.

    Exige data explícita no cabeçalho e campos Empresa, CNPJ e R$ em linhas próprias.
    Formatos de valor/CNPJ são validados posteriormente pelo fluxo de preparação.
    """
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > 32768:
        raise ValueError("Mensagem vazia, inválida ou acima do limite")
    requests: list[dict[str, str]] = []
    current: dict[str, str] = {}
    message_date = None

    def finish() -> None:
        if not current:
            return
        if set(current) != {"company", "cnpj", "principal", "message_date"}:
            raise ValueError("Bloco de empresa incompleto")
        requests.append(current.copy())
        if len(requests) > 10:
            raise ValueError("Lote acima de dez solicitações")
        current.clear()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        header = _HEADER.fullmatch(line)
        if line.startswith("[") and not header:
            raise ValueError("Cabeçalho de mensagem não reconhecido")
        if header:
            try:
                next_date = datetime.strptime(header[1], "%d/%m/%Y").date().isoformat()
            except ValueError:
                raise ValueError("Data de cabeçalho inválida") from None
            finish()
            message_date, line = next_date, header[2].strip()
        if not line or _UTILITY.match(line):
            continue
        company = _COMPANY.fullmatch(line)
        if company:
            finish()
            if message_date is None:
                raise ValueError("Empresa sem data explícita de mensagem")
            current = {"company": company[1].strip(), "message_date": message_date}
            continue
        if line.lower().startswith("cnpj:"):
            key, value = "cnpj", line.split(":", 1)[1].strip()
        elif line.startswith("R$"):
            key, value = "principal", line[2:].strip()
        else:
            if "R$" in line:
                raise ValueError("Linha de valor não reconhecida")
            continue
        if not current or key in current or not value:
            raise ValueError("Campo de cobrança sem empresa ou duplicado")
        current[key] = value
    finish()
    if not requests:
        raise ValueError("Nenhuma empresa com cobrança encontrada")
    return requests


def missing_gru_fields(text: str) -> tuple[str, ...]:
    """Retorna os campos obrigatórios ausentes em uma mensagem ainda incompleta."""
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > 32768:
        raise ValueError("Mensagem vazia, inválida ou acima do limite")
    blocks: list[set[str]] = []
    current: set[str] = set()
    message_date_seen = False

    def finish() -> None:
        if current:
            blocks.append(current.copy())
            current.clear()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        header = _HEADER.fullmatch(line)
        if line.startswith("[") and not header:
            raise ValueError("Cabeçalho de mensagem não reconhecido")
        if header:
            finish()
            try:
                datetime.strptime(header[1], "%d/%m/%Y")
            except ValueError:
                raise ValueError("Data de cabeçalho inválida") from None
            message_date_seen = True
        if not line or _UTILITY.match(line):
            continue
        company = _COMPANY.fullmatch(line)
        if company:
            finish()
            current = {"company"}
            if message_date_seen:
                current.add("message_date")
            continue
        if line.lower().startswith("cnpj:"):
            if current:
                current.add("cnpj")
            continue
        if line.startswith("R$"):
            if current:
                current.add("principal")
            continue
    finish()
    if not blocks:
        raise ValueError("Nenhuma empresa com cobrança encontrada")
    labels = {
        "message_date": "data da mensagem",
        "company": "empresa",
        "cnpj": "CNPJ",
        "principal": "valor R$",
    }
    missing = {field for block in blocks for field in labels if field not in block}
    return tuple(labels[field] for field in labels if field in missing)
