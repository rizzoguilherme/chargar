"""Política de sessões contra Wire falso."""

import json
from datetime import UTC, datetime

import pytest

from tests.wire_fixtures import WS


def test_argv_accepts_exact_acceptedits_command():
    from central_ia.wire_sessions import _argv

    assert _argv("claude --permission-mode acceptEdits") == [
        "claude",
        "--permission-mode",
        "acceptEdits",
    ]


@pytest.mark.parametrize(
    "command",
    [
        "claude --permission-mode bypassPermissions",
        "claude --permission-mode acceptEdits --dangerously-skip-permissions",
        "claude --permission-mode acceptEdits --permission-mode bypassPermissions",
        "claude --permission-mode acceptedits",
        "claude --permission-mode acceptEdits && whoami",
    ],
)
def test_argv_refuses_bypass_and_variations(command):
    from central_ia.maestri_wire import WireError
    from central_ia.wire_sessions import _argv

    with pytest.raises(WireError):
        _argv(command)


def test_wire_requires_saved_acceptedits_to_match_local_allowlist(policy):
    from central_ia.maestri_wire import WireError

    sessions, settings, _, _, seen = policy
    command = "claude --permission-mode acceptEdits"
    settings["command"] = command
    with pytest.raises(WireError, match="argv não aprovado"):
        sessions.handle("inspect", "Seguro")
    sessions._commands.write_text(json.dumps({"Seguro": command}), encoding="utf-8")
    target = sessions.handle("inspect", "Seguro")["target"]
    sessions.handle("send", "Seguro", "Leia AGENTS.md", expected=target)
    assert [path.rsplit("/", 1)[-1] for method, path, *_ in seen if method == "POST"] == ["prompt"]


def test_read_send_reject_kill_and_approve_fails_closed(policy):
    sessions, _, _, _, seen = policy
    assert "idle" in sessions.handle("list")["text"]
    result = sessions.handle("read", "Seguro")
    assert result["text"].startswith("Claude · Seguro")
    assert "Resposta" in result["text"] and "não mostrar" not in result["text"]
    target = sessions.handle("inspect", "Seguro")["target"]
    sessions.handle("send", "Seguro", "Faça X", expected=target)
    assert "nada foi recusado" in sessions.handle("reject", "Seguro")["text"]
    sessions.handle("kill", "Seguro", expected=target)
    result = sessions.handle("approve", "Seguro")
    assert "aprovação remota indisponível" in result["text"]
    posts = [
        (path.rsplit("/", 1)[-1], json.loads(body))
        for method, path, _, body in seen
        if method == "POST"
    ]
    assert posts == [("prompt", {"text": "Faça X"}), ("kill", {})]


def test_reject_posts_only_when_a_permission_prompt_is_pending(policy):
    sessions, _, card, routes, seen = policy
    routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"] = [
        {"kind": "pendingPrompt", "terminal": card, "prompt": "Allow X?"}
    ]
    sessions.handle("reject", "Seguro")
    assert [path.rsplit("/", 1)[-1] for method, path, _, _ in seen if method == "POST"] == [
        "reject"
    ]


def test_reject_without_name_uses_the_only_pending_terminal(policy):
    sessions, _, card, routes, seen = policy
    assert "Nenhum pedido" in _error(sessions, "reject")
    routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"] = [
        {"kind": "pendingPrompt", "terminal": card, "prompt": "Allow X?"}
    ]
    sessions.handle("reject")
    assert [path.rsplit("/", 1)[-1] for method, path, _, _ in seen if method == "POST"] == [
        "reject"
    ]


def _error(sessions, action):
    from central_ia.maestri_wire import WireError

    try:
        sessions.handle(action)
    except WireError as error:
        return str(error)
    return ""


