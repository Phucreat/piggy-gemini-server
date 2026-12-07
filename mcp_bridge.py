from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable
from google.genai import types

logger = logging.getLogger("piggy.mcp")

MODERN_MCP_VERSION = "2026-07-28"
LEGACY_MCP_VERSION = "2024-11-05"

VALID_EMOTIONS = [
    "neutral",
    "happy",
    "laughing",
    "loving",
    "winking",
    "surprised",
    "thinking",
    "sleepy",
    "sad",
    "angry",
]


def mcp_name_to_gemini(mcp_name: str) -> str:
    """Chuyển tên MCP có dấu chấm (vd: self.piggy.action) sang định danh hợp lệ của Gemini."""
    sanitized = mcp_name.replace(".", "__").replace("-", "_")
    if not sanitized or not (sanitized[0].isalpha() or sanitized[0] == "_"):
        sanitized = f"tool_{sanitized}"
    return sanitized[:64]


def _clean_json_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Chuẩn hóa JSON Schema từ ESP32 MCP sang định dạng OpenAPI Schema cho Gemini Tool."""
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}

    raw_type = str(schema.get("type", "object")).upper()
    out: dict[str, Any] = {"type": raw_type}

    if "description" in schema and isinstance(schema["description"], str):
        out["description"] = schema["description"]
    if "enum" in schema and isinstance(schema["enum"], list):
        out["enum"] = [str(x) for x in schema["enum"]]
    if raw_type in {"INTEGER", "NUMBER"}:
        if "minimum" in schema:
            out["minimum"] = schema["minimum"]
        if "maximum" in schema:
            out["maximum"] = schema["maximum"]

    if raw_type == "OBJECT":
        props = schema.get("properties", {})
        cleaned_props: dict[str, Any] = {}
        if isinstance(props, dict):
            for k, v in props.items():
                if isinstance(v, dict):
                    cleaned_props[k] = _clean_json_schema(v)
        out["properties"] = cleaned_props
        req = schema.get("required")
        if isinstance(req, list):
            valid_req = [r for r in req if isinstance(r, str) and r in cleaned_props]
            if valid_req:
                out["required"] = valid_req
    elif raw_type == "ARRAY":
        items = schema.get("items")
        out["items"] = _clean_json_schema(items) if isinstance(items, dict) else {"type": "STRING"}

    return out


class DeviceMcpBridge:
    """Quản lý khám phá công cụ MCP (2026-07-28 & 2024-11-05) và thực thi lệnh xuống ESP32-S3."""

    def __init__(self, send_ws_json: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._send_ws_json = send_ws_json
        self._next_rpc_id = 100
        self._pending: dict[int | str, asyncio.Future[dict[str, Any]]] = {}
        self._use_modern = True
        self.session_id: str = ""
        # Ánh xạ tên hàm Gemini -> thông tin tool gốc trên ESP32
        self.gemini_to_mcp: dict[str, str] = {}
        self.raw_tools: list[dict[str, Any]] = []

    def _modern_meta(self) -> dict[str, Any]:
        return {
            "io.modelcontextprotocol/protocolVersion": MODERN_MCP_VERSION,
            "io.modelcontextprotocol/clientInfo": {
                "name": "piggy-gemini-live-server",
                "version": "1.0.0",
            },
            "io.modelcontextprotocol/clientCapabilities": {},
        }

    async def _rpc_call(
        self, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0
    ) -> dict[str, Any]:
        self._next_rpc_id += 1
        rpc_id = self._next_rpc_id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[rpc_id] = fut

        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        envelope: dict[str, Any] = {"type": "mcp", "payload": payload}
        if self.session_id:
            envelope["session_id"] = self.session_id

        try:
            await self._send_ws_json(envelope)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(rpc_id, None)

    def handle_device_mcp_message(self, payload: dict[str, Any]) -> None:
        """Nhận phản hồi JSON-RPC từ ESP32 và đánh thức Future đang chờ."""
        rpc_id = payload.get("id")
        if rpc_id in self._pending:
            fut = self._pending[rpc_id]
            if not fut.done():
                fut.set_result(payload)

    async def warmup_tools(self, supports_modern_hint: bool = True) -> list[dict[str, Any]]:
        """Tự động khám phá toàn bộ danh sách MCP Tools từ ESP32 (hỗ trợ phân trang cursor)."""
        self.raw_tools.clear()
        self.gemini_to_mcp.clear()
        self._use_modern = supports_modern_hint

        try:
            if self._use_modern:
                disc = await self._rpc_call(
                    "server/discover", {"_meta": self._modern_meta()}, timeout=3.5
                )
                if "error" in disc:
                    err_code = disc["error"].get("code")
                    if err_code == -32601:
                        logger.info("Thiết bị dùng MCP Legacy (2024-11-05), chuyển sang initialize...")
                        self._use_modern = False
                    else:
                        logger.warning("MCP discover trả lỗi: %s", disc["error"])
                        self._use_modern = False

            if not self._use_modern:
                await self._rpc_call(
                    "initialize",
                    {
                        "protocolVersion": LEGACY_MCP_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "piggy-gemini-live-server", "version": "1.0.0"},
                    },
                    timeout=3.5,
                )

            cursor: str | None = None
            for _page in range(10):
                params: dict[str, Any] = {}
                if self._use_modern:
                    params["withUserTools"] = False
                    params["_meta"] = self._modern_meta()
                if cursor:
                    params["cursor"] = cursor

                resp = await self._rpc_call("tools/list", params, timeout=4.0)
                result = resp.get("result", {})
                page_tools = result.get("tools", [])
                if isinstance(page_tools, list):
                    for tool in page_tools:
                        if isinstance(tool, dict) and "name" in tool:
                            self.raw_tools.append(tool)
                            g_name = mcp_name_to_gemini(tool["name"])
                            self.gemini_to_mcp[g_name] = tool["name"]

                cursor = result.get("nextCursor")
                if not cursor:
                    break

            logger.info(
                "Đã đồng bộ %d công cụ MCP từ Robot Lợn Con: %s",
                len(self.raw_tools),
                [t["name"] for t in self.raw_tools],
            )
        except Exception as exc:
            logger.warning("Không thể lấy danh sách MCP trong lúc warmup (sẽ dùng bộ mặc định): %s", exc)
            self._load_default_piggy_catalog()

        if not self.raw_tools:
            self._load_default_piggy_catalog()

        return self.raw_tools

    def _load_default_piggy_catalog(self) -> None:
        """Bộ schema dự phòng khớp 100% với PiggyPuppyBoard nếu kết nối mạng trễ lúc khởi tạo."""
        defaults = [
            {
                "name": "self.piggy.action",
                "description": (
                    "Control 4-legged + 1-tail Piggy robot actions: walk_forward, walk_backward, "
                    "turn_left, turn_right, wag_tail, wiggle_butt, forage, sit, stand, sleep, "
                    "stretch, shake_left_paw, shake_right_paw, bounce, dance, home."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string"},
                        "steps": {"type": "integer", "minimum": 1, "maximum": 30},
                        "speed": {"type": "integer", "minimum": 140, "maximum": 2400},
                        "amplitude": {"type": "integer", "minimum": 10, "maximum": 60},
                    },
                    "required": ["action"],
                },
            },
            {
                "name": "self.piggy.tail",
                "description": "Control piggy tail: mode in [wag, perk_up, droop, center, angle].",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "mode": {"type": "string"},
                        "cycles": {"type": "integer", "minimum": 1, "maximum": 20},
                        "speed": {"type": "integer", "minimum": 120, "maximum": 1000},
                        "angle": {"type": "integer", "minimum": 25, "maximum": 155},
                    },
                    "required": ["mode"],
                },
            },
            {
                "name": "self.piggy.set_face_style",
                "description": "Switch round 1.28-inch face theme: cute_pink, cyber_dark, classic_emoji.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"style": {"type": "string"}},
                    "required": ["style"],
                },
            },
            {
                "name": "self.piggy.stop",
                "description": "Immediately stop robot movement and return to neutral home stance.",
                "inputSchema": {"type": "object", "properties": {}},
            },
        ]
        self.raw_tools = defaults
        self.gemini_to_mcp = {mcp_name_to_gemini(t["name"]): t["name"] for t in defaults}

    def build_gemini_tools(
        self, enable_google_search: bool = True, non_blocking: bool = True
    ) -> list[types.Tool]:
        """Tạo danh sách công cụ cho Gemini Live (MCP + Cảm xúc mặt lợn + Search)."""
        fn_kwargs: dict[str, Any] = {"behavior": "NON_BLOCKING"} if non_blocking else {}
        declarations: list[types.FunctionDeclaration] = [
            types.FunctionDeclaration(
                name="set_piggy_emotion",
                description=(
                    "Update the facial expression on the Piggy robot's 1.28-inch circular screen. "
                    f"Choose one of: {', '.join(VALID_EMOTIONS)}."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "emotion": {
                            "type": "STRING",
                            "enum": VALID_EMOTIONS,
                            "description": "Target facial expression on the robot screen.",
                        }
                    },
                    "required": ["emotion"],
                },
                **fn_kwargs,
            ),
            types.FunctionDeclaration(
                name="save_user_memory",
                description=(
                    "Save an important personal memory, feeling, preference, life event, or confiding "
                    "note shared by the user so you remember it across future conversations."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "category": {
                            "type": "STRING",
                            "description": "Short tag: tam_su, so_thich, ky_niem, cong_viec, thoi_quen",
                        },
                        "content": {
                            "type": "STRING",
                            "description": "Concise Vietnamese summary of what the user shared.",
                        },
                        "mood": {
                            "type": "STRING",
                            "description": "User's emotional state when sharing (e.g. vui, buon, met, nho).",
                        },
                    },
                    "required": ["content"],
                },
                **fn_kwargs,
            ),
            types.FunctionDeclaration(
                name="play_music",
                description=(
                    "Search and stream music from YouTube (song title + artist, or YouTube link) "
                    "or relaxing radio (radio:lofi, radio:acoustic, radio:ambient, radio:jazz) "
                    "directly through the robot's speaker."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "query": {
                            "type": "STRING",
                            "description": "Song name + artist, YouTube URL, or radio:lofi / radio:acoustic.",
                        }
                    },
                    "required": ["query"],
                },
                **fn_kwargs,
            ),
            types.FunctionDeclaration(
                name="stop_music",
                description="Stop any music or radio currently streaming on the robot speaker.",
                parameters={"type": "OBJECT", "properties": {}},
                **fn_kwargs,
            ),
        ]

        for tool in self.raw_tools:
            mcp_name = tool["name"]
            g_name = mcp_name_to_gemini(mcp_name)
            declarations.append(
                types.FunctionDeclaration(
                    name=g_name,
                    description=tool.get("description", f"Execute device tool {mcp_name}"),
                    parameters=_clean_json_schema(tool.get("inputSchema")),
                    **fn_kwargs,
                )
            )

        tools_list: list[types.Tool] = [types.Tool(function_declarations=declarations)]
        if enable_google_search:
            tools_list.append(types.Tool(google_search=types.GoogleSearch()))
        return tools_list

    async def call_device_tool(self, gemini_fn_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Gửi lệnh tools/call xuống ESP32 và trả về kết quả cho Gemini Live."""
        mcp_name = self.gemini_to_mcp.get(gemini_fn_name)
        if not mcp_name:
            return {"error": f"Unknown tool: {gemini_fn_name}"}

        params: dict[str, Any] = {
            "name": mcp_name,
            "arguments": arguments or {},
        }
        if self._use_modern:
            params["_meta"] = self._modern_meta()

        try:
            resp = await self._rpc_call("tools/call", params, timeout=6.0)
            if "error" in resp:
                return {"error": resp["error"].get("message", "MCP error")}
            result = resp.get("result", {})
            content = result.get("content", [])
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and "text" in c]
            return {
                "ok": not result.get("isError", False),
                "output": "\n".join(texts) if texts else "true",
            }
        except asyncio.TimeoutError:
            return {"error": f"Timeout waiting for ESP32 tool {mcp_name}"}
        except Exception as exc:
            return {"error": str(exc)}
