# wxbot

家庭群机器人「小齐哥」：macOS 本地视觉 RPA（截图 + Vision OCR + CGEvent）+ DeepSeek。不依赖第三方微信桥、Hook 或数据库解密。支持原生引用、每日额度、成员画像/名册，以及联网搜索 / 读链接 / `get_weather` / `get_chat_history` 工具查询最新信息、网页内容、天气和本群最近聊天记录（读取窗口受 `CHAT_HISTORY_MAX_HOURS` / `CHAT_HISTORY_MAX_CHARS` 限制）。

`WEB_SEARCH_PROVIDER` 默认 `deepseek`：使用 DeepSeek 原生服务端工具 `deepseek_web_search` 和 `deepseek_read_url`（读取群友消息里的链接，支持保留 `server_tool_calls` 跨轮追问）。联网搜索是否开启仍由原 `search_gate` 规则决定；思考模式按请求控制：**只有群友对机器人的指令明确要求「深度思考 / 深入分析 / 认真推敲」等含义时，本次 `deepseek_web_search` 才传 `thinking=enabled`（深度思考搜索），否则一律 `thinking=disabled`（普通搜索）**；否定说法（如「不用深度思考」）和关于深度思考的提问不会开启，`deepseek_read_url` 永远不开启思考。原生通道/搜索调用全部失败时自动回退旧的本地工具通道 AnySearch → Bing（`WEB_SEARCH_FALLBACK_ENABLED=false` 可关闭回退）。`WEB_SEARCH_PROVIDER=anysearch` 或 `bing` 可强制只用旧通道；AnySearch 匿名可试用，配置 `ANYSEARCH_API_KEY` 后每天 1000 次免费额度。

回复支持**发送表情**（只发送，不做入站识别）：Unicode emoji（如 😂👍❤️）直接随文字气泡发送；微信内置小黄脸使用官方方括号代码（如 `[微笑][捂脸][旺柴]`），guest 微信 4.2.1 实测粘贴后在输入框即渲染为内置黄脸，沿用现有文字剪贴板 RPA，无需点表情面板。`core/emoji.py` 负责规范化别名（如 `[狗头]`→`[旺柴]`）、白名单校验和整条回复合计上限（`EMOJI_MAX_PER_REPLY` 默认 3，`EMOJI_ENABLED=false` 可关闭）；分段发送不会切断表情代码或组合 emoji。暂不支持自定义贴纸/图片/GIF。

## 快速开始

```bash
cd /Volumes/work/repo/wxbot
./venv/bin/pytest -q          # 575 passed, 2 skipped
cp .env.example .env          # 填入 DEEPSEEK_API_KEY / 群名 / 大号昵称
chmod 600 .env
./run.sh                      # caffeinate + app.py
```

运行期微信窗口必须停在白名单群、不最小化；Mac 保持解锁。首次轮询只建立基线，不回复历史消息。

## 工具

```bash
./venv/bin/python tools/debug_ocr.py          # 看当前窗口 OCR / 解析
./venv/bin/python tools/smoke.py --dry-run    # 一次轮询
./venv/bin/python tools/smoke.py --send "x"   # 手动发送
./venv/bin/python tools/profiles.py list --group <群名>
./venv/bin/python tools/profiles.py show --group <群名> --member <昵称>
./venv/bin/python tools/profiles.py reset --group <群名> | --all
./venv/bin/python tools/profiles.py import --group <群名> --format=text <path>
./venv/bin/python tools/profiles.py seed --group <群名> --file runtime/profile_seed.md
./venv/bin/python tools/roster.py scan --group <群名>
./venv/bin/python tools/build_style.py --dry-run
```

## 文档

- 设计：`docs/superpowers/specs/2026-12-13-wxbot-optimizations-design.md`
- 计划：`docs/superpowers/plans/2026-12-13-wxbot-optimizations.md`
- 进度/运行手册：`docs/wxbot-progress.md`

`.env`、`logs/`、`runtime/`、`corpus/`、`venv/` 均不入库；不要提交或打印 API Key。
