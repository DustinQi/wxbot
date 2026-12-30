from __future__ import annotations

import json
import logging
import os
import random
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from core.image_search import ImageRequest


@dataclass(frozen=True)
class ImageRule:
    rule_id: str
    keywords: tuple[str, ...]
    query: str
    probability: float
    description: str = ""


@dataclass(frozen=True)
class ImageRuleCandidate:
    rule_id: str
    query: str
    probability: float
    tag: str = ""


@dataclass(frozen=True)
class MoodTrigger:
    tag: str
    keywords: tuple[str, ...]


DEFAULT_IMAGE_RULES: tuple[ImageRule, ...] = (
    ImageRule(
        rule_id="defend",
        keywords=("反驳", "怼回去", "怼他", "回怼", "骂回去", "反击"),
        query="无语 回怼 表情包",
        probability=0.35,
        description="被骂或被要求反驳、怼回去时，偶尔回一张回怼图",
    ),
    ImageRule(
        rule_id="showbiz",
        keywords=("节目效果", "整活", "整个活", "整点活", "斗图"),
        query="搞笑 整活 表情包",
        probability=0.35,
        description="要求来点节目效果或整活时，偶尔回一张搞笑图",
    ),
    ImageRule(
        rule_id="laugh",
        keywords=("笑死", "笑不活", "绷不住", "笑喷", "蚌埠住"),
        query="笑死 表情包",
        probability=0.1,
        description="聊天里出现笑死、绷不住等情绪词时，偶尔回一张笑哭图",
    ),
    ImageRule(
        rule_id="speechless",
        keywords=("无语", "服了", "裂开"),
        query="无语 表情包",
        probability=0.1,
        description="聊天里出现无语、服了、裂开等情绪词时，偶尔回一张无语图",
    ),
)


def _rule_from_dict(item: Any) -> ImageRule | None:
    if not isinstance(item, dict):
        return None
    rule_id = str(item.get("id") or "").strip()
    keywords = item.get("keywords")
    query = str(item.get("query") or "").strip()
    if not rule_id or not query or not isinstance(keywords, list):
        return None
    cleaned_keywords = tuple(
        str(keyword).strip()
        for keyword in keywords
        if str(keyword).strip()
    )
    if not cleaned_keywords:
        return None
    try:
        probability = float(item.get("probability"))
    except (TypeError, ValueError):
        return None
    if not 0 <= probability <= 1:
        return None
    return ImageRule(
        rule_id=rule_id,
        keywords=cleaned_keywords,
        query=query,
        probability=probability,
        description=str(item.get("description") or "").strip(),
    )


def load_image_rules(
    path: str | Path,
    logger: logging.Logger | None = None,
) -> list[ImageRule]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        raw_rules = data.get("rules") if isinstance(data, dict) else None
        if not isinstance(raw_rules, list):
            raise ValueError("rules 不是数组")
        rules: list[ImageRule] = []
        seen: set[str] = set()
        for item in raw_rules:
            rule = _rule_from_dict(item)
            if rule is None or rule.rule_id in seen:
                continue
            seen.add(rule.rule_id)
            rules.append(rule)
        if not rules:
            raise ValueError("没有有效规则")
        return rules
    except Exception as exc:  # noqa: BLE001 - fall back to built-ins
        if logger is not None:
            logger.warning(
                "image rules file unavailable (%s); using defaults", exc
            )
        return list(DEFAULT_IMAGE_RULES)


