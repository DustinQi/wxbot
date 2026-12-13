# wxbot 当前进度（2026-12-13）

## 分支与状态

- 分支：`feature/wxbot-macos-bot`（从 `main` 分叉，36c654e）
- 最新代码提交：`25d7c31`（本文档会再加一个提交）
- 分支**尚未合并、尚未推送**；`main` 未改动
- 测试：**77 passed, 2 skipped**（`./venv/bin/pytest -q`）
- 机器人进程：**已停止**（2026-12-13 20:51:27）；需要时执行 `./run.sh`

## 已实现

```
app.py                 入口、单实例锁、信号退出、真实依赖装配
config.py              .env 配置校验
logging_setup.py       轮转日志 + sk- Key 脱敏
bridge/
  models.py            OcrRow / ParsedMessage
  layout.py            聊天区裁剪、标题、发送者/方向、多行合并、@/白名单
  dedupe.py            帧间去重（归一化文本 + 方向）、启动基线
  window.py            微信窗口定位、坐标映射、最小化/还原
  capture.py           内存截图（CGWindowListCreateImage）、调试截图清理
  ocr.py               macOS Vision OCR
  actions.py           发送：清空输入框、粘贴、定位/点击发送、验证、重试
  monitor.py           轮询、待处理队列、发送前后增量捕获、日志
core/
  memory.py            每群 12 轮记忆、30 分钟过期
  split.py             800 字分段
  deepseek.py          DeepSeek 客户端：20s 超时、3 次尝试、用量日志
  chat.py              ChatService、错误提示
tools/
  debug_ocr.py         打印当前窗口 OCR 行和解析消息
  smoke.py             --dry-run 一次轮询 / --send 手动发送
prompts/system.md      家庭助手人设
```

## 实机验收记录

| 项目 | 结果 | 证据 |
|---|---|---|
| 真实 DeepSeek Key | ✅ | 最小请求 0.57s 返回「收到」 |
| @ 消息回复 | ✅ | 18:12:06 首次；19:47:46 复测 |
| 非 @ 消息忽略 | ✅ | 18:37:08、19:48:07 只记录不回复 |
| 多轮记忆 | ✅ | 18:37:25 追问引用了前一条 @ 问题 |
| 连续两条 @ | ✅ | 18:37:45 `1+1`；18:38:00 讲笑话，各自回复 |
| 去重（发送者 OCR 抖动） | ✅ | 18:38:03 曾重复回复；修复后 19:47:46 只回复一次 |
| 长回复分段 | ✅ | 20:44:27 `chunks=2`，`send 1/2`、`2/2` 成功 |
| 白名单拦截 | ✅ | 20:49:12+ `ignoring non-whitelisted group: 'bot-test2'`，无 chat/send |
| 切回 bot-test 恢复 | ✅ | 20:50:01 正常回复并发送成功 |
| 2 小时连续运行 | ✅ | 18:39:04–20:43:44 共 2h04m，无崩溃（预跑） |

## 当前运行配置（本机 `.env`，不入库）

- `.env` 权限 `600`，含**真实 DeepSeek Key**；不要提交、不要打印
- 测试群：`bot-test`；机器人群昵称：`dq抱特`
- 白名单：`ALLOWED_GROUPS=bot-test`
- 当前模型：`deepseek-flash`（`.env` 里的 `DEEPSEEK_MODEL`；设计默认曾是 `deepseek-chat`）
- `MAX_REPLY_CHARS=800`、`LOG_LEVEL=INFO`
- 机器：macOS 14.6 / Apple Silicon / 微信 4.1.5
- 微信窗口当前约 `(828, 39) 880×640`（窗口可移动，程序每次重新定位）
- 宿主 App（Cursor/Terminal）需要辅助功能 + 屏幕录制权限
- 旧手机保持小号在线；Mac 不锁屏、微信窗口停在被监控群
- `.env`、`logs/`、`runtime/`、`venv/` 均被 `.gitignore` 忽略

