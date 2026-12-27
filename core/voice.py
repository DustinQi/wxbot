"""DeepSeek text-to-speech and WeChat voice-message helpers.

The DSH read-aloud plugin is a UI-only consumer of the same DeepSeek TTS
backend.  wxbot runs outside DSH, so it calls the endpoint directly with the
existing DeepSeek API key and keeps the returned PCM as a temporary WAV.
"""

from __future__ import annotations

import array
import audioop
import os
import re
import struct
import math
import subprocess
import tempfile
import unicodedata
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.emoji import (
    _FACE_TOKEN_RE,
    _consume_emoji,
    canonical_wechat_face,
)

TTS_SAMPLE_RATE = 24000
TTS_SAMPLE_WIDTH = 2
TTS_CHANNELS = 1
PLAYBACK_SAMPLE_RATE = 48000
PLAYBACK_CHANNELS = 2
TTS_PATH = "/v1/tools/tts"
VOICE_FX_BIN = os.environ.get("VOICE_FX_BIN", "/usr/local/bin/wxbot-voicefx")

VOICE_REPLY_SUFFIX = (
    "\n\n本轮语音模式：群友明确要你用语音回复。这一轮生成的内容会被直接"
    "朗读并作为语音消息发出。只写要朗读给对方听的口语稿，不要写“好的，"
    "我用语音说”“文字版如下”等开场，不要写表情、颜文字、动作描写、"
    "Markdown、标题或列表符号；像平时说话，1 到 4 句，尽量不超过 180 字，"
    "不要在稿里提这是语音回复，也不要说自己不能发语音或只能文字聊天。"
)


class VoiceError(RuntimeError):
    """A voice request could not be turned into a sendable audio file."""


@dataclass(frozen=True)
class VoiceAudio:
    path: Path
    seconds: float
    text: str


@dataclass(frozen=True)
class VoiceStyle:
    """Rule-derived voice adjustments; default is the normal tideland voice."""

    voice_id: str | None = None
    pitch_semitones: float = 0.0
    speed: float = 1.0
    formant_shift: bool = False


# These are semantic hints, not preset "sounds": explicit numeric or direction
# words in the message are applied on top of / instead of these defaults.
_VOICE_ROLE_HINTS = (
    (
        "霸道总裁",
        re.compile(r"霸道总裁|霸总|总裁音"),
        VoiceStyle(voice_id="tide", pitch_semitones=-2.5, speed=0.9),
    ),
    (
        "高冷御姐",
        re.compile(r"高冷御姐|高冷女神|高冷女声|御姐"),
        VoiceStyle(voice_id="stella", pitch_semitones=-1.0, speed=0.93),
    ),
    (
        "温柔姐姐",
        re.compile(r"温柔姐姐|温柔女声|温柔女生|知性姐姐|知性女声"),
        VoiceStyle(voice_id="stella", pitch_semitones=-0.5, speed=0.94),
    ),
    (
        "甜妹",
        re.compile(r"甜妹|甜美|甜妹音"),
        VoiceStyle(voice_id="stella", pitch_semitones=1.5, speed=1.05),
    ),
    (
        "活泼少女",
        re.compile(r"活泼少女|元气少女|俏皮少女|甜美少女"),
        VoiceStyle(voice_id="stella", pitch_semitones=1.5, speed=1.08),
    ),
    (
        "阳光少年",
        re.compile(r"阳光少年|阳光男孩|少年音|少年声"),
        VoiceStyle(
            voice_id="tide",
            pitch_semitones=3.0,
            speed=1.05,
            formant_shift=True,
        ),
    ),
    (
        "elder",
        re.compile(r"老头|老人|老爷子|大爷|大叔|老太太|老奶奶|老男人"),
        VoiceStyle(voice_id="tide", pitch_semitones=-2.0, speed=0.9),
    ),
    (
        "boy",
        re.compile(r"小男孩|男孩|正太|小男童|男童"),
        VoiceStyle(
            voice_id="tide",
            pitch_semitones=8.0,
            speed=1.05,
            formant_shift=True,
        ),
    ),
    (
        "child",
        re.compile(r"小女孩|女孩|少女|萝莉|娃娃音|小孩|小朋友|儿童"),
        VoiceStyle(voice_id="stella", pitch_semitones=2.5, speed=1.1),
    ),
    (
        "rough_man",
        re.compile(r"壮汉|硬汉|粗汉|粗嗓|粗犷|低沉男|糙汉"),
        VoiceStyle(voice_id="tide", pitch_semitones=-1.5, speed=0.95),
    ),
    (
        "man",
        re.compile(r"男声|男人|男生|男性"),
        VoiceStyle(voice_id="tide"),
    ),
    (
        "woman",
        re.compile(r"女人|女声|女生|女性|姑娘|小姐姐|御姐|妹子|女神"),
        VoiceStyle(voice_id="stella"),
    ),
)

