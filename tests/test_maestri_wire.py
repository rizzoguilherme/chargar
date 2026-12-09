"""Testes TLS Wire, sem serviço real."""

import pytest


def test_tls_pin_before_bearer_and_ip_only(fake_wire):
    from central_ia.maestri_wire import WireClient, WireError

    with fake_wire() as (port, pin, routes, seen):
        routes["GET", "/api/info"] = (200, {"protocolVersion": 1})
        client = WireClient("127.0.0.1", "a" * 64, pin, port=port)
        assert client.request("GET", "/api/info") == {"protocolVersion": 1}
        assert seen[0][2] == "Bearer " + "a" * 64
        with pytest.raises(WireError, match="certificado"):
            WireClient("127.0.0.1", "a" * 64, "00" * 32, port=port).request("GET", "/api/info")
        assert len(seen) == 1  # nenhuma credencial no pin errado
        for host in ("localhost", "example.com", "127.0.0.1/path", "https://127.0.0.1"):
            with pytest.raises(ValueError):
                WireClient(host, "a" * 64, pin, port=port)


@pytest.mark.parametrize(
    "status,value",
    [
        (401, {}),
        (403, {}),
        (302, {}),
        (200, b"not-json"),
        (200, []),
        (200, b"x" * (1024 * 1024 + 1)),
    ],
    ids=["unauthorized", "forbidden", "redirect", "not-json", "not-object", "oversized"],
)
def test_wire_errors_are_fixed_and_bounded(fake_wire, status, value):
    from central_ia.maestri_wire import WireClient, WireError

    with fake_wire() as (port, pin, routes, seen):
        routes["GET", "/api/info"] = (status, value)
        with pytest.raises(WireError) as caught:
            WireClient("127.0.0.1", "a" * 64, pin, port=port).request("GET", "/api/info")
        assert "a" * 64 not in str(caught.value)
        assert len(seen) == 1


def test_wire_missing_configuration_is_off(tmp_path, monkeypatch):
    from central_ia.maestri_wire import load_wire

    monkeypatch.chdir(tmp_path)  # sem o .env real do operador

    assert load_wire({}) is None
    assert load_wire({"MAESTRI_WIRE_HOST": "127.0.0.1"}) is None


def test_timeout_is_sanitized_and_connection_is_closed(monkeypatch):
    from unittest.mock import Mock
    from central_ia.maestri_wire import WireClient, WireError

    connection = Mock()
    connection.connect.side_effect = TimeoutError("private detail")
    monkeypatch.setattr(
        "central_ia.maestri_wire.http.client.HTTPSConnection", lambda *a, **k: connection
    )
    with pytest.raises(WireError, match="Wire do Maestri desligado"):
        WireClient("127.0.0.1", "a" * 64, "11" * 32).request("GET", "/api/info")
    connection.request.assert_not_called()
    connection.close.assert_called_once()
