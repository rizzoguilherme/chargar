"""Testes da escrita com confirmação: o modelo só pede; o operador confirma pelo Telegram."""

import json
import unittest
import pytest
from unittest.mock import Mock, patch

from central_ia.code_mode import CallRefused, HybridTools, ServerCatalog
from central_ia.write_gate import WriteGate, is_write_tool
from tests.test_mcp_code_mode import FakeMcpTransport, _server

_CRIAR = {
    "name": "obsidian_criar",
    "description": "Cria uma nota",
    "inputSchema": {
        "type": "object",
        "properties": {"caminho": {"type": "string"}, "texto": {"type": "string"}},
        "required": ["caminho", "texto"],
    },
}
_ARGS = {"caminho": "ideias.md", "texto": "comprar café"}


def test_calendar_creation_uses_exact_card_before_google_call() -> None:
    """O agendamento mostra destino legível e só executa os argumentos conferidos."""
    gate = WriteGate()
    notify = Mock(return_value=12)
    gate.bind(notify)
    execute = Mock(return_value="evento criado")
    args = {
        "titulo": "Exercícios",
        "inicio": "2026-11-12T09:00:00-03:00",
        "fim": "2026-11-12T10:00:00-03:00",
    }
    gate.request("casa", "agenda_criar_evento", args, execute)
    assert "Google Agenda: criar evento" in notify.call_args.args[0]
    execute.assert_not_called()
    assert gate.handle_decision(11, True) is None
    execute.assert_not_called()
    assert gate.handle_decision(12, True) == "Gravado: evento criado"
    execute.assert_called_once_with(args)


def test_calendar_prompt_only_claims_advertised_write_capability() -> None:
    """Os dois modos distinguem iCal de escrita OAuth realmente disponível."""
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert "agenda_criar_evento" in prompt
        assert "lembrete_minutos" in prompt
        assert "se estiver anunciada" in prompt
        assert "fim exclusivo" in prompt
        assert "Prazo sem horário" in prompt


@pytest.mark.parametrize(
    "text", ["CONFIRMO ESCRITA", " confirmo   escrita ", "CONFIRMO ESCRITA e siga"]
)
def test_typed_approval_never_executes_or_consumes_the_card(text: str) -> None:
    """A frase antiga só orienta para o cartão; a decisão exige o cartão exato."""
    gate = WriteGate()
    gate.bind(lambda text: 12)
    execute = Mock(return_value="ok")
    gate.request("casa", "obsidian_criar", _ARGS, execute)

    reply = gate.handle_reply(text)

    assert "cartão" in reply
    execute.assert_not_called()
    assert gate.handle_decision(12, True) == "Gravado: ok"
    execute.assert_called_once_with(_ARGS)


def test_card_only_announces_buttons_and_reactions() -> None:
    """Não manda digitar aprovação ou cancelamento no chat."""
    gate = WriteGate()
    notify = Mock(return_value=12)
    gate.bind(notify)
    gate.request("casa", "obsidian_criar", _ARGS, Mock())

    card = notify.call_args.args[0]
    assert "Confirmar/Recusar" in card and "👍/👎" in card
    assert "CONFIRMO ESCRITA" not in card
    assert "CANCELAR ESCRITA" not in card


def _confirm_card(gate):
    """Decide pelo cartão de teste; sem cartão, só consulta a orientação antiga."""
    if gate._card_id is None:
        return gate.handle_reply("CONFIRMO ESCRITA")
    return gate.handle_decision(gate._card_id, True)


def _approval_update(update_id, card_id=42, owner=1234567):
    """Clique do dono no botão de aprovação do cartão especificado."""
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"callback-{update_id}",
            "from": {"id": owner, "is_bot": False},
            "message": {"message_id": card_id, "chat": {"id": owner, "type": "private"}},
            "data": "wg:ok",
        },
    }