_VOICE_STYLE_COMMAND_RE = re.compile(
    r"(?:学|模仿|装|扮|变成|变个|变声|换成|调成|整个|弄成)"
    r"[^，。！？]{0,10}(?:声音|声线|嗓音|音色|语气|口吻|说话|讲话|男声|女声|说|讲|读|念|回答|吼)"
    r"|(?:用|拿|通过)[^，。！？]{0,10}(?:声音|声线|嗓音|音色|语气|口吻|语速|女声|男声)"
    r"|(?:声音|声线|嗓音|音色|语气|口吻|语速|音调|音高)"
    r"[^，。！？]{0,6}(?:一点|一些|点|再|稍微|略微|调|变|改)"
    r"|(?:再|稍微|略微)(?:尖|细|亮|粗|低|高|快|慢)"
    r"|(?:尖|细|亮|粗|低|高|快|慢)(?:一点|一些|点|些)"
    r"|(?:霸道总裁|霸总|高冷御姐|御姐|温柔姐姐|温柔女声|知性姐姐|活泼少女|"
    r"元气少女|俏皮少女|甜妹|甜美|甜美少女|阳光少年|阳光男孩|少年音|少年声)"
    r"(?:的)?(?:声音|音色|声线|语气|口吻|嗓音|语音|女声|男声)"
    r"|(?:尖|细|亮|粗|低|高|快|慢|温柔|沉稳|磁性|活泼|俏皮|可爱|年轻|"
    r"成熟|沧桑|威严|稳重|从容|优雅|知性|元气)"
    r"[^，。！？]{0,4}(?:声音|音色|声线|语气|口吻|嗓音|女声|男声)"
    r"|(?:语速|速度|说话|讲话|说|讲|读|念|回答)[^，。！？]{0,4}(?:快|慢)"
    r"|(?:快|慢)[^，。！？]{0,4}(?:说|讲|读|念|回答)"
    r"|(?:升|降|提高|降低|调高|调低|加|减)[^，。！？]{0,4}半音"
)
_NEGATED_STYLE_WORD_RE = re.compile(
    r"(?:别|不要|不用|不太|不想|不能太|没那么|没有|别再|别太|不要那么)"
    r"(?:那么|太|再)?(?:尖|高|细|亮|粗|低|沉|厚|老|快|慢)"
)
_VOICE_RESET_RE = re.compile(
    r"(?:原声|正常声音|正常音色|自然声音|不变声|别变声|恢复原声|恢复默认)"
)
_STYLE_NUMBER = r"(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十]+)"
_PITCH_STEP_RE = re.compile(
    r"(降低|调低|低|降|减|提高|调高|抬高|高|增加|升|加)"
    r"\s*(" + _STYLE_NUMBER + r")\s*个?\s*半音"
)
_SPEED_PERCENT_RE = re.compile(
    r"(加快|加速|提高|提升|增加|快|放慢|减速|降低|减少|慢)"
    r"\s*(?:语速|速度|说话)?\s*(\d+(?:\.\d+)?)\s*%"
)
_SPEED_MULTIPLIER_RE = re.compile(r"(\d+(?:\.\d+)?)\s*倍(?:速)?")
_STYLE_UP_RE = re.compile(r"尖|高|细|亮|清脆|年轻|稚嫩|活泼|俏皮|可爱|元气")
_STYLE_DOWN_RE = re.compile(r"粗|低|沉|厚|浑厚|沙哑|成熟|磁性|威严|稳重|沧桑")
_STYLE_FAST_RE = re.compile(r"快|加速|加快|活泼|俏皮|爽快")
_STYLE_SLOW_RE = re.compile(r"慢|放慢|减速|温柔|轻柔|从容|优雅|沉稳|稳重")
_CN_NUMBERS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

