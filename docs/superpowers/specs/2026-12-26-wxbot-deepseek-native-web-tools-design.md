# DeepSeek 原生联网工具接入设计（2026-12-26）

## 目标

- 机器人 `web_search` 主通道改为 DeepSeek 官方服务端工具：
  - `deepseek_web_search`：联网搜索；非思考模式下走普通搜索。
  - `deepseek_read_url`：读取用户消息中的网页链接。
- 旧 AnySearch → Bing 本地 function calling 通道保留，原生失败时可自动回退，也可用配置切换。
- 不引入新的第三方依赖，不改微信 RPA 收发链路、人设、群聊学习与配额。

## 实测确认（官方文档 + guest 现有 Key）

- Chat Completions 可直接声明 `{"type":"deepseek_web_search"}` / `{"type":"deepseek_read_url"}`，模型为 `deepseek-flash`。
- `extra_body={"thinking":{"type":"disabled"}}` 时，搜索为普通 `kind=search`（约 1.5–2.5s），不是耗时的深度思考搜索；默认不传 thinking 会走 `deep_search`。
- 原生工具调用在该响应扩展字段 `message.server_tool_calls`，引用在 `message.annotations`，不在本地 `tool_calls`。
- **思考关闭时原生服务端工具不能和本地 function tools 混用**（实测 400：`client tools can only be used together with deepseek_web_search in thinking mode`）。因此原生联网请求只声明服务端工具，不携带 `get_weather` / `get_chat_history` / 旧 `web_search`。
- `deepseek_read_url` 只识别最后一条 user 消息里的 URL；跨轮追问需把上轮 assistant 的 `server_tool_calls`（含 `signature`）原样放回历史。实测只带最终文本会造成上下文丢失；保存后第二轮能回答页面标题。

## 配置

| 配置 | 值 | 行为 |
|---|---|---|
| `WEB_SEARCH_ENABLED` | `false` | 全部联网/读链接关闭 |
| `WEB_SEARCH_PROVIDER` | `deepseek`（新默认） | 原生服务端工具为主；失败或模型未使用工具时回退 AnySearch → Bing |
| | `anysearch` | 只用旧本地工具通道（AnySearch → Bing） |
| | `bing` | 只用旧本地工具通道的 Bing |
| `WEB_SEARCH_FALLBACK_ENABLED` | `true`（默认） | `deepseek` 模式下原生失败/未触发时回退旧通道 |
| | `false` | 不回退，直接按 DeepSeek 错误处理（群里发走神提示） |

`WEB_SEARCH_MAX_RESULTS` / `TIMEOUT_SECONDS` / `MAX_ROUNDS` 继续只控制旧本地通道；`get_weather`、`get_chat_history` 仍走本地 function calling。

## 深度思考显式规则（2026-12-26 增补）

- 是否允许联网仍完全沿用原 `needs_web_search` 保守规则；不采用“模型自主决定是否搜”。
- 只新增一条：群友对机器人的指令**明确要求深度思考含义**时，本次原生 `deepseek_web_search`
  请求传 `thinking={"type":"enabled"}`；否则原生联网/读链接请求一律 `disabled`。
- 检测函数 `core/search_gate.wants_deep_thinking(text)`：只检查用户本轮直接文本，不把引用内容
  当作指令；支持 `深度思考 / 深入思考 / 深度分析 / 深入分析 / 认真思考 / 深度调研 /
  深思熟虑 / think deeply / deep dive / think step by step` 等明确说法。
  否定（不用/不要/别/关闭/disable）、关于该概念本身的提问（是什么/怎么用/有什么区别）、
  自述或过去时（我昨晚深度思考了一下）不开启；显式「不用搜」仍最高优先。
- `wants_deep_thinking` 本身也是搜索触发条件之一（无显式「不用搜」时）：例如
  「请深入分析一下这个行业前景」即使旧规则本来不命中，也会走原生深度搜索；旧规则判断不变。
- 思考开启时 `reply_native_web` 的 `calls=0` 视为模型完成纯推理（返回其答案而非报错回退）；
  若存在服务端调用但全部 failed，仍按异常回退旧本地通道 AnySearch→Bing。
- `deepseek_read_url` 即使调用方传 `deep_thinking=True` 也强制 disabled（只有 `use_search`
  + 明确指令才开启）。原生联网轮仍不混用本地函数工具。

## 代码路径

### `core/deepseek.py`

