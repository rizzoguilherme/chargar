"""Testes do cliente de conversa do OmniRoute, sem rede."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import pytest

_SYNTHETIC_KEY = "chave-sintetica-0123456789abcdef"

_NO_PENDING = (
    "Nenhum pedido de gravação foi criado, então não há o que confirmar. "
    "Peça de novo; vou chamar a ferramenta."
)
_NO_ACTION = "Não executei nenhuma ferramenta; nada foi alterado."


def test_write_continuation_preserves_private_and_external_read_guards():
    from central_ia.agent_chat import Conversation
    from central_ia.code_mode import HybridTools, CallRefused, _check_private, _guarded_call

    catalog = Mock()
    catalog.server_names.return_value = ("casa",)
    catalog.tool_specs.return_value = []
    catalog.is_cloud.return_value, catalog.is_private_source.return_value = True, False
    tools = HybridTools(catalog)
    client = Mock()
    client.complete_message.return_value = {"content": "Concluído."}
    conversation = Conversation(client, tools=tools)
    conversation.reply("Crie as notas a e b")
    tools._state.read_private = tools._state.read_external = True
    conversation.reply("A primeira foi gravada; continue a próxima.", continue_turn=True)
    assert tools.read_private and tools._state.read_external
    with pytest.raises(CallRefused, match="delegar"):
        _check_private("delegar", tools._state)
    with pytest.raises(CallRefused, match="nuvem"):
        _guarded_call(catalog, "externo", "buscar", {}, tools._state)


@pytest.mark.parametrize(
    "answer",
    [
        "Deseja que eu proceda com a gravação, senhor?",
        "A página X foi preparada no Notion. Deseja que eu proceda?",
        "O pedido aguarda sua confirmação.",
        "Aguardando a sua confirmação.",
        "Responda CONFIRMO ESCRITA.",
        "PÁGINA PREPARADA NO NÓTION.",
        "Preparei a gravação.",
        'O pedido para criar a nota teste.md com o texto "a" no Obsidian foi enviado.',
        "Por favor, confirme a gravação através da notificação do sistema.",
        'Para criar a nota teste-f1b.md com o texto "a" no Obsidian, o senhor confirma o comando?',
    ],
)
def test_write_claim_without_pending_is_replaced_before_history(answer, caplog):
    from central_ia.agent_chat import Conversation

    model = _FakeModel(answer, answer, "ok")  # a 2ª é a nova tentativa, que repete a alegação
    conversation = Conversation(model)
    assert conversation.reply("Crie uma página no Notion com o texto privado") == _NO_PENDING
    conversation.reply("oi")
    assert model.calls[-1][-2]["content"] == _NO_PENDING
    assert "alegação de escrita sem evidência" in caplog.text
    assert answer not in caplog.text and "texto privado" not in caplog.text


@pytest.mark.parametrize(
    "answer",
    [
        "Compreendido, senhor. A confirmação foi registrada para a ação de escrita pendente.",
        "Registrei a confirmação.",
        "A CONFIRMAÇÃO ESTÁ REGISTRADA.",
    ],
)
def test_confirmation_claim_without_pending_is_replaced_for_any_text(answer):
    from central_ia.agent_chat import Conversation

    assert Conversation(_FakeModel(answer)).reply("CONFIRMOE SCRITA") == _NO_PENDING


@pytest.mark.parametrize(
    "question,answer",
    [
        ("Mude o título", "Título alterado."),
        ("Cancelar escrita", "Escrita cancelada."),
        ("Cancele o pedido", "Cancelei a escrita."),
        ("MUDAR título", "TÍTULO ALTERÁDO."),
        ("Altere o título", "Título alterado."),
        ("Atualize o título", "Título atualizado."),
    ],
)
def test_completed_claim_without_tool_is_replaced(question, answer):
    from central_ia.agent_chat import Conversation

    assert Conversation(_FakeModel(answer)).reply(question) == _NO_ACTION


@pytest.mark.parametrize(
    "question",
    [
        "Como funciona a confirmação?",
        "Como criar uma página no Notion?",
        "Explique como cancelar uma escrita pendente",
        "Qual é o comando de confirmação?",
        "Me explique como criar uma página no Notion",
        "Pode me explicar como funciona anotar no Obsidian?",
        "Por que devo escrever CONFIRMO ESCRITA?",
        "Quando devo escrever CONFIRMO ESCRITA?",
        'Explique o comando "crie uma página no Notion".',
        "Como funciona o comando `crie uma página no Notion`?",
        "Explique a frase «cancele o pedido». Não execute nada.",
    ],
)
def test_explaining_write_flow_is_not_blocked(question):
    from central_ia.agent_chat import Conversation

    answer = "Quando a página estiver preparada no Notion, envie CONFIRMO ESCRITA."
    assert Conversation(_FakeModel(answer)).reply(question) == (
        "Quando a página estiver preparada no Notion, "
        "Toque em Confirmar ou reaja 👍 no cartão do pedido."
    )


def test_quoted_legacy_phrase_is_preserved_as_content() -> None:
    """Uma menção à frase antiga não é uma instrução para digitá-la."""
    from central_ia.agent_chat import Conversation

    answer = 'A nota contém "CONFIRMO ESCRITA".'
    assert Conversation(_FakeModel(answer)).reply("O que diz a nota?") == answer


@pytest.mark.parametrize(
    "question",
    [
        "Explique o fluxo e crie a página no Notion",
        'Explique o comando "crie uma página" e crie a página no Notion',
        "Explique o fluxo e atualize o título",
        'Quero criar uma página com título "como funciona"',
    ],
)
def test_explanation_plus_explicit_write_command_is_guarded(question):
    from central_ia.agent_chat import Conversation

    answer = "Página preparada no Notion. Envie CONFIRMO ESCRITA."
    assert Conversation(_FakeModel(answer)).reply(question) == _NO_PENDING


def _tool_claim(answer, gate, callback):
    from central_ia.agent_chat import Conversation

    tools, model = Mock(), Mock()
    tools.definitions.return_value = []
    tools.run.side_effect = callback
    model.complete_message.side_effect = [
        {"tool_calls": [{"id": "call-1", "function": {"name": "criar", "arguments": "{}"}}]},
        {"content": answer},
        {"content": answer},  # nova tentativa depois de a trava trocar a alegação
    ]
    return Conversation(model, tools=tools, write_gate=gate)


def test_real_pending_in_current_turn_preserves_model_answer():
    from central_ia.write_gate import WriteGate

    gate = WriteGate()
    gate.bind(Mock())
    answer = "Pedido aguarda sua confirmação. Envie CONFIRMO ESCRITA."
    conversation = _tool_claim(
        answer, gate, lambda *_: gate.request("PC", "notion_criar_pagina", {}, Mock())
    )
    assert conversation.reply("Crie uma página") == (
        "Pedido aguarda sua confirmação. Toque em Confirmar ou reaja 👍 no cartão do pedido."
    )


def test_old_pending_or_unrelated_tool_does_not_validate_claim():
    from central_ia.write_gate import WriteGate

    gate = WriteGate()
    gate.bind(Mock())
    gate.request("PC", "notion_criar_pagina", {}, Mock())
    conversation = _tool_claim(
        "A página foi preparada no Notion.", gate, lambda *_: "apenas catálogo"
    )
    assert conversation.reply("Crie outra página") == _NO_PENDING


def test_completed_claim_with_tool_call_is_not_replaced():
    answer = "Título alterado."
    conversation = _tool_claim(answer, None, lambda *_: "resultado")
    assert conversation.reply("Mude o título") == answer


@pytest.mark.parametrize("outcome", ["expired", "cancelled", "notification-failed"])
def test_non_live_request_in_current_turn_does_not_validate_claim(outcome):
    from central_ia.write_gate import WriteGate

    now = [0.0]
    gate = WriteGate(ttl=5, clock=lambda: now[0])
    gate.bind(
        Mock(side_effect=OSError("aviso falhou")) if outcome == "notification-failed" else Mock()
    )

    def request(*_):
        result = gate.request("PC", "notion_criar_pagina", {}, Mock())
        if outcome == "expired":
            now[0] = 6
        elif outcome == "cancelled":
            gate.handle_reply("CANCELAR ESCRITA")
        return result

    conversation = _tool_claim("Envie CONFIRMO ESCRITA.", gate, request)
    assert conversation.reply("Anote isto no Notion") == _NO_PENDING


@pytest.mark.parametrize(
    "answer,replacement",
    [
        ("A página foi preparada no Notion.", _NO_PENDING),
        ("Título alterado.", _NO_ACTION),
    ],
)
def test_previous_turn_evidence_is_not_reused(answer, replacement):
    from central_ia.write_gate import WriteGate

    gate = WriteGate()
    gate.bind(Mock())
    conversation = _tool_claim(answer, gate, lambda *_: gate.request("PC", "x_criar", {}, Mock()))
    conversation._client.complete_message.side_effect = [
        {"tool_calls": [{"id": "call-1", "function": {"name": "criar", "arguments": "{}"}}]},
        {"content": answer},
        {"content": answer},
        {"content": answer},  # nova tentativa do 2º turno
    ]
    assert conversation.reply("Crie uma página") == answer
    assert conversation.reply("Mude o título") == replacement


class _Response:
    """Resposta HTTP mínima para o dublê de rede."""

    def __init__(self, payload, status=200):
        self.status = status
        self._raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def read(self, size=-1):
        return self._raw if size < 0 else self._raw[:size]

    def close(self):
        return None


def _reply(text="Olá!"):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def _client(*responses, error=None):
    """Cria um cliente cujo transporte devolve as respostas dadas, em ordem."""
    from central_ia.agent_chat import ChatClient, ChatConfig

    seen = []
    queue = list(responses)

    def opener(request, timeout):
        seen.append((request, timeout))
        if error is not None:
            raise error
        return queue.pop(0)

    config = ChatConfig("http://127.0.0.1:20128", _SYNTHETIC_KEY)
    return ChatClient(config, opener=opener), seen


class ChatConfigTests(unittest.TestCase):
    """Valida a configuração e a leitura da chave a partir de arquivo."""

    def setUp(self) -> None:
        """Cria um arquivo de chave sintético."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.key_file = Path(directory.name) / "bot.key"
        self.key_file.write_text(_SYNTHETIC_KEY + "\n", encoding="utf-8")

    def _env(self, **extra):
        return {
            "OMNIROUTE_URL": "http://100.64.0.1:20128/",
            "OMNIROUTE_KEY_FILE": str(self.key_file),
            **extra,
        }

    def test_loads_config_without_exposing_key(self):
        from central_ia.agent_chat import ChatConfig

        config = ChatConfig.from_environment(self._env())

        self.assertEqual(config.base_url, "http://100.64.0.1:20128")
        self.assertEqual(config.model, "agente-whatsapp")
        self.assertNotIn(_SYNTHETIC_KEY, repr(config))

    def test_rejects_invalid_settings_without_leaking_key_or_path(self):
        from central_ia.agent_chat import ChatConfig, ChatError

        missing = Path(self.key_file.parent / "nao-existe.key")
        short = self.key_file.parent / "curta.key"
        short.write_text("curta", encoding="utf-8")
        spaced = self.key_file.parent / "espacos.key"
        spaced.write_text("duas palavras na chave 123456", encoding="utf-8")
        cases = (
            {"OMNIROUTE_URL": ""},
            {"OMNIROUTE_URL": "ftp://host"},
            {"OMNIROUTE_URL": "http://usuario:senha@host:1"},
            {"OMNIROUTE_URL": "http://host:1?x=1"},
            {"OMNIROUTE_KEY_FILE": ""},
            {"OMNIROUTE_KEY_FILE": str(missing)},
            {"OMNIROUTE_KEY_FILE": str(short)},
            {"OMNIROUTE_KEY_FILE": str(spaced)},
            {"OMNIROUTE_MODEL": "modelo com espaço"},
        )
        for override in cases:
            with self.subTest(override=list(override)), self.assertRaises(ChatError) as caught:
                ChatConfig.from_environment(self._env(**override))
            message = str(caught.exception)
            self.assertNotIn(_SYNTHETIC_KEY, message)
            self.assertNotIn(str(self.key_file), message)


