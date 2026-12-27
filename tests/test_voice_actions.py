from __future__ import annotations

import sys
import wave
from types import SimpleNamespace

import pytest

from bridge import voice_actions


class FakeDeps:
    def __init__(self):
        self.settle_s = 0.8
        self.logger = SimpleNamespace(
            warning=lambda *args, **kwargs: None
        )
        self.clicks = []
        self.sleeps = []
        self.activated = 0
        self.window = SimpleNamespace(
            x=100.0, y=100.0, width=880.0, height=640.0
        )

    def get_window(self):
        return self.window

    def activate(self):
        self.activated += 1

    def ensure_unminimized(self, window):
        pass

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def click(self, x, y):
        self.clicks.append((x, y))


def patch_devices(monkeypatch, state, operations):
    def current(kind):
        return state[kind]

    def set_device(kind, device):
        operations.append(("set", kind, device))
        state[kind] = device

    monkeypatch.setattr(voice_actions, "current_audio_device", current)
    monkeypatch.setattr(voice_actions, "set_audio_device", set_device)


def test_voice_sender_uses_direct_playback_and_restores_input(
    tmp_path, monkeypatch
):
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"RIFFfake")
    state = {
        "input": "Apple Virtual Sound Device",
        "output": "Apple Virtual Sound Device",
    }
    operations = []
    patch_devices(monkeypatch, state, operations)
    played = []

    def fake_play(path, device):
        played.append((path, device, state["input"], state["output"]))

    monkeypatch.setattr(voice_actions, "play_wav_direct", fake_play)
    deps = FakeDeps()
    sender = voice_actions.VoiceMessageSender(deps)

    assert sender.send(str(audio_path)) is True

    assert state == {
        "input": "Apple Virtual Sound Device",
        "output": "Apple Virtual Sound Device",
    }
    assert operations == [
        ("set", "input", "BlackHole 2ch"),
        ("set", "input", "Apple Virtual Sound Device"),
    ]
    assert played == [
        (
            str(audio_path),
            "BlackHole 2ch",
            "BlackHole 2ch",
            "Apple Virtual Sound Device",
        )
    ]
    assert len(deps.clicks) == 2
    assert deps.clicks[0] == pytest.approx(
        (100.0 + 880.0 * 0.889, 100.0 + 640.0 * 0.940)
    )
    assert deps.clicks[1] == pytest.approx(
        (100.0 + 880.0 * 0.952, 100.0 + 640.0 * 0.940)
    )


def test_voice_sender_restores_input_when_playback_fails(
    tmp_path, monkeypatch
):
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"not-empty")
    state = {
        "input": "Apple Virtual Sound Device",
        "output": "Apple Virtual Sound Device",
    }
    operations = []
    patch_devices(monkeypatch, state, operations)

    def fake_play(path, device):
        raise voice_actions.VoiceSendError("direct playback failed")

    monkeypatch.setattr(voice_actions, "play_wav_direct", fake_play)
    deps = FakeDeps()

    assert voice_actions.VoiceMessageSender(deps).send(
        str(audio_path)
    ) is False
    assert state == {
        "input": "Apple Virtual Sound Device",
        "output": "Apple Virtual Sound Device",
    }
    assert operations[-1] == (
        "set",
        "input",
        "Apple Virtual Sound Device",
    )


def test_voice_sender_moves_output_off_loopback_when_needed(
    tmp_path, monkeypatch
):
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"not-empty")
    state = {
        "input": "Apple Virtual Sound Device",
        "output": "BlackHole 2ch",
    }
    operations = []
    patch_devices(monkeypatch, state, operations)
    monkeypatch.setattr(
        voice_actions, "play_wav_direct", lambda path, device: None
    )

    assert voice_actions.VoiceMessageSender(
        FakeDeps()
    ).send(str(audio_path)) is True
    assert state == {
        "input": "Apple Virtual Sound Device",
        "output": "Apple Virtual Sound Device",
    }
    assert ("set", "output", "Apple Virtual Sound Device") in operations


def test_voice_sender_rejects_missing_file(tmp_path):
    deps = FakeDeps()
    assert voice_actions.VoiceMessageSender(deps).send(
        str(tmp_path / "missing.wav")
    ) is False
    assert deps.clicks == []
    assert deps.activated == 0


def test_play_wav_direct_reinitializes_portaudio_after_open_error(
    tmp_path, monkeypatch
):
    path = tmp_path / "voice.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(48000)
        wav.writeframes(b"\x00\x00" * 1000)

    events = []

    class FakeStream:
        def start(self):
            events.append("start")

        def write(self, data):
            events.append("write")

        def stop(self):
            events.append("stop")

        def close(self):
            events.append("close")

    def raw_output_stream(**kwargs):
        events.append("open")
        if events.count("open") == 1:
            raise OSError("Internal PortAudio error")
        return FakeStream()

    fake_sd = SimpleNamespace(
        query_devices=lambda: [
            {"name": "BlackHole 2ch", "max_output_channels": 2}
        ],
        RawOutputStream=raw_output_stream,
        _terminate=lambda: events.append("terminate"),
        _initialize=lambda: events.append("initialize"),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)
    monkeypatch.setattr(voice_actions.time, "sleep", lambda _: None)

    voice_actions.play_wav_direct(str(path), "BlackHole 2ch")

    assert events[:6] == [
        "open",
        "terminate",
        "initialize",
        "open",
        "start",
        "write",
    ]
    assert events[-2:] == ["stop", "close"]
