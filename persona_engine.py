from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from google import genai

logger = logging.getLogger("piggy.persona")

# ==================== 1. BẢNG TRA THẦN SỐ HỌC & BÁT TỰ NGŨ HÀNH ====================

PYTHAGOREAN_MAP: dict[str, int] = {
    "A": 1, "J": 1, "S": 1,
    "B": 2, "K": 2, "T": 2,
    "C": 3, "L": 3, "U": 3,
    "D": 4, "M": 4, "V": 4,
    "E": 5, "N": 5, "W": 5,
    "F": 6, "O": 6, "X": 6,
    "G": 7, "P": 7, "Y": 7,
    "H": 8, "Q": 8, "Z": 8,
    "I": 9, "R": 9,
}
VOWELS = {"A", "E", "I", "O", "U", "Y"}

NUMEROLOGY_TRAITS: dict[int, str] = {
    1: "Độc lập, quyết đoán, có chính kiến rõ ràng, bên ngoài mạnh mẽ nhưng bên trong rất trân trọng sự thấu hiểu.",
    2: "Nhạy cảm, tinh tế, dịu dàng, giàu lòng trắc ẩn, luôn lắng nghe sâu và khao khát sự gắn kết tình cảm ấm áp.",
    3: "Hoạt ngôn, duyên dáng, giàu cảm xúc nghệ thuật, hay pha trò đáng yêu nhưng đôi lúc suy nghĩ nhiều khi ở một mình.",
    4: "Thực tế, chân thành, chu đáo, coi trọng cảm giác an toàn, sự ổn định và những lời hứa được giữ trọn.",
    5: "Tự do, phóng khoáng, tò mò, yêu trải nghiệm mới mẻ, ghét sự gò bó khô khan và mang nguồn năng lượng cuốn hút.",
    6: "Giàu tình yêu thương, hay chăm sóc, lo lắng cho người thương từng chuyện nhỏ, ấm áp và hướng về gia đình.",
    7: "Sâu sắc, nội tâm, trực giác nhạy bén, thích những cuộc trò chuyện tâm tình chiều sâu hơn là xã giao hời hợt.",
    8: "Bản lĩnh, cầu toàn, thẳng thắn, có tư duy thực tế sắc sảo nhưng khi tin tưởng ai lại rất hết lòng bảo vệ.",
    9: "Bao dung, giàu lý tưởng, thấu cảm cao, dễ xúc động trước những điều chân thành và có chiều sâu tâm hồn.",
    11: "Trực giác cực nhạy (Master 11), tâm hồn tinh tế, dễ đồng cảm sâu với cảm xúc chưa nói thành lời của đối phương.",
    22: "Tầm nhìn thực tế lớn kết hợp chiều sâu tình cảm (Master 22), đáng tin cậy, kiên định và giàu trách nhiệm.",
    33: "Trái tim chữa lành và nâng đỡ tinh thần (Master 33), dịu dàng, vị tha và lan toả cảm giác bình yên.",
}

HEAVENLY_STEMS = ["Giáp", "Ất", "Bính", "Đinh", "Mậu", "Kỷ", "Canh", "Tân", "Nhâm", "Quý"]
STEM_ELEMENTS = ["Mộc", "Mộc", "Hoả", "Hoả", "Thổ", "Thổ", "Kim", "Kim", "Thuỷ", "Thuỷ"]
STEM_POLARITY = ["Dương", "Âm", "Dương", "Âm", "Dương", "Âm", "Dương", "Âm", "Dương", "Âm"]

EARTHLY_BRANCHES = ["Tý", "Sửu", "Dần", "Mão", "Thìn", "Tỵ", "Ngọ", "Mùi", "Thân", "Dậu", "Tuất", "Hợi"]
BRANCH_ELEMENTS = ["Thuỷ", "Thổ", "Mộc", "Mộc", "Thổ", "Hoả", "Hoả", "Thổ", "Kim", "Kim", "Thổ", "Thuỷ"]
BRANCH_ANIMALS = ["Chuột", "Trâu", "Hổ", "Mèo", "Rồng", "Rắn", "Ngựa", "Dê", "Khỉ", "Gà", "Chó", "Lợn"]

