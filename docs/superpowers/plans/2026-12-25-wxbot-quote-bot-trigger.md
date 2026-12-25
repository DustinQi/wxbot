# 引用机器人消息触发回复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 群友引用机器人（小齐哥）的发言但不 `@` 时，机器人也触发回复；引用其他群成员仍不触发。

**Architecture:** 复用现有 `ParsedQuote.sender` 与 `is_at_me` 管线：在布局层新增 `sender_is_bot()` 判断引用块发送者是否匹配机器人昵称/别名（复用 `sender_matches` 容错），在 `VisualTransport.poll()` 中把它并入 `is_at_me` 与 `has_actionable_mention`；后续引用解析、配额、`ChatService`、prompt 全部复用。

**Tech Stack:** Python 3.11, pytest, macOS Vision OCR 管线（测试用 FakeImage/FakeResolver）。

**Spec:** `docs/superpowers/specs/2026-12-25-wxbot-quote-bot-trigger-design.md`

## Global Constraints

- 不提交 git（工作区已有用户未提交改动）。
- 仅按简单规则：引用块发送者匹配 `BOT_NICKNAME`/`BOT_NICKNAME_ALIASES` 即触发；不加时间窗口、不检查其他 `@`。
- 现有 `is_at_me` 字段语义扩展为 addressed to bot，不新增字段。
- 部署后需同步 guest 并重启 LaunchAgent，记录 PID 与 `guest_health.py` 结果。

## Review Focus

- 引用块发送者为其他群成员（非机器人）时绝不能触发回复或调用 quote resolver。
- 引用机器人触发时 `message.quote` 必须正常解析（短引用直接读、长引用调用 resolver、图片引用识图）。
- 无 `@` 的引用机器人消息在 sidebar 预览 stale 时不能被刷新吞掉（`has_actionable_mention` 要覆盖）。
- 别名 `BOT_NICKNAME_ALIASES` 也要识别。
- 引号/尾部标点、空 sender 等 OCR 噪声不应误判为机器人。

---

### Task 1: 布局层机器人发送者判断

**Files:**
- Modify: `bridge/layout.py`（`sender_matches` 附近）
- Test: `tests/test_layout.py`

**Interfaces:**
- Produces: `sender_is_bot(sender: str, nickname: str, aliases: Sequence[str] = ()) -> bool`

- [ ] **Step 1: Write failing test**

```python
def test_sender_is_bot_matches_nickname_alias_and_rejects_others():
    assert sender_is_bot("小齐哥", "小齐哥")
    assert sender_is_bot("小齐哥。", "小齐哥")
    assert sender_is_bot("小齐", "小齐哥", ["小齐"])
    assert not sender_is_bot("DustinQ", "小齐哥")
    assert not sender_is_bot("", "小齐哥")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/pytest -q tests/test_layout.py::test_sender_is_bot_matches_nickname_alias_and_rejects_others`
Expected: FAIL (ImportError / cannot import `sender_is_bot`).

- [ ] **Step 3: Implement in `bridge/layout.py`**

```python
def sender_is_bot(
    sender: str, nickname: str, aliases: Sequence[str] = ()
) -> bool:
    if not normalize_sender(sender):
        return False
    for target in (nickname, *aliases):
        if normalize_sender(target) and sender_matches(target, sender):
            return True
    return False
```

- [ ] **Step 4: Run test**

Run: `./venv/bin/pytest -q tests/test_layout.py::test_sender_is_bot_matches_nickname_alias_and_rejects_others`
Expected: PASS.

---

### Task 2: VisualTransport 触发条件与 stale 保护

**Files:**
- Modify: `transport/visual.py`（`poll()` 的 `has_actionable_mention` 与消息循环）
- Test: `tests/test_monitor.py`

**Interfaces:**
- Consumes: `sender_is_bot(sender, nickname, aliases) -> bool`
- Produces: `VisualTransport._quote_targets_bot(group, quote) -> bool`

- [ ] **Step 1: Write failing tests**

1. 把现有 `test_non_at_quote_message_does_not_call_resolver` 的引用标签改为非机器人（如 `邪恶鲨鱼棍：...`），保持断言不触发。
2. 新增：

