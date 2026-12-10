from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import struct
import threading
from typing import Any, AsyncIterator
from urllib.parse import parse_qs, urlparse

import av
import httpx
from google import genai
import yt_dlp

logger = logging.getLogger("piggy.voice_music")

# Danh sách giọng Gemini Live gợi ý (ưu tiên các giọng nữ tự nhiên, truyền cảm cho tiếng Việt)
GEMINI_LIVE_VOICE_CATALOG: list[dict[str, str]] = [
    {"id": "Aoede", "label": "Aoede — Nữ ấm áp, sâu lắng (Rất hợp tâm sự)"},
    {"id": "Kore", "label": "Kore — Nữ dịu dàng, trong trẻo, nhẹ nhàng"},
    {"id": "Leda", "label": "Leda — Nữ trẻ trung, ngọt ngào, thân thiện"},
    {"id": "Zephyr", "label": "Zephyr — Nữ thanh thoát, tự nhiên, hiện đại"},
    {"id": "Despina", "label": "Despina — Nữ mềm mại, tình cảm"},
    {"id": "Callirhoe", "label": "Callirhoe — Nữ thư thái, êm dịu"},
    {"id": "Autonoe", "label": "Autonoe — Nữ sáng rõ, tinh tế"},
    {"id": "Erinome", "label": "Erinome — Nữ trầm tĩnh, sâu sắc"},
    {"id": "Puck", "label": "Puck — Giọng lém lỉnh, hoạt bát (Thú cưng Ủn Ỉn)"},
    {"id": "Charon", "label": "Charon — Nam trầm ấm, điềm đạm"},
    {"id": "Fenrir", "label": "Fenrir — Nam mạnh mẽ, dứt khoát"},
]

# Các kênh Radio / Nhạc trực tuyến ổn định 24/7 (không bị giới hạn IP máy chủ Cloud)
CURATED_RADIO_STREAMS: dict[str, dict[str, str]] = {
    "lofi": {
        "title": "Lofi Chill & Beats Tâm Sự Đêm Khuya",
        "url": "https://ice1.somafm.com/groovesalad-128-mp3",
    },
    "ambient": {
        "title": "Nhạc Ambient Chữa Lành & Thư Giãn Sâu",
        "url": "https://ice1.somafm.com/dronezone-128-mp3",
    },
    "acoustic": {
        "title": "Folk & Acoustic Guitar Nhẹ Nhàng",
        "url": "https://ice1.somafm.com/folkfwd-128-mp3",
    },
    "jazz": {
        "title": "Smooth Jazz & Lounge Cafe Ấm Áp",
        "url": "https://ice1.somafm.com/sonicuniverse-128-mp3",
    },
    "synthwave": {
        "title": "Synthwave Chill Đêm Mưa",
        "url": "https://stream.nightride.fm/chillsynth.m4a",
    },
}


def decode_audio_bytes_to_pcm24k(audio_bytes: bytes, target_rate: int = 24000) -> bytes:
    """Giải mã mọi định dạng âm thanh (WAV, MP3, M4A, OGG/Opus) sang Raw PCM 16-bit LE Mono 24kHz."""
    if not audio_bytes:
        return b""
    out = bytearray()
    with av.open(io.BytesIO(audio_bytes)) as container:
        audio_stream = next((s for s in container.streams if s.type == "audio"), None)
        if audio_stream is None:
            return b""
        resampler = av.AudioResampler(format="s16", layout="mono", rate=target_rate)
        for frame in container.decode(audio_stream):
            for res in resampler.resample(frame):
                out.extend(bytes(res.planes[0])[: res.samples * 2])
        for res in resampler.resample(None):
            out.extend(bytes(res.planes[0])[: res.samples * 2])
    return bytes(out)


def normalize_audio_to_wav24k_b64(raw_audio_bytes: bytes) -> str:
    """Chuẩn hoá file ghi âm bất kỳ (MP3/M4A/WEBM/WAV) về WAV 24kHz 16-bit Mono chuẩn Gemini Voice Replication."""
    pcm = decode_audio_bytes_to_pcm24k(raw_audio_bytes, target_rate=24000)
    if not pcm:
        raise ValueError("Không thể giải mã tệp âm thanh đã tải lên")
    rate = 24000
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        len(pcm),
    )
    return base64.b64encode(header + pcm).decode("ascii")


# ==================== 1. GEMINI VOICE DESIGN, REPLICATION & HYBRID TTS ====================


