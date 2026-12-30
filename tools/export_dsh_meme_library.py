#!/usr/bin/env python3
"""Export enabled dsh-meme packs into a wxbot-readable snapshot.

Run this on the machine that owns the DSH profile (it reads the plugin's
installed SQLite metadata).  The destination is a normal directory; copy it
to the wxbot guest's runtime/meme_library (or point LOCAL_MEME_LIBRARY_DIR
at it).
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _default_plugin_dir(dsh_home: Path) -> Path:
    return dsh_home / "profiles" / "desktop" / "node_modules" / "dsh-meme"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _pack_dirs(
    dsh_home: Path, plugin_dir: Path, settings: dict[str, Any]
) -> dict[str, Path]:
    packs: dict[str, Path] = {}
    roots = [plugin_dir / "memes"]
    configured = str(settings.get("packsDir") or "").strip()
    roots.append(
        Path(configured).expanduser()
        if configured
        else dsh_home / "meme-packs"
    )
    for root in roots:
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if (child / "index.db").is_file():
                packs[child.name] = child
    # A custom active pack can live outside the scan directories.
    active_root = str(settings.get("memeRoot") or "").strip()
    if active_root:
        active = Path(active_root).expanduser()
        if (active / "index.db").is_file():
            packs.setdefault(active.name, active)
    return packs


def _enabled_ids(settings: dict[str, Any]) -> list[str]:
    enabled = settings.get("enabledPacks")
    if isinstance(enabled, list):
        return [
            str(item).strip()
            for item in enabled
            if str(item).strip()
        ]
    active = str(settings.get("packId") or "").strip()
    return [active] if active else []


def export_library(
    dsh_home: Path,
    plugin_dir: Path,
    output_dir: Path,
    *,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Copy enabled packs and write output_dir/library.json."""
    logger = logger or logging.getLogger(__name__)
    settings = _read_json(dsh_home / "dsh-expression.json")
    if not settings:
        raise FileNotFoundError(
            f"dsh-meme settings not found: {dsh_home / 'dsh-expression.json'}"
        )
    available = _pack_dirs(dsh_home, plugin_dir, settings)
    enabled = _enabled_ids(settings)
    if not enabled:
        raise RuntimeError("dsh-meme settings has no enabledPacks")
    missing = [pack_id for pack_id in enabled if pack_id not in available]
    for pack_id in missing:
        logger.warning("enabled dsh-meme pack not found: %s", pack_id)

    output_dir.mkdir(parents=True, exist_ok=True)
    pack_rows: list[dict[str, Any]] = []
    meme_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for pack_id in enabled:
        if pack_id in seen_ids or pack_id not in available:
            continue
        seen_ids.add(pack_id)
        pack_dir = available[pack_id]
        manifest = _read_json(pack_dir / "manifest.json")
        pack_name = str(manifest.get("name") or pack_id)
        pack_rows.append(
            {
                "id": pack_id,
                "name": pack_name,
                "version": str(manifest.get("version") or ""),
                "license": str(manifest.get("license") or ""),
            }
        )
        con = sqlite3.connect(str(pack_dir / "index.db"))
        try:
            rows = con.execute(
                "select path, tag, caption, keywords, file_name "
                "from memes order by path"
            ).fetchall()
        finally:
            con.close()
        for relative, tag, caption, keywords, file_name in rows:
            source = (pack_dir / str(relative)).resolve()
            try:
                source.relative_to(pack_dir.resolve())
            except ValueError as exc:
                raise RuntimeError(
                    f"meme path escapes pack: {pack_id}: {relative}"
                ) from exc
            if not source.is_file():
                raise FileNotFoundError(str(source))
            destination = (
                output_dir / "files" / pack_id / str(relative)
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            meme_rows.append(
                {
                    "path": str(destination.relative_to(output_dir)),
                    "pack_id": pack_id,
                    "pack_name": pack_name,
                    "tag": str(tag or ""),
                    "caption": str(caption or ""),
                    "keywords": str(keywords or ""),
                    "file_name": str(file_name or source.name),
                }
            )
            logger.info(
                "exported meme pack=%s path=%s", pack_id, relative
            )

    payload = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
        "source": "dsh-meme",
        "packs": pack_rows,
        "memes": meme_rows,
    }
    (output_dir / "library.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    logger.info(
        "exported %d memes from %d packs to %s",
        len(meme_rows),
        len(pack_rows),
        output_dir,
    )
    return {
        "packs": len(pack_rows),
        "memes": len(meme_rows),
        "output": str(output_dir),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsh-home",
        default=str(Path.home() / ".dsh"),
        help="DSH home containing dsh-expression.json and meme-packs/",
    )
    parser.add_argument(
        "--plugin-dir",
        default=None,
        help="installed dsh-meme package directory",
    )
    parser.add_argument(
        "--output",
        default="runtime/meme_library",
        help="snapshot output directory (default runtime/meme_library)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("export-dsh-memes")
    dsh_home = Path(args.dsh_home).expanduser()
    plugin_dir = (
        Path(args.plugin_dir).expanduser()
        if args.plugin_dir
        else _default_plugin_dir(dsh_home)
    )
    result = export_library(
        dsh_home,
        plugin_dir,
        Path(args.output),
        logger=logger,
    )
    print(
        "exported",
        result["memes"],
        "memes from",
        result["packs"],
        "packs to",
        result["output"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
