# wxbot

家庭群机器人「小齐哥」：macOS 本地视觉 RPA（截图 + Vision OCR + CGEvent）+ DeepSeek。不依赖第三方微信桥、Hook 或数据库解密。支持原生引用、每日额度、成员画像/名册，以及联网搜索 / 读链接 / `get_weather` / `get_chat_history` / `search_chat_history` / `get_chat_context` 工具查询最新信息、网页内容、天气和本群最近聊天记录（读取窗口受 `CHAT_HISTORY_MAX_HOURS` / `CHAT_HISTORY_MAX_CHARS` 限制）。

群聊原文日志默认保留 15 天（`LEARNING_RETENTION_DAYS=15`）。`get_chat_history` 用于按时间回顾近期聊天；`search_chat_history` 用短关键词检索更早的群聊，只返回最相关的 5～8 条片段（≤2000 字符）；`get_chat_context` 用搜索结果的 id 查看前后 2～3 条上下文。搜索只扫描本地 JSONL，日均为 KB 级，不把全部聊天塞进提示词或工具返回。

早安功能（`MORNING_GREETING_ENABLED=true`）：本地时间 08:30～09:00 内，引用当天第一位非 @机器人 的群友消息，发送三行：`小齐哥向{画像常用称呼}道早安～`、当天若有主要节日则加一句节日祝语、最后从固定 50 条名句库随机抽一句并署 `——加西亚·马尔克斯`。没有节日就省略第二行；窗口内无发言则不发；每天每群最多一次并持久化到 `runtime/morning_greeting_state.json`。节日和名句都在 `prompts/morning_greeting.json`，同日多条节日取列表第一条；农历节日表含 2027 年，跨年时补下一年。重启后不从日志补发。

晚安功能（`GOODNIGHT_GREETING_ENABLED=true`）：本地时间 **23:30:00～23:59:59** 内，引用这个窗口里第一位非 @机器人的群友消息，发送三行：`小齐哥向{画像常用称呼}道晚安～`、从同一份 50 条名句库随机抽一句并署 `——加西亚·马尔克斯`、`{画像常用称呼}早点睡吧，别熬夜了～`。不检测节日；窗口内无发言则不发；每天每群最多一次，状态在 `runtime/goodnight_greeting_state.json`；跳过 @机器人消息和「群成员」这类占位昵称，重启后不从日志补发。

`WEB_SEARCH_PROVIDER` 默认 `deepseek`：使用 DeepSeek 原生服务端工具 `deepseek_web_search` 和 `deepseek_read_url`（读取群友消息里的链接，支持保留 `server_tool_calls` 跨轮追问）。联网搜索是否开启仍由原 `search_gate` 规则决定；思考模式按请求控制：**只有群友对机器人的指令明确要求「深度思考 / 深入分析 / 认真推敲」等含义时，本次 `deepseek_web_search` 才传 `thinking=enabled`（深度思考搜索），否则一律 `thinking=disabled`（普通搜索）**；否定说法（如「不用深度思考」）和关于深度思考的提问不会开启，`deepseek_read_url` 永远不开启思考。原生通道/搜索调用全部失败时自动回退旧的本地工具通道 AnySearch → Bing（`WEB_SEARCH_FALLBACK_ENABLED=false` 可关闭回退）。`WEB_SEARCH_PROVIDER=anysearch` 或 `bing` 可强制只用旧通道；AnySearch 匿名可试用，配置 `ANYSEARCH_API_KEY` 后每天 1000 次免费额度。

回复支持**发送文字表情**：Unicode emoji（如 😂👍❤️）直接随文字气泡发送；微信内置小黄脸使用官方方括号代码（如 `[微笑][捂脸][旺柴]`），guest 微信 4.2.1 实测粘贴后在输入框即渲染为内置黄脸，沿用现有文字剪贴板 RPA，无需点表情面板。`core/emoji.py` 负责规范化别名（如 `[狗头]`→`[旺柴]`）、白名单校验和整条回复合计上限（`EMOJI_MAX_PER_REPLY` 默认 3，`EMOJI_ENABLED=false` 可关闭）；分段发送不会切断表情代码或组合 emoji。

**图片/表情包发送**：明确说「来张猫猫头的表情」时，`core/image_search.py` 解析主题→AnySearch 图片搜索（失败回退 ddgs）→下载静态 JPG/PNG→视觉模型选图；软规则 `prompts/image_rules.json` 也会按概率配图。软规则先给本地图库独立的 **20%** 抽签（`IMAGE_SOFT_LOCAL_PROBABILITY`，不看群冷却/每日额度/规则冷却）；抽中后命中并发图成功就不再文字回复、也不记软规则额度。本地候选分两层：先查原来的 4 条强关键词规则，没有命中时再用 `mood_triggers` 的情绪词表按 `tag` 选图（`happy/sad/angry/confused/shy/daily`，共 157 个词）；两层共用同一次 20% 抽签，强关键词优先。本地没发出去（没抽中、没命中或发送失败）才走原来的在线闸门（规则概率 35%/35%/10%/10%、群冷却 300s、每群每日 30、规则冷却 600s）。`LOCAL_MEME_ENABLED=true` 时，明确要图和软规则都会优先从 dsh-meme 插件导出的本地图库快照（`LOCAL_MEME_LIBRARY_DIR=runtime/meme_library`）选图。本地库由宿主机 `tools/export_dsh_meme_library.py` 把 dsh-meme 已启用图库的 `index.db` 元数据与图片导出为 `library.json` + `files/`，再复制到 guest。快照是只读的，dsh-meme 继续负责在 DSH 里管理图库；新增/修改图库后需重跑导出并同步。微信 4.2.1 macOS 会把剪贴板粘贴的 GIF 转成 PNG 首帧，所以 `Sender.send_image()` 对 `.gif` 改走 **Finder 拖拽**：`open -R` 选中文件→System Events 把 Finder 置前→按 OCR 到文件标签坐标，用 CGEvent 拖进微信输入区→定位发送按钮点击；成功时微信显示「[动画表情]」并保留动画。拖拽失败自动回退原剪贴板路径；静态图片仍走剪贴板。