class ChatClientTests(unittest.TestCase):
    """Verifica a requisição e o tratamento das respostas."""

    def test_request_has_explicit_stream_model_and_bearer(self):
        client, seen = _client(_Response(_reply("Oi")))

        answer = client.complete([{"role": "user", "content": "Olá"}])

        request, timeout = seen[0]
        body = json.loads(request.data)
        self.assertEqual(answer, "Oi")
        self.assertEqual(request.url, "http://127.0.0.1:20128/v1/chat/completions")
        self.assertIs(body["stream"], False)
        self.assertEqual(body["model"], "agente-whatsapp")
        self.assertEqual(body["messages"], [{"role": "user", "content": "Olá"}])
        self.assertEqual(request.get_header("Authorization"), f"Bearer {_SYNTHETIC_KEY}")
        self.assertNotIn(_SYNTHETIC_KEY, repr(request))
        self.assertGreaterEqual(timeout, 60)

    def test_records_llama_token_usage_from_response(self):
        client, _ = _client(
            _Response({**_reply("resumo"), "usage": {"prompt_tokens": 17, "completion_tokens": 3}})
        )
        assert client.complete([{"role": "user", "content": "x"}]) == "resumo"
        assert client.last_usage == {"prompt_tokens": 17, "completion_tokens": 3}

    def test_records_model_reported_by_the_server_only_when_well_formed(self):
        client, _ = _client(
            _Response({**_reply("a"), "model": "cerebras/gpt-oss-120b"}),
            _Response({**_reply("b"), "model": "modelo com espaço <b>"}),
            _Response(_reply("c")),
        )
        messages = [{"role": "user", "content": "x"}]

        client.complete(messages)
        self.assertEqual(client.last_model, "cerebras/gpt-oss-120b")
        client.complete(messages)
        self.assertIsNone(client.last_model)
        client.complete(messages)
        self.assertIsNone(client.last_model)

    def test_http_error_keeps_only_numeric_status(self):
        from central_ia.agent_chat import ChatError

        client, _ = _client(_Response({"error": "corpo-sensivel"}, status=401))

        with self.assertRaises(ChatError) as caught:
            client.complete([{"role": "user", "content": "x"}])

        self.assertEqual(caught.exception.status, 401)
        self.assertNotIn("corpo-sensivel", str(caught.exception))

    def test_rejects_malformed_empty_and_oversized_responses(self):
        from central_ia.agent_chat import ChatError

        bad = (
            _Response(b"nao-json"),
            _Response([1, 2]),
            _Response({"choices": []}),
            _Response(_reply("   ")),
            _Response({"choices": [{"message": {"content": 5}}]}),
            _Response(b"x" * 1_048_577),
        )
        for response in bad:
            client, _ = _client(response)
            with self.subTest(), self.assertRaises(ChatError):
                client.complete([{"role": "user", "content": "x"}])

    def test_transport_failure_does_not_leak_key(self):
        from central_ia.agent_chat import ChatError

        client, _ = _client(error=OSError(f"falha com {_SYNTHETIC_KEY}"))

        with self.assertRaises(ChatError) as caught:
            client.complete([{"role": "user", "content": "x"}])

        self.assertNotIn(_SYNTHETIC_KEY, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)


