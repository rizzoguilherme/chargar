"""Mapeia uma solicitação preparada para os campos do formulário PagTesouro; não aciona navegador."""

FIELD_LABELS = (
    "CPF ou CNPJ do Contribuinte",
    "Nome do Contribuinte",
    "Competência",
    "Vencimento",
    "Valor Principal",
)


def to_form_fields(prepared: dict[str, str]) -> dict[str, str]:
    """Rótulo do campo → texto a digitar (valor só em dígitos, o site aplica a máscara); UG e serviço vão na tela anterior, não aqui."""
    return {
        "CPF ou CNPJ do Contribuinte": prepared["cnpj"],
        "Nome do Contribuinte": prepared["company"],
        "Competência": prepared["competence"],
        "Vencimento": prepared["due_date"],
        "Valor Principal": prepared["principal"].replace(".", ""),
    }
