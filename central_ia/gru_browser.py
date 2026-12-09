"""Preenche o formulário PagTesouro já aberto; nunca clica em Iniciar Pagamento."""

import os
from pathlib import Path
from typing import Any

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
except ModuleNotFoundError:  # Playwright só é necessário quando a geração é executada.

    class PlaywrightError(Exception):
        """Marcador para manter o módulo importável sem a dependência opcional."""

    class PlaywrightTimeoutError(PlaywrightError):
        """Marcador para manter o módulo importável sem a dependência opcional."""


FORM_URL = "https://pagtesouro.tesouro.gov.br/portal-gru/#/pagamento-gru"
CNPJ_LABEL = "CPF ou CNPJ do Contribuinte"
_OPEN_ATTEMPTS = 4
_SETTLE_MS = 1500
_SERVICE_WAIT_MS = 3000
_KEY_DELAY_MS = 80  # a máscara é assíncrona: teclas rápidas demais são perdidas
_VIEWPORT = {"width": 1280, "height": 2000}
_CNPJ_MASK_SWITCH = 12  # após o 12º dígito a máscara recria o campo e o foco se perde


def _fill_cnpj(page: Any, digits: str) -> None:
    box = page.get_by_role("textbox", name=CNPJ_LABEL, exact=True)
    box.click()
    box.press_sequentially(digits[:_CNPJ_MASK_SWITCH], delay=_KEY_DELAY_MS)
    box.click()
    box.press("End")
    box.press_sequentially(digits[_CNPJ_MASK_SWITCH:], delay=_KEY_DELAY_MS)
    typed = "".join(c for c in box.input_value() if c.isdigit())
    if typed != digits:
        raise ValueError("CNPJ não ficou completo no formulário")


def fill_form(page: Any, fields: dict[str, str]) -> None:
    """Preenche os campos de `to_form_fields` na página do formulário e para por aí."""
    _fill_cnpj(page, fields[CNPJ_LABEL])
    for label, value in fields.items():
        if label != CNPJ_LABEL:
            page.get_by_role("textbox", name=label, exact=True).fill(value)


def _choose_unit_and_service(page: Any, ug: str, service: str, url: str) -> None:
    page.goto("about:blank")  # o site é SPA: só mudar o hash manteria o estado do item anterior
    page.goto(url)
    unit = page.get_by_role("combobox").nth(1)  # 0 é o órgão, preenchido pela UG
    unit.click()
    unit.press_sequentially(ug, delay=_KEY_DELAY_MS)
    page.get_by_role("option").filter(has_text=ug).first.click()
    page.locator("ng-select").nth(1).locator(".ng-value").wait_for()  # UG de fato escolhida
    # A lista do serviço traz só os serviços da UG: abrir e clicar, sem digitar.
    page.get_by_role("combobox").nth(2).click()
    page.get_by_role("option").filter(has_text=service).first.click(timeout=_SERVICE_WAIT_MS)
    # Só vale se o serviço ficou mesmo escolhido (o site pode descartar o clique ao refiltrar).
    page.locator("ng-select").nth(2).locator(".ng-value").filter(has_text=service).wait_for(
        timeout=_SERVICE_WAIT_MS
    )


def open_form(page: Any, ug: str, service: str, url: str = FORM_URL) -> None:
    """Escolhe UG e serviço na primeira tela e avança até o formulário; não envia nada.

    O site às vezes mantém a lista de serviços sem filtrar pela UG; nesse caso recarrega e repete.
    """
    for attempt in range(_OPEN_ATTEMPTS):
        try:
            _choose_unit_and_service(page, ug, service, url)
            page.wait_for_timeout(_SETTLE_MS)  # Avançar rápido demais descarta o serviço
            page.get_by_role("button", name="Avançar").click()
            page.get_by_role("textbox", name=CNPJ_LABEL, exact=True).wait_for()
            # O cabeçalho mostra "-" até carregar; sem o serviço o formulário está vazio: repetir.
            page.locator("main").get_by_text(service).first.wait_for(timeout=_SERVICE_WAIT_MS)
            return
        except PlaywrightTimeoutError:
            if attempt == _OPEN_ATTEMPTS - 1:
                raise


