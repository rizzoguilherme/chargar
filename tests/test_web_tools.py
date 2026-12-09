"""Testes da ferramenta de navegação (`web_ler`): proteção de URL e uso do navegador injetado."""

import unittest
from unittest.mock import Mock

import pytest

from central_ia.web_tools import WebTools, check_url
from central_ia.write_gate import is_write_tool


def _resolver(mapping: dict[str, list[str]]):
    return lambda host: mapping.get(host, ["93.184.216.34"])


class CheckUrlTests(unittest.TestCase):
    def test_accepts_public_http_and_https(self):
        for url in ("https://example.com/a?b=1", "http://example.com"):
            check_url(url, _resolver({}))

    def test_refuses_other_schemes_and_credentials(self):
        for url in (
            "file:///etc/passwd",
            "ftp://example.com",
            "javascript:alert(1)",
            "data:text/html,x",
            "https://user:senha@example.com",
            "https:///sem-host",
            "",
            7,
        ):
            with self.assertRaises(ValueError, msg=str(url)):
                check_url(url, _resolver({}))

    def test_refuses_private_loopback_linklocal_tailscale_and_metadata(self):
        for address in (
            "127.0.0.1",
            "10.0.0.5",
            "192.168.1.10",
            "172.16.0.1",
            "169.254.169.254",  # metadados da nuvem
            "100.64.0.1",  # CGNAT, faixa da Tailscale
            "100.101.2.3",
            "0.0.0.0",  # noqa: S104
            "::1",
            "fe80::1",
            "fd00::1",
            "::ffff:10.0.0.1",
        ):
            with self.assertRaises(ValueError, msg=address):
                check_url("https://alvo.example", _resolver({"alvo.example": [address]}))

    def test_refuses_when_any_resolved_address_is_internal(self):
        with self.assertRaises(ValueError):
            check_url("https://alvo.example", _resolver({"alvo.example": ["8.8.8.8", "10.0.0.1"]}))

    def test_refuses_literal_internal_ip_and_unresolvable_host(self):
        with self.assertRaises(ValueError):
            check_url("http://127.0.0.1:8700/mcp", _resolver({}))
        with self.assertRaises(ValueError):
            check_url("https://nao-existe.example", lambda host: [])


class WebToolsTests(unittest.TestCase):
    def test_read_returns_title_and_text_truncated(self):
        tools = WebTools(
            browse=lambda url: ("Título", "x" * 9000),
            resolver=_resolver({}),
            domains=frozenset({"example.com"}),
        )

        answer = tools.read({"url": "https://example.com"})

        self.assertIn("título: Título\n", answer)
        self.assertIn("NÃO CONFIÁVEL", answer)
        self.assertLessEqual(len(answer), 4000)

    def test_read_checks_the_url_before_browsing(self):
        called = []
        tools = WebTools(browse=lambda url: called.append(url) or ("", ""), resolver=_resolver({}))

        with self.assertRaises(ValueError):
            tools.read({"url": "http://127.0.0.1/"})
        self.assertEqual(called, [])

    def test_read_reports_empty_page(self):
        tools = WebTools(
            browse=lambda url: ("", ""), resolver=_resolver({}), domains=frozenset({"example.com"})
        )

        self.assertIn("(página vazia)", tools.read({"url": "https://example.com"}))

    def test_tool_is_read_only_and_warns_about_untrusted_content(self):
        tools = WebTools(browse=lambda url: ("", ""), resolver=_resolver({})).tools()

        self.assertEqual(set(tools), {"web_ler"})
        self.assertFalse(is_write_tool("web_ler"))
        self.assertIn("não confiável", tools["web_ler"].description)


if __name__ == "__main__":
    unittest.main()


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example",
        "https://example.com.evil.example",
        "https://sub.example.com",
        "https://example.com:8443",
        "https://u:p@example.com",
    ],
)
def test_allowlist_uses_exact_hosts_and_default_ports(url):
    browser = Mock()
    tools = WebTools(browse=browser, resolver=_resolver({}), domains=frozenset({"example.com"}))
    with pytest.raises(ValueError):
        tools.read({"url": url})
    browser.assert_not_called()


def test_missing_or_empty_allowlist_denies_all_and_loader_reads_operator_file(
    tmp_path, monkeypatch
):
    from central_ia.web_tools import load_web_tools

    monkeypatch.chdir(tmp_path)
    for present in (False, True):
        if present:
            (tmp_path / ".env").mkdir()
            (tmp_path / ".env/navegador-dominios.txt").write_text("# vazia\n", encoding="utf-8")
        tool = load_web_tools("1")["web_ler"]
        with pytest.raises(ValueError):
            tool.handler({"url": "https://example.com"})


