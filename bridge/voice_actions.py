"""Send a native WeChat voice bubble for a temporary WAV file.

The WeChat desktop client has no public send-voice API.  Its 4.2.1 UI has a
voice-message button next to Send; recording from the system microphone and
clicking the green arrow makes WeChat encode and send a normal voice bubble.

The microphone is temporarily routed through BlackHole.  TTS PCM is written
straight to BlackHole's output device with sounddevice, while the system
default output stays on a different (non-echo) device; WeChat records from
BlackHole's input side.  The original input device is restored in finally.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import wave
import logging
from pathlib import Path
from typing import Any

SWITCH_AUDIO_SOURCE = "/usr/local/bin/SwitchAudioSource"
VOICE_BUTTON_X_RATIO = 0.889
VOICE_BUTTON_Y_RATIO = 0.940
VOICE_SEND_X_RATIO = 0.952
VOICE_SEND_Y_RATIO = 0.940
VOICE_START_WAIT_S = 0.35
VOICE_END_WAIT_S = 0.35
VOICE_DIRECT_DRAIN_S = 0.2


class VoiceSendError(RuntimeError):
    pass


def _binary(path: str, name: str) -> str:
    return shutil.which(name) or path


def current_audio_device(kind: str) -> str:
    """Read the current default input/output device name."""
    if kind not in {"input", "output"}:
        raise ValueError(f"unknown audio device type: {kind}")
    result = subprocess.run(
        [_binary(SWITCH_AUDIO_SOURCE, "SwitchAudioSource"), "-c", "-t", kind],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise VoiceSendError(
            f"无法读取当前音频设备（{kind}）："
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise VoiceSendError(f"没有读到当前音频设备（{kind}）")
    return lines[-1]


def set_audio_device(kind: str, device: str) -> None:
    """Set the system default input or output device."""
    if kind not in {"input", "output"}:
        raise ValueError(f"unknown audio device type: {kind}")
    result = subprocess.run(
        [
            _binary(SWITCH_AUDIO_SOURCE, "SwitchAudioSource"),
            "-t",
            kind,
            "-s",
            device,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise VoiceSendError(
            f"切换音频设备失败（{kind}={device}）："
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    if current_audio_device(kind) != device:
        raise VoiceSendError(
            f"切换音频设备后核对失败（{kind}={device}）"
        )


def play_wav_direct(audio_path: str, device_name: str) -> None:
    """Play a PCM16 WAV straight to one output device, without changing default output.

    Keeping the system output on a different device avoids WeChat treating the
    looped-back signal as acoustic echo and suppressing it.
    """
    try:
        import sounddevice as sd
    except Exception as exc:  # noqa: BLE001 - dependency/import failure
        raise VoiceSendError("缺少 sounddevice，无法直达播放语音") from exc

    try:
        with wave.open(audio_path, "rb") as wav:
            if wav.getcomptype() != "NONE" or wav.getsampwidth() != 2:
                raise VoiceSendError("语音 WAV 必须是 16-bit PCM")
            sample_rate = wav.getframerate()
            channels = wav.getnchannels()
            data = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError) as exc:
        raise VoiceSendError(f"无法读取语音 WAV：{exc}") from exc

    def open_stream():
        devices = sd.query_devices()
        device_index = next(
            (
                index
                for index, info in enumerate(devices)
                if info["name"] == device_name
                and int(info["max_output_channels"]) >= channels
            ),
            None,
        )
        if device_index is None:
            raise VoiceSendError(f"找不到直达播放设备：{device_name}")
        return sd.RawOutputStream(
            samplerate=sample_rate,
            channels=channels,
            dtype="int16",
            device=device_index,
        )

    try:
        stream = open_stream()
    except Exception as first_error:  # noqa: BLE001 - stale PortAudio after wake
        try:
            sd._terminate()
            sd._initialize()
        except Exception as reset_error:  # noqa: BLE001
            raise VoiceSendError(
                f"直达播放语音失败，且 PortAudio 重置失败：{reset_error}"
            ) from first_error
        try:
            stream = open_stream()
        except Exception as retry_error:  # noqa: BLE001
            raise VoiceSendError(
                f"直达播放语音失败（已重置 PortAudio 重试）：{retry_error}"
            ) from first_error
        logging.getLogger(__name__).warning(
            "PortAudio reinitialized and stream reopened after: %s",
            first_error,
        )
    started = False
    try:
        stream.start()
        started = True
        stream.write(data)
        time.sleep(VOICE_DIRECT_DRAIN_S)
    except Exception as exc:  # noqa: BLE001 - PortAudio error
        raise VoiceSendError(f"直达播放语音失败：{exc}") from exc
    finally:
        try:
            if started:
                stream.stop()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
        try:
            stream.close()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass


class VoiceMessageSender:
    """Drive WeChat's native voice message UI for one already-rendered WAV."""

    def __init__(
        self,
        deps: Any,
        *,
        input_device: str = "BlackHole 2ch",
        output_device: str = "Apple Virtual Sound Device",
    ) -> None:
        self._deps = deps
        self._input_device = input_device
        self._output_device = output_device

    def _warn(self, message: str) -> None:
        logger = getattr(self._deps, "logger", None)
        if logger is not None:
            logger.warning(message)

    def send(self, audio_path: str) -> bool:
        deps = self._deps
        path = Path(audio_path)
        if not path.is_file() or path.stat().st_size <= 0:
            self._warn("voice file missing or empty; not sending")
            return False

        window = deps.get_window()
        if window is None:
            self._warn("WeChat window not found; cannot send voice")
            return False

        old_input = old_output = None
        output_changed = False
        try:
            deps.activate()
            deps.ensure_unminimized(window)
            deps.sleep(0.3)

            old_input = current_audio_device("input")
            old_output = current_audio_device("output")
            set_audio_device("input", self._input_device)
            if old_output == self._input_device:
                if self._output_device == self._input_device:
                    raise VoiceSendError(
                        "语音直达输出设备不能与 BlackHole 输入相同"
                    )
                set_audio_device("output", self._output_device)
                output_changed = True
            deps.sleep(0.2)

            deps.click(
                window.x + window.width * VOICE_BUTTON_X_RATIO,
                window.y + window.height * VOICE_BUTTON_Y_RATIO,
            )
            deps.sleep(VOICE_START_WAIT_S)

            play_wav_direct(str(path), self._input_device)
            deps.sleep(VOICE_END_WAIT_S)

            deps.click(
                window.x + window.width * VOICE_SEND_X_RATIO,
                window.y + window.height * VOICE_SEND_Y_RATIO,
            )
            deps.sleep(deps.settle_s + 0.4)
            return True
        except Exception as exc:  # noqa: BLE001 - UI/audio failure is a send result
            self._warn(f"voice send failed: {exc}")
            return False
        finally:
            # Restore the real microphone even if recording or UI automation
            # failed.  We only touch output when it was the same loopback as
            # the input; leave the safe non-loopback output in place then.
            if old_input:
                try:
                    if current_audio_device("input") != old_input:
                        set_audio_device("input", old_input)
                except Exception as exc:  # noqa: BLE001 - must not mask send result
                    self._warn(
                        f"failed to restore audio device input: {exc}"
                    )
            if output_changed:
                try:
                    if current_audio_device("output") != self._output_device:
                        set_audio_device("output", self._output_device)
                except Exception as exc:  # noqa: BLE001 - must not mask send result
                    self._warn(
                        f"failed to keep safe audio output: {exc}"
                    )
