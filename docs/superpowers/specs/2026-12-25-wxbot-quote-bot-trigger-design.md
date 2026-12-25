# 引用机器人消息触发回复（设计）

## 意图

群里只有 `@小齐哥` 时机器人才回复。希望群友直接**引用机器人发言**（比如引用小齐哥的一条回复并追问）时，即使没有 `@`，机器人也能回复；引用其他群成员的消息仍不触发。

## 规则（用户确认的简单规则）

- 一条 incoming 消息满足以下任一条件即视为 addressed to bot（沿用现有 `is_at_me` 字段）：
  1. 正文包含 `@bot_nickname` 或 `BOT_NICKNAME_ALIASES`（现有行为）；
  2. 消息的引用块 `quote.sender` 经 `canonical_sender` 规范化后匹配 `BOT_NICKNAME` 或 `BOT_NICKNAME_ALIASES`（复用 `sender_matches` 的 OCR 容错）。
- 不做时间窗口、不检查是否同时 @ 了其他群友；先按简单规则上线观察。

## 改动点

1. `bridge/layout.py`：新增 `sender_is_bot(sender, nickname, aliases=())`，用 `sender_matches` 判断引用块发送者是否为机器人。
2. `transport/visual.py`：
   - `has_actionable_mention`（stale 刷新保护）加入「引用机器人」判断，避免无 @ 的引用机器人消息被 stale 刷新 baseline 掉。
   - 新消息 `is_at_me = mentions_bot(...) or 引用块发送者匹配机器人`；触发时仍走现有 `_resolve_quote`（短引用直接读、长引用跳转取全文、图片引用识图），并继续规范化 `quote.sender`。
3. 既有测试 `test_non_at_quote_message_does_not_call_resolver` 用的是「小齐哥」引用，语义将被新规则改变：改成引用其他群成员断言不触发；新增引用机器人触发、别名、长引用解析、stale 保护等测试。
4. `core/runtime.py` / `ChatService` / prompt 不需要改：`is_at_me=True` 后现有流程会带上 `[引用 小齐哥 的消息：...]`、配额、引用回复都复用。

## 非目标 / 已知风险

- 不区分「引用机器人但话是对别的群友说的」：会触发回复；若后续误触发多，再考虑限制。
- 纯引用无文字通常不会形成独立消息块，正常「引用 + 一句话」可用。
- 长引用仍会走现有 UI 跳转解析（与 @ + 引用一致耗时）。
- 3 字昵称单字 OCR 错字可能过不了 `sender_matches` 的 0.8 阈值；先依赖规范化/别名。
