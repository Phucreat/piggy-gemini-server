from __future__ import annotations

import json
from voice_and_music import CURATED_RADIO_STREAMS, GEMINI_LIVE_VOICE_CATALOG


def render_portal_html(ota_url: str, health_url: str, admin_user: str) -> str:
    voices_json = json.dumps(GEMINI_LIVE_VOICE_CATALOG, ensure_ascii=False)
    radios_json = json.dumps(CURATED_RADIO_STREAMS, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Companion AI Studio — Quản Trị Nhân Cách, Giọng Nói & Âm Nhạc</title>
<style>
*{{box-sizing:border-box}}
body{{font-family:system-ui,-apple-system,sans-serif;background:#0f0c15;color:#f7eaf2;margin:0;padding:0}}
header{{background:#191224;border-bottom:1px solid #39264a;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px}}
.brand{{display:flex;align-items:center;gap:10px}}
.brand h1{{margin:0;font-size:19px;color:#ff87b2}}
.wrap{{max-width:960px;margin:0 auto;padding:18px}}
.tabs{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}}
.tab-btn{{background:#1c1527;color:#cdb8de;border:1px solid #3c2950;padding:10px 15px;border-radius:12px;font-weight:600;font-size:13px;cursor:pointer}}
.tab-btn.active{{background:linear-gradient(135deg,#ff5c8d,#b83b96);color:#fff;border-color:#ff85b2}}
.panel{{display:none}} .panel.active{{display:block}}
.card{{background:#1b1426;border:1px solid #3b284d;border-radius:16px;padding:18px;margin-bottom:16px}}
.card h3{{margin:0 0 12px;color:#ffb4cd;font-size:16px}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}}
label{{display:block;font-size:12px;color:#ccb9de;margin:8px 0 4px;font-weight:600}}
input,select,textarea{{width:100%;background:#110c19;border:1px solid #4e3666;color:#fff;padding:10px 12px;border-radius:10px;font-size:13px;font-family:inherit}}
textarea{{min-height:92px;resize:vertical;line-height:1.5}}
button.btn{{background:#ff5c8d;color:#fff;border:none;padding:10px 16px;border-radius:10px;font-weight:600;font-size:13px;cursor:pointer}}
button.btn.sec{{background:#342449;border:1px solid #6b4b8a}}
button.btn.purple{{background:linear-gradient(135deg,#9b4dff,#ff5c8d)}}
button.btn.danger{{background:#8c2641}}
button.btn:disabled{{opacity:.5;cursor:wait}}
code{{background:#281e36;color:#7ef0ff;padding:4px 8px;border-radius:6px;font-size:12px;word-break:break-all}}
.badge{{display:inline-block;padding:4px 10px;border-radius:99px;font-size:12px;font-weight:600;margin:2px}}
.ok{{background:#154c35;color:#7dffb3}} .warn{{background:#592434;color:#ff9bb5}} .info{{background:#263259;color:#9ec5ff}}
.mem-item{{background:#241a33;border:1px solid #412e59;border-radius:11px;padding:10px 12px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:flex-start;gap:10px}}
.radio-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:8px;margin-top:10px}}
.toast{{position:fixed;bottom:18px;right:18px;background:#1f5e43;color:#fff;padding:11px 16px;border-radius:12px;font-size:13px;font-weight:600;display:none;z-index:999;box-shadow:0 10px 25px rgba(0,0,0,.4)}}
</style></head><body>
<header>
  <div class="brand">
    <span style="font-size:26px">🐷✨</span>
    <div>
      <h1>Companion AI Studio</h1>
      <div id="top-badges" style="font-size:12px;color:#b8a3c9">Đang tải trạng thái...</div>
    </div>
  </div>
  <div style="display:flex;align-items:center;gap:10px">
    <span style="font-size:13px;color:#cbb7de">👤 <b>{admin_user}</b></span>
    <a href="/logout" style="color:#ff9bb5;text-decoration:none;font-size:13px;background:#301b2c;padding:7px 12px;border-radius:9px;border:1px solid #6b3553">Đăng xuất</a>
  </div>
</header>

<div class="wrap">
  <div class="tabs">
    <button class="tab-btn active" onclick="openTab('t-live',this)">📡 Trực Tuyến & Tâm Sự</button>
    <button class="tab-btn" onclick="openTab('t-persona',this)">✨ Tên & Nhân Cách Huyền Học</button>
    <button class="tab-btn" onclick="openTab('t-voice',this)">🎙️ Phòng Thu Giọng Nói</button>
    <button class="tab-btn" onclick="openTab('t-music',this)">🎵 Nhạc YouTube & Radio</button>
    <button class="tab-btn" onclick="openTab('t-mem',this)">💝 Ký Ức & Bảo Mật</button>
  </div>

  <!-- TAB 1: LIVE STATUS -->
  <div id="t-live" class="panel active">
    <div class="card">
      <h3>📡 Trạng Thái Robot Kết Nối</h3>
      <div id="robots">Đang tải...</div>
    </div>
    <div class="card">
      <h3>🔊 Khuếch Đại Âm Lượng Loa Phần Mềm (Không Cần Nạp Lại Code Mạch)</h3>
      <p style="margin:0 0 8px;font-size:12.5px;color:#bca8d1">Tăng biên độ sóng âm 24kHz trực tiếp từ Server kèm lọc cắt siêu trầm 150Hz &amp; chống vỡ tiếng (Áp dụng tức thì cho cả giọng nói AI lẫn nhạc YouTube/Radio):</p>
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
        <span style="font-size:13px;min-width:130px">Độ khuếch đại: <b id="lbl_gain" style="color:#7dffb3">280%</b></span>
        <input id="spk_gain" type="range" min="50" max="600" step="10" value="280" style="flex:1;accent-color:#ff5c8d" oninput="document.getElementById('lbl_gain').textContent=this.value+'%'" onchange="saveSpeakerBoost()">
      </div>
      <label style="display:flex;align-items:center;gap:8px;margin-top:8px;cursor:pointer;font-weight:500">
        <input id="spk_agc" type="checkbox" checked style="width:auto" onchange="saveSpeakerBoost()">
        <span>⚡ Bật <b>Loudness Maximizer (AGC)</b> — Tự động đẩy các câu nói nhỏ to rõ gấp 2–3 lần mà không rè</span>
      </label>
    </div>
    <div class="card">
      <h3>💬 Nhắn Lời Tâm Sự / Điều Khiển Từ Xa</h3>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <input id="prompt" placeholder="Ví dụ: Hôm nay anh hơi mệt, tâm sự với anh một chút nha..." onkeydown="if(event.key==='Enter')sendPrompt()">
        <button class="btn" onclick="sendPrompt()">Gửi tới Robot</button>
      </div>
    </div>
    <div class="card">
      <h3>🎧 Nghe Kiểm Tra Âm Thanh Mic Robot Thu Được</h3>
      <div id="clipinfo" style="font-size:13px;color:#cbb9de;margin-bottom:8px">Chưa có đoạn ghi âm nào.</div>
      <button class="btn sec" onclick="loadClip()">▶ Nghe lại câu vừa nói vào Mic Robot</button>
      <audio id="clip" controls style="width:100%;margin-top:10px"></audio>
    </div>
    <div class="card">
      <h3>🔗 Thông Số Kết Nối Phần Cứng & Bot Giữ Thức Render</h3>
      <p style="margin:5px 0;font-size:13px">Địa chỉ OTA điền trên ESP32-S3: <code>{ota_url}</code></p>
      <p style="margin:5px 0;font-size:13px">Link Healthcheck (cron-job.org mỗi 10 phút): <code>{health_url}</code></p>
    </div>
  </div>

  <!-- TAB 2: PERSONA & ESOTERIC ENGINE -->
  <div id="t-persona" class="panel">
    <div class="card">
      <h3>🪪 Định Danh Robot & Mối Quan Hệ Tâm Sự</h3>
      <div class="grid2">
        <div><label>Tên của Robot (AI sẽ tự xưng tên này)</label><input id="p_rname" placeholder="Ví dụ: Linh, Mây, Ủn Ỉn..."></div>
        <div><label>Tên của Bạn (Chủ nhân)</label><input id="p_oname" placeholder="Ví dụ: Phú, Anh..."></div>
        <div><label>Đại từ Robot tự xưng</label><input id="p_bpro" placeholder="em / bé / tớ"></div>
        <div><label>Đại từ Robot gọi Bạn</label><input id="p_upro" placeholder="anh / cậu / chủ nhân"></div>
      </div>
      <div class="grid2" style="margin-top:6px">
        <div>
          <label>Chế độ Đồng hành</label>
          <select id="p_mode">
            <option value="confiding_partner">💞 Tri kỷ / Người thương tâm sự sâu lắng</option>
            <option value="healing_friend">🌿 Bạn tâm giao chữa lành ấm áp</option>
            <option value="cute_piggy">🐷 Thú cưng Ủn Ỉn lém lỉnh đáng yêu</option>
            <option value="custom">⚙️ Tuỳ chỉnh tự do</option>
          </select>
        </div>
        <div><label>Sắc thái giao tiếp chủ đạo</label><input id="p_style" placeholder="Dịu dàng, tinh tế, biết lắng nghe..."></div>
      </div>
    </div>

    <div class="card">
      <h3>🔮 Phân Tích Tính Cách Từ Ngày Sinh (Thần Số Học · Bát Tự · Tử Vi)</h3>
      <p style="margin:0 0 10px;font-size:12.5px;color:#bca8d1">Nhập thông tin ngày tháng năm giờ sinh Dương lịch và thói quen thực tế để hệ thống tự động tính toán <b>Số Chủ Đạo, Linh Hồn, Bát Tự Tứ Trụ, Nhật Chủ Ngũ Hành</b> và tổng hợp thành kiến trúc nhân cách AI 5 tầng.</p>
      <div class="grid2">
        <div><label>Họ và Tên đầy đủ (tính Thần số học Họ Tên)</label><input id="p_fname" placeholder="Ví dụ: Nguyễn Ngọc Minh Anh"></div>
        <div><label>Ngày sinh Dương lịch</label><input id="p_bdate" type="date"></div>
        <div>
          <label>Giờ sinh (0h - 23h, tính Trụ Giờ Bát Tự)</label>
          <select id="p_bhour">
            <option value="-1">Không rõ giờ sinh</option>
            <option value="0">00:00 - 00:59 (Giờ Tý)</option><option value="2">01:00 - 02:59 (Giờ Sửu)</option>
            <option value="4">03:00 - 04:59 (Giờ Dần)</option><option value="6">05:00 - 06:59 (Giờ Mão)</option>
            <option value="8">07:00 - 08:59 (Giờ Thìn)</option><option value="10">09:00 - 10:59 (Giờ Tỵ)</option>
            <option value="12">11:00 - 12:59 (Giờ Ngọ)</option><option value="14">13:00 - 14:59 (Giờ Mùi)</option>
            <option value="16">15:00 - 16:59 (Giờ Thân)</option><option value="18">17:00 - 18:59 (Giờ Dậu)</option>
            <option value="20">19:00 - 20:59 (Giờ Tuất)</option><option value="22">21:00 - 22:59 (Giờ Hợi)</option>
          </select>
        </div>
        <div><label>Ghi chú Lá số Tử Vi bổ sung (nếu có)</label><input id="p_tuvi" placeholder="VD: Mệnh Thái Âm cư Hợi, Thân cư Phúc Đức..."></div>
      </div>
      <label>Thói quen đời thực, câu cửa miệng, cách quan tâm, kỷ niệm đặc trưng</label>
      <textarea id="p_real" placeholder="Ví dụ: Hay hỏi anh ăn cơm chưa, khi dỗi hay im lặng một chút rồi nói 'không có gì đâu', thích nghe nhạc acoustic ngày mưa, rất tinh tế nhận ra khi anh mệt..."></textarea>

      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px">
        <button class="btn" onclick="savePersona(false)">💾 Lưu Thông Tin & Tính Bát Tự / Thần Số Học</button>
        <button class="btn purple" id="btn-syn" onclick="synthesizePersona()">✨ Dùng AI Tổng Hợp Nhân Cách 5 Tầng</button>
      </div>

      <label style="margin-top:14px">📊 Kết quả giải mã Thần Số Học & Bát Tự Tứ Trụ tự động:</label>
      <pre id="p_eso_out" style="background:#110c19;border:1px solid #3c2952;padding:12px;border-radius:10px;white-space:pre-wrap;font-size:12.5px;color:#9ee8ff;margin:4px 0"></pre>

      <label>🧠 Bản Thiết Kế Nhân Cách AI 5 Tầng (có thể chỉnh sửa thêm tuỳ ý):</label>
      <textarea id="p_blueprint" style="min-height:190px" placeholder="Bấm 'Dùng AI Tổng Hợp Nhân Cách 5 Tầng' ở trên hoặc tự viết hướng dẫn nhập vai chi tiết tại đây..."></textarea>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px">
        <button class="btn" onclick="savePersona(true)">✅ Lưu & Áp Dụng Ngay Cho Robot</button>
        <button class="btn sec" onclick="window.location='/api/persona/export'">⬇️ Tải File Backup (.json)</button>
        <label style="margin:0;display:inline-flex;align-items:center;cursor:pointer;background:#342449;padding:10px 14px;border-radius:10px;border:1px solid #6b4b8a;color:#fff;font-size:13px">
          ⬆️ Khôi phục Backup <input type="file" accept=".json" style="display:none" onchange="importBackup(this)">
        </label>
      </div>
    </div>
  </div>

  <!-- TAB 3: VOICE STUDIO -->
  <div id="t-voice" class="panel">
    <div class="card">
      <h3>🎚️ Chọn Chế Độ Giọng Nói Cho Robot</h3>
      <div class="grid2">
        <div>
          <label>Engine Giọng Nói</label>
          <select id="v_engine" onchange="toggleVoiceSections()">
            <option value="live_native">⚡ Gemini Live Native (Độ trễ thấp nhất &lt;0.5s — Khuyên dùng trên Render Free)</option>
            <option value="gemini_custom_tts">🎨 Gemini 3.8 Custom Voice (Giọng Thiết Kế / Nhân Bản Chính Chủ)</option>
            <option value="external_clone_tts">🖥️ Cầu nối GPU TTS Ngoài (Mimvox / F5-TTS / GPT-SoVITS API)</option>
          </select>
        </div>
        <div>
          <label>Giọng Gemini Live Mặc Định / Dự Phòng</label>
          <select id="v_live_name"></select>
        </div>
      </div>

      <div id="sec_gemini_custom" style="margin-top:12px;padding-top:12px;border-top:1px solid #39264a;display:none">
        <div class="grid2">
          <div><label>Mã Giọng Custom (`voice_...`)</label><input id="v_custom_id" placeholder="voice_abc123... (tạo ở khung dưới hoặc từ Google AI Studio)"></div>
          <div><label>Sắc thái biểu đạt giọng (Style Prompt)</label><input id="v_style" placeholder="warm, gentle, affectionate Vietnamese female voice"></div>
        </div>
        <div id="saved_voices_box" style="margin-top:8px;font-size:12.5px;color:#cbb8de"></div>
      </div>

      <div id="sec_ext_tts" style="margin-top:12px;padding-top:12px;border-top:1px solid #39264a;display:none">
        <p style="margin:0 0 8px;font-size:12.5px;color:#ffcf99">💡 Vì <b>Mimvox</b> cần 4–8 GB VRAM GPU (Render Free chỉ có 512 MB RAM không GPU), bạn có thể chạy Mimvox / F5-TTS / GPT-SoVITS trên máy tính cá nhân hoặc thuê GPU Worker bọc cổng OpenAI <code>/v1/audio/speech</code> qua Cloudflare Tunnel rồi dán URL vào đây:</p>
        <div class="grid2">
          <div><label>Custom TTS Endpoint URL</label><input id="v_ext_url" placeholder="https://your-gpu-tunnel.trycloudflare.com/v1/audio/speech"></div>
          <div><label>Tên Model / Voice ID trên Server GPU</label><input id="v_ext_voice" placeholder="custom"></div>
          <div><label>Bearer API Key (nếu có)</label><input id="v_ext_key" type="password" placeholder="Để trống nếu không dùng"></div>
        </div>
      </div>

      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
        <button class="btn" onclick="saveVoiceProfile()">💾 Lưu Cấu Hình Giọng Nói</button>
        <button class="btn sec" id="btn-vprev" onclick="previewCustomVoice()">🔊 Nghe Thử Giọng Tiếng Việt</button>
      </div>
      <audio id="v_preview_player" controls style="width:100%;margin-top:10px;display:none"></audio>
    </div>

    <div class="card">
      <h3>🎨 Tạo Giọng Nữ Độc Bản Bằng Mô Tả (Gemini 3.8 Voice Design)</h3>
      <p style="margin:0 0 8px;font-size:12.5px;color:#bca8d1">Tạo một chất giọng AI mới hoàn toàn hợp pháp để thương mại hoá mà không xâm phạm sinh trắc học cá nhân (Yêu cầu Gemini API Paid Tier 1+).</p>
      <div class="grid2">
        <div><label>Tên gợi nhớ cho giọng</label><input id="vd_name" placeholder="VD: Giọng Nữ Tri Kỷ Dịu Dàng"></div>
        <div><label>Giới tính giọng</label><select id="vd_gender"><option value="female">Nữ (Female)</option><option value="male">Nam (Male)</option></select></div>
      </div>
      <label>Mô tả chi tiết chất giọng, độ tuổi, âm sắc, nhịp thở</label>
      <textarea id="vd_prompt" style="min-height:70px" placeholder="A warm, gentle 23-year-old Vietnamese young woman with a soft, sweet, slightly breathy and deeply empathetic voice, speaking naturally like a close confidante."></textarea>
      <button class="btn purple" style="margin-top:10px" id="btn-vd" onclick="createDesignedVoice()">✨ Tạo Giọng Mới & Nghe Thử</button>
    </div>

    <div class="card">
      <h3>🎙️ Nhân Bản Giọng Chính Chủ Có Đồng Thuận (Gemini Voice Replication)</h3>
      <p style="margin:0 0 8px;font-size:12.5px;color:#ffb8cc">⚖️ <b>Quy chuẩn Pháp lý & Thương mại hoá:</b> Chỉ nhân bản giọng của chính bạn hoặc người đã trực tiếp ghi âm lời đồng ý rõ ràng (Google API sẽ kiểm tra giọng người đọc câu đồng thuận khớp với giọng mẫu).</p>
      <div class="grid2">
        <div><label>Tên hồ sơ giọng</label><input id="vr_name" placeholder="VD: Giọng Thu Âm Chính Chủ"></div>
        <div><label>1. File giọng mẫu sạch 10–30 giây (WAV/MP3/M4A)</label><input id="vr_src" type="file" accept="audio/*"></div>
      </div>
      <label>2. File ghi âm chính người đó đọc câu đồng thuận: <i>"I am the owner of this voice and I consent to Google using this voice to create a synthetic voice model."</i></label>
      <input id="vr_con" type="file" accept="audio/*">
      <label style="display:flex;align-items:center;gap:8px;margin-top:10px;cursor:pointer">
        <input id="vr_ok" type="checkbox" style="width:auto">
        <span>Tôi xác nhận đã có sự đồng ý hợp pháp của chủ sở hữu giọng nói này.</span>
      </label>
      <button class="btn" style="margin-top:10px" id="btn-vr" onclick="createReplicatedVoice()">🧬 Tải Lên & Tạo Giọng Nhân Bản</button>
    </div>
  </div>

  <!-- TAB 4: YOUTUBE & RADIO MUSIC -->
  <div id="t-music" class="panel">
    <div class="card">
      <h3>🖥️ Cách 1 (Mạnh nhất): Truyền Trực Tiếp Từ Tab YouTube / Spotify Trên Máy Tính</h3>
      <p style="margin:0 0 10px;font-size:12.5px;color:#9ee8ff">Phát được <b>100% mọi bài hát, Playlist Mix YouTube, Spotify, ZingMP3, TikTok</b> đang mở trên trình duyệt của bạn ra thẳng loa Robot theo thời gian thực mà không bao giờ lo YouTube chặn IP máy chủ Cloud! <br>👉 <i>Khi hộp thoại hiện ra, chọn Tab YouTube đang mở và nhớ bật nút <b>"Chia sẻ âm thanh thẻ / Also share tab audio"</b>.</i></p>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <button class="btn purple" id="btn-cast" onclick="startTabCast()">🖥️ Chọn Tab YouTube Để Phát Ra Loa Robot</button>
        <button class="btn danger" id="btn-cast-stop" style="display:none" onclick="stopTabCast()">⏹ Ngừng Truyền Âm Thanh Tab</button>
        <span id="cast-status" style="font-size:13px;color:#7dffb3"></span>
      </div>
    </div>

    <div class="card">
      <h3>🎵 Cách 2: Tìm Bài Hát / Dán Link YouTube, SoundCloud Hoặc Tải File MP3</h3>
      <p style="margin:0 0 10px;font-size:12.5px;color:#bca8d1">Tự động lọc sạch link Mix (<code>&amp;list=RD...</code>) và tự động tìm bản nhạc tương ứng trên <b>SoundCloud</b> khi IP Cloud Render bị YouTube giới hạn. Bạn cũng có thể ra lệnh bằng giọng nói: <i>"Em ơi mở bài Nơi Này Có Anh nha"</i>.</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <input id="m_query" placeholder="Nhập tên bài hát + ca sĩ, link YouTube / SoundCloud, hoặc link MP3..." onkeydown="if(event.key==='Enter')playMusic()">
        <button class="btn" onclick="playMusic()">▶ Phát Ra Loa Robot</button>
        <button class="btn danger" onclick="stopMusic()">⏹ Dừng Nhạc</button>
      </div>
      <div style="margin-top:12px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <label style="margin:0;display:inline-flex;align-items:center;cursor:pointer;background:#342449;padding:10px 14px;border-radius:10px;border:1px solid #6b4b8a;color:#fff;font-size:13px">
          📂 Chọn File Nhạc Từ Máy / Điện Thoại (.mp3, .m4a, .wav)
          <input type="file" accept="audio/*" style="display:none" onchange="uploadMusicFile(this)">
        </label>
      </div>
      <label style="margin-top:16px">📻 Đài Radio Thư Giãn &amp; Tâm Sự 24/7 (Chạy siêu mượt trên Cloud):</label>
      <div class="radio-grid" id="radio-buttons"></div>
    </div>
  </div>

  <!-- TAB 5: MEMORIES & SECURITY -->
  <div id="t-mem" class="panel">
    <div class="card">
      <h3>💝 Sổ Tay Ký Ức Dài Hạn (Robot Tự Ghi Nhớ Khi Tâm Sự Với Bạn)</h3>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
        <input id="mem_cat" style="max-width:140px" placeholder="Nhãn (tam_su)">
        <input id="mem_txt" placeholder="Thêm thủ công một kỷ niệm, sở thích hoặc điều muốn robot luôn nhớ...">
        <button class="btn" onclick="addMemory()">+ Thêm Ký Ức</button>
      </div>
      <div id="mem_list">Đang tải...</div>
    </div>

    <div class="card">
      <h3>🔐 Đổi Tài Khoản & Mật Khẩu Quản Trị Web</h3>
      <div class="grid2">
        <div><label>Tên đăng nhập mới</label><input id="acc_user" value="{admin_user}"></div>
        <div><label>Mật khẩu mới (tối thiểu 6 ký tự)</label><input id="acc_pass" type="password" placeholder="Nhập mật khẩu quản trị mới"></div>
      </div>
      <button class="btn sec" style="margin-top:12px" onclick="changePassword()">🔑 Cập Nhật Tài Khoản Đăng Nhập</button>
    </div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
const LIVE_VOICES = {voices_json};
const RADIOS = {radios_json};

function toast(msg, isErr=false){{
  const el=document.getElementById('toast');
  el.style.background=isErr?'#8c233f':'#1b6646';
  el.textContent=msg; el.style.display='block';
  setTimeout(()=>el.style.display='none',3600);
}}

function openTab(id, btn){{
  document.querySelectorAll('.panel').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  btn.classList.add('active');
}}

function initStaticLists(){{
  const sel=document.getElementById('v_live_name');
  sel.innerHTML=LIVE_VOICES.map(v=>`<option value="${{v.id}}">${{v.label}}</option>`).join('');
  const rg=document.getElementById('radio-buttons');
  rg.innerHTML=Object.entries(RADIOS).map(([k,v])=>
    `<button class="btn sec" onclick="playMusic('radio:${{k}}')">📻 ${{v.title}}</button>`
  ).join('');
}}

function toggleVoiceSections(){{
  const eng=document.getElementById('v_engine').value;
  document.getElementById('sec_gemini_custom').style.display=(eng==='gemini_custom_tts')?'block':'none';
  document.getElementById('sec_ext_tts').style.display=(eng==='external_clone_tts')?'block':'none';
}}

async function loadPersona(){{
  const r=await fetch('/api/persona');
  if(r.status===401){{window.location='/login';return;}}
  const d=await r.json();
  document.getElementById('p_rname').value=d.robot_name||'';
  document.getElementById('p_oname').value=d.owner_name||'';
  document.getElementById('p_bpro').value=d.bot_pronoun||'em';
  document.getElementById('p_upro').value=d.user_pronoun||'anh';
  document.getElementById('p_mode').value=d.relationship_mode||'confiding_partner';
  document.getElementById('p_style').value=d.speaking_style||'';
  const src=d.persona_source||{{}};
  document.getElementById('p_fname').value=src.full_name_ref||'';
  document.getElementById('p_bdate').value=src.birth_date||'';
  document.getElementById('p_bhour').value=String(src.birth_hour??-1);
  document.getElementById('p_tuvi').value=src.tu_vi_notes||'';
  document.getElementById('p_real').value=src.real_traits_notes||'';
  document.getElementById('p_eso_out').textContent=d.esoteric_analysis_text||'Chưa có dữ liệu ngày sinh.';
  document.getElementById('p_blueprint').value=d.synthesized_persona_blueprint||'';

  const vp=d.voice_profile||{{}};
  const gPct=vp.speaker_gain_pct??280;
  document.getElementById('spk_gain').value=gPct;
  document.getElementById('lbl_gain').textContent=gPct+'%';
  document.getElementById('spk_agc').checked=(vp.speaker_agc!==false);
  document.getElementById('v_engine').value=vp.engine||'live_native';
  document.getElementById('v_live_name').value=vp.live_voice_name||'Aoede';
  document.getElementById('v_custom_id').value=vp.gemini_custom_voice_id||'';
  document.getElementById('v_style').value=vp.gemini_tts_style||'';
  document.getElementById('v_ext_url').value=vp.external_tts_url||'';
  document.getElementById('v_ext_voice').value=vp.external_tts_voice||'custom';
  document.getElementById('v_ext_key').value=vp.external_tts_api_key||'';
  toggleVoiceSections();

  const sv=vp.saved_custom_voices||[];
  document.getElementById('saved_voices_box').innerHTML=sv.length?
    '<b>Giọng đã lưu:</b> '+sv.map(v=>`<a href="#" style="color:#87e8ff;margin-right:10px" onclick="document.getElementById('v_custom_id').value='${{v.id}}';return false">[${{v.name}}: ${{v.id}}]</a>`).join(''):'';

  renderMemories(d.memories||[]);
}}

function renderMemories(mems){{
  const box=document.getElementById('mem_list');
  if(!mems.length){{box.innerHTML='<p style="color:#9a86ad;font-size:13px">Chưa có ký ức nào. Khi bạn tâm sự với robot, AI sẽ tự động trích xuất và lưu lại tại đây.</p>';return;}}
  box.innerHTML=mems.map(m=>`<div class="mem-item">
    <div style="font-size:13px"><span class="badge info">${{m.category||'tam_su'}}</span> ${{m.mood?`<span class="badge ok">${{m.mood}}</span>`:''}} ${{m.content}}</div>
    <button class="btn danger" style="padding:5px 10px;font-size:12px" onclick="delMemory('${{m.id}}')">Xoá</button>
  </div>`).join('');
}}

function collectPersonaPayload(){{
  return {{
    robot_name: document.getElementById('p_rname').value.trim()||'Ủn Ỉn',
    owner_name: document.getElementById('p_oname').value.trim()||'Anh',
    bot_pronoun: document.getElementById('p_bpro').value.trim()||'em',
    user_pronoun: document.getElementById('p_upro').value.trim()||'anh',
    relationship_mode: document.getElementById('p_mode').value,
    speaking_style: document.getElementById('p_style').value.trim(),
    synthesized_persona_blueprint: document.getElementById('p_blueprint').value.trim(),
    persona_source: {{
      full_name_ref: document.getElementById('p_fname').value.trim(),
      birth_date: document.getElementById('p_bdate').value,
      birth_hour: parseInt(document.getElementById('p_bhour').value,10),
      tu_vi_notes: document.getElementById('p_tuvi').value.trim(),
      real_traits_notes: document.getElementById('p_real').value.trim()
    }}
  }};
}}

async function savePersona(notifyApply){{
  const r=await fetch('/api/persona',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(collectPersonaPayload())}});
  if(!r.ok){{toast('Lỗi lưu hồ sơ nhân cách',true);return;}}
  const d=await r.json();
  document.getElementById('p_eso_out').textContent=d.state.esoteric_analysis_text||'';
  toast(notifyApply?'✅ Đã lưu & áp dụng nhân cách mới cho Robot!':'💾 Đã tính toán Thần số học & Bát tự!');
}}

async function synthesizePersona(){{
  const btn=document.getElementById('btn-syn');
  btn.disabled=true; btn.textContent='⏳ AI đang luận giải Bát Tự & Thần Số Học...';
  try{{
    await fetch('/api/persona',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(collectPersonaPayload())}});
    const r=await fetch('/api/persona/synthesize',{{method:'POST'}});
    const d=await r.json();
    if(!r.ok)throw new Error(d.detail||'Lỗi phân tích');
    document.getElementById('p_blueprint').value=d.blueprint;
    document.getElementById('p_eso_out').textContent=d.esoteric_analysis_text||'';
    toast('✨ Đã tạo xong Kiến trúc Nhân cách 5 tầng!');
  }}catch(e){{toast('⚠️ '+e.message,true);}}
  finally{{btn.disabled=false;btn.textContent='✨ Dùng AI Tổng Hợp Nhân Cách 5 Tầng';}}
}}

async function saveVoiceProfile(){{
  const payload={{
    voice_profile:{{
      engine: document.getElementById('v_engine').value,
      live_voice_name: document.getElementById('v_live_name').value,
      gemini_custom_voice_id: document.getElementById('v_custom_id').value.trim(),
      gemini_tts_style: document.getElementById('v_style').value.trim(),
      external_tts_url: document.getElementById('v_ext_url').value.trim(),
      external_tts_voice: document.getElementById('v_ext_voice').value.trim()||'custom',
      external_tts_api_key: document.getElementById('v_ext_key').value.trim()
    }}
  }};
  const r=await fetch('/api/persona',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(payload)}});
  if(r.ok)toast('🎙️ Đã lưu cấu hình Giọng nói!'); else toast('Lỗi lưu giọng nói',true);
}}

async function previewCustomVoice(){{
  await saveVoiceProfile();
  const btn=document.getElementById('btn-vprev');
  btn.disabled=true; btn.textContent='⏳ Đang tổng hợp giọng...';
  try{{
    const r=await fetch('/api/voices/preview',{{method:'POST'}});
    if(!r.ok){{const e=await r.json();throw new Error(e.detail||'Lỗi tổng hợp');}}
    const blob=await r.blob();
    const pl=document.getElementById('v_preview_player');
    pl.src=URL.createObjectURL(blob); pl.style.display='block'; pl.play();
  }}catch(e){{toast('⚠️ '+e.message,true);}}
  finally{{btn.disabled=false;btn.textContent='🔊 Nghe Thử Giọng Tiếng Việt';}}
}}

async function createDesignedVoice(){{
  const btn=document.getElementById('btn-vd');
  btn.disabled=true; btn.textContent='⏳ Đang thiết kế giọng...';
  try{{
    const r=await fetch('/api/voices/design',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{
      display_name: document.getElementById('vd_name').value.trim()||'Custom Voice',
      gender: document.getElementById('vd_gender').value,
      voice_prompt: document.getElementById('vd_prompt').value.trim()
    }})}});
    const d=await r.json();
    if(!r.ok)throw new Error(d.detail||'Lỗi tạo giọng');
    document.getElementById('v_engine').value='gemini_custom_tts';
    document.getElementById('v_custom_id').value=d.voice_id;
    toggleVoiceSections();
    if(d.sample_wav_b64){{
      const pl=document.getElementById('v_preview_player');
      pl.src='data:audio/wav;base64,'+d.sample_wav_b64; pl.style.display='block'; pl.play();
    }}
    await loadPersona();
    toast('✨ Đã tạo giọng mới: '+d.voice_id);
  }}catch(e){{toast('⚠️ '+e.message,true);}}
  finally{{btn.disabled=false;btn.textContent='✨ Tạo Giọng Mới & Nghe Thử';}}
}}

function fileToB64(file){{
  return new Promise((res,rej)=>{{
    const fr=new FileReader();
    fr.onload=()=>res(fr.result.split(',')[1]);
    fr.onerror=rej;
    fr.readAsDataURL(file);
  }});
}}

async function createReplicatedVoice(){{
  const fSrc=document.getElementById('vr_src').files[0];
  const fCon=document.getElementById('vr_con').files[0];
  const ok=document.getElementById('vr_ok').checked;
  if(!ok){{toast('Vui lòng tick xác nhận đồng thuận pháp lý của chủ giọng nói',true);return;}}
  if(!fSrc||!fCon){{toast('Cần chọn đủ file giọng mẫu và file ghi âm đồng thuận',true);return;}}
  const btn=document.getElementById('btn-vr');
  btn.disabled=true; btn.textContent='⏳ Đang xác thực & nhân bản giọng...';
  try{{
    const [srcB64,conB64]=await Promise.all([fileToB64(fSrc),fileToB64(fCon)]);
    const r=await fetch('/api/voices/replicate',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{
      display_name: document.getElementById('vr_name').value.trim()||'Replicated Voice',
      source_b64: srcB64,
      consent_b64: conB64,
      consent_confirmed: ok
    }})}});
    const d=await r.json();
    if(!r.ok)throw new Error(d.detail||'Lỗi nhân bản giọng');
    document.getElementById('v_engine').value='gemini_custom_tts';
    document.getElementById('v_custom_id').value=d.voice_id;
    toggleVoiceSections();
    await loadPersona();
    toast('🧬 Đã nhân bản giọng thành công: '+d.voice_id);
  }}catch(e){{toast('⚠️ '+e.message,true);}}
  finally{{btn.disabled=false;btn.textContent='🧬 Tải Lên & Tạo Giọng Nhân Bản';}}
}}

async function playMusic(preset){{
  const q=preset||document.getElementById('m_query').value.trim();
  if(!q){{toast('Nhập tên bài hát hoặc chọn kênh Radio',true);return;}}
  toast('🎵 Đang tìm & mở luồng nhạc...');
  const r=await fetch('/api/music/play',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{query:q}})}});
  const d=await r.json();
  if(r.ok)toast('🎶 Đang phát: '+d.title); else toast('⚠️ '+(d.detail||'Lỗi phát nhạc'),true);
}}

async function stopMusic(){{
  stopTabCast();
  const r=await fetch('/api/music/stop',{{method:'POST'}});
  if(r.ok)toast('⏹ Đã dừng phát nhạc'); else toast('Chưa có robot nào đang kết nối',true);
}}

async function uploadMusicFile(inp){{
  const f=inp.files[0]; if(!f)return;
  toast('⏳ Đang tải & giải mã file nhạc: '+f.name);
  try{{
    const buf=await f.arrayBuffer();
    const r=await fetch('/api/music/upload?title='+encodeURIComponent(f.name),{{
      method:'POST',headers:{{'Content-Type':'application/octet-stream'}},body:buf
    }});
    const d=await r.json();
    if(r.ok)toast(`🎶 Đang phát file: ${{d.title}} (${{d.seconds}}s)`);
    else toast('⚠️ '+(d.detail||'Lỗi phát file'),true);
  }}catch(e){{toast('⚠️ '+e.message,true);}}
  finally{{inp.value='';}}
}}

let _castStream=null, _castCtx=null, _castProc=null, _castWs=null;
function stopTabCast(){{
  if(_castProc){{try{{_castProc.disconnect();}}catch(_e){{}}_castProc=null;}}
  if(_castCtx){{try{{_castCtx.close();}}catch(_e){{}}_castCtx=null;}}
  if(_castStream){{_castStream.getTracks().forEach(t=>t.stop());_castStream=null;}}
  if(_castWs){{try{{_castWs.close();}}catch(_e){{}}_castWs=null;}}
  document.getElementById('btn-cast').style.display='inline-block';
  document.getElementById('btn-cast-stop').style.display='none';
  document.getElementById('cast-status').textContent='';
}}

async function startTabCast(){{
  stopTabCast();
  if(!navigator.mediaDevices||!navigator.mediaDevices.getDisplayMedia){{
    toast('Trình duyệt này không hỗ trợ chia sẻ âm thanh Tab (Hãy mở bằng Chrome/Edge trên máy tính)',true);
    return;
  }}
  try{{
    const stream=await navigator.mediaDevices.getDisplayMedia({{
      video:true,
      audio:{{echoCancellation:false,noiseSuppression:false,autoGainControl:false}}
    }});
    const aTracks=stream.getAudioTracks();
    if(!aTracks.length){{
      stream.getTracks().forEach(t=>t.stop());
      toast('⚠️ Bạn chưa bật công tắc "Chia sẻ âm thanh thẻ / Share tab audio" khi chọn Tab!',true);
      return;
    }}
    _castStream=stream;
    const label=aTracks[0].label||'Tab YouTube';
    const proto=(location.protocol==='https:')?'wss:':'ws:';
    const ws=new WebSocket(`${{proto}}//${{location.host}}/ws/cast_audio?title=${{encodeURIComponent(label)}}`);
    ws.binaryType='arraybuffer';
    _castWs=ws;

    ws.onmessage=(ev)=>{{
      try{{const d=JSON.parse(ev.data);if(d.error){{toast('⚠️ '+d.error,true);stopTabCast();}}}}catch(_e){{}}
    }};
    ws.onclose=()=>stopTabCast();
    stream.getVideoTracks().forEach(vt=>{{vt.onended=()=>stopTabCast();}});
    aTracks[0].onended=()=>stopTabCast();

    ws.onopen=()=>{{
      const AC=window.AudioContext||window.webkitAudioContext;
      const ctx=new AC({{sampleRate:24000}});
      _castCtx=ctx;
      const src=ctx.createMediaStreamSource(new MediaStream([aTracks[0]]));
      const proc=ctx.createScriptProcessor(2048,2,1);
      _castProc=proc;
      let pcmQueue=[];
      proc.onaudioprocess=(e)=>{{
        if(!_castWs||_castWs.readyState!==1)return;
        const ch0=e.inputBuffer.getChannelData(0);
        const ch1=(e.inputBuffer.numberOfChannels>1)?e.inputBuffer.getChannelData(1):ch0;
        for(let i=0;i<ch0.length;i++){{
          let s=(ch0[i]+ch1[i])*0.5;
          if(s>1)s=1; else if(s<-1)s=-1;
          pcmQueue.push(s<0?(s*32768)|0:(s*32767)|0);
        }}
        while(pcmQueue.length>=1440){{
          const frame=new Int16Array(pcmQueue.splice(0,1440));
          _castWs.send(frame.buffer);
        }}
      }};
      src.connect(proc);
      proc.connect(ctx.destination);
      document.getElementById('btn-cast').style.display='none';
      document.getElementById('btn-cast-stop').style.display='inline-block';
      document.getElementById('cast-status').textContent='🔴 Đang phát trực tiếp âm thanh Tab ra Loa Robot!';
      toast('🎶 Đang truyền trực tiếp âm thanh Tab sang Loa Robot!');
    }};
  }}catch(e){{
    stopTabCast();
    if(e.name!=='NotAllowedError')toast('⚠️ '+e.message,true);
  }}
}}

async function addMemory(){{
  const txt=document.getElementById('mem_txt').value.trim();
  const cat=document.getElementById('mem_cat').value.trim()||'tam_su';
  if(!txt)return;
  const r=await fetch('/api/memories',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{category:cat,content:txt}})}});
  if(r.ok){{document.getElementById('mem_txt').value='';await loadPersona();toast('💝 Đã lưu ký ức mới');}}
}}

async function delMemory(id){{
  await fetch('/api/memories/'+id,{{method:'DELETE'}});
  await loadPersona();
}}

async function importBackup(inp){{
  const f=inp.files[0]; if(!f)return;
  const txt=await f.text();
  const r=await fetch('/api/persona/import',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:txt}});
  if(r.ok){{await loadPersona();toast('✅ Đã khôi phục toàn bộ hồ sơ Backup!');}}
  else toast('File backup không hợp lệ',true);
}}

async function changePassword(){{
  const u=document.getElementById('acc_user').value.trim();
  const p=document.getElementById('acc_pass').value;
  const r=await fetch('/api/account/password',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{username:u,password:p}})}});
  const d=await r.json();
  if(r.ok){{document.getElementById('acc_pass').value='';toast('🔐 Đã cập nhật thông tin đăng nhập!');}}
  else toast('⚠️ '+(d.detail||'Lỗi đổi mật khẩu'),true);
}}

async function saveSpeakerBoost(){{
  const g=parseInt(document.getElementById('spk_gain').value,10)||280;
  const agc=document.getElementById('spk_agc').checked;
  const r=await fetch('/api/speaker_boost',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{speaker_gain_pct:g,speaker_agc:agc}})}});
  if(r.ok)toast(`🔊 Đã đặt khuếch đại loa Server: ${{g}}% ${{agc?'+ AGC':''}}`);
}}

async function sendPrompt(){{
  const el=document.getElementById('prompt');
  if(!el.value.trim())return;
  const r=await fetch('/api/say',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{text:el.value}})}});
  if(r.ok){{el.value='';toast('💬 Đã gửi tới Robot!');}}
  else{{const d=await r.json();toast('⚠️ '+(d.detail||'Robot đang nghỉ chờ'),true);}}
}}

