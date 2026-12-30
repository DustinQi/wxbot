from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import IO, Any

from dotenv import load_dotenv

from bridge.actions import (
    ActionDeps,
    Sender,
    find_send_button,
    find_send_button_by_region_ocr,
    input_click_point,
    send_button_click_point,
)
from bridge.capture import (
    capture_region_image,
    capture_window_image,
    cleanup_captures,
    crop_image,
    encode_image_data_url,
    image_pixels,
    image_size,
    is_muted_row,
    save_debug_capture,
    upscale_image,
)
from bridge.dedupe import MessageTracker
from bridge.layout import (
    INPUT_AREA_RATIO,
    canonical_member_alias,
    canonical_sender,
    normalize_text,
)
from bridge.monitor import Monitor, MonitorDeps
from bridge.ocr import recognize
from bridge.quotes import QuoteResolver, QuoteResolverDeps
from bridge.window import (
    WECHAT_BUNDLE_ID,
    find_viewer_window,
    find_wechat_window,
    list_wechat_window_ids,
    set_minimized,
)
from config import Config, load_config
from core.chat import ChatService
from core.collector import ChatCollector
from core.deepseek import DeepSeekClient
from core.history_tools import ChatHistoryToolbox
from core.image_intent import infer_image_request
from core.image_search import ImageSearchService
from core.image_rules import (
    ImageRuleGate,
    load_image_rules,
    load_mood_triggers,
)
from core.goodnight_greeting import GoodnightGreetingGate
from core.learning import LearningScheduler, ProfileLearner
from core.learning_state import LearningState, group_key
from core.memory import GroupMemory
from core.meme_library import LocalMemeLibrary
from core.morning_greeting import MorningGreetingGate, load_greeting_book
from core.profiles import ProfileStore
from core.prompt import PromptBuilder
from core.quota import QuotaStore
from core.roster import load_roster, render_roster
from core.search_gate import needs_web_search
from core.style import StyleLearner
from core.tool_router import ToolRouter
from core.tcc_permissions import system_events_authorized
from core.web_tools import WebToolbox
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
        return "你是小齐哥本人，真实、独立的群成员、诗人，说话大胆辛辣又带文采。"


