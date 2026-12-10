from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import json
import logging
import socket
import time
from typing import Any
from urllib.parse import parse_qs

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from auth import SESSION_COOKIE_NAME, SESSION_TTL_SEC, AdminAuthManager, render_login_html
from config import settings
from gemini_session import (
    LAST_MIC_CLIPS,
    LAST_SESSION_ERROR,
    SESSION_RESUMPTION_STORE,
    XiaozhiGeminiBridgeSession,
    pcm16_to_wav,
)
from persona_engine import CompanionProfileStore, synthesize_persona_with_gemini
from portal_ui import render_portal_html
from voice_and_music import (
    create_gemini_designed_voice,
    create_gemini_replicated_voice,
    decode_audio_bytes_to_pcm24k,
    synthesize_custom_voice_pcm24k,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("piggy.server")

ACTIVE_SESSIONS: dict[str, XiaozhiGeminiBridgeSession] = {}
KNOWN_DEVICES: dict[str, dict[str, Any]] = {}
SERVER_STARTED_AT = time.time()

COMPANION_STORE = CompanionProfileStore(settings.data_dir / "companion_store.json")
AUTH_MANAGER = AdminAuthManager(
    store_path=settings.data_dir / "admin_auth.json",
    default_username=settings.admin_username,
    default_password=settings.admin_password,
)


def get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def resolve_public_base_urls(request: Request) -> tuple[str, str]:
    """
    Tự động nhận diện chuẩn cả mạng LAN (http/ws) lẫn Cloud Reverse Proxy như Render.com (https/wss)
    thông qua header `X-Forwarded-Proto` và `X-Forwarded-Host`.
    """
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = forwarded_proto or request.url.scheme.lower()
    ws_scheme = "wss" if scheme == "https" else "ws"
    http_scheme = "https" if scheme == "https" else "http"

    host_hdr = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or f"{get_lan_ip()}:{settings.port}"
    ).split(",")[0].strip()

    return f"{http_scheme}://{host_hdr}", f"{ws_scheme}://{host_hdr}"