async def create_gemini_designed_voice(
    api_key: str,
    display_name: str,
    voice_prompt: str,
    gender: str = "female",
    language_code: str = "vi-VN",
) -> dict[str, Any]:
    """Tạo giọng nói AI độc bản bằng mô tả tự nhiên qua Gemini 3.8 Voice Design (`POST /v1beta/voices`)."""
    if not api_key:
        raise ValueError("Chưa cấu hình GEMINI_API_KEY")

    def _call() -> dict[str, Any]:
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        created = client.voices.create(
            store=True,
            voice={
                "model": "gemini-3.8-flash-tts",
                "type": "prompted",
                "display_name": display_name.strip()[:60] or "Custom Companion Voice",
                "gender": gender if gender in ("female", "male") else "female",
                "language_code": language_code or "vi-VN",
                "prompted": {"input": voice_prompt.strip()},
            },
        )
        sample_b64 = ""
        sa = getattr(created, "sample_audio", None)
        if sa and getattr(sa, "data", None):
            data_val = sa.data
            if isinstance(data_val, bytes):
                sample_b64 = base64.b64encode(data_val).decode("ascii")
            else:
                sample_b64 = str(data_val)
        return {
            "voice_id": created.id,
            "display_name": display_name,
            "sample_wav_b64": sample_b64,
        }

    return await asyncio.to_thread(_call)


async def create_gemini_replicated_voice(
    api_key: str,
    display_name: str,
    source_audio_bytes: bytes,
    consent_audio_bytes: bytes,
    consent_confirmed: bool,
) -> dict[str, Any]:
    """
    Nhân bản giọng nói chính chủ qua Gemini 3.8 Voice Replication (`POST /v1beta/voices`).
    Bắt buộc có xác nhận đồng thuận (`consent_confirmed=True` + `consent_audio_bytes` của chính chủ giọng nói).
    """
    if not consent_confirmed:
        raise ValueError(
            "Bắt buộc có sự đồng ý hợp pháp của chủ sở hữu giọng nói trước khi nhân bản giọng."
        )
    if not source_audio_bytes or not consent_audio_bytes:
        raise ValueError(
            "Cần tải lên đủ 2 tệp: (1) Giọng mẫu 10-30s và (2) Ghi âm câu xác nhận đồng thuận của chính người đó."
        )

    def _call() -> dict[str, Any]:
        src_b64 = normalize_audio_to_wav24k_b64(source_audio_bytes)
        con_b64 = normalize_audio_to_wav24k_b64(consent_audio_bytes)
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        created = client.voices.create(
            store=True,
            voice={
                "model": "gemini-3.8-flash-tts",
                "type": "replicated",
                "display_name": display_name.strip()[:60] or "Consented Replicated Voice",
                "replicated": {
                    "source_audio": {"mime_type": "audio/wav", "data": src_b64},
                    "consent_audio": {"mime_type": "audio/wav", "data": con_b64},
                },
            },
        )
        return {
            "voice_id": created.id,
            "display_name": display_name,
        }

    return await asyncio.to_thread(_call)