## 如何运行/排查

```bash
cd /Volumes/work/repo/wxbot
./venv/bin/pytest -q                 # 77 passed, 2 skipped
./run.sh                             # 启动（caffeinate + app.py）
tail -f logs/bot.log                 # 查看日志
./venv/bin/python tools/debug_ocr.py # 看当前窗口 OCR/解析
./venv/bin/python tools/smoke.py --dry-run
./venv/bin/python tools/smoke.py --send "测试文本"
```

- 单实例锁：`runtime/wxbot.lock`（内容是 PID）
- 停止：`kill $(cat runtime/wxbot.lock)`，或前台 Ctrl+C
- 启动时第一次轮询只建立基线，不回复历史消息
- 运行期微信窗口必须保持打开、不最小化；Mac 必须解锁

## 剩余工作

1. **优化项**（用户将在新会话提供）：
   - 候选：空 `@`（无正文）是否忽略；当前会回「哎，我在呢…」
   - 候选：让模型知道当前群名；当前问「回到测试群了吗」会答“不知道是哪个群”
   - 评审遗留的 9 个 deferred minors（见下）
2. **家庭群切换**：需要家庭群名 + 小号在家庭群的群昵称；改 `.env` 的 `ALLOWED_GROUPS` / `BOT_NICKNAME`，在 Mac 打开家庭群，重启
3. **正式 2 小时 soak**：在所有优化完成后，用最终版本再跑一轮带少量聊天的 soak（预跑已通过）
4. **分支收尾**：用户尚未选择合并 / PR / 保留；当前保留分支，未推送

## Deferred minors（评审遗留，未修）

- `find_send_button` 仍可能命中内容恰好是「发送」的消息气泡；未来限制到右下角输入区
- 发给模型前没有去掉开头的 `@昵称`（spec 7.3）
- 截图 None/OCR 为空视为成功，`run_forever` 不退避，持续 1.2s 轮询
- 点击/粘贴前没有校验微信在前台/已还原；AX 还原失败可能粘贴到别的应用
- 部分布局阈值仍硬编码/重复（actions 的 0.55、配置里的 chat ratio）
- 去重无重叠 fallback 缺少 spec 的每轮 N 条限制和时间提示
- `DEBUG_SAVE_CAPTURES` 只在 OCR 为空时保存，捕获失败不保存
- 缺少“发送完成后到达的新 @”和“发送中途白名单失效”的测试
- `ConfigError`/`AlreadyRunningError` 仍以 traceback 抛出；README 是空壳；`--dry-run` 无独立行为

## 关键决定（摘要）

- 自建视觉 RPA，不用第三方桥 / Hook / 协议 / DB
- 读取用窗口 ID 截图 + Vision OCR；发送用区域截图 + 点击「发送」，不用回车
- 白名单群名归一化后**精确匹配**，不用子串
- 去重键 = **归一化文本 + 方向**（忽略发送者标签，避免 OCR 抖动导致重复回复）
- 消息方向按**块**判定（发送者标签优先，其次块的最小 x），避免多行气泡误判
- 发送验证：输入框清空才算已发；粘贴前清空输入框；失败后再清一次
- 截图默认不落盘；仅 `DEBUG_SAVE_CAPTURES=true` 时写 `runtime/captures/` 并轮转
- 记忆只保 `@` 对话（12 轮 / 30 分钟），不保存普通群聊

## 新会话恢复提示

1. 先读 `docs/superpowers/specs/2026-12-13-wxbot-design.md` 和 `docs/superpowers/plans/2026-12-13-wxbot.md`
2. 再读本文件；`git log --oneline` 看修复记录
3. 跑 `./venv/bin/pytest -q` 确认 77 passed
4. 在 Mac 打开 `bot-test`，`./run.sh` 启动，按上面的验收方式继续
5. `.env` 已有真实 Key；不要打印/提交；模型当前是 `deepseek-flash`