def load_mood_triggers(
    path: str | Path,
    logger: logging.Logger | None = None,
) -> list[MoodTrigger]:
    """Read the optional tag-based mood trigger list from image_rules.json."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        raw_triggers = (
            data.get("mood_triggers") if isinstance(data, dict) else None
        )
        if not isinstance(raw_triggers, list):
            raise ValueError("mood_triggers 不是数组")
        triggers: list[MoodTrigger] = []
        seen_tags: set[str] = set()
        for item in raw_triggers:
            if not isinstance(item, dict):
                continue
            tag = str(item.get("tag") or "").strip().casefold()
            raw_keywords = item.get("keywords")
            if (
                not tag
                or tag in seen_tags
                or not isinstance(raw_keywords, list)
            ):
                continue
            keywords = tuple(
                dict.fromkeys(
                    str(keyword).strip()
                    for keyword in raw_keywords
                    if str(keyword).strip()
                )
            )
            if not keywords:
                continue
            seen_tags.add(tag)
            triggers.append(
                MoodTrigger(tag=tag, keywords=keywords)
            )
        if not triggers:
            raise ValueError("没有有效 mood_triggers")
        return triggers
    except Exception as exc:  # noqa: BLE001 - optional fallback disabled
        if logger is not None:
            logger.warning(
                "image mood triggers unavailable (%s); disabled", exc
            )
        return []


_NEGATION_RE = re.compile(
    r"(?:别|不要|不用|不想|不许|不准|没必要)(?:再|去|急着|老是|总是)?\s*$"
)
_MOOD_NEGATION_RE = re.compile(
    r"(?:不|没|没有|别|不要|不用|不想|不许|不准|没必要)"
    r"(?:再|去|急着|老是|总是)?\s*$"
)


def _matches_unnegated(
    text: str,
    keyword: str,
    negation_re: re.Pattern[str] = _NEGATION_RE,
) -> bool:
    start = 0
    while True:
        position = text.find(keyword, start)
        if position < 0:
            return False
        before = text[max(0, position - 5) : position]
        if not negation_re.search(before):
            return True
        start = position + len(keyword)


def _match_rule(text: str, rules: list[ImageRule]) -> ImageRule | None:
    for rule in rules:
        if any(
            _matches_unnegated(text, keyword)
            for keyword in rule.keywords
        ):
            return rule
    return None


def _match_mood(
    text: str, triggers: list[MoodTrigger]
) -> MoodTrigger | None:
    for trigger in triggers:
        if any(
            _matches_unnegated(text, keyword, _MOOD_NEGATION_RE)
            for keyword in trigger.keywords
        ):
            return trigger
    return None


class ImageRuleGate:
    def __init__(
        self,
        *,
        rules: list[ImageRule],
        daily_limit: int,
        cooldown_seconds: float,
        rule_cooldown_seconds: float,
        local_probability: float = 0.2,
        mood_triggers: list[MoodTrigger] | None = None,
        state_path: str | Path,
        logger: logging.Logger,
        clock: Callable[[], datetime] = datetime.now,
        rng: Any | None = None,
    ) -> None:
        self._rules = list(rules)
        self._daily_limit = max(0, int(daily_limit))
        self._cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._rule_cooldown_seconds = max(
            0.0, float(rule_cooldown_seconds)
        )
        self._local_probability = min(
            1.0, max(0.0, float(local_probability))
        )
        self._mood_triggers = list(mood_triggers or [])
        self._state_path = Path(state_path)
        self._logger = logger
        self._clock = clock
        self._rng = rng or random.Random()
        self._state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        try:
            data = json.loads(
                self._state_path.read_text(encoding="utf-8")
            )
            if isinstance(data, dict) and isinstance(
                data.get("groups"), dict
            ):
                groups = {
                    str(group): entry
                    for group, entry in data["groups"].items()
                    if isinstance(entry, dict)
                }
                return {"version": 1, "groups": groups}
        except FileNotFoundError:
            pass
        except Exception as exc:  # noqa: BLE001 - recover corrupt state
            self._logger.warning(
                "image rule state unreadable; resetting: %s", exc
            )
        return {"version": 1, "groups": {}}

    def _write_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_name(
            f"{self._state_path.name}.tmp"
        )
        tmp.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._state_path)

    def _group(self, group: str) -> dict[str, Any]:
        groups = self._state.setdefault("groups", {})
        return groups.setdefault(group, {})

    @staticmethod
    def _seconds_since(
        now: datetime, value: Any
    ) -> float | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            previous = datetime.fromisoformat(value)
        except ValueError:
            return None
        return (now - previous).total_seconds()

    def consider(
        self,
        group: str,
        text: str,
        *,
        now: datetime | None = None,
    ) -> ImageRuleCandidate | None:
        rule = _match_rule(text, self._rules)
        if rule is None:
            return None
        when = now or self._clock()
        entry = self._group(group)
        since = self._seconds_since(
            when, entry.get("last_soft_sent_at")
        )
        if since is not None and since < self._cooldown_seconds:
            self._logger.info(
                "image rule skip id=%s reason=group_cooldown "
                "remaining=%.0fs",
                rule.rule_id,
                self._cooldown_seconds - since,
            )
            return None
        today = when.date().isoformat()
        count = (
            int(entry.get("soft_sent_count") or 0)
            if entry.get("soft_sent_date") == today
            else 0
        )
        if count >= self._daily_limit:
            self._logger.info(
                "image rule skip id=%s reason=daily_limit count=%d/%d",
                rule.rule_id,
                count,
                self._daily_limit,
            )
            return None
        rule_since = self._seconds_since(
            when,
            (entry.get("rule_last_sent") or {}).get(rule.rule_id),
        )
        if (
            rule_since is not None
            and rule_since < self._rule_cooldown_seconds
        ):
            self._logger.info(
                "image rule skip id=%s reason=rule_cooldown "
                "remaining=%.0fs",
                rule.rule_id,
                self._rule_cooldown_seconds - rule_since,
            )
            return None
        if self._rng.random() >= rule.probability:
            self._logger.info(
                "image rule skip id=%s reason=probability p=%.2f",
                rule.rule_id,
                rule.probability,
            )
            return None
        return ImageRuleCandidate(
            rule_id=rule.rule_id,
            query=rule.query,
            probability=rule.probability,
        )

    def consider_local(self, text: str) -> ImageRuleCandidate | None:
        """20%-style local-only roll: no cooldown, quota, or rule limits."""
        rule = _match_rule(text, self._rules)
        if rule is None:
            mood = _match_mood(text, self._mood_triggers)
            if mood is None:
                return None
            if self._rng.random() >= self._local_probability:
                self._logger.info(
                    "local image mood skip tag=%s reason=probability "
                    "p=%.2f",
                    mood.tag,
                    self._local_probability,
                )
                return None
            return ImageRuleCandidate(
                rule_id=f"mood_{mood.tag}",
                query="",
                probability=self._local_probability,
                tag=mood.tag,
            )
        if self._rng.random() >= self._local_probability:
            self._logger.info(
                "local image rule skip id=%s reason=probability p=%.2f",
                rule.rule_id,
                self._local_probability,
            )
            return None
        return ImageRuleCandidate(
            rule_id=rule.rule_id,
            query=rule.query,
            probability=self._local_probability,
        )

    def mark_sent(
        self,
        group: str,
        rule_id: str,
        *,
        now: datetime | None = None,
    ) -> None:
        when = now or self._clock()
        entry = self._group(group)
        today = when.date().isoformat()
        count = int(entry.get("soft_sent_count") or 0)
        if entry.get("soft_sent_date") != today:
            count = 0
        entry["last_soft_sent_at"] = when.isoformat()
        entry["soft_sent_date"] = today
        entry["soft_sent_count"] = count + 1
        rule_last_sent = entry.setdefault("rule_last_sent", {})
        if isinstance(rule_last_sent, dict):
            rule_last_sent[rule_id] = when.isoformat()
        try:
            self._write_state()
        except Exception:  # noqa: BLE001 - the image was still sent
            self._logger.exception("image rule state write failed")
        self._logger.info(
            "image rule sent id=%s count=%d/%d",
            rule_id,
            count + 1,
            self._daily_limit,
        )

    def request_for(self, candidate: ImageRuleCandidate) -> ImageRequest:
        return ImageRequest(
            query=candidate.query,
            sticker=False,
            original=candidate.query,
        )
