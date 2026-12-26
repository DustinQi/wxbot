from core.memory import GroupMemory


def test_sender_prefix_and_isolation():
    mem = GroupMemory(max_rounds=2, expire_minutes=30, clock=lambda: 0.0)
    mem.append_user("g1", "Alice", "你好")
    mem.append_assistant("g1", "你好呀")
    assert mem.get_messages("g1") == [
        {"role": "user", "content": "[Alice] 你好"},
        {"role": "assistant", "content": "你好呀"},
    ]
    assert mem.get_messages("g2") == []


def test_max_rounds_keeps_last_two_rounds():
    mem = GroupMemory(max_rounds=2, expire_minutes=30, clock=lambda: 0.0)
    for i in range(3):
        mem.append_user("g1", "A", f"u{i}")
        mem.append_assistant("g1", f"a{i}")
    msgs = mem.get_messages("g1")
    assert len(msgs) == 4
    assert msgs[0]["content"] == "[A] u1"


def test_expiry_clears_history():
    now = [0.0]
    mem = GroupMemory(max_rounds=2, expire_minutes=30, clock=lambda: now[0])
    mem.append_user("g1", "A", "hi")
    now[0] = 30 * 60 + 1
    assert mem.get_messages("g1") == []


def test_assistant_metadata_is_preserved_and_defensively_copied():
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    calls = [
        {
            "index": 0,
            "calls": [
                {
                    "type": "deepseek_read_url",
                    "kind": "read_link",
                    "signature": "encrypted-page",
                }
            ],
        }
    ]
    mem.append_assistant(
        "g1", "页面内容摘要", extra={"server_tool_calls": calls}
    )
    calls[0]["calls"][0]["signature"] = "tampered"
    first = mem.get_messages("g1")
    assert first == [
        {
            "role": "assistant",
            "content": "页面内容摘要",
            "server_tool_calls": [
                {
                    "index": 0,
                    "calls": [
                        {
                            "type": "deepseek_read_url",
                            "kind": "read_link",
                            "signature": "encrypted-page",
                        }
                    ],
                }
            ],
        }
    ]
    first[0]["server_tool_calls"][0]["calls"][0]["signature"] = "changed"
    second = mem.get_messages("g1")
    assert (
        second[0]["server_tool_calls"][0]["calls"][0]["signature"]
        == "encrypted-page"
    )


def test_assistant_extra_cannot_override_role_or_content():
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    mem.append_assistant(
        "g1",
        "正文",
        extra={"role": "user", "content": "篡改", "server_tool_calls": []},
    )
    assert mem.get_messages("g1") == [
        {
            "role": "assistant",
            "content": "正文",
            "server_tool_calls": [],
        }
    ]
