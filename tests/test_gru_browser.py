"""Preenchimento do formulário contra uma página local que imita a máscara do CNPJ."""

import importlib.util
import unittest

PAGE = """
<form><div id="slot"><label>CPF ou CNPJ do Contribuinte
<input id="cnpj" type="text"></label></div>
<label>Nome do Contribuinte <input type="text"></label>
<label>Competência <input type="text"></label>
<label>Vencimento <input type="text"></label>
<label>Valor Principal <input type="text"></label>
<button type="button" id="pay" onclick="window.paid = true">Iniciar Pagamento</button></form>
<script>
let recreated = false;
function bind(el) {
  el.addEventListener("input", () => {
    const d = el.value.replace(/\D/g, "").slice(0, recreated ? 14 : 12);
    el.value = d;
    if (d.length === 12 && !recreated) {
      recreated = true;
      const fresh = el.cloneNode(); fresh.value = d;
      el.replaceWith(fresh); bind(fresh);
    }
  });
}
bind(document.getElementById("cnpj"));
</script>
"""


STEPS = """
<div id="s1">
<ng-select><input role="combobox"></ng-select>
<ng-select><input role="combobox"></ng-select>
<ng-select><input role="combobox"></ng-select>
<div role="listbox"><div role="option" id="opt">160777 033325 opção</div></div>
<button onclick="document.body.innerHTML = '<main>033325 serviço</main>'
 + '<label>CPF ou CNPJ do Contribuinte <input type=text></label>'">Avançar</button></div>
<script>
document.getElementById("opt").addEventListener("click", () => {
  window.picked = (window.picked || 0) + 1;
  const box = document.querySelectorAll("ng-select")[window.picked];
  box.insertAdjacentHTML("beforeend", '<span class="ng-value">160777 033325</span>');
});
</script>
</div>
"""


BOLETO = """
<button onclick="document.getElementById('f').hidden = false">Iniciar Pagamento</button>
<iframe id="f" hidden srcdoc="
<button id='b'>Boleto GRU</button>
<button id='p' onclick='if (window.sel) window.open(&quot;http://localhost/boleto.pdf&quot;)'>Pagar</button>
<script>document.getElementById('b').onclick = () => { window.sel = true; };</script>"></iframe>
"""


def _chromium_available() -> bool:
    if not importlib.util.find_spec("playwright"):
        return False
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            p.chromium.launch().close()
    except Exception:
        return False
    return True


@unittest.skipUnless(_chromium_available(), "Playwright com Chromium no ambiente do piloto")
class GruBrowserTests(unittest.TestCase):
    def test_cnpj_completo_apesar_de_campo_recriado_e_sem_clicar_em_pagar(self):
        from playwright.sync_api import sync_playwright

        from central_ia.gru_browser import fill_form

        fields = {
            "CPF ou CNPJ do Contribuinte": "00000000000000",
            "Nome do Contribuinte": "Exemplo Cantina",
            "Competência": "10/2026",
            "Vencimento": "26/10/2026",
            "Valor Principal": "10000",
        }
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.set_content(PAGE)
            fill_form(page, fields)
            values = page.eval_on_selector_all("input", "els => els.map(e => e.value)")
            paid = page.evaluate("window.paid === true")
            browser.close()
        self.assertEqual(
            values, ["00000000000000", "Exemplo Cantina", "10/2026", "26/10/2026", "10000"]
        )
        self.assertFalse(paid)

    def test_open_form_escolhe_ug_e_servico_e_chega_ao_formulario(self):
        from playwright.sync_api import sync_playwright

        from central_ia.gru_browser import open_form

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            browser.contexts[0].route(
                "**/fake",
                lambda route: route.fulfill(body=STEPS, content_type="text/html; charset=utf-8"),
            )
            open_form(page, "160777", "033325", url="http://localhost/fake")
            picked = page.evaluate("window.picked")
            has_cnpj = page.get_by_role("textbox", name="CPF ou CNPJ do Contribuinte").count()
            browser.close()
        self.assertEqual(has_cnpj, 1)
        self.assertEqual(picked, 2)  # UG e serviço escolhidos

    def test_generate_boleto_salva_pdf_da_aba_aberta_pelo_pagar(self):
        import tempfile
        from pathlib import Path

        from playwright.sync_api import sync_playwright

        from central_ia.gru_browser import generate_boleto

        with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
            browser = p.chromium.launch()
            page = browser.new_page()
            browser.contexts[0].route(
                "**/fake",
                lambda r: r.fulfill(body=BOLETO, content_type="text/html; charset=utf-8"),
            )
            browser.contexts[0].route(
                "**/boleto.pdf",
                lambda r: r.fulfill(body=b"%PDF-1.4 fake", content_type="application/pdf"),
            )
            page.goto("http://localhost/fake")
            saved = generate_boleto(page, Path(tmp) / "gru.pdf", timeout_s=10)
            content = saved.read_bytes()
            browser.close()
        self.assertEqual(content, b"%PDF-1.4 fake")


class GruViewportTests(unittest.TestCase):
    """Sem Playwright real: dublê de `sync_playwright`."""

    def test_pagina_do_lote_usa_viewport_alto_para_o_dropdown_do_servico(self):
        """Regressão 25/11: com 1280x720 o clique no serviço dava 'outside of the viewport'."""
        import sys
        import tempfile
        import types
        from contextlib import contextmanager
        from pathlib import Path
        from unittest import mock

        from central_ia import gru_browser

        seen: dict = {}

        class FakeBrowser:
            def new_page(self, **kwargs):
                seen.update(kwargs)
                return mock.Mock(context=mock.Mock(pages=[]))

            def close(self):
                pass

        @contextmanager
        def fake_sync_playwright():
            yield types.SimpleNamespace(
                chromium=types.SimpleNamespace(launch=lambda **_: FakeBrowser())
            )

        fake_api = types.SimpleNamespace(sync_playwright=fake_sync_playwright)
        item = {
            "cnpj": "11222333000181",
            "company": "TESTE",
            "principal": "10.00",
            "competence": "10/2026",
            "due_date": "30/11/2026",
            "ug": "160777",
            "service": "033325",
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(sys.modules, {"playwright.sync_api": fake_api}),
            mock.patch.object(gru_browser, "open_form"),
            mock.patch.object(gru_browser, "fill_form"),
            mock.patch.object(gru_browser, "generate_boleto", return_value=Path(tmp) / "a.pdf"),
        ):
            gru_browser.generate_prepared_pdfs([item], Path(tmp))
        self.assertGreaterEqual(seen.get("viewport", {}).get("height", 0), 1600)


if __name__ == "__main__":
    unittest.main()
