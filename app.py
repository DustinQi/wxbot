from __future__ import annotations

import fcntl
import os
import signal
import sys
import time
from pathlib import Path
from typing import IO, Any

from dotenv import load_dotenv

from bridge.actions import ActionDeps, Sender
from bridge.capture import (
    capture_region_image,
    capture_window_image,
    cleanup_captures,
    image_size,
    save_debug_capture,
)
from bridge.dedupe import MessageTracker
from bridge.monitor import Monitor, MonitorDeps
from bridge.ocr import recognize
from bridge.window import WECHAT_BUNDLE_ID, find_wechat_window, set_minimized
from config import Config, load_config
from core.chat import ChatService
from core.deepseek import DeepSeekClient
from core.memory import GroupMemory
from logging_setup import setup_logging


class AlreadyRunningError(RuntimeError):
    pass


def acquire_single_instance_lock(path: str) -> IO[str]:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise AlreadyRunningError(
            f"another wxbot instance is running ({path})"
        ) from exc
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def load_system_prompt() -> str:
    path = Path(__file__).resolve().parent / "prompts" / "system.md"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return "你是家庭群里的智能助手，回答亲切、简洁、口语化。"


def capture_current_window(logger=None) -> Any:
    window = find_wechat_window()
    if logger is not None:
        logger.debug("wechat window: %s", window)
    if window is None:
        return None
    return capture_window_image(window.window_id)


def click_at(x: float, y: float) -> None:
    from Quartz import (
        CGEventCreateMouseEvent,
        CGEventPost,
        kCGHIDEventTap,
        kCGEventLeftMouseDown,
        kCGEventLeftMouseUp,
        kCGMouseButtonLeft,
    )

    down = CGEventCreateMouseEvent(
        None, kCGEventLeftMouseDown, (x, y), kCGMouseButtonLeft
    )
    up = CGEventCreateMouseEvent(
        None, kCGEventLeftMouseUp, (x, y), kCGMouseButtonLeft
    )
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.05)
    CGEventPost(kCGHIDEventTap, up)


def paste_text(text: str) -> None:
    from AppKit import NSPasteboard, NSPasteboardTypeString
    from Quartz import (
        CGEventCreateKeyboardEvent,
        CGEventPost,
        CGEventSetFlags,
        kCGHIDEventTap,
        kCGEventFlagMaskCommand,
    )

    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    pasteboard.setString_forType_(text, NSPasteboardTypeString)

    down = CGEventCreateKeyboardEvent(None, 0x09, True)
    up = CGEventCreateKeyboardEvent(None, 0x09, False)
    CGEventSetFlags(down, kCGEventFlagMaskCommand)
    CGEventSetFlags(up, kCGEventFlagMaskCommand)
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.02)
    CGEventPost(kCGHIDEventTap, up)


def clear_input_text() -> None:
    from Quartz import (
        CGEventCreateKeyboardEvent,
        CGEventPost,
        CGEventSetFlags,
        kCGHIDEventTap,
        kCGEventFlagMaskCommand,
    )

    def press(keycode: int, flags: int = 0) -> None:
        down = CGEventCreateKeyboardEvent(None, keycode, True)
        up = CGEventCreateKeyboardEvent(None, keycode, False)
        if flags:
            CGEventSetFlags(down, flags)
            CGEventSetFlags(up, flags)
        CGEventPost(kCGHIDEventTap, down)
        time.sleep(0.02)
        CGEventPost(kCGHIDEventTap, up)

    press(0x00, kCGEventFlagMaskCommand)  # Cmd+A
    time.sleep(0.05)
    press(0x33)  # Delete


def activate_wechat() -> None:
    from AppKit import NSRunningApplication

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        WECHAT_BUNDLE_ID
    )
    if apps:
        apps[0].activateWithOptions_(1)


def build_sender(config: Config, logger) -> Sender:
    deps = ActionDeps(
        get_window=find_wechat_window,
        capture_region=lambda window: capture_region_image(
            window.x, window.y, window.width, window.height
        ),
        ocr=recognize,
        image_size=image_size,
        click=click_at,
        paste=paste_text,
        clear_input=clear_input_text,
        activate=activate_wechat,
        ensure_unminimized=lambda window: set_minimized(window, False),
        sleep=time.sleep,
        settle_s=config.send_settle_seconds,
        chat_pane_x_ratio=config.chat_pane_x_ratio,
    )
    return Sender(deps)


def build_ocr(config: Config, logger):
    def recognize_with_debug(image):
        rows = recognize(image)
        if config.debug_save_captures and not rows:
            try:
                path = save_debug_capture(image, config.capture_dir)
                logger.warning("OCR empty; saved debug capture %s", path)
                cleanup_captures(
                    config.capture_dir,
                    config.capture_keep,
                    config.capture_max_age_hours,
                )
            except Exception:
                logger.exception("failed to save debug capture")
        return rows

    return recognize_with_debug


def build_monitor(config: Config, logger) -> Monitor:
    client = DeepSeekClient(
        api_key=config.deepseek_api_key,
        model=config.deepseek_model,
        base_url=config.deepseek_base_url,
        timeout_s=20.0,
        max_attempts=3,
        logger=logger,
    )
    chat = ChatService(
        client=client,
        memory=GroupMemory(
            config.max_history_rounds, config.expire_minutes
        ),
        system_prompt=load_system_prompt(),
        error_notice_in_group=config.error_notice_in_group,
    )
    deps = MonitorDeps(
        capture=lambda: capture_current_window(logger),
        ocr=build_ocr(config, logger),
        image_size=image_size,
        tracker=MessageTracker(),
        chat=chat,
        sender=build_sender(config, logger),
        config=config,
        logger=logger,
        sleep=time.sleep,
    )
    return Monitor(deps)


def main() -> int:
    load_dotenv()
    config = load_config(os.environ)
    logger = setup_logging(config.log_dir, config.log_level)
    os.makedirs("runtime", exist_ok=True)
    lock = acquire_single_instance_lock(
        os.path.join("runtime", "wxbot.lock")
    )

    if config.debug_save_captures:
        cleanup_captures(
            config.capture_dir,
            config.capture_keep,
            config.capture_max_age_hours,
        )

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    logger.info("wxbot starting")
    try:
        build_monitor(config, logger).run_forever()
    except KeyboardInterrupt:
        logger.info("wxbot stopping")
        return 0
    finally:
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
