from __future__ import annotations

import json
import math
import struct
import unittest

from fastapi.testclient import TestClient

from audio_codec import (
    OpusToPcmDecoder,
    PcmToOpusEncoder,
    pack_xiaozhi_audio,
    unpack_xiaozhi_audio,
)
from mcp_bridge import DeviceMcpBridge, mcp_name_to_gemini
from server import app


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
        self.assertIn(mcp_name_to_gemini("self.piggy.action"), fn_names)
        self.assertIn(mcp_name_to_gemini("self.piggy.tail"), fn_names)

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