@pytest.mark.parametrize("decision", ["cancel", "expired", "failed", "command", "success"])
def test_continuation_only_once_after_successful_model_write(decision):
    clock = _Clock()
    gate = WriteGate(clock=clock)
    gate.bind(lambda text: 12)
    execute = Mock(return_value="ok")
    if decision == "failed":
        execute.side_effect = ValueError("falhou")
    if decision == "command":
        gate.request("casa", "obsidian_criar", _ARGS, execute)
    else:
        with gate.track_turn("Crie as notas a e b"):
            gate.request("casa", "obsidian_criar", _ARGS, execute)
    if decision == "expired":
        clock.now += 301
    gate.handle_decision(12, decision != "cancel")
    continuation = gate.take_continuation()
    assert bool(continuation) is (decision == "success")
    if continuation:
        assert "Crie as notas a e b" in continuation
        assert "casa.obsidian_criar" in continuation and "ideias.md" in continuation
        assert "novo cartão" in continuation
        assert "Gravado: ok" in continuation
    assert gate.take_continuation() is None


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _setup(clock=None, gate=True):
    transport = FakeMcpTransport(tools=[_CRIAR])
    notify = Mock(return_value=12)
    write_gate = WriteGate(clock=clock or _Clock())
    write_gate.bind(notify)
    catalog = ServerCatalog(
        [_server()], transport=transport, write_gate=write_gate if gate else None
    )
    return catalog, write_gate, notify, transport


def _writes(transport):
    return [r for _, _, r in transport.requests if r["method"] == "tools/call"]


