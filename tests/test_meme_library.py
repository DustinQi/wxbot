import json
import random
from pathlib import Path

from core.meme_library import LocalMemeLibrary


def _write_library(tmp_path):
    first = tmp_path / "files" / "a" / "wuyu.jpg"
    second = tmp_path / "files" / "b" / "laugh.png"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_bytes(b"wuyu")
    second.write_bytes(b"laugh")
    payload = {
        "version": 1,
        "packs": [
            {"id": "a", "name": "大肥鱼"},
            {"id": "b", "name": "女仆表情包"},
        ],
        "memes": [
            {
                "path": "files/a/wuyu.jpg",
                "pack_id": "a",
                "pack_name": "大肥鱼",
                "tag": "sigh",
                "caption": "无语死鱼脸，黑线加汗滴",
                "keywords": "无语 叹气",
                "file_name": "wuyu.jpg",
            },
            {
                "path": "files/b/laugh.png",
                "pack_id": "b",
                "pack_name": "女仆表情包",
                "tag": "happy",
                "caption": "闭眼大笑，笑到停不下来",
                "keywords": "笑死 哈哈",
                "file_name": "laugh.png",
            },
            {
                "path": "../escape.jpg",
                "pack_id": "b",
                "pack_name": "b",
                "tag": "happy",
                "caption": "escape",
                "keywords": "escape",
                "file_name": "escape.jpg",
            },
            {
                "path": "files/b/missing.png",
                "pack_id": "b",
                "pack_name": "b",
                "tag": "happy",
                "caption": "missing",
                "keywords": "missing",
                "file_name": "missing.png",
            },
        ],
    }
    (tmp_path / "library.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return first, second


def test_local_meme_library_searches_caption_and_chinese_tag(tmp_path):
    first, second = _write_library(tmp_path)
    library = LocalMemeLibrary(tmp_path, rng=random.Random(0))

    assert library.count == 2
    hits = library.search("无语")
    assert [hit.path for hit in hits] == [first]
    assert hits[0].pack_name == "大肥鱼"
    assert hits[0].tag == "sigh"

    # "开心" is a dsh-meme mood word for tag=happy, even when it is not in
    # this particular caption or keyword list.
    hits = library.search("开心")
    assert [hit.path for hit in hits] == [second]


def test_local_meme_library_pick_and_generic_query(tmp_path):
    _, second = _write_library(tmp_path)
    library = LocalMemeLibrary(tmp_path, rng=random.Random(0))

    assert library.pick("笑死") is not None
    assert library.pick("笑死").path == second
    assert library.pick("表情包") is None
    assert library.pick("完全不存在") is None
    assert library.pick("", tag="happy").path == second
    assert library.pick("", tag="missing") is None
    assert library.search("完全不存在") == []


def test_local_meme_library_handles_missing_snapshot(tmp_path):
    library = LocalMemeLibrary(tmp_path)
    assert library.count == 0
    assert library.pick("无语") is None
    assert library.search("无语") == []


def test_local_meme_library_skips_escaping_or_missing_paths(tmp_path):
    _write_library(tmp_path)
    outside = tmp_path.parent / "escape.jpg"
    outside.write_bytes(b"outside")
    try:
        library = LocalMemeLibrary(tmp_path)
        assert library.count == 2
        assert all(
            hit.path.is_relative_to(Path(tmp_path).resolve())
            for hit in library._entries
        )
    finally:
        outside.unlink(missing_ok=True)
