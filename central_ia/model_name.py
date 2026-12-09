"""
Módulo responsável por extrair o nome do modelo efetivo da resposta de serviços OpenAI.

A função pública `effective_model` recebe um objeto já decodificado como JSON e
retorna o valor do campo ``model`` apenas se ele for uma string válida segundo
a expressão regular específica. Caso contrário, devolve ``None``.
"""

import re


def effective_model(data: object) -> str | None:
    """
    Extrai o nome do modelo efetivo da resposta aberta.

    Se *data* for um dicionário contendo o campo ``model`` e o seu valor for
    uma string que corresponda exatamente à expressão regular
    ``[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}``, a função devolve esse valor.
    Em qualquer outro caso devolve ``None``. Nenhuma exceção é levantada;
    qualquer erro interno é capturado e tratado silenciosamente.
    """
    try:
        if isinstance(data, dict):
            model = data.get("model")
            if isinstance(model, str):
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}", model):
                    return model
    except Exception:
        return None
    return None
