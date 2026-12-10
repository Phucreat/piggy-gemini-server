from __future__ import annotations

import array
import asyncio
import io
import json
import logging
import re
import threading
import time
import uuid
import wave
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from audio_codec import (
    AudioLoudnessBooster,
    OpusToPcmDecoder,
    PcmToOpusEncoder,
    pack_xiaozhi_audio,
    unpack_xiaozhi_audio,
)
from config import ServerSettings
from mcp_bridge import VALID_EMOTIONS, DeviceMcpBridge
from persona_engine import CompanionProfileStore
from voice_and_music import (
    iter_stream_pcm24k_chunks,
    resolve_music_query,
    synthesize_custom_voice_pcm24k,
)

logger = logging.getLogger("piggy.session")

# Lưu trữ Session Resumption Handle theo địa chỉ MAC (hiệu lực tới 2 giờ sau khi ngắt kết nối)
SESSION_RESUMPTION_STORE: dict[str, tuple[str, float]] = {}
RESUMPTION_TTL_SEC = 7000.0
LAST_SESSION_ERROR: dict[str, Any] = {"error": "", "model_tried": "", "ts": 0}
# Đoạn ghi âm câu nói gần nhất mà server nhận từ Mic robot (để nghe lại kiểm tra Mic qua /api/mic.wav)
LAST_MIC_CLIPS: dict[str, dict[str, Any]] = {}
MAX_CLIP_SEC = 20


def pcm16_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…。！？\n])\s+")


def _sanitize_error_msg(err: Exception, secret: str = "") -> str:
    msg = f"{type(err).__name__}: {err}"
    if secret and len(secret) > 6:
        msg = msg.replace(secret, "***")
    return msg[:260]


def infer_emotion_from_text(text: str) -> str | None:
    """Phân tích nhanh cảm xúc dự phòng từ phụ đề tiếng Việt/Anh nếu model chưa gọi tool."""
    low = text.lower()
    if any(w in low for w in ["yêu", "thương", "cưng", "nhớ", "love", "tim", "hôn"]):
        return "loving"
    if any(w in low for w in ["haha", "hihi", "hì hì", "cười", "vui quá", "tuyệt vời"]):
        return "laughing"
    if any(w in low for w in ["buồn", "tiếc", "khóc", "tội nghiệp", "xin lỗi", "sad"]):
        return "sad"
    if any(w in low for w in ["giận", "tức", "hư quá", "angry", "bực"]):
        return "angry"
    if any(w in low for w in ["ngủ", "ngáp", "khò khò", "mệt", "sleep"]):
        return "sleepy"
    if any(w in low for w in ["ủa", "ồ", "wow", "thật sao", "bất ngờ", "ngạc nhiên"]):
        return "surprised"
    if any(w in low for w in ["hmm", "để xem", "suy nghĩ", "nghĩ xem"]):
        return "thinking"
    if any(w in low for w in ["ủn ỉn", "vui", "chào", "nhảy", "vẫy đuôi"]):
        return "happy"
    return None


