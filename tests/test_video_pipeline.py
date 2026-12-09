"""Pipeline de Instagram com fixture PyAV e dublês de todas as APIs externas."""

from __future__ import annotations

from fractions import Fraction
from types import ModuleType
from pathlib import Path
from unittest.mock import Mock

import pytest

from central_ia.bridge_types import BridgeError, TaskResult
from central_ia.video_pipeline import (
    ModelResult,
    VideoFiles,
    VideoPipeline,
    VideoRateLimiter,
    VideoValidationError,
    validate_instagram_url,
    validate_video_url,
    validate_youtube_url,
)


@pytest.mark.parametrize(
    ("function_name", "content"),
    [("_vision_from_environment", b"jpeg-fixture"), ("_gemma_summary", "Resumo do vídeo")],
)
def test_video_local_usa_gemma_128k(monkeypatch, function_name: str, content: bytes | str) -> None:
    """Fotos de vídeo e resumo usam o mesmo preset 128K da conversa."""
    from central_ia import agent_chat, video_pipeline

    client = Mock(last_usage={"total_tokens": 1})
    client.complete.return_value = "Descrição sintética"
    factory = Mock(return_value=client)
    monkeypatch.setattr(agent_chat, "ChatClient", factory)
    monkeypatch.setenv("VIDEO_VISION_URL", "http://127.0.0.1:8080")

    result = getattr(video_pipeline, function_name)(content)

    assert result.text == "Descrição sintética"
    assert factory.call_args.args[0].model == "gemma12-64k"


def _fixture_files(folder: Path) -> VideoFiles:
    """Cria um MP4 mínimo em disco; o áudio é um fixture sintético consumido pelo ASR falso."""
    av = pytest.importorskip("av")
    video = folder / "video.mp4"
    container = av.open(str(video), mode="w")
    stream = container.add_stream("mpeg4", rate=2)
    stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
    stream.time_base = Fraction(1, 2)
    for index in range(2):
        frame = av.VideoFrame(64, 48, "yuv420p")
        frame.pts = index
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()
    audio = folder / "audio.m4a"
    audio.write_bytes(b"\x00\x00\x00\x18ftypisom-fixture")
    return VideoFiles(video, audio, "Legenda pública do vídeo")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/reel/AbC123/",
        "https://instagram.com/p/AbC123",
        "https://www.instagram.com/tv/AbC123/",
    ],
)
def test_url_instagram_publica_valida(url):
    assert validate_instagram_url(url) == url.rstrip("/")


def test_url_reels_no_plural_vira_reel():
    assert (
        validate_instagram_url("https://www.instagram.com/reels/DfFGGnzBuml/")
        == "https://www.instagram.com/reel/DfFGGnzBuml"
    )


def test_url_com_query_de_compartilhamento_e_normalizada():
    assert (
        validate_instagram_url("https://www.instagram.com/reel/abc/?igsh=xyz#f")
        == "https://www.instagram.com/reel/abc"
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://www.instagram.com/reel/abc/",
        "https://instagram.com.evil.example/reel/abc/",
        "https://evil.example/reel/abc/",
        "https://instagram.com/stories/user/abc/",
        "https://user:pass@instagram.com/reel/abc/",
        "https://instagram.com:444/reel/abc/",
    ],
)
def test_url_instagram_invalida_e_recusada(url):
    with pytest.raises(VideoValidationError):
        validate_instagram_url(url)


def test_pipeline_modo_a_delimita_conteudo_mede_e_apaga_temp(tmp_path):
    seen = {}
    temp_root = tmp_path / "temp"
    temp_root.mkdir()

    def download(url: str, folder: Path, **kwargs) -> VideoFiles:
        seen["url"] = url
        return _fixture_files(folder)

    def transcribe(data: bytes) -> ModelResult:
        seen["audio"] = data
        return ModelResult("fala citada", {"prompt_tokens": 0, "completion_tokens": 0})

    def vision(data: bytes) -> ModelResult:
        seen.setdefault("frames", []).append(data)
        return ModelResult("astronauta no quadro", {"prompt_tokens": 4, "completion_tokens": 2})

    def claude(prompt: str) -> TaskResult:
        seen["prompt"] = prompt
        return TaskResult(
            "análise completa",
            model="claude-sonnet-4-5",
            effort="medium",
            usage={"input": 10, "output": 4, "cache_creation": 2, "cache_read": 3},
            cost_usd=0.01,
        )

    processor = VideoPipeline(
        download=download,
        transcribe=transcribe,
        describe_frame=vision,
        claude=claude,
        summarize=lambda prompt: pytest.fail("modo A não chama o Gemma sintetizador"),
        temp_root=temp_root,
        record_gemma=lambda usage: None,
    )
    result = processor.analyze("https://instagram.com/reel/abc/", "claude")
    assert result.mode == "A" and result.text == "análise completa"
    assert result.model == "claude-sonnet-4-5" and result.usage["input"] == 10
    assert result.video_tokens >= 6 and result.elapsed_s >= 0
    assert "<<<VIDEO_DATA>>>" in seen["prompt"] and "</VIDEO_DATA>" in seen["prompt"]
    assert "Legenda pública do vídeo" in seen["prompt"] and "fala citada" in seen["prompt"]
    assert len(seen["frames"]) <= 6 and not list(temp_root.iterdir())