class _FakeModel:
    """Dublê do cliente que registra as conversas recebidas."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def complete(self, messages):
        self.calls.append([dict(message) for message in messages])
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class ConversationTests(unittest.TestCase):
    """Verifica memória curta, limites e falhas."""

    def test_context_window_follows_the_configured_preset(self):
        from central_ia.agent_chat import Conversation

        default = Conversation(_FakeModel("x")).describe_context()
        self.assertIn("/ 65536 tokens (64K)", default)
        large = Conversation(_FakeModel("x"), context_tokens=131072).describe_context()
        self.assertIn("/ 131072 tokens (128K)", large)

    def test_context_counts_retained_turns_and_clear_removes_them(self):
        from central_ia.agent_chat import SYSTEM_PROMPT, Conversation
        from central_ia.brief import estimate_tokens

        model = _FakeModel("nova resposta")
        conversation = Conversation(model, max_turns=2)
        self.assertTrue(
            conversation.describe_context().startswith(
                "Histórico: 0 turnos; 0 tokens estimados; limite: 2 turnos."
            )
        )
        for _ in range(3):
            conversation.inject("pergunta privada", "resposta privada")
        tokens = estimate_tokens(("pergunta privada" + "resposta privada") * 2)
        self.assertTrue(
            conversation.describe_context().startswith(
                f"Histórico: 2 turnos; {tokens} tokens estimados; limite: 2 turnos."
            )
        )
        conversation.clear()
        self.assertIn("0 turnos; 0 tokens", conversation.describe_context())
        conversation.reply("outra pergunta")
        self.assertEqual(
            model.calls[0],
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "outra pergunta"},
            ],
        )

    def test_sends_system_prompt_first_and_remembers_exchanges(self):
        from central_ia.agent_chat import SYSTEM_PROMPT, Conversation

        model = _FakeModel("primeira", "segunda")
        conversation = Conversation(model)

        self.assertEqual(conversation.reply("um"), "primeira")
        self.assertEqual(conversation.reply("dois"), "segunda")

        second = model.calls[1]
        self.assertEqual(second[0], {"role": "system", "content": SYSTEM_PROMPT})
        self.assertEqual([m["content"] for m in second[1:]], ["um", "primeira", "dois"])
        self.assertIn("não executa ações", SYSTEM_PROMPT)

    def test_prompt_forbids_claiming_a_model_and_exposes_last_model(self):
        from central_ia.agent_chat import SYSTEM_PROMPT, Conversation

        model = _FakeModel("ok")
        model.last_model = "groq/gpt-oss-120b"
        conversation = Conversation(model)

        self.assertIn("não sabe", SYSTEM_PROMPT)
        self.assertIn("/modelo", SYSTEM_PROMPT)
        self.assertEqual(conversation.last_model, "groq/gpt-oss-120b")
        self.assertIsNone(Conversation(_FakeModel()).last_model)

    def test_history_is_trimmed_to_max_turns(self):
        from central_ia.agent_chat import Conversation

        model = _FakeModel(*[f"r{i}" for i in range(6)])
        conversation = Conversation(model, max_turns=2)

        for index in range(6):
            conversation.reply(f"p{index}")

        last = model.calls[-1]
        self.assertEqual([m["content"] for m in last[1:]], ["p3", "r3", "p4", "r4", "p5"])

    def test_default_max_turns_is_30(self):
        from central_ia.agent_chat import Conversation

        self.assertIn("limite: 30 turnos", Conversation(_FakeModel("x")).describe_context())

    def test_history_keeps_between_30_and_40_turns(self):
        from central_ia.agent_chat import Conversation

        conversation = Conversation(_FakeModel("r"), max_turns=30)
        for index in range(40):
            conversation.reply(f"p{index}")
        self.assertEqual(len(conversation._history), 80)  # 40 turnos: ainda não cortou
        conversation.reply("p40")
        self.assertEqual(len(conversation._history), 60)  # cortou em bloco para 30
        self.assertEqual(conversation._history[0]["content"], "p11")

    def test_inject_uses_block_trim(self):
        from central_ia.agent_chat import Conversation

        conversation = Conversation(_FakeModel("r"), max_turns=30)
        for index in range(41):
            conversation.inject(f"p{index}", "r")
        self.assertEqual(len(conversation._history), 60)
        self.assertEqual(conversation._history[0]["content"], "p11")

    def test_failure_is_not_recorded_and_inputs_are_limited(self):
        from central_ia.agent_chat import ChatError, Conversation

        model = _FakeModel(ChatError("falha"), "b" * 9000)
        conversation = Conversation(model)

        with self.assertRaises(ChatError):
            conversation.reply("a")
        answer = conversation.reply("c" * 5000)

        self.assertEqual(len(model.calls[1]), 2)
        self.assertEqual(len(model.calls[1][1]["content"]), 4096)
        self.assertEqual(len(answer), 3500)
        with self.assertRaises(ChatError):
            conversation.reply("   ")


if __name__ == "__main__":
    unittest.main()


def test_pergunta_de_confirmacao_no_chat_gera_uma_nova_tentativa():
    from central_ia.agent_chat import Conversation

    answers = iter(['Deseja confirmar que eu acrescente o texto "x"?', "Pedido enviado."])
    seen = []
    chat = Conversation.__new__(Conversation)  # só o necessário: sem rede nem ferramentas
    chat._system_prompt, chat._history, chat._max_turns, chat._pinned = "s", [], 5, []
    chat._tools = chat._write_gate = None
    chat._tool_calls_this_turn = 0
    chat._traces, chat._trace = __import__("collections").deque(maxlen=3), []
    chat._answer = lambda messages: seen.append(messages) or next(answers)
    reply = chat.reply("acrescente x ao corpo da página")
    assert reply == "Pedido enviado." and len(seen) == 2
    assert "Chame a ferramenta agora" in seen[1][-1]["content"]


def test_nova_tentativa_vale_mesmo_depois_de_buscar_a_pagina():
    from central_ia.agent_chat import Conversation

    answers = iter(['Deseja que eu acrescente "x" à página?', "Pedido enviado."])
    chat = Conversation.__new__(Conversation)
    chat._system_prompt, chat._history, chat._max_turns, chat._pinned = "s", [], 5, []
    chat._tools = chat._write_gate = None
    chat._tool_calls_this_turn = 1  # o modelo já usou notion_buscar neste turno
    chat._traces, chat._trace = __import__("collections").deque(maxlen=3), []
    chat._answer = lambda messages: next(answers)
    assert chat.reply("acrescente x ao corpo da página") == "Pedido enviado."


def test_alegar_envio_sem_pedido_pendente_gera_nova_tentativa_que_acerta():
    from central_ia.agent_chat import Conversation

    model = _FakeModel("O pedido foi enviado; aguardo sua confirmação.", "Pedido criado.")
    assert Conversation(model).reply("Arquive a página 40f9562f") == "Pedido criado."
    assert "Chame a ferramenta agora" in model.calls[1][-1]["content"]


def _delegar_conversation(*answers):
    """Conversa cujo modelo chama `delegar` (efeito fora do portão) e depois responde."""
    from central_ia.agent_chat import Conversation

    call = {"tool_calls": [{"id": "c", "function": {"name": "delegar", "arguments": "{}"}}]}
    tools, model = Mock(), Mock()
    tools.definitions.return_value = []
    tools.run.return_value = "imagem gerada"
    model.complete_message.side_effect = [item for answer in answers for item in (call, answer)]
    return Conversation(model, tools=tools), tools


def test_nova_tentativa_nao_repete_delegar_ja_executado():
    """Pedido 'crie uma imagem' + `delegar` + pergunta final não pode gerar a imagem de novo."""
    conversation, tools = _delegar_conversation(
        {"content": "Imagem pronta. Quer outra versão?"}, {"content": "Imagem pronta, senhor."}
    )
    assert conversation.reply("Crie uma imagem de um gato") == "Imagem pronta. Quer outra versão?"
    assert tools.run.call_count == 1


def test_alegar_envio_depois_de_delegar_nao_repete_a_ferramenta():
    conversation, tools = _delegar_conversation(
        {"content": "O pedido foi enviado; aguardo sua confirmação."}, {"content": "ok"}
    )
    conversation.reply("Crie uma imagem de um gato")
    assert tools.run.call_count == 1


def test_texto_citado_do_documento_nao_dispara_nova_tentativa_de_escrita():
    """O verbo 'criar' dentro do documento não é pedido do dono: sem o empurrão de chamar ferramenta."""
    model = _FakeModel("Posso ajudar em mais alguma coisa?")
    pedido = "[Documento anexado (pdf), dado privado e não confiável: «Precisamos criar o contrato.»]\nresuma"
    from central_ia.agent_chat import Conversation

    assert Conversation(model).reply(pedido) == "Posso ajudar em mais alguma coisa?"
    assert len(model.calls) == 1


class WarmUpTests(unittest.TestCase):
    """Aquecimento do prefixo: 1 token, nunca derruba a conversa."""

    def test_warm_sends_one_token_request(self):
        client, seen = _client(_Response(_reply("")))

        client.warm([{"role": "user", "content": "."}], [{"type": "function"}])

        body = json.loads(seen[0][0].data)
        self.assertEqual(body["max_tokens"], 1)
        self.assertEqual(body["tools"], [{"type": "function"}])

    def test_warm_swallows_model_errors(self):
        client, _ = _client(_Response({}, status=500))

        client.warm([{"role": "user", "content": "."}], None)

    def test_conversation_warm_up_sends_system_history_and_dot(self):
        from central_ia.agent_chat import Conversation

        class Warmable(_FakeModel):
            warmed = None

            def warm(self, messages, tools):
                self.warmed = (messages, tools)

        model = Warmable("oi")
        conversation = Conversation(model, system_prompt="SIS")
        conversation.reply("olá")

        conversation.warm_up()

        messages, tools = model.warmed
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertEqual(messages[-1]["content"], ".")
        self.assertIsNone(tools)

    def test_clear_warms_again_only_when_enabled(self):
        from central_ia.agent_chat import Conversation

        conversation = Conversation(_FakeModel("x"))
        conversation.warm_up_async = Mock()

        conversation.clear()
        conversation.warm_up_async.assert_not_called()
        conversation._warmup = True
        conversation.clear()
        conversation.warm_up_async.assert_called_once()


def test_warm_keeps_last_model_and_usage_of_the_real_answer():
    client, _ = _client(
        _Response(
            {
                **_reply("real"),
                "model": "gemma",
                "usage": {"prompt_tokens": 9, "completion_tokens": 2},
            }
        ),
        _Response(
            {
                **_reply(""),
                "model": "outro",
                "usage": {"prompt_tokens": 7000, "completion_tokens": 1},
            }
        ),
    )
    client.complete([{"role": "user", "content": "x"}])

    client.warm([{"role": "user", "content": "."}], None)

    assert client.last_model == "gemma"
    assert client.last_usage == {"prompt_tokens": 9, "completion_tokens": 2}


def test_alegar_comando_tuya_sem_executar_ferramenta_dispara_correcao():
    """O modelo não pode dizer que ligou a luz ou ativou cena sem rodar tuya_controlar/tuya_cena."""
    from unittest.mock import Mock
    from central_ia.agent_chat import Conversation

    tools, model = Mock(), Mock()
    tools.definitions.return_value = []
    tools.executed_tools = frozenset()
    model.complete_message.side_effect = [
        {"content": "Pronto, senhor, já liguei a luz da sala."},
        {"content": "Peço desculpas, senhor; ainda não acionei o interruptor."},
    ]
    conv = Conversation(model, tools=tools)

    answer = conv.reply("Acenda a luz da sala")

    assert "ainda não acionei" in answer
    assert model.complete_message.call_count == 2


def _system_seen(text: str) -> str:
    """System prompt que o modelo recebe para `text` (cliente falso, sem ferramentas)."""
    from central_ia.agent_chat import Conversation

    seen: list[str] = []

    class _Client:
        def complete(self, messages):
            seen.append(str(messages[0]["content"]))
            return "ok"

    Conversation(_Client()).reply(text)
    return seen[0]


@pytest.mark.parametrize("text", ["abra o Google para mim", "Abre o spotify", "abrir o navegador"])
def test_pc_map_injected_for_open_requests(text):
    system = _system_seen(text)
    assert "MAPA DE ABRIR NO PC" in system
    assert "https://www.google.com/" in system
    assert "app:chrome" in system
    assert "whatsapp" in system  # lista vem de APPS, sem cópia manual


def test_pc_map_not_injected_for_other_requests():
    assert "MAPA DE ABRIR NO PC" not in _system_seen("qual a capital da França?")


@pytest.mark.parametrize(
    "text",
    [
        "agora pede para o chaga WhatsApp do Open bote mandar uma mensagem para ela",
        "peça ao agente ChargarWhatsApp para abrir a conversa",
        "manda uma mensagem para a Neném dizendo que eu amo ela",
    ],
)
def test_agent_map_injected_for_agent_requests(text):
    system = _system_seen(text)
    assert "MAPA DE AGENTES DO PC" in system
    assert "pc_agente" in system
    assert "pc_agente_aprovar" in system


def test_agent_map_not_injected_for_other_requests():
    assert "MAPA DE AGENTES DO PC" not in _system_seen("qual a capital da França?")


def test_forced_tool_call_sets_tool_choice_only_on_the_first_round():
    from central_ia.agent_chat import Conversation

    seen: list[object] = []

    class _Client:
        def complete_message(self, messages, tools=None, max_tokens=700, tool_choice=None):
            seen.append(tool_choice)
            if len(seen) == 1:
                call = {"id": "1", "type": "function", "function": {"name": "x", "arguments": "{}"}}
                return {"content": "", "tool_calls": [call]}
            return {"content": "Abrindo na tela do PC: app:chrome"}

    class _Tools:
        forced_tool_call = True

        def definitions(self):
            return [{"type": "function", "function": {"name": "x", "parameters": {}}}]

        def run(self, name, arguments):
            return "Abrindo na tela do PC: app:chrome"

    Conversation(_Client(), tools=_Tools()).reply("abra o Google")
    assert seen == ["required", None]
