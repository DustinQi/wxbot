from __future__ import annotations

import copy
import json
import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.layout import normalize_sender, normalize_text
from core.learning_state import group_key


class ProfileStore:
    def __init__(
        self,
        profile_dir: str,
        max_facts: int,
        max_chars: int,
        clock: Callable[[], datetime] = datetime.now,
        logger=None,
    ) -> None:
        self._dir = Path(profile_dir)
        self._max_facts = max(1, max_facts)
        self._max_chars = max(1, max_chars)
        self._clock = clock
        self._logger = logger

    def _path(self, group: str) -> Path:
        return self._dir / f"{group_key(group)}.json"

    @staticmethod
    def _empty(group: str) -> dict[str, Any]:
        return {"group": group, "members": {}, "updated_at": None}

    def load(self, group: str) -> dict[str, Any]:
        path = self._path(group)
        if not path.exists():
            return self._empty(group)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("profile is not an object")
            members = data.get("members")
            if not isinstance(members, dict):
                raise ValueError("profile has no members object")
            cleaned: dict[str, Any] = {}
            for name, member in members.items():
                if not isinstance(member, dict):
                    continue
                if not isinstance(member.get("summary"), str):
                    member["summary"] = ""
                facts = member.get("facts")
                if not isinstance(facts, list):
                    member["facts"] = []
                else:
                    member["facts"] = [
                        fact
                        for fact in facts
                        if isinstance(fact, dict)
                    ]
                cleaned[str(name)] = member
            if len(cleaned) != len(members):
                if self._logger is not None:
                    self._logger.warning(
                        "dropping invalid profile members for %s", group
                    )
                data["members"] = cleaned
            return copy.deepcopy(data)
        except Exception as exc:  # noqa: BLE001 - recover any corrupt profile
            backup = path.with_name(
                f"{path.name}.corrupt-{int(self._clock().timestamp())}"
            )
            try:
                os.replace(path, backup)
            except OSError:
                pass
            if self._logger is not None:
                self._logger.warning(
                    "profile corrupt (%s); resetting", exc
                )
            return self._empty(group)

    def _write(self, group: str, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(group)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, path)

    @staticmethod
    def _find_member(
        members: dict[str, Any], name: str
    ) -> str | None:
        target = normalize_sender(name)
        for key in members:
            if normalize_sender(key) == target:
                return key
        return None

    @staticmethod
    def _fact_key(fact: dict[str, Any]) -> str:
        return normalize_text(str(fact.get("text", "")))

    def _trim(self, member: dict[str, Any]) -> None:
        facts = list(member.get("facts") or [])
        facts.sort(
            key=lambda fact: (
                fact.get("source") == "manual",
                float(fact.get("confidence", 0.0) or 0.0),
                str(fact.get("last_seen", "")),
            ),
            reverse=True,
        )
        facts = facts[: self._max_facts]

        kept: list[dict[str, Any]] = []
        total = len(str(member.get("summary", "")))
        for fact in facts:
            length = len(str(fact.get("text", "")))
            if total + length > self._max_chars:
                continue
            kept.append(fact)
            total += length
        member["facts"] = kept

    def merge(self, group: str, extracted: dict[str, Any]) -> dict[str, Any]:
        now = self._clock().isoformat()
        data = self.load(group)
        members = data.setdefault("members", {})
        incoming_members = (
            extracted.get("members")
            if isinstance(extracted, dict)
            else None
        )

        for name, incoming in (incoming_members or {}).items():
            if not isinstance(incoming, dict):
                continue
            display = str(name).strip()
            if not display:
                continue

            existing = self._find_member(members, display)
            if existing is None:
                existing = display
                members[existing] = {
                    "summary": "",
                    "facts": [],
                    "updated_at": now,
                }
            member = members[existing]

            summary = incoming.get("summary")
            summary_manual = bool(incoming.get("summary_manual"))
            if isinstance(summary, str) and summary.strip():
                if not member.get("summary_manual") or summary_manual:
                    member["summary"] = summary.strip()
            if summary_manual:
                member["summary_manual"] = True

            facts = member.setdefault("facts", [])
            by_key = {self._fact_key(fact): fact for fact in facts}
            for item in incoming.get("facts") or []:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text", "")).strip()
                fact_key = normalize_text(text)
                if not text or not fact_key:
                    continue
                try:
                    confidence = float(
                        item.get("confidence", 0.0) or 0.0
                    )
                except (TypeError, ValueError):
                    confidence = 0.0
                evidence = str(item.get("evidence", "")).strip()
                source = str(item.get("source", "chat")) or "chat"

                if fact_key in by_key:
                    fact = by_key[fact_key]
                    fact["last_seen"] = now
                    fact["confidence"] = max(
                        float(fact.get("confidence", 0.0) or 0.0),
                        confidence,
                    )
                    if fact.get("source") != "manual":
                        if evidence:
                            fact["evidence"] = evidence
                        if "source" in item:
                            fact["source"] = source
                        if "mention" in item:
                            fact["mention"] = bool(item["mention"])
                else:
                    fact = {
                        "text": text,
                        "evidence": evidence,
                        "confidence": confidence,
                        "first_seen": now,
                        "last_seen": now,
                    }
                    if "source" in item:
                        fact["source"] = source
                    if "mention" in item:
                        fact["mention"] = bool(item["mention"])
                    facts.append(fact)
                    by_key[fact_key] = fact

            member["updated_at"] = now
            self._trim(member)

        data["group"] = data.get("group") or group
        data["updated_at"] = now
        self._write(group, data)
        return copy.deepcopy(data)

    def _get_member(
        self, data: dict[str, Any], name: str
    ) -> tuple[str | None, dict[str, Any] | None]:
        members = data.get("members", {})
        key = self._find_member(members, name)
        if key is None:
            return None, None
        return key, members[key]

    def render_context(
        self, group: str, sender: str, max_facts: int = 20
    ) -> str:
        data = self.load(group)
        key, member = self._get_member(data, sender)
        if key is None or member is None:
            return ""
        summary = str(member.get("summary", "")).strip()
        header = key if not summary else f"{key}：{summary}"
        lines = [header]
        visible = [
            fact
            for fact in (member.get("facts") or [])
            if fact.get("mention") is not False
        ]
        for fact in visible[:max_facts]:
            text = str(fact.get("text", "")).strip()
            if text:
                lines.append(f"- {text}")
        return "\n".join(lines)

    def preferred_name(self, group: str, sender: str) -> str:
        """Return the alias that best matches the member's profile summary.

        Prefer an explicit "别名/称呼" fact that also appears in the summary
        (e.g. 7姐 for 1.5的小黄车).  This avoids using raw OCR nicknames or
        derived spellings.  Fall back to the stored member key, then sender.
        """
        data = self.load(group)
        key, member = self._get_member(data, sender)
        if key is None or member is None:
            return str(sender).strip()
        summary = str(member.get("summary") or "")
        aliases: list[str] = []
        for fact in member.get("facts") or []:
            text = str(fact.get("text") or "").strip()
            match = re.match(
                r"^(?:别名\s*[/／]\s*称呼|别名|称呼)\s*[:：]\s*(.*)$",
                text,
            )
            if not match:
                continue
            body = re.split(r"[。；;]", match.group(1), maxsplit=1)[0]
            for part in re.split(r"[、,，/／]", body):
                alias = re.sub(r"[（(].*?[)）]", "", part).strip()
                alias = alias.strip("「」『』\"“”")
                if alias and alias not in aliases:
                    aliases.append(alias)
        for alias in aliases:
            if alias in summary:
                return alias
        return key

    def roster(self, group: str, max_members: int = 12) -> str:
        data = self.load(group)
        lines: list[str] = []
        for name, member in list(data.get("members", {}).items())[
            :max_members
        ]:
            summary = str(member.get("summary", "")).strip()
            if not summary:
                facts = member.get("facts") or []
                if facts:
                    summary = str(facts[0].get("text", "")).strip()
            lines.append(f"{name}：{summary}" if summary else name)
        return "\n".join(lines)

    def reset(self, group: str) -> None:
        try:
            self._path(group).unlink()
        except FileNotFoundError:
            pass