- 新增 `NATIVE_SEARCH_TOOL`、`NATIVE_READ_URL_TOOL`、`NATIVE_WEB_THINKING_DISABLED`。
- 新增 `NativeWebReply(text, server_tool_calls)`。
- `DeepSeekClient.reply_native_web(messages, use_search=..., use_read_url=..., deep_thinking=False)`：
  - 只声明需要的原生工具，不传 `tool_choice`；`extra_body` 默认 `thinking=disabled`，仅
    `deep_thinking=True and use_search=True` 时为 `enabled`。
  - 从响应取 `content` 与原始 `server_tool_calls`，记录 usage 中 `server_tool_use` 与本地日志 `DeepSeek native web ...`。
  - 原生调用全部 `failed`、或模型被要求用工具却 `calls=0` 时抛 `DeepSeekError`，交给 `ChatService` 回退；部分失败但有成功调用则接受。
- 旧 `reply()` 本地工具循环完全不变。

### `core/chat.py`

- 新增 `contains_url(display_text)`（检测 `http://` / `https://`；引用文本也纳入）。
- `ChatService` 新增 `native_web_tools_enabled`、`native_web_fallback_enabled`。
- 路由：
  - `needs_web_search(...)` 为真 → 原生 `use_search=True`；消息含 URL 时同时 `use_read_url=True`。
- 搜索信号为假但含 URL → 原生只声明 `use_read_url=True`。
- 用户本轮明确要求深度思考（`wants_deep_thinking`）→ 视为需要搜索，传
  `deep_thinking=True`；普通搜索/仅读链接一律 `False`。
  - 两者都无或原生未启用 → 旧本地 function calling 路径；原 gate 逻辑保持（非搜索轮仍屏蔽旧 `web_search`）。
- 原生成功：把 `server_tool_calls` 作为 assistant 历史扩展字段存储；不调用本地工具执行器。
- 原生 `DeepSeekError`：回退开启时记录 warning 后走旧 `reply()`；关闭时返回原有 ERROR_NOTICE 并带 `error`。
- 注意：明确要求搜索但模型未调用原生工具会回退旧通道；URL 请求原生失败回退时本地只允许非搜索工具，不暴露旧 `web_search`。

### `core/memory.py`

- `GroupMemory.append_assistant(group, text, extra=...)` 可附带 `server_tool_calls`，深拷贝保存并禁止覆盖 `role`/`content`；`get_messages` 返回深拷贝，防外部篡改。
- 仍只保留最近 `MAX_HISTORY_ROUNDS` 轮、按群隔离；原生元数据只存在进程内存，不落盘。

### 提示词

- `prompts/system.md` 使用与通道无关的措辞（本轮提供的搜索/读链接工具），不写死某一个工具名。
- `core/prompt.py` 在 `native_web_tools_enabled=True` 时明确提示优先 `deepseek_web_search`、URL 用 `deepseek_read_url`，并强调仍保持小齐哥口语、不要输出 Markdown 星号/列表/裸链接。
- 原生提示词补充：群友明确要求深度思考时本轮已开启深度思考模式，内部充分推理、必要时多步检索，回复中不要提模式或复述内部推理。
- `core/chat.py FALLBACK_SYSTEM` 同步两种通道的工具名与口语要求。

### `app.py` / `config.py`

- `web_search_provider` 默认值 `anysearch` → `deepseek`，合法值增加 `deepseek`；新增 `web_search_fallback_enabled` 默认 True。
- 原生启用条件：`WEB_SEARCH_ENABLED and provider == "deepseek"`。
- 原生模式下旧 `WebToolbox` 仍实例化，内部 provider 用 `anysearch`（保留 AnySearch→Bing 兜底，同时继续提供 `get_weather`）。
- `build_monitor` 把原生标志/回退标志传给 `ChatService`，把原生标志传给 `PromptBuilder`。

## 非目标 / 已知取舍

- 原生联网轮不提供 `get_weather` / `get_chat_history` 本地函数（受官方混用限制）；纯天气/群聊历史轮仍走本地工具。天气关键词不触发原生搜索路由。
- `deepseek_read_url` 只读取最后一条用户消息中的 URL；跨轮靠内存中的 `server_tool_calls.signature`，30 分钟过期或重启后不再保留。
- 原生搜索返回的正文可能带 Markdown；主要靠提示词约束，不在代码里硬清洗（避免误删正常符号）。
- 未改官方工具免费/计费规则；以 DeepSeek 官方文档与账户账单为准。
- 不提交 git；不打印 `.env` / API Key。

## 测试

- 单测新增覆盖：配置默认/校验、原生请求工具声明与 thinking disabled、原生成功/全失败/未使用、回退开/关、URL 检测（含引用）、本地工具不混用、`server_tool_calls` 深拷贝与多轮回传、Prompt native 提示。
- 真实 API 冒烟（guest 现有 Key，不同步到群）：原生搜索、读 example.com、第二轮追问页面标题。
- 部署：同步 guest（排除 `.env/runtime/logs/venv/.git`）→ guest 全量测试 → kickstart → guest_health + host heartbeat。
