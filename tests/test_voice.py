from __future__ import annotations

import wave
from types import SimpleNamespace

from core import voice
import struct
import math


def test_wants_voice_reply_recognizes_explicit_requests():
    for text in (
        "给我发个语音",
        "发条语音说晚安",
        "语音回复我一下",
        "用语音说一下今天天气",
        "录段语音给我",
        "回答一下，用语音",
        "请用语音回答",
        "我想听你的声音，说句话给我听听",
        "让我听听你的声音",
        "好想听你说话",
        "讲两句给我听",
    ):
        assert voice.wants_voice_reply(text), text


def test_wants_voice_reply_ignores_plain_voice_words_and_negations():
    for text in (
        "语音识别真烂",
        "我喜欢语音输入",
        "用语音识别转文字",
        "用语音输入就行",
        "不要发语音",
        "别给我发语音",
        "不想听你的声音",
        "别让我听你说话",
    ):
        assert not voice.wants_voice_reply(text), text


def test_parse_voice_style_role_hints():
    child = voice.parse_voice_style("学小孩说话")
    assert child == voice.VoiceStyle(
        voice_id="stella", pitch_semitones=2.5, speed=1.1
    )
    woman = voice.parse_voice_style("你模仿女人说话")
    assert woman == voice.VoiceStyle(voice_id="stella")
    elder = voice.parse_voice_style("用老人声音说一句")
    assert elder == voice.VoiceStyle(
        voice_id="tide", pitch_semitones=-2.0, speed=0.9
    )
    rough = voice.parse_voice_style("变成粗犷男声")
    assert rough == voice.VoiceStyle(
        voice_id="tide", pitch_semitones=-1.5, speed=0.95
    )
    assert voice.wants_voice_reply("学小孩说话")
    assert voice.parse_voice_style("别学女人说话") is None
    assert voice.parse_voice_style("我家小孩说话很晚") is None
    assert voice.parse_voice_style("女人说话就是不一样") is None
    assert voice.parse_voice_style("我声音很粗") is None


def test_parse_voice_style_applies_gender_before_direction():
    woman = voice.parse_voice_style("女声，细一点")
    assert woman.voice_id == "stella"
    assert woman.pitch_semitones == 1.5
    man = voice.parse_voice_style("男声，细一点")
    assert man.voice_id == "tide"
    assert man.pitch_semitones == 1.5
    woman_low = voice.parse_voice_style("女声，粗一点")
    assert woman_low.voice_id == "stella"
    assert woman_low.pitch_semitones == -1.5


def test_parse_voice_style_separates_little_boy_and_girl():
    boy = voice.parse_voice_style("学小男孩说话")
    assert boy == voice.VoiceStyle(
        voice_id="tide",
        pitch_semitones=8.0,
        speed=1.05,
        formant_shift=True,
    )
    girl = voice.parse_voice_style("学小女孩说话")
    assert girl == voice.VoiceStyle(
        voice_id="stella", pitch_semitones=2.5, speed=1.1
    )
    assert voice.wants_voice_reply("用小男孩的声音说句话")


def test_parse_voice_style_direction_degree_and_numbers():
    sharp = voice.parse_voice_style("声音尖一点")
    assert sharp.pitch_semitones == 1.5
    assert sharp.speed == 1.0
    rough_slow = voice.parse_voice_style("声音粗一点，语速慢一点")
    assert rough_slow.pitch_semitones == -1.5
    assert rough_slow.speed == 0.89
    explicit = voice.parse_voice_style("升两个半音，语速快20%")
    assert explicit.pitch_semitones == 2.0
    assert explicit.speed == 1.2
    assert voice.parse_voice_style("语速慢20%").speed == 0.8
    compared = voice.parse_voice_style("不要太尖，粗一点")
    assert compared.pitch_semitones == -1.5
    assert voice.parse_voice_style("用原声说一句") == voice.VoiceStyle()


def test_parse_voice_style_semantic_archetypes():
    ceo = voice.parse_voice_style("霸道总裁的声音")
    assert ceo == voice.VoiceStyle(
        voice_id="tide", pitch_semitones=-2.5, speed=0.9
    )
    assert voice.wants_voice_reply("霸道总裁的声音")
    sharper = voice.parse_voice_style("霸道总裁的声音，再低一点")
    assert sharper.pitch_semitones == -4.0
    assert sharper.speed == 0.9
    calm = voice.parse_voice_style("沉稳的声音")
    assert calm.pitch_semitones == -2.0
    assert calm.speed == 0.85
    gentle_woman = voice.parse_voice_style("温柔的女声")
    assert gentle_woman.voice_id == "stella"
    assert gentle_woman.speed == 0.85


def test_voice_request_accepts_descriptor_before_yuyin():
    text = "发甜妹语音，提醒A总注意身体"
    assert voice.wants_voice_reply(text)
    assert voice.parse_voice_style(text) == voice.VoiceStyle(
        voice_id="stella", pitch_semitones=1.5, speed=1.05
    )
    assert voice.parse_voice_style("发个温柔语音").speed == 0.85