def _pdf_from_tab(tab: Any, context: Any) -> bytes | None:
    if tab.url.startswith("blob:"):
        script = (
            "async u => { const b = await (await fetch(u)).arrayBuffer();"
            " return Array.from(new Uint8Array(b)); }"
        )
        body = bytes(tab.evaluate(script, tab.url))
    elif tab.url.startswith("http"):
        body = context.request.get(tab.url).body()
    else:
        return None
    return body if body.startswith(b"%PDF") else None


def generate_boleto(page: Any, target: Path, timeout_s: int = 60) -> Path:
    """Inicia o pagamento, escolhe Boleto GRU, clica em Pagar e salva o PDF em `target`.

    A GRU só gera o boleto; enviar o PDF a quem o pediu continua sendo manual.
    """
    context = page.context
    downloads: list[Any] = []

    def watch(tab: Any) -> None:
        tab.on("download", lambda download: downloads.append(download))

    watch(page)
    context.on("page", watch)
    page.get_by_role("button", name="Iniciar Pagamento").click()
    modal = page.frame_locator("iframe").first
    modal.get_by_role("button", name="Boleto GRU").click()
    modal.get_by_role("button", name="Pagar", exact=True).click()
    for _ in range(timeout_s * 2):
        if downloads:
            target.parent.mkdir(parents=True, exist_ok=True)
            downloads[0].save_as(target)
            return target
        for tab in context.pages:
            body = _pdf_from_tab(tab, context) if tab is not page else None
            if body:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                return target
        page.wait_for_timeout(500)
    raise TimeoutError("Boleto GRU não apareceu como download nem como aba com PDF")


def generate_prepared_pdfs(prepared: list[dict[str, str]], output_dir: Path) -> list[Path]:
    """Preenche e gera um PDF por item preparado, sem enviar ou aprovar o lote."""
    if not isinstance(prepared, list) or not 1 <= len(prepared) <= 10:
        raise ValueError("Lote deve conter de uma a dez solicitações")
    if not isinstance(output_dir, Path):
        raise ValueError("Diretório de saída inválido")
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("Playwright não está instalado neste ambiente") from error

    from central_ia.gru_form import to_form_fields

    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    with sync_playwright() as playwright:
        # GRU_HEADLESS=1 permite rodar em servidor sem tela; no PC continua visível.
        browser = playwright.chromium.launch(headless=os.environ.get("GRU_HEADLESS") == "1")
        try:
            # Viewport alto: no 1280x720 padrão a opção do serviço fica fora da tela e o clique expira.
            page = browser.new_page(viewport=_VIEWPORT)
            for number, item in enumerate(prepared, start=1):
                open_form(page, item["ug"], item["service"])
                fill_form(page, to_form_fields(item))
                generated.append(generate_boleto(page, output_dir / f"gru-{number}.pdf"))
                for tab in page.context.pages:
                    if tab is not page:
                        tab.close()
        except (
            PlaywrightError
        ) as error:  # navegador fechado ou site travado: o serviço responde ao usuário
            raise RuntimeError("Falha no navegador ao gerar a GRU") from error
        finally:
            browser.close()
    return generated


def review_in_browser(prepared: list[dict[str, str]], output_dir: Path | None = None) -> None:
    """Abre o navegador visível e preenche cada item; só gera o boleto com `output_dir`.

    Cada item espera Enter do operador antes de gerar o PDF. Nada é enviado a terceiros.
    """
    from playwright.sync_api import sync_playwright

    from central_ia.gru_form import to_form_fields

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        page = browser.new_page()
        for number, item in enumerate(prepared, start=1):
            open_form(page, item["ug"], item["service"])
            fill_form(page, to_form_fields(item))
            if output_dir is None:
                input(f"Item {number} preenchido; confira e tecle Enter (nada será enviado): ")
                continue
            input(f"Item {number} preenchido; tecle Enter para gerar o boleto GRU: ")
            saved = generate_boleto(page, output_dir / f"gru-{number}.pdf")
            print(f"Boleto salvo em {saved}")  # noqa: T201
            for tab in page.context.pages:
                if tab is not page:
                    tab.close()
        browser.close()