function loadClip(){{
  const a=document.getElementById('clip');
  a.src='/api/mic.wav?t='+Date.now();
  a.play().catch(()=>toast('Chưa có ghi âm nào từ Mic robot',true));
}}

async function refreshStatus(){{
  try{{
    const r=await fetch('/api/status');
    if(r.status===401){{window.location='/login';return;}}
    const d=await r.json();
    const p=d.persona_summary||{{}};
    document.getElementById('top-badges').innerHTML=
      `<span class="badge ${{d.api_key_configured?'ok':'warn'}}">${{d.api_key_configured?'✅ Gemini Key OK':'⚠️ Thiếu API Key'}}</span>`+
      `<span class="badge info">Nhân vật: ${{p.robot_name||'Ủn Ỉn'}} (${{p.bot_pronoun||'em'}} - ${{p.user_pronoun||'anh'}})</span>`+
      `<span class="badge ok">Giọng: ${{p.voice_label||d.voice}}</span>`+
      `<span class="badge ok">Ký ức: ${{p.memories_count||0}}</span>`;

    const ci=document.getElementById('clipinfo');
    if(d.mic_clips&&d.mic_clips.length){{
      ci.innerHTML=d.mic_clips.map(c=>`Thiết bị <b>${{c.device_id}}</b>: thu ${{c.seconds}}s lúc ${{new Date(c.ts*1000).toLocaleTimeString()}} | biên độ đỉnh ${{c.peak}}/32767 | tốc độ thực ${{c.measured_rate_hz||'?'}}/${{c.expected_rate_hz}} Hz`).join('<br>');
    }}
    const box=document.getElementById('robots');
    if(!d.active_robots.length){{
      box.innerHTML='<p style="color:#a996bd;margin:4px 0;font-size:13.5px">Hiện robot đang ở chế độ chờ. Chạm vào vùng cảm ứng Đầu trên robot để bắt đầu tâm sự hoặc nghe nhạc.</p>';
    }}else{{
      box.innerHTML=d.active_robots.map(b=>`<div style="padding:12px;background:#261c36;border-radius:12px;margin-bottom:8px;font-size:13.5px;line-height:1.6">
        <b>🤖 MAC:</b> ${{b.device_id}} | <b>Biểu cảm:</b> ${{b.emotion}} | <b>Trí nhớ phiên:</b> ${{b.has_memory?'Đã kết nối':'Mới'}}
        ${{b.now_playing?`<span class="badge info">🎵 Đang phát: ${{b.now_playing}}</span>`:''}}<br>
        <b>🎙️ Mic:</b> ${{b.mic_kb}} KB | Đỉnh âm: ${{b.mic_peak}}/32767 ${{b.mic_peak<300?'⚠️ nhỏ':(b.mic_peak>32000?'⚠️ quá lớn':'✅')}} | Tốc độ mẫu: ${{b.mic_rate_hz||'?'}}/${{b.mic_expected_hz}} Hz<br>
        ${{b.last_user_text?`<b>🗣️ Bạn vừa nói:</b> <i>${{b.last_user_text}}</i><br>`:''}}
        ${{b.last_transcript?`<b>💖 ${{p.robot_name||'Robot'}} đáp:</b> <i>${{b.last_transcript}}</i>`:''}}
      </div>`).join('');
    }}
  }}catch(_e){{}}
}}

initStaticLists();
loadPersona();
refreshStatus();
setInterval(refreshStatus, 3000);
</script></body></html>"""