class XiaozhiGeminiBridgeSession:
    """Điều phối phiên hội thoại hai chiều thời gian thực giữa ESP32-S3 Xiaozhi và Gemini 3.8 Live."""

    def __init__(
        self,
        websocket: WebSocket,
        cfg: ServerSettings,
        device_id: str,
        client_id: str,
        proto_version: int,
        profile_store: CompanionProfileStore | None = None,
    ) -> None:
        self.ws = websocket
        self.cfg = cfg
        self.device_id = device_id
        self.client_id = client_id
        self.proto_version = proto_version
        self.profile_store = profile_store
        self.session_id = f"piggy-{uuid.uuid4().hex[:10]}"

        self._ws_send_lock = asyncio.Lock()
        self._closed = False
        self._hello_received = asyncio.Event()
        self._device_supports_mcp = True
        self._device_supports_modern_mcp = True
        self._audio_format = "opus"  # "opus" (ESP-IDF Xiaozhi) hoặc "pcm16" (Arduino IDE Sketch)
        self._client_input_rate = cfg.input_sample_rate
        self._pcm_out_buf = bytearray()

        self.decoder = OpusToPcmDecoder(target_rate=cfg.input_sample_rate)
        self.encoder = PcmToOpusEncoder(
            sample_rate=cfg.output_sample_rate,
            frame_duration_ms=cfg.opus_frame_duration_ms,
        )
        self.booster = AudioLoudnessBooster(sample_rate=cfg.output_sample_rate)
        self.mcp = DeviceMcpBridge(self.send_ws_json)
        self.mcp.session_id = self.session_id

        # Hàng đợi đầu vào (PCM 16kHz / sự kiện điều khiển) & hàng đợi đầu ra (Opus 24kHz)
        self._in_events: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=400)
        self._out_opus_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=600)

        self._tts_active = False
        self._explicit_emotion_this_turn = False
        self._in_transcript_buf = ""
        self._out_transcript_buf = ""
        self._pending_tool_calls = 0
        self.last_emotion = "neutral"
        self.last_transcript = ""
        self.last_user_text = ""
        self.mic_peak = 0
        self.mic_bytes = 0
        self.mic_rate_hz = 0  # Tốc độ mẫu thực tế đo được (chuẩn = 24000 với bản Arduino); thấp hơn => rơi mẫu
        self._utt_buf = bytearray()
        self._utt_t0 = 0.0
        self._utt_t_last = 0.0

        # Trạng thái phát nhạc YouTube / Radio & Hybrid Custom Voice TTS
        self.now_playing_title: str = ""
        self._music_cancel: threading.Event | None = None
        self._music_task: asyncio.Task[Any] | None = None
        self._live_cast_active: bool = False
        self._fallback_native_pcm = bytearray()

    def _track_mic(self, pcm_in: bytes) -> None:
        """Thống kê mic + lưu lại câu nói để nghe kiểm tra (không gửi đi đâu ngoài Gemini)."""
        if len(pcm_in) < 2:
            return
        self.mic_bytes += len(pcm_in)
        arr = array.array("h", pcm_in[: len(pcm_in) // 2 * 2])
        self.mic_peak = max(abs(min(arr)), abs(max(arr)))
        if self._tts_active:
            return
        now = time.monotonic()
        if not self._utt_buf:
            self._utt_t0 = now
        self._utt_t_last = now
        if len(self._utt_buf) < MAX_CLIP_SEC * self._client_input_rate * 2:
            self._utt_buf.extend(pcm_in)

    def _save_mic_clip(self) -> None:
        if len(self._utt_buf) < self._client_input_rate // 5:  # < ~0.1s thì bỏ qua
            self._utt_buf.clear()
            return
        samples = len(self._utt_buf) // 2
        elapsed = self._utt_t_last - self._utt_t0
        if elapsed > 1.0:
            # Mỗi gói đến đều đặn theo thời gian thực -> samples/elapsed ~= tốc độ mẫu thật của mic
            self.mic_rate_hz = int(samples / elapsed)
        LAST_MIC_CLIPS[self.device_id] = {
            "pcm": bytes(self._utt_buf),
            "rate": self._client_input_rate,
            "ts": int(time.time()),
            "measured_rate_hz": self.mic_rate_hz,
            "peak": max(abs(v) for v in array.array("h", bytes(self._utt_buf))),
        }
        self._utt_buf.clear()

    async def send_ws_json(self, data: dict[str, Any]) -> None:
        if self._closed:
            return
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        async with self._ws_send_lock:
            if not self._closed:
                await self.ws.send_text(payload)

    async def send_ws_binary(self, raw_opus: bytes, timestamp_ms: int = 0) -> None:
        if self._closed:
            return
        framed = pack_xiaozhi_audio(raw_opus, self.proto_version, timestamp_ms)
        async with self._ws_send_lock:
            if not self._closed:
                await self.ws.send_bytes(framed)

    async def inject_text_prompt(self, text: str) -> None:
        """Cho phép gửi văn bản trực tiếp từ Dashboard máy tính để Lợn Con nói/biểu diễn."""
        await self.stop_music(notify_device=False)
        await self._in_events.put(("text", text))

    def _get_voice_profile(self) -> dict[str, Any]:
        if self.profile_store is None:
            return {"engine": "live_native", "live_voice_name": self.cfg.gemini_voice}
        return self.profile_store.get_state().get("voice_profile", {})

    def _using_hybrid_tts(self) -> bool:
        vp = self._get_voice_profile()
        eng = str(vp.get("engine", "live_native"))
        if eng == "external_clone_tts":
            return bool(str(vp.get("external_tts_url", "")).strip())
        if eng == "gemini_custom_tts":
            return bool(str(vp.get("gemini_custom_voice_id", "")).strip())
        return False

    async def _enqueue_pcm24k(self, pcm24k: bytes) -> None:
        if not pcm24k:
            return
        vp = self._get_voice_profile()
        gain_pct = int(vp.get("speaker_gain_pct", 280) or 280)
        agc_on = bool(vp.get("speaker_agc", True))
        boosted = self.booster.process_pcm16(pcm24k, gain_pct=gain_pct, enable_agc=agc_on)

        await self._start_tts_if_needed()
        if self._audio_format == "pcm16":
            self._pcm_out_buf.extend(boosted)
            frame_bytes = self.encoder.frame_bytes  # 2880 bytes = 60ms @ 24kHz
            while len(self._pcm_out_buf) >= frame_bytes:
                chunk = bytes(self._pcm_out_buf[:frame_bytes])
                del self._pcm_out_buf[:frame_bytes]
                await self._out_opus_queue.put(chunk)
        else:
            for opus_pkt in self.encoder.feed_pcm(boosted):
                await self._out_opus_queue.put(opus_pkt)

    async def _speak_hybrid_sentence(self, sentence: str) -> None:
        clean = sentence.strip()
        if not clean:
            return
        vp = self._get_voice_profile()
        try:
            pcm = await synthesize_custom_voice_pcm24k(self.cfg.gemini_api_key, clean, vp)
            if pcm:
                self._fallback_native_pcm.clear()
                await self._enqueue_pcm24k(pcm)
                return
        except Exception as exc:
            logger.warning("[%s] Hybrid Custom TTS lỗi (%s) -> dùng giọng Live dự phòng", self.device_id, exc)

        if self._fallback_native_pcm:
            fb = bytes(self._fallback_native_pcm)
            self._fallback_native_pcm.clear()
            await self._enqueue_pcm24k(fb)

    async def stop_music(self, notify_device: bool = True) -> None:
        was_playing = (
            bool(self.now_playing_title)
            or self._live_cast_active
            or (self._music_task is not None and not self._music_task.done())
        )
        self._live_cast_active = False
        if self._music_cancel is not None:
            self._music_cancel.set()
        if self._music_task is not None and not self._music_task.done():
            self._music_task.cancel()
            try:
                await self._music_task
            except (asyncio.CancelledError, Exception):
                pass
        self._music_task = None
        self._music_cancel = None
        self.now_playing_title = ""
        if was_playing:
            self._clear_downlink_audio()
            if notify_device and self._tts_active:
                self._tts_active = False
                await self.send_ws_json(
                    {"session_id": self.session_id, "type": "tts", "state": "stop"}
                )

    async def start_music(self, query: str, wait_for_intro: bool = False) -> dict[str, Any]:
        """Tìm và phát nhạc YouTube / Radio trực tiếp ra loa robot ở chuẩn 24kHz."""
        await self.stop_music(notify_device=False)
        info = await resolve_music_query(query)
        cancel_ev = threading.Event()
        self._music_cancel = cancel_ev
        title = info["title"]
        self.now_playing_title = title

        async def _runner() -> None:
            try:
                if wait_for_intro:
                    # Chờ AI nói xong câu giới thiệu ngắn trước khi đổ nhạc vào hàng đợi loa
                    t0 = time.monotonic()
                    while (self._tts_active or not self._out_opus_queue.empty()) and (
                        time.monotonic() - t0 < 9.0
                    ):
                        if cancel_ev.is_set() or self._closed:
                            return
                        await asyncio.sleep(0.12)
                    await asyncio.sleep(0.15)

                if cancel_ev.is_set() or self._closed:
                    return

                await self.send_ws_json(
                    {"session_id": self.session_id, "type": "llm", "emotion": "happy"}
                )
                # Vẫy đuôi nhịp nhàng đón nhạc
                if "self__piggy__tail" in self.mcp.gemini_to_mcp:
                    asyncio.create_task(
                        self.mcp.call_device_tool("self__piggy__tail", {"mode": "wag", "cycles": 5})
                    )

                await self._start_tts_if_needed()
                await self.send_ws_json(
                    {
                        "session_id": self.session_id,
                        "type": "tts",
                        "state": "sentence_start",
                        "text": f"🎵 {title[:42]}",
                    }
                )
                async for pcm_chunk in iter_stream_pcm24k_chunks(
                    info["stream_url"], info.get("headers"), cancel_ev
                ):
                    if cancel_ev.is_set() or self._closed:
                        break
                    await self._enqueue_pcm24k(pcm_chunk)

                if not cancel_ev.is_set() and not self._closed:
                    await self._finish_tts_if_needed()
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning("[%s] Lỗi khi phát nhạc '%s': %s", self.device_id, title, exc)
            finally:
                cancel_ev.set()
                if self.now_playing_title == title:
                    self.now_playing_title = ""

        self._music_task = asyncio.create_task(_runner())
        return info

    async def play_uploaded_pcm24k(self, title: str, pcm24k: bytes) -> None:
        """Phát file nhạc MP3/M4A/WAV do người dùng tải lên từ máy tính/điện thoại ra loa Robot."""
        await self.stop_music(notify_device=False)
        cancel_ev = threading.Event()
        self._music_cancel = cancel_ev
        clean_title = (title or "Nhạc tải lên")[:60]
        self.now_playing_title = clean_title

        async def _file_runner() -> None:
            try:
                await self.send_ws_json(
                    {"session_id": self.session_id, "type": "llm", "emotion": "happy"}
                )
                await self._start_tts_if_needed()
                await self.send_ws_json(
                    {
                        "session_id": self.session_id,
                        "type": "tts",
                        "state": "sentence_start",
                        "text": f"🎵 {clean_title[:42]}",
                    }
                )
                step = 2880  # 60ms @ 24kHz
                for off in range(0, len(pcm24k), step):
                    if cancel_ev.is_set() or self._closed:
                        break
                    # Giữ hàng đợi không vượt quá ~3 giây để bấm Dừng Nhạc phản hồi ngay lập tức
                    while self._out_opus_queue.qsize() > 45 and not cancel_ev.is_set() and not self._closed:
                        await asyncio.sleep(0.05)
                    await self._enqueue_pcm24k(pcm24k[off : off + step])
                if not cancel_ev.is_set() and not self._closed:
                    await self._finish_tts_if_needed()
            except asyncio.CancelledError:
                pass
            finally:
                cancel_ev.set()
                if self.now_playing_title == clean_title:
                    self.now_playing_title = ""

        self._music_task = asyncio.create_task(_file_runner())

    async def start_live_cast(self, title: str = "Tab YouTube / Trình duyệt") -> None:
        """Mở kênh truyền âm thanh trực tiếp thời gian thực từ Tab trình duyệt của người dùng ra loa Robot."""
        await self.stop_music(notify_device=False)
        self._live_cast_active = True
        self.now_playing_title = title[:60]
        await self.send_ws_json(
            {"session_id": self.session_id, "type": "llm", "emotion": "happy"}
        )
        await self._start_tts_if_needed()
        await self.send_ws_json(
            {
                "session_id": self.session_id,
                "type": "tts",
                "state": "sentence_start",
                "text": f"🖥️ {self.now_playing_title[:40]}",
            }
        )

    async def feed_live_cast_pcm24k(self, pcm24k_chunk: bytes) -> bool:
        """Nhận khung PCM16 24kHz trực tiếp từ trình duyệt; trả False nếu người dùng/robot đã bấm dừng."""
        if not self._live_cast_active or self._closed:
            return False
        # Chống trễ tích luỹ nếu mạng giật (giữ độ trễ < 0.8s)
        if self._out_opus_queue.qsize() > 14:
            return True
        await self._enqueue_pcm24k(pcm24k_chunk)
        return True

    def _clear_downlink_audio(self) -> None:
        self.encoder.reset()
        self.booster.reset()
        self._pcm_out_buf.clear()
        self._fallback_native_pcm.clear()
        while not self._out_opus_queue.empty():
            try:
                self._out_opus_queue.get_nowait()
                self._out_opus_queue.task_done()
            except asyncio.QueueEmpty:
                break

    async def _start_tts_if_needed(self) -> None:
        if not self._tts_active:
            self._save_mic_clip()
            self._tts_active = True
            await self.send_ws_json(
                {"session_id": self.session_id, "type": "tts", "state": "start"}
            )
            # Chờ 35ms để ESP32 kịp chuyển sang kDeviceStateSpeaking, không làm rơi khung Opus đầu
            await asyncio.sleep(0.035)

    async def _finish_tts_if_needed(self) -> None:
        if self._out_transcript_buf.strip():
            rem_sent = self._out_transcript_buf.strip()
            self._out_transcript_buf = ""
            if self._using_hybrid_tts():
                await self._speak_hybrid_sentence(rem_sent)
            await self.send_ws_json(
                {
                    "session_id": self.session_id,
                    "type": "tts",
                    "state": "sentence_start",
                    "text": rem_sent,
                }
            )
        self._fallback_native_pcm.clear()

        if self._audio_format == "opus":
            # Đẩy nốt phần đuôi PCM lẻ (<60ms) cuối câu
            for tail_pkt in self.encoder.flush_tail():
                await self._out_opus_queue.put(tail_pkt)
        elif self._pcm_out_buf:
            await self._out_opus_queue.put(bytes(self._pcm_out_buf))
            self._pcm_out_buf.clear()

        # Chờ phát hết các gói Opus trong hàng đợi trước khi báo tts:stop cho ESP32
        await self._out_opus_queue.join()
        if self._tts_active:
            await asyncio.sleep(0.12)
            self._tts_active = False
            await self.send_ws_json(
                {"session_id": self.session_id, "type": "tts", "state": "stop"}
            )
        self._explicit_emotion_this_turn = False

    async def _ws_reader_loop(self) -> None:
        """Đọc liên tục khung JSON điều khiển & khung Binary Opus từ ESP32-S3."""
        try:
            while not self._closed:
                msg = await self.ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break

                if "text" in msg and msg["text"] is not None:
                    await self._handle_device_json(msg["text"])
                elif "bytes" in msg and msg["bytes"] is not None:
                    if self._audio_format == "pcm16":
                        pcm_in = msg["bytes"]
                    else:
                        opus_pkt = unpack_xiaozhi_audio(msg["bytes"], self.proto_version)
                        pcm_in = self.decoder.decode(opus_pkt)
                    self._track_mic(pcm_in)
                    if pcm_in and not self._in_events.full():
                        await self._in_events.put(("audio", pcm_in))
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.debug("WS reader kết thúc (%s): %s", self.device_id, exc)
        finally:
            self._closed = True
            await self._in_events.put(("close", None))
            await self._out_opus_queue.put(None)

    async def _handle_device_json(self, raw_text: str) -> None:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            return

        msg_type = data.get("type")
        if msg_type == "hello":
            if "version" in data and isinstance(data["version"], int):
                self.proto_version = data["version"]
            features = data.get("features") or {}
            self._device_supports_mcp = bool(features.get("mcp", True))
            self._device_supports_modern_mcp = bool(features.get("mcp_20260728", True))
            audio_params = data.get("audio_params") or {}
            req_fmt = str(audio_params.get("format", "opus")).lower()
            if req_fmt in {"pcm16", "pcm"}:
                self._audio_format = "pcm16"
                self._client_input_rate = int(audio_params.get("sample_rate", 24000))
            else:
                self._audio_format = "opus"
                self._client_input_rate = self.cfg.input_sample_rate

            # Phản hồi hello ngay lập tức để ESP32 mở kênh âm thanh
            await self.send_ws_json(
                {
                    "type": "hello",
                    "transport": "websocket",
                    "session_id": self.session_id,
                    "audio_params": {
                        "format": self._audio_format,
                        "sample_rate": self.cfg.output_sample_rate,
                        "channels": 1,
                        "frame_duration": self.cfg.opus_frame_duration_ms,
                    },
                }
            )
            self._hello_received.set()

        elif msg_type == "mcp":
            payload = data.get("payload")
            if isinstance(payload, dict):
                self.mcp.handle_device_mcp_message(payload)

        elif msg_type == "listen":
            state = data.get("state")
            if state == "stop":
                if self._audio_format == "opus":
                    tail_pcm = self.decoder.flush()
                    if tail_pcm and not self._in_events.full():
                        await self._in_events.put(("audio", tail_pcm))
                self._save_mic_clip()
                # Hybrid VAD: báo ngay cho Gemini Live biết người dùng đã dứt câu
                await self._in_events.put(("audio_end", None))
            elif state == "detect":
                wake_text = data.get("text", "")
                logger.info("[%s] Đánh thức bằng Wake Word: %s", self.device_id, wake_text)

        elif msg_type == "abort":
            logger.info("[%s] Người dùng ngắt lời (abort): %s", self.device_id, data.get("reason"))
            await self.stop_music(notify_device=False)
            self._clear_downlink_audio()
            if self._tts_active:
                self._tts_active = False
                await self.send_ws_json(
                    {"session_id": self.session_id, "type": "tts", "state": "stop"}
                )

    async def _opus_pacer_loop(self) -> None:
        """Điều tiết tốc độ gửi các khung Opus 60ms đều đặn để bộ đệm RAM của ESP32 không bị tràn."""
        frame_sec = (self.cfg.opus_frame_duration_ms - 4) / 1000.0  # ~56ms cho khung 60ms
        next_deadline = time.monotonic()
        ts_ms = 0

        while not self._closed:
            pkt = await self._out_opus_queue.get()
            if pkt is None:
                self._out_opus_queue.task_done()
                break
            try:
                now = time.monotonic()
                if now < next_deadline:
                    await asyncio.sleep(next_deadline - now)
                    next_deadline += frame_sec
                else:
                    next_deadline = now + frame_sec

                await self.send_ws_binary(pkt, ts_ms)
                ts_ms += self.cfg.opus_frame_duration_ms
            finally:
                self._out_opus_queue.task_done()

    def _build_live_config(
        self,
        model_name: str | None = None,
        *,
        use_custom_vocab: bool = True,
        use_google_search: bool | None = None,
        non_blocking: bool = True,
    ) -> types.LiveConnectConfig:
        target_model = model_name or self.cfg.gemini_model
        enable_search = (
            self.cfg.enable_google_search if use_google_search is None else use_google_search
        )
        # Khôi phục bộ nhớ phiên trước nếu chưa quá 2 giờ
        resume_handle: str | None = None
        cached = SESSION_RESUMPTION_STORE.get(self.device_id)
        if cached and (time.time() - cached[1] < RESUMPTION_TTL_SEC):
            resume_handle = cached[0]
            logger.info("[%s] Khôi phục bộ nhớ hội thoại Gemini Live (Session Resumption)", self.device_id)

        vocab_terms = [
            "Xiaozhi",
            "Ủn Ỉn",
            "Piggy",
            "vẫy đuôi",
            "lắc mông",
            "ủi đất",
            "bắt tay",
            "nhún nhảy",
            "mở nhạc",
            "YouTube",
        ]
        if self.profile_store is not None:
            st_cur = self.profile_store.get_state()
            r_name = str(st_cur.get("robot_name", "")).strip()
            if r_name and r_name not in vocab_terms:
                vocab_terms.insert(0, r_name)
            dynamic_prompt = self.profile_store.build_system_prompt(self.cfg.system_prompt)
            live_voice = (
                str(st_cur.get("voice_profile", {}).get("live_voice_name", "")).strip()
                or self.cfg.gemini_voice
            )
        else:
            dynamic_prompt = self.cfg.system_prompt
            live_voice = self.cfg.gemini_voice

        in_asr = (
            types.AudioTranscriptionConfig(
                language_codes=["vi-VN"],
                custom_vocabulary=vocab_terms,
            )
            if use_custom_vocab
            else types.AudioTranscriptionConfig()
        )

        kwargs: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": types.Content(
                parts=[types.Part(text=dynamic_prompt)]
            ),
            "speech_config": types.SpeechConfig(
                # Khoá giọng đọc tiếng Việt (tránh model tự đoán sang Pháp/Tây Ban Nha khi tiếng mic kém)
                language_code="vi-VN",
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=live_voice
                    )
                )
            ),
            "input_audio_transcription": in_asr,
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "context_window_compression": types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            "session_resumption": types.SessionResumptionConfig(handle=resume_handle),
            "tools": self.mcp.build_gemini_tools(
                enable_google_search=enable_search, non_blocking=non_blocking
            ),
        }

        # Theo chuẩn Gemini 3.8 Live: chỉ bật thinking_config trên bản extended-thinking
        if "extended-thinking" in target_model:
            kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=self.cfg.thinking_level
            )

        return types.LiveConnectConfig(**kwargs)

    async def _gemini_uplink_loop(self, live_session: Any) -> None:
        while not self._closed:
            kind, payload = await self._in_events.get()
            if kind == "close":
                break
            if kind == "audio":
                # Không đẩy lại tiếng loa vọng vào mic khi ESP32 đang phát TTS
                if not self._tts_active:
                    await live_session.send_realtime_input(
                        audio=types.Blob(
                            data=payload,
                            mime_type=f"audio/pcm;rate={self._client_input_rate}",
                        )
                    )
            elif kind == "audio_end":
                if not self._tts_active:
                    await live_session.send_realtime_input(audio_stream_end=True)
            elif kind == "text":
                await live_session.send_realtime_input(text=str(payload))

    async def _dispatch_tool_calls(self, live_session: Any, tool_call: Any) -> None:
        calls = getattr(tool_call, "function_calls", None) or []
        if not calls:
            return

        self._pending_tool_calls += len(calls)
        responses: list[types.FunctionResponse] = []
        try:
            for call in calls:
                fn_name = call.name
                args = dict(call.args) if call.args else {}
                logger.info("[%s] Gemini gọi Tool: %s(%s)", self.device_id, fn_name, args)

                if fn_name == "set_piggy_emotion":
                    emo = str(args.get("emotion", "happy")).lower()
                    if emo not in VALID_EMOTIONS:
                        emo = "happy"
                    self.last_emotion = emo
                    self._explicit_emotion_this_turn = True
                    await self.send_ws_json(
                        {"session_id": self.session_id, "type": "llm", "emotion": emo}
                    )
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=fn_name,
                            response={"result": f"emotion set to {emo}"},
                        )
                    )
                elif fn_name == "save_user_memory":
                    saved_mem: dict[str, Any] = {}
                    if self.profile_store is not None:
                        saved_mem = self.profile_store.add_memory(
                            category=str(args.get("category", "tam_su")),
                            content=str(args.get("content", "")),
                            mood=str(args.get("mood", "")),
                        )
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=fn_name,
                            response={"result": "memory_saved", "item": saved_mem},
                        )
                    )
                elif fn_name == "play_music":
                    q = str(args.get("query", "radio:lofi")).strip()
                    try:
                        track = await self.start_music(q, wait_for_intro=True)
                        res_obj = {
                            "result": "playing",
                            "title": track.get("title", q),
                            "source": track.get("source", ""),
                        }
                    except Exception as m_exc:
                        res_obj = {"error": str(m_exc)}
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=fn_name,
                            response=res_obj,
                        )
                    )
                elif fn_name == "stop_music":
                    await self.stop_music(notify_device=True)
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=fn_name,
                            response={"result": "music_stopped"},
                        )
                    )
                else:
                    res = await self.mcp.call_device_tool(fn_name, args)
                    responses.append(
                        types.FunctionResponse(
                            id=call.id,
                            name=fn_name,
                            response=res,
                        )
                    )

            await live_session.send_tool_response(function_responses=responses)
        finally:
            self._pending_tool_calls = max(0, self._pending_tool_calls - len(calls))

    async def _gemini_downlink_loop(self, live_session: Any, active_model: str = "") -> None:
        is_extended_thinking = "extended-thinking" in (active_model or self.cfg.gemini_model)

        while not self._closed:
            async for message in live_session.receive():
                if self._closed:
                    break

                # 1. Cập nhật Session Resumption Handle để giữ trí nhớ xuyên các lần thức/ngủ
                if getattr(message, "session_resumption_update", None):
                    upd = message.session_resumption_update
                    if upd.resumable and upd.new_handle:
                        SESSION_RESUMPTION_STORE[self.device_id] = (upd.new_handle, time.time())

                # 2. Thực thi bất đồng bộ các lệnh điều khiển phần cứng MCP (4 chân, đuôi, màn hình)
                if getattr(message, "tool_call", None):
                    asyncio.create_task(self._dispatch_tool_calls(live_session, message.tool_call))

                content = getattr(message, "server_content", None)
                if content:
                    # Xử lý ngắt lời tự động từ phía Gemini VAD
                    if getattr(content, "interrupted", False) is True:
                        await self.stop_music(notify_device=False)
                        self._clear_downlink_audio()
                        if self._tts_active:
                            self._tts_active = False
                            await self.send_ws_json(
                                {"session_id": self.session_id, "type": "tts", "state": "stop"}
                            )
                        continue

                    # Transcript giọng nói của người dùng -> Hiển thị bong bóng STT
                    if getattr(content, "input_transcription", None):
                        in_txt = content.input_transcription.text or ""
                        if in_txt:
                            self._in_transcript_buf += in_txt

                    # Transcript giọng nói của Gemini -> Phụ đề trực tiếp lên màn tròn 1.28"
                    if getattr(content, "output_transcription", None):
                        out_txt = content.output_transcription.text or ""
                        if out_txt:
                            if self._in_transcript_buf.strip():
                                user_said = self._in_transcript_buf.strip()
                                self._in_transcript_buf = ""
                                logger.info("[%s] Chủ nhân: %s", self.device_id, user_said)
                                self.last_user_text = user_said
                                await self.send_ws_json(
                                    {"session_id": self.session_id, "type": "stt", "text": user_said}
                                )

                            self._out_transcript_buf += out_txt
                            self.last_transcript = self._out_transcript_buf.strip()

                            if not self._explicit_emotion_this_turn:
                                guessed = infer_emotion_from_text(self._out_transcript_buf)
                                if guessed and guessed != self.last_emotion:
                                    self.last_emotion = guessed
                                    await self.send_ws_json(
                                        {
                                            "session_id": self.session_id,
                                            "type": "llm",
                                            "emotion": guessed,
                                        }
                                    )

                            parts = _SENTENCE_SPLIT_RE.split(self._out_transcript_buf)
                            if len(parts) > 1:
                                hybrid_mode = self._using_hybrid_tts()
                                for sent in parts[:-1]:
                                    if sent.strip():
                                        if hybrid_mode:
                                            await self._speak_hybrid_sentence(sent.strip())
                                        await self._start_tts_if_needed()
                                        await self.send_ws_json(
                                            {
                                                "session_id": self.session_id,
                                                "type": "tts",
                                                "state": "sentence_start",
                                                "text": sent.strip(),
                                            }
                                        )
                                self._out_transcript_buf = parts[-1]

                    # Xử lý TẤT CẢ các part âm thanh 24kHz trong sự kiện model_turn
                    if getattr(content, "model_turn", None) and content.model_turn.parts:
                        hybrid_mode = self._using_hybrid_tts()
                        for part in content.model_turn.parts:
                            if getattr(part, "inline_data", None) and part.inline_data.data:
                                if hybrid_mode:
                                    # Giữ đệm giọng gốc dự phòng nếu Custom TTS Server ngoài tạm ngắt kết nối
                                    if len(self._fallback_native_pcm) < 24000 * 2 * 15:
                                        self._fallback_native_pcm.extend(part.inline_data.data)
                                else:
                                    await self._enqueue_pcm24k(part.inline_data.data)

                # 3. Kiểm tra kết thúc lượt nói để trả ESP32 về chế độ lắng nghe lượt kế tiếp
                status = getattr(message, "interaction_status", None)
                turn_done = bool(content and getattr(content, "turn_complete", False))

                if is_extended_thinking:
                    if status == "IDLE" and self._pending_tool_calls == 0:
                        await self._finish_tts_if_needed()
                else:
                    if turn_done and self._pending_tool_calls == 0:
                        await self._finish_tts_if_needed()

    async def run(self) -> None:
        reader_task = asyncio.create_task(self._ws_reader_loop())
        pacer_task = asyncio.create_task(self._opus_pacer_loop())

        try:
            await asyncio.wait_for(self._hello_received.wait(), timeout=10.0)

            if self._device_supports_mcp:
                await self.mcp.warmup_tools(supports_modern_hint=self._device_supports_modern_mcp)
            else:
                self.mcp._load_default_piggy_catalog()

            if not self.cfg.gemini_api_key or self.cfg.gemini_api_key == "your_gemini_api_key_here":
                logger.error("Chưa cấu hình GEMINI_API_KEY trong file .env!")
                await self.send_ws_json(
                    {
                        "session_id": self.session_id,
                        "type": "alert",
                        "status": "Thiếu API Key",
                        "message": "Hãy điền GEMINI_API_KEY vào file .env trên máy chủ",
                        "emotion": "sad",
                    }
                )
                await reader_task
                return

            client = genai.Client(
                api_key=self.cfg.gemini_api_key,
                http_options={"api_version": "v1beta"},
            )

            # Danh sách phương án thử kết nối thông minh (ưu tiên Gemini 3.8 Live đầy đủ,
            # tự động hạ cấp nhẹ nếu tài khoản Free Tier giới hạn custom_vocabulary / Google Search / model)
            primary = self.cfg.gemini_model
            candidates: list[tuple[str, bool, bool | None, bool]] = [
                (primary, True, None, "3.1-flash" not in primary),
                (primary, False, False, "3.1-flash" not in primary),
            ]
            for alt_model in (
                "gemini-3.8-live",
                "gemini-4-live",
                "gemini-3.1-flash-live-preview",
                "gemini-2.5-flash-native-audio-preview-12-2025",
            ):
                if alt_model != primary:
                    candidates.append((alt_model, False, False, "3.1-flash" not in alt_model))

            last_exc: Exception | None = None
            connected_ok = False
            handle_retry_done = False
            idx = 0
            while idx < len(candidates):
                chosen_model, use_vocab, use_search, use_nb = candidates[idx]
                idx += 1
                if self._closed or reader_task.done():
                    break
                try:
                    live_cfg = self._build_live_config(
                        chosen_model,
                        use_custom_vocab=use_vocab,
                        use_google_search=use_search,
                        non_blocking=use_nb,
                    )
                    logger.info(
                        "[%s] Đang mở phiên Gemini Live (%s, voice=%s, vocab=%s, search=%s)...",
                        self.device_id,
                        chosen_model,
                        self.cfg.gemini_voice,
                        use_vocab,
                        use_search,
                    )
                    async with client.aio.live.connect(
                        model=chosen_model, config=live_cfg
                    ) as live_session:
                        connected_ok = True
                        LAST_SESSION_ERROR["error"] = ""
                        LAST_SESSION_ERROR["model_tried"] = chosen_model
                        LAST_SESSION_ERROR["ts"] = int(time.time())

                        uplink_task = asyncio.create_task(self._gemini_uplink_loop(live_session))
                        downlink_task = asyncio.create_task(
                            self._gemini_downlink_loop(live_session, chosen_model)
                        )
                        done, pending = await asyncio.wait(
                            {reader_task, uplink_task, downlink_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for t in pending:
                            if t is not reader_task:
                                t.cancel()
                        for t in done:
                            if not t.cancelled() and t.exception():
                                raise t.exception()  # type: ignore[misc]
                        break
                except Exception as attempt_exc:
                    last_exc = attempt_exc
                    safe_err = _sanitize_error_msg(attempt_exc, self.cfg.gemini_api_key)
                    logger.warning(
                        "[%s] Kết nối thử %s thất bại (%s) -> thử cấu hình dự phòng...",
                        self.device_id,
                        chosen_model,
                        safe_err,
                    )
                    # Handle trí nhớ cũ đã hết hạn -> xoá đi để lần thử kế tiếp mở phiên mới sạch
                    if "session handle" in safe_err.lower() or "resumption" in safe_err.lower():
                        SESSION_RESUMPTION_STORE.pop(self.device_id, None)
                        logger.info("[%s] Xoá Session Resumption Handle hết hạn", self.device_id)
                        if not handle_retry_done:
                            # Thử lại đúng cấu hình đó một lần nữa, lần này không kèm handle cũ
                            handle_retry_done = True
                            connected_ok = False
                            idx -= 1
                            continue
                    # Nếu lỗi xác thực API Key (400/401/403 API_KEY_INVALID) thì dừng ngay không thử lại
                    if (
                        "API_KEY_INVALID" in safe_err
                        or "API key not valid" in safe_err
                        or "location is not supported" in safe_err
                    ):
                        break
                    if connected_ok:
                        # Đã từng vào phiên thoại rồi mới ngắt (ví dụ client đóng WS) -> không mở lại
                        break

            if not connected_ok and last_exc is not None:
                safe_msg = _sanitize_error_msg(last_exc, self.cfg.gemini_api_key)
                LAST_SESSION_ERROR["error"] = safe_msg
                LAST_SESSION_ERROR["model_tried"] = primary
                LAST_SESSION_ERROR["ts"] = int(time.time())
                logger.error("[%s] Không thể mở phiên Gemini Live: %s", self.device_id, safe_msg)
                await self.send_ws_json(
                    {
                        "session_id": self.session_id,
                        "type": "alert",
                        "status": "Loi Gemini AI",
                        "message": safe_msg[:80],
                        "emotion": "sad",
                    }
                )
                await asyncio.sleep(0.25)

        except asyncio.TimeoutError:
            logger.warning("[%s] Quá thời gian chờ gói hello từ thiết bị", self.device_id)
        except Exception as exc:
            safe_msg = _sanitize_error_msg(exc, self.cfg.gemini_api_key)
            LAST_SESSION_ERROR["error"] = safe_msg
            LAST_SESSION_ERROR["ts"] = int(time.time())
            logger.exception("[%s] Lỗi trong phiên Gemini Live: %s", self.device_id, safe_msg)
        finally:
            self._closed = True
            await self.stop_music(notify_device=False)
            await self._out_opus_queue.put(None)
            reader_task.cancel()
            pacer_task.cancel()