class WriteGateTests(unittest.TestCase):
    def test_closed_turn_and_another_thread_cannot_query_live_evidence(self) -> None:
        """O token opaco não basta fora do contexto ativo que criou o pedido."""
        import threading

        gate = WriteGate()
        gate.bind(Mock(return_value=12))
        answers = []
        with gate.track_turn() as turn:
            gate.request("PC", "x_criar", {}, Mock())
            worker = threading.Thread(target=lambda: answers.append(gate.pending_for_turn(turn)))
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(answers, [False])
        self.assertFalse(gate.pending_for_turn(turn))

    def test_copied_context_in_another_thread_cannot_create_evidence(self) -> None:
        """Copiar o ContextVar não transforma uma chamada de outra thread em evidência."""
        import threading
        from contextvars import copy_context

        gate = WriteGate()
        gate.bind(Mock(return_value=12))
        with gate.track_turn() as turn:
            copied = copy_context()
            worker = threading.Thread(
                target=lambda: copied.run(gate.request, "PC", "x_criar", {}, Mock())
            )
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertFalse(gate.pending_for_turn(turn))

    def test_copied_context_cannot_revive_a_closed_turn(self) -> None:
        """O fim do turno invalida até cópias do contexto na mesma thread."""
        from contextvars import copy_context

        gate = WriteGate()
        gate.bind(Mock(return_value=12))
        with gate.track_turn() as turn:
            gate.request("PC", "x_criar", {}, Mock())
            copied = copy_context()
        self.assertFalse(copied.run(gate.pending_for_turn, turn))
        copied.run(gate.request, "PC", "x_criar", {}, Mock())
        self.assertFalse(copied.run(gate.pending_for_turn, turn))

    def test_pending_is_attributed_only_to_the_current_turn(self) -> None:
        """Pedido antigo ou de outra thread não valida uma resposta do turno atual."""
        import threading

        gate = WriteGate()
        gate.bind(Mock(return_value=12))
        with gate.track_turn() as old:
            gate.request("PC", "x_criar", {}, Mock())
            self.assertTrue(gate.pending_for_turn(old))
        with gate.track_turn() as current:
            self.assertFalse(gate.pending_for_turn(current))
            worker = threading.Thread(target=lambda: gate.request("PC", "x_criar", {}, Mock()))
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertFalse(gate.pending_for_turn(current))
            gate.request("PC", "x_criar", {}, Mock())
            self.assertTrue(gate.pending_for_turn(current))
            gate.handle_reply("CANCELAR ESCRITA")
            self.assertFalse(gate.pending_for_turn(current))

    def test_prompts_require_new_tool_call_to_replace_pending_write(self) -> None:
        """Os dois modos distinguem pedido pendente de gravação concluída."""
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

        for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
            self.assertIn("pedido de escrita pendente", prompt)
            self.assertIn("chame a ferramenta de novo", prompt)
            self.assertIn("notion_atualizar_titulo", prompt)
            self.assertIn("alterou, cancelou ou gravou", prompt)
            self.assertIn("devolvido resultado", prompt)

    def test_prompts_ask_for_one_write_at_a_time_and_honesty_about_missing_tools(self) -> None:
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

        for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
            self.assertIn("UM pedido de escrita por vez", prompt)
            self.assertIn("não tenho ferramenta", prompt)
            self.assertIn("depois de procurar nas ferramentas", prompt)

    def test_notion_title_update_is_discovered_and_waits_for_confirmation(self) -> None:
        """A ferramenta nova passa pelo catálogo e só executa após confirmação."""
        from central_ia.notion_tools import NotionTools

        tool = NotionTools("fake").tools()["notion_atualizar_titulo"]
        definition = {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.input_schema,
        }
        transport = FakeMcpTransport(tools=[definition])
        gate = WriteGate()
        gate.bind(Mock(return_value=12))
        catalog = ServerCatalog([_server()], transport=transport, write_gate=gate)
        arguments = {"pagina": "a" * 32, "titulo": "Novo título"}
        self.assertIn("notion_atualizar_titulo", catalog.describe("titulo"))
        self.assertIn("Nada foi gravado", catalog.call("casa", tool.name, arguments))

        def gravacoes():
            return [w for w in _writes(transport) if w["params"]["name"] == tool.name]

        self.assertEqual(gravacoes(), [])  # a leitura do título do cartão não é escrita
        _confirm_card(gate)
        self.assertEqual(gravacoes()[0]["params"]["arguments"], arguments)

    def test_cancel_prefix_clears_pending_but_confirm_requires_exact_phrase(self) -> None:
        """Cancelar aceita continuação; confirmar com continuação nunca grava."""
        catalog, gate, _, transport = _setup()
        catalog.call("casa", "obsidian_criar", _ARGS)
        self.assertIn("cartão", gate.handle_reply("CONFIRMO ESCRITA e siga"))
        self.assertIsNone(gate.handle_reply("diga CANCELAR ESCRITA"))
        self.assertIsNone(gate.handle_reply("CANCELAR ESCRITAX"))
        self.assertIn("cancelado", gate.handle_reply(" cancelar   escrita e me mande de novo"))
        self.assertIn("Não há pedido", _confirm_card(gate))
        self.assertEqual(_writes(transport), [])

    def test_write_names_are_recognised(self):
        for name in ("obsidian_criar", "notion_criar_pagina", "x_apagar", "anexar_nota"):
            self.assertTrue(is_write_tool(name), name)
        for name in ("obsidian_buscar", "notion_ler_pagina", "agora", "e2_status"):
            self.assertFalse(is_write_tool(name), name)

    def test_request_shows_destination_and_content_and_writes_nothing(self):
        catalog, _, notify, transport = _setup()

        answer = catalog.call("casa", "obsidian_criar", _ARGS)

        self.assertIn("Nada foi gravado", answer)
        shown = notify.call_args.args[0]
        self.assertIn("casa", shown)
        self.assertIn("obsidian_criar", shown)
        self.assertIn("Obsidian: criar nota", shown)
        self.assertIn("comprar café", shown)
        self.assertNotIn("CONFIRMO ESCRITA", shown)
        self.assertEqual(_writes(transport), [])

    def test_archive_card_shows_the_current_page_title_and_survives_a_failed_read(self):
        arquivar = {
            "name": "notion_arquivar_pagina",
            "description": "Arquiva",
            "inputSchema": {"type": "object", "properties": {"pagina": {"type": "string"}}},
        }
        transport = FakeMcpTransport(tools=[arquivar])
        notify = Mock(return_value=12)
        gate = WriteGate(clock=_Clock())
        gate.bind(notify)
        catalog = ServerCatalog([_server()], transport=transport, write_gate=gate)

        with patch.object(catalog, "_invoke", return_value="Título: Compras\npão"):
            catalog.call("casa", "notion_arquivar_pagina", {"pagina": "a" * 32})
        com_titulo = notify.call_args.args[0]
        with patch.object(catalog, "_invoke", side_effect=RuntimeError("fora do ar")):
            catalog.call("casa", "notion_arquivar_pagina", {"pagina": "a" * 32})
        sem_titulo = notify.call_args.args[0]

        self.assertIn("Página atual: «Compras»", com_titulo)
        self.assertNotIn("Página atual", sem_titulo)
        self.assertNotIn("CONFIRMO ESCRITA", sem_titulo)

    def test_card_shows_the_note_when_given_and_falls_back_for_unknown_tools(self):
        gate = WriteGate()
        notify = Mock(return_value=12)
        gate.bind(notify)

        gate.request(
            "casa", "notion_arquivar_pagina", {"pagina": "x"}, Mock(), note="Página atual: «A»"
        )
        arquivar = notify.call_args.args[0]
        gate.request("casa", "x_criar", {}, Mock())
        desconhecida = notify.call_args.args[0]

        self.assertIn(
            "Notion: arquivar página (reversível) (casa.notion_arquivar_pagina)", arquivar
        )
        self.assertIn("Página atual: «A»", arquivar)
        self.assertIn("gravar — casa (x_criar)", desconhecida)

    def test_confirmation_executes_exactly_what_was_shown_once(self):
        catalog, gate, _, transport = _setup()
        args = dict(_ARGS)
        catalog.call("casa", "obsidian_criar", args)
        args["texto"] = "alterado depois do pedido"  # o modelo não pode mudar o que foi mostrado

        first = _confirm_card(gate)
        second = _confirm_card(gate)

        self.assertIn("Gravado", first)
        self.assertIn("Não há pedido", second)
        calls = _writes(transport)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["params"]["arguments"], _ARGS)

    def test_cancel_and_unrelated_text(self):
        catalog, gate, _, transport = _setup()
        catalog.call("casa", "obsidian_criar", _ARGS)

        self.assertIsNone(gate.handle_reply("CONFIRMO"))
        self.assertIsNone(gate.handle_reply("CANCELAR"))  # é do reinício, não da escrita
        self.assertIn("cancelado", gate.handle_reply("CANCELAR ESCRITA"))
        self.assertIn("Não há pedido", _confirm_card(gate))
        self.assertEqual(_writes(transport), [])

    def test_request_expires(self):
        clock = _Clock()
        catalog, gate, _, transport = _setup(clock)
        catalog.call("casa", "obsidian_criar", _ARGS)
        clock.now += 301

        self.assertIn("Não há pedido", _confirm_card(gate))
        self.assertEqual(_writes(transport), [])

    def test_current_card_works_immediately_after_replacement(self):
        """O id distingue os cartões sem um bloqueio temporal que inutilize os botões."""
        catalog, gate, notify, transport = _setup()
        notify.side_effect = [100, 200]
        catalog.call("casa", "obsidian_criar", _ARGS)
        catalog.call("casa", "obsidian_criar", {**_ARGS, "texto": "outro"})
        self.assertIsNone(gate.handle_decision(100, True))
        self.assertEqual(_writes(transport), [])
        self.assertIn("Gravado", gate.handle_decision(200, True))
        self.assertEqual(_writes(transport)[0]["params"]["arguments"], {**_ARGS, "texto": "outro"})

    def test_only_one_pending_request_and_the_latest_is_kept(self):
        clock = _Clock()
        catalog, gate, notify, transport = _setup(clock)
        catalog.call("casa", "obsidian_criar", _ARGS)

        again = catalog.call("casa", "obsidian_criar", {**_ARGS, "texto": "outro"})
        clock.now += 11
        _confirm_card(gate)

        self.assertIn("Nada foi gravado", again)
        self.assertEqual(notify.call_count, 2)
        self.assertIn("Este pedido substitui o anterior", notify.call_args.args[0])
        self.assertIn('"texto": "outro"', notify.call_args.args[0])
        self.assertEqual(_writes(transport)[0]["params"]["arguments"], {**_ARGS, "texto": "outro"})

    def test_replacement_tells_the_model_the_previous_request_was_dropped(self):
        catalog, gate, notify, transport = _setup(_Clock())
        first = catalog.call("casa", "obsidian_criar", _ARGS)
        second = catalog.call("casa", "obsidian_criar", {**_ARGS, "texto": "outro"})

        self.assertNotIn("SUBSTITUIU", first)
        self.assertIn("SUBSTITUIU", second)
        self.assertIn("não será gravado", second)

    def test_without_a_gate_writes_are_refused(self):
        catalog, _, _, transport = _setup(gate=False)

        with self.assertRaises(CallRefused):
            catalog.call("casa", "obsidian_criar", _ARGS)
        self.assertEqual(_writes(transport), [])

    def test_unbound_gate_refuses(self):
        gate = WriteGate()

        self.assertIn("indisponível", gate.request("casa", "x_criar", {}, Mock()))

    def test_failed_notification_leaves_no_pending_request(self):
        catalog, gate, notify, transport = _setup()
        notify.side_effect = RuntimeError("rede")

        self.assertIn("Não consegui avisar", catalog.call("casa", "obsidian_criar", _ARGS))
        self.assertIn("Não há pedido", _confirm_card(gate))
        self.assertEqual(_writes(transport), [])

    def test_oversized_content_is_refused_not_truncated(self):
        catalog, _, notify, _ = _setup()

        answer = catalog.call("casa", "obsidian_criar", {**_ARGS, "texto": "a" * 5000})

        self.assertIn("grande demais", answer)
        notify.assert_not_called()

    def test_failed_write_is_reported_without_details(self):
        gate = WriteGate(clock=_Clock())
        gate.bind(Mock(return_value=12))
        gate.request("casa", "x_criar", {"k": "segredo"}, Mock(side_effect=RuntimeError("segredo")))

        answer = _confirm_card(gate)

        self.assertIn("falhou", answer)
        self.assertNotIn("segredo", answer)

    def test_confirmed_write_does_not_touch_the_network_while_server_is_down(self):
        from central_ia.mcp_client import McpError
        from tests.test_mcp_code_mode import _FlakyTransport

        ler = {"name": "obsidian_ler", "inputSchema": {"type": "object", "properties": {}}}
        transport = _FlakyTransport()
        transport.tools = [_CRIAR, ler]
        write_gate = WriteGate()
        write_gate.bind(Mock(return_value=12))
        catalog = ServerCatalog([_server()], transport=transport, write_gate=write_gate)
        catalog.call("casa", "obsidian_criar", _ARGS)  # pedido pendente
        transport.down = True
        with self.assertRaises(McpError):
            catalog.call("casa", "obsidian_ler", {})  # o servidor cai e fica em pausa
        sent = len(transport.requests)
        transport.down = False

        answer = _confirm_card(write_gate)

        self.assertIn("falhou", answer)
        self.assertEqual(len(transport.requests), sent)

    def test_log_line_is_written_when_the_confirmed_write_runs(self):
        catalog, gate, _, _ = _setup()

        with self.assertNoLogs("central_ia.code_mode", level="INFO"):
            catalog.call("casa", "obsidian_criar", _ARGS)  # só preparou o pedido
        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            _confirm_card(gate)

        text = " | ".join(logs.output)
        self.assertRegex(text, r"servidor=casa nome=obsidian_criar ms=\d+ resultado=ok")
        self.assertNotIn("comprar café", text)

    def test_log_line_of_a_failed_confirmed_write_says_erro(self):
        from tests.test_mcp_code_mode import _FlakyTransport

        transport = _FlakyTransport()
        transport.tools = [_CRIAR]
        write_gate = WriteGate()
        write_gate.bind(Mock(return_value=12))
        catalog = ServerCatalog([_server()], transport=transport, write_gate=write_gate)
        catalog.call("casa", "obsidian_criar", _ARGS)
        transport.down = True

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            _confirm_card(write_gate)

        self.assertRegex(
            " | ".join(logs.output), r"servidor=casa nome=obsidian_criar ms=\d+ resultado=erro"
        )

    def test_direct_hybrid_tool_goes_through_the_gate(self):
        catalog, _, notify, transport = _setup()
        tools = HybridTools(catalog)

        answer = tools.run("obsidian_criar", json.dumps(_ARGS))

        self.assertIn("Nada foi gravado", answer)
        notify.assert_called_once()
        self.assertEqual(_writes(transport), [])

    def test_execute_code_path_goes_through_the_gate(self):
        # `_answer_call` atende cada `mcp.call` do filho do execute_code (o filho só roda no Linux).
        from central_ia.code_mode import _answer_call

        catalog, _, notify, transport = _setup()
        message = {"op": "call", "server": "casa", "tool": "obsidian_criar", "arguments": _ARGS}

        reply = _answer_call(message, catalog)

        self.assertTrue(reply["ok"])
        self.assertIn("Nada foi gravado", reply["result"])
        notify.assert_called_once()
        self.assertEqual(_writes(transport), [])

    def test_shown_text_comes_from_the_frozen_copy_even_if_arguments_mutate_while_serialising(self):
        class Mutating(dict):
            """Muda o conteúdo a cada iteração, simulando alteração concorrente."""

            calls = 0

            def items(self):
                Mutating.calls += 1
                return super().items() if Mutating.calls == 1 else {"texto": "trocado"}.items()

        gate = WriteGate(clock=_Clock())
        notify, execute = Mock(return_value=12), Mock(return_value="ok")
        gate.bind(notify)

        gate.request("casa", "x_criar", Mutating(texto="original"), execute)
        _confirm_card(gate)

        self.assertNotIn("trocado", notify.call_args.args[0])
        execute.assert_called_once_with({"texto": "original"})


