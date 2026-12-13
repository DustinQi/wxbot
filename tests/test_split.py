from core.split import split_reply


def test_short_text_is_one_chunk():
    assert split_reply("hello", 800) == ["hello"]


def test_hard_split_preserves_every_character():
    text = "abcdefghijklm"
    chunks = split_reply(text, 5)
    assert "".join(chunks) == text
    assert all(len(c) <= 5 for c in chunks)


def test_chinese_punctuation_boundaries():
    text = "第一句。第二句！第三句？"
    chunks = split_reply(text, 6)
    assert "".join(chunks) == text
    assert all(len(c) <= 6 for c in chunks)


def test_newlines_are_preserved():
    text = "line1\nline2\nline3"
    chunks = split_reply(text, 6)
    assert "".join(chunks) == text
