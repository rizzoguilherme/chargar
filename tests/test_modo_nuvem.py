"""Roteamento opt-in sem rede nem execução repetida de ferramentas."""

import json
from unittest.mock import Mock

import pytest

from central_ia.agent_chat import ChatConfig, ChatError
from central_ia.modo_nuvem import CloudChatClient


def client(online, responses):
    opener = Mock(side_effect=responses)
    notify = Mock()
    chat = CloudChatClient(
        ChatConfig("http://localhost:20128", "synthetic-key-only", "mcp-codemode"),
        is_online=online,
        notify=notify,
        opener=opener,
    )
    return chat, opener, notify


def response():
    result = Mock(status=200)
    result.read.return_value = json.dumps(
        {"model": "synthetic", "choices": [{"message": {"content": "ok"}}]}
    ).encode()
    return result


def event(delta=None, **extra):
    payload = {"choices": [{"index": 0, "delta": delta or {}}], **extra}
    return b"data: " + json.dumps(payload).encode() + b"\n\n"


class StreamResponse:
    status = 200

    def __init__(self, chunks=None, clock=None):
        self.chunks = iter(
            chunks
            if chunks is not None
            else [
                (1, event({"content": "ok"}, model="synthetic")),
                (2, b"data: [DONE]\n\n"),
            ]
        )
        self.clock = clock
        self.closed = False

    def read1(self, limit):
        elapsed, data = next(self.chunks, (0, b""))
        if self.clock is not None and elapsed:
            self.clock[0] = elapsed
        return data

    def close(self):
        self.closed = True


def models(opener):
    return [json.loads(c.args[0].data)["model"] for c in opener.call_args_list]


def test_tool_calls_without_index_stay_local():
    calls = [
        {"id": "call-a", "type": "function", "function": {"name": "ler", "arguments": "{}"}},
        {"id": "call-b", "type": "function", "function": {"name": "buscar", "arguments": "{}"}},
    ]
    local = StreamResponse([(1, event({"tool_calls": calls})), (2, b"data: [DONE]\n\n")])
    chat, opener, notify = client(lambda: True, [local, response()])
    assert chat.complete_message([])["tool_calls"] == calls
    assert models(opener) == ["mcp-codemode"]
    notify.assert_not_called()


@pytest.mark.parametrize("ending", [b"", b"\n", b"\r\n"])
def test_done_without_final_blank_line_stays_local(ending):
    local = StreamResponse([(1, event({"content": "local"})), (2, b"data: [DONE]" + ending)])
    chat, opener, notify = client(lambda: True, [local, response()])
    assert chat.complete([]) == "local"
    assert models(opener) == ["mcp-codemode"]
    assert local.closed
    notify.assert_not_called()


def test_offline_cloud_and_recovery_notice_only_once():
    online = Mock(side_effect=[False, False, True])
    chat, opener, notify = client(online, [response(), response(), StreamResponse()])
    for _ in range(3):
        assert chat.complete([{"role": "user", "content": "oi"}]) == "ok"
    assert models(opener) == ["mcp-codemode-nuvem", "mcp-codemode-nuvem", "mcp-codemode"]
    notify.assert_called_once()


@pytest.mark.parametrize("first", [60.01, 75])
def test_first_token_after_deadline_switches_to_cloud_and_closes_local(monkeypatch, first):
    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    local = StreamResponse(
        [(1, event({"role": "assistant"})), (first, event({"content": "late"}))], clock
    )
    chat, opener, notify = client(lambda: True, [local, response()])
    assert chat.complete([]) == "ok"
    assert models(opener) == ["mcp-codemode", "mcp-codemode-nuvem"]
    assert local.closed
    notify.assert_called_once()


