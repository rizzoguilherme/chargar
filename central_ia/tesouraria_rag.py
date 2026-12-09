"""Base RAG dedicada da Tesouraria (SEF): parser de cartilhas, referências cruzadas e índice SQLite.

Armazena documentos versionados por código estável (`doc_code`), seções inteiras (Parent), pedaços
curtos com FTS5 + vetores (Child) e referências cruzadas entre cartilhas, Macrofunções e contas
contábeis. Nenhum conteúdo de documento vai para o log.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import unicodedata
from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from central_ia.rag import (
    RERANK_TOP,
    RRF_K,
    Embedder,
    Reranker,
    _is_table,
    _normalize,
    _paragraphs,
)

_LOGGER = logging.getLogger(__name__)
MAX_CHUNK_CHARS = 500
_SCHEMA_VERSION = "1"

_PAGE_MARKER = re.compile(r"^\s*<!--\s*page:\s*(\d+)\s*-->\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_DUPLICATE_RE = re.compile(r"\(\d+\)\.pdf$", re.IGNORECASE)
_SEF_DRIVE_SUFFIX = re.compile(r"\.pdf\s*-\s*SEF Drive\.pdf$", re.IGNORECASE)
_EDITION_RE = re.compile(
    r"[_\s\-]*(\d+ª?\s*Ed(?:ição)?[_\s\-]*[A-ZÇ]{3,4}\s*\d{2,4}(?:[_\s\-]*(?:Validada|Reval\.?))?)\s*$",
    re.IGNORECASE,
)
_NUMERIC_CODE_RE = re.compile(r"^(\d+\.\d+)\s+(.+)$")
_ORG_CODE_RE = re.compile(
    r"^((?:DCont|DGO|CPEx|CCIEx|IEFEx|AOFIN|SEF\s+APG)(?:\s*\.?\s*\d+)?)\s+(.+)$",
    re.IGNORECASE,
)
_MACROFUNCAO_RE = re.compile(
    r"Macrofun[cç][aã]o(?:\s+SIAFI)?\s+(\d{2}\.\d{2}\.\d{2})", re.IGNORECASE
)
_CONTA_CONTABIL_RE = re.compile(r"\b(\d{5}\.\d{2}\.\d{2})\b")
_CADERNO_REF_RE = re.compile(r"\b(?:Caderno|Cartilha)\s+(\d+\.\d+)\b", re.IGNORECASE)
_ORG_REF_RE = re.compile(r"\b(DCont|DGO|CPEx|CCIEx|IEFEx|AOFIN)\s*\.?\s*(\d+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DocMeta:
    """Metadados estáveis de uma cartilha ou diretriz da Tesouraria."""

    doc_code: str
    title: str
    edition: str
    source_file: str


@dataclass(frozen=True)
class SectionRecord:
    """Seção pai extraída de um Markdown paginado, com intervalo de páginas intacto."""

    section_path: str
    heading: str
    page_start: int
    page_end: int
    text: str


@dataclass(frozen=True)
class CrossRefRecord:
    """Referência cruzada encontrada em uma seção (Macrofunção, conta contábil ou outra cartilha)."""

    src_section: str
    target_ref: str
    target_doc: str | None


def _ascii_slug(text: str) -> str:
    """Normaliza um nome para código ASCII estável separado por hífen."""
    norm = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in norm if not unicodedata.combining(c))
    slug = re.sub(r"[^A-Za-z0-9.]+", "-", plain).strip("-")
    return slug or "documento"


def is_duplicate_download(filename: str) -> bool:
    """True quando o nome termina em cópia numerada de navegador, ex.: `arquivo (1).pdf`."""
    return bool(_DUPLICATE_RE.search(filename.strip()))


def parse_pdf_filename(
    filename: str,
    overrides: Mapping[str, Mapping[str, str]] | None = None,
) -> DocMeta:
    """Extrai `doc_code`, `title` e `edition` de um nome de PDF da SEF, aceitando override explícito."""
    clean_name = filename.strip()
    if not clean_name:
        raise ValueError("nome de arquivo vazio")
    if overrides and clean_name in overrides:
        ov = overrides[clean_name]
        return DocMeta(
            doc_code=ov["doc_code"].strip(),
            title=ov["title"].strip(),
            edition=ov.get("edition", "").strip(),
            source_file=clean_name,
        )

    stem = _SEF_DRIVE_SUFFIX.sub("", clean_name)
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4]
    stem = stem.strip()

    edition = ""
    ed_match = _EDITION_RE.search(stem)
    if ed_match:
        raw_ed = re.sub(r"[_\s]+", " ", ed_match.group(1)).strip(" _-")
        raw_ed = re.sub(r"\b(Validada|Reval\.?)\b", "", raw_ed, flags=re.IGNORECASE).strip(" _-")
        edition = re.sub(r"\s+", " ", raw_ed)
        stem = stem[: ed_match.start()].strip(" _-")

    num_match = _NUMERIC_CODE_RE.match(stem)
    if num_match:
        return DocMeta(
            doc_code=num_match.group(1),
            title=re.sub(r"[_\s]+", " ", num_match.group(2)).strip(" _-"),
            edition=edition,
            source_file=clean_name,
        )

    org_match = _ORG_CODE_RE.match(stem)
    if org_match:
        raw_code = re.sub(r"[\s.]+", "-", org_match.group(1).strip())
        return DocMeta(
            doc_code=raw_code,
            title=re.sub(r"[_\s]+", " ", org_match.group(2)).strip(" _-"),
            edition=edition,
            source_file=clean_name,
        )

    title = re.sub(r"[_\s]+", " ", stem).strip(" _-")
    return DocMeta(
        doc_code=_ascii_slug(stem),
        title=title,
        edition=edition,
        source_file=clean_name,
    )


def parse_paginated_markdown(text: str) -> list[SectionRecord]:
    """Divide Markdown com marcadores `<!-- page: N -->` em seções pai com intervalo de páginas."""
    sections: list[SectionRecord] = []
    heading_stack: list[tuple[int, str]] = []
    current_page = 1
    current_heading = ""
    current_path = ""
    sec_page_start = 1
    sec_page_end = 1
    lines_buf: list[str] = []

    def _flush() -> None:
        body = "\n".join(lines_buf).strip()
        if not body and not current_heading:
            return
        sections.append(
            SectionRecord(
                section_path=current_path or current_heading or f"Página {sec_page_start}",
                heading=current_heading or f"Página {sec_page_start}",
                page_start=sec_page_start,
                page_end=sec_page_end,
                text=body,
            )
        )

    for line in text.splitlines():
        page_match = _PAGE_MARKER.match(line)
        if page_match:
            new_page = int(page_match.group(1))
            if not heading_stack and lines_buf:
                _flush()
                lines_buf = []
                current_heading = ""
                current_path = ""
            current_page = new_page
            if not lines_buf and not current_heading:
                sec_page_start = current_page
                sec_page_end = current_page
            continue

        head_match = _HEADING_RE.match(line)
        if head_match:
            if lines_buf or current_heading:
                _flush()
                lines_buf = []
            level = len(head_match.group(1))
            title = head_match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            current_heading = title
            current_path = " > ".join(h for _, h in heading_stack)
            sec_page_start = current_page
            sec_page_end = current_page
            continue

        if lines_buf or line.strip():
            lines_buf.append(line)
            if line.strip():
                sec_page_end = max(sec_page_end, current_page)

    _flush()
    return sections


def extract_crossrefs(doc_code: str, sections: Sequence[SectionRecord]) -> list[CrossRefRecord]:
    """Extrai referências a Macrofunções SIAFI, contas contábeis e outras cartilhas da SEF."""
    seen: set[tuple[str, str]] = set()
    out: list[CrossRefRecord] = []
    own_norm = doc_code.casefold()

    def _add(sec_path: str, ref: str, target_doc: str | None) -> None:
        key = (sec_path, ref.casefold())
        if key in seen:
            return
        seen.add(key)
        out.append(CrossRefRecord(src_section=sec_path, target_ref=ref, target_doc=target_doc))

    for sec in sections:
        haystack = f"{sec.heading}\n{sec.text}"
        for match in _MACROFUNCAO_RE.finditer(haystack):
            _add(sec.section_path, f"Macrofunção {match.group(1)}", None)
        for match in _CONTA_CONTABIL_RE.finditer(haystack):
            _add(sec.section_path, match.group(1), None)
        for match in _CADERNO_REF_RE.finditer(haystack):
            code = match.group(1)
            if code.casefold() != own_norm:
                _add(sec.section_path, code, code)
        for match in _ORG_REF_RE.finditer(haystack):
            code = f"{match.group(1)}-{match.group(2)}"
            if code.casefold() != own_norm:
                _add(sec.section_path, code, code)
    return out


def _chunk_section(section: SectionRecord, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Divide uma seção pai em pedaços curtos preservando tabelas linha a linha com cabeçalho."""
    chunks: list[str] = []
    buf = ""
    for para in _paragraphs(section.text, max_chars):
        if _is_table(para):
            if buf.strip():
                chunks.append(buf.strip())
                buf = ""
            rows = para.strip().splitlines()
            chunks.extend(
                "\n".join([*rows[:2], r])[: 2 * max_chars]
                for r in rows[2:]
                if r.strip("| \t").replace("-", "").replace(":", "").strip()
            )
            continue
        if buf and len(buf) + len(para) > max_chars:
            chunks.append(buf.strip())
            buf = ""
        buf += para + "\n\n"
    if buf.strip():
        chunks.append(buf.strip())
    if not chunks and section.heading:
        chunks.append(section.heading)
    return chunks


