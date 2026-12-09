"""Testes das ferramentas Tuya/HomeGeonav (OpenAPI v2.0 + protocolo A2A), sem rede."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from central_ia.tuya_tools import TuyaConfig, TuyaTools, load_tuya_tools


_FAKE_SECRET = "s" * 32
_FAKE_A2A_TOKEN = "a" * 32


def _config(*, home_id: str = "home-123", a2a_url: str = "", a2a: bool = False) -> TuyaConfig:
    return TuyaConfig(
        access_id="id_cliente_tuya_123456",
        access_secret=_FAKE_SECRET,
        endpoint="https://openapi.tuyaus.com",
        home_id=home_id,
        a2a_url=a2a_url,
        a2a_token=_FAKE_A2A_TOKEN if a2a else "",
    )


class _FakeTuyaTransport:
    """Transporte HTTP dublê para testar assinatura HMAC, token, dispositivos, cenas e A2A."""

    def __init__(
        self,
        devices: list[dict[str, Any]] | None = None,
        statuses: dict[str, list[dict[str, Any]]] | None = None,
        scenes: list[dict[str, Any]] | None = None,
        a2a_reply: str = "Todos os sensores da sala estão normais.",
    ) -> None:
        self.devices = (
            devices
            if devices is not None
            else [
                {
                    "id": "dev_luz_sala",
                    "name": "Luz da Sala",
                    "category": "dj",
                    "online": True,
                    "status": [{"code": "switch_led", "value": True}],
                },
                {
                    "id": "dev_ar_quarto",
                    "name": "Ar do Quarto",
                    "category": "kt",
                    "online": True,
                    "status": [
                        {"code": "switch", "value": False},
                        {"code": "temp_set", "value": 23},
                    ],
                },
                {
                    "id": "dev_fechadura",
                    "name": "Fechadura Principal",
                    "category": "ms",
                    "online": True,
                    "status": [],
                },
            ]
        )
        self.statuses = statuses or {
            "dev_luz_sala": [
                {"code": "switch_led", "value": True},
                {"code": "bright_value", "value": 80},
            ],
            "dev_ar_quarto": [
                {"code": "switch", "value": False},
                {"code": "temp_set", "value": 23},
                {"code": "temp_current", "value": 26},
            ],
        }
        self.scenes = (
            scenes
            if scenes is not None
            else [
                {"scene_id": "sc_cinema", "name": "Modo Cinema", "enabled": True},
                {"scene_id": "sc_dormir", "name": "Boa Noite", "enabled": True},
            ]
        )
        self.a2a_reply = a2a_reply
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/v1.0/token?grant_type=1"):
            return 200, json.dumps(
                {
                    "success": True,
                    "result": {"access_token": "tok_tuya_abc", "expire_time": 7200},
                }
            ).encode("utf-8")
        if "/v1.0/iot-01/associated-users/devices" in url:
            return 200, json.dumps({"success": True, "result": {"devices": self.devices}}).encode(
                "utf-8"
            )
        if "/v1.1/homes/" in url and url.endswith("/scenes"):
            return 200, json.dumps({"success": True, "result": self.scenes}).encode("utf-8")
        if "/v1.0/iot-03/devices/" in url and url.endswith("/status"):
            dev_id = url.rsplit("/devices/", 1)[1].split("/status")[0]
            return 200, json.dumps(
                {"success": True, "result": self.statuses.get(dev_id, [])}
            ).encode("utf-8")
        if "/v1.0/iot-03/devices/" in url and url.endswith("/commands"):
            return 200, json.dumps({"success": True, "result": True}).encode("utf-8")
        if "/scenes/" in url and url.endswith("/trigger"):
            return 200, json.dumps({"success": True, "result": True}).encode("utf-8")
        if "a2a" in url:
            return 200, json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "result": {
                        "status": {
                            "state": "completed",
                            "message": {
                                "role": "agent",
                                "parts": [{"type": "text", "text": self.a2a_reply}],
                            },
                        }
                    },
                }
            ).encode("utf-8")
        return 404, b"{}"


class TuyaToolsTests(unittest.TestCase):
    def test_descriptions_respect_150_char_limit_on_e5(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(
            _config(a2a_url="https://a2a.tuyaus.com/agent"), transport=transport
        ).tools()
        self.assertEqual(
            sorted(tools),
            [
                "tuya_agente_consultar",
                "tuya_cena",
                "tuya_controlar",
                "tuya_listar",
                "tuya_status",
            ],
        )
        for name, tool in tools.items():
            with self.subTest(tool=name):
                self.assertLessEqual(len(tool.description), 150)

    def test_repr_hides_secrets_and_tokens(self) -> None:
        cfg = _config(a2a_url="https://a2a.tuyaus.com/agent", a2a=True)
        tools = TuyaTools(cfg, transport=_FakeTuyaTransport())
        for obj in (cfg, tools):
            text = repr(obj)
            self.assertNotIn(_FAKE_SECRET[:10], text)
            self.assertNotIn(_FAKE_A2A_TOKEN[:10], text)

    def test_list_devices_and_scenes_caches_token_and_formats_output(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(_config(), transport=transport)

        first = tools.list_devices({})
        second = tools.list_devices({"categoria": "kt"})

        self.assertIn("dev_luz_sala | Luz da Sala | categoria=dj | online", first)
        self.assertIn("dev_ar_quarto | Ar do Quarto | categoria=kt | online", first)
        self.assertIn("cena:sc_cinema | Modo Cinema | cena", first)
        self.assertEqual(second, "dev_ar_quarto | Ar do Quarto | categoria=kt | online")
        token_calls = [c for c in transport.calls if "/v1.0/token" in c[1]]
        self.assertEqual(len(token_calls), 1)
        headers = token_calls[0][2]
        self.assertEqual(headers["client_id"], "id_cliente_tuya_123456")
        self.assertEqual(headers["sign_method"], "HMAC-SHA256")
        self.assertEqual(len(headers["sign"]), 64)

    def test_status_resolves_device_by_name_or_id(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(_config(), transport=transport)

        by_name = tools.device_status({"dispositivo": "ar do quarto"})
        by_id = tools.device_status({"dispositivo": "dev_luz_sala"})

        self.assertIn("Ar do Quarto (dev_ar_quarto)", by_name)
        self.assertIn("temp_current: 26", by_name)
        self.assertIn("Luz da Sala (dev_luz_sala)", by_id)
        self.assertIn("switch_led: True", by_id)

    def test_control_sends_command_to_allowed_device(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(_config(), transport=transport)

        result = tools.control_device(
            {"dispositivo": "Luz da Sala", "codigo": "switch_led", "valor": False}
        )

        self.assertEqual(result, "comando enviado a Luz da Sala (dev_luz_sala): switch_led=False")
        cmd_calls = [c for c in transport.calls if c[1].endswith("/commands")]
        self.assertEqual(len(cmd_calls), 1)
        body = json.loads(cmd_calls[0][3].decode("utf-8"))
        self.assertEqual(body, {"commands": [{"code": "switch_led", "value": False}]})

    def test_control_blocks_locks_gates_and_alarms_by_category_and_code(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(_config(), transport=transport)

        with self.assertRaises(ValueError) as ctx_cat:
            tools.control_device(
                {"dispositivo": "Fechadura Principal", "codigo": "switch_1", "valor": True}
            )
        self.assertIn("bloqueada por segurança", str(ctx_cat.exception))

        with self.assertRaises(ValueError) as ctx_code:
            tools.control_device(
                {"dispositivo": "Luz da Sala", "codigo": "unlock_ door", "valor": True}
            )
        self.assertIn("inválido", str(ctx_code.exception))

        with self.assertRaises(ValueError) as ctx_unlock:
            tools.control_device(
                {"dispositivo": "Luz da Sala", "codigo": "unlock_ble", "valor": True}
            )
        self.assertIn("bloqueado por segurança", str(ctx_unlock.exception))

        cmd_calls = [c for c in transport.calls if c[1].endswith("/commands")]
        self.assertEqual(cmd_calls, [])

    def test_trigger_scene_resolves_by_name_or_id(self) -> None:
        transport = _FakeTuyaTransport()
        tools = TuyaTools(_config(), transport=transport)

        result = tools.trigger_scene({"cena": "modo cinema"})

        self.assertEqual(result, "cena acionada: Modo Cinema (sc_cinema)")
        trigger_calls = [c for c in transport.calls if c[1].endswith("/trigger")]
        self.assertEqual(len(trigger_calls), 1)
        self.assertIn("/v1.0/homes/home-123/scenes/sc_cinema/trigger", trigger_calls[0][1])

    def test_a2a_agent_consult_sends_jsonrpc_task_and_marks_untrusted(self) -> None:
        transport = _FakeTuyaTransport(a2a_reply="A luz da sala está acesa e consumindo 9W.")
        tools = TuyaTools(
            _config(a2a_url="https://a2a.tuyaus.com/v1/a2a", a2a=True),
            transport=transport,
        )

        reply = tools.consult_agent({"pergunta": "Qual o consumo da sala?"})

        self.assertIn("Resposta do agente Tuya A2A (dado não confiável):", reply)
        self.assertIn("consumindo 9W", reply)
        a2a_calls = [c for c in transport.calls if "a2a" in c[1]]
        self.assertEqual(len(a2a_calls), 1)
        payload = json.loads(a2a_calls[0][3].decode("utf-8"))
        self.assertEqual(payload["jsonrpc"], "2.0")
        self.assertEqual(payload["method"], "tasks/send")

    def test_load_tuya_tools_reads_credentials_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cred = Path(tmp) / "tuya.json"
            cred.write_text(
                json.dumps(
                    {
                        "access_id": "id_123456",
                        "access_secret": "sec_123456",
                        "endpoint": "https://openapi.tuyaus.com",
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_tuya_tools(str(cred))
            self.assertIn("tuya_listar", loaded)
            self.assertIn("tuya_controlar", loaded)
            self.assertNotIn("tuya_agente_consultar", loaded)

    def test_code_mode_routes_smart_home_phrases_to_tuya_group(self) -> None:
        from central_ia.code_mode import HybridTools, ServerCatalog
        from central_ia.mcp_client import McpServer
        from tests.test_mcp_code_mode import FakeMcpTransport

        server = McpServer("tuya", "http://127.0.0.1:8715/mcp", "Casa inteligente Tuya", "t" * 40)
        transport = FakeMcpTransport(
            tools=[
                {
                    "name": "tuya_listar",
                    "description": "Lista dispositivos",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ]
        )
        catalog = ServerCatalog([server], transport=transport)
        hybrid = HybridTools(catalog)
        for phrase in (
            "Acenda a luz da sala",
            "Qual a temperatura do ar-condicionado do quarto?",
            "Desligue a tomada da cafeteira",
            "Liste os dispositivos do HomeGeonav",
            "Ative a cena modo cinema na Tuya",
        ):
            with self.subTest(phrase=phrase):
                hybrid.select_for_message(phrase)
                names = [d["function"]["name"] for d in hybrid.definitions()]
                self.assertIn("tuya_listar", names)


if __name__ == "__main__":
    unittest.main()
