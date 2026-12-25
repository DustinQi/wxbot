# wxbot

家庭群机器人「小齐哥」：macOS 本地视觉 RPA（截图 + Vision OCR + CGEvent）+ DeepSeek。不依赖第三方微信桥、Hook 或数据库解密。支持原生引用、每日额度、成员画像/名册，以及 `web_search` / `get_weather` / `get_chat_history` 工具查询最新信息、天气和本群最近聊天记录（读取窗口受 `CHAT_HISTORY_MAX_HOURS` / `CHAT_HISTORY_MAX_CHARS` 限制）。`web_search` 默认走 AnySearch 搜索 API（匿名可试用；配置 `ANYSEARCH_API_KEY` 后每天 1000 次免费额度），失败自动回退 Bing；`WEB_SEARCH_PROVIDER=bing` 可强制只用 Bing。

## 快速开始

```bash
cd /Volumes/work/repo/wxbot
./venv/bin/pytest -q          # 361 passed, 2 skipped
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