_PT_STOPWORDS = frozenset(
    {
        "ao",
        "aos",
        "as",
        "com",
        "como",
        "da",
        "das",
        "de",
        "devo",
        "do",
        "dos",
        "em",
        "entre",
        "essa",
        "esse",
        "esta",
        "este",
        "fazer",
        "foi",
        "isso",
        "mais",
        "muito",
        "na",
        "nas",
        "no",
        "nos",
        "onde",
        "os",
        "ou",
        "para",
        "pela",
        "pelo",
        "por",
        "posso",
        "preciso",
        "qual",
        "quais",
        "quando",
        "que",
        "sao",
        "sem",
        "ser",
        "sido",
        "sobre",
        "tambem",
        "tem",
        "ter",
        "um",
        "uma",
        "umas",
        "uns",
    }
)


def _safe_fts_query(query: str) -> str:
    """Converte consulta arbitrária (com pontos, >, aspas ou *) em expressão FTS5 segura."""
    tokens = re.findall(r"[0-9A-Za-zÀ-ÿ]+(?:[.\-/][0-9A-Za-zÀ-ÿ]+)*", query.lower())
    cleaned = [t for t in tokens if len(t) >= 2]
    # Se há conta contábil (9 dígitos ou XXXXX.XX.XX), busca só ela para não poluir com OR "conta".
    account_terms: list[str] = []
    seen_acc: set[str] = set()
    for token in cleaned:
        if re.fullmatch(r"\d{9}", token):
            variants = (token, f"{token[:5]}.{token[5:7]}.{token[7:]}")
        elif re.fullmatch(r"\d{5}\.\d{2}\.\d{2}", token):
            variants = (token, token.replace(".", ""))
        else:
            continue
        for variant in variants:
            if variant not in seen_acc:
                seen_acc.add(variant)
                account_terms.append(variant)
    if account_terms:
        return " OR ".join('"' + t + '"' for t in account_terms)

    filtered = [t for t in cleaned if t not in _PT_STOPWORDS]
    active = filtered or cleaned
    seen: set[str] = set()
    unique: list[str] = []
    for token in active:
        if token not in seen:
            seen.add(token)
            unique.append(token)
    return " OR ".join('"' + t.replace('"', "") + '"' for t in unique)