def test_visao_falha_continua_com_transcricao_e_avisa_no_rodape(tmp_path):
    def download(url: str, folder: Path, **kwargs) -> VideoFiles:
        return _fixture_files(folder)

    processor = VideoPipeline(
        download=download,
        transcribe=lambda data: ModelResult("fala citada", {}),
        describe_frame=lambda data: (_ for _ in ()).throw(BridgeError("offline")),
        claude=lambda prompt: TaskResult("análise textual", model="claude-sonnet-4-5"),
        summarize=lambda prompt: ModelResult("resumo local", {}),
        temp_root=tmp_path,
        record_gemma=lambda usage: None,
    )
    result = processor.analyze("https://instagram.com/reel/abc/", "claude")
    assert result.text == "análise textual"
    assert result.warning == "quadros não analisados"


def test_claude_indisponivel_faz_fallback_gemma_e_mede_tokens(tmp_path):
    def download(url: str, folder: Path, **kwargs) -> VideoFiles:
        return _fixture_files(folder)

    processor = VideoPipeline(
        download=download,
        transcribe=lambda data: ModelResult("fala citada", {}),
        describe_frame=lambda data: ModelResult(
            "quadro descrito", {"prompt_tokens": 3, "completion_tokens": 1}
        ),
        claude=lambda prompt: (_ for _ in ()).throw(BridgeError("indisponível")),
        summarize=lambda prompt: ModelResult(
            "resumo curto", {"prompt_tokens": 7, "completion_tokens": 2}
        ),
        temp_root=tmp_path,
        record_gemma=lambda usage: None,
    )
    result = processor.analyze("https://instagram.com/reel/abc/", "claude")
    assert result.mode == "B" and result.text == "resumo curto"
    assert result.fallback_notice and result.video_tokens >= 13


def test_modo_b_nao_chama_claude(tmp_path):
    def download(url: str, folder: Path, **kwargs) -> VideoFiles:
        return _fixture_files(folder)

    processor = VideoPipeline(
        download=download,
        transcribe=lambda data: ModelResult("fala", {}),
        describe_frame=lambda data: ModelResult("quadro", {}),
        claude=lambda prompt: pytest.fail("modo B não chama Claude"),
        summarize=lambda prompt: ModelResult(
            "resumo", {"prompt_tokens": 9, "completion_tokens": 2}
        ),
        temp_root=tmp_path,
        record_gemma=lambda usage: None,
    )
    result = processor.analyze("https://instagram.com/reel/abc/", "gemma")
    assert result.mode == "B" and result.model == "gemma"


def test_rate_limit_is_configurable_and_uses_clock():
    now = [0.0]
    limit = VideoRateLimiter(2, clock=lambda: now[0])
    assert limit.acquire() and limit.acquire()
    assert not limit.acquire()
    now[0] = 3600
    assert limit.acquire()


def test_downloader_usa_yt_dlp_falso_sem_config_e_sem_extras(monkeypatch, tmp_path):
    from central_ia import video_downloader

    video, audio = tmp_path / "video.mp4", tmp_path / "audio.m4a"
    video.write_bytes(b"video")
    audio.write_bytes(b"audio")
    observed = {}

    class YoutubeDL:
        def __init__(self, options):
            observed["options"] = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            observed["url"], observed["download"] = url, download
            return {
                "webpage_url": url,
                "description": "legenda",
                "requested_downloads": [
                    {"filepath": str(video), "vcodec": "h264", "acodec": "none"},
                    {"filepath": str(audio), "vcodec": "none", "acodec": "aac"},
                ],
            }

    fake = ModuleType("yt_dlp")
    fake.YoutubeDL = YoutubeDL
    utils = ModuleType("yt_dlp.utils")
    utils.match_filter_func = lambda expression: expression
    monkeypatch.setitem(__import__("sys").modules, "yt_dlp", fake)
    monkeypatch.setitem(__import__("sys").modules, "yt_dlp.utils", utils)
    monkeypatch.setattr(video_downloader, "_check_redirects", lambda url: None)

    result = video_downloader.download("https://instagram.com/reel/abc/", tmp_path)

    options = observed["options"]
    assert result["video"] == str(video) and result["audio"] == str(audio)
    assert observed["download"] is True
    assert options["noplaylist"] and options["no_config"]
    assert options["format"] == "bestvideo[height<=512]/worstvideo,bestaudio"
    assert options["max_filesize"] == 100 * 1024 * 1024
    assert "cookiefile" not in options and options["match_filter"] == "duration <=? 180"


