from core.emoji import (
    WECHAT_FACE_ALIASES,
    WECHAT_FACE_CODES,
    canonical_wechat_face,
    safe_emoji_cut,
    sanitize_reply_emoji,
)
from core.split import split_reply


def test_wechat_face_catalog_contains_common_builtin_codes():
    assert len(WECHAT_FACE_CODES) == 109
    assert len(set(WECHAT_FACE_CODES)) == len(WECHAT_FACE_CODES)
    for code in (
        "微笑",
        "捂脸",
        "旺柴",
        "奸笑",
        "吃瓜",
        "翻白眼",
        "叹气",
        "裂开",
        "666",
        "OK",
        "Emm",
        "破涕为笑",
    ):
        assert code in WECHAT_FACE_CODES
    assert all(
        value in WECHAT_FACE_CODES
        for value in WECHAT_FACE_ALIASES.values()
    )


def test_every_official_face_code_is_preserved_within_budget():
    text = "".join(f"[{code}]" for code in WECHAT_FACE_CODES)
    assert (
        sanitize_reply_emoji(text, max_count=len(WECHAT_FACE_CODES))
        == text
    )


def test_face_aliases_and_ascii_case_are_normalized():
    assert canonical_wechat_face("ok") == "OK"
    assert canonical_wechat_face("emm") == "Emm"
    assert canonical_wechat_face("狗头") == "旺柴"
    assert canonical_wechat_face("不存在") is None
    text = "[狗头][doge][笑哭][赞][ok][EMM][微笑]"
    assert sanitize_reply_emoji(text, max_count=7) == (
        "[旺柴][旺柴][破涕为笑][强][OK][Emm][微笑]"
    )


def test_unknown_square_brackets_are_left_untouched():
    text = "注意[重点]和[1]，还有[不存在的表情]。"
    assert sanitize_reply_emoji(text) == text


def test_unicode_emoji_and_builtin_faces_share_budget_left_to_right():
    text = "哈哈😂👍❤️🎉[微笑][捂脸][狗头]"
    assert sanitize_reply_emoji(text, max_count=3) == "哈哈😂👍❤️"
    assert sanitize_reply_emoji(text, max_count=5) == (
        "哈哈😂👍❤️🎉[微笑]"
    )
    assert sanitize_reply_emoji(text, max_count=6) == (
        "哈哈😂👍❤️🎉[微笑][捂脸]"
    )
    assert sanitize_reply_emoji(text, max_count=0) == "哈哈"


def test_unicode_emoji_clusters_each_count_as_one():
    clusters = ["👨‍👩‍👧‍👦", "👍🏽", "❤️", "🇨🇳", "1️⃣"]
    text = "".join(clusters)
    assert sanitize_reply_emoji(text, max_count=5) == text
    assert sanitize_reply_emoji(text, max_count=2) == "".join(
        clusters[:2]
    )
    assert sanitize_reply_emoji(text, max_count=1) == clusters[0]
    assert sanitize_reply_emoji(text, max_count=0) == ""


def test_disabled_removes_supported_emoji_but_keeps_prose_and_arrows():
    text = "哈哈😂👍[微笑][ok][注意]正常 → ok"
    assert sanitize_reply_emoji(
        text, enabled=False, max_count=3
    ) == "哈哈[注意]正常 → ok"


def test_enabled_zero_budget_behaves_like_disabled():
    assert sanitize_reply_emoji("好👍[微笑]", max_count=0) == "好"


def test_plain_text_and_newlines_are_preserved():
    text = "第一行没有表情\n第二行也没有 👀\n第三行结束"
    assert sanitize_reply_emoji(text, max_count=3) == text
    assert sanitize_reply_emoji("", max_count=3) == ""


def test_extra_emoji_removal_tidies_leftover_spaces():
    assert sanitize_reply_emoji("哈哈 😂👍❤️🎉 好的", max_count=3) == (
        "哈哈 😂👍❤️ 好的"
    )
    assert sanitize_reply_emoji("哈哈 😂  ", max_count=0) == "哈哈"


def test_split_does_not_cut_wechat_face_code():
    text = "a" * 798 + "[微笑]b"
    chunks = split_reply(text, max_chars=800)
    assert "".join(chunks) == text
    assert all(len(chunk) <= 800 for chunk in chunks)
    assert chunks == ["a" * 798, "[微笑]b"]
    assert safe_emoji_cut(text, 0, 800) == 798


def test_split_does_not_cut_multi_codepoint_unicode_emoji():
    text = "a" * 799 + "👍🏽b"
    chunks = split_reply(text, max_chars=800)
    assert "".join(chunks) == text
    assert all(len(chunk) <= 800 for chunk in chunks)
    assert chunks == ["a" * 799, "👍🏽b"]


def test_split_still_hard_splits_plain_text():
    text = "a" * 805
    chunks = split_reply(text, max_chars=800)
    assert chunks == ["a" * 800, "a" * 5]