def load_persona(config: Config) -> str:
    path = Path(config.persona_path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    lines = [
        line for line in text.splitlines() if "<待补充" not in line
    ]
    return "\n".join(lines).strip()


def load_style_profile(config: Config, group: str) -> str:
    path = (
        Path(config.style_dir) / group_key(group) / "profile.md"
    )
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def capture_current_window(logger=None) -> Any:
    window = find_wechat_window()
    if logger is not None:
        logger.debug("wechat window: %s", window)
    if window is None:
        return None
    return capture_window_image(window.window_id)


def scroll_chat_lines(lines: int, window=None) -> None:
    try:
        from Quartz import (
            CGEventCreate,
            CGEventCreateMouseEvent,
            CGEventCreateScrollWheelEvent,
            CGEventGetLocation,
            CGEventPost,
            CGWarpMouseCursorPosition,
            kCGHIDEventTap,
            kCGEventMouseMoved,
            kCGScrollEventUnitLine,
        )
    except Exception:
        return
    if window is None:
        window = find_wechat_window()
    if window is None:
        return
    original = CGEventGetLocation(CGEventCreate(None))
    x = window.x + 0.65 * window.width
    y = window.y + 0.45 * window.height
    try:
        move = CGEventCreateMouseEvent(None, kCGEventMouseMoved, (x, y), 0)
        CGEventPost(kCGHIDEventTap, move)
        time.sleep(0.03)
        event = CGEventCreateScrollWheelEvent(
            None, kCGScrollEventUnitLine, 1, -int(lines)
        )
        CGEventPost(kCGHIDEventTap, event)
        time.sleep(0.08)
    finally:
        try:
            CGWarpMouseCursorPosition(original)
        except Exception:
            pass


def scroll_chat_to_bottom(window=None) -> None:
    if window is None:
        window = find_wechat_window()
    if window is None:
        return
    scroll_chat_lines(50, window)
    time.sleep(0.08)
    scroll_chat_lines(50, window)
    time.sleep(0.1)


def switch_chat_and_back(
    fallback_chat: str,
    chat_pane_x_ratio: float,
    logger=None,
) -> bool:
    from bridge.layout import (
        find_sidebar_chat_row,
        normalize_group_name,
        parse_group_title,
    )
    from bridge.window import image_to_screen

    fallback = fallback_chat.strip()
    if not fallback:
        return False
    window = find_wechat_window()
    if window is None:
        return False
    activate_wechat()
    set_minimized(window, False)
    time.sleep(0.3)
    image = capture_region_image(
        window.x, window.y, window.width, window.height
    )
    rows = recognize(image)
    width, height = image_size(image)
    title = parse_group_title(rows, width, height, chat_pane_x_ratio)
    if not title:
        if logger is not None:
            logger.warning("switch refresh skipped: group title not found")
        return False
    if normalize_group_name(title) == normalize_group_name(fallback):
        if logger is not None:
            logger.warning(
                "switch refresh skipped: fallback chat is current group"
            )
        return False
    fallback_row = find_sidebar_chat_row(
        rows, fallback, width, chat_pane_x_ratio
    )
    if fallback_row is None:
        if logger is not None:
            logger.warning(
                "switch refresh skipped: chat %r not found in sidebar",
                fallback,
            )
        return False
    fallback_x, fallback_y = image_to_screen(
        window,
        fallback_row.x + fallback_row.w / 2,
        fallback_row.y + fallback_row.h / 2,
        width,
        height,
    )
    click_at(fallback_x, fallback_y)
    time.sleep(0.6)

    image = capture_region_image(
        window.x, window.y, window.width, window.height
    )
    rows = recognize(image)
    width, height = image_size(image)
    title_row = find_sidebar_chat_row(
        rows, title, width, chat_pane_x_ratio
    )
    if title_row is None:
        if logger is not None:
            logger.warning(
                "switch refresh could not switch back to %r", title
            )
        return False
    title_x, title_y = image_to_screen(
        window,
        title_row.x + title_row.w / 2,
        title_row.y + title_row.h / 2,
        width,
        height,
    )
    click_at(title_x, title_y)
    time.sleep(0.6)
    return True


def focus_chat(
    target: str,
    chat_pane_x_ratio: float,
    logger=None,
) -> bool:
    from bridge.layout import find_sidebar_chat_row
    from bridge.window import image_to_screen

    target = target.strip()
    if not target:
        return False
    window = find_wechat_window()
    if window is None:
        return False
    activate_wechat()
    set_minimized(window, False)
    time.sleep(0.3)
    image = capture_region_image(
        window.x, window.y, window.width, window.height
    )
    rows = recognize(image)
    width, height = image_size(image)
    row = find_sidebar_chat_row(
        rows, target, width, chat_pane_x_ratio
    )
    if row is None:
        if logger is not None:
            logger.warning(
                "auto-focus skipped: chat %r not found in sidebar",
                target,
            )
        return False
    x, y = image_to_screen(
        window,
        row.x + row.w / 2,
        row.y + row.h / 2,
        width,
        height,
    )
    click_at(x, y)
    time.sleep(0.5)
    return True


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


def right_click_at(x: float, y: float) -> None:
    from Quartz import (
        CGEventCreateMouseEvent,
        CGEventPost,
        kCGHIDEventTap,
        kCGEventRightMouseDown,
        kCGEventRightMouseUp,
        kCGMouseButtonRight,
    )

    down = CGEventCreateMouseEvent(
        None, kCGEventRightMouseDown, (x, y), kCGMouseButtonRight
    )
    up = CGEventCreateMouseEvent(
        None, kCGEventRightMouseUp, (x, y), kCGMouseButtonRight
    )
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.05)
    CGEventPost(kCGHIDEventTap, up)


def press_escape() -> None:
    from Quartz import (
        CGEventCreateKeyboardEvent,
        CGEventPost,
        kCGHIDEventTap,
    )

    down = CGEventCreateKeyboardEvent(None, 53, True)
    up = CGEventCreateKeyboardEvent(None, 53, False)
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.02)
    CGEventPost(kCGHIDEventTap, up)


def capture_full_screen() -> tuple[Any, float, float]:
    from AppKit import NSScreen

    frame = NSScreen.mainScreen().frame()
    width = float(frame.size.width)
    height = float(frame.size.height)
    return capture_region_image(0, 0, width, height), width, height


def read_clipboard_text() -> str:
    from AppKit import NSPasteboard, NSPasteboardTypeString

    value = NSPasteboard.generalPasteboard().stringForType_(
        NSPasteboardTypeString
    )
    return str(value) if value else ""


def build_quote_row_checker(image):
    pixels = image_pixels(image)
    return lambda row: is_muted_row(pixels, row)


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


