"""G.711 mu-law helpers (Twilio Media Streams carry 8 kHz mono mu-law, 20 ms = 160 bytes)."""
import base64

FRAME_BYTES = 160          # 20 ms at 8 kHz
SILENCE = b"\xff"


def _ulaw_to_linear(u: int) -> int:
    u = ~u & 0xFF
    sign, exponent, mantissa = u & 0x80, (u >> 4) & 0x07, u & 0x0F
    sample = ((mantissa << 3) + 0x84) << exponent
    sample -= 0x84
    return -sample if sign else sample


_TABLE = [_ulaw_to_linear(i) for i in range(256)]


def rms(frame: bytes) -> float:
    if not frame:
        return 0.0
    return (sum(_TABLE[b] ** 2 for b in frame) / len(frame)) ** 0.5


def is_speech(frame: bytes, threshold: float = 500.0) -> bool:
    return rms(frame) > threshold


def frames(audio: bytes, size: int = FRAME_BYTES):
    for i in range(0, len(audio), size):
        yield audio[i:i + size]


def b64(audio: bytes) -> str:
    return base64.b64encode(audio).decode()


def unb64(s: str) -> bytes:
    return base64.b64decode(s)


def media_msg(stream_sid: str, audio: bytes) -> dict:
    return {"event": "media", "streamSid": stream_sid, "media": {"payload": b64(audio)}}


def mark_msg(stream_sid: str, name: str) -> dict:
    return {"event": "mark", "streamSid": stream_sid, "mark": {"name": name}}


def clear_msg(stream_sid: str) -> dict:
    return {"event": "clear", "streamSid": stream_sid}