def test_clean_voice_text_strips_emoji_markdown_and_links():
    text = "## 建议\n- 早睡 😴 [捂脸]\n- 看 [原文](https://example.com)"
    cleaned = voice.clean_voice_text(text)
    assert cleaned == "建议，早睡，看 原文"
    assert "😴" not in cleaned
    assert "[捂脸]" not in cleaned
    assert "https://" not in cleaned


def test_tts_endpoint_accepts_base_url_or_v1():
    assert voice.tts_endpoint("https://api.deepseek.com") == (
        "https://api.deepseek.com/v1/tools/tts"
    )
    assert voice.tts_endpoint("https://api.deepseek.com/v1/") == (
        "https://api.deepseek.com/v1/tools/tts"
    )


def test_synthesize_voice_writes_temporary_wav(monkeypatch):
    pcm = b"\x00\x00" * 24000  # one second at 24 kHz mono s16
    calls = {}

    def fake_post(url, **kwargs):
        calls["url"] = url
        calls.update(kwargs)
        return SimpleNamespace(
            status_code=200,
            content=pcm,
            headers={"content-type": "audio/pcm; rate=24000"},
            text="",
        )

    monkeypatch.setattr(voice, "_http_post", fake_post)
    audio = voice.synthesize_voice(
        "你好 😴",
        api_key="sk-test",
        base_url="https://api.deepseek.com",
    )
    try:
        assert audio.seconds == 1.0
        assert audio.text == "你好"
        assert calls["json"]["voice_id"] == "tide"
        assert calls["json"]["text"] == "你好"
        with wave.open(str(audio.path), "rb") as wav:
            assert wav.getframerate() == 48000
            assert wav.getnchannels() == 2
            assert wav.getsampwidth() == 2
            assert abs(wav.getnframes() - 48000) <= 1
    finally:
        audio.path.unlink(missing_ok=True)


def test_synthesize_voice_rejects_audio_over_max_seconds(monkeypatch):
    pcm = b"\x00\x00" * (48000 * 2)  # two seconds
    monkeypatch.setattr(
        voice,
        "_http_post",
        lambda *args, **kwargs: SimpleNamespace(
            status_code=200,
            content=pcm,
            headers={"content-type": "audio/pcm"},
            text="",
        ),
    )
    try:
        voice.synthesize_voice(
            "你好",
            api_key="sk-test",
            base_url="https://api.deepseek.com",
            max_seconds=1.0,
        )
    except voice.VoiceError as exc:
        assert "超过" in str(exc)
    else:
        raise AssertionError("expected VoiceError")


def test_synthesize_voice_uses_rule_style_and_effect(monkeypatch):
    pcm = b"\x00\x00" * 24000
    calls = []
    effects = []

    def fake_post(url, **kwargs):
        calls.append(kwargs["json"])
        return SimpleNamespace(
            status_code=200,
            content=pcm,
            headers={"content-type": "audio/pcm"},
            text="",
        )

    monkeypatch.setattr(voice, "_http_post", fake_post)
    monkeypatch.setattr(
        voice,
        "apply_voice_style_effect",
        lambda pcm, pitch, speed, formant=False: (
            effects.append((pitch, speed, formant)) or pcm
        ),
    )
    normal = voice.synthesize_voice(
        "你好",
        api_key="sk-test",
        base_url="https://api.deepseek.com",
    )
    child_style = voice.parse_voice_style("学小孩说话")
    child = voice.synthesize_voice(
        "你好",
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        voice_style=child_style,
    )
    try:
        assert calls[0]["voice_id"] == "tide"
        assert calls[1]["voice_id"] == "stella"
        assert effects == [(0.0, 1.0, False), (2.5, 1.1, False)]
        assert child.seconds == normal.seconds
    finally:
        for audio in (normal, child):
            audio.path.unlink(missing_ok=True)


def test_apply_voice_gain_raises_level_without_hard_clipping():
    pcm = b"".join(
        struct.pack("<h", sample)
        for sample in (0, 1000, -1000, 20000, -20000, 32767, -32768)
    )
    boosted = voice.apply_voice_gain(pcm, 9.0)
    values = [sample for (sample,) in struct.iter_unpack("<h", boosted)]
    original = [sample for (sample,) in struct.iter_unpack("<h", pcm)]
    assert max(abs(v) for v in values) <= 32767
    assert values[1] > original[1]
    assert values[3] > 20000  # positive high samples increase but stay bounded


def test_apply_voice_limiter_raises_rms_and_bounds_peak():
    pcm = b"".join(
        struct.pack(
            "<h", int(12000 * math.sin(2 * math.pi * 440 * i / 24000))
        )
        for i in range(24000)
    )
    limited = voice.apply_voice_limiter(pcm, 30.0)
    original_values = [
        sample for (sample,) in struct.iter_unpack("<h", pcm)
    ]
    limited_values = [
        sample for (sample,) in struct.iter_unpack("<h", limited)
    ]
    original_rms = math.sqrt(
        sum(v * v for v in original_values) / len(original_values)
    )
    limited_rms = math.sqrt(
        sum(v * v for v in limited_values) / len(limited_values)
    )
    assert limited_rms > original_rms
    assert max(abs(v) for v in limited_values) <= round(0.88 * 32767)