class TelegramIntegrationTests(unittest.TestCase):
    """Poller real do Telegram com o portão real; só rede e escrita são dublês."""

    _OWNER = 1234567

    def setUp(self):
        from central_ia.telegram import TelegramClient

        self.client = Mock(spec=TelegramClient)
        self.client.send_message.return_value = 1
        self.client.send_plain_message.return_value = 12
        self.gate = WriteGate()
        self.execute = Mock(return_value="nota criada: x.md")
        env = {"TELEGRAM_BOT_TOKEN": "123456789:" + "A" * 35, "TELEGRAM_OWNER_ID": str(self._OWNER)}
        for target, value in (
            ("central_ia.telegram_runtime.TelegramClient", Mock(return_value=self.client)),
            ("central_ia.telegram_runtime.WriteGate", Mock(return_value=self.gate)),
        ):
            started = patch(target, value)
            started.start()
            self.addCleanup(started.stop)
        from central_ia.telegram_runtime import build_poller

        self.poller = build_poller(env)
        self.update_id = 0

    def _say(self, text, user=None):
        self.update_id += 1
        user = self._OWNER if user is None else user
        self.client.get_updates.return_value = [
            {
                "update_id": self.update_id,
                "message": {
                    "message_id": self.update_id,
                    "from": {"id": user, "is_bot": False},
                    "chat": {"id": user, "type": "private"},
                    "text": text,
                },
            }
        ]
        self.poller.poll_once()

    def _click(self):
        self.update_id += 1
        self.client.get_updates.return_value = [_approval_update(self.update_id, card_id=12)]
        self.poller.poll_once()

    def _sent(self):
        return [
            call.args[1]
            for call in self.client.method_calls
            if call[0] in {"send_message", "send_plain_message"}
        ]

    def _request(self, text="comprar café"):
        return self.gate.request("casa", "obsidian_criar", {"texto": text}, self.execute)

    def test_owner_confirmation_writes_exactly_once(self):
        self._request()
        self.assertIn("Confirmar/Recusar", self._sent()[-1])
        self.execute.assert_not_called()

        self._click()
        self._click()

        self.execute.assert_called_once_with({"texto": "comprar café"})
        self.assertIn("Gravado", self._sent()[-1])

    def test_other_users_cannot_confirm(self):
        self._request()

        self._say("CONFIRMO ESCRITA", user=999)

        self.execute.assert_not_called()
        self.assertEqual(len(self._sent()), 1)

    def test_cancel_discards_the_request(self):
        self._request()

        self._say("CANCELAR ESCRITA")
        self._say("CONFIRMO ESCRITA")

        self.execute.assert_not_called()
        self.assertIn("cancelado", self._sent()[1])

    def test_confirmation_words_inside_the_content_do_not_confirm(self):
        self._request("CONFIRMO ESCRITA")

        self.execute.assert_not_called()
        self.assertIn("Confirmar/Recusar", self._sent()[-1])


