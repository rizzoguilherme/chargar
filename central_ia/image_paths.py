"""Resolução e limites comuns para imagens geradas pela ponte."""

from __future__ import annotations

import stat
from pathlib import Path, PureWindowsPath

from central_ia.bridge_types import MAX_FILE_BYTES

IMAGE_ROOT = (Path(__file__).resolve().parents[1] / "var/ponte/saida").resolve()
IMAGE_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


LATEST_IMAGE = "ultima"


def _latest_image() -> str:
    """Caminho da imagem mais recente da saída da ponte (sem links), para o pedido "a que acabou de gerar"."""
    best: tuple[float, Path] | None = None
    for path in IMAGE_ROOT.rglob("*"):
        if path.suffix.lower() in IMAGE_MIME_TYPES and path.is_file() and not path.is_symlink():
            mtime = path.stat().st_mtime
            if best is None or mtime > best[0]:
                best = (mtime, path)
    if best is None:
        raise ValueError("imagem não encontrada")
    return str(best[1])


def resolve_image(path: str) -> Path:
    """Resolve imagem existente e limitada dentro da saída da ponte, recusando links e junções.

    O valor `ultima` escolhe a imagem mais recente da saída; o resto da validação é o mesmo.
    """
    if isinstance(path, str) and path.strip().lower() in {LATEST_IMAGE, "última"}:
        path = _latest_image()
    if not isinstance(path, str) or not path or ".." in PureWindowsPath(path).parts:
        raise ValueError("caminho de imagem inválido")
    candidate = Path(path)
    if not candidate.is_absolute():
        root = IMAGE_ROOT.resolve()
        project_root = root.parents[2]
        candidate = (
            project_root / candidate
            if PureWindowsPath(path).parts[:1] == ("var",)
            else root / candidate
        )
    if candidate.suffix.lower() not in IMAGE_MIME_TYPES:
        raise ValueError("extensão de imagem inválida")
    candidate = candidate.absolute()
    lexical_root = IMAGE_ROOT.absolute()
    if not candidate.is_relative_to(lexical_root):
        raise ValueError("imagem fora da pasta de saída")
    for part in (candidate, *candidate.parents):
        if part.is_relative_to(lexical_root) and (part.exists() or part.is_symlink()):
            try:
                attributes = getattr(part.lstat(), "st_file_attributes", 0)
            except OSError:
                attributes = 0
            if part.is_symlink() or attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise ValueError("imagem não pode usar link simbólico")
    try:
        resolved = candidate.resolve(strict=True)
        size = resolved.stat().st_size
    except OSError:
        raise ValueError("imagem não encontrada") from None
    if not resolved.is_relative_to(IMAGE_ROOT.resolve()) or not resolved.is_file():
        raise ValueError("imagem fora da pasta de saída")
    if size > MAX_FILE_BYTES:
        raise ValueError("imagem acima do limite")
    return resolved
