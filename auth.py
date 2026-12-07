from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

SESSION_COOKIE_NAME = "piggy_admin_session"
SESSION_TTL_SEC = 7 * 24 * 3600  # 7 ngày


class AdminAuthManager:
    """Quản lý tài khoản đăng nhập Web Portal phục vụ thương mại hoá & bảo mật cấu hình cá nhân."""

    def __init__(self, store_path: Path, default_username: str, default_password: str) -> None:
        self._store_path = store_path
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        env_secret = os.getenv("SESSION_SECRET_KEY", "").strip()
        self._secret = (env_secret or f"piggy-hmac-{default_password}-{default_username}").encode("utf-8")
        self._username = default_username or "admin"
        self._password_hash = self._hash_password(default_password or "piggy-admin")
        self._load()

    @staticmethod
    def _hash_password(password: str, salt: str | None = None) -> str:
        s = salt or secrets.token_hex(8)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 120_000).hex()
        return f"{s}${digest}"

    @classmethod
    def _verify_hash(cls, password: str, stored: str) -> bool:
        if "$" not in stored:
            return False
        salt, _ = stored.split("$", 1)
        return hmac.compare_digest(cls._hash_password(password, salt), stored)

    def _load(self) -> None:
        if not self._store_path.exists():
            return
        try:
            data = json.loads(self._store_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if data.get("username"):
                    self._username = str(data["username"]).strip()
                if data.get("password_hash"):
                    self._password_hash = str(data["password_hash"])
                if data.get("secret_hex"):
                    self._secret = bytes.fromhex(str(data["secret_hex"]))
        except Exception:
            pass

    def _save(self) -> None:
        payload = {
            "username": self._username,
            "password_hash": self._password_hash,
            "secret_hex": self._secret.hex(),
            "updated_at": int(time.time()),
        }
        self._store_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    @property
    def username(self) -> str:
        return self._username

    def verify_credentials(self, username: str, password: str) -> bool:
        if not hmac.compare_digest(username.strip(), self._username):
            return False
        return self._verify_hash(password, self._password_hash)

    def update_credentials(self, new_username: str, new_password: str) -> None:
        u = new_username.strip()
        if len(u) < 2:
            raise ValueError("Tên đăng nhập tối thiểu 2 ký tự")
        if len(new_password) < 6:
            raise ValueError("Mật khẩu mới tối thiểu 6 ký tự")
        self._username = u
        self._password_hash = self._hash_password(new_password)
        # Xoay khoá ký phiên để vô hiệu hoá các phiên đăng nhập cũ
        self._secret = secrets.token_bytes(32)
        self._save()

    def create_session_token(self, username: str) -> str:
        exp = int(time.time()) + SESSION_TTL_SEC
        body = json.dumps({"u": username, "exp": exp}, separators=(",", ":")).encode("utf-8")
        b64 = base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def verify_session_token(self, token: str | None) -> str | None:
        if not token or "." not in token:
            return None
        b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        try:
            pad = "=" * (-len(b64) % 4)
            data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
            if int(data.get("exp", 0)) < int(time.time()):
                return None
            user = str(data.get("u", ""))
            return user if user == self._username else None
        except Exception:
            return None

    def is_request_authenticated(self, request: Request, fallback_api_token: str = "") -> bool:
        # 1. Cookie phiên đăng nhập trên trình duyệt Web
        cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
        if self.verify_session_token(cookie_tok):
            return True
        # 2. X-Auth-Token hoặc query token cho API automation / backward compatibility
        if fallback_api_token:
            hdr_tok = request.headers.get("x-auth-token", "").strip()
            q_tok = request.query_params.get("token", "").strip()
            if hdr_tok and hmac.compare_digest(hdr_tok, fallback_api_token):
                return True
            if q_tok and hmac.compare_digest(q_tok, fallback_api_token):
                return True
        return False

    def require_auth(self, request: Request, fallback_api_token: str = "") -> None:
        if not self.is_request_authenticated(request, fallback_api_token):
            raise HTTPException(status_code=401, detail="Vui lòng đăng nhập quản trị để tiếp tục")


def render_login_html(error_msg: str = "", default_user: str = "admin") -> str:
    err_block = (
        f'<div style="background:#5a1e32;color:#ffb8cc;padding:10px 12px;border-radius:10px;'
        f'margin-bottom:14px;font-size:13px;border:1px solid #ff6b98">⚠️ {error_msg}</div>'
        if error_msg
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Đăng Nhập — Piggy Companion AI Studio</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  font-family:system-ui,-apple-system,sans-serif;
  background:radial-gradient(circle at top,#2a1938 0%,#0f0b14 70%);color:#f9eaf2;padding:16px}}
.box{{width:100%;max-width:410px;background:#1b1424;border:1px solid #452e59;border-radius:20px;
  padding:28px 24px;box-shadow:0 20px 50px rgba(0,0,0,.55)}}
.logo{{font-size:44px;text-align:center;margin-bottom:6px}}
h1{{margin:0 0 6px;font-size:22px;text-align:center;color:#ff89b0}}
p.sub{{margin:0 0 20px;text-align:center;font-size:13px;color:#b8a5c7}}
label{{display:block;font-size:12px;color:#d6c3e6;margin:10px 0 5px;font-weight:600}}
input{{width:100%;padding:11px 13px;border-radius:11px;border:1px solid #55396e;background:#110c18;
  color:#fff;font-size:14px;outline:none}}
input:focus{{border-color:#ff72a3}}
button{{width:100%;margin-top:18px;padding:12px;border:none;border-radius:12px;
  background:linear-gradient(135deg,#ff5c8d,#c9429b);color:#fff;font-weight:700;font-size:15px;cursor:pointer}}
button:hover{{opacity:.93}}
.hint{{margin-top:16px;font-size:12px;color:#9986aa;text-align:center;line-height:1.5}}
</style></head><body>
<form class="box" method="POST" action="/login">
  <div class="logo">🐷✨</div>
  <h1>Companion AI Studio</h1>
  <p class="sub">Quản trị Nhân cách, Giọng nói & Âm nhạc cho Robot</p>
  {err_block}
  <label>Tên đăng nhập</label>
  <input name="username" value="{default_user}" autocomplete="username" required>
  <label>Mật khẩu quản trị</label>
  <input name="password" type="password" placeholder="Nhập ADMIN_PASSWORD hoặc Auth Token" autocomplete="current-password" required>
  <button type="submit">🔐 Đăng Nhập Hệ Thống</button>
  <div class="hint">Mặc định lần đầu: tài khoản <b>admin</b>, mật khẩu là <b>ADMIN_PASSWORD</b> (hoặc <b>WEBSOCKET_AUTH_TOKEN</b> trên Render). Bạn có thể đổi mật khẩu sau khi đăng nhập.</div>
</form></body></html>"""