# Positive requests are deliberately narrower than the bare word "语音":
# words such as 语音输入 / 语音识别 / 配音 should not trigger a voice message.
_VOICE_REQUEST_RE = re.compile(
    r"(?:(?:给(?:我)?|帮我|替我)?(?:发|来|回|录|整|甩|说|搞)"
    r"(?:个|条|段|一句|一段|一下|一)?\s*"
    r"(?:[^，。！？\s]{1,8})?\s*语音)"
    r"|(?:语音(?:回复|回我|回一下|说|讲|答|回答|读|念))"
    r"|(?:用语音(?:说|讲|回|答|回复|聊))"
    # Requests often end with a bare "用语音" (e.g. "回答一下…，用语音").
    # Do not treat "用语音识别/输入/通话" as a request for a voice message.
    r"|(?:(?:用|拿|通过|靠)语音"
    r"(?!(?:识别|输入|通话|电话|包|转文字|助手|合成|设置)))"
    # Natural requests that don't literally say「语音」.
    r"|(?:(?:想|要|还想|好想|让我|给我)听(?:听|一下)?(?:你的|你)?"
    r"(?:声音|说话|讲话|语音))"
    r"|(?:(?:说|讲)(?:一|两|几)?句话?(?:(?:给|让)?我?)?"
    r"听(?:听|一下)?)"
)
_NEGATED_VOICE_RE = re.compile(
    r"(?:(?:别|不要|不用|不想|不需要|禁止|不许|别再|没必要|没让你)"
    r"[^，,。.!！?？]{0,6}(?:发|来|用|回|录|说|搞)?(?:个|条|段|一下)?"
    r"\s*(?:语音|声音|说话|讲话))"
)
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_IMAGE_MARKDOWN_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_MARKDOWN_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_MD_PREFIX_RE = re.compile(r"^\s*(?:#{1,6}\s*|>\s*|[-*+•]\s+)")
_INLINE_MARKUP_RE = re.compile(r"[`*_~]+")


def wants_voice_reply(text: str) -> bool:
    """Return whether a message explicitly asks the bot to send a voice reply."""
    normalized = unicodedata.normalize("NFKC", text or "").strip()
    if not normalized:
        return False
    if _NEGATED_VOICE_RE.search(normalized):
        return False
    return bool(_VOICE_REQUEST_RE.search(normalized)) or (
        parse_voice_style(normalized) is not None
    )


