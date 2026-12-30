from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from bridge.layout import (
    is_mentionable_sender,
    normalize_text,
    strip_bot_mentions,
)
from config import Config
from core.chat import ChatService
from core.collector import ChatCollector
from core.image_search import ImageRequest, parse_image_request
from core.quota import QUOTA_NOTICE, QuotaStore
from core.split import split_reply
from core.voice import (
    VoiceStyle,
    parse_voice_style,
    synthesize_voice,
)
from transport.base import Message, Transport

EMPTY_MENTION_PROMPT = (
    "（只@了你，没说想干嘛；主动问一下我想干嘛，"
    "简短一句，用你平时的语言风格）"
)
IMAGE_SEARCH_FAILED_NOTICE = "搜图没搜到合适的，换个说法再叫我。"


@dataclass(frozen=True)
class PendingMessage:
    message: Message
    text: str


class BotRuntime:
    def __init__(
        self,
        *,
        transport: Transport,
        chat: ChatService,
        config: Config,
        logger: logging.Logger,
        collector: ChatCollector | None = None,
        quota: QuotaStore | None = None,
        image_search: object | None = None,
        local_memes: object | None = None,
        image_rules: object | None = None,
        image_intent: Callable[[str], ImageRequest | None] | None = None,
        morning_greeting: object | None = None,
        goodnight_greeting: object | None = None,
    ) -> None:
        self._transport = transport
        self._chat = chat
        self._config = config
        self._logger = logger
        self._collector = collector
        self._quota = quota
        self._image_search = image_search
        self._local_memes = local_memes
        self._image_rules = image_rules
        self._image_intent = image_intent
        self._morning_greeting = morning_greeting
        self._goodnight_greeting = goodnight_greeting
        self._pending: deque[PendingMessage] = deque()

    @property
    def current_group(self) -> str | None:
        return self._transport.active_group

    def _send_with_quote(self, message: Message, text: str) -> bool:
        config = self._config
        if config.quote_mode == "native":
            if message.msg_ref is not None:
                return self._transport.send_quote(
                    message.group, message.msg_ref, text
                )
            sender = message.sender.strip()
            if config.quote_fallback_mention and is_mentionable_sender(
                sender
            ):
                text = f"@{sender} {text}"
        elif config.quote_mode == "text":
            sender = message.sender.strip()
            if is_mentionable_sender(sender):
                text = f"@{sender} {text}"
        return self._transport.send_text(message.group, text)

    def _ingest(self, messages: list[Message]) -> None:
        config = self._config
        for message in messages:
            if self._collector is not None:
                try:
                    self._collector.append(
                        message.group, message.sender, message.text
                    )
                except Exception:
                    self._logger.exception(
                        "chat collector failed; continuing without collecting"
                    )
            if config.log_message_text:
                self._logger.info(
                    "new message from %s: %s",
                    message.sender,
                    message.text[:200],
                )
            else:
                self._logger.info(
                    "new message from %s: %d chars",
                    message.sender,
                    len(message.text),
                )
            if message.quote is not None:
                self._logger.info(
                    "message quote kind=%s sender=%s chars=%d image=%s",
                    message.quote.kind,
                    message.quote.sender,
                    len(message.quote.text),
                    bool(message.quote.image_data_url),
                )
            if self._morning_greeting is not None:
                self._maybe_send_morning_greeting(message)
            if self._goodnight_greeting is not None:
                self._maybe_send_goodnight_greeting(message)
            if not message.is_at_me:
                continue
            cleaned = strip_bot_mentions(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            )
            if not normalize_text(cleaned) and message.quote is None:
                self._logger.info(
                    "empty mention from %s; asking intent",
                    message.sender,
                )
                cleaned = EMPTY_MENTION_PROMPT
            if self._quota is not None:
                decision = self._quota.check_and_consume(
                    message.group, message.sender
                )
                if not decision.allowed:
                    if (
                        decision.send_notice
                        and config.quota_notice_enabled
                    ):
                        try:
                            sent = self._send_with_quote(
                                message, QUOTA_NOTICE
                            )
                            self._logger.info(
                                "quota notice group=%s sender=%s ok=%s",
                                message.group,
                                message.sender,
                                sent,
                            )
                        except Exception:
                            self._logger.exception(
                                "failed to send quota notice"
                            )
                    else:
                        self._logger.info(
                            "quota exceeded group=%s sender=%s used=%d/%d",
                            message.group,
                            message.sender,
                            decision.used,
                            decision.limit,
                        )
                    continue
            if len(self._pending) >= config.max_pending_messages:
                self._logger.warning("pending queue full; dropping message")
                continue
            self._pending.append(PendingMessage(message, cleaned))

    def _try_send_voice(
        self,
        message: Message,
        voice_text: str,
        voice_style: VoiceStyle | None = None,
    ) -> bool:
        config = self._config
        style = voice_style or VoiceStyle()
        try:
            audio = synthesize_voice(
                voice_text,
                api_key=config.deepseek_api_key,
                base_url=config.deepseek_base_url,
                voice=config.voice_tts_voice,
                max_seconds=config.voice_max_seconds,
                max_chars=config.voice_max_chars,
                timeout_s=config.voice_tts_timeout_seconds,
                gain_db=config.voice_gain_db,
                voice_style=style,
            )
        except Exception as exc:  # noqa: BLE001 - fall back to text
            self._logger.warning(
                "voice synthesis failed; falling back to text: %s", exc
            )
            return False

        try:
            send_voice = getattr(self._transport, "send_voice", None)
            if send_voice is None:
                self._logger.warning(
                    "transport has no voice support; falling back to text"
                )
                return False
            ok = bool(send_voice(message.group, str(audio.path)))
        except Exception as exc:  # noqa: BLE001 - fall back to text
            self._logger.warning(
                "voice send failed; falling back to text: %s", exc
            )
            return False
        finally:
            audio.path.unlink(missing_ok=True)

        if ok:
            self._logger.info(
                "voice sent group=%s voice=%s pitch=%+.2f speed=%.2f "
                "chars=%d seconds=%.2f",
                message.group,
                style.voice_id or "default",
                style.pitch_semitones,
                style.speed,
                len(audio.text),
                audio.seconds,
            )
            return True
        self._logger.warning("voice send returned false; falling back to text")
        return False

    def _try_send_local_image(
        self,
        message: Message,
        request: ImageRequest,
        *,
        tag: str = "",
    ) -> bool:
        library = self._local_memes
        if library is None:
            return False
        try:
            if tag:
                hit = library.pick(request.query, tag=tag)
            else:
                hit = library.pick(request.query)
        except Exception:
            self._logger.exception(
                "local meme lookup failed; falling back to online search"
            )
            return False
        if hit is None:
            self._logger.info(
                "local meme miss group=%s query=%s",
                message.group,
                request.query,
            )
            return False
        try:
            send_image = getattr(self._transport, "send_image", None)
            if send_image is None:
                self._logger.warning(
                    "transport has no image support; fallback to text"
                )
                return False
            ok = bool(send_image(message.group, str(hit.path)))
        except Exception:
            self._logger.exception(
                "local meme send failed; falling back to online search"
            )
            return False
        if ok:
            self._logger.info(
                "local meme sent group=%s pack=%s tag=%s caption=%s",
                message.group,
                hit.pack_id or "?",
                hit.tag or "?",
                hit.caption[:80],
            )
        else:
            self._logger.warning(
                "local meme send returned false; "
                "falling back to online search"
            )
        return ok

    def _try_send_image(
        self, message: Message, request: ImageRequest
    ) -> bool:
        if self._try_send_local_image(message, request):
            return True
        return self._try_send_online_image(message, request)

    def _try_send_online_image(
        self, message: Message, request: ImageRequest
    ) -> bool:
        service = self._image_search
        if service is None:
            return False
        prepared = None
        try:
            prepared = service.prepare(request)
            if prepared is None:
                self._logger.info(
                    "image search found no selected image query=%s",
                    request.search_query,
                )
                return False
            send_image = getattr(self._transport, "send_image", None)
            if send_image is None:
                self._logger.warning(
                    "transport has no image support; fallback to text"
                )
                return False
            ok = bool(
                send_image(message.group, str(prepared.path))
            )
            if ok:
                self._logger.info(
                    "image sent group=%s provider=%s title=%s",
                    message.group,
                    prepared.candidate.provider or "?",
                    prepared.candidate.title[:80],
                )
            else:
                self._logger.warning(
                    "image send returned false; fallback to text"
                )
            return ok
        except Exception:
            self._logger.exception(
                "image reply failed; fallback to text"
            )
            return False
        finally:
            if prepared is not None:
                prepared.cleanup()

    def tick(self) -> None:
        config = self._config
        batch = self._transport.poll()
        if batch is None:
            return
        self._ingest(batch)

        while self._pending:
            pending = self._pending.popleft()
            message = pending.message
            started = time.monotonic()
            also_reply_text = False
            image_request = parse_image_request(pending.text)
            if (
                image_request is None
                and self._image_intent is not None
                and (
                    self._image_search is not None
                    or self._local_memes is not None
                )
            ):
                try:
                    image_request = self._image_intent(pending.text)
                except Exception:
                    self._logger.exception(
                        "image intent detection failed"
                    )
                    image_request = None
            if (
                image_request is not None
                and (
                    self._image_search is not None
                    or self._local_memes is not None
                )
            ):
                sent_image = self._try_send_image(
                    message, image_request
                )
                if not sent_image:
                    sent_fallback = self._send_with_quote(
                        message, IMAGE_SEARCH_FAILED_NOTICE
                    )
                    self._logger.info(
                        "image search fallback group=%s sender=%s "
                        "query=%s ok=%s",
                        message.group,
                        message.sender,
                        image_request.search_query,
                        sent_fallback,
                    )
                self._logger.info(
                    "image reply group=%s sender=%s query=%s "
                    "elapsed=%.2fs",
                    message.group,
                    message.sender,
                    image_request.search_query,
                    time.monotonic() - started,
                )
                also_reply_text = bool(
                    getattr(image_request, "also_text", False)
                )
                batch = self._transport.poll()
                if batch is not None:
                    self._ingest(batch)
                if also_reply_text:
                    self._logger.info(
                        "image request also asks for text; "
                        "replying text too"
                    )
                else:
                    continue
            if (
                not also_reply_text
                and self._image_rules is not None
                and (
                    self._image_search is not None
                    or self._local_memes is not None
                )
            ):
                if self._local_memes is not None:
                    local_candidate = self._image_rules.consider_local(
                        pending.text
                    )
                    if local_candidate is not None:
                        local_request = ImageRequest(
                            query=local_candidate.query,
                            sticker=False,
                            original=pending.text,
                        )
                        if self._try_send_local_image(
                            message,
                            local_request,
                            tag=local_candidate.tag,
                        ):
                            self._logger.info(
                                "image rule local sent group=%s id=%s "
                                "query=%s tag=%s elapsed=%.2fs",
                                message.group,
                                local_candidate.rule_id,
                                local_candidate.query,
                                local_candidate.tag,
                                time.monotonic() - started,
                            )
                            batch = self._transport.poll()
                            if batch is not None:
                                self._ingest(batch)
                            continue
                        self._logger.info(
                            "image rule local produced no image; "
                            "trying online gate id=%s",
                            local_candidate.rule_id,
                        )
                candidate = self._image_rules.consider(
                    message.group, pending.text
                )
                if candidate is not None:
                    soft_request = ImageRequest(
                        query=candidate.query,
                        sticker=False,
                        original=pending.text,
                    )
                    if self._try_send_online_image(
                        message, soft_request
                    ):
                        self._image_rules.mark_sent(
                            message.group, candidate.rule_id
                        )
                        self._logger.info(
                            "image rule sent group=%s id=%s "
                            "query=%s elapsed=%.2fs",
                            message.group,
                            candidate.rule_id,
                            candidate.query,
                            time.monotonic() - started,
                        )
                        batch = self._transport.poll()
                        if batch is not None:
                            self._ingest(batch)
                        continue
                    self._logger.info(
                        "image rule produced no image; "
                        "falling through to text reply id=%s",
                        candidate.rule_id,
                    )
            if message.quote is not None:
                result = self._chat.handle_group_message(
                    message.group,
                    message.sender,
                    pending.text,
                    quote=message.quote,
                )
            else:
                result = self._chat.handle_group_message(
                    message.group, message.sender, pending.text
                )
            elapsed = time.monotonic() - started
            quote_kind = (
                message.quote.kind
                if message.quote is not None
                else "none"
            )
            self._logger.info(
                "chat group=%s sender=%s elapsed=%.2fs reply_chars=%d "
                "error=%s quote=%s",
                message.group,
                message.sender,
                elapsed,
                len(result.reply) if result.reply else 0,
                result.error,
                quote_kind,
            )
            if result.error:
                self._logger.error("chat error: %s", result.error)
            voice_style = parse_voice_style(pending.text) or VoiceStyle()
            if result.voice_text and self._try_send_voice(
                message, result.voice_text, voice_style
            ):
                batch = self._transport.poll()
                if batch is not None:
                    self._ingest(batch)
                continue
            if not result.reply:
                continue

            chunks = split_reply(result.reply, config.max_reply_chars)
            self._logger.info("reply chunks=%d", len(chunks))
            for index, chunk in enumerate(chunks, start=1):
                # Read the current pane without triggering scroll/switch
                # refreshes: a refresh immediately before sending can race
                # the input/quote state and lose the already-generated reply.
                batch = self._transport.poll(allow_refresh=False)
                if batch is None:
                    self._logger.warning(
                        "group no longer whitelisted; aborting send"
                    )
                    return
                self._ingest(batch)
                if index == 1:
                    ok = self._send_with_quote(message, chunk)
                else:
                    ok = self._transport.send_text(
                        message.group, chunk
                    )
                self._logger.info(
                    "send chunk=%d/%d ok=%s",
                    index,
                    len(chunks),
                    ok,
                )
                if not ok:
                    self._logger.error("failed to send reply chunk")
                    break
                batch = self._transport.poll()
                if batch is not None:
                    self._ingest(batch)

    def _maybe_send_morning_greeting(
        self, message: Message
    ) -> None:
        try:
            greeting = self._morning_greeting.consider(message)
            if greeting is None:
                return
            sent = self._send_with_quote(message, greeting.text)
            self._morning_greeting.record_result(greeting, sent)
            self._logger.info(
                "morning greeting group=%s sender=%s recipient=%s "
                "holiday=%s sent=%s",
                greeting.group,
                greeting.sender,
                greeting.recipient,
                greeting.holiday or "-",
                sent,
            )
        except Exception:
            self._logger.exception("morning greeting failed")

    def _maybe_send_goodnight_greeting(
        self, message: Message
    ) -> None:
        try:
            greeting = self._goodnight_greeting.consider(message)
            if greeting is None:
                return
            sent = self._send_with_quote(message, greeting.text)
            self._goodnight_greeting.record_result(greeting, sent)
            self._logger.info(
                "goodnight greeting group=%s sender=%s recipient=%s "
                "sent=%s",
                greeting.group,
                greeting.sender,
                greeting.recipient,
                sent,
            )
        except Exception:
            self._logger.exception("goodnight greeting failed")

    def run_forever(self, sleep: Callable[[float], None]) -> None:
        delays = (1.0, 2.0, 5.0, 10.0, 30.0)
        failure_index = 0

        while True:
            try:
                self.tick()
                failure_index = 0
            except Exception:
                self._logger.exception("monitor tick failed")
                sleep(delays[min(failure_index, len(delays) - 1)])
                failure_index += 1
                continue
            sleep(self._config.poll_interval_seconds)
