"""Regressões de corrupção, privacidade e concorrência do uso Claude."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

from central_ia.claude_usage_store import append_gemma_usage, append_usage, summarize, today_cost


def _row(**changes):
    return {
        "timestamp": datetime.now().astimezone().isoformat(),
        "model": "sonnet",
        "effort": "medium",
        "input": 1,
        "output": 2,
        "cache_creation": 0,
        "cache_read": 0,
        "cost_usd": 1.0,
        **changes,
    }


def test_corrupt_utf8_line_does_not_hide_valid_usage(tmp_path):
    path = tmp_path / "usage.jsonl"
    path.write_bytes(b"\xff\n" + json.dumps(_row()).encode() + b"\n")
    assert today_cost(path) == 1.0


def test_corrupt_oversized_json_integer_is_ignored(tmp_path):
    path = tmp_path / "usage.jsonl"
    path.write_text('{"input":' + "1" * 5000 + "}\n" + json.dumps(_row()) + "\n")
    assert today_cost(path) == 1.0


@pytest.mark.parametrize("cost", [-10, float("nan"), float("inf")])
def test_corrupt_cost_cannot_lower_or_poison_daily_spend(tmp_path, cost):
    path = tmp_path / "usage.jsonl"
    path.write_text(json.dumps(_row()) + "\n" + json.dumps(_row(cost_usd=cost)) + "\n")
    assert today_cost(path) == 1.0


@pytest.mark.parametrize("model", ["C:/private/request and response", "sonnet-private-text"])
def test_usage_model_cannot_leak_arbitrary_content(tmp_path, model):
    path = tmp_path / "usage.jsonl"
    path.write_text(json.dumps(_row(model=model)) + "\n")
    assert summarize(path)["today"] == {}


def test_append_after_truncated_line_preserves_new_usage(tmp_path):
    path = tmp_path / "usage.jsonl"
    path.write_bytes(b'{"timestamp":')
    append_usage(path, model="sonnet", effort="medium", usage=_row(), cost_usd=1.0)
    assert today_cost(path) == 1.0


def test_concurrent_appends_and_reads_preserve_every_call(tmp_path):
    path = tmp_path / "usage.jsonl"

    def record(_):
        append_usage(path, model="sonnet", effort="medium", usage=_row(), cost_usd=1.0)
        today_cost(path)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(record, range(80)))
    assert summarize(path)["today"]["sonnet"]["calls"] == 80
    assert today_cost(path) == 80.0


def test_video_claude_usage_is_tagged_and_gemma_prompt_completion_are_aggregated(tmp_path):
    path = tmp_path / "usage.jsonl"
    append_usage(
        path,
        model="sonnet",
        effort="medium",
        usage={"input": 3, "output": 2, "cache_creation": 1, "cache_read": 0},
        cost_usd=0.01,
        kind="video",
    )
    append_gemma_usage(path, prompt_tokens=7, completion_tokens=4)
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["kind"] == "video"
    assert lines[1]["model"] == "gemma" and lines[1]["cost_usd"] is None
    assert (lines[1]["prompt_tokens"], lines[1]["completion_tokens"]) == (7, 4)
    totals = summarize(path)["today"]
    assert totals["sonnet"]["input"] == 3 and totals["gemma"]["input"] == 7
    assert totals["gemma"]["output"] == 4 and totals["gemma"]["cost_usd"] == 0
