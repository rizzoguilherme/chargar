"""Aplicação restrita de propostas com reconciliação por hashes."""

import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from central_ia.protocol import ProtocolError, validate_path
from central_ia.store import Store


class WorkspaceError(ValueError):
    """Conflito de arquivo ou fronteira de escrita violada."""


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _plain(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink():
            raise WorkspaceError("Redirecionamento de caminho recusado")
        if part.exists():
            info = part.lstat()
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise WorkspaceError("Redirecionamento de caminho recusado")


class Workspace:
    """Um escritor em árvore sintética sem links ou caminhos externos."""

    def __init__(self, root: Path, allowed_files: tuple[str, ...]) -> None:
        """Valida a raiz física e os caminhos autorizados."""
        self.root = root.absolute()
        self.allowed_files = allowed_files
        _plain(self.root)
        if not self.root.is_dir():
            raise WorkspaceError("Workspace ausente")
        for name in allowed_files:
            self._resolve(name)

    def _resolve(self, name: str) -> Path:
        try:
            validate_path(name)
        except ProtocolError:
            raise WorkspaceError("Caminho recusado") from None
        if name not in self.allowed_files:
            raise WorkspaceError("Arquivo não autorizado")
        path = self.root / name
        _plain(path)
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise WorkspaceError("Caminho externo")
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise WorkspaceError("Arquivo não regular")
        return path

    def _read(self, name: str) -> bytes | None:
        path = self._resolve(name)
        if not path.exists():
            return None
        with path.open("rb") as stream:
            data = stream.read(32769)
        if len(data) > 32768:
            raise WorkspaceError("Arquivo acima do limite")
        return data

    def snapshot(self) -> dict[str, str | None]:
        """Calcula hashes para detectar mudanças externas."""
        result = {}
        for name in self.allowed_files:
            data = self._read(name)
            result[name] = _hash(data) if data is not None else None
        return result

    def contents(self) -> dict[str, str | None]:
        """Lê somente os arquivos autorizados, com limite por arquivo."""
        try:
            return {
                name: (data.decode("utf-8") if (data := self._read(name)) is not None else None)
                for name in self.allowed_files
            }
        except UnicodeError:
            raise WorkspaceError("Arquivo não é UTF-8") from None

    @contextmanager
    def execution_lock(self) -> Iterator[None]:
        """Impede dois controladores ativos na mesma árvore; libera no término do processo."""
        path = self.root / ".central-controller.lock"
        _plain(path)
        with path.open("a+b") as stream:
            if path.stat().st_nlink != 1:
                raise WorkspaceError("Lock redirecionado")
            stream.seek(0, 2)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise WorkspaceError("Workspace já possui escritor") from None
            try:
                yield
            finally:
                stream.seek(0)
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def apply(
        self,
        files: dict[str, str],
        expected: dict[str, str | None],
        *,
        store: Store | None = None,
        task_id: str | None = None,
    ) -> None:
        """Registra intenção antes de substituir cada arquivo individualmente."""
        if not files or set(expected) != set(self.allowed_files) or self.snapshot() != expected:
            raise WorkspaceError("Hashes divergentes")
        for name, content in files.items():
            self._resolve(name)
            if not isinstance(content, str) or len(content.encode("utf-8")) > 32768:
                raise WorkspaceError("Conteúdo inválido")
        body = {
            "files": files,
            "source": expected,
            "before": self.contents(),
            "target": {name: _hash(code.encode("utf-8")) for name, code in files.items()},
        }
        if store is not None:
            if task_id is None:
                raise WorkspaceError("Tarefa ausente")
            store.begin_application(task_id, body)
        self._complete(body)
        if store is not None:
            store.finish_application(task_id)

    def _complete(self, body: dict[str, object]) -> None:
        try:
            current = self.snapshot()
            for name, source in body["source"].items():
                if current[name] not in {source, body["target"].get(name, source)}:
                    raise WorkspaceError("Alteração concorrente")
            for name, content in body["files"].items():
                if current[name] == body["target"][name]:
                    continue
                target = self._resolve(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                self._resolve(name)
                descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".central-")
                try:
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(content.encode("utf-8"))
                        stream.flush()
                        os.fsync(stream.fileno())
                    if self.snapshot()[name] != body["source"][name]:
                        raise WorkspaceError("Alteração concorrente")
                    os.replace(temporary, target)
                finally:
                    Path(temporary).unlink(missing_ok=True)
            final = self.snapshot()
            if any(final[name] != digest for name, digest in body["target"].items()):
                raise WorkspaceError("Aplicação incompleta")
        except (OSError, KeyError, TypeError, AttributeError):
            raise WorkspaceError("Aplicação não reconciliada") from None

    def recover(self, store: Store, task_id: str) -> None:
        """Confirma destinos completos ou continua somente arquivos pendentes."""
        body = store.pending_application(task_id)
        if body is not None:
            self._complete(body)
            store.finish_application(task_id)