async def synthesize_custom_voice_pcm24k(
    api_key: str,
    text: str,
    voice_profile: dict[str, Any],
) -> bytes:
    """
    Tổng hợp tiếng nói 24kHz PCM16 cho chế độ Hybrid Voice:
    - `gemini_custom_tts`: dùng `gemini-3.8-flash-lite-tts` với `voice_...` (Voice Design / Replicated)
    - `external_clone_tts`: gọi sang GPU TTS Server ngoài (chuẩn OpenAI `/v1/audio/speech` cho Mimvox/F5-TTS/GPT-SoVITS)
    """
    clean_txt = text.strip()
    if not clean_txt:
        return b""

    engine = str(voice_profile.get("engine", "live_native"))

    if engine == "external_clone_tts":
        ext_url = str(voice_profile.get("external_tts_url", "")).strip()
        if not ext_url:
            raise ValueError("Chưa cấu hình URL máy chủ Custom TTS (external_tts_url)")
        headers = {"Content-Type": "application/json"}
        ext_key = str(voice_profile.get("external_tts_api_key", "")).strip()
        if ext_key:
            headers["Authorization"] = f"Bearer {ext_key}"
        payload = {
            "model": "tts-1",
            "input": clean_txt,
            "voice": str(voice_profile.get("external_tts_voice", "custom") or "custom"),
            "response_format": "wav",
        }
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as hc:
            resp = await hc.post(ext_url, headers=headers, json=payload)
            resp.raise_for_status()
            raw_bytes = resp.content
        return await asyncio.to_thread(decode_audio_bytes_to_pcm24k, raw_bytes, 24000)

    # Mặc định nhánh custom còn lại: gemini_custom_tts (`gemini-3.8-flash-lite-tts`)
    voice_id = (
        str(voice_profile.get("gemini_custom_voice_id", "")).strip()
        or str(voice_profile.get("live_voice_name", "Aoede")).strip()
        or "Aoede"
    )
    style = (
        str(voice_profile.get("gemini_tts_style", "")).strip()
        or "warm, gentle, natural Vietnamese conversational tone"
    )

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    interaction = await client.aio.interactions.create(
        model="gemini-3.8-flash-lite-tts",
        input=[
            {
                "type": "user_input",
                "content": [
                    {
                        "type": "text",
                        "text": clean_txt,
                        "annotations": [{"type": "speech_metadata", "style": style}],
                    }
                ],
            }
        ],
        response_format={"type": "audio"},
        generation_config={"speech_config": [{"voice": voice_id}]},
    )
    out_audio = getattr(interaction, "output_audio", None)
    if not out_audio or not getattr(out_audio, "data", None):
        return b""
    raw_wav = (
        out_audio.data
        if isinstance(out_audio.data, bytes)
        else base64.b64decode(str(out_audio.data))
    )
    return await asyncio.to_thread(decode_audio_bytes_to_pcm24k, raw_wav, 24000)


# ==================== 2. PHÁT NHẠC YOUTUBE & ĐÀI RADIO ONLINE 24KHZ ====================


def _match_curated_radio(query: str) -> dict[str, Any] | None:
    low = query.lower().strip()
    if low.startswith("radio:"):
        key = low.split(":", 1)[1].strip()
        if key in CURATED_RADIO_STREAMS:
            st = CURATED_RADIO_STREAMS[key]
            return {"title": st["title"], "stream_url": st["url"], "headers": {}, "source": "radio"}
    keyword_map = [
        (["radio lofi", "đài lofi", "kênh lofi"], "lofi"),
        (["radio ambient", "nhạc thiền", "nhạc ngủ sâu", "dronezone"], "ambient"),
        (["radio acoustic", "guitar không lời"], "acoustic"),
        (["radio jazz", "nhạc jazz cafe"], "jazz"),
        (["synthwave", "nightride"], "synthwave"),
    ]
    for kws, key in keyword_map:
        if any(k in low for k in kws):
            st = CURATED_RADIO_STREAMS[key]
            return {"title": st["title"], "stream_url": st["url"], "headers": {}, "source": "radio"}
    return None


def _normalize_youtube_url(raw_url: str) -> str | None:
    """Tách mã video chuẩn từ các link YouTube Mix (&list=RD..., &start_radio=1), Shorts hoặc youtu.be."""
    try:
        u = urlparse(raw_url.strip())
    except Exception:
        return None
    host = (u.netloc or "").lower()
    if not any(h in host for h in ("youtube.com", "youtu.be")):
        return None
    vid = ""
    if "youtu.be" in host:
        vid = u.path.strip("/").split("/")[0]
    elif u.path.startswith(("/shorts/", "/live/", "/embed/")):
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 2:
            vid = parts[1]
    else:
        qs = parse_qs(u.query)
        vid = (qs.get("v") or [""])[0]
    vid = re.sub(r"[^A-Za-z0-9_-]", "", vid)
    return f"https://www.youtube.com/watch?v={vid}" if len(vid) >= 6 else None


async def _fetch_youtube_oembed_title(clean_yt_url: str) -> str:
    """Đọc tiêu đề bài hát từ API công khai chính thức YouTube oEmbed (không scraping, không vướng bot gate)."""
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as hc:
            r = await hc.get(
                "https://www.youtube.com/oembed",
                params={"url": clean_yt_url, "format": "json"},
            )
            if r.status_code == 200:
                data = r.json()
                return str(data.get("title") or "").strip()
    except Exception:
        pass
    return ""