def test_first_token_after_20_seconds_stays_local(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    local = StreamResponse([(20, event({"content": "local"})), (20.1, b"data: [DONE]\n\n")], clock)

    chat, opener, notify = client(lambda: True, [local])
    assert chat.complete([]) == "local"
    assert models(opener) == ["mcp-codemode"]
    assert local.closed
    notify.assert_not_called()


def test_slow_response_with_early_token_stays_local(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    local = StreamResponse(
        [
            (14.9, event({"content": "resposta "})),
            (58, event({"content": "lenta"}, model="gemma-test")),
            (59, b"data: [DONE]\n\n"),
        ],
        clock,
    )
    chat, opener, notify = client(lambda: True, [local])
    assert chat.complete([]) == "resposta lenta"
    assert chat.last_model == "gemma-test"
    assert json.loads(opener.call_args.args[0].data)["stream"] is True
    assert local.closed
    notify.assert_not_called()


def test_total_deadline_even_when_tokens_keep_arriving(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    local = StreamResponse([(1, event({"content": "a"})), (60.01, event({"content": "b"}))], clock)
    chat, opener, notify = client(lambda: True, [local, response()])
    assert chat.complete([]) == "ok"
    assert models(opener) == ["mcp-codemode", "mcp-codemode-nuvem"]
    assert local.closed


def test_fragmented_text_and_multiple_tool_calls_are_buffered(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    first = event(
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call-",
                    "type": "function",
                    "function": {"name": "ler_", "arguments": '{"ar'},
                }
            ]
        }
    )
    second = event(
        {
            "content": "olá ",
            "tool_calls": [
                {"index": 1, "id": "call-b", "function": {"name": "buscar", "arguments": "{}"}},
                {
                    "index": 0,
                    "id": "a",
                    "function": {"name": "nota", "arguments": 'quivo":"a.md"}'},
                },
            ],
        }
    )
    last = event(
        {"content": "mundo"},
        model="gemma-test",
        usage={"prompt_tokens": 30, "completion_tokens": 7},
    )
    local = StreamResponse(
        [
            (2, first[:13]),
            (3, first[13:] + second[:29]),
            (20, second[29:] + last),
            (25, b"data: [DONE]\n\n"),
        ],
        clock,
    )
    chat, opener, notify = client(lambda: True, [local])
    message = chat.complete_message([])
    assert message["content"] == "olá mundo"
    assert message["tool_calls"] == [
        {
            "id": "call-a",
            "type": "function",
            "function": {"name": "ler_nota", "arguments": '{"arquivo":"a.md"}'},
        },
        {"id": "call-b", "type": "function", "function": {"name": "buscar", "arguments": "{}"}},
    ]
    assert chat.last_usage == {"prompt_tokens": 30, "completion_tokens": 7}
    notify.assert_not_called()


def test_timeout_retries_only_model_with_same_tool_results_and_notice_first(monkeypatch):
    from central_ia.agent_chat import Conversation

    clock = [0.0]
    monkeypatch.setattr("central_ia.modo_nuvem.time.monotonic", lambda: clock[0])
    first = StreamResponse(
        [
            (
                1,
                event(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-a",
                                "function": {"name": "ler", "arguments": "{}"},
                            }
                        ]
                    }
                ),
            ),
            (2, b"data: [DONE]\n\n"),
        ],
        clock,
    )
    late = StreamResponse([(20, event({"content": "atrasado"}))], clock)
    chat, opener, notify = client(lambda: True, [])
    responses = iter([first, late, response()])

    def open_checked(request, timeout):
        if json.loads(request.data)["model"] == "mcp-codemode-nuvem":
            assert notify.called
        return next(responses)

    opener.side_effect = open_checked
    tools = Mock()
    tools.definitions.return_value = [{"type": "function", "function": {"name": "ler"}}]
    tools.run.return_value = "resultado da ferramenta ja executada"
    conversation = Conversation(chat, tools=tools)
    assert conversation.reply("Leia a nota sintética") == "ok"
    tools.run.assert_called_once_with("ler", "{}")
    local_payload = json.loads(opener.call_args_list[1].args[0].data)
    cloud_payload = json.loads(opener.call_args_list[2].args[0].data)
    assert local_payload["messages"] == cloud_payload["messages"]
    assert local_payload["stream"] is True and cloud_payload["stream"] is False


@pytest.mark.parametrize(
    "body",
    [
        b"data: not-json\n\n",
        event(
            {
                "tool_calls": [
                    {"index": 0, "id": "partial", "function": {"name": "ler", "arguments": "{"}}
                ]
            }
        ),
        b"data: [DONE]\n\n",
    ],
)
def test_incomplete_or_invalid_stream_never_returns_partial_calls(body):
    local = StreamResponse([(1, body)])
    chat, opener, notify = client(lambda: True, [local, response()])
    assert chat.complete_message([]) == {"content": "ok"}
    assert models(opener) == ["mcp-codemode", "mcp-codemode-nuvem"]
    assert local.closed