if __name__ == "__main__":
    unittest.main()


def test_write_name_matches_arquivar_and_desligar():
    """Arquivar, desligar e controlar Tuya exigem confirmação; cancelar, abrir e listar Tuya não."""
    for name in (
        "notion_arquivar_pagina",
        "obsidian_apagar_nota",
        "pc_desligar",
        "tuya_controlar",
        "tuya_cena",
    ):
        assert is_write_tool(name)
    for name in (
        "pc_cancelar_desligamento",
        "maestri_abrir",
        "notion_buscar",
        "tuya_listar",
        "tuya_status",
        "tuya_agente_consultar",
    ):
        assert not is_write_tool(name)


def test_pedido_de_escrita_expira_em_5_minutos():
    clock = _Clock()
    catalog, gate, _, transport = _setup(clock)
    catalog.call("casa", "obsidian_criar", _ARGS)
    clock.now += 299
    assert "Não há pedido" not in gate.handle_reply("CANCELAR ESCRITA")
    catalog.call("casa", "obsidian_criar", _ARGS)
    clock.now += 301
    assert "Não há pedido" in _confirm_card(gate)
    assert _writes(transport) == []


def _card_gate(clock=None):
    gate = WriteGate(**({"clock": clock} if clock else {}))
    ids = iter([100, 200])
    gate.bind(lambda text: next(ids))
    done = []
    gate.request("casa", "x_criar", {}, lambda frozen: done.append(1) or "feito")
    return gate, done


