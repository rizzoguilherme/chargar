"""Instruções do Chargar para descobrir dados pelas ferramentas."""

from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT


def test_prompt_discovers_instead_of_asking_owner():
    """A descoberta de argumentos deve preceder perguntas ao operador."""
    assert "Não peça ao dono o que search_tools descobre" in CODE_MODE_SYSTEM_PROMPT


def test_prompt_zapier_uses_selected_api_as_listed():
    """O modelo não deve chutar o selected_api: um nome errado devolve 'sem conexão'."""
    assert "selected_api exatamente como" in CODE_MODE_SYSTEM_PROMPT


def test_prompt_zapier_params_use_only_listed_keys():
    """O Zapier ignora em silêncio chave de params desconhecida e devolve resultado aleatório."""
    assert "só as chaves de params" in CODE_MODE_SYSTEM_PROMPT


def test_prompt_zapier_passes_tool_name():
    """Ações de mesma chave (as duas 'message' do Gmail) só se distinguem pelo tool_name."""
    assert "passe também o tool_name" in CODE_MODE_SYSTEM_PROMPT


def test_prompt_zapier_has_recipes_for_the_connected_apps():
    """Receitas evitam o Gemma se perder na lista de 30 ações do Sheets e no Gmail enorme."""
    for text in ("find_spreadsheet", "create_spreadsheet", "gmail_find_email", "newer_than:7d"):
        assert text in CODE_MODE_SYSTEM_PROMPT, text
