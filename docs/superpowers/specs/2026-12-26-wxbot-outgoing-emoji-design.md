# 出站表情发送设计（Unicode Emoji + 微信内置小黄脸，2026-12-26）

## 范围

- 只做**发送**：机器人回复里可以带标准 Unicode emoji 和微信内置小黄脸；不做入站表情识别/贴纸识别/自定义表情包/图片/GIF。
- `@` / 引用回复、文本分段、发送校验全部沿用现有文字 RPA，不新增鼠标点击表情面板的自动化。

## 实机可行性验证（guest WeChat 4.2.1，只预览未发送）

- 暂停 guest bot 数秒，用现有输入框 paste 路径粘贴：`[微笑][捂脸][旺柴] 😂👍❤️`。
- 截图确认输入框渲染为 6 个彩色表情：前三个是微信内置黄脸（方括号文字在输入阶段即被客户端转成富文本），后三个是 Unicode emoji；发送按钮可用。
- Cmd+A Delete 后截图确认输入框清空，bot 已恢复；未向群里发任何测试消息。
- 因此保留普通字符串协议：模型输出 `[微笑]` 等官方代码由微信客户端渲染，无需模型调用图片/贴纸工具。

## 实现

### `core/emoji.py`

- `WECHAT_FACE_CODES`：109 个微信内置表情官方方括号名称（如 微笑、撇嘴、…、捂脸、旺柴、666、OK、Emm、破涕为笑、转圈等）。
- `WECHAT_FACE_ALIASES`：常见非官方/大小写别名 → 官方代码，例如 `狗头/doge→旺柴`、
  `笑哭→破涕为笑`、`赞/点赞→强`、`抱抱→拥抱`、`感谢→合十`、`ok→OK`、`emm→Emm`。
  未知的普通方括号文本（如 `[重点]`、`[1]`）原样保留，不误删正文。
- Unicode emoji 扫描按“图形簇”计一个：ZWJ 组合（👨‍👩‍👧‍👦）、肤色修饰（👍🏽）、VS16（❤️）、
  国旗（🇨🇳）、键帽（1️⃣）不会被拆成多个计数或截断半个。
- `sanitize_reply_emoji(text, enabled=True, max_count=3)`：从左到右统计 Unicode emoji + 已识别的
  微信黄脸，合计超过上限的删除；别名规范为官方代码；关闭时全部移除受支持表情；清理多余空格。
- `safe_emoji_cut(text, start, end)`：供长回复硬切时回退边界，避免把 `[微笑]` 代码或组合 emoji 切两半。

### 接入

- `config.py`：新增 `emoji_enabled`（`EMOJI_ENABLED` 默认 true）、`emoji_max_per_reply`
  （`EMOJI_MAX_PER_REPLY` 默认 3，范围 0..10，0 等同禁用）。`.env.example` 同步。
- `core/chat.py`：`ChatService` 接收上面两个配置；原生成功回复和本地/回退回复在写入助手记忆前
  统一调用 `sanitize_reply_emoji`，所以记忆里也是规范化后的最终文本；错误提示不走模型不受影响。
- `app.py`：`build_monitor` 将配置传给 `ChatService` 与 `PromptBuilder`。
- `core/prompt.py`：启用且上限>0 时行为边界新增：可按语气少量穿插 Unicode emoji 与微信内置
  黄脸方括号代码；整条回复合计最多 N 个，宁少勿多、不要堆同一表情、不要用表情代替正经内容、
  不要编造代码或输出贴纸/图片/颜文字。禁用时提示不要使用任何 emoji/微信黄脸代码。
- `prompts/system.md` / `core/chat.py FALLBACK_SYSTEM`：同步允许 Unicode emoji 与微信黄脸代码、
  少量自然的风格要求；未改人设身份、价值观、毒舌边界、搜索/深度思考规则。
- `core/split.py`：硬长度切分时调用 `safe_emoji_cut`，保证跨段不切断微信黄脸代码和 Unicode 组合簇；
  原有标点/换行边界规则不变。

## 非目标 / 后续

- 不做入站识别：群友发的内置表情/贴纸仍按原有 OCR 文本处理，不新增视觉识别。
- 不支持独立发送一张收藏贴纸、GIF、图片或表情面板点击；后续如果要做，再新增 `send_sticker` RPA + 本地白名单图库。
- 不新增第三方 Python 依赖；清单为内置名称静态白名单，不联网获取。
- 不做发送后对内置黄脸的专项 OCR 验证；沿用 `Sender._send_prepared` 点击发送与原有文本校验。
  实机只验证了输入预览渲染与清空，真实群消息发送未在验收中主动触发。

## 测试

- `tests/test_emoji.py`：109 个官方代码完整性、别名/大小写规范化、未知方括号保留、
  Unicode 图形簇计数、混合预算从左到右、禁用移除、空格/换行、切分保护。
- `tests/test_chat.py`：普通回复清洗+记忆写规范文本、禁用移除、原生回复清洗且保留 server_tool_calls。
- `tests/test_prompt.py` / `tests/test_app.py` / `tests/test_config.py`：提示词与上限/开关接线、配置校验。
- 真实 API（guest 正式提示词、离线调用不发群）：模型回复同时出现 Unicode emoji 与 `[旺柴]`/`[捂脸]`，
  清洗后保留；提示词 4869/5000 字符。