@pytest.mark.parametrize(
    "change", ["outside", "shell", "bypass", "yolo", "livre", "duplicate", "unknown", "changed"]
)
def test_policy_refuses_before_any_mutation(policy, tmp_path, change):
    from central_ia.maestri_wire import WireError

    sessions, settings, card, routes, seen = policy
    target = sessions.handle("inspect", "Seguro")["target"]
    name = "Seguro"
    if change == "outside":
        settings["workingDirectory"] = str(tmp_path)
    elif change in {"shell", "bypass", "yolo"}:
        settings["command"] = {
            "shell": "powershell -Command claude",
            "bypass": "claude --dangerously-skip-permissions",
            "yolo": "codex --yolo",
        }[change]
    elif change == "livre":
        routes["GET", "/api/agent-presets"] = (
            200,
            {"presets": [{"name": "Claude Livre", "command": "  " + settings["command"] + "  "}]},
        )
    elif change == "duplicate":
        routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"].append(
            {"kind": "terminal", "terminal": dict(card, id="3" * 32)}
        )
    elif change == "unknown":
        name = "Outro"
    else:
        card["id"] = "33333333-3333-3333-3333-333333333333"
        routes["GET", f"/api/terminals/{card['id']}/settings"] = (200, settings)
    with pytest.raises(WireError):
        sessions.handle("send", name, "não executar", expected=target)
    assert not any(method == "POST" for method, *_ in seen)


def test_guest_reads_but_cannot_write(policy):
    from central_ia.maestri_wire import WireError

    sessions, _, _, routes, seen = policy
    routes["GET", "/api/info"][1]["role"] = "guest"
    assert "Resposta" in sessions.handle("read", "Seguro")["text"]
    with pytest.raises(WireError):
        sessions.handle("send", "Seguro", "x")
    assert not any(method == "POST" for method, *_ in seen)


def test_workspace_forbidden_by_wire_is_skipped_but_other_errors_abort(policy):
    from central_ia.maestri_wire import WireError

    sessions, _, _, routes, _ = policy
    other = "22222222-2222-2222-2222-222222222222"
    routes["GET", "/api/workspaces"][1]["workspaces"].insert(0, {"id": other})
    routes["GET", f"/api/workspaces/{other}/feed"] = (403, {})
    assert "Resposta" in sessions.handle("read", "Seguro")["text"]
    routes["GET", f"/api/workspaces/{other}/feed"] = (500, {})
    with pytest.raises(WireError):
        sessions.handle("read", "Seguro")


@pytest.mark.parametrize("executable", [r"clau\de", "clau'de'", '"claude"', "claude\u00a0"])
def test_argv_cannot_use_posix_escaping_to_disguise_windows_executable(executable):
    from central_ia.maestri_wire import WireError
    from central_ia.wire_sessions import _argv

    with pytest.raises(WireError):
        _argv(executable + " --permission-mode default")


def test_model_value_cannot_be_another_cli_option():
    from central_ia.maestri_wire import WireError
    from central_ia.wire_sessions import _argv

    with pytest.raises(WireError):
        _argv("claude --permission-mode default --model --version")


def test_send_cannot_answer_known_permission_prompt(policy):
    from central_ia.maestri_wire import WireError

    sessions, _, card, routes, seen = policy
    target = sessions.handle("inspect", "Seguro")["target"]
    routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"] = [
        {"kind": "pendingPrompt", "terminal": card, "prompt": "Allow dangerous action?"}
    ]
    with pytest.raises(WireError):
        sessions.handle("send", "Seguro", "y", expected=target)
    assert not any(method == "POST" for method, *_ in seen)


@pytest.mark.parametrize("text", ["\x03whoami", "\x1b[13;2u", "ok\x00"])
def test_send_refuses_terminal_control_characters(policy, text):
    from central_ia.maestri_wire import WireError

    sessions, _, _, _, seen = policy
    target = sessions.handle("inspect", "Seguro")["target"]
    with pytest.raises(WireError):
        sessions.handle("send", "Seguro", text, expected=target)
    assert not any(method == "POST" for method, *_ in seen)


@pytest.mark.parametrize("field,value", [("protocolVersion", 2), ("capabilities", [])])
def test_missing_wire_contract_refuses_before_actions(policy, field, value):
    from central_ia.maestri_wire import WireError

    sessions, _, _, routes, seen = policy
    routes["GET", "/api/info"][1][field] = value
    with pytest.raises(WireError):
        sessions.handle("send", "Seguro", "x", expected="a" * 64)
    assert [path for _, path, _, _ in seen] == ["/api/info"]