def test_local_browser_is_blocked_after_private_read_but_does_not_taint_public_reads():
    from central_ia.code_mode import _RunState, _guarded_call, CallRefused

    catalog = Mock()
    catalog.is_cloud.return_value = False
    catalog.is_private_source.return_value = False
    catalog.call.return_value = "conteúdo público"
    state = _RunState()
    assert _guarded_call(catalog, "casa", "web_ler", {"url": "https://example.com"}, state)
    assert not state.read_private
    _guarded_call(catalog, "casa", "obsidian_ler", {}, state)
    catalog.call.reset_mock()
    with pytest.raises(CallRefused):
        _guarded_call(catalog, "casa", "web_ler", {"url": "https://example.com"}, state)
    catalog.call.assert_not_called()


@pytest.mark.parametrize("scheme,port", [("http", 80), ("https", 443)])
def test_fetch_pins_validated_ip_and_sends_no_cookies_or_credentials(monkeypatch, scheme, port):
    import time
    from central_ia.web_tools import _fetch_public

    resolver = Mock(side_effect=[["93.184.216.34"], ["127.0.0.1"]])
    sock = Mock()
    connect = Mock(return_value=sock)
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 200
    response.getheader.side_effect = lambda name, default="": {
        "Content-Type": "text/html; charset=utf-8",
        "Set-Cookie": "secret=x",
    }.get(name, default)
    response.read1.side_effect = [b"<p>publico</p>", b""]
    monkeypatch.setattr("central_ia.web_tools.socket.create_connection", connect)
    monkeypatch.setattr(
        "central_ia.web_tools.http.client.HTTPConnection", lambda *args, **kwargs: connection
    )
    monkeypatch.setattr(
        "central_ia.web_tools.http.client.HTTPSConnection", lambda *args, **kwargs: connection
    )
    context = Mock()
    context.wrap_socket.return_value = sock
    monkeypatch.setattr("central_ia.web_tools.ssl.create_default_context", lambda: context)
    status, headers, body = _fetch_public(
        f"{scheme}://example.com/a", resolver, frozenset({"example.com"}), time.monotonic() + 15
    )
    assert status == 200 and body == b"<p>publico</p>"
    assert headers == {"Content-Type": "text/html; charset=utf-8"}
    resolver.assert_called_once_with("example.com")
    assert connect.call_args.args[0] == ("93.184.216.34", port)
    assert connection.sock is sock
    assert connection.request.call_args.args[:2] == ("GET", "/a")
    assert set(connection.request.call_args.kwargs["headers"]) == {"Accept-Encoding"}
    connection.close.assert_called_once()
    if scheme == "https":
        context.wrap_socket.assert_called_once_with(sock, server_hostname="example.com")


@pytest.mark.parametrize("failure", ["redirect", "type", "oversize", "compressed"])
def test_fetch_refuses_redirects_outside_allowlist_and_unsafe_responses(monkeypatch, failure):
    import time
    from central_ia.web_tools import _fetch_public

    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 302 if failure == "redirect" else 200
    headers = {"Content-Type": "application/pdf" if failure == "type" else "text/html"}
    if failure == "redirect":
        headers["Location"] = "https://evil.example/"
    if failure == "compressed":
        headers["Content-Encoding"] = "gzip"
    response.getheader.side_effect = lambda name, default="": headers.get(name, default)
    response.read1.side_effect = [b"x" * 65536] * 33
    monkeypatch.setattr(
        "central_ia.web_tools.socket.create_connection", lambda *args, **kwargs: Mock()
    )
    monkeypatch.setattr(
        "central_ia.web_tools.http.client.HTTPConnection", lambda *args, **kwargs: connection
    )
    with pytest.raises(ValueError):
        _fetch_public(
            "http://example.com", _resolver({}), frozenset({"example.com"}), time.monotonic() + 15
        )
    connection.close.assert_called_once()