```python
def test_non_at_quote_of_bot_triggers_reply():
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    resolver = FakeResolver()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("你确定？", 500), [quote_row]),
        ],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "你确定？")]
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="就这个群 别的没有", kind="text")
    ]
    assert resolver.text_calls == []
    assert sender.sent == ["你好呀"]


def test_non_at_quote_of_bot_alias_triggers_reply():
    quote_row = OcrRow("小齐：就这个群 别的没有", 762, 570, 240, 27)
    mon, _, chat, _ = make_monitor(
        [
            frame(),
            frame(message_rows("你确定？", 500), [quote_row]),
        ],
        env={"BOT_NICKNAME_ALIASES": "小齐"},
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "你确定？")]


def test_non_at_truncated_quote_of_bot_uses_resolver_text():
    q1 = OcrRow("小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 758, 560, 565, 34)
    q2 = OcrRow("名。群里点赞抢头名，方案改了七遍整，只因领导.", 762, 595, 573, 31)
    resolver = FakeResolver(text="完整原文")
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("继续", 500), [q1, q2])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    assert len(resolver.text_calls) == 1
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="完整原文", kind="text")
    ]


def test_stale_refresh_skipped_when_frame_has_quote_of_bot():
    refreshes = []
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    sidebar_ok = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：hello", 235, 178, 300, 31),
    ]
    sidebar_stale = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：群外话题", 235, 178, 300, 31),
    ]
    first = FakeImage([TITLE, *sidebar_ok, *message_rows("hello", 300)])
    second = FakeImage(
        [
            TITLE,
            *sidebar_stale,
            *message_rows("hello", 300),
            *message_rows("你确定？", 500),
            quote_row,
        ]
    )
    mon, _, chat, _ = make_monitor(
        [first, second],
        refresh_chat=lambda: refreshes.append(1),
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert refreshes == []
    assert chat.calls == [("bot-test", "DustinQ", "你确定？")]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `./venv/bin/pytest -q tests/test_monitor.py -k "non_at_quote_of_bot or non_at_truncated_quote_of_bot or stale_refresh_skipped_when_frame_has_quote_of_bot"`
Expected: FAIL（引用机器人没有触发回复 / stale 刷新被调用）。

- [ ] **Step 3: Implement in `transport/visual.py`**

- import `sender_is_bot` from `bridge.layout`。
- 添加方法：

```python
    def _quote_targets_bot(
        self, group: str, quote: ParsedQuote | None
    ) -> bool:
        if quote is None:
            return False
        sender = self._canonical_sender(group, quote.sender)
        return sender_is_bot(
            sender,
            self._config.bot_nickname,
            self._config.bot_nickname_aliases,
        )
```

- `has_actionable_mention` 的 `any(...)` 条件改为 `mentions_bot(...) or self._quote_targets_bot(title, message.quote)`。
- 消息循环中 `is_at_me = mentions_bot(...) or self._quote_targets_bot(title, message.quote)`；其余 `if is_at_me and message.quote is not None` 的解析流程保持不变。

- [ ] **Step 4: Run tests**

Run: `./venv/bin/pytest -q tests/test_layout.py tests/test_monitor.py`
Expected: PASS。

---

### Task 3: 全量测试、部署与记录

**Files:**
- Modify: `docs/wxbot-progress.md`
- Memory: update `/Users/dustinqi/.claude/projects/-Volumes-work-repo-wxbot/memory/wxbot-status.md`

- [ ] **Step 1: Host full test**

Run: `./venv/bin/pytest -q`
Expected: 全绿（基线 433 passed, 2 skipped + 新增测试）。

- [ ] **Step 2: Sync & guest test**

将 `bridge/layout.py`、`transport/visual.py`、`tests/test_layout.py`、`tests/test_monitor.py` 复制到 guest 对应目录（注意逐个目标目录，不要扁平拷贝），在 guest 运行 `./venv/bin/pytest -q` 确认全绿。

- [ ] **Step 3: Restart guest bot**

`launchctl kickstart -k gui/$(id -u)/com.wxbot`，记录新 PID，运行 `tools/guest_health.py` 确认 `ok=true` 且 group 为 `今年一起发大财`；tail `logs/bot.log` 无异常。

- [ ] **Step 4: Update docs/memory**

在 `docs/wxbot-progress.md` 顶部「最新更新」写入现象、实现、测试数、PID、离线/待实机验证；同步 docs 到 guest；更新 memory `wxbot-status.md` 追加一行。
