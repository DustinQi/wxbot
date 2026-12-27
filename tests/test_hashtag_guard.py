from core.hashtag_guard import (
    sanitize_style_sample,
    strip_outgoing_hashtag_artifacts,
)


def test_style_samples_restore_ocr_misread_interjection():
    assert sanitize_style_sample("#，逆子") == "艹，逆子"
    assert sanitize_style_sample("DustinQ：#，逆子") == (
        "DustinQ：艹，逆子"
    )
    assert sanitize_style_sample("＃ ，逆子") == "艹，逆子"
    assert sanitize_style_sample("DustinQ: ＃、逆子") == (
        "DustinQ: 艹、逆子"
    )


def test_style_samples_never_contain_hashtag_marks():
    assert sanitize_style_sample("新车 #上海 #出租车") == (
        "新车 上海 出租车"
    )
    assert sanitize_style_sample("#话题# 正文") == "话题 正文"
    assert "#" not in sanitize_style_sample("DustinQ：#，逆子")
    assert "＃" not in sanitize_style_sample("#a＃b")
    assert sanitize_style_sample("哦？别搞") == "哦？别搞"
    assert sanitize_style_sample("") == ""


def test_outgoing_strips_trailing_and_inline_topic_tags():
    assert strip_outgoing_hashtag_artifacts("少嘴硬 #求你了") == "少嘴硬"
    assert strip_outgoing_hashtag_artifacts("少嘴硬＃求你了") == "少嘴硬"
    assert strip_outgoing_hashtag_artifacts("#求你了") == ""
    assert strip_outgoing_hashtag_artifacts("行吧 #求你了# 就这样") == (
        "行吧 就这样"
    )
    assert strip_outgoing_hashtag_artifacts("行吧 #求你了#") == "行吧"
    assert strip_outgoing_hashtag_artifacts("#吐槽#结束") == "结束"
    assert strip_outgoing_hashtag_artifacts("话题#求你了") == "话题"


def test_outgoing_restores_misread_interjection_instead_of_hashtag():
    assert strip_outgoing_hashtag_artifacts("#，逆子") == "艹，逆子"
    assert strip_outgoing_hashtag_artifacts("少嘴硬 #，逆子") == (
        "少嘴硬 艹，逆子"
    )


def test_outgoing_guard_keeps_normal_text_technical_hashes_and_keycap():
    assert strip_outgoing_hashtag_artifacts("今天真不错。") == "今天真不错。"
    assert strip_outgoing_hashtag_artifacts("用 C# 写，F# 也行") == (
        "用 C# 写，F# 也行"
    )
    url = "看 https://example.com/#section 这个"
    assert strip_outgoing_hashtag_artifacts(url) == url
    assert strip_outgoing_hashtag_artifacts("第一 #️⃣") == "第一 #️⃣"
    assert strip_outgoing_hashtag_artifacts(
        "第一 #️⃣ 和 #求你了"
    ) == "第一 #️⃣ 和"
    assert strip_outgoing_hashtag_artifacts("") == ""


def test_outgoing_guard_keeps_unicode_emoji_after_removed_tag():
    assert strip_outgoing_hashtag_artifacts("干得漂亮 #求你了😂") == (
        "干得漂亮 😂"
    )