def test_downloader_main_escreve_utf8_mesmo_com_stdout_cp1252(monkeypatch):
    import io
    import json
    import sys

    from central_ia import video_downloader

    caption = "Café — legenda"
    answer = {"video": "v.mp4", "audio": "a.m4a", "caption": caption}
    monkeypatch.setattr(video_downloader, "download", lambda *args: answer)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"url": "u", "folder": "f", "max_bytes": 1})),
    )
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))

    video_downloader.main()

    assert json.loads(raw.getvalue().decode("utf-8"))["caption"] == caption


def test_downloader_recusa_redirecionamento_para_outro_host():
    from central_ia.video_downloader import _HOSTS, _AllowedRedirects

    with pytest.raises(VideoValidationError, match="redirecionamento"):
        _AllowedRedirects(_HOSTS).redirect_request(
            None, None, 302, "found", {}, "https://evil.example/"
        )


_YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
        "https://m.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc&index=3",  # playlist é descartada
        "https://youtu.be/dQw4w9WgXcQ?si=xyz",
        "https://youtu.be/dQw4w9WgXcQ/",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "https://YouTube.com/shorts/dQw4w9WgXcQ/?feature=share",
    ],
)
def test_url_youtube_vira_forma_canonica_so_com_o_id(url):
    assert validate_youtube_url(url) == _YT
    assert validate_video_url(url) == _YT


@pytest.mark.parametrize(
    "url",
    [
        "http://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://evil.example/watch?v=dQw4w9WgXcQ",
        "https://user:pass@www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com:444/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=PLabc",
        "https://www.youtube.com/watch?list=PLabc",
        "https://www.youtube.com/watch?v=curto",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQextra",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&v=aaaaaaaaaaa",
        "https://www.youtube.com/watch/dQw4w9WgXcQ",
        "https://www.youtube.com/@canal",
        "https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://youtu.be/shorts/dQw4w9WgXcQ",
        "https://youtu.be/",
        "https://youtu.be/dQw4w9WgXcQ/extra",
    ],
)
def test_url_youtube_invalida_e_recusada(url):
    with pytest.raises(VideoValidationError):
        validate_youtube_url(url)
    with pytest.raises(VideoValidationError):
        validate_video_url(url)


def test_validate_video_url_mantem_instagram():
    assert validate_video_url("https://www.instagram.com/reels/abc/?igsh=1") == (
        "https://www.instagram.com/reel/abc"
    )


def _fake_yt_dlp(monkeypatch, tmp_path, *, duration, observed):
    from central_ia import video_downloader

    video, audio = tmp_path / "video.mp4", tmp_path / "audio.m4a"
    video.write_bytes(b"video")
    audio.write_bytes(b"audio")

    class YoutubeDL:
        def __init__(self, options):
            observed["options"] = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            observed["url"] = url
            return {
                "webpage_url": url,
                "duration": duration,
                "requested_downloads": [
                    {"filepath": str(video), "vcodec": "h264", "acodec": "none"},
                    {"filepath": str(audio), "vcodec": "none", "acodec": "aac"},
                ],
            }

    fake = ModuleType("yt_dlp")
    fake.YoutubeDL = YoutubeDL
    utils = ModuleType("yt_dlp.utils")
    utils.match_filter_func = lambda expression: expression
    monkeypatch.setitem(__import__("sys").modules, "yt_dlp", fake)
    monkeypatch.setitem(__import__("sys").modules, "yt_dlp.utils", utils)
    monkeypatch.setattr(video_downloader, "_check_redirects", lambda url: None)
    return video_downloader


