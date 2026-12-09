"""Protótipo de RAG local: Markdown em pedaços, embeddings por servidor OpenAI-compatível e busca híbrida em SQLite."""

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import sys
import urllib.request
from array import array
from collections.abc import Callable, Iterator
from pathlib import Path

Embedder = Callable[[list[str], bool], list[list[float]]]
Reranker = Callable[[str, list[str]], list[float]]

_LOGGER = logging.getLogger(__name__)

MAX_CHARS = 400  # medido em docs/benchmarks/busca-rag.md: 1500 dilui o fato
RERANK_TOP = 20
RRF_K = 60
DEFAULT_EXCLUDE = ("historico",)  # planos e specs antigos competem com o conteúdo atual
QUERY_PREFIX = "Instruct: Dada uma pergunta, recupere trechos de notas que a respondam\nQuery: "


MD_HEADING = r"#{1,6}\s"
PY_HEADING = r"(?:async\s+def|def|class)\s"


def _is_table(para: str) -> bool:
    lines = para.strip().splitlines()
    return len(lines) >= 3 and lines[0].lstrip().startswith("|") and set(lines[1]) <= set("|-: ")


def _paragraphs(text: str, max_chars: int) -> Iterator[str]:
    """Parágrafos do texto; os maiores que *max_chars* são quebrados por linha (e por corte, se preciso)."""
    for para in text.split("\n\n"):
        if len(para) <= max_chars or _is_table(para):
            yield para
            continue
        buf = ""
        for line in para.splitlines():
            for i in range(0, max(len(line), 1), max_chars):
                piece = line[i : i + max_chars]
                if buf and len(buf) + len(piece) + 1 > max_chars:
                    yield buf
                    buf = ""
                buf += piece + "\n"
        if buf:
            yield buf


