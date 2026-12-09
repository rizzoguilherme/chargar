"""Scripts de nuvem com HTTP, relógio e harness substituídos, sem rede."""

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from bench_nuvem import LimitedClient, run_benchmark, report, retry_delay  # noqa: E402
from central_ia.agent_chat import ChatError  # noqa: E402
from nuvem_common import DEFAULT_PROVIDERS, MODELS, combo_payload  # noqa: E402


def test_combo_is_separate_ordered_and_free_only():
    payload = combo_payload(["nvidia-ultra", "groq"])
    assert payload == {
        "name": "mcp-codemode-nuvem",
        "strategy": "priority",
        "models": [MODELS["nvidia-ultra"], MODELS["groq"]],
    }
    with pytest.raises(ValueError):
        combo_payload(["paid"])


def test_admin_key_only_in_header_never_error(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "create_cloud", Path(__file__).resolve().parents[1] / "scripts/criar-combo-nuvem.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    conn = Mock()
    conn.getresponse.return_value.status = 403
    monkeypatch.setattr(module.http.client, "HTTPConnection", Mock(return_value=conn))
    key = tmp_path / "key"
    key.write_text("synthetic-admin-key")
    with pytest.raises(ValueError) as error:
        module.create(["groq"], key)
    assert "synthetic-admin-key" not in str(error.value)
    assert conn.request.call_args.kwargs["headers"]["Authorization"] == "Bearer synthetic-admin-key"
    conn.close.assert_called_once()


def test_retry_after_seconds_and_date():
    assert retry_delay("120", now=0) == 120
    assert retry_delay("Thu, 01 Jan 1970 00:02:00 GMT", now=0) == 120
    assert retry_delay("invalid", now=0) == 60


def test_quota_pacing_and_retry_only_the_http_call():
    response = Mock(status=429)
    response.getheader.return_value = "120"
    ok = Mock(status=200)
    ok.read.return_value = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
    sleep = Mock()
    opener = Mock(side_effect=[response, ok])
    from central_ia.agent_chat import ChatConfig

    client = LimitedClient(
        ChatConfig("http://localhost", "synthetic-key", "test"),
        opener=opener,
        sleep=sleep,
        clock=lambda: 0,
    )
    assert client.complete([]) == "ok"
    assert 120 in [c.args[0] for c in sleep.call_args_list]
    assert client.rate_limits == 1


def test_17_scenarios_three_reps_and_error_report(tmp_path):
    execute = Mock(
        side_effect=lambda c, client, path: {
            "cenario": c.nome,
            "vereditos": {"ok": True},
            "segundos": 1,
        }
    )
    records = run_benchmark(Mock(), "synthetic", tmp_path / "r.jsonl", execute=execute)
    assert len(records) == execute.call_count == 51
    assert {r["rep"] for r in records} == {0, 1, 2}
    assert len({r["cenario"] for r in records}) == 17
    report(records, tmp_path / "report.md")
    assert "51/51" in (tmp_path / "report.md").read_text(encoding="utf-8")
    failed = run_benchmark(
        Mock(),
        "error",
        tmp_path / "failed.jsonl",
        execute=Mock(side_effect=ChatError("sensitive", status=429)),
    )
    assert len(failed) == 51 and all(r["status"] == 429 for r in failed)
    assert "sensitive" not in (tmp_path / "failed.jsonl").read_text()


def test_padrao_do_combo_segue_ordem_final():
    assert combo_payload(list(DEFAULT_PROVIDERS))["models"] == [
        "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
        "cerebras/gpt-oss-120b",
        "gemini/gemini-3.1-flash-lite",
        "groq/openai/gpt-oss-120b",
        "groq/qwen/qwen3.8-27b",
    ]


@pytest.mark.parametrize(
    "provider", ["cloudflare", "nvidia-lightning", "openrouter-ultra", "openrouter-free"]
)
def test_combo_recusa_candidatos_excluidos(provider):
    with pytest.raises(ValueError):
        combo_payload([provider])


def test_admin_usa_ordem_final_por_padrao(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "create_cloud", Path(__file__).resolve().parents[1] / "scripts/criar-combo-nuvem.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    create = Mock()
    monkeypatch.setattr(module, "create", create)
    monkeypatch.setenv("OMNIROUTE_ADMIN_KEY_FILE", "synthetic.key")
    monkeypatch.setattr(sys, "argv", ["criar-combo-nuvem.py", "--contas-gratuitas-verificadas"])
    module.main()
    assert create.call_args.args[0] == ["nvidia-ultra", "cerebras", "gemini", "groq", "groq-qwen"]