def paste_image_file(path: str) -> None:
    from AppKit import NSImage, NSPasteboard
    from Quartz import (
        CGEventCreateKeyboardEvent,
        CGEventPost,
        CGEventSetFlags,
        kCGHIDEventTap,
        kCGEventFlagMaskCommand,
    )

    image = NSImage.alloc().initWithContentsOfFile_(path)
    if image is None:
        raise RuntimeError("无法读取待发送图片")
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    if not pasteboard.writeObjects_([image]):
        raise RuntimeError("无法把图片写入系统剪贴板")
    down = CGEventCreateKeyboardEvent(None, 0x09, True)
    up = CGEventCreateKeyboardEvent(None, 0x09, False)
    CGEventSetFlags(down, kCGEventFlagMaskCommand)
    CGEventSetFlags(up, kCGEventFlagMaskCommand)
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.02)
    CGEventPost(kCGHIDEventTap, up)


def _set_frontmost_process(name: str) -> bool:
    """Use System Events (not Finder Apple Events) for window activation."""
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to set frontmost '
                f'of process "{name}" to true',
            ],
            check=True,
            capture_output=True,
            timeout=10,
        )
        return True
    except Exception:
        return False


def drag_file_to_chat(
    image_path: str,
    *,
    chat_pane_x_ratio: float = 0.32,
    logger=None,
) -> bool:
    """Send a GIF by dragging its Finder icon into the active WeChat chat.

    The clipboard path converts GIFs to a static PNG on WeChat 4.2.1.  A
    real Finder drag keeps the animation and WeChat labels the message as
    [动画表情].  If anything here fails the caller falls back to the
    clipboard path (which still sends static images correctly).
    """
    from Quartz import (
        CGEventCreateMouseEvent,
        CGEventPost,
        kCGHIDEventTap,
        kCGEventLeftMouseDown,
        kCGEventLeftMouseDragged,
        kCGEventLeftMouseUp,
        kCGEventMouseMoved,
        kCGMouseButtonLeft,
    )

    path = Path(image_path)
    if path.suffix.lower() != ".gif" or not path.is_file():
        return False
    window = find_wechat_window()
    if window is None:
        return False
    if logger is not None:
        logger.info("GIF drag start path=%s", path.name)

    try:
        subprocess.run(
            ["/usr/bin/open", "-R", str(path)],
            check=True,
            capture_output=True,
            timeout=15,
        )
        time.sleep(0.8)
        if not _set_frontmost_process("Finder"):
            if logger is not None:
                logger.warning("GIF drag: could not focus Finder")
            return False
        time.sleep(0.7)

        start_x = start_y = None
        image = None
        width = height = 0
        rows = []
        for _ in range(4):
            image, screen_width, screen_height = capture_full_screen()
            width, height = image_size(image)
            rows = recognize(image)
            wanted = {
                normalize_text(path.name).casefold(),
                normalize_text(path.stem).casefold(),
            }
            matches = [
                row
                for row in rows
                if normalize_text(row.text).casefold() in wanted
            ]
            if matches:
                row = matches[0]
                start_x = (
                    row.x + row.w / 2
                ) * screen_width / width
                start_y = (
                    row.y + row.h / 2
                ) * screen_height / height
                break
            time.sleep(0.3)
        if start_x is None or start_y is None:
            if logger is not None:
                logger.warning(
                    "GIF drag: filename not found in Finder screenshot "
                    "path=%s",
                    path.name,
                )
            _set_frontmost_process("WeChat")
            activate_wechat()
            return False

        target_x, target_y = input_click_point(window)

        def mouse(kind: int, x: float, y: float) -> None:
            event = CGEventCreateMouseEvent(
                None, kind, (x, y), kCGMouseButtonLeft
            )
            CGEventPost(kCGHIDEventTap, event)

        mouse(kCGEventMouseMoved, start_x, start_y)
        time.sleep(0.2)
        mouse(kCGEventLeftMouseDown, start_x, start_y)
        time.sleep(0.25)
        for step in range(1, 41):
            ratio = step / 40
            mouse(
                kCGEventLeftMouseDragged,
                start_x + (target_x - start_x) * ratio,
                start_y + (target_y - start_y) * ratio,
            )
            time.sleep(0.03)
        time.sleep(0.4)
        mouse(kCGEventLeftMouseUp, target_x, target_y)
        time.sleep(1.0)
        # The drop normally activates WeChat.  Make that explicit before
        # locating the send button so a window transition cannot hide it.
        _set_frontmost_process("WeChat")
        activate_wechat()

        image = capture_window_image(window.window_id)
        width, height = image_size(image)
        rows = recognize(image)
        chat_left = width * chat_pane_x_ratio
        button = find_send_button(
            rows,
            input_top=height * INPUT_AREA_RATIO,
            min_x=chat_left + 0.55 * (width - chat_left),
        )
        if button is None:
            if logger is not None:
                logger.warning(
                    "GIF drag: send button not found after drop; clearing"
                )
            clear_input_text()
            return False
        sx, sy = send_button_click_point(window, button, width, height)
        click_at(sx, sy)
        time.sleep(0.8)
        if logger is not None:
            logger.info("GIF drag sent path=%s", path.name)
        return True
    except Exception as exc:  # noqa: BLE001 - caller must fall back
        if logger is not None:
            logger.warning("GIF drag failed: %s", exc)
        try:
            _set_frontmost_process("WeChat")
            activate_wechat()
        except Exception:
            pass
        return False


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
    def save_send_failure_evidence(image, rows, reason, text):
        """Persist the frame and OCR rows as JSON for post-mortem diagnosis."""
        try:
            path = save_debug_capture(image, config.capture_dir)
            width, height = image_size(image)
            payload = {
                "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "reason": reason,
                "reply": text,
                "width": width,
                "height": height,
                "ocr_rows": [
                    {
                        "text": row.text,
                        "x": row.x,
                        "y": row.y,
                        "w": row.w,
                        "h": row.h,
                        "confidence": row.confidence,
                    }
                    for row in rows
                ],
            }
            Path(path).with_suffix(".json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            cleanup_captures(
                config.capture_dir,
                config.capture_keep,
                config.capture_max_age_hours,
            )
            logger.warning(
                "send failure evidence path=%s reason=%s ocr_rows=%d",
                path,
                reason,
                len(rows),
            )
            return path
        except Exception:
            logger.exception("failed to save send failure evidence")
            return None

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
        right_click=right_click_at,
        press_escape=press_escape,
        quote_mode=config.quote_mode,
        quote_fallback_mention=config.quote_fallback_mention,
        logger=logger,
        capture_screen=capture_full_screen,
        paste_image=paste_image_file,
        drag_file=lambda image_path: drag_file_to_chat(
            image_path,
            chat_pane_x_ratio=config.chat_pane_x_ratio,
            logger=logger,
        ),
        save_failure_evidence=save_send_failure_evidence,
        ocr_send_button_region=find_send_button_by_region_ocr,
    )
    return Sender(
        deps,
        voice_input_device=config.voice_input_device,
        voice_output_device=config.voice_output_device,
    )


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