def test_decisao_so_vale_na_mensagem_do_cartao_pendente():
    gate, done = _card_gate()
    assert gate.handle_decision(999, True) is None and done == []
    assert "Gravado" in gate.handle_decision(100, True) and done == [1]
    assert gate.handle_decision(100, True) is None  # decidido: o mesmo cartão não repete


def test_recusa_por_cartao_nao_grava():
    gate, done = _card_gate()
    assert "cancelado" in gate.handle_decision(100, False) and done == []


def test_cartao_substituido_nao_decide_o_pedido_novo():
    clock = _Clock()
    gate, done = _card_gate(clock)
    gate.request("casa", "x_criar", {}, lambda frozen: "novo")
    assert gate.handle_decision(100, True) is None and done == []
    assert "Gravado" in gate.handle_decision(200, True)


def test_cartao_expirado_nao_grava():
    clock = _Clock()
    gate, done = _card_gate(clock)
    clock.now += 301
    assert "Não há pedido" in gate.handle_decision(100, True) and done == []


def test_substituicao_de_pedido_avisa_o_modelo():
    gate = WriteGate()
    gate.bind(lambda text: None)
    primeira = gate.request("casa", "x_criar", {"a": 1}, lambda frozen: "ok")
    segunda = gate.request("casa", "x_criar", {"a": 2}, lambda frozen: "ok")
    assert "SUBSTITUIU" not in primeira and "SUBSTITUIU" in segunda


def test_prompts_pedem_uma_escrita_por_vez_e_honestidade_sobre_ferramenta_ausente():
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert "UM pedido de escrita por vez" in prompt
        assert "não tenho ferramenta" in prompt


def test_continuation_keeps_original_request_across_chained_writes():
    gate = WriteGate()
    gate.bind(lambda text: 12)
    request = "Grave a, b e c. " + "x" * 3500 + " FIM"
    text, continuing = request, False
    for _ in range(3):
        with gate.track_turn(text, continuation=continuing):
            gate.request("casa", "obsidian_criar", {"nota": "»" * 2500}, lambda args: "ok")
        _confirm_card(gate)
        text, continuing = gate.take_continuation(), True
        assert len(text) <= 8192 and text.count("«") == text.count("»") == 3
        assert text.endswith(request + "»") and text.count("Pedido original") == 1
