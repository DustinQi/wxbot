from dataclasses import replace

from bridge.dedupe import MessageTracker, key_of
from bridge.models import OcrRow, ParsedMessage, ParsedQuote


def msg(sender, text, direction="in", y=0.0):
    return ParsedMessage(
        group="g", sender=sender, text=text, direction=direction, order=0, y=y
    )


def with_quote(message, sender="小齐哥", text="早安"):
    label = OcrRow("%s：%s" % (sender, text), 762, 570, 240, 27)
    quote = ParsedQuote(
        sender=sender,
        text=text,
        truncated=False,
        has_image_hint=False,
        label_row=label,
        rows=(label,),
    )
    return replace(message, quote=quote)


def test_key_of_uses_normalized_text_and_direction():
    assert key_of(msg("A", "hi")) == ("hi", "in", "")
    assert key_of(msg("B", "@dq抱特 测试")) == ("@dq抱特测试", "in", "")


def test_first_observe_is_baseline():
    t = MessageTracker()
    assert t.observe([msg("A", "@bot hi")]) == []
    assert t.observe([msg("A", "@bot hi")]) == []


def test_new_message_is_returned():
    t = MessageTracker()
    t.observe([msg("A", "hello")])
    assert [
        m.text for m in t.observe([msg("A", "hello"), msg("A", "@bot hi")])
    ] == ["@bot hi"]


def test_scrolled_off_messages_still_diff():
    t = MessageTracker()
    t.observe([msg("A", "1"), msg("A", "2"), msg("A", "3")])
    assert [
        m.text
        for m in t.observe([msg("A", "2"), msg("A", "3"), msg("A", "4")])
    ] == ["4"]


def test_identical_repeated_message_returned_once():
    t = MessageTracker()
    t.observe([msg("A", "hello")])
    assert [
        m.text
        for m in t.observe([msg("A", "hello"), msg("A", "hello")])
    ] == ["hello"]


def test_outgoing_never_returned():
    t = MessageTracker()
    t.observe([])
    assert t.observe([msg("", "@bot hi", "out")]) == []


def test_no_overlap_falls_back_to_seen_keys():
    t = MessageTracker()
    t.observe([msg("A", "old")])
    assert [m.text for m in t.observe([msg("A", "fresh")])] == ["fresh"]


def test_baseline_can_be_set_explicitly():
    t = MessageTracker()
    t.baseline([msg("A", "existing")])
    assert [
        m.text for m in t.observe([msg("A", "existing"), msg("A", "new")])
    ] == ["new"]


def test_whitespace_jitter_does_not_requeue():
    t = MessageTracker()
    t.observe([msg("A", "hello"), msg("A", "@dq抱特 测试")])
    assert t.observe(
        [msg("A", "hello"), msg("A", "@dq抱特测试")]
    ) == []


def test_sender_jitter_does_not_requeue():
    t = MessageTracker()
    t.observe([msg("DustinQ", "@dq抱特 我刚才问了你什么")])
    assert t.observe(
        [msg("群成员", "@dq抱特 我刚才问了你什么")]
    ) == []


def test_late_quote_requeues_message_once():
    t = MessageTracker(mention_names=("小齐哥",))
    t.observe([])
    plain = msg("L", "你什么时候想起临刑前的雨？")
    assert t.observe([plain]) == [plain]

    quoted = with_quote(plain)
    assert t.observe([quoted]) == [quoted]
    assert t.observe([quoted]) == []


def test_late_quote_of_another_member_does_not_requeue():
    t = MessageTracker(mention_names=("小齐哥",))
    t.observe([])
    plain = msg("L", "这是别人的话")
    assert t.observe([plain]) == [plain]
    assert t.observe([with_quote(plain, "DustinQ", "别人的原话")]) == []


def test_late_quote_does_not_requeue_text_mention():
    t = MessageTracker(mention_names=("小齐哥",))
    t.observe([])
    mention = msg("L", "@小齐哥 看看这个")
    assert t.observe([mention]) == [mention]

    quoted = with_quote(mention)
    assert key_of(quoted, ("小齐哥",)) == key_of(mention, ("小齐哥",))
    assert t.observe([quoted]) == []