def test_real_chromium_does_not_run_scripts_or_load_frames_forms_and_resources(monkeypatch):
    pytest.importorskip("playwright.sync_api")
    from central_ia.web_tools import _browse_chromium, check_url

    requested = []
    html = b"""<html><head><title>Public</title></head><body>public text
    <script>document.body.innerHTML='SCRIPT EXECUTED'; fetch('/leak');</script>
    <iframe src="https://example.com/private"></iframe>
    <img src="https://evil.example/leak">
    <form method="POST" action="https://example.com/write"><input name="secret"></form>
    </body></html>"""

    def fetch(url, resolver, domains, deadline):
        check_url(url, resolver, domains)
        requested.append(url)
        return 200, {"Content-Type": "text/html"}, html

    monkeypatch.setattr("central_ia.web_tools._fetch_public", fetch)
    for _ in range(2):
        title, text = _browse_chromium(
            "https://example.com/", _resolver({}), frozenset({"example.com"})
        )
        assert title == "Public" and "public text" in text
        assert "SCRIPT EXECUTED" not in text
    assert requested == ["https://example.com/", "https://example.com/"]


def test_browser_errors_are_sanitized_at_tool_boundary():
    browser = Mock(side_effect=RuntimeError("segredo na URL"))
    tool = WebTools(browse=browser, resolver=_resolver({}), domains=frozenset({"example.com"}))
    with pytest.raises(ValueError) as error:
        tool.read({"url": "https://example.com"})
    assert "segredo" not in str(error.value)


@pytest.mark.parametrize("loop", [False, True])
def test_real_chromium_redirects_stay_in_pinned_fetch(monkeypatch, loop):
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import BrowserType, Error

    from central_ia.web_tools import _browse_chromium

    launch = BrowserType.launch
    requested = []

    def no_external_dns(browser_type, **kwargs):
        return launch(
            browser_type, **kwargs, args=["--host-resolver-rules=MAP example.com ~NOTFOUND"]
        )

    def fetch(url, resolver, domains, deadline):
        requested.append(url)
        if len(requested) == 1 or loop:
            return 302, {"Location": "https://example.com/next"}, b""
        return 200, {"Content-Type": "text/html"}, b"<title>OK</title><body>final</body>"

    monkeypatch.setattr(BrowserType, "launch", no_external_dns)
    monkeypatch.setattr("central_ia.web_tools._fetch_public", fetch)
    if loop:
        with pytest.raises(Error):
            _browse_chromium("https://example.com/", _resolver({}), frozenset({"example.com"}))
        assert len(requested) == 5
    else:
        title, text = _browse_chromium(
            "https://example.com/", _resolver({}), frozenset({"example.com"})
        )
        assert title == "OK" and text == "final"
        assert requested == ["https://example.com/", "https://example.com/next"]


def test_loader_accepts_only_explicit_operator_domains(tmp_path, monkeypatch):
    from central_ia.web_tools import load_web_tools

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").mkdir()
    (tmp_path / ".env/navegador-dominios.txt").write_text(
        "# docs\nDOCS.PYTHON.ORG\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        "central_ia.web_tools.socket.getaddrinfo",
        lambda *args: [(None, None, None, None, ("93.184.216.34", 443))],
    )
    monkeypatch.setattr("central_ia.web_tools._browse_chromium", lambda *args: ("Doc", "conteúdo"))
    tool = load_web_tools("1")["web_ler"]
    assert "conteúdo" in tool.handler({"url": "https://docs.python.org/3/"})
    with pytest.raises(ValueError):
        tool.handler({"url": "https://www.python.org/"})


@pytest.mark.parametrize(
    "rule",
    [
        "*.python.org",
        "https://docs.python.org",
        "docs.python.org:443",
        "127.0.0.1",
        "docs.python.org/path",
    ],
)
def test_loader_rejects_ambiguous_or_unsafe_rules(tmp_path, monkeypatch, rule):
    from central_ia.web_tools import load_web_tools

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").mkdir()
    (tmp_path / ".env/navegador-dominios.txt").write_text(rule, encoding="utf-8")
    with pytest.raises(ValueError):
        load_web_tools("1")


@pytest.mark.parametrize(
    "url,resolved",
    [("https://evil.example/", ["93.184.216.34"]), ("https://example.com/", ["10.0.0.5"])],
)
def test_web_ler_recusa_redirect_para_fora_da_lista(monkeypatch, url, resolved):
    """Destino de redirect é buscado de novo por `_fetch_public`: fora da lista ou privado não conecta."""
    import time
    from central_ia.web_tools import _fetch_public

    connect = Mock()
    monkeypatch.setattr("central_ia.web_tools.socket.create_connection", connect)
    with pytest.raises(ValueError):
        _fetch_public(
            url,
            Mock(return_value=resolved),
            frozenset({"example.com"}),
            time.monotonic() + 15,
        )
    connect.assert_not_called()