async def _self_keep_alive_loop() -> None:
    """Tác vụ nền hỗ trợ tự ping URL công khai (kết hợp cùng cron-job.org / UptimeRobot trên Render)."""
    if not settings.keep_alive_url or settings.keep_alive_interval_sec <= 0:
        return
    target = settings.keep_alive_url.rstrip("/") + "/healthz"
    logger.info("Bật Keep-Alive tự động mỗi %ds tới: %s", settings.keep_alive_interval_sec, target)
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            await asyncio.sleep(settings.keep_alive_interval_sec)
            try:
                await client.get(target)
            except Exception as exc:
                logger.debug("Keep-alive ping lỗi nhẹ: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    keep_alive_task = asyncio.create_task(_self_keep_alive_loop())
    try:
        yield
    finally:
        keep_alive_task.cancel()


app = FastAPI(
    title="Piggy Companion AI Studio — Gemini 3.8 Live Server",
    version="2.0.0",
    lifespan=lifespan,
)


class SayRequest(BaseModel):
    device_id: str | None = None
    text: str


class MusicPlayRequest(BaseModel):
    device_id: str | None = None
    query: str


class MemoryAddRequest(BaseModel):
    category: str = "tam_su"
    content: str
    mood: str = ""


class VoiceDesignRequest(BaseModel):
    display_name: str = "Custom Companion Voice"
    gender: str = "female"
    voice_prompt: str


class VoiceReplicateRequest(BaseModel):
    display_name: str = "Consented Replicated Voice"
    source_b64: str
    consent_b64: str
    consent_confirmed: bool = False


class PasswordUpdateRequest(BaseModel):
    username: str
    password: str


class SpeakerBoostRequest(BaseModel):
    speaker_gain_pct: int = 280
    speaker_agc: bool = True


def _require_portal_auth(request: Request) -> None:
    AUTH_MANAGER.require_auth(request, fallback_api_token=settings.auth_token)


def _pick_active_session(device_id: str | None = None) -> XiaozhiGeminiBridgeSession:
    if not ACTIVE_SESSIONS:
        raise HTTPException(
            status_code=404,
            detail="Chưa có Robot nào đang mở kênh thoại (Hãy chạm Đầu robot để kết nối trước)",
        )
    target = (
        ACTIVE_SESSIONS.get(device_id.lower())
        if device_id
        else next(iter(ACTIVE_SESSIONS.values()))
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thiết bị đang kết nối")
    return target


# ==================== 1. ENDPOINT PHẦN CỨNG ROBOT & UPTIME BOT ====================


@app.get("/healthz")
@app.head("/healthz")
async def healthz() -> dict[str, Any]:
    """Endpoint siêu nhẹ (<1ms, tốn 0 token) dành riêng cho Bot đánh thức (cron-job.org / UptimeRobot)."""
    return {
        "ok": True,
        "uptime_sec": int(time.time() - SERVER_STARTED_AT),
        "active_sessions": len(ACTIVE_SESSIONS),
    }


@app.get("/xiaozhi/ota/")
@app.get("/xiaozhi/ota")
async def ota_health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "piggy-companion-ai-server",
        "model": settings.gemini_model,
        "active_sessions": len(ACTIVE_SESSIONS),
    }


@app.post("/xiaozhi/ota/")
@app.post("/xiaozhi/ota")
async def ota_config_endpoint(request: Request) -> JSONResponse:
    """Endpoint cấp phát cấu hình tự động chuẩn Xiaozhi OTA v2."""
    device_id = request.headers.get("device-id", "").strip().lower()
    client_id = request.headers.get("client-id", "").strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="Missing Device-Id header")

    if settings.allowed_macs and device_id not in settings.allowed_macs:
        logger.warning("Từ chối OTA cho MAC lạ: %s", device_id)
        raise HTTPException(status_code=403, detail="Device MAC not in ALLOWED_DEVICE_MACS")

    try:
        body = await request.json()
    except Exception:
        body = {}

    _, ws_base = resolve_public_base_urls(request)
    ws_url = f"{ws_base}/xiaozhi/v1/"

    board_info = body.get("board", {}) if isinstance(body, dict) else {}
    KNOWN_DEVICES[device_id] = {
        "device_id": device_id,
        "client_id": client_id,
        "board_type": board_info.get("type", "piggy-puppy-s3"),
        "ip": board_info.get("ip", request.client.host if request.client else ""),
        "last_seen": int(time.time()),
    }

    now_ms = int(time.time() * 1000)
    response_payload = {
        "websocket": {
            "url": ws_url,
            "token": settings.auth_token,
            "version": 1,
        },
        "server_time": {
            "timestamp": now_ms,
            "timezone_offset": 420,
        },
        "firmware": {
            "version": body.get("application", {}).get("version", "2.5.4")
            if isinstance(body, dict)
            else "2.5.4",
            "url": "",
        },
    }
    logger.info("Cấp cấu hình OTA -> WebSocket %s cho thiết bị %s", ws_url, device_id)
    return JSONResponse(response_payload)


@app.post("/xiaozhi/ota/activate")
async def ota_activate_endpoint() -> JSONResponse:
    return JSONResponse({"message": "Device activated", "device_id": 1})


@app.websocket("/xiaozhi/v1/")
@app.websocket("/xiaozhi/v1")
async def xiaozhi_websocket_endpoint(websocket: WebSocket) -> None:
    device_id = websocket.headers.get("device-id", f"anon-{id(websocket)}").strip().lower()

    if settings.allowed_macs and device_id not in settings.allowed_macs:
        logger.warning("Từ chối WebSocket MAC lạ: %s", device_id)
        await websocket.close(code=1008)
        return

    if settings.auth_token:
        auth_hdr = websocket.headers.get("authorization", "").strip()
        expected = f"Bearer {settings.auth_token}"
        if auth_hdr not in (expected, settings.auth_token):
            logger.warning("Từ chối kết nối WebSocket thiếu hoặc sai token từ %s", device_id)
            await websocket.close(code=1008)
            return

    await websocket.accept()
    client_id = websocket.headers.get("client-id", "")
    try:
        proto_ver = int(websocket.headers.get("protocol-version", "1"))
    except ValueError:
        proto_ver = 1

    logger.info("Robot kết nối WebSocket: Device-Id=%s (Proto v%d)", device_id, proto_ver)
    session = XiaozhiGeminiBridgeSession(
        websocket=websocket,
        cfg=settings,
        device_id=device_id,
        client_id=client_id,
        proto_version=proto_ver,
        profile_store=COMPANION_STORE,
    )
    ACTIVE_SESSIONS[device_id] = session
    try:
        await session.run()
    finally:
        if ACTIVE_SESSIONS.get(device_id) is session:
            ACTIVE_SESSIONS.pop(device_id, None)
        try:
            await websocket.close()
        except Exception:
            pass
        logger.info("Robot ngắt kết nối WebSocket: Device-Id=%s", device_id)