**发送失败防护**：`BotRuntime` 发送 chunk 前的状态检查用 `poll(allow_refresh=False)`，不会在发送瞬间触发 sidebar stale 的滚动/切群刷新。`Sender.send_text()` 若连续 3 次找不到「发送」按钮，会把最后一张截图和 OCR 结果保存到 `CAPTURE_DIR`（PNG + 同名 `.json`），清掉输入文字和引用卡片，然后**只在尚未点击过发送按钮时**安全重试一次；已经点过发送按钮但验证失败的不会整段重发，避免重复。微信窗口被最小化时 `set_minimized(..., False)` 会 fallback 到 `AXWindows` 恢复窗口（原先 `AXMainWindow` 为空时会失效）。

聊天样本来自 OCR，可能把语气词「艹」误读成 `#`。`core/hashtag_guard.py` 在风格学习/历史工具读取时还原 `OCR "#，…" → "艹，…"` 并移除井号噪声，风格提炼提示词明确不把 `#` 当标点/口头禅，回复发送前也会移除 `#话题` 式结尾并禁止模型模仿 OCR 的 `#` 标点；原始 `runtime/chat_log` 保留 OCR 原记录不改写。

群聊回复默认走短句、单段的随手口吻：闲聊/接梗/互怼通常一句，没有具体信息要接时允许只回一句口头禅或一个表情；需要步骤、清单、详细解释或有用的建议时才展开。纯表情只用于接梗、互怼和接住玩笑，问问题、认真求助或明显难过时仍要给文字，认真求助和强烈负面情绪下要收起毒舌。提示词同时包含从 Humanizer-zh 压缩的 191 字表达自检，重点压空铺垫、假对比、强凑三点/排比、假格言和套话结尾。由于这些规则和群聊参考、画像同名册一起注入，`PROMPT_MAX_CHARS` 默认已调到 7500，避免裁剪掉人设或风格参考。

群友明确说「发条语音 / 用语音说 / 语音回复」时，wxbot 可发送**微信原生语音消息**：`core/voice.py` 用现有 `DEEPSEEK_API_KEY` 直连 DeepSeek `/v1/tools/tts`，默认男声 `tide`；TTS 24 kHz/16-bit/单声道 PCM 经 look-ahead limiter（`VOICE_GAIN_DB` 默认 30，作为驱动电平）和 48 kHz 双声道重采样后封成临时 WAV。`bridge/voice_actions.py` 只把系统输入切到 `BlackHole 2ch`，**不切默认输出**；sounddevice 直接指定 `BlackHole 2ch` 输出设备播放，再点微信语音消息按钮，发送完成或失败都在 `finally` 中恢复原输入。单条上限按合成后时长保护为 55 秒；合成失败、超时、超长或语音发送失败都会自动回退文字。`VOICE_ENABLED` 在代码中默认关闭，当前 guest 已在 `.env` 中启用；启用环境需要安装 BlackHole 和 sounddevice，并给微信麦克风权限。**实测微信 4.2.1 会缓存启动时的麦克风设备**：必须把系统默认输入设为 `BlackHole 2ch`，并在该默认输入生效时重启一次微信；只在发送那一刻切输入会导致语音气泡有声但内容静音。**系统默认输出必须保持 Apple Virtual Sound Device，不能和输入同用 BlackHole**：同一回路会让微信录音音量明显变小，改成直接指定 BlackHole 输出（默认输出仍 Apple）后 30 dB limiter 音量足够且无杂音，这是当前验证过的组合。群友可以用规则直接调声线，而不是选固定预设：`声音尖一点`、`声音粗一点，语速慢一点`、`升两个半音，语速快20%`、`用女声说`、`学小孩说话`、`学小男孩说话`、`学小女孩说话` 等会解析成 `VoiceStyle(voice_id, pitch_semitones, speed)`。小男孩走 `tide` +8 半音/1.05 并叠加 formant shift（共振峰也升高），小女孩走 `stella` +2.5 半音/1.1；默认仍是 `tide` 原声；音高范围限制 −6～+12 半音、语速 0.8–1.25；`男声/女声` 先选基声，再在其上叠加方向词。音高和语速独立调节由 `tools/voicefx.swift` 编译的 `/usr/local/bin/wxbot-voicefx`（AVAudioUnitTimePitch）完成：`swiftc -O tools/voicefx.swift -o /usr/local/bin/wxbot-voicefx`；`VOICE_FX_BIN` 可覆盖二进制路径。没有明确变声要求时不调用它。PS：DSH 的「语音朗读」插件是界面上的朗读功能，不是可供 wxbot 调用的 `text_to_speech` 工具。

## 快速开始

```bash
cd /Volumes/work/repo/wxbot
./venv/bin/pytest -q          # 719 passed, 2 skipped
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