def test_directory_symlink_is_refused(policy, tmp_path):
    from central_ia.maestri_wire import WireError

    sessions, settings, _, _, seen = policy
    link = tmp_path / "alias"
    try:
        link.symlink_to(settings["workingDirectory"], target_is_directory=True)
    except OSError:
        pytest.skip("criação de symlink indisponível no Windows sem privilégio")
    settings["workingDirectory"] = str(link)
    with pytest.raises(WireError):
        sessions.handle("send", "Seguro", "x", expected="a" * 64)
    assert not any(method == "POST" for method, *_ in seen)


def test_off_never_connects_and_usage_is_not_invented(tmp_path):
    from central_ia.wire_sessions import WireSessions

    sessions = WireSessions(None)
    assert sessions.handle("list")["text"] == "Wire do Maestri desligado"
    assert sessions.handle("send", "Seguro", "x").get("refused") is True
    assert "indisponível" in sessions.handle("usage")["text"]


def test_usage_reads_only_bound_transcript(policy, tmp_path):
    sessions, _, _, _, _ = policy
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "timestamp": datetime.now(UTC).isoformat(),
                "message": {
                    "id": "m1",
                    "model": "claude-test",
                    "usage": {"input_tokens": 10, "output_tokens": 2},
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    sessions.transcripts = tmp_path / "transcripts.json"
    sessions.projects_root = tmp_path
    sessions.transcripts.write_text(json.dumps({"Seguro": str(transcript)}), encoding="utf-8")
    assert "12" in sessions.handle("usage")["text"]


@pytest.mark.parametrize(
    "kind,command,label",
    [
        ("claude", "claude --permission-mode default", "Claude"),
        ("codex", "codex --sandbox workspace-write --ask-for-approval on-request", "Codex"),
        ("antigravity", "agy --mode plan", "Antigravity"),
    ],
)
def test_headers_use_wire_type_and_optional_model_effort(policy, kind, command, label):
    sessions, settings, card, _, _ = policy
    card["agentType"] = kind
    settings.update(command=command, model="modelo-informado", effort="high")
    sessions._commands.write_text(json.dumps({"Seguro": command}), encoding="utf-8")
    assert sessions.handle("read", "Seguro")["text"].startswith(
        f"{label} · Seguro · model modelo-informado · effort high\n"
    )


def test_usage_deduplicates_messages_across_transcript_copies(policy, tmp_path):
    sessions, _, _, _, _ = policy
    row = json.dumps(
        {
            "type": "assistant",
            "timestamp": datetime.now(UTC).isoformat(),
            "message": {"id": "same", "usage": {"input_tokens": 10, "output_tokens": 2}},
        }
    )
    bindings = {}
    for name in ("Seguro", "Cópia"):
        path = tmp_path / (name + ".jsonl")
        path.write_text(row + "\n", encoding="utf-8")
        bindings[name] = str(path)
    sessions._names.write_text("Seguro\nCópia\n", encoding="utf-8")
    sessions.transcripts = tmp_path / "transcripts.json"
    sessions.projects_root = tmp_path
    sessions.transcripts.write_text(json.dumps(bindings), encoding="utf-8")
    assert "Hoje: 12\n" in sessions.handle("usage")["text"]


def test_reject_com_pedido_so_na_tela_explica_sem_postar(policy):
    """O Maestri mostra o pedido só na tela (terminal idle) e não expõe recusa: nada é enviado."""
    sessions, _, card, routes, seen = policy
    card["preview"] = [
        "Run shell command",
        "This command requires approval",
        "Do you want to proceed?",
        "❯ 1. Yes",
        "4. No",
    ]
    routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"] = [
        {"kind": "terminal", "terminal": card}
    ]
    assert "Do you want to proceed?" in sessions.handle("read", "Seguro")["text"]
    assert "/encerrar" in sessions.handle("reject", "Seguro")["text"]
    assert not [1 for method, *_ in seen if method == "POST"]


def test_preview_sem_opcoes_nao_conta_como_pedido(policy):
    sessions, _, card, routes, seen = policy
    card["preview"] = ["Do you want to proceed with the refactor? (resposta do agente)"]
    routes["GET", f"/api/workspaces/{WS}/feed"][1]["items"] = [
        {"kind": "terminal", "terminal": card}
    ]
    assert "nada foi recusado" in sessions.handle("reject", "Seguro")["text"]
