"""Worker isolado do yt-dlp: recebe configuração por stdin e devolve só metadados necessários."""

from __future__ import annotations

import json
import sys
from typing import Any
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from central_ia.video_pipeline import (
    MAX_MEDIA_BYTES,
    MAX_VIDEO_SECONDS,
    YOUTUBE_HOSTS,
    VideoValidationError,
    validate_video_url,
)

_HOSTS = frozenset({"instagram.com", "www.instagram.com"})


def _hosts_for(url: str) -> frozenset[str]:
    """Hosts permitidos para a plataforma da URL já validada."""
    return YOUTUBE_HOSTS if urlsplit(url).hostname in YOUTUBE_HOSTS else _HOSTS


class _AllowedRedirects(urllib.request.HTTPRedirectHandler):
    """Não segue a URL pública para outro host ou esquema."""

    def __init__(self, hosts: frozenset[str]) -> None:
        """Guarda a lista exata de hosts aceitos nos redirecionamentos."""
        self._hosts = hosts

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        target = urlsplit(newurl)
        if target.scheme != "https" or target.hostname not in self._hosts:
            raise VideoValidationError("redirecionamento fora do host permitido")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_redirects(url: str) -> None:
    """Confere que a página inicial não redireciona para outro domínio."""
    safe_url = validate_video_url(url)
    hosts = _hosts_for(safe_url)
    opener = urllib.request.build_opener(_AllowedRedirects(hosts))
    request = urllib.request.Request(safe_url, headers={"Range": "bytes=0-0"})  # noqa: S310
    try:
        response = opener.open(request, timeout=15)
    except urllib.error.HTTPError as error:
        if 300 <= error.code < 400:
            raise VideoValidationError("redirecionamento recusado") from None
        raise
    with response:
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname not in hosts:
            raise VideoValidationError("redirecionamento fora do host permitido")


def download(url: str, folder: Path, max_bytes: int = MAX_MEDIA_BYTES) -> dict[str, str]:
    """Baixa dois fluxos separados, sem config/cookies, com filtros e arquivos no temp."""
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import match_filter_func

    url = validate_video_url(url)
    hosts = _hosts_for(url)
    youtube = hosts is YOUTUBE_HOSTS
    _check_redirects(url)
    options = {
        # Reels são verticais (720x1280+): sem fluxo <=512, cai no menor vídeo disponível.
        "format": "bestvideo[height<=512]/worstvideo,bestaudio",
        "outtmpl": str(folder / "%(format_id)s.%(ext)s"),
        "noplaylist": True,
        "no_config": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "no_part": True,
        "max_filesize": max_bytes,
        "socket_timeout": 15,
        # `<=?` deixa passar quando o Instagram não informa a duração; o pipeline reconfere com PyAV.
        # YouTube sempre informa `duration`: sem ela (ou ao vivo) é recusado.
        "match_filter": match_filter_func(
            f"duration <= {MAX_VIDEO_SECONDS} & !is_live"
            if youtube
            else f"duration <=? {MAX_VIDEO_SECONDS}"
        ),
        "writeinfojson": False,
        "writethumbnail": False,
        "writesubtitles": False,
        "writeautomaticsub": False,
        "logger": _SilentLogger(),
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    if not isinstance(info, dict):
        raise ValueError("sem metadados")
    page = urlsplit(str(info.get("webpage_url", url)))
    if page.scheme != "https" or page.hostname not in hosts:
        raise VideoValidationError("redirecionamento fora do host permitido")
    duration = info.get("duration")
    if youtube and (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not 0 < duration <= MAX_VIDEO_SECONDS
    ):
        raise VideoValidationError("vídeo acima de 180 segundos")
    downloads = info.get("requested_downloads")
    if not isinstance(downloads, list):
        raise ValueError("sem arquivos")
    video_path = audio_path = None
    for item in downloads:
        if not isinstance(item, dict):
            continue
        path = Path(str(item.get("filepath", "")))
        if not path.is_file() or path.is_symlink() or path.stat().st_size > max_bytes:
            raise VideoValidationError("arquivo acima do limite")
        has_video = item.get("vcodec") not in {None, "none"}
        has_audio = item.get("acodec") not in {None, "none"}
        if has_video and not has_audio:
            video_path = path
        if has_audio and not has_video:
            audio_path = path
    if video_path is None or audio_path is None:
        raise ValueError("fluxos separados indisponíveis")
    caption = info.get("description")
    return {
        "video": str(video_path),
        "audio": str(audio_path),
        "caption": caption[:12_000] if isinstance(caption, str) else "",
    }


class _SilentLogger:
    """Descarta texto do downloader para que nunca chegue a logs da Ponte."""

    def debug(self, message: str) -> None:
        """Descarta diagnóstico do yt-dlp."""

    def warning(self, message: str) -> None:
        """Descarta aviso do yt-dlp."""

    def error(self, message: str) -> None:
        """Descarta erro do yt-dlp."""


def main() -> None:
    """Lê pedido JSON por stdin e escreve apenas caminhos e legenda em stdout."""
    try:
        data = json.loads(sys.stdin.read())
        url, folder, size = data["url"], Path(data["folder"]), data["max_bytes"]
        result = download(url, folder, size)
        # UTF-8 explícito: no Windows o stdout de pipe usa cp1252 e a Ponte lê UTF-8.
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
        sys.stdout.flush()
    except Exception:
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