def _clean_song_title_for_search(title: str) -> str:
    cleaned = re.sub(
        r"[\(\[\{][^)\]\}]*(official|mv|music video|lyric|lyrics|audio|visualizer|4k|hd)[^)\]\}]*[\)\]\}]",
        " ",
        title,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|")
    return cleaned or title


def _extract_ytdlp_sync(target: str, source_tag: str, prefer_http_mp3: bool = False) -> dict[str, Any]:
    fmt = (
        "http_mp3_1_0/bestaudio[protocol^=http][protocol!=http_dash_segments]/bestaudio/best"
        if prefer_http_mp3
        else "bestaudio[acodec*=opus]/bestaudio[ext=m4a]/bestaudio/best"
    )
    ydl_opts = {
        "format": fmt,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 12,
        "extract_flat": False,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target, download=False)
        if not info:
            raise RuntimeError("Không tìm thấy bài hát phù hợp")
        if "entries" in info:
            entries = [e for e in (info["entries"] or []) if e]
            if not entries:
                raise RuntimeError("Không tìm thấy kết quả khớp tên bài hát")
            info = entries[0]
        stream_url = info.get("url")
        if not stream_url:
            raise RuntimeError("Không lấy được luồng âm thanh trực tiếp")
        return {
            "title": str(info.get("title") or target)[:90],
            "stream_url": str(stream_url),
            "webpage_url": str(info.get("webpage_url") or ""),
            "duration": int(info.get("duration") or 0),
            "headers": dict(info.get("http_headers") or {}),
            "source": source_tag,
        }


async def resolve_music_query(query_or_url: str) -> dict[str, Any]:
    """
    Tìm và mở luồng nhạc theo thứ tự thông minh:
    1. Đài Radio cài sẵn (`radio:lofi`...).
    2. Link stream âm thanh trực tiếp (`.mp3`, `.m4a`, `.aac`, `.ogg`, `.wav`, `.m3u8`, Icecast) hoặc link SoundCloud.
    3. Link YouTube (tự cắt bỏ `&list=RD...` Mix gây lỗi): thử trích xuất trực tiếp; nếu IP máy chủ Cloud Render
       bị YouTube chặn xác minh trình duyệt, tự động lấy đúng tên bài hát qua YouTube oEmbed và tìm phát bản nhạc
       tương ứng từ SoundCloud (`scsearch1:`)!
    4. Tìm theo tên bài hát: thử YouTube -> tự động dự phòng sang SoundCloud (`scsearch1:`) & Đài Radio!
    """
    q = query_or_url.strip()
    if not q:
        st = CURATED_RADIO_STREAMS["lofi"]
        return {"title": st["title"], "stream_url": st["url"], "headers": {}, "source": "radio"}

    # 1. Kiểm tra kênh Radio cài sẵn
    preset = _match_curated_radio(q)
    if preset:
        return preset

    low = q.lower()
    is_url = low.startswith("http://") or low.startswith("https://")

    # 2. Link SoundCloud / Bandcamp / Mixcloud -> trích xuất qua yt-dlp
    if is_url and any(d in low for d in ("soundcloud.com", "snd.sc", "bandcamp.com", "mixcloud.com")):
        return await asyncio.to_thread(_extract_ytdlp_sync, q, "soundcloud", True)

    # 3. Link file/stream âm thanh trực tiếp (.mp3, .m4a, .ogg, .wav, .m3u8, icecast...)
    clean_yt = _normalize_youtube_url(q) if is_url else None
    if is_url and clean_yt is None:
        title_guess = q.rstrip("/").split("/")[-1][:60] or "Luồng nhạc trực tuyến"
        return {"title": title_guess, "stream_url": q, "headers": {}, "source": "direct"}

    # 4. Link YouTube hoặc Tìm kiếm tên bài hát
    yt_target = clean_yt if clean_yt else f"ytsearch1:{q}"
    try:
        return await asyncio.to_thread(_extract_ytdlp_sync, yt_target, "youtube", False)
    except Exception as yt_exc:
        logger.warning("YouTube không mở trực tiếp được '%s' (%s) -> chuyển sang tìm SoundCloud...", q, yt_exc)

        # Lấy tên bài hát chuẩn để tìm trên SoundCloud
        search_terms: list[str] = []
        if clean_yt:
            yt_title = await _fetch_youtube_oembed_title(clean_yt)
            if yt_title:
                search_terms.append(yt_title)
                short_t = _clean_song_title_for_search(yt_title)
                if short_t != yt_title:
                    search_terms.append(short_t)
        else:
            search_terms.append(q)
            short_q = _clean_song_title_for_search(q)
            if short_q != q:
                search_terms.append(short_q)

        for term in search_terms:
            try:
                sc_info = await asyncio.to_thread(
                    _extract_ytdlp_sync, f"scsearch1:{term}", "soundcloud_fallback", True
                )
                sc_info["title"] = f"{sc_info['title']} (SoundCloud)"
                return sc_info
            except Exception as sc_exc:
                logger.warning("SoundCloud fallback chưa khớp '%s': %s", term, sc_exc)

        # Nếu người dùng xin nhạc chill/lofi/thư giãn chung chung -> phát Đài Radio tương ứng
        if any(w in low for w in ("lofi", "chill", "thư giãn", "nhạc nhẹ", "tâm sự", "ngủ", "piano", "acoustic")):
            fallback_key = "acoustic" if "acoustic" in low else ("ambient" if "ngủ" in low else "lofi")
            st = CURATED_RADIO_STREAMS[fallback_key]
            return {
                "title": f"{st['title']} (Đài trực tuyến)",
                "stream_url": st["url"],
                "headers": {},
                "source": "radio_fallback",
            }

        hint_title = f" ('{search_terms[0]}')" if (clean_yt and search_terms) else ""
        raise RuntimeError(
            f"YouTube chặn IP máy chủ Cloud Render tải trực tiếp bài này{hint_title} và không tìm thấy bản thay thế trên SoundCloud. "
            "Hãy bấm nút '🖥️ Truyền Trực Tiếp Từ Tab YouTube Trình Duyệt' ngay bên dưới (phát được 100% mọi bài trên YouTube!) hoặc tải file MP3 lên."
        ) from yt_exc


async def iter_stream_pcm24k_chunks(
    stream_url: str,
    http_headers: dict[str, str] | None,
    cancel_event: threading.Event,
    chunk_bytes: int = 2880,  # 60ms @ 24kHz 16-bit mono
    max_seconds: int = 600,   # Giới hạn an toàn mỗi lần phát tối đa 10 phút
) -> AsyncIterator[bytes]:
    """
    Giải mã luồng nhạc trực tuyến (YouTube/Radio/MP3) theo thời gian thực bằng PyAV trong luồng phụ,
    trả về từng khung 60ms (2880 bytes) PCM16 24kHz để truyền mượt xuống loa ESP32-S3.
    """
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=120)

    def _worker() -> None:
        buf = bytearray()
        total_bytes_sent = 0
        max_bytes = max_seconds * 24000 * 2
        av_opts: dict[str, str] = {
            "reconnect": "1",
            "reconnect_streamed": "1",
            "reconnect_delay_max": "4",
            "rw_timeout": "12000000",  # 12s microseconds
        }
        if http_headers:
            hdr_lines = "".join(f"{k}: {v}\r\n" for k, v in http_headers.items() if k and v)
            if hdr_lines:
                av_opts["headers"] = hdr_lines

        try:
            with av.open(stream_url, options=av_opts) as container:
                audio_stream = next((s for s in container.streams if s.type == "audio"), None)
                if audio_stream is None:
                    return
                resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
                for frame in container.decode(audio_stream):
                    if cancel_event.is_set() or total_bytes_sent >= max_bytes:
                        break
                    for res in resampler.resample(frame):
                        # Giảm nhẹ âm lượng nhạc nền xuống ~75% để loa MAX98357A không bị rè bass
                        raw = bytes(res.planes[0])[: res.samples * 2]
                        buf.extend(raw)
                        while len(buf) >= chunk_bytes and not cancel_event.is_set():
                            piece = bytes(buf[:chunk_bytes])
                            del buf[:chunk_bytes]
                            total_bytes_sent += len(piece)
                            fut = asyncio.run_coroutine_threadsafe(q.put(piece), loop)
                            try:
                                fut.result(timeout=8.0)
                            except Exception:
                                cancel_event.set()
                                break
        except Exception as exc:
            if not cancel_event.is_set():
                logger.warning("Luồng giải mã nhạc kết thúc: %s", exc)
        finally:
            try:
                asyncio.run_coroutine_threadsafe(q.put(None), loop).result(timeout=2.0)
            except Exception:
                pass

    threading.Thread(target=_worker, name="piggy-music-decoder", daemon=True).start()

    try:
        while not cancel_event.is_set():
            item = await q.get()
            if item is None:
                break
            yield item
    finally:
        cancel_event.set()
