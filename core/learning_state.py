from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.layout import normalize_group_name

_SAFE_CHARS_RE = re.compile(r"[^\w一-鿿-]+")


def group_key(group: str) -> str:
    normalized = normalize_group_name(group) or "group"
    safe = _SAFE_CHARS_RE.sub("_", normalized)[:40].strip("_") or "group"
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:6]
    return f"{safe}-{digest}"


class LearningState:
    def __init__(
        self,
        path: str,
        clock: Callable[[], datetime] = datetime.now,
        logger=None,
    ) -> None:
        self._path = Path(path)
        self._clock = clock
        self._logger = logger
        self._data = self._load()

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {"version": 1, "groups": {}}

    def _load(self) -> dict[str, Any]:
        if not self._path.exists():
            return self._empty()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("state is not an object")
            groups = data.get("groups")
            if not isinstance(groups, dict):
                raise ValueError("state has no groups object")
            invalid = [
                key for key, entry in groups.items()
                if not isinstance(entry, dict)
            ]
            if invalid:
                for key in invalid:
                    groups.pop(key, None)
                if self._logger is not None:
                    self._logger.warning(
                        "dropping invalid learning state entries: %s",
                        invalid,
                    )
            return data
        except Exception as exc:  # noqa: BLE001 - recover any corrupt state
            backup = self._path.with_name(
                f"{self._path.name}.corrupt-{int(self._clock().timestamp())}"
            )
            try:
                os.replace(self._path, backup)
            except OSError:
                pass
            if self._logger is not None:
                self._logger.warning(
                    "learning state corrupt (%s); resetting", exc
                )
            return self._empty()

    def _write(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(f"{self._path.name}.tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)

    def get_group(self, group: str) -> dict[str, Any]:
        entry = self._data["groups"].get(group_key(group), {})
        return dict(entry)

    def update_group(self, group: str, **fields: Any) -> dict[str, Any]:
        key = group_key(group)
        entry = self._data["groups"].setdefault(key, {"group": group})
        entry.update(fields)
        entry["group"] = group
        self._write()
        return dict(entry)

    def clear_group(self, group: str) -> None:
        self._data["groups"].pop(group_key(group), None)
        self._write()

    def all_groups(self) -> dict[str, dict[str, Any]]:
        groups: dict[str, dict[str, Any]] = {}
        for entry in self._data.get("groups", {}).values():
            group = entry.get("group")
            if isinstance(group, str) and group:
                groups[group] = dict(entry)
        return groups

    def clear_all(self) -> None:
        self._data = self._empty()
        self._write()