def chunk_markdown(
    text: str, max_chars: int = MAX_CHARS, heading: str = MD_HEADING
) -> list[tuple[str, str]]:
    """Divide texto em pedaços (título, texto): corta nos títulos (Markdown) ou defs (Python), depois em parágrafos."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if re.match(heading, line):
            sections.append((line.lstrip("# ").strip(), []))
        else:
            sections[-1][1].append(line)
    chunks: list[tuple[str, str]] = []
    for title, lines in sections:
        buf = ""
        for para in _paragraphs("\n".join(lines), max_chars):
            if _is_table(para):  # um pedaço por linha, com o cabeçalho junto
                if buf.strip():
                    chunks.append((title, buf.strip()))
                    buf = ""
                rows = para.strip().splitlines()
                chunks += [(title, "\n".join([*rows[:2], r])[: 2 * max_chars]) for r in rows[2:]]
                continue
            if buf and len(buf) + len(para) > max_chars:
                chunks.append((title, buf.strip()))
                buf = ""
            buf += para + "\n\n"
        if buf.strip():
            chunks.append((title, buf.strip()))
    return chunks


def iter_notes(root: Path, exclude: tuple[str, ...] = ()) -> Iterator[Path]:
    """Lista arquivos .md e .py sem descer em pastas ocultas, __pycache__ nem nas excluídas."""
    for path in sorted(p for p in root.rglob("*") if p.suffix in (".md", ".py")):
        parts = path.relative_to(root).parts[:-1]
        if any(p.startswith(".") or p == "__pycache__" or p in exclude for p in parts):
            continue
        yield path


def http_embedder(base_url: str, model: str = "embedding", query_prefix: str = "") -> Embedder:
    """Cria um embedder que chama /v1/embeddings de um servidor local.

    *query_prefix* vai antes de cada consulta: vazio para o bge-m3 (adotado), `QUERY_PREFIX` para o Qwen3.
    """

    def embed(texts: list[str], is_query: bool = False) -> list[list[float]]:
        inputs = [query_prefix + t for t in texts] if is_query else texts
        body = json.dumps({"model": model, "input": inputs}).encode()
        req = urllib.request.Request(  # noqa: S310
            base_url.rstrip("/") + "/embeddings",
            body,
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:  # noqa: S310
                data = json.load(resp)["data"]
        except OSError as error:
            raise RuntimeError("servidor de embedding indisponível") from error
        return [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]

    return embed


def http_reranker(base_url: str, model: str = "reranker") -> Reranker:
    """Cria um reranker que chama /rerank do llama-server; devolve uma nota por texto, na ordem de entrada."""

    def rerank(query: str, texts: list[str]) -> list[float]:
        body = json.dumps({"model": model, "query": query, "documents": texts}).encode()
        req = urllib.request.Request(  # noqa: S310
            base_url.rstrip("/") + "/rerank", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
            results = json.load(resp)["results"]
        scores = [0.0] * len(texts)
        for item in results:
            scores[item["index"]] = float(item["relevance_score"])
        return scores

    return rerank


def _normalize(vec: list[float]) -> array:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return array("f", (x / norm for x in vec))


def _fts_query(text: str) -> str:
    words = re.findall(r"\w{3,}", text.lower())
    return " OR ".join(f'"{w}"' for w in words)


class RagIndex:
    """Índice SQLite com vetores e FTS5; a busca funde os dois rankings (RRF)."""

    def __init__(self, path: Path, embed: Embedder, rerank: Reranker | None = None) -> None:
        """Abre (ou cria) o índice em *path* com o *embed* informado e, se houver, o *rerank* das buscas."""
        self.embed = embed
        self.rerank = rerank
        self.db = sqlite3.connect(path)
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS chunks("
            "id INTEGER PRIMARY KEY, path TEXT, title TEXT, text TEXT, vec BLOB);"
            "CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(text, title, "
            "content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2');"
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);"
        )

    def close(self) -> None:
        """Fecha o banco."""
        self.db.close()

    def index(self, root: Path, exclude: tuple[str, ...] = (), batch: int = 16) -> int:
        """Reindexa todas as notas de *root* do zero e devolve o número de pedaços.

        Os vetores são calculados antes de apagar: servidor de embedding fora do ar não esvazia o índice.
        """
        items = [
            (str(p.relative_to(root)), title, text)
            for p in iter_notes(root, exclude)
            for title, text in chunk_markdown(
                p.read_text(encoding="utf-8", errors="ignore"),
                heading=PY_HEADING if p.suffix == ".py" else MD_HEADING,
            )
        ]
        rows = []
        for i in range(0, len(items), batch):
            part = items[i : i + batch]
            vectors = self.embed([f"{t}\n{x}" if t else x for _, t, x in part], False)
            rows += [
                (path, title, text, _normalize(vec).tobytes())
                for (path, title, text), vec in zip(part, vectors, strict=True)
            ]
        with self.db:
            self.db.execute("DELETE FROM chunks")
            self.db.execute("INSERT INTO fts(fts) VALUES('delete-all')")
            for row in rows:
                cur = self.db.execute(
                    "INSERT INTO chunks(path, title, text, vec) VALUES(?,?,?,?)", row
                )
                self.db.execute(
                    "INSERT INTO fts(rowid, text, title) VALUES(?,?,?)",
                    (cur.lastrowid, row[2], row[1]),
                )
        return len(rows)

    def reindex_if_changed(self, root: Path, exclude: tuple[str, ...] = ()) -> int | None:
        """Reindexa só se algo mudou em *root*: devolve nº de pedaços, ou None se nada mudou.

        shortcut: reindexa tudo quando qualquer nota muda; trocar por incremental se passar de ~1000 notas.
        """
        digest = hashlib.sha256()
        for path in iter_notes(root, exclude):
            stat = path.stat()
            digest.update(f"{path.relative_to(root)}|{stat.st_mtime_ns}|{stat.st_size}\n".encode())
        fingerprint = digest.hexdigest()
        row = self.db.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
        if row and row[0] == fingerprint:
            return None
        count = self.index(root, exclude)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('fingerprint', ?)", (fingerprint,))
        return count

    def search(self, query: str, k: int = 5) -> list[dict]:
        """Busca híbrida: devolve os *k* melhores pedaços com caminho, título e texto."""
        q = _normalize(self.embed([query], True)[0])
        scored = []
        for rowid, blob in self.db.execute("SELECT id, vec FROM chunks"):
            vec = array("f")
            vec.frombytes(blob)
            scored.append((sum(a * b for a, b in zip(q, vec, strict=True)), rowid))
        vector_rank = [r for _, r in sorted(scored, reverse=True)[: k * 4]]
        match = _fts_query(query)
        text_rank = (
            [
                r
                for (r,) in self.db.execute(
                    "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT ?",
                    (match, k * 4),
                )
            ]
            if match
            else []
        )
        fused: dict[int, float] = {}
        for ranking in (vector_rank, text_rank):
            for pos, rowid in enumerate(ranking):
                fused[rowid] = fused.get(rowid, 0.0) + 1.0 / (RRF_K + pos)
        keep = max(k, RERANK_TOP) if self.rerank else k
        best = sorted(fused, key=fused.__getitem__, reverse=True)[:keep]
        out = []
        for rowid in best:
            path, title, text = self.db.execute(
                "SELECT path, title, text FROM chunks WHERE id=?", (rowid,)
            ).fetchone()
            out.append({"path": path, "title": title, "text": text, "score": fused[rowid]})
        if self.rerank and out:
            try:
                scores = self.rerank(query, [f"{h['title']}\n{h['text']}" for h in out])
            except (OSError, ValueError, KeyError, IndexError) as error:
                _LOGGER.warning(
                    "reranker indisponível, mantendo a ordem híbrida: %s", type(error).__name__
                )
            else:
                for hit, score in zip(out, scores, strict=True):
                    hit["score"] = score
                out.sort(key=lambda h: h["score"], reverse=True)
        return out[:k]


def main(argv: list[str]) -> int:
    """CLI: `index PASTA [--excluir a,b]`, `refresh PASTA` (só se mudou) e `query "pergunta" [-k N]`; índice em RAG_DB (padrão .central-ia/rag.sqlite3)."""
    url = os.environ.get("RAG_EMBED_URL", "http://127.0.0.1:8090/v1")
    rerank_url = os.environ.get("RAG_RERANK_URL", "")
    db = Path(os.environ.get("RAG_DB", str(Path(".central-ia") / "rag.sqlite3")))
    db.parent.mkdir(parents=True, exist_ok=True)
    idx = RagIndex(db, http_embedder(url), http_reranker(rerank_url) if rerank_url else None)
    if len(argv) >= 2 and argv[0] == "refresh":
        folder = Path(argv[1])
        # Pasta ausente, ou sem notas e sem o marcador de sincronização (cópia quebrada), apagaria o
        # índice inteiro: recusa e mantém. Com o `.sync-ok`, a pasta vazia é um cofre de fato vazio.
        empty = next(iter_notes(folder, ("copilot",)), None) is None
        if not folder.is_dir() or (empty and not (folder / ".sync-ok").exists()):
            sys.stderr.write("pasta ausente ou sem notas: índice mantido\n")
            idx.close()
            return 1
        try:
            count = idx.reindex_if_changed(folder, ("copilot",))
        finally:
            idx.close()
        sys.stdout.write("sem mudanças\n" if count is None else f"{count} pedaços indexados\n")
        return 0
    if len(argv) >= 2 and argv[0] == "index":
        exclude = (
            tuple(argv[argv.index("--excluir") + 1].split(","))
            if "--excluir" in argv
            else DEFAULT_EXCLUDE
        )
        sys.stdout.write(f"{idx.index(Path(argv[1]), exclude)} pedaços indexados\n")
        return 0
    if len(argv) >= 2 and argv[0] == "query":
        k = int(argv[argv.index("-k") + 1]) if "-k" in argv else 5
        for hit in idx.search(argv[1], k):
            sys.stdout.write(f"[{hit['score']:.4f}] {hit['path']} # {hit['title']}\n")
            sys.stdout.write(hit["text"][:300].replace("\n", " ") + "\n\n")
        return 0
    sys.stdout.write(main.__doc__ + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