@pytest.mark.parametrize("status", [400, 401, 403, 429])
def test_error_status_inside_sse_does_not_switch(status):
    body = (
        b"data: "
        + json.dumps({"error": {"code": status, "message": "synthetic"}}).encode()
        + b"\n\n"
    )
    local = StreamResponse([(1, body)])
    chat, opener, notify = client(lambda: True, [local])
    with pytest.raises(ChatError) as error:
        chat.complete_message([])
    assert error.value.status == status
    notify.assert_not_called()
    assert models(opener) == ["mcp-codemode"]


@pytest.mark.parametrize("error", [OSError(), TimeoutError()])
def test_local_connection_failure_retries_only_completion(error):
    chat, opener, notify = client(lambda: True, [error, response()])
    chat.complete_message([{"role": "tool", "content": "resultado privado"}])
    assert models(opener) == ["mcp-codemode", "mcp-codemode-nuvem"]
    notify.assert_called_once()


@pytest.mark.parametrize("status", [400, 401, 403, 429])
def test_configuration_and_quota_errors_do_not_switch(status):
    bad = response()
    bad.status = status
    chat, opener, notify = client(lambda: True, [bad])
    with pytest.raises(ChatError):
        chat.complete_message([])
    assert models(opener) == ["mcp-codemode"]
    notify.assert_not_called()


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_local_backend_failure_uses_cloud(status):
    unavailable = response()
    unavailable.status = status
    chat, opener, notify = client(lambda: True, [unavailable, response()])
    assert chat.complete([]) == "ok"
    assert models(opener) == ["mcp-codemode", "mcp-codemode-nuvem"]
    notify.assert_called_once()


def test_failed_notice_does_not_send_private_data():
    chat, opener, notify = client(lambda: False, [response()])
    notify.side_effect = RuntimeError("synthetic")
    with pytest.raises(ChatError):
        chat.complete_message([])
    opener.assert_not_called()


@pytest.mark.parametrize("flag", [None, "0", "true", "1"])
def test_runtime_requires_explicit_profile_and_keeps_default_local(tmp_path, flag):
    from central_ia.telegram_runtime import _build_conversation

    key = tmp_path / "inference.key"
    key.write_text("synthetic-inference-key")
    env = {
        "OMNIROUTE_URL": "http://localhost:20128",
        "OMNIROUTE_KEY_FILE": str(key),
        "OMNIROUTE_MODEL": "mcp-codemode",
        "PC_CHECK_ADDR": "localhost:8700",
    }
    if flag is not None:
        env["CHARGAR_MODO_NUVEM"] = flag
    conversation = _build_conversation(env, notify=Mock())
    assert isinstance(conversation._client, CloudChatClient) is (flag == "1")
    env["OMNIROUTE_MODEL"] = "mcp-codemode-nuvem"
    if flag == "1":
        assert isinstance(_build_conversation(env, notify=Mock())._client, CloudChatClient)
    else:
        with pytest.raises(ChatError, match="CHARGAR_MODO_NUVEM"):
            _build_conversation(env)


def test_warm_hits_only_the_local_model_and_never_notifies():
    chat, opener, notify = client(lambda: True, [StreamResponse()])
    chat.warm([{"role": "user", "content": "."}], None)
    body = json.loads(opener.call_args.args[0].data)
    assert body["max_tokens"] == 1
    assert body["model"] == "mcp-codemode"
    notify.assert_not_called()


def test_warm_skips_when_pc_is_offline():
    chat, opener, notify = client(lambda: False, [])
    chat.warm([{"role": "user", "content": "."}], None)
    opener.assert_not_called()
    notify.assert_not_called()


def test_complete_message_aceita_max_tokens_e_tool_choice_do_agent_chat():
    """O agent_chat chama (mensagens, ferramentas, 700, "required") quando força a ferramenta ("abre o OpenBot")."""
    local = StreamResponse([(1, event({"content": "ok"})), (2, b"data: [DONE]\n\n")])
    chat, opener, _ = client(lambda: True, [local])
    chat.complete_message([], [{"type": "function"}], 700, "required")
    sent = json.loads(opener.call_args_list[0].args[0].data)
    assert sent["max_tokens"] == 700 and sent["tool_choice"] == "required"