# ==================== 2. ĐĂNG NHẬP & QUẢN LÝ TÀI KHOẢN WEB PORTAL ====================


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> Response:
    if AUTH_MANAGER.is_request_authenticated(request):
        return RedirectResponse(url="/", status_code=303)
    return HTMLResponse(render_login_html(default_user=AUTH_MANAGER.username))


@app.post("/login")
async def login_submit(request: Request) -> Response:
    ctype = request.headers.get("content-type", "").lower()
    username = ""
    password = ""
    if "application/json" in ctype:
        body = await request.json()
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
    else:
        raw = (await request.body()).decode("utf-8", errors="ignore")
        parsed = parse_qs(raw)
        username = (parsed.get("username") or [""])[0]
        password = (parsed.get("password") or [""])[0]

    if not AUTH_MANAGER.verify_credentials(username, password):
        if "application/json" in ctype:
            raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")
        return HTMLResponse(
            render_login_html("Sai tên đăng nhập hoặc mật khẩu!", default_user=username or "admin"),
            status_code=401,
        )

    tok = AUTH_MANAGER.create_session_token(AUTH_MANAGER.username)
    is_https = request.headers.get("x-forwarded-proto", request.url.scheme).lower() == "https"
    resp: Response = (
        JSONResponse({"ok": True})
        if "application/json" in ctype
        else RedirectResponse(url="/", status_code=303)
    )
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=tok,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.get("/logout")
@app.post("/logout")
async def logout_endpoint() -> Response:
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@app.post("/api/account/password")
async def api_update_password(req: PasswordUpdateRequest, request: Request) -> Response:
    _require_portal_auth(request)
    try:
        AUTH_MANAGER.update_credentials(req.username, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tok = AUTH_MANAGER.create_session_token(AUTH_MANAGER.username)
    resp = JSONResponse({"ok": True, "username": AUTH_MANAGER.username})
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=tok,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
    )
    return resp


@app.get("/", response_class=HTMLResponse)
async def dashboard_ui(request: Request) -> Response:
    if not AUTH_MANAGER.is_request_authenticated(request, settings.auth_token):
        return RedirectResponse(url="/login", status_code=303)
    http_base, _ = resolve_public_base_urls(request)
    return HTMLResponse(
        render_portal_html(
            ota_url=f"{http_base}/xiaozhi/ota/",
            health_url=f"{http_base}/healthz",
            admin_user=AUTH_MANAGER.username,
        )
    )


# ==================== 3. API QUẢN TRỊ NHÂN CÁCH, GIỌNG NÓI, KÝ ỨC & PHÁT NHẠC ====================