def _style_number(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        pass
    if "十" in value:
        left, _, right = value.partition("十")
        return (float(_CN_NUMBERS.get(left, 1)) if left else 1.0) * 10 + float(
            _CN_NUMBERS.get(right, 0) if right else 0
        )
    return float(_CN_NUMBERS.get(value, 0))


def _style_intensity(text: str) -> float:
    if re.search(r"非常|特别|超级|十分|太|巨", text):
        return 1.75
    if re.search(r"稍微|略微|有点|一点|一些", text):
        return 0.75
    return 1.0


def _explicit_pitch(text: str) -> float | None:
    match = _PITCH_STEP_RE.search(text)
    if match is None:
        return None
    amount = _style_number(match.group(2))
    if amount <= 0:
        return None
    negative = match.group(1).startswith(("降低", "调低", "低", "降", "减"))
    return (-amount if negative else amount)


def _explicit_speed(text: str) -> float | None:
    match = _SPEED_PERCENT_RE.search(text)
    if match is not None:
        amount = float(match.group(2)) / 100.0
        negative = match.group(1).startswith(("放慢", "减速", "降低", "减少", "慢"))
        return 1.0 - amount if negative else 1.0 + amount
    match = _SPEED_MULTIPLIER_RE.search(text)
    if match is not None and re.search(r"语速|速度|说话|讲话", text):
        return float(match.group(1))
    return None


def parse_voice_style(text: str) -> VoiceStyle | None:
    """Parse a voice-change request into bounded pitch/speed parameters.

    Return None when the message does not contain a voice-change instruction.
    A reset request («原声 / 别变声») returns the default VoiceStyle.
    """
    normalized = unicodedata.normalize("NFKC", text or "").strip()
    if not normalized or _NEGATED_VOICE_RE.search(normalized):
        return None
    cleaned = _NEGATED_STYLE_WORD_RE.sub(" ", normalized)
    if not (
        _VOICE_REQUEST_RE.search(normalized)
        or _VOICE_STYLE_COMMAND_RE.search(cleaned)
        or _VOICE_RESET_RE.search(cleaned)
    ):
        return None
    if _VOICE_RESET_RE.search(cleaned):
        return VoiceStyle()

    role_style = None
    direction_text = cleaned
    for _name, role_re, candidate in _VOICE_ROLE_HINTS:
        if role_re.search(cleaned):
            role_style = candidate
            break
    if role_style is None:
        role_style = VoiceStyle()
    for _name, role_re, _candidate in _VOICE_ROLE_HINTS:
        direction_text = role_re.sub(" ", direction_text)

    intensity = _style_intensity(cleaned)
    pitch = role_style.pitch_semitones
    speed = role_style.speed

    explicit_pitch = _explicit_pitch(cleaned)
    if explicit_pitch is not None:
        pitch = explicit_pitch
    else:
        up = bool(_STYLE_UP_RE.search(direction_text))
        down = bool(_STYLE_DOWN_RE.search(direction_text))
        if up and not down:
            pitch += 2.0 * intensity
        elif down and not up:
            pitch -= 2.0 * intensity

    explicit_speed = _explicit_speed(cleaned)
    if explicit_speed is not None:
        speed = explicit_speed
    else:
        fast = bool(_STYLE_FAST_RE.search(direction_text))
        slow = bool(_STYLE_SLOW_RE.search(direction_text))
        if fast and not slow:
            speed = 1.0 + 0.15 * intensity
        elif slow and not fast:
            speed = 1.0 - 0.15 * intensity

    return VoiceStyle(
        voice_id=role_style.voice_id,
        pitch_semitones=round(max(-6.0, min(12.0, pitch)), 2),
        speed=round(max(0.8, min(1.25, speed)), 2),
        formant_shift=role_style.formant_shift,
    )


def _strip_emoji(text: str) -> str:
    output: list[str] = []
    index = 0
    while index < len(text):
        if text[index] == "[":
            match = _FACE_TOKEN_RE.match(text, index)
            if (
                match is not None
                and canonical_wechat_face(match.group(1)) is not None
            ):
                index = match.end()
                continue
        end = _consume_emoji(text, index)
        if end > index:
            index = end
            continue
        output.append(text[index])
        index += 1
    return "".join(output)


def clean_voice_text(text: str) -> str:
    """Turn a chat reply into plain spoken text without changing its claims."""
    text = _FENCE_RE.sub(" ", text or "")
    text = _IMAGE_MARKDOWN_RE.sub(" ", text)
    text = _LINK_MARKDOWN_RE.sub(r"\1", text)
    text = _URL_RE.sub("链接", text)
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = _MD_PREFIX_RE.sub("", raw_line.strip())
        line = _INLINE_MARKUP_RE.sub("", line).strip()
        if line:
            lines.append(line)
    text = "，".join(lines)
    text = _strip_emoji(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"[，,]{2,}", "，", text)
    text = re.sub(r"([。！？!?])[，,]+", r"\1", text)
    text = re.sub(r"[，,]+([。！？!?])", r"\1", text)
    text = re.sub(r"\s+([，,。！？!?])", r"\1", text)
    text = text.strip(" \t\r\n，,;；")
    return text if any(char.isalnum() for char in text) else ""


def tts_endpoint(base_url: str) -> str:
    base = (base_url or "https://api.deepseek.com").rstrip("/")
    if base.endswith("/v1"):
        return base + "/tools/tts"
    return base + TTS_PATH


def apply_voice_gain(pcm: bytes, gain_db: float) -> bytes:
    """Raise perceived level without hard-clipping the synthesized speech."""
    if gain_db <= 0:
        return pcm
    gain = 10 ** (gain_db / 20.0)
    output = bytearray(len(pcm))
    for index, (sample,) in enumerate(struct.iter_unpack("<h", pcm)):
        scaled = math.tanh((sample / 32768.0) * gain)
        struct.pack_into("<h", output, index * 2, int(round(scaled * 32767)))
    return bytes(output)


def to_wechat_playback_pcm(pcm: bytes) -> bytes:
    """Resample TTS mono PCM to 48 kHz stereo for direct BlackHole playback."""
    resampled, _ = audioop.ratecv(
        pcm,
        TTS_SAMPLE_WIDTH,
        TTS_CHANNELS,
        TTS_SAMPLE_RATE,
        PLAYBACK_SAMPLE_RATE,
        None,
    )
    mono = array.array("h")
    mono.frombytes(resampled)
    stereo = array.array("h", [0]) * (len(mono) * PLAYBACK_CHANNELS)
    stereo[0::2] = mono
    stereo[1::2] = mono
    return stereo.tobytes()


def _varispeed(pcm: bytes, ratio: float) -> bytes:
    """Change pitch together with formants by resampling (shortens the PCM)."""
    out_rate = max(1, round(TTS_SAMPLE_RATE / ratio))
    shifted, _ = audioop.ratecv(
        pcm,
        TTS_SAMPLE_WIDTH,
        TTS_CHANNELS,
        TTS_SAMPLE_RATE,
        out_rate,
        None,
    )
    return shifted


def apply_voice_style_effect(
    pcm: bytes,
    pitch_semitones: float,
    speed: float,
    formant_shift: bool = False,
) -> bytes:
    """Apply independent pitch and time-scale effects via the Swift helper.

    When ``formant_shift`` is true, first resample (varispeed) to raise both
    pitch and formants, then time-stretch back to the requested speed.  This
    gives a child-like/lighter vocal tract instead of only a high adult voice.
    """
    if formant_shift and abs(pitch_semitones) >= 0.01:
        ratio = 2 ** (pitch_semitones / 12.0)
        pcm = _varispeed(pcm, ratio)
        pitch_semitones = 0.0
        speed = speed / ratio
    if abs(pitch_semitones) < 0.01 and abs(speed - 1.0) < 0.005:
        return pcm
    binary = Path(VOICE_FX_BIN)
    if not binary.is_file():
        raise VoiceError(f"变声组件不存在：{binary}")

    with tempfile.TemporaryDirectory(prefix="wxbot-voicefx-") as directory:
        source = Path(directory) / "source.wav"
        rendered = Path(directory) / "rendered.wav"
        with wave.open(str(source), "wb") as wav:
            wav.setnchannels(TTS_CHANNELS)
            wav.setsampwidth(TTS_SAMPLE_WIDTH)
            wav.setframerate(TTS_SAMPLE_RATE)
            wav.writeframes(pcm)
        try:
            result = subprocess.run(
                [
                    str(binary),
                    str(source),
                    str(rendered),
                    f"{pitch_semitones:.4f}",
                    f"{speed:.4f}",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VoiceError(f"变声处理失败：{exc}") from exc
        if result.returncode != 0:
            raise VoiceError(
                "变声处理失败：" + (result.stderr or result.stdout).strip()[:200]
            )
        try:
            with wave.open(str(rendered), "rb") as wav:
                if (
                    wav.getnchannels() != TTS_CHANNELS
                    or wav.getsampwidth() != TTS_SAMPLE_WIDTH
                    or wav.getframerate() != TTS_SAMPLE_RATE
                ):
                    raise VoiceError("变声结果格式不正确")
                return wav.readframes(wav.getnframes())
        except (wave.Error, EOFError, FileNotFoundError) as exc:
            raise VoiceError(f"无法读取变声结果：{exc}") from exc


def apply_voice_limiter(
    pcm: bytes,
    drive_db: float,
    *,
    ceiling: float = 0.88,
    sample_rate: int = TTS_SAMPLE_RATE,
    lookahead_ms: float = 4.0,
    attack_ms: float = 0.5,
    release_ms: float = 2.0,
) -> bytes:
    """Apply look-ahead peak limiting for a louder voice without hard clipping.

    The source TTS has a high crest factor (a few peaky transients).  A plain
    tanh gain raises RMS but saturates those peaks and sounds noisy.  This
    limiter looks ahead at the peak gain required for the next few ms and
    lowers gain smoothly before the peak, then recovers quickly.
    """
    if drive_db <= 0 or not pcm:
        return pcm
    samples = [
        sample / 32768.0 for (sample,) in struct.iter_unpack("<h", pcm)
    ]
    pre_gain = 10 ** (drive_db / 20.0)
    count = len(samples)
    window = max(1, round(sample_rate * lookahead_ms / 1000.0))

    point_gain = [
        1.0 if abs(sample) * pre_gain <= ceiling
        else ceiling / (abs(sample) * pre_gain)
        for sample in samples
    ]
    minimums = [1.0] * count
    queue: deque[int] = deque()
    for index in range(count - 1, -1, -1):
        while queue and point_gain[queue[-1]] >= point_gain[index]:
            queue.pop()
        queue.append(index)
        while queue and queue[0] >= index + window:
            queue.popleft()
        minimums[index] = point_gain[queue[0]]

    attack = 1.0 - math.exp(
        -1.0 / (max(attack_ms, 0.01) / 1000.0 * sample_rate)
    )
    release = 1.0 - math.exp(
        -1.0 / (max(release_ms, 0.01) / 1000.0 * sample_rate)
    )
    gain = 1.0
    output = bytearray(len(pcm))
    for index, sample in enumerate(samples):
        target = minimums[index]
        gain += (target - gain) * (attack if target < gain else release)
        value = sample * pre_gain * gain
        value = max(-ceiling, min(ceiling, value))
        struct.pack_into(
            "<h", output, index * 2, int(round(value * 32767))
        )
    return bytes(output)


def _http_post(url: str, **kwargs: Any) -> Any:
    # The installed OpenAI SDK on current DSH/wxbot images ships httpx2. Keep a
    # conventional httpx fallback for environments that provide that instead.
    try:
        import httpx2 as httpx
    except ImportError:  # pragma: no cover - depends on environment
        import httpx  # type: ignore[no-redef]
    return httpx.post(url, **kwargs)


def synthesize_voice(
    text: str,
    *,
    api_key: str,
    base_url: str,
    voice: str = "tide",
    max_seconds: float = 55.0,
    max_chars: int = 180,
    timeout_s: float = 30.0,
    gain_db: float = 0.0,
    voice_style: VoiceStyle | None = None,
) -> VoiceAudio:
    """Synthesize chat text and write a 48 kHz stereo WAV for direct playback."""
    cleaned = clean_voice_text(text)
    if not cleaned:
        raise VoiceError("语音文本为空")
    if len(cleaned) > max_chars:
        raise VoiceError(f"语音文本过长：{len(cleaned)} 字")
    style = voice_style or VoiceStyle()
    voice = style.voice_id or voice

    try:
        response = _http_post(
            tts_endpoint(base_url),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "text": cleaned,
                "voice_id": voice,
                "format": "pcm",
                "filter_markdown": False,
            },
            timeout=timeout_s,
        )
    except Exception as exc:  # noqa: BLE001 - convert HTTP failures to VoiceError
        raise VoiceError(f"语音合成请求失败：{type(exc).__name__}") from exc

    if response.status_code != 200:
        detail = str(getattr(response, "text", ""))[:200]
        raise VoiceError(f"语音合成失败（HTTP {response.status_code}）: {detail}")
    if getattr(response, "headers", {}).get("content-type", "").startswith(
        "application/json"
    ):
        raise VoiceError("语音合成返回了 JSON 而不是音频")
    pcm = bytes(response.content or b"")
    if not pcm or len(pcm) % TTS_SAMPLE_WIDTH:
        raise VoiceError("语音合成返回了空音频或无效 PCM")
    pcm = apply_voice_style_effect(
        pcm,
        style.pitch_semitones,
        style.speed,
        style.formant_shift,
    )
    pcm = apply_voice_limiter(pcm, gain_db)

    seconds = len(pcm) / (
        TTS_SAMPLE_RATE * TTS_SAMPLE_WIDTH * TTS_CHANNELS
    )
    if seconds > max_seconds:
        raise VoiceError(
            f"语音时长 {seconds:.1f}s 超过微信上限保护 {max_seconds:.1f}s"
        )

    fd, filename = tempfile.mkstemp(prefix="wxbot-voice-", suffix=".wav")
    path = Path(filename)
    try:
        with open(fd, "wb", closefd=True) as _:
            pass
        playback_pcm = to_wechat_playback_pcm(pcm)
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(PLAYBACK_CHANNELS)
            wav.setsampwidth(TTS_SAMPLE_WIDTH)
            wav.setframerate(PLAYBACK_SAMPLE_RATE)
            wav.writeframes(playback_pcm)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return VoiceAudio(path=path, seconds=seconds, text=cleaned)
