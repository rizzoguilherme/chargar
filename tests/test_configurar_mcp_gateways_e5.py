"""Provisionamento sintético: credenciais privadas, idempotência e config preservada."""

import json
import secrets

import pytest

from scripts.configurar_mcp_gateways_e5 import configure


def test_configure_preserves_existing_and_tokens(tmp_path):
    folder = tmp_path / ".env"
    folder.mkdir()
    config = folder / "mcp-servers.json"
    original = b'[{"name":"other","extra":true}]'
    config.write_bytes(original)
    key = secrets.token_urlsafe(32)
    entries = [
        {"name": name, "token_file": f"/private/{name}.key"} for name in ("headroom", "brave")
    ]
    configure(tmp_path, entries, key)
    assert json.loads(config.read_text())[0] == {"name": "other", "extra": True}
    assert (folder / "brave.key").read_text().strip() == key
    assert next(folder.glob("mcp-servers.json.bak-*")).read_bytes() == original
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    configure(tmp_path, entries, key)
    assert before == {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    assert key not in config.read_text() + (folder / "brave-budget.env").read_text()


@pytest.mark.parametrize("content", ["broken", "{}", '[{"name":"brave","url":"other"}]'])
def test_invalid_or_conflicting_config_unchanged(tmp_path, content):
    folder = tmp_path / ".env"
    folder.mkdir()
    config = folder / "mcp-servers.json"
    config.write_text(content)
    with pytest.raises(ValueError):
        configure(tmp_path, [{"name": "brave", "url": "expected"}], secrets.token_urlsafe(32))
    assert config.read_text() == content
    assert list(folder.iterdir()) == [config]


def test_invalid_secret_leaves_no_files(tmp_path):
    with pytest.raises(ValueError):
        configure(tmp_path, [], "invalid\nkey")
    assert not list(tmp_path.iterdir())