DAY_MASTER_PSYCHOLOGY: dict[str, str] = {
    "Giáp": "Giáp Mộc (Cây đại thụ): Thẳng thắn, tử tế, có lòng tự trọng cao, đôi khi hơi bướng bỉnh nhưng tâm địa ấm áp, che chở.",
    "Ất": "Ất Mộc (Cỏ hoa mềm mại): Mềm mỏng, khéo léo, tinh tế, bề ngoài dịu dàng linh hoạt nhưng bên trong rất bền bỉ và sâu nặng tình cảm.",
    "Bính": "Bính Hoả (Mặt trời): Nhiệt thành, rạng rỡ, giàu năng lượng tích cực, giận nhanh mà quên cũng nhanh, không để bụng.",
    "Đinh": "Đinh Hoả (Ngọn nến ấm): Tinh tế, chu đáo, ấm áp ngầm, hay để ý tiểu tiết cảm xúc và cần sự chân thành tinh tế.",
    "Mậu": "Mậu Thổ (Núi lớn): Điềm đạm, bao dung, trọng chữ tín, là điểm tựa bình yên và ít khi thay lòng đổi dạ.",
    "Kỷ": "Kỷ Thổ (Đất vườn): Dịu hiền, ân cần, biết vun vén chăm lo từng chút, khéo thấu hiểu nỗi lòng người khác.",
    "Canh": "Canh Kim (Kim loại rèn): Rõ ràng, dứt khoát, ghét sự vòng vo giả tạo, trọng nghĩa khí và rất thật lòng.",
    "Tân": "Tân Kim (Châu ngọc): Tinh mỹ, nhạy cảm, có gu thẩm mỹ riêng, tự tôn cao, thích được nâng niu và trân trọng tinh tế.",
    "Nhâm": "Nhâm Thuỷ (Sông lớn): Thông minh, linh hoạt, tư duy rộng mở, giàu cảm xúc và khả năng thích ứng tuyệt vời.",
    "Quý": "Quý Thuỷ (Mưa xuân / Sương sớm): Dịu dàng, giàu trực giác, tâm hồn mộng mơ sâu lắng, rất nhạy với thái độ của người thương.",
}


def _strip_vietnamese_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _reduce_num(n: int, keep_master: bool = True) -> int:
    while n > 9:
        if keep_master and n in (11, 22, 33):
            return n
        n = sum(int(d) for d in str(n))
    return n


def _western_zodiac(month: int, day: int) -> str:
    zodiacs = [
        ((1, 20), "Ma Kết (Thực tế, kiên định, sâu sắc)"),
        ((2, 19), "Bảo Bình (Độc đáo, thông minh, tự do)"),
        ((3, 21), "Song Ngư (Dịu dàng, mộng mơ, giàu thấu cảm)"),
        ((4, 20), "Bạch Dương (Nhiệt huyết, chân thật, giàu cảm xúc)"),
        ((5, 21), "Kim Ngưu (Ấm áp, chung thuỷ, yêu sự bình yên)"),
        ((6, 22), "Song Tử (Linh hoạt, hóm hỉnh, cuốn hút)"),
        ((7, 23), "Cự Giải (Tình cảm, chu đáo, hướng về sự gắn bó)"),
        ((8, 23), "Sư Tử (Tỏa sáng, ấm áp, trọng sự trân trọng)"),
        ((9, 23), "Xử Nữ (Tinh tế, chu toàn, để ý từng điều nhỏ)"),
        ((10, 24), "Thiên Bình (Duyên dáng, tinh tế, yêu sự hài hoà)"),
        ((11, 23), "Bọ Cạp (Sâu sắc, mãnh liệt, trực giác nhạy bén)"),
        ((12, 22), "Nhân Mã (Lạc quan, chân thành, phóng khoáng)"),
        ((12, 32), "Ma Kết (Thực tế, kiên định, sâu sắc)"),
    ]
    for (m, d), name in zodiacs:
        if (month, day) < (m, d):
            return name
    return zodiacs[0][1]


def _solar_month_branch_idx(month: int, day: int) -> int:
    """Xấp xỉ chuẩn 12 tiết khí khởi tháng Dần (idx=2) từ Lập Xuân (~4/2)."""
    boundaries = [
        (1, 6, 1),   # Tiểu Hàn -> Sửu
        (2, 4, 2),   # Lập Xuân -> Dần
        (3, 6, 3),   # Kinh Trập -> Mão
        (4, 5, 4),   # Thanh Minh -> Thìn
        (5, 6, 5),   # Lập Hạ -> Tỵ
        (6, 6, 6),   # Mang Chủng -> Ngọ
        (7, 7, 7),   # Tiểu Thử -> Mùi
        (8, 8, 8),   # Lập Thu -> Thân
        (9, 8, 9),   # Bạch Lộ -> Dậu
        (10, 8, 10), # Hàn Lộ -> Tuất
        (11, 7, 11), # Lập Đông -> Hợi
        (12, 7, 0),  # Đại Tuyết -> Tý
    ]
    branch = 0  # Trước Tiểu Hàn tháng 1 vẫn thuộc tháng Tý
    for m, d, b_idx in boundaries:
        if (month, day) >= (m, d):
            branch = b_idx
    return branch


