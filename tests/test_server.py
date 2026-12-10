from __future__ import annotations

import asyncio
import base64
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

from fastapi.testclient import TestClient

from audio_codec import (
    AudioLoudnessBooster,
    OpusToPcmDecoder,
    PcmToOpusEncoder,
    pack_xiaozhi_audio,
    unpack_xiaozhi_audio,
)
from gemini_session import pcm16_to_wav
from mcp_bridge import DeviceMcpBridge, mcp_name_to_gemini
from persona_engine import CompanionProfileStore, compute_esoteric_profile
from server import app
from voice_and_music import (
    _clean_song_title_for_search,
    _normalize_youtube_url,
    create_gemini_replicated_voice,
    normalize_audio_to_wav24k_b64,
    resolve_music_query,
)


class PiggyGeminiServerTests(unittest.TestCase):
    def test_opus_encode_decode_and_binary_framing(self) -> None:
        enc = PcmToOpusEncoder(sample_rate=24000, frame_duration_ms=60)
        dec = OpusToPcmDecoder(target_rate=16000)

        # Tạo sóng sin 440Hz dài 150ms (2.5 khung 60ms) ở 24kHz 16-bit mono
        num_samples = int(24000 * 0.15)
        tone = bytearray()
        for i in range(num_samples):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * (i / 24000.0)))
            tone.extend(struct.pack("<h", val))

        packets = enc.feed_pcm(bytes(tone)) + enc.flush_tail()
        self.assertEqual(len(packets), 3, "150ms âm thanh phải sinh đúng 3 khung Opus 60ms")

        for ver in (1, 2, 3):
            framed = pack_xiaozhi_audio(packets[0], proto_version=ver, timestamp_ms=120)
            unpacked = unpack_xiaozhi_audio(framed, proto_version=ver)
            self.assertEqual(unpacked, packets[0])

        decoded_pcm = b"".join(dec.decode(p) for p in packets) + dec.flush()
        # 3 khung x 60ms ở 16kHz = 3 * 960 mẫu * 2 bytes = 5760 bytes
        self.assertEqual(len(decoded_pcm), 5760)

        # Kiểm tra câu hội thoại thứ 2 (multi-turn) không bị lỗi EOFError sau khi flush()
        turn2_pcm = dec.decode(packets[0]) + dec.flush()
        self.assertEqual(len(turn2_pcm), 1920)

    def test_ota_provisioning_selects_websocket(self) -> None:
        client = TestClient(app)
        resp = client.post(
            "/xiaozhi/ota/",
            headers={
                "Device-Id": "aa:bb:cc:11:22:33",
                "Client-Id": "11111111-2222-4333-8444-555555555555",
                "Host": "192.168.1.88:8000",
            },
            json={"application": {"version": "2.5.4"}, "board": {"type": "piggy-puppy-s3"}},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertNotIn("mqtt", data, "Phải bỏ trường mqtt để ESP32 chọn kênh WebSocket")
        self.assertEqual(data["websocket"]["url"], "ws://192.168.1.88:8000/xiaozhi/v1/")

    def test_render_reverse_proxy_wss_and_healthz(self) -> None:
        client = TestClient(app)
        hz = client.get("/healthz")
        self.assertEqual(hz.status_code, 200)
        self.assertTrue(hz.json()["ok"])

        resp = client.post(
            "/xiaozhi/ota/",
            headers={
                "Device-Id": "aa:bb:cc:11:22:33",
                "Client-Id": "11111111-2222-4333-8444-555555555555",
                "Host": "piggy-gemini.onrender.com",
                "X-Forwarded-Proto": "https",
            },
            json={"application": {"version": "2.5.4"}, "board": {"type": "piggy-puppy-s3"}},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json()["websocket"]["url"],
            "wss://piggy-gemini.onrender.com/xiaozhi/v1/",
        )

    def test_mcp_tool_name_and_gemini_schema_conversion(self) -> None:
        async def noop_send(_msg: dict) -> None:
            return None

        bridge = DeviceMcpBridge(noop_send)
        bridge._load_default_piggy_catalog()
        tools = bridge.build_gemini_tools(enable_google_search=True)
        self.assertEqual(len(tools), 2)  # [FunctionDeclarations, GoogleSearch]

        fn_decls = tools[0].function_declarations
        fn_names = [f.name for f in fn_decls]
        self.assertIn("set_piggy_emotion", fn_names)
        self.assertIn("save_user_memory", fn_names)
        self.assertIn("play_music", fn_names)
        self.assertIn("stop_music", fn_names)
        self.assertIn(mcp_name_to_gemini("self.piggy.action"), fn_names)
        self.assertIn(mcp_name_to_gemini("self.piggy.tail"), fn_names)

    def test_esoteric_numerology_bazi_and_companion_memory(self) -> None:
        eso = compute_esoteric_profile(
            full_name="Nguyễn Ngọc Minh Anh",
            birth_date_str="2000-01-01",
            birth_hour=12,
            tu_vi_notes="Mệnh Thái Âm",
        )
        # 2000-01-01 -> 2 + 1 + 1 = Life Path 4; Dương lịch 2000-01-01 là ngày Mậu Ngọ (Nhật Chủ Mậu Thổ)
        self.assertEqual(eso["life_path"]["number"], 4)
        self.assertIn("Mậu Ngọ", eso["bazi"]["pillars"]["day"])
        self.assertIn("Mậu Thổ", eso["bazi"]["day_master"])
        self.assertIn("name_numerology", eso)

        with tempfile.TemporaryDirectory() as tmp:
            store = CompanionProfileStore(Path(tmp) / "store.json")
            store.update_profile(
                {
                    "robot_name": "Mây",
                    "owner_name": "Phú",
                    "bot_pronoun": "em",
                    "user_pronoun": "anh",
                    "persona_source": {
                        "full_name_ref": "Nguyễn Ngọc Minh Anh",
                        "birth_date": "2000-01-01",
                        "birth_hour": 12,
                    },
                }
            )
            store.add_memory("tam_su", "Anh Phú thích nghe nhạc acoustic lúc trời mưa", "am_ap")
            prompt = store.build_system_prompt()
            self.assertIn('"Mây"', prompt)
            self.assertIn("Mậu Thổ", prompt)
            self.assertIn("acoustic lúc trời mưa", prompt)

    def test_portal_login_auth_and_persona_api(self) -> None:
        client = TestClient(app)
        # Chưa đăng nhập -> trang chủ chuyển hướng sang /login, API trả 401
        r_home = client.get("/", follow_redirects=False)
        self.assertEqual(r_home.status_code, 303)
        self.assertEqual(r_home.headers["location"], "/login")
        self.assertEqual(client.get("/api/persona").status_code, 401)

        # Đăng nhập đúng mật khẩu mặc định (piggy-lan-token trong môi trường test)
        r_login = client.post(
            "/login",
            data={"username": "admin", "password": "piggy-lan-token"},
            follow_redirects=False,
        )
        self.assertEqual(r_login.status_code, 303)
        self.assertIn("piggy_admin_session", r_login.cookies)

        # Sau khi có session cookie -> truy cập Dashboard & API thành công
        self.assertEqual(client.get("/").status_code, 200)
        r_pers = client.get("/api/persona")
        self.assertEqual(r_pers.status_code, 200)
        self.assertIn("robot_name", r_pers.json())

    def test_voice_consent_guard_and_radio_resolver(self) -> None:
        tone_pcm = b"\x00\x10" * 2400  # 0.1s @ 24kHz
        wav_bytes = pcm16_to_wav(tone_pcm, 24000)
        b64_norm = normalize_audio_to_wav24k_b64(wav_bytes)
        self.assertTrue(len(base64.b64decode(b64_norm)) > 44)

        async def _check() -> None:
            # Bắt buộc từ chối nhân bản giọng nếu chưa xác nhận đồng thuận pháp lý
            with self.assertRaises(ValueError):
                await create_gemini_replicated_voice(
                    api_key="dummy",
                    display_name="Test",
                    source_audio_bytes=wav_bytes,
                    consent_audio_bytes=wav_bytes,
                    consent_confirmed=False,
                )
            radio = await resolve_music_query("radio:lofi")
            self.assertEqual(radio["source"], "radio")
            self.assertTrue(radio["stream_url"].startswith("https://"))

        asyncio.run(_check())

    def test_dsp_loudness_booster_amplifies_quiet_speech_without_clipping(self) -> None:
        booster = AudioLoudnessBooster(sample_rate=24000)
        # Tạo tiếng nói nhỏ biên độ 2500/32767 ở 800Hz dài 60ms
        n = 1440
        quiet = bytearray()
        for i in range(n):
            val = int(2500 * math.sin(2.0 * math.pi * 800.0 * (i / 24000.0)))
            quiet.extend(struct.pack("<h", val))

        boosted_bytes = booster.process_pcm16(bytes(quiet), gain_pct=300, enable_agc=True)
        import array as _arr
        out_samples = _arr.array("h", boosted_bytes)
        peak_after = max(abs(min(out_samples)), abs(max(out_samples)))
        self.assertGreater(peak_after, 10000, "Tiếng nhỏ 2500 phải được nâng biên độ lên trên 10000")
        self.assertLessEqual(peak_after, 32767, "Không bao giờ được vượt ngưỡng int16")

    def test_youtube_mix_url_normalization(self) -> None:
        mix_url = "https://www.youtube.com/watch?v=wwS2wAbdgyQ&list=RDwwS2wAbdgyQ&start_radio=1"
        self.assertEqual(
            _normalize_youtube_url(mix_url),
            "https://www.youtube.com/watch?v=wwS2wAbdgyQ",
        )
        self.assertEqual(
            _normalize_youtube_url("https://youtu.be/wwS2wAbdgyQ?si=abc123"),
            "https://www.youtube.com/watch?v=wwS2wAbdgyQ",
        )
        self.assertEqual(
            _clean_song_title_for_search("Nơi Này Có Anh (Official MV) [4K]"),
            "Nơi Này Có Anh",
        )

    def test_websocket_hello_and_modern_mcp_discovery(self) -> None:
        client = TestClient(app)
        with client.websocket_connect(
            "/xiaozhi/v1/",
            headers={
                "Authorization": "Bearer piggy-lan-token",
                "Device-Id": "aa:bb:cc:11:22:33",
                "Protocol-Version": "1",
            },
        ) as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "hello",
                        "version": 1,
                        "features": {"mcp": True, "mcp_20260728": True},
                        "transport": "websocket",
                        "audio_params": {"format": "opus", "sample_rate": 16000, "channels": 1},
                    }
                )
            )
            hello_ack = json.loads(ws.receive_text())
            self.assertEqual(hello_ack["type"], "hello")
            self.assertEqual(hello_ack["audio_params"]["sample_rate"], 24000)

            # Server tự động gửi gói MCP server/discover ngay sau hello
            disc_req = json.loads(ws.receive_text())
            self.assertEqual(disc_req["type"], "mcp")
            self.assertEqual(disc_req["payload"]["method"], "server/discover")
            disc_id = disc_req["payload"]["id"]

            ws.send_text(
                json.dumps(
                    {
                        "type": "mcp",
                        "payload": {
                            "jsonrpc": "2.0",
                            "id": disc_id,
                            "result": {
                                "resultType": "complete",
                                "supportedVersions": ["2026-07-28"],
                                "capabilities": {"tools": {}},
                            },
                        },
                    }
                )
            )

            # Tiếp theo server gửi tools/list
            list_req = json.loads(ws.receive_text())
            self.assertEqual(list_req["payload"]["method"], "tools/list")
            list_id = list_req["payload"]["id"]
            ws.send_text(
                json.dumps(
                    {
                        "type": "mcp",
                        "payload": {
                            "jsonrpc": "2.0",
                            "id": list_id,
                            "result": {
                                "resultType": "complete",
                                "tools": [
                                    {
                                        "name": "self.piggy.action",
                                        "description": "Move piggy",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {"action": {"type": "string"}},
                                            "required": ["action"],
                                        },
                                    }
                                ],
                            },
                        },
                    }
                )
            )

            # Khi chưa cấu hình GEMINI_API_KEY thật, server trả cảnh báo thân thiện xuống màn hình robot
            alert_msg = json.loads(ws.receive_text())
            self.assertEqual(alert_msg["type"], "alert")


if __name__ == "__main__":
    unittest.main()
