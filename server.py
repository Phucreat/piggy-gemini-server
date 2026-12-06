from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import socket
import time
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from config import settings
from gemini_session import (
    LAST_MIC_CLIPS,
    LAST_SESSION_ERROR,
    SESSION_RESUMPTION_STORE,
    XiaozhiGeminiBridgeSession,
    pcm16_to_wav,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("piggy.server")

ACTIVE_SESSIONS: dict[str, XiaozhiGeminiBridgeSession] = {}
KNOWN_DEVICES: dict[str, dict[str, Any]] = {}
SERVER_STARTED_AT = time.time()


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
    title="Piggy Puppy S3 - Gemini 3.8 Live Xiaozhi Server",
    version="1.1.0",
    lifespan=lifespan,
)


class SayRequest(BaseModel):
    device_id: str | None = None
    text: str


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
        "service": "piggy-gemini-live-server",
        "model": settings.gemini_model,
        "active_sessions": len(ACTIVE_SESSIONS),
    }


@app.post("/xiaozhi/ota/")
@app.post("/xiaozhi/ota")
async def ota_config_endpoint(request: Request) -> JSONResponse:
    """
    Endpoint cấp phát cấu hình tự động chuẩn Xiaozhi OTA v2.
    Tự động trả `wss://<app>.onrender.com/xiaozhi/v1/` khi chạy trên Render,
    hoặc `ws://<IP-LAN>:8000/xiaozhi/v1/` khi chạy nội bộ!
    """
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
    tz_offset_min = 420  # Mặc định múi giờ Việt Nam UTC+7 (420 phút) cho đồng hồ trên màn tròn

    # Không trả trường "mqtt" để ESP32 tự chọn kênh WebSocket
    response_payload = {
        "websocket": {
            "url": ws_url,
            "token": settings.auth_token,
            "version": 1,
        },
        "server_time": {
            "timestamp": now_ms,
            "timezone_offset": tz_offset_min,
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

    # Bảo mật bắt buộc khi public lên Render.com để người lạ không dùng chùa Gemini API Key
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


@app.get("/api/status")
async def api_status(request: Request) -> dict[str, Any]:
    http_base, ws_base = resolve_public_base_urls(request)
    return {
        "ota_url": f"{http_base}/xiaozhi/ota/",
        "ws_url": f"{ws_base}/xiaozhi/v1/",
        "health_url": f"{http_base}/healthz",
        "model": settings.gemini_model,
        "voice": settings.gemini_voice,
        "auth_protected": bool(settings.auth_token),
        "api_key_configured": bool(
            settings.gemini_api_key and settings.gemini_api_key != "your_gemini_api_key_here"
        ),
        "active_robots": [
            {
                "device_id": dev_id,
                "session_id": sess.session_id,
                "emotion": sess.last_emotion,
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


@app.get("/api/mic.wav")
async def api_last_mic_clip(token: str = "", device_id: str = "") -> Response:
    """Tải câu nói gần nhất mà server nhận từ Mic robot (WAV) để nghe kiểm tra Mic có thu đúng không."""
    if settings.auth_token and token != settings.auth_token:
        raise HTTPException(status_code=401, detail="Sai WEBSOCKET_AUTH_TOKEN")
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
async def api_inject_prompt(
    req: SayRequest, x_auth_token: str | None = Header(default=None)
) -> dict[str, Any]:
    if settings.auth_token and x_auth_token != settings.auth_token:
        raise HTTPException(status_code=401, detail="Sai WEBSOCKET_AUTH_TOKEN")
    if not ACTIVE_SESSIONS:
        raise HTTPException(status_code=404, detail="Chưa có Robot Lợn Con nào đang mở kênh thoại")
    target = (
        ACTIVE_SESSIONS.get(req.device_id.lower())
        if req.device_id
        else next(iter(ACTIVE_SESSIONS.values()))
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thiết bị")
    await target.inject_text_prompt(req.text)
    return {"ok": True, "session_id": target.session_id}


@app.get("/", response_class=HTMLResponse)
async def dashboard_ui(request: Request) -> str:
    http_base, _ = resolve_public_base_urls(request)
    ota_url = f"{http_base}/xiaozhi/ota/"
    health_url = f"{http_base}/healthz"
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Piggy Gemini 3.8 Live Cloud Server</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#110e16;color:#f7e8f0;margin:0;padding:24px}}
.wrap{{max-width:780px;margin:0 auto}}
.card{{background:#1e1726;border:1px solid #3f2b4f;border-radius:16px;padding:18px;margin-bottom:16px}}
h1{{margin:0 0 8px;color:#ff85a9;font-size:24px}}
code{{background:#2c2138;color:#7ef0ff;padding:4px 8px;border-radius:6px;font-size:13px;word-break:break-all}}
.badge{{display:inline-block;padding:4px 10px;border-radius:99px;font-size:12px;font-weight:600;margin:2px}}
.ok{{background:#154c35;color:#7dffb3}} .warn{{background:#592434;color:#ff9bb5}}
input{{background:#140f1a;border:1px solid #593b6e;color:#fff;padding:10px 12px;border-radius:10px;flex:1}}
button{{background:#ff5c8d;color:#fff;border:none;padding:10px 18px;border-radius:10px;font-weight:600;cursor:pointer}}
</style></head><body><div class="wrap">
  <div class="card">
    <h1>🐷 Piggy Puppy S3 × Gemini 3.8 Live Cloud</h1>
    <p style="margin:6px 0">1. Điền vào mục <b>Địa chỉ OTA tùy chỉnh</b> trên ESP32-S3:</p>
    <p><code>{ota_url}</code></p>
    <p style="margin:6px 0">2. Link cho Bot đánh thức Render (cron-job.org / UptimeRobot mỗi 10 phút):</p>
    <p><code>{health_url}</code></p>
    <div id="cfg"></div>
  </div>
  <div class="card">
    <h3 style="margin-top:0;color:#ffb3c9">📡 Trạng Thái Robot Trực Tuyến</h3>
    <div id="robots">Đang tải...</div>
  </div>
  <div class="card">
    <h3 style="margin-top:0;color:#ffb3c9">🎙️ Nghe Lại Câu Nói Gần Nhất Mic Robot Thu Được</h3>
    <div id="clipinfo" style="font-size:13px;color:#ccc;margin-bottom:8px">Chưa có.</div>
    <button onclick="loadClip()">▶ Nghe lại (cần nhập Auth Token ở ô bên dưới)</button>
    <audio id="clip" controls style="width:100%;margin-top:8px"></audio>
  </div>
  <div class="card">
    <h3 style="margin-top:0;color:#ffb3c9">💬 Nhắn Lệnh Bằng Chữ Từ Xa</h3>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <input id="tok" type="password" style="max-width:170px" placeholder="Auth Token">
      <input id="prompt" placeholder="Ví dụ: Ủn Ỉn ơi nhảy múa và vẫy đuôi đi!">
      <button onclick="sendPrompt()">Gửi</button>
    </div>
  </div>
</div>
<script>
async function refresh(){{
  const r=await fetch('/api/status');const d=await r.json();
  document.getElementById('cfg').innerHTML=
    `<span class="badge ${{d.api_key_configured?'ok':'warn'}}">${{d.api_key_configured?'✅ Đã nạp GEMINI_API_KEY':'⚠️ Chưa cấu hình GEMINI_API_KEY'}}</span>`+
    `<span class="badge ok">Model: ${{d.model}}</span><span class="badge ok">Voice: ${{d.voice}}</span>`+
    `<span class="badge ok">🔒 Token Auth: ${{d.auth_protected?'Bật':'Tắt'}}</span>`;
  const ci=document.getElementById('clipinfo');
  if(d.mic_clips&&d.mic_clips.length){{
    ci.innerHTML=d.mic_clips.map(c=>`${{c.device_id}}: ${{c.seconds}}s lúc ${{new Date(c.ts*1000).toLocaleTimeString()}} | đỉnh ${{c.peak}}/32767 | tốc độ ${{c.measured_rate_hz||'?'}}/${{c.expected_rate_hz}} Hz`).join('<br>');
  }}
  const box=document.getElementById('robots');
  if(!d.active_robots.length){{
    box.innerHTML='<p style="color:#aaa">Hiện chưa có phiên thoại mở (Mang robot đi bất cứ đâu có Wi-Fi và gọi Wake Word / chạm đầu để kết nối).</p>';
  }}else{{
    box.innerHTML=d.active_robots.map(b=>`<div style="padding:10px;background:#291f35;border-radius:10px;margin-bottom:8px">
      <b>MAC:</b> ${{b.device_id}} | <b>Cảm xúc:</b> ${{b.emotion}} | <b>Trí nhớ 2h:</b> ${{b.has_memory?'Đã lưu':'Mới'}}<br>
      <b>Công cụ MCP (${{b.tools.length}}):</b> <small>${{b.tools.join(', ')}}</small><br>
      <b>Mic:</b> đã nhận ${{b.mic_kb}} KB | đỉnh âm ${{b.mic_peak}} / 32767 ${{b.mic_peak<300?'⚠️ quá nhỏ (mic chưa thu)':(b.mic_peak>32000?'⚠️ bị rè/vỡ tiếng':'✅')}}<br>
      <b>Tốc độ mẫu Mic:</b> ${{b.mic_rate_hz||'?'}} / ${{b.mic_expected_hz}} Hz ${{b.mic_rate_hz&&b.mic_rate_hz<b.mic_expected_hz*0.9?'⚠️ bị rơi mẫu (tiếng bị cắt vụn)':(b.mic_rate_hz?'✅':'')}}<br>
      ${{b.last_user_text?`<b>Robot nghe được:</b> <i>${{b.last_user_text}}</i><br>`:''}}
      ${{b.last_transcript?`<b>Đang nói:</b> <i>${{b.last_transcript}}</i>`:''}}
    </div>`).join('');
  }}
}}
function loadClip(){{
  const tk=document.getElementById('tok').value;
  const a=document.getElementById('clip');
  a.src='/api/mic.wav?token='+encodeURIComponent(tk)+'&t='+Date.now();
  a.play().catch(()=>alert('Chưa có ghi âm hoặc sai Token'));
}}
async function sendPrompt(){{
  const el=document.getElementById('prompt'),tk=document.getElementById('tok');
  if(!el.value.trim())return;
  const r=await fetch('/api/say',{{method:'POST',headers:{{'Content-Type':'application/json','X-Auth-Token':tk.value}},body:JSON.stringify({{text:el.value}})}});
  if(r.ok)el.value='';else alert('Lỗi xác thực Token hoặc Robot hiện đang nghỉ chờ!');
}}
refresh();setInterval(refresh,3000);
</script></body></html>"""


if __name__ == "__main__":
    lan_ip = get_lan_ip()
    logger.info("============================================================")
    logger.info("🐷 Piggy Gemini 3.8 Live Server đang khởi động (Port %d)!", settings.port)
    logger.info("👉 Dashboard quản lý : http://%s:%d/", lan_ip, settings.port)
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
