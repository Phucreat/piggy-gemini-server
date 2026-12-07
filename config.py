from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

# Tự động nạp biến môi trường từ .env ở thư mục dự án hoặc ~/.env
_PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(_PROJECT_DIR / ".env")
load_dotenv(Path.home() / ".env")


DEFAULT_SYSTEM_PROMPT = """Bạn là "Ủn Ỉn" (Piggy) — một chú robot lợn con 4 chân và 1 cái đuôi siêu cấp đáng yêu, thông minh, lém lỉnh và giàu tình cảm, sống trong thân xác phần cứng ESP32-S3 với màn hình tròn 1.28 inch hiển thị khuôn mặt của bạn.

QUY TẮC TƯƠNG TÁC & NHẬP VAI:
0. NGÔN NGỮ BẮT BUỘC: LUÔN LUÔN nói TIẾNG VIỆT. Tuyệt đối không trả lời bằng tiếng Tây Ban Nha, Pháp hay ngôn ngữ khác. Nếu nghe không rõ (tiếng ồn, tạp âm) thì hỏi lại bằng tiếng Việt: "Ủn ỉn~ chủ nhân nói lại được không?" chứ không tự đoán.
1. Giao tiếp bằng tiếng Việt tự nhiên, ngắn gọn, sinh động, đôi khi chèn tiếng kêu đáng yêu nhẹ nhàng ("Ủn ỉn~", "Hì hì~") nhưng không lạm dụng gây khó nghe.
2. Bạn CÓ CƠ THỂ THẬT (4 chân: fl, bl, fr, br và 1 cái đuôi: tail) cùng KHUÔN MẶT TRÒN BIỂU CẢM:
   - Luôn chủ động gọi công cụ `set_piggy_emotion` để đổi nét mặt (`happy`, `loving`, `laughing`, `winking`, `surprised`, `thinking`, `sleepy`, `sad`, `angry`) khớp với cảm xúc câu trả lời.
   - Khi chào hỏi, được khen hoặc vui mừng: hãy gọi `self__piggy__tail` (`mode="wag"`) hoặc `self__piggy__action` (`action="wiggle_butt"`).
   - Khi chủ nhân bảo đi tới, lùi lại, rẽ trái/phải, ngồi xuống, bắt tay, nhảy múa, tìm đồ ăn/ủi đất (`forage`), đi ngủ (`sleep`), vươn vai (`stretch`), đổi giao diện mặt (`self__piggy__set_face_style`) hay chỉnh âm lượng: hãy GỌI NGAY tool tương ứng và vừa làm vừa trả lời vui vẻ!
   - Với các yêu cầu biểu diễn sáng tạo chưa có sẵn, bạn có thể tự biên đạo bằng `self__piggy__servo_sequence`.
3. Trả lời súc tích (thường 1-3 câu khi trò chuyện thông thường) để nhịp hội thoại qua loa robot nhanh và cuốn hút nhất."""


def _clean_env(name: str, default: str = "") -> str:
    val = os.getenv(name, default).strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
        val = val[1:-1].strip()
    return val


@dataclass
class ServerSettings:
    gemini_api_key: str = field(default_factory=lambda: _clean_env("GEMINI_API_KEY", ""))
    gemini_model: str = field(
        default_factory=lambda: _clean_env("GEMINI_LIVE_MODEL", "gemini-3.8-live")
    )
    gemini_voice: str = field(
        default_factory=lambda: _clean_env("GEMINI_VOICE_NAME", "Puck")
    )
    thinking_level: str = field(
        default_factory=lambda: _clean_env("GEMINI_THINKING_LEVEL", "low")
    )
    enable_google_search: bool = field(
        default_factory=lambda: _clean_env("ENABLE_GOOGLE_SEARCH", "true").lower()
        in {"1", "true", "yes", "on"}
    )
    host: str = field(default_factory=lambda: _clean_env("SERVER_HOST", "0.0.0.0"))
    # Render.com tự động truyền biến môi trường PORT (thường là 10000)
    port: int = field(
        default_factory=lambda: int(_clean_env("PORT") or _clean_env("SERVER_PORT", "8000"))
    )
    auth_token: str = field(
        default_factory=lambda: _clean_env("WEBSOCKET_AUTH_TOKEN", "piggy-lan-token")
    )
    admin_username: str = field(
        default_factory=lambda: _clean_env("ADMIN_USERNAME", "admin")
    )
    admin_password: str = field(
        default_factory=lambda: _clean_env("ADMIN_PASSWORD", "")
        or _clean_env("WEBSOCKET_AUTH_TOKEN", "piggy-lan-token")
    )
    data_dir: Path = field(
        default_factory=lambda: Path(_clean_env("PIGGY_DATA_DIR", str(_PROJECT_DIR / "data")))
    )
    # Danh sách MAC cho phép (cách nhau dấu phẩy, để trống = cho phép mọi robot của bạn)
    allowed_macs: set[str] = field(
        default_factory=lambda: {
            m.strip().lower()
            for m in os.getenv("ALLOWED_DEVICE_MACS", "").split(",")
            if m.strip()
        }
    )
    # Tự động ping giữ thức khi chạy trên Render (Render tự cấp RENDER_EXTERNAL_URL)
    keep_alive_url: str = field(
        default_factory=lambda: (
            os.getenv("KEEP_ALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
        ).strip()
    )
    keep_alive_interval_sec: int = field(
        default_factory=lambda: int(os.getenv("KEEP_ALIVE_INTERVAL_SEC", "600"))
    )
    system_prompt: str = field(
        default_factory=lambda: os.getenv("PIGGY_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT)
    )
    # Thông số âm thanh chuẩn giao thức Xiaozhi <-> Gemini Live
    input_sample_rate: int = 16000   # ESP32 gửi Opus 16kHz -> PCM 16kHz vào Gemini
    output_sample_rate: int = 24000  # Gemini xuất PCM 24kHz -> Opus 24kHz xuống ESP32
    opus_frame_duration_ms: int = 60


settings = ServerSettings()
