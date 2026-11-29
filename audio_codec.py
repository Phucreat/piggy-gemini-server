from __future__ import annotations

import struct
from fractions import Fraction
import av


def unpack_xiaozhi_audio(raw: bytes, proto_version: int = 1) -> bytes:
    """Trích xuất gói Opus gốc từ khung Binary của Xiaozhi (hỗ trợ v1, v2, v3)."""
    if proto_version == 2:
        if len(raw) < 16:
            return b""
        _ver, msg_type, _res, _ts, payload_size = struct.unpack("!HHIII", raw[:16])
        if msg_type != 0:
            return b""
        return raw[16 : 16 + payload_size]
    if proto_version == 3:
        if len(raw) < 4:
            return b""
        msg_type, _res, payload_size = struct.unpack("!BBH", raw[:4])
        if msg_type != 0:
            return b""
        return raw[4 : 4 + payload_size]
    return raw


def pack_xiaozhi_audio(opus_packet: bytes, proto_version: int = 1, timestamp_ms: int = 0) -> bytes:
    """Đóng gói khung Opus theo đúng phiên bản Binary Protocol mà ESP32 yêu cầu."""
    if proto_version == 2:
        header = struct.unpack_from  # keep symmetry clear
        del header
        return struct.pack("!HHIII", 2, 0, 0, timestamp_ms & 0xFFFFFFFF, len(opus_packet)) + opus_packet
    if proto_version == 3:
        return struct.pack("!BBH", 0, 0, len(opus_packet)) + opus_packet
    return opus_packet


class OpusToPcmDecoder:
    """Giải mã luồng gói Opus từ ESP32 (16kHz) sang Raw PCM 16-bit LE Mono 16kHz cho Gemini Live."""

    def __init__(self, target_rate: int = 16000) -> None:
        self.target_rate = target_rate
        self._codec = av.CodecContext.create("libopus", "r")
        self._codec.open()
        self._resampler = av.AudioResampler(format="s16", layout="mono", rate=target_rate)

    def decode(self, opus_packet: bytes) -> bytes:
        if not opus_packet:
            return b""
        pkt = av.Packet(opus_packet)
        out = bytearray()
        for frame in self._codec.decode(pkt):
            for resampled in self._resampler.resample(frame):
                # Chuẩn 1 kênh s16 packed: mỗi mẫu = 2 bytes
                valid_bytes = resampled.samples * 2
                out.extend(bytes(resampled.planes[0])[:valid_bytes])
        return bytes(out)

    def flush(self) -> bytes:
        """Xả nốt các mẫu còn nằm trong bộ lọc FIR khi hết câu, sau đó tái tạo Resampler cho câu tiếp theo."""
        out = bytearray()
        for resampled in self._resampler.resample(None):
            valid_bytes = resampled.samples * 2
            out.extend(bytes(resampled.planes[0])[:valid_bytes])
        self._resampler = av.AudioResampler(format="s16", layout="mono", rate=self.target_rate)
        return bytes(out)


class PcmToOpusEncoder:
    """Đệm và mã hóa luồng PCM 24kHz 16-bit LE Mono từ Gemini Live thành các khung Opus 60ms cho ESP32."""

    def __init__(self, sample_rate: int = 24000, frame_duration_ms: int = 60) -> None:
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self._codec = av.CodecContext.create("libopus", "w")
        self._codec.sample_rate = sample_rate
        self._codec.layout = "mono"
        self._codec.format = "s16"
        self._codec.bit_rate = 32000
        self._codec.time_base = Fraction(1, sample_rate)
        self._codec.options = {
            "frame_duration": str(frame_duration_ms),
            "vbr": "on",
            "application": "voip",
        }
        self._codec.open()

        self.frame_samples: int = (
            self._codec.frame_size
            if self._codec.frame_size
            else (sample_rate * frame_duration_ms) // 1000
        )
        self.frame_bytes: int = self.frame_samples * 2  # 16-bit mono = 2 bytes/sample
        self._buffer = bytearray()
        self._pts = 0

    def reset(self) -> None:
        """Xoá bộ đệm âm thanh ngay lập tức khi người dùng ngắt lời (barge-in / abort)."""
        self._buffer.clear()

    def _encode_exact_frame(self, pcm_frame: bytes) -> list[bytes]:
        frame = av.AudioFrame(format="s16", layout="mono", samples=self.frame_samples)
        frame.sample_rate = self.sample_rate
        frame.pts = self._pts
        frame.time_base = Fraction(1, self.sample_rate)
        self._pts += self.frame_samples
        frame.planes[0].update(pcm_frame)
        return [bytes(pkt) for pkt in self._codec.encode(frame)]

    def feed_pcm(self, pcm_chunk: bytes) -> list[bytes]:
        """Nhận khối PCM 24kHz bất kỳ từ Gemini và trả về danh sách các gói Opus 60ms hoàn chỉnh."""
        if not pcm_chunk:
            return []
        self._buffer.extend(pcm_chunk)
        packets: list[bytes] = []
        while len(self._buffer) >= self.frame_bytes:
            chunk = bytes(self._buffer[: self.frame_bytes])
            del self._buffer[: self.frame_bytes]
            packets.extend(self._encode_exact_frame(chunk))
        return packets

    def flush_tail(self) -> list[bytes]:
        """Đệm khoảng lặng cho phần đuôi âm thanh lẻ cuối câu để không mất âm cuối."""
        if not self._buffer:
            return []
        pad_len = self.frame_bytes - len(self._buffer)
        padded = bytes(self._buffer) + (b"\x00" * pad_len)
        self._buffer.clear()
        return self._encode_exact_frame(padded)
