"""Rotas da ponte e BridgeClient contra Wire TLS falso, sem serviços reais."""

import http.client
import json

from tests.test_agent_bridge import TOKEN, server


def test_bridge_wire_authentication_and_all_actions(policy, tmp_path):
    from central_ia.bridge_client import BridgeClient

    sessions, _, _, _, seen = policy
    with server(tmp_path, lambda *_: None, sessions=sessions) as url:
        client = BridgeClient(url, TOKEN)
        assert "Seguro" in client.sessions()["text"]
        assert "Resposta" in client.session("read", "Seguro")["text"]
        target = client.session("inspect", "Seguro")["target"]
        assert "concluída" in client.session("send", "Seguro", "Texto", expected=target)["text"]
        assert "nada foi recusado" in client.session("reject", "Seguro")["text"]
        assert "concluída" in client.session("kill", "Seguro", expected=target)["text"]
        assert "remota indisponível" in client.session("approve", "Seguro")["text"]
        assert "indisponível" in client.get_usage()["sessions"]
        count = len(seen)
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=3)
        connection.request("POST", "/v1/sessions", b"{}")
        assert connection.getresponse().status == 401
        connection.close()
        assert len(seen) == count


def test_bridge_missing_wire_and_invalid_session_payload(tmp_path):
    from central_ia.bridge_client import BridgeClient

    with server(tmp_path, lambda *_: None) as url:
        assert BridgeClient(url, TOKEN).sessions()["text"] == "Wire do Maestri desligado"
        for payload in (
            {"action": "shell"},
            {"action": "send", "name": 7},
            {"action": "send", "text": "x" * 2001},
        ):
            connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=3)
            connection.request(
                "POST", "/v1/sessions", json.dumps(payload), {"Authorization": f"Bearer {TOKEN}"}
            )
            assert connection.getresponse().status == 400
            connection.close()


def test_bad_wire_config_does_not_disable_f2_usage(tmp_path):
    from unittest.mock import Mock
    from central_ia.bridge_client import BridgeClient
    from central_ia.maestri_wire import WireError

    sessions = Mock()
    sessions.handle.side_effect = WireError("configuração inválida")
    with server(tmp_path, lambda *_: None, sessions=sessions) as url:
        usage = BridgeClient(url, TOKEN).get_usage()
        assert isinstance(usage["periods"], dict)
        assert usage["sessions"] == "Tokens sessões Wire: indisponível."
