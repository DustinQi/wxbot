import json
import sqlite3

from tools.export_dsh_meme_library import export_library


def _make_pack(root, pack_id, name, caption="test meme"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(
        json.dumps({"name": name}, ensure_ascii=False),
        encoding="utf-8",
    )
    image = root / "memes" / "happy" / f"{pack_id}.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image:" + pack_id.encode())
    con = sqlite3.connect(str(root / "index.db"))
    try:
        con.execute(
            "create table memes (path text primary key, tag text, "
            "file_name text, caption text, keywords text)"
        )
        con.execute(
            "insert into memes values (?, ?, ?, ?, ?)",
            (
                f"memes/happy/{pack_id}.jpg",
                "happy",
                f"{pack_id}.jpg",
                caption,
                "开心 test",
            ),
        )
        con.commit()
    finally:
        con.close()


def test_export_library_copies_only_enabled_packs(tmp_path):
    dsh_home = tmp_path / ".dsh"
    plugin_dir = (
        dsh_home
        / "profiles"
        / "desktop"
        / "node_modules"
        / "dsh-meme"
    )
    _make_pack(
        plugin_dir / "memes" / "builtin",
        "builtin",
        "内置图库",
        "无语",
    )
    _make_pack(
        dsh_home / "meme-packs" / "userpack",
        "userpack",
        "用户图库",
        "笑死",
    )
    _make_pack(
        dsh_home / "meme-packs" / "disabled",
        "disabled",
        "未启用",
        "不该出现",
    )
    (dsh_home / "dsh-expression.json").write_text(
        json.dumps(
            {"enabledPacks": ["builtin", "userpack"]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    output = tmp_path / "exported"

    result = export_library(dsh_home, plugin_dir, output)

    assert result == {
        "packs": 2,
        "memes": 2,
        "output": str(output),
    }
    data = json.loads(
        (output / "library.json").read_text(encoding="utf-8")
    )
    assert {pack["id"] for pack in data["packs"]} == {
        "builtin",
        "userpack",
    }
    assert {meme["pack_name"] for meme in data["memes"]} == {
        "内置图库",
        "用户图库",
    }
    assert all(
        not meme["path"].startswith("/") for meme in data["memes"]
    )
    assert all((output / meme["path"]).is_file() for meme in data["memes"])
    assert not (output / "files" / "disabled").exists()