class TesourariaIndex:
    """Índice SQLite dedicado da Tesouraria: documentos, seções pai, chunks FTS5+vetor e crossrefs."""

    def __init__(
        self,
        path: Path,
        embed: Embedder | None = None,
        rerank: Reranker | None = None,
        *,
        read_only: bool = False,
    ) -> None:
        """Abre o índice em *path*; em modo `read_only=True` não cria arquivo nem altera esquema."""
        self.path = path
        self.embed = embed
        self.rerank = rerank
        if read_only:
            uri = f"{path.resolve().as_uri()}?mode=ro"
            self.db = sqlite3.connect(uri, uri=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path)
            self._init_schema()

    def _init_schema(self) -> None:
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS documents("
            "doc_code TEXT PRIMARY KEY, title TEXT, edition TEXT, source_file TEXT, "
            "pages INTEGER, sha256 TEXT, updated_at TEXT);"
            "CREATE TABLE IF NOT EXISTS sections("
            "id INTEGER PRIMARY KEY, doc_code TEXT, section_path TEXT, heading TEXT, "
            "page_start INTEGER, page_end INTEGER, text TEXT);"
            "CREATE TABLE IF NOT EXISTS chunks("
            "id INTEGER PRIMARY KEY, section_id INTEGER, doc_code TEXT, heading TEXT, "
            "page_start INTEGER, page_end INTEGER, text TEXT, vec BLOB);"
            "CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5("
            "text, heading, doc_code, content='chunks', content_rowid='id', "
            "tokenize='unicode61 remove_diacritics 2');"
            "CREATE TABLE IF NOT EXISTS crossrefs("
            "id INTEGER PRIMARY KEY, src_doc TEXT, src_section TEXT, "
            "target_ref TEXT, target_doc TEXT);"
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);"
            "CREATE INDEX IF NOT EXISTS idx_sections_doc ON sections(doc_code);"
            "CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_code);"
            "CREATE INDEX IF NOT EXISTS idx_crossrefs_src ON crossrefs(src_doc);"
        )
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (_SCHEMA_VERSION,),
            )

    def close(self) -> None:
        """Fecha a conexão SQLite."""
        self.db.close()

    def upsert_document(
        self,
        meta: DocMeta,
        markdown_text: str,
        pages: int,
        batch: int = 16,
    ) -> int:
        """Indexa ou substitui um documento pelo `doc_code`; retorna 0 se o `sha256` não mudou."""
        digest = hashlib.sha256(f"{meta.title}|{meta.edition}|{markdown_text}".encode()).hexdigest()
        existing = self.db.execute(
            "SELECT sha256 FROM documents WHERE doc_code=?", (meta.doc_code,)
        ).fetchone()
        if existing and existing[0] == digest:
            return 0

        sections = parse_paginated_markdown(markdown_text)
        crossrefs = extract_crossrefs(meta.doc_code, sections)
        chunk_specs: list[tuple[int, SectionRecord, str]] = []
        for sec_idx, sec in enumerate(sections):
            for chunk_text in _chunk_section(sec):
                chunk_specs.append((sec_idx, sec, chunk_text))

        vectors: list[bytes] = []
        if self.embed is not None and chunk_specs:
            for i in range(0, len(chunk_specs), batch):
                part = chunk_specs[i : i + batch]
                raw = self.embed([f"{s.heading}\n{t}" for _, s, t in part], False)
                vectors.extend(_normalize(v).tobytes() for v in raw)
        else:
            vectors = [b""] * len(chunk_specs)

        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self.db:
            self._delete_doc_rows(meta.doc_code)
            self.db.execute(
                "INSERT INTO documents(doc_code, title, edition, source_file, pages, sha256, updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (meta.doc_code, meta.title, meta.edition, meta.source_file, pages, digest, now),
            )
            sec_ids: list[int] = []
            for sec in sections:
                cur = self.db.execute(
                    "INSERT INTO sections(doc_code, section_path, heading, page_start, page_end, text) "
                    "VALUES(?,?,?,?,?,?)",
                    (
                        meta.doc_code,
                        sec.section_path,
                        sec.heading,
                        sec.page_start,
                        sec.page_end,
                        sec.text,
                    ),
                )
                sec_ids.append(int(cur.lastrowid))

            for (sec_idx, sec, chunk_text), vec_blob in zip(chunk_specs, vectors, strict=True):
                cur = self.db.execute(
                    "INSERT INTO chunks(section_id, doc_code, heading, page_start, page_end, text, vec) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (
                        sec_ids[sec_idx],
                        meta.doc_code,
                        sec.heading,
                        sec.page_start,
                        sec.page_end,
                        chunk_text,
                        vec_blob,
                    ),
                )
                self.db.execute(
                    "INSERT INTO fts(rowid, text, heading, doc_code) VALUES(?,?,?,?)",
                    (cur.lastrowid, chunk_text, sec.heading, meta.doc_code),
                )

            for ref in crossrefs:
                self.db.execute(
                    "INSERT INTO crossrefs(src_doc, src_section, target_ref, target_doc) "
                    "VALUES(?,?,?,?)",
                    (meta.doc_code, ref.src_section, ref.target_ref, ref.target_doc),
                )
        return len(chunk_specs)

    def _delete_doc_rows(self, doc_code: str) -> None:
        old_chunks = self.db.execute(
            "SELECT id, text, heading, doc_code FROM chunks WHERE doc_code=?", (doc_code,)
        ).fetchall()
        for rowid, text, heading, code in old_chunks:
            self.db.execute(
                "INSERT INTO fts(fts, rowid, text, heading, doc_code) VALUES('delete', ?, ?, ?, ?)",
                (rowid, text, heading, code),
            )
        self.db.execute("DELETE FROM chunks WHERE doc_code=?", (doc_code,))
        self.db.execute("DELETE FROM sections WHERE doc_code=?", (doc_code,))
        self.db.execute("DELETE FROM crossrefs WHERE src_doc=?", (doc_code,))
        self.db.execute("DELETE FROM documents WHERE doc_code=?", (doc_code,))

    def list_documents(self, filtro: str = "") -> list[dict[str, Any]]:
        """Lista cartilhas vigentes cadastradas, com filtro opcional por código ou título."""
        rows = self.db.execute(
            "SELECT d.doc_code, d.title, d.edition, d.pages, d.updated_at, "
            "(SELECT COUNT(*) FROM sections s WHERE s.doc_code = d.doc_code) "
            "FROM documents d ORDER BY d.doc_code"
        ).fetchall()
        term = filtro.strip().casefold()
        out = []
        for doc_code, title, edition, pages, updated_at, sec_count in rows:
            if term and term not in f"{doc_code} {title} {edition}".casefold():
                continue
            out.append(
                {
                    "doc_code": doc_code,
                    "title": title,
                    "edition": edition,
                    "pages": pages,
                    "sections": sec_count,
                    "updated_at": updated_at,
                }
            )
        return out

    def search(self, query: str, *, doc_code: str = "", k: int = 5) -> list[dict[str, Any]]:
        """Busca híbrida (FTS5 + vetorial + RRF + reranker opcional) com filtro opcional por `doc_code`."""
        doc_filter = doc_code.strip()
        vector_rank: list[int] = []
        if self.embed is not None:
            q_vec = _normalize(self.embed([query], True)[0])
            if doc_filter:
                rows = self.db.execute(
                    "SELECT id, vec FROM chunks WHERE lower(doc_code)=lower(?)", (doc_filter,)
                )
            else:
                rows = self.db.execute("SELECT id, vec FROM chunks")
            scored: list[tuple[float, int]] = []
            for rowid, blob in rows:
                if not blob:
                    continue
                vec = array("f")
                vec.frombytes(blob)
                if len(vec) != len(q_vec):
                    continue
                sim = sum(a * b for a, b in zip(q_vec, vec, strict=True))
                if sim > 0.0:
                    scored.append((sim, rowid))
            vector_rank = [r for _, r in sorted(scored, reverse=True)[: k * 6]]

        match = _safe_fts_query(query)
        text_rank: list[int] = []
        if match:
            try:
                if doc_filter:
                    fts_rows = self.db.execute(
                        "SELECT f.rowid FROM fts f JOIN chunks c ON c.id = f.rowid "
                        "WHERE fts MATCH ? AND lower(c.doc_code)=lower(?) "
                        "ORDER BY bm25(fts) LIMIT ?",
                        (match, doc_filter, k * 6),
                    )
                else:
                    fts_rows = self.db.execute(
                        "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT ?",
                        (match, k * 6),
                    )
                text_rank = [r for (r,) in fts_rows]
            except sqlite3.OperationalError as error:
                _LOGGER.warning(
                    "consulta FTS5 ignorada por erro de sintaxe: %s", type(error).__name__
                )

        fused: dict[int, float] = {}
        for ranking in (vector_rank, text_rank):
            for pos, rowid in enumerate(ranking):
                fused[rowid] = fused.get(rowid, 0.0) + 1.0 / (RRF_K + pos)

        keep = max(k, RERANK_TOP) if self.rerank else k
        ranked = sorted(fused, key=fused.__getitem__, reverse=True)
        out: list[dict[str, Any]] = []
        seen_sections: set[int] = set()
        for rowid in ranked:
            row = self.db.execute(
                "SELECT c.section_id, c.doc_code, d.title, d.edition, c.heading, s.section_path, "
                "c.page_start, c.page_end, c.text, s.text "
                "FROM chunks c "
                "JOIN documents d ON d.doc_code = c.doc_code "
                "JOIN sections s ON s.id = c.section_id "
                "WHERE c.id=?",
                (rowid,),
            ).fetchone()
            if not row or row[0] in seen_sections:
                continue
            seen_sections.add(row[0])
            out.append(
                {
                    "doc_code": row[1],
                    "title": row[2],
                    "edition": row[3],
                    "heading": row[4],
                    "section_path": row[5],
                    "page_start": row[6],
                    "page_end": row[7],
                    "text": row[8],
                    "section_text": row[9],
                    "score": fused[rowid],
                }
            )
            if len(out) >= keep:
                break

        if self.rerank and out:
            try:
                scores = self.rerank(query, [f"{h['heading']}\n{h['text']}" for h in out])
            except (OSError, ValueError, KeyError, IndexError) as error:
                _LOGGER.warning("reranker indisponível: %s", type(error).__name__)
            else:
                for hit, score in zip(out, scores, strict=True):
                    hit["score"] = score
                out.sort(key=lambda h: h["score"], reverse=True)
        return out[:k]

    def read_section_or_page(
        self,
        doc_code: str,
        *,
        page: int | None = None,
        section: str = "",
    ) -> list[dict[str, Any]]:
        """Devolve seções pai completas filtradas por página e/ou título de seção."""
        code = doc_code.strip()
        if not code:
            raise ValueError("doc deve ser informado")
        if page is None and not section.strip():
            raise ValueError("informe pagina ou secao para leitura")
        if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
            raise ValueError("pagina deve ser um inteiro positivo")

        rows = self.db.execute(
            "SELECT s.doc_code, d.title, d.edition, s.section_path, s.heading, "
            "s.page_start, s.page_end, s.text "
            "FROM sections s JOIN documents d ON d.doc_code = s.doc_code "
            "WHERE lower(s.doc_code)=lower(?) ORDER BY s.id",
            (code,),
        ).fetchall()

        sec_term = section.strip().casefold()
        out: list[dict[str, Any]] = []
        for row in rows:
            p_start, p_end = row[5], row[6]
            if page is not None and not (p_start <= page <= p_end):
                continue
            if sec_term and sec_term not in f"{row[3]} {row[4]}".casefold():
                continue
            out.append(
                {
                    "doc_code": row[0],
                    "title": row[1],
                    "edition": row[2],
                    "section_path": row[3],
                    "heading": row[4],
                    "page_start": p_start,
                    "page_end": p_end,
                    "text": row[7],
                }
            )
        return out

    def find_related(self, term_or_doc: str, limit: int = 15) -> list[dict[str, Any]]:
        """Busca referências cruzadas (Macrofunção, conta contábil ou código de cartilha)."""
        term = term_or_doc.strip().casefold()
        if not term:
            raise ValueError("termo_ou_doc deve ser um texto não vazio")
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.db.execute(
            "SELECT c.src_doc, d.title, d.edition, c.src_section, c.target_ref, c.target_doc "
            "FROM crossrefs c JOIN documents d ON d.doc_code = c.src_doc "
            "WHERE lower(c.target_ref) LIKE ? ESCAPE '\\' "
            "OR lower(COALESCE(c.target_doc, '')) = ? "
            "OR lower(c.src_doc) = ? "
            "ORDER BY c.src_doc, c.id LIMIT ?",
            (f"%{escaped}%", term, term, max(1, min(limit, 50))),
        ).fetchall()
        return [
            {
                "src_doc": r[0],
                "title": r[1],
                "edition": r[2],
                "src_section": r[3],
                "target_ref": r[4],
                "target_doc": r[5],
            }
            for r in rows
        ]

    def export_catalogo(self) -> dict[str, Any]:
        """Gera dicionário JSON-serializável com documentos, sumários de seção e referências cruzadas."""
        docs = self.list_documents()
        for doc in docs:
            sec_rows = self.db.execute(
                "SELECT section_path, page_start, page_end FROM sections WHERE doc_code=? ORDER BY id",
                (doc["doc_code"],),
            ).fetchall()
            doc["outline"] = [
                {"section_path": sp, "page_start": ps, "page_end": pe} for sp, ps, pe in sec_rows
            ]
        ref_rows = self.db.execute(
            "SELECT src_doc, src_section, target_ref, target_doc FROM crossrefs ORDER BY src_doc, id"
        ).fetchall()
        return {
            "schema_version": _SCHEMA_VERSION,
            "documents": docs,
            "crossrefs": [
                {
                    "src_doc": r[0],
                    "src_section": r[1],
                    "target_ref": r[2],
                    "target_doc": r[3],
                }
                for r in ref_rows
            ],
        }