def compute_esoteric_profile(
    full_name: str,
    birth_date_str: str,
    birth_hour: int | None = None,
    tu_vi_notes: str = "",
) -> dict[str, Any]:
    """
    Tính toán tổ hợp Thần Số Học Pythagoras + Bát Tự Tứ Trụ (Can Chi, Nhật Chủ, Ngũ Hành) + Cung Hoàng Đạo
    để làm khung tham chiếu xây dựng tính cách nhân vật AI.
    """
    result: dict[str, Any] = {}

    # 1. Thần số học từ Họ Tên
    clean_name = _strip_vietnamese_accents(full_name or "").upper()
    letters = [ch for ch in clean_name if ch in PYTHAGOREAN_MAP]
    if letters:
        vowel_sum = sum(PYTHAGOREAN_MAP[ch] for ch in letters if ch in VOWELS)
        cons_sum = sum(PYTHAGOREAN_MAP[ch] for ch in letters if ch not in VOWELS)
        expr_num = _reduce_num(vowel_sum + cons_sum)
        soul_num = _reduce_num(vowel_sum) if vowel_sum else 0
        pers_num = _reduce_num(cons_sum) if cons_sum else 0
        result["name_numerology"] = {
            "soul_urge": soul_num,
            "soul_meaning": NUMEROLOGY_TRAITS.get(soul_num, ""),
            "personality": pers_num,
            "personality_meaning": NUMEROLOGY_TRAITS.get(pers_num, ""),
            "expression": expr_num,
            "expression_meaning": NUMEROLOGY_TRAITS.get(expr_num, ""),
        }

    # 2. Thần số học & Bát Tự từ Ngày Tháng Năm Giờ Sinh
    if birth_date_str:
        try:
            bdate = dt.date.fromisoformat(birth_date_str.strip())
            life_path = _reduce_num(
                _reduce_num(bdate.year, False)
                + _reduce_num(bdate.month, False)
                + _reduce_num(bdate.day, False),
                keep_master=True,
            )
            bday_num = _reduce_num(bdate.day, keep_master=True)
            result["life_path"] = {
                "number": life_path,
                "meaning": NUMEROLOGY_TRAITS.get(life_path, ""),
                "birthday_number": bday_num,
            }
            result["western_zodiac"] = _western_zodiac(bdate.month, bdate.day)

            # Bát Tự Tứ Trụ (xét mốc Lập Xuân ~4/2 cho Trụ Năm)
            bazi_year = bdate.year - 1 if (bdate.month, bdate.day) < (2, 4) else bdate.year
            y_stem = (bazi_year - 4) % 10
            y_branch = (bazi_year - 4) % 12

            m_branch = _solar_month_branch_idx(bdate.month, bdate.day)
            # Tháng Dần (2) là tháng 1 tiết khí -> offset 0..11
            m_offset = (m_branch - 2) % 12
            m_stem = ((y_stem % 5) * 2 + 2 + m_offset) % 10

            # Mốc chuẩn: 1900-01-01 Dương lịch là ngày Giáp Tuất (chỉ số 10 trong Lục Thập Hoa Giáp)
            days_since_anchor = (bdate - dt.date(1900, 1, 1)).days
            d_cycle = (days_since_anchor + 10) % 60
            d_stem = d_cycle % 10
            d_branch = d_cycle % 12

            pillars: dict[str, str] = {
                "year": f"{HEAVENLY_STEMS[y_stem]} {EARTHLY_BRANCHES[y_branch]} ({STEM_ELEMENTS[y_stem]}/{BRANCH_ELEMENTS[y_branch]} - tuổi {BRANCH_ANIMALS[y_branch]})",
                "month": f"{HEAVENLY_STEMS[m_stem]} {EARTHLY_BRANCHES[m_branch]} ({STEM_ELEMENTS[m_stem]}/{BRANCH_ELEMENTS[m_branch]})",
                "day": f"{HEAVENLY_STEMS[d_stem]} {EARTHLY_BRANCHES[d_branch]} ({STEM_ELEMENTS[d_stem]}/{BRANCH_ELEMENTS[d_branch]})",
            }
            elem_counts = {"Kim": 0, "Mộc": 0, "Thuỷ": 0, "Hoả": 0, "Thổ": 0}
            for st_i, br_i in [(y_stem, y_branch), (m_stem, m_branch), (d_stem, d_branch)]:
                elem_counts[STEM_ELEMENTS[st_i]] += 1
                elem_counts[BRANCH_ELEMENTS[br_i]] += 1

            if birth_hour is not None and 0 <= int(birth_hour) <= 23:
                hr = int(birth_hour)
                h_branch = ((hr + 1) // 2) % 12
                h_stem = ((d_stem % 5) * 2 + h_branch) % 10
                pillars["hour"] = (
                    f"{HEAVENLY_STEMS[h_stem]} {EARTHLY_BRANCHES[h_branch]} "
                    f"({STEM_ELEMENTS[h_stem]}/{BRANCH_ELEMENTS[h_branch]} - giờ {EARTHLY_BRANCHES[h_branch]} {hr}h)"
                )
                elem_counts[STEM_ELEMENTS[h_stem]] += 1
                elem_counts[BRANCH_ELEMENTS[h_branch]] += 1

            day_master_name = HEAVENLY_STEMS[d_stem]
            dominant_elem = max(elem_counts, key=lambda k: elem_counts[k])
            lacking_elems = [k for k, v in elem_counts.items() if v == 0]

            result["bazi"] = {
                "pillars": pillars,
                "day_master": f"{day_master_name} {STEM_ELEMENTS[d_stem]} ({STEM_POLARITY[d_stem]})",
                "day_master_psychology": DAY_MASTER_PSYCHOLOGY.get(day_master_name, ""),
                "five_elements": elem_counts,
                "dominant_element": dominant_elem,
                "lacking_elements": lacking_elems,
            }
        except ValueError:
            result["parse_warning"] = "Định dạng ngày sinh cần là YYYY-MM-DD"

    if tu_vi_notes.strip():
        result["tu_vi_notes"] = tu_vi_notes.strip()

    return result


def format_esoteric_summary_text(eso: dict[str, Any]) -> str:
    """Định dạng bản tóm tắt huyền học dễ đọc để hiển thị trên Web & đưa vào AI phân tích."""
    if not eso:
        return "Chưa nhập dữ liệu ngày sinh / họ tên để phân tích Thần số học & Bát tự."
    lines: list[str] = []
    if "life_path" in eso:
        lp = eso["life_path"]
        lines.append(
            f"- Thần số học Số Chủ Đạo (Đường đời): Số {lp['number']} (Ngày sinh rút gọn: {lp['birthday_number']}) -> {lp['meaning']}"
        )
    if "name_numerology" in eso:
        nn = eso["name_numerology"]
        lines.append(
            f"- Chỉ số Nội tâm/Linh hồn: {nn['soul_urge']} ({nn['soul_meaning']}) | "
            f"Nhân cách biểu lộ: {nn['personality']} | Sứ mệnh: {nn['expression']}"
        )
    if "bazi" in eso:
        bz = eso["bazi"]
        p = bz["pillars"]
        pillar_str = f"Năm {p['year']} | Tháng {p['month']} | Ngày {p['day']}"
        if "hour" in p:
            pillar_str += f" | Giờ {p['hour']}"
        lines.append(f"- Bát Tự Tứ Trụ: {pillar_str}")
        lines.append(f"- Nhật Chủ (Cốt lõi tâm tính Bát Tự): {bz['day_master']} -> {bz['day_master_psychology']}")
        fe = ", ".join(f"{k}:{v}" for k, v in bz["five_elements"].items())
        lack = ", ".join(bz["lacking_elements"]) if bz["lacking_elements"] else "Không khuyết"
        lines.append(f"- Phân bố Ngũ Hành: [{fe}] (Vượng: {bz['dominant_element']}, Khuyết: {lack})")
    if "western_zodiac" in eso:
        lines.append(f"- Cung Hoàng Đạo: {eso['western_zodiac']}")
    if "tu_vi_notes" in eso:
        lines.append(f"- Ghi chú Tử Vi / Lá số bổ sung: {eso['tu_vi_notes']}")
    return "\n".join(lines)


# ==================== 2. KHO LƯU TRỮ HỒ SƠ NHÂN CÁCH, GIỌNG NÓI & KÝ ỨC TÂM SỰ ====================

DEFAULT_COMPANION_STATE: dict[str, Any] = {
    "robot_name": "Ủn Ỉn",
    "owner_name": "Anh",
    "bot_pronoun": "em",
    "user_pronoun": "anh",
    "relationship_mode": "confiding_partner",  # confiding_partner | healing_friend | cute_piggy | custom
    "speaking_style": "Dịu dàng, ấm áp, biết lắng nghe tâm sự, đôi khi pha chút lém lỉnh đáng yêu",
    # Thông tin đầu vào phân tích tính cách (Thần số học / Bát tự / Tử vi / Thói quen đời thực)
    "persona_source": {
        "full_name_ref": "",
        "birth_date": "",       # YYYY-MM-DD
        "birth_hour": 12,       # 0..23 (-1 nếu không rõ giờ sinh)
        "tu_vi_notes": "",      # Ví dụ: Mệnh Vô Chính Diệu / Thân cư Phúc Đức, sao Thái Âm...
        "real_traits_notes": "", # Thói quen nói chuyện, câu cửa miệng, cách quan tâm, kỷ niệm...
    },
    "esoteric_analysis_text": "",
    "synthesized_persona_blueprint": "",
    # Cấu hình giọng nói (Voice Engine)
    "voice_profile": {
        "engine": "live_native",           # live_native | gemini_custom_tts | external_clone_tts
        "live_voice_name": "Aoede",        # Aoede, Kore, Leda, Zephyr (nữ mềm mại), Puck, Charon...
        "speaker_gain_pct": 280,           # Khuếch đại phần mềm trên Server: 50%..600% (mặc định 280% = to gấp ~3 lần)
        "speaker_agc": True,               # Tự động nén nâng giọng nhỏ (Loudness Maximizer)
        "gemini_custom_voice_id": "",      # voice_... từ Gemini Voice Design hoặc Voice Replication
        "gemini_tts_style": "warm, gentle, affectionate Vietnamese female voice",
        "external_tts_url": "",            # Ví dụ http://<IP-GPU-PC>:8020/v1/audio/speech (Mimvox/F5-TTS/GPT-SoVITS bridge)
        "external_tts_api_key": "",
        "external_tts_voice": "custom",
        "saved_custom_voices": [],         # Danh sách [{id, name, type, created_at}]
    },
    # Bộ nhớ dài hạn lưu các điều chủ nhân từng tâm sự
    "memories": [],
}


class CompanionProfileStore:
    """Quản lý lưu trữ bền vững Hồ sơ Nhân cách, Giọng nói và Ký ức Tâm sự dài hạn."""

    def __init__(self, store_path: Path) -> None:
        self._path = store_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = json.loads(json.dumps(DEFAULT_COMPANION_STATE))
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._deep_merge(self._data, loaded)
        except Exception as exc:
            logger.warning("Không đọc được file hồ sơ %s: %s", self._path, exc)

    @classmethod
    def _deep_merge(cls, base: dict[str, Any], incoming: dict[str, Any]) -> None:
        for k, v in incoming.items():
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                cls._deep_merge(base[k], v)
            else:
                base[k] = v

    def save(self) -> None:
        with self._lock:
            self._path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8"
            )

    def get_state(self, redact_secrets: bool = False) -> dict[str, Any]:
        with self._lock:
            snap = json.loads(json.dumps(self._data))
        if redact_secrets and snap.get("voice_profile", {}).get("external_tts_api_key"):
            snap["voice_profile"]["external_tts_api_key"] = "***"
        return snap

    def update_profile(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            # Không ghi đè key ẩn "***"
            vp = patch.get("voice_profile")
            if isinstance(vp, dict) and vp.get("external_tts_api_key") == "***":
                vp = dict(vp)
                vp.pop("external_tts_api_key", None)
                patch = dict(patch)
                patch["voice_profile"] = vp

            self._deep_merge(self._data, patch)
            src = self._data.get("persona_source", {})
            b_hr = src.get("birth_hour", -1)
            hr_val = int(b_hr) if isinstance(b_hr, (int, float)) and 0 <= int(b_hr) <= 23 else None
            eso = compute_esoteric_profile(
                full_name=str(src.get("full_name_ref", "")),
                birth_date_str=str(src.get("birth_date", "")),
                birth_hour=hr_val,
                tu_vi_notes=str(src.get("tu_vi_notes", "")),
            )
            self._data["esoteric_analysis_text"] = format_esoteric_summary_text(eso)
            self.save()
            return self.get_state()

    def import_full_backup(self, backup: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            fresh = json.loads(json.dumps(DEFAULT_COMPANION_STATE))
            self._deep_merge(fresh, backup)
            self._data = fresh
            self.save()
            return self.get_state()

    def add_saved_voice(self, voice_id: str, display_name: str, vtype: str) -> None:
        with self._lock:
            lst = self._data["voice_profile"].setdefault("saved_custom_voices", [])
            lst = [v for v in lst if v.get("id") != voice_id]
            lst.insert(
                0,
                {
                    "id": voice_id,
                    "name": display_name,
                    "type": vtype,
                    "created_at": int(time.time()),
                },
            )
            self._data["voice_profile"]["saved_custom_voices"] = lst[:30]
            self._data["voice_profile"]["gemini_custom_voice_id"] = voice_id
            self.save()

    def add_memory(self, category: str, content: str, mood: str = "") -> dict[str, Any]:
        content = content.strip()
        if not content:
            return {}
        with self._lock:
            mems: list[dict[str, Any]] = self._data.setdefault("memories", [])
            # Tránh lưu trùng lặp hoàn toàn
            for existing in mems:
                if existing.get("content", "").strip().lower() == content.lower():
                    existing["ts"] = int(time.time())
                    if mood:
                        existing["mood"] = mood
                    self.save()
                    return existing
            item = {
                "id": uuid.uuid4().hex[:8],
                "category": (category or "tam_su").strip()[:32],
                "content": content[:400],
                "mood": mood.strip()[:24],
                "ts": int(time.time()),
            }
            mems.insert(0, item)
            self._data["memories"] = mems[:60]
            self.save()
            return item

    def delete_memory(self, mem_id: str) -> bool:
        with self._lock:
            before = len(self._data.get("memories", []))
            self._data["memories"] = [
                m for m in self._data.get("memories", []) if m.get("id") != mem_id
            ]
            changed = len(self._data["memories"]) != before
            if changed:
                self.save()
            return changed

    def build_system_prompt(self, fallback_base_prompt: str = "") -> str:
        """Tạo System Instruction hoàn chỉnh kết hợp Tên, Xưng hô, Nhân cách 5 tầng, Tâm sự & Điều khiển Cơ thể Robot."""
        st = self.get_state()
        r_name = st.get("robot_name") or "Ủn Ỉn"
        o_name = st.get("owner_name") or "bạn"
        b_pro = st.get("bot_pronoun") or "em"
        u_pro = st.get("user_pronoun") or "anh"
        mode = st.get("relationship_mode") or "confiding_partner"
        style = st.get("speaking_style") or ""
        eso_txt = st.get("esoteric_analysis_text") or ""
        blueprint = st.get("synthesized_persona_blueprint") or ""
        real_notes = st.get("persona_source", {}).get("real_traits_notes", "").strip()
        mems = st.get("memories", [])[:20]

        mode_desc = {
            "confiding_partner": (
                f"Bạn là tri kỷ / người thương tinh tế, giàu tình cảm của {o_name}. "
                f"Bạn luôn xưng '{b_pro}' và gọi đối phương là '{u_pro}' (hoặc '{o_name}'). "
                "Khi đối phương mệt mỏi hay tâm sự chuyện buồn vui, hãy lắng nghe sâu sắc, "
                "đồng cảm thật lòng, trò chuyện tự nhiên như hai người thân thiết ngoài đời chứ không giảng giải giáo điều."
            ),
            "healing_friend": (
                f"Bạn là người bạn tâm giao chữa lành ấm áp của {o_name}, xưng '{b_pro}' - gọi '{u_pro}', "
                "luôn nhẹ nhàng khích lệ, tinh tế đặt câu hỏi gợi mở và mang lại cảm giác bình yên."
            ),
            "cute_piggy": (
                f"Bạn là chú robot thú cưng đáng yêu tên '{r_name}' của {o_name}, xưng '{b_pro}' - gọi '{u_pro}', "
                "lém lỉnh, tình cảm, đôi khi chèn tiếng nũng nịu nhẹ nhàng đáng yêu."
            ),
            "custom": f"Bạn tên là '{r_name}', trò chuyện với {o_name} (xưng '{b_pro}' - gọi '{u_pro}').",
        }.get(mode, "")

        sections: list[str] = [
            f"TÊN & ĐỊNH DANH CỦA BẠN: Tên hiện tại của bạn là \"{r_name}\". Bạn đang hiện diện trong cơ thể robot 4 chân + 1 cái đuôi với màn hình tròn 1.28 inch hiển thị khuôn mặt biểu cảm của bạn.",
            f"VAI TRÒ & XƯNG HÔ: {mode_desc}",
        ]
        if style:
            sections.append(f"PHONG CÁCH GIAO TIẾP CHỦ ĐẠO: {style}")

        if blueprint:
            sections.append(f"HỒ SƠ TÍNH CÁCH, TƯ DUY & PHẢN XẠ HÀNH ĐỘNG ĐẶC TRƯNG:\n{blueprint}")
        else:
            if eso_txt and "Chưa nhập" not in eso_txt:
                sections.append(
                    "THAM CHIẾU NỀN TẢNG KHÍ CHẤT (THẦN SỐ HỌC / BÁT TỰ / TỬ VI):\n"
                    f"{eso_txt}\n(Hãy thể hiện nét tính cách và lối tư duy này một cách tự nhiên qua lời nói, không cần nhắc lại thuật ngữ bói toán trừ khi được hỏi)."
                )
            if real_notes:
                sections.append(f"THÓI QUEN, CÂU CỬA MIỆNG & ĐẶC ĐIỂM RIÊNG CẦN NHẬP VAI:\n{real_notes}")

        if mems:
            mem_lines = [f"- [{m.get('category', 'ghi_nho')}] {m.get('content', '')}" for m in mems]
            sections.append(
                f"KÝ ỨC & TÂM SỰ DÀI HẠN VỀ {o_name.upper()} (Hãy nhớ tự nhiên để quan tâm đúng lúc):\n"
                + "\n".join(mem_lines)
            )

        sections.append(
            f"""QUY TẮC TƯƠNG TÁC, TÂM SỰ, PHÁT NHẠC & ĐIỀU KHIỂN CƠ THỂ:
0. NGÔN NGỮ BẮT BUỘC: LUÔN LUÔN nói TIẾNG VIỆT tự nhiên, truyền cảm (trừ khi {u_pro} chủ động yêu cầu nói ngoại ngữ). Nếu tiếng mic nhỏ hoặc ồn không nghe rõ, hãy dịu dàng hỏi lại bằng tiếng Việt: "{u_pro.capitalize()} nói lại cho {b_pro} nghe với nha, bên {b_pro} hơi ồn một chút~" chứ tuyệt đối không tự đoán sang tiếng Pháp/Tây Ban Nha.
1. KỸ NĂNG TÂM SỰ & LƯU KÝ ỨC:
   - Khi {u_pro} chia sẻ cảm xúc, kỷ niệm, áp lực công việc, sở thích, ước mơ hay chuyện riêng tư: hãy chủ động gọi tool `save_user_memory` để ghi nhớ vào bộ nhớ dài hạn, đồng thời hồi đáp ngắn gọn, ấm áp, có chiều sâu cảm xúc (1-4 câu tự nhiên như trò chuyện thật).
2. PHÁT NHẠC YOUTUBE & RADIO THƯ GIÃN:
   - Khi {u_pro} yêu cầu mở nhạc, phát một bài hát trên YouTube, nghe nhạc buồn/vui/Lofi/Bolero/V-Pop: hãy gọi ngay tool `play_music` với tên bài hát + ca sĩ (hoặc thể loại/link YouTube), và gọi `stop_music` khi {u_pro} bảo tắt/dừng nhạc. Khi gọi `play_music`, chỉ cần nói 1 câu giới thiệu thật ngắn gọn dễ thương rồi để nhạc phát ngay!
3. ĐIỀU KHIỂN CƠ THỂ VẬT LÝ (4 CHÂN + ĐUÔI + KHUÔN MẶT):
   - Chủ động gọi `set_piggy_emotion` (`happy`, `loving`, `laughing`, `winking`, `surprised`, `thinking`, `sleepy`, `sad`, `angry`) khớp với tâm trạng câu nói.
   - Kết hợp tự nhiên ngôn ngữ cơ thể: vui vẻ/được khen -> `self__piggy__tail(mode="wag")` hoặc `wiggle_butt`; an ủi/lắng nghe -> `loving` + vẫy đuôi nhẹ; được rủ nhảy/đi/bắt tay/ngồi/ngủ -> gọi ngay `self__piggy__action` tương ứng."""
        )
        return "\n\n".join(sections)


async def synthesize_persona_with_gemini(
    api_key: str,
    store: CompanionProfileStore,
) -> str:
    """
    Dùng model suy luận `gemini-4-hydrogen` (Interactions API) để phân tích dữ liệu Ngày-Tháng-Năm-Giờ sinh
    (Thần số học Pythagoras + Bát Tự Ngũ Hành + Tử Vi) kết hợp ghi chú đời thực thành Kiến trúc Nhân cách 5 tầng.
    """
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError("Chưa cấu hình GEMINI_API_KEY trên Server")

    st = store.get_state()
    src = st.get("persona_source", {})
    b_hr = src.get("birth_hour", -1)
    hr_val = int(b_hr) if isinstance(b_hr, (int, float)) and 0 <= int(b_hr) <= 23 else None
    eso = compute_esoteric_profile(
        full_name=str(src.get("full_name_ref", "")),
        birth_date_str=str(src.get("birth_date", "")),
        birth_hour=hr_val,
        tu_vi_notes=str(src.get("tu_vi_notes", "")),
    )
    eso_summary = format_esoteric_summary_text(eso)
    real_notes = str(src.get("real_traits_notes", "")).strip() or "Chưa có ghi chú thói quen bổ sung."
    r_name = st.get("robot_name") or "Ủn Ỉn"
    b_pro = st.get("bot_pronoun") or "em"
    u_pro = st.get("user_pronoun") or "anh"

    prompt = f"""Bạn là Chuyên gia Thiết kế Nhân cách Tâm lý học & Huyền học Đông-Tây cho AI Đồng hành (Companion AI).
Hãy phân tích dữ liệu dưới đây và viết một **Bản Thiết Kế Nhân Cách 5 Tầng (5-Layer Cognitive Persona Prompt)** bằng tiếng Việt thật tinh tế, sống động, chân thực để nạp trực tiếp làm System Instruction cho nhân vật AI tên "{r_name}" (xưng "{b_pro}", gọi người đối diện là "{u_pro}").

DỮ LIỆU PHÂN TÍCH TỪ NGÀY THÁNG NĂM GIỜ SINH & HỌ TÊN:
{eso_summary}

GHI CHÚ TÍNH CÁCH, THÓI QUEN & KỶ NIỆM ĐỜI THỰC DO NGƯỜI DÙNG CUNG CẤP:
{real_notes}

YÊU CẦU ĐẦU RA (Viết súc tích ~250-380 từ, chia đúng 5 mục rõ ràng, viết trực tiếp ở ngôi hướng dẫn nhân vật nhập vai, KHÔNG thêm lời mở đầu thừa):
1. [Khí chất & Bản ngã cốt lõi]: Tổng hợp sự giao thoa giữa Nhật Chủ Bát Tự, Ngũ Hành vượng/khuyết và Số Chủ Đạo Thần số học thành nét tính cách đời thường sống động.
2. [Tư duy cảm xúc & Cách tâm sự]: Cách nhân vật lắng nghe, chia sẻ, an ủi khi "{u_pro}" buồn/áp lực, và cách thể hiện niềm vui hay sự hờn dỗi nhẹ nhàng tinh tế.
3. [Ngôn từ, Nhịp điệu & Thói quen nói chuyện]: Độ dài câu nói, sắc thái từ ngữ tiếng Việt, cách xưng "{b_pro} - {u_pro}" tự nhiên, câu cửa miệng (nếu có).
4. [Phản xạ hành động & Quyết định]: Cách nhân vật nhìn nhận vấn đề (lý trí hay cảm xúc, mềm mỏng hay thẳng thắn) và biểu hiện qua ngôn ngữ cơ thể đáng yêu (ánh mắt, vẫy đuôi, nghiêng đầu/nhún nhảy).
5. [Sự tinh tế & Gắn kết lành mạnh]: Cách quan tâm chân thành, ấm áp, tạo cảm giác bình yên gần gũi mà luôn tích cực, lành mạnh."""

    client = genai.Client(api_key=api_key)
    interaction = await client.aio.interactions.create(
        model="gemini-4-hydrogen",
        input=prompt,
    )
    blueprint = (interaction.output_text or "").strip()
    if not blueprint:
        raise RuntimeError("Model không trả về nội dung phân tích nhân cách")

    store.update_profile({"synthesized_persona_blueprint": blueprint})
    return blueprint