@app.get("/api/status")
async def api_status(request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    http_base, ws_base = resolve_public_base_urls(request)
    p_state = COMPANION_STORE.get_state(redact_secrets=True)
    vp = p_state.get("voice_profile", {})
    v_eng = vp.get("engine", "live_native")
    v_label = (
        f"Custom ({vp.get('gemini_custom_voice_id') or 'TTS'})"
        if v_eng == "gemini_custom_tts"
        else (
            "External GPU TTS"
            if v_eng == "external_clone_tts"
            else f"Live ({vp.get('live_voice_name') or settings.gemini_voice})"
        )
    )
    return {
        "ota_url": f"{http_base}/xiaozhi/ota/",
        "ws_url": f"{ws_base}/xiaozhi/v1/",
        "health_url": f"{http_base}/healthz",
        "model": settings.gemini_model,
        "voice": vp.get("live_voice_name") or settings.gemini_voice,
        "auth_protected": bool(settings.auth_token),
        "api_key_configured": bool(
            settings.gemini_api_key and settings.gemini_api_key != "your_gemini_api_key_here"
        ),
        "persona_summary": {
            "robot_name": p_state.get("robot_name", "Ủn Ỉn"),
            "owner_name": p_state.get("owner_name", "Anh"),
            "bot_pronoun": p_state.get("bot_pronoun", "em"),
            "user_pronoun": p_state.get("user_pronoun", "anh"),
            "voice_engine": v_eng,
            "voice_label": v_label,
            "memories_count": len(p_state.get("memories", [])),
        },
        "active_robots": [
            {
                "device_id": dev_id,
                "session_id": sess.session_id,
                "emotion": sess.last_emotion,
                "now_playing": sess.now_playing_title,
                "last_transcript": sess.last_transcript,
                "last_user_text": sess.last_user_text,
                "mic_peak": sess.mic_peak,
                "mic_kb": sess.mic_bytes // 1024,
                "mic_rate_hz": sess.mic_rate_hz,
                "mic_expected_hz": sess._client_input_rate,
                "tools": [t["name"] for t in sess.mcp.raw_tools],
                "has_memory": dev_id in SESSION_RESUMPTION_STORE,
            }
            for dev_id, sess in ACTIVE_SESSIONS.items()
        ],
        "known_devices_count": len(KNOWN_DEVICES),
        "mic_clips": [
            {
                "device_id": dev_id,
                "ts": clip["ts"],
                "seconds": round(len(clip["pcm"]) / 2 / clip["rate"], 1),
                "peak": clip["peak"],
                "measured_rate_hz": clip["measured_rate_hz"],
                "expected_rate_hz": clip["rate"],
            }
            for dev_id, clip in LAST_MIC_CLIPS.items()
        ],
        "last_session": LAST_SESSION_ERROR,
    }


@app.get("/api/persona")
async def api_get_persona(request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    return COMPANION_STORE.get_state(redact_secrets=True)


@app.post("/api/persona")
async def api_update_persona(request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    patch = await request.json()
    if not isinstance(patch, dict):
        raise HTTPException(status_code=400, detail="Payload phải là JSON object")
    updated = COMPANION_STORE.update_profile(patch)
    # Xoá Session Resumption cũ để phiên thoại tiếp theo nạp ngay tên, giọng & tính cách mới
    SESSION_RESUMPTION_STORE.clear()
    safe_state = COMPANION_STORE.get_state(redact_secrets=True)
    return {"ok": True, "state": safe_state, "esoteric": updated.get("esoteric_analysis_text", "")}


@app.post("/api/persona/synthesize")
async def api_synthesize_persona(request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    try:
        blueprint = await synthesize_persona_with_gemini(settings.gemini_api_key, COMPANION_STORE)
        SESSION_RESUMPTION_STORE.clear()
        st = COMPANION_STORE.get_state(redact_secrets=True)
        return {
            "ok": True,
            "blueprint": blueprint,
            "esoteric_analysis_text": st.get("esoteric_analysis_text", ""),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/persona/export")
async def api_export_persona(request: Request) -> Response:
    _require_portal_auth(request)
    data = json.dumps(COMPANION_STORE.get_state(redact_secrets=False), indent=2, ensure_ascii=False)
    return Response(
        content=data.encode("utf-8"),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="companion_persona_backup.json"'},
    )


@app.post("/api/persona/import")
async def api_import_persona(request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    backup = await request.json()
    if not isinstance(backup, dict):
        raise HTTPException(status_code=400, detail="File backup không hợp lệ")
    COMPANION_STORE.import_full_backup(backup)
    SESSION_RESUMPTION_STORE.clear()
    return {"ok": True}


@app.post("/api/speaker_boost")
async def api_speaker_boost(req: SpeakerBoostRequest, request: Request) -> dict[str, Any]:
    """Cập nhật tức thì độ khuếch đại loa phần mềm ngay giữa phiên thoại (không xoá trí nhớ phiên)."""
    _require_portal_auth(request)
    g = max(50, min(600, int(req.speaker_gain_pct)))
    COMPANION_STORE.update_profile(
        {"voice_profile": {"speaker_gain_pct": g, "speaker_agc": bool(req.speaker_agc)}}
    )
    return {"ok": True, "speaker_gain_pct": g, "speaker_agc": bool(req.speaker_agc)}


@app.post("/api/memories")
async def api_add_memory(req: MemoryAddRequest, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    item = COMPANION_STORE.add_memory(req.category, req.content, req.mood)
    return {"ok": True, "item": item}


@app.delete("/api/memories/{mem_id}")
async def api_delete_memory(mem_id: str, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    deleted = COMPANION_STORE.delete_memory(mem_id)
    return {"ok": deleted}


@app.post("/api/voices/design")
async def api_design_voice(req: VoiceDesignRequest, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    if len(req.voice_prompt.strip()) < 10:
        raise HTTPException(status_code=400, detail="Vui lòng nhập mô tả chất giọng chi tiết hơn")
    try:
        res = await create_gemini_designed_voice(
            api_key=settings.gemini_api_key,
            display_name=req.display_name,
            voice_prompt=req.voice_prompt,
            gender=req.gender,
        )
        COMPANION_STORE.add_saved_voice(res["voice_id"], req.display_name, "prompted")
        COMPANION_STORE.update_profile({"voice_profile": {"engine": "gemini_custom_tts"}})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/voices/replicate")
async def api_replicate_voice(req: VoiceReplicateRequest, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    try:
        src_bytes = base64.b64decode(req.source_b64)
        con_bytes = base64.b64decode(req.consent_b64)
        res = await create_gemini_replicated_voice(
            api_key=settings.gemini_api_key,
            display_name=req.display_name,
            source_audio_bytes=src_bytes,
            consent_audio_bytes=con_bytes,
            consent_confirmed=req.consent_confirmed,
        )
        COMPANION_STORE.add_saved_voice(res["voice_id"], req.display_name, "replicated")
        COMPANION_STORE.update_profile({"voice_profile": {"engine": "gemini_custom_tts"}})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/voices/preview")
async def api_preview_voice(request: Request) -> Response:
    _require_portal_auth(request)
    st = COMPANION_STORE.get_state()
    vp = st.get("voice_profile", {})
    b_pro = st.get("bot_pronoun", "em")
    u_pro = st.get("user_pronoun", "anh")
    r_name = st.get("robot_name", "Ủn Ỉn")
    sample_text = (
        f"Chào {u_pro}, {b_pro} là {r_name} đây. Hôm nay của {u_pro} thế nào, kể cho {b_pro} nghe với nha!"
    )
    try:
        # Cho phép nghe thử cả khi đang chọn live_native bằng cách tổng hợp qua gemini-3.8-flash-lite-tts
        preview_vp = dict(vp)
        if preview_vp.get("engine") == "live_native":
            preview_vp["engine"] = "gemini_custom_tts"
            preview_vp["gemini_custom_voice_id"] = vp.get("live_voice_name", "Aoede")
        pcm24k = await synthesize_custom_voice_pcm24k(settings.gemini_api_key, sample_text, preview_vp)
        if not pcm24k:
            raise RuntimeError("Không nhận được dữ liệu âm thanh từ TTS")
        return Response(content=pcm16_to_wav(pcm24k, 24000), media_type="audio/wav")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/music/play")
async def api_music_play(req: MusicPlayRequest, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    target = _pick_active_session(req.device_id)
    try:
        info = await target.start_music(req.query, wait_for_intro=False)
        return {"ok": True, "title": info["title"], "source": info.get("source", "")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/music/stop")
async def api_music_stop(request: Request, device_id: str | None = None) -> dict[str, Any]:
    _require_portal_auth(request)
    target = _pick_active_session(device_id)
    await target.stop_music(notify_device=True)
    return {"ok": True}


@app.post("/api/music/upload")
async def api_music_upload(
    request: Request, title: str = "Nhạc tải lên", device_id: str | None = None
) -> dict[str, Any]:
    """Nhận file nhạc (.mp3, .m4a, .wav, .ogg) từ máy tính/điện thoại, giải mã 24kHz và phát thẳng ra loa Robot."""
    _require_portal_auth(request)
    target = _pick_active_session(device_id)
    raw = await request.body()
    if not raw or len(raw) > 28 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File nhạc trống hoặc vượt quá 28 MB")
    try:
        pcm24k = await asyncio.to_thread(decode_audio_bytes_to_pcm24k, raw, 24000)
        if not pcm24k:
            raise RuntimeError("Không giải mã được định dạng âm thanh này")
        await target.play_uploaded_pcm24k(title=title, pcm24k=pcm24k)
        return {"ok": True, "title": title, "seconds": round(len(pcm24k) / 48000.0, 1)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.websocket("/ws/cast_audio")
async def ws_browser_tab_audio_cast(websocket: WebSocket) -> None:
    """
    Nhận luồng âm thanh 24kHz PCM16 thời gian thực từ Tab YouTube / Spotify trên trình duyệt của người dùng
    và truyền trực tiếp ra loa Robot (phát được 100% mọi video YouTube không bao giờ lo chặn IP Cloud!).
    """
    cookie_tok = websocket.cookies.get(SESSION_COOKIE_NAME)
    q_tok = websocket.query_params.get("token", "").strip()
    authed = bool(AUTH_MANAGER.verify_session_token(cookie_tok)) or (
        bool(settings.auth_token) and q_tok == settings.auth_token
    )
    if not authed:
        await websocket.close(code=1008)
        return

    if not ACTIVE_SESSIONS:
        await websocket.accept()
        await websocket.send_text(
            json.dumps({"error": "Chưa có Robot nào đang mở kênh thoại (Hãy chạm Đầu robot trước)"})
        )
        await websocket.close(code=1008)
        return

    dev_id = websocket.query_params.get("device_id", "").strip().lower()
    target = ACTIVE_SESSIONS.get(dev_id) if dev_id else next(iter(ACTIVE_SESSIONS.values()))
    if target is None:
        await websocket.close(code=1008)
        return

    title = websocket.query_params.get("title", "Trực tiếp từ Tab YouTube").strip()
    await websocket.accept()
    await target.start_live_cast(title or "Trực tiếp từ Tab YouTube")
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            chunk = msg.get("bytes")
            if chunk:
                keep_going = await target.feed_live_cast_pcm24k(chunk)
                if not keep_going:
                    break
    except Exception:
        pass
    finally:
        if target._live_cast_active:
            await target.stop_music(notify_device=True)
        try:
            await websocket.close()
        except Exception:
            pass


@app.get("/api/mic.wav")
async def api_last_mic_clip(request: Request, device_id: str = "") -> Response:
    """Tải câu nói gần nhất mà server nhận từ Mic robot (WAV) để nghe kiểm tra Mic có thu đúng không."""
    _require_portal_auth(request)
    if not LAST_MIC_CLIPS:
        raise HTTPException(status_code=404, detail="Chưa có đoạn ghi âm nào từ robot")
    clip = (
        LAST_MIC_CLIPS.get(device_id.lower())
        if device_id
        else max(LAST_MIC_CLIPS.values(), key=lambda c: c["ts"])
    )
    if clip is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thiết bị")
    return Response(
        content=pcm16_to_wav(clip["pcm"], clip["rate"]),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/say")
async def api_inject_prompt(req: SayRequest, request: Request) -> dict[str, Any]:
    _require_portal_auth(request)
    target = _pick_active_session(req.device_id)
    await target.inject_text_prompt(req.text)
    return {"ok": True, "session_id": target.session_id}


if __name__ == "__main__":
    lan_ip = get_lan_ip()
    logger.info("============================================================")
    logger.info("🐷✨ Companion AI Studio Server đang khởi động (Port %d)!", settings.port)
    logger.info("👉 Web Portal (Login): http://%s:%d/login", lan_ip, settings.port)
    logger.info("👉 Địa chỉ OTA ESP32 : http://%s:%d/xiaozhi/ota/", lan_ip, settings.port)
    logger.info("👉 Healthcheck Bot   : http://%s:%d/healthz", lan_ip, settings.port)
    logger.info("============================================================")
    uvicorn.run(
        "server:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