def parse_profile_seed(text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_bullet: dict[str, str] | None = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("## "):
            heading = line[3:].strip()
            name = re.split(r"[（(]", heading, maxsplit=1)[0].strip()
            current = {"name": name, "bullets": []}
            sections.append(current)
            current_bullet = None
            continue
        if current is None:
            continue
        if line.startswith("- "):
            current_bullet = {"raw": line[2:].strip()}
            current["bullets"].append(current_bullet)
        elif line.startswith("  ") and line.strip() and current_bullet:
            current_bullet["raw"] += line.strip()

    entries: list[dict[str, Any]] = []
    for section in sections:
        name = str(section["name"]).strip()
        if not name:
            continue
        entry: dict[str, Any] = {
            "name": name,
            "summary": "",
            "summary_manual": True,
            "facts": [],
        }
        for bullet in section["bullets"]:
            raw = bullet["raw"]
            label, sep, content = raw.partition("：")
            if not sep:
                label, sep, content = raw.partition(":")
            label = label.strip() if sep else ""
            content = content.strip() if sep else raw.strip()
            if label == "群名册摘要":
                entry["summary"] = content
                continue
            if label == "待学习":
                continue
            if "待确认" in raw:
                continue
            fact_text = f"{label}：{content}" if label else content
            entry["facts"].append(
                {
                    "text": fact_text,
                    "evidence": "用户口述",
                    "confidence": 1.0,
                    "source": "manual",
                    "mention": "仅背景" not in raw,
                }
            )
        entries.append(entry)
    return entries
