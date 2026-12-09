"""Pipeline offline de ingestão das cartilhas da Tesouraria (SEF) para `C:\\dev\\tesouraria-kb`.

Roda no PC (preferencialmente via `uv run --with pymupdf python scripts/ingerir_tesouraria.py ...`):
- PDFs com texto nativo: extrai texto e tabelas em Markdown via PyMuPDF (`find_tables().to_markdown()`).
- PDFs rasterizados (imagem): envia cada página ao VLM local (`qwen3.5-9b-abliterated` no `llama-server`,
  `temperature=0.0`) com checkpoint atômico por página para retomar sem perder trabalho.
- Versionamento: arquiva edições antigas do mesmo `doc_code` em `arquivo/YYYY-MM/`, atualiza
  incrementalmente `tesouraria.sqlite3` e exporta `catalogo.json`.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import logging
import os
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from central_ia.rag import http_embedder
from central_ia.tesouraria_rag import (
    TesourariaIndex,
    is_duplicate_download,
    parse_pdf_filename,
)

_LOGGER = logging.getLogger(__name__)
_VLM_PROMPT = (
    "Transcreva esta página de manual normativo da Tesouraria para Markdown limpo. "
    "Preserve TODOS os números, códigos de conta contábil, alíquotas, prazos, títulos (#/##) "
    "e tabelas em Markdown. Não resuma nem omita nada. Retorne apenas o Markdown."
)


def list_source_pdfs(origem: Path) -> list[Path]:
    """Lista PDFs únicos de uma pasta ou arquivo, descartando duplicatas numeradas `(1).pdf`."""
    if origem.is_file():
        return [] if is_duplicate_download(origem.name) else [origem]
    if not origem.is_dir():
        raise FileNotFoundError(f"origem não encontrada: {origem}")
    out: list[Path] = []
    for pdf in sorted(origem.rglob("*.pdf")):
        if is_duplicate_download(pdf.name):
            _LOGGER.info("ignorando cópia duplicada: %s", pdf.name)
            continue
        out.append(pdf)
    return out


def archive_old_edition(kb_root: Path, doc_code: str, new_pdf_name: str) -> list[Path]:
    """Move PDFs anteriores do mesmo `doc_code` em `pdfs/` para `arquivo/YYYY-MM/`."""
    pdfs_dir = kb_root / "pdfs"
    if not pdfs_dir.is_dir():
        return []
    archive_dir = kb_root / "arquivo" / date.today().strftime("%Y-%m")
    moved: list[Path] = []
    for existing in sorted(pdfs_dir.glob("*.pdf")):
        if existing.name == new_pdf_name:
            continue
        if parse_pdf_filename(existing.name).doc_code.casefold() != doc_code.casefold():
            continue
        archive_dir.mkdir(parents=True, exist_ok=True)
        dest = archive_dir / existing.name
        idx = 1
        while dest.exists():
            dest = archive_dir / f"{existing.stem}-{idx}{existing.suffix}"
            idx += 1
        shutil.move(str(existing), str(dest))
        moved.append(dest)
    return moved


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_pdf_with_checkpoint(
    pdf_path: Path,
    checkpoint_dir: Path,
    *,
    native_extract: Callable[[Path], list[tuple[int, str, bytes]]],
    vlm_extract: Callable[[bytes, int], str],
    text_threshold: int = 150,
) -> tuple[str, int]:
    """Extrai um PDF para Markdown com marcadores `<!-- page: N -->`, retomando por checkpoint."""
    pages_data = native_extract(pdf_path)
    total_pages = len(pages_data)
    if total_pages == 0:
        return "", 0

    doc_hash = _file_sha256(pdf_path)[:16]
    doc_ckpt = checkpoint_dir / doc_hash

    blocks: list[str] = []
    for page_num, native_text, png_bytes in pages_data:
        ckpt_file = doc_ckpt / f"p{page_num:04d}.json"
        if len(native_text.strip()) >= text_threshold:
            page_md = native_text.strip()
        elif ckpt_file.is_file():
            page_md = json.loads(ckpt_file.read_text(encoding="utf-8"))["markdown"]
        else:
            doc_ckpt.mkdir(parents=True, exist_ok=True)
            page_md = vlm_extract(png_bytes, page_num).strip()
            tmp = ckpt_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"page": page_num, "markdown": page_md}, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(ckpt_file)
        blocks.append(f"<!-- page: {page_num} -->\n{page_md}")

    return "\n\n".join(blocks) + "\n", total_pages


def _pymupdf_extract(pdf_path: Path, dpi: int = 150) -> list[tuple[int, str, bytes]]:
    """Extrai texto + tabelas Markdown nativas e renderiza PNG só quando a página não tem texto."""
    import pymupdf  # type: ignore[import-not-found]

    doc = pymupdf.open(pdf_path)
    pages: list[tuple[int, str, bytes]] = []
    try:
        for idx, page in enumerate(doc):
            raw_text = (page.get_text("text") or "").strip()
            if len(raw_text) >= 150:
                table_md: list[str] = []
                try:
                    found = page.find_tables()
                    for tab in found.tables:
                        md = tab.to_markdown()
                        if md:
                            table_md.append(md)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("find_tables falhou na p.%d", idx + 1)
                combined = raw_text + ("\n\n" + "\n\n".join(table_md) if table_md else "")
                pages.append((idx + 1, combined, b""))
            else:
                pix = page.get_pixmap(dpi=dpi)
                pages.append((idx + 1, raw_text, pix.tobytes("png")))
    finally:
        doc.close()
    return pages


def _resolve_pc_vlm_url(explicit_url: str) -> str:
    if explicit_url.strip():
        return explicit_url.strip().rstrip("/")
    hosts_file = Path(".env") / "hosts-tailscale.txt"
    if hosts_file.is_file():
        for line in hosts_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() in ("IP-PC", "IP_PC") and v.strip():
                    return f"http://{v.strip()}:8080/v1"
    return "http://127.0.0.1:8080/v1"


def build_vlm_extractor(
    base_url: str,
    model: str = "qwen3.5-9b-abliterated",
    *,
    timeout: int = 300,
    max_retries: int = 3,
    retry_delay: float = 5.0,
) -> Callable[[bytes, int], str]:
    """Cria função que transcreve um PNG de página via `/v1/chat/completions` do `llama-server`."""
    if max_retries < 1:
        raise ValueError("max_retries deve ser >= 1")
    endpoint = base_url.rstrip("/") + "/chat/completions"

    def _extract(png_bytes: bytes, page_num: int) -> str:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        last_err: Exception | None = None
        for attempt in range(1, max_retries + 1):
            payload: dict[str, object] = {
                "model": model,
                "temperature": 0.0,
                "max_tokens": 2048,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": _VLM_PROMPT},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64}"},
                            },
                        ],
                    }
                ],
            }
            if attempt > 1:
                payload["repeat_penalty"] = 1.1
            req = urllib.request.Request(  # noqa: S310
                endpoint,
                json.dumps(payload).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                    data = json.load(resp)
                _LOGGER.info("página %d transcrita via VLM", page_num)
                return str(data["choices"][0]["message"]["content"])
            except (TimeoutError, urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                last_err = exc
                _LOGGER.warning(
                    "falha VLM na página %d (tentativa %d/%d): %s",
                    page_num,
                    attempt,
                    max_retries,
                    exc,
                )
                if attempt < max_retries and retry_delay > 0:
                    time.sleep(retry_delay * attempt)
        if last_err is not None:
            raise last_err
        raise RuntimeError(f"falha VLM inesperada na página {page_num}")

    return _extract


def main(argv: list[str] | None = None) -> int:
    """CLI de ingestão e indexação incremental da base da Tesouraria."""
    parser = argparse.ArgumentParser(
        description="Ingestão offline das cartilhas da Tesouraria (SEF)"
    )
    parser.add_argument("--origem", required=True, help="Arquivo PDF ou pasta com os PDFs")
    parser.add_argument("--destino", default=r"C:\dev\tesouraria-kb", help="Diretório raiz da base")
    parser.add_argument("--vlm-url", default="", help="URL OpenAI do llama-server local (v1)")
    parser.add_argument("--vlm-model", default="qwen3.5-9b-abliterated", help="Preset VLM local")
    parser.add_argument(
        "--embed-url",
        default=os.environ.get("RAG_EMBED_URL", ""),
        help="URL OpenAI do servidor de embeddings (vazio = só FTS5)",
    )
    parser.add_argument("--somente-extrair", action="store_true", help="Gera Markdown sem indexar")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    kb_root = Path(args.destino)
    (kb_root / "pdfs").mkdir(parents=True, exist_ok=True)
    (kb_root / "markdown").mkdir(parents=True, exist_ok=True)
    ckpt_dir = kb_root / "checkpoints"

    vlm_url = _resolve_pc_vlm_url(args.vlm_url)
    vlm_fn = build_vlm_extractor(vlm_url, model=args.vlm_model)
    embed_fn = http_embedder(args.embed_url) if args.embed_url.strip() else None

    pdfs = list_source_pdfs(Path(args.origem))
    idx = (
        None if args.somente_extrair else TesourariaIndex(kb_root / "tesouraria.sqlite3", embed_fn)
    )
    try:
        for pdf in pdfs:
            meta = parse_pdf_filename(pdf.name)
            archive_old_edition(kb_root, meta.doc_code, pdf.name)
            dest_pdf = kb_root / "pdfs" / pdf.name
            if pdf.resolve() != dest_pdf.resolve():
                shutil.copy2(pdf, dest_pdf)
            _LOGGER.info("processando %s (%s)", meta.doc_code, pdf.name)
            md_text, total_pages = extract_pdf_with_checkpoint(
                dest_pdf, ckpt_dir, native_extract=_pymupdf_extract, vlm_extract=vlm_fn
            )
            md_path = kb_root / "markdown" / f"{meta.doc_code}.md"
            md_path.write_text(md_text, encoding="utf-8")
            if idx is not None:
                count = idx.upsert_document(meta, md_text, pages=total_pages)
                _LOGGER.info("%s: %d pedaços indexados", meta.doc_code, count)
        if idx is not None:
            catalogo = idx.export_catalogo()
            (kb_root / "catalogo.json").write_text(
                json.dumps(catalogo, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    finally:
        if idx is not None:
            idx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