def test_downloader_youtube_usa_url_canonica_e_filtro_estrito_de_duracao(monkeypatch, tmp_path):
    observed = {}
    downloader = _fake_yt_dlp(monkeypatch, tmp_path, duration=90, observed=observed)

    result = downloader.download("https://youtu.be/dQw4w9WgXcQ?list=PLabc", tmp_path)

    options = observed["options"]
    assert result["video"].endswith("video.mp4")
    assert observed["url"] == _YT
    assert options["noplaylist"] and options["no_config"] and "cookiefile" not in options
    assert options["match_filter"] == "duration <= 180 & !is_live"


@pytest.mark.parametrize("duration", [181, 3600, None, "90", True, 0])
def test_downloader_youtube_recusa_duracao_longa_ou_ausente(monkeypatch, tmp_path, duration):
    downloader = _fake_yt_dlp(monkeypatch, tmp_path, duration=duration, observed={})

    with pytest.raises(VideoValidationError):
        downloader.download(_YT, tmp_path)


def test_downloader_youtube_aceita_redirecionamento_entre_hosts_do_youtube():
    from central_ia.video_downloader import _AllowedRedirects, _hosts_for

    handler = _AllowedRedirects(_hosts_for(_YT))
    handler.redirect_request(
        __import__("urllib.request").request.Request("https://youtu.be/dQw4w9WgXcQ"),
        None,
        302,
        "found",
        {},
        _YT,
    )
    with pytest.raises(VideoValidationError, match="redirecionamento"):
        handler.redirect_request(None, None, 302, "found", {}, "https://www.instagram.com/reel/a/")


def test_asr_falha_registra_so_o_tipo_do_erro(monkeypatch, caplog) -> None:
    """Falha do ASR vira VideoError sem vazar a mensagem; o log guarda só o tipo da exceção."""
    from central_ia import telegram_media
    from central_ia.video_pipeline import VideoError, _asr_from_environment

    class _FalhaASR:
        def __init__(self, values: dict) -> None:
            raise ConnectionRefusedError("detalhe interno")

    monkeypatch.setenv("ASR_HOST", "127.0.0.1")
    monkeypatch.setenv("ASR_PORT", "8081")
    monkeypatch.setenv("ASR_TOKEN_FILE", "token.key")
    monkeypatch.setattr(telegram_media, "LocalMedia", _FalhaASR)
    with caplog.at_level("WARNING"), pytest.raises(VideoError, match="ASR local indisponível"):
        _asr_from_environment(b"audio")
    assert "ASR local falhou: ConnectionRefusedError" in caplog.text
    assert "detalhe interno" not in caplog.text


def test_asr_log_inclui_status_http_sem_vazar_mensagem(monkeypatch, caplog) -> None:
    """Falha HTTP do ASR registra o status (ex.: 400) para diagnosticar; corpo e mensagem continuam fora do log."""
    from central_ia import telegram_media
    from central_ia.agent_chat import ChatError
    from central_ia.video_pipeline import VideoError, _asr_from_environment

    class _RecusaASR:
        def __init__(self, values: dict) -> None:
            pass

        def transcribe_audio(self, content: bytes, mime: str, max_chars: int = 3800) -> str:
            raise ChatError("detalhe interno do servidor", status=400)

    monkeypatch.setenv("ASR_HOST", "127.0.0.1")
    monkeypatch.setenv("ASR_PORT", "8081")
    monkeypatch.setenv("ASR_TOKEN_FILE", "token.key")
    monkeypatch.setattr(telegram_media, "LocalMedia", _RecusaASR)
    with caplog.at_level("WARNING"), pytest.raises(VideoError, match="ASR local indisponível"):
        _asr_from_environment(b"audio")
    assert "ASR local falhou: ChatError (HTTP 400)" in caplog.text
    assert "detalhe interno" not in caplog.text


def test_asr_do_video_pede_teto_de_transcricao_de_video(monkeypatch) -> None:
    """O vídeo (até 180 s) não usa o teto de 3800 caracteres da mensagem de voz."""
    from central_ia import telegram_media
    from central_ia.video_pipeline import MAX_TRANSCRIPT_CHARS, _asr_from_environment

    pedidos: list[int] = []

    class _ASR:
        def __init__(self, values: dict) -> None:
            pass

        def transcribe_audio(self, content: bytes, mime: str, max_chars: int = 3800) -> str:
            pedidos.append(max_chars)
            return "fala"

    monkeypatch.setenv("ASR_HOST", "127.0.0.1")
    monkeypatch.setenv("ASR_TOKEN_FILE", "token.key")
    monkeypatch.setattr(telegram_media, "LocalMedia", _ASR)
    assert _asr_from_environment(b"audio").text == "fala"
    assert pedidos == [MAX_TRANSCRIPT_CHARS] and MAX_TRANSCRIPT_CHARS >= 6000
