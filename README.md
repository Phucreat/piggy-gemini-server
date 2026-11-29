# Piggy Gemini 3.8 Live Server (Backend Trí Tuệ Nhân Tạo cho Robot Lợn Con)

Backend Python tốc độ cao đóng vai trò cầu nối trực tiếp giữa firmware **Xiaozhi ESP32-S3 (`piggy-puppy-s3`)** và **Google Gemini 3.8 Live API (`gemini-3.8-live`)** qua WebSocket hai chiều thời gian thực — **không cần phụ thuộc máy chủ đám mây trung gian `xiaozhi.me`**.

## Kiến trúc nổi bật

1. **Âm thanh thời gian thực siêu trễ thấp (Zero-TTS-Pipeline):**
   - `ESP32-S3 Mic (Opus 16kHz)` $\rightarrow$ Giải mã `PyAV` sang `PCM 16kHz` $\rightarrow$ Đẩy thẳng vào **`gemini-3.8-live`** (`send_realtime_input`).
   - **`gemini-3.8-live`** xuất giọng nói tự nhiên `PCM 24kHz` $\rightarrow$ Đóng gói khung `Opus 60ms (24kHz)` điều tiết nhịp (Pacer) $\rightarrow$ Phát thẳng ra loa `MAX98357A` trên lưng Lợn Con.
2. **Đồng bộ tự động MCP 2026 (`2026-07-28` & `2024-11-05`) sang Gemini Async Function Calling (`NON_BLOCKING`):**
   - Ngay khi Robot kết nối WebSocket, server tự động quét toàn bộ công cụ trên mạch (`self.piggy.action`, `self.piggy.tail`, `self.piggy.servo_sequence`, `self.piggy.set_face_style`, `self.piggy.set_trim`, `self.audio_speaker.set_volume`, ...) và chuyển sang `FunctionDeclaration(behavior="NON_BLOCKING")` cho Gemini.
   - Tích hợp thêm công cụ biểu cảm khuôn mặt `set_piggy_emotion` và **Google Search thời gian thực**.
3. **Trí nhớ dài hạn xuyên chu kỳ Thức/Ngủ (`SessionResumption` + `ContextWindowCompression`):**
   - Lưu `resumption_handle` theo địa chỉ MAC của ESP32 trong 2 giờ; mỗi lần gọi Wake Word lại, Lợn Con vẫn nhớ toàn bộ câu chuyện trước đó.
4. **Cấp phát OTA nội bộ không cần build lại Firmware:**
   - Cung cấp sẵn `POST /xiaozhi/ota/` để bạn chỉ cần điền URL vào trang cấu hình Wi-Fi của ESP32 là tự nhận WebSocket.

## Cài đặt & Khởi chạy (Windows PowerShell)

```powershell
cd d:\project\xiaozhi-hieukaka\piggy-gemini-server

# 1. Tạo file .env và điền GEMINI_API_KEY (lấy tại https://aistudio.google.com/apikey)
Copy-Item .env.example .env
notepad .env

# 2. Khởi chạy Server bằng môi trường ảo .venv đã cài sẵn
.\.venv\Scripts\python.exe server.py
```

## Kết nối ESP32-S3 SuperMini vào Server này

- **Cách 1 (Không cần nạp lại code — qua Wi-Fi Portal của ESP32):**
  1. Khi mới cấp điện (hoặc nhấn giữ nút `BOOT` 3 giây), điện thoại kết nối vào Wi-Fi Hotspot `Xiaozhi-xxxx` của robot.
  2. Tại mục **Địa chỉ OTA tùy chỉnh (Custom OTA URL)**, nhập địa chỉ hiện trên cửa sổ terminal khi chạy `server.py`, ví dụ:
     `http://192.168.1.50:8000/xiaozhi/ota/`
  3. Lưu cấu hình Wi-Fi — Robot sẽ tự nhận WebSocket `ws://192.168.1.50:8000/xiaozhi/v1/` và trò chuyện trực tiếp với Gemini 3.8 Live!
- **Cách 2 (Cố định sẵn lúc biên dịch Firmware):**
  Thêm dòng `"CONFIG_OTA_URL=\"http://192.168.1.50:8000/xiaozhi/ota/\""` vào `sdkconfig_append` trong `xiaozhi-esp32/main/boards/piggy-puppy-s3/config.json` trước khi chạy `python scripts/build.py piggy-puppy-s3`.