def build_monitor(
    config: Config, logger
) -> tuple[Monitor, LearningScheduler | None]:
    profile_store = ProfileStore(
        config.profile_dir,
        config.profile_max_facts,
        config.profile_max_chars,
        logger=logger,
    )
    greeting_book = None
    if (
        config.morning_greeting_enabled
        or config.goodnight_greeting_enabled
    ):
        greeting_book = load_greeting_book(
            config.morning_greeting_file, logger=logger
        )
    morning_greeting = None
    if config.morning_greeting_enabled and greeting_book is not None:
        morning_greeting = MorningGreetingGate(
            book=greeting_book,
            profile_store=profile_store,
            state_path=config.morning_greeting_state_file,
            logger=logger,
        )
    goodnight_greeting = None
    if config.goodnight_greeting_enabled and greeting_book is not None:
        goodnight_greeting = GoodnightGreetingGate(
            book=greeting_book,
            profile_store=profile_store,
            state_path=config.goodnight_greeting_state_file,
            logger=logger,
        )
    collector = None
    state = None
    if config.learning_enabled:
        state = LearningState(
            "runtime/learning_state.json", logger=logger
        )
        collector = ChatCollector(
            store_chat_log=config.learning_store_chat_log,
            chat_log_dir=config.chat_log_dir,
            excluded_members=config.learning_excluded_members,
            max_messages=config.learning_max_messages,
            retention_days=config.learning_retention_days,
            state=state,
            logger=logger,
        )
        logger.info(
            "chat collector enabled; cleanup runs with daily learning"
        )
    native_web_tools_enabled = (
        config.web_search_enabled
        and config.web_search_provider == "deepseek"
    )
    legacy_search_provider = (
        "anysearch"
        if config.web_search_provider == "deepseek"
        else config.web_search_provider
    )
    web_toolbox = None
    if config.web_search_enabled:
        web_toolbox = WebToolbox(
            max_results=config.web_search_max_results,
            timeout=config.web_search_timeout_seconds,
            logger=logger,
            provider=legacy_search_provider,
            anysearch_api_key=config.anysearch_api_key,
            anysearch_base_url=config.anysearch_base_url,
        )
    history_toolbox = None
    if collector is not None and config.chat_history_enabled:
        history_toolbox = ChatHistoryToolbox(
            collector,
            max_hours=config.chat_history_max_hours,
            max_chars=config.chat_history_max_chars,
            logger=logger,
        )
    tool_router = ToolRouter(
        web=web_toolbox, history=history_toolbox
    )
    tool_executor = (
        tool_router.execute if tool_router.enabled else None
    )
    tool_schemas = (
        tool_router.schemas if tool_executor is not None else ()
    )
    client = DeepSeekClient(
        api_key=config.deepseek_api_key,
        model=config.deepseek_model,
        base_url=config.deepseek_base_url,
        timeout_s=45.0,
        max_attempts=3,
        logger=logger,
        tool_executor=tool_executor,
        tool_schemas=tool_schemas,
        max_tool_rounds=config.web_search_max_rounds,
    )
    chat = ChatService(
        client=client,
        memory=GroupMemory(
            config.max_history_rounds, config.expire_minutes
        ),
        prompt_builder=PromptBuilder(
            persona=load_persona(config),
            base_rules=load_system_prompt(),
            style_provider=lambda group: load_style_profile(
                config, group
            ),
            profile_store=profile_store,
            max_chars=config.prompt_max_chars,
            roster_provider=lambda group: render_roster(
                load_roster(config.roster_dir, group),
                profile_store.load(group).get("members", {}),
            ),
            chat_history_enabled=history_toolbox is not None,
            style_imitate_users=config.style_imitate_users,
            native_web_tools_enabled=native_web_tools_enabled,
            emoji_enabled=config.emoji_enabled,
            emoji_max_per_reply=config.emoji_max_per_reply,
        ),
        error_notice_in_group=config.error_notice_in_group,
        logger=logger,
        web_search_gate=(
            needs_web_search if web_toolbox is not None else None
        ),
        native_web_tools_enabled=native_web_tools_enabled,
        native_web_fallback_enabled=config.web_search_fallback_enabled,
        emoji_enabled=config.emoji_enabled,
        emoji_max_per_reply=config.emoji_max_per_reply,
        voice_enabled=config.voice_enabled,
    )
    local_memes = None
    if config.local_meme_enabled:
        local_memes = LocalMemeLibrary(
            config.local_meme_library_dir, logger=logger
        )
    image_search = None
    image_rule_gate = None
    if config.image_search_enabled:
        image_search_client = DeepSeekClient(
            api_key=config.deepseek_api_key,
            model=config.deepseek_model,
            base_url=config.deepseek_base_url,
            timeout_s=30.0,
            max_attempts=2,
            logger=logger,
        )
        image_search = ImageSearchService(
            config=config,
            logger=logger,
            vision_client=image_search_client,
        )
    if config.image_rules_enabled and (
        image_search is not None or local_memes is not None
    ):
        image_rule_gate = ImageRuleGate(
            rules=load_image_rules(
                config.image_rules_file, logger
            ),
            daily_limit=config.image_soft_daily_limit,
            cooldown_seconds=config.image_soft_cooldown_seconds,
            rule_cooldown_seconds=(
                config.image_soft_rule_cooldown_seconds
            ),
            local_probability=config.image_soft_local_probability,
            mood_triggers=load_mood_triggers(
                config.image_rules_file, logger
            ),
            state_path=config.image_rule_state_file,
            logger=logger,
        )
    image_intent = None
    if config.image_search_enabled or config.local_meme_enabled:

        def image_intent(text: str):
            return infer_image_request(text, client, logger=logger)

    quota = QuotaStore(
        path=config.quota_file,
        daily_limit=config.member_daily_limit,
        primary_users=config.primary_users,
        logger=logger,
    )
    refresh_chat = None
    switch_refresh = None
    if config.refresh_chat_on_stale:
        refresh_chat = scroll_chat_to_bottom

        def switch_refresh() -> None:
            switch_chat_and_back(
                config.refresh_fallback_chat,
                config.chat_pane_x_ratio,
                logger=logger,
            )

    focus_chat_cb = None
    if config.auto_focus_chat:
        auto_focus_target = config.auto_focus_chat

        def focus_chat_cb() -> bool:
            return focus_chat(
                auto_focus_target,
                config.chat_pane_x_ratio,
                logger=logger,
            )

    quote_resolver = QuoteResolver(
        QuoteResolverDeps(
            get_window=find_wechat_window,
            capture_window=lambda window: capture_window_image(
                window.window_id
            ),
            capture_screen=capture_full_screen,
            ocr=recognize,
            image_size=image_size,
            image_pixels=image_pixels,
            click=click_at,
            right_click=right_click_at,
            press_escape=press_escape,
            activate=activate_wechat,
            sleep=time.sleep,
            restore_bottom=scroll_chat_to_bottom,
            is_muted=is_muted_row,
            scroll_chat=scroll_chat_lines,
            read_clipboard=read_clipboard_text,
            list_window_ids=list_wechat_window_ids,
            find_viewer_window=lambda window, exclude_ids: find_viewer_window(
                window.window_id, exclude_ids=exclude_ids
            ),
            encode_image_data_url=encode_image_data_url,
            crop_image=crop_image,
            chat_pane_x_ratio=config.chat_pane_x_ratio,
            bot_nickname=config.bot_nickname,
            bot_nickname_aliases=config.bot_nickname_aliases,
            logger=logger,
        )
    )
    def known_sender_names(group: str) -> tuple[str, ...]:
        members = profile_store.load(group).get("members", {})
        return tuple([
            *config.primary_users,
            *(
                alias
                for names in config.member_aliases
                for alias in names
            ),
            config.bot_nickname,
            *config.bot_nickname_aliases,
            *members.keys(),
            *load_roster(config.roster_dir, group),
        ])

    def resolve_sender(group: str, sender: str) -> str:
        known = known_sender_names(group)
        resolved = canonical_sender(sender, known)
        return canonical_member_alias(
            resolved, config.member_aliases
        )

    deps = MonitorDeps(
        capture=lambda: capture_current_window(logger),
        ocr=build_ocr(config, logger),
        image_size=image_size,
        tracker=MessageTracker(
            mention_names=(
                config.bot_nickname,
                *config.bot_nickname_aliases,
            )
        ),
        chat=chat,
        sender=build_sender(config, logger),
        config=config,
        logger=logger,
        sleep=time.sleep,
        collector=collector,
        quota=quota,
        refresh_chat=refresh_chat,
        switch_chat_refresh=switch_refresh,
        focus_chat=focus_chat_cb,
        quote_resolver=quote_resolver,
        quote_row_checker=build_quote_row_checker,
        sender_resolver=resolve_sender,
        known_sender_names=known_sender_names,
        crop_image=crop_image,
        scale_image=upscale_image,
        image_search=image_search,
        local_memes=local_memes,
        image_rules=image_rule_gate,
        image_intent=image_intent,
        morning_greeting=morning_greeting,
        goodnight_greeting=goodnight_greeting,
    )
    monitor = Monitor(deps)
    scheduler = None
    if (
        config.learning_enabled
        and collector is not None
        and state is not None
    ):
        learning_client = DeepSeekClient(
            api_key=config.deepseek_api_key,
            model=config.deepseek_model,
            base_url=config.deepseek_base_url,
            timeout_s=20.0,
            max_attempts=3,
            logger=logger,
        )
        scheduler = LearningScheduler(
            ProfileLearner(
                learning_client,
                collector,
                state,
                profile_store,
                config,
                logger,
            ),
            StyleLearner(
                learning_client,
                collector,
                state,
                config,
                logger,
            ),
            group_provider=lambda: monitor.current_group,
            interval_s=config.learning_check_seconds,
            logger=logger,
            collector=collector,
            daily_hour=config.learning_daily_hour,
        )
    return monitor, scheduler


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
    auth = system_events_authorized()
    if auth is False:
        logger.warning(
            "System Events automation authorization missing; open "
            "System Settings > Privacy & Security > Automation and "
            "enable System Events for Python (GIF drag would prompt)"
        )
    monitor, scheduler = build_monitor(config, logger)
    if scheduler is not None:
        scheduler.start()
    try:
        monitor.run_forever()
    except KeyboardInterrupt:
        logger.info("wxbot stopping")
        return 0
    finally:
        if scheduler is not None:
            scheduler.stop()
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
