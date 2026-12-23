# wxbot 当前进度（2026-12-23）

## 待办工作项

### TODO-2026-12-23：正式群聊天日志只保留 1 天 + 每天 00:00 学习前一天记录

- 状态：**已完成（2026-12-23 18:35）**。用户当天改为：聊天日志保留 7 天；每周一 00:00
  学习上一个完整周；学习产出包含语言风格 + 近 7 天群聊关键近况；实现见下方「最新更新」。
  设计 `docs/superpowers/specs/2026-12-23-wxbot-weekly-learning-design.md`，计划
  `docs/superpowers/plans/2026-12-23-wxbot-weekly-learning.md`。

## 最新更新（2026-12-23 19:42：修复回复发送失败/引用确认/长文本输入框与引用图片 viewer 检测）

- 现象：19:32 DustinQ `@小齐哥 波哥你不认识？` 生成 103 字回复后发送失败；草稿留在输入框
  （含残留引用预览），向上撑开的输入框越过 `INPUT_AREA_RATIO=0.76` 被误读为新消息；随后
  sidebar 长预览带省略号让 `preview_is_stale` 一直判 stale，每 30s 切换聊天刷新直到 19:38
  恢复；期间 guest_health 一度报 group DustinQ，19:34 后恢复家庭群。
- 根因/修复：
  1. `bridge/layout.py` 新增 `sender_matches()`（OCR 容错：normalize 后相等/包含或长度≥3 时
     `SequenceMatcher` 相似度 ≥0.8）；`bridge/actions.py` 的 `_sender_matches` 与引用块确认
     （`split_quote_label` 取预览发送者）改用它，修复 `DustinQ`/`DustinO` 这类 OCR 差异导致
     `quote block not confirmed`。
  2. `bridge/actions.py` 发送校验 `_has_outgoing_text` / `_input_has_text` 改为按
     `OUTGOING_MIN_X_RATIO` 左边界区分左右气泡（不再依赖 `row.x+row.w/2` 与固定
     `INPUT_AREA_RATIO`），修复长消息右对齐气泡/向上撑开的输入草稿误判；发送按钮 OCR 最多
     重试 3 次（间隔 0.2s），仍找不到则清空草稿并 warning（`send button not found; cleared draft`）。
  3. `bridge/layout.py` `preview_is_stale` 支持 sidebar 省略号截断预览：用省略号前片段
     （≥2 字）与消息文本互相包含匹配，修复长消息触发永久 stale 刷新循环。
  4. `bridge/window.py` `select_viewer_window` 要求 `kCGWindowIsOnscreen is True`；
     `list_wechat_window_ids` 只返回 onscreen id（新增纯函数 `select_onscreen_window_ids`），
     避免隐藏/旧 viewer 窗口 id 被当作已存在而拒绝；`bridge/quotes.py` 点击缩略图后改为
     每 0.25s 轮询 viewer 窗口最多 10 次（共 2.5s，替代固定 1.2s），`locate_thumbnail` 增加
     label 下方区域回退，viewer 失败 warning 带 thumb 坐标。
- 补发：19:38 已把输入框草稿（112 字，含 `@DustinQ ` 前缀和引用预览）补发到群；随后聊天
  刷新，机器人又对原 @ 自动回复了一条（群里共两条回复）。
- 手工画像：家庭群成员 `L`（周立/波哥/L总）已手写进 guest
  `runtime/profiles/今年一起发大财-d81742.json`（`summary_manual: true`，7 条 `source=manual`
  事实：信息源极广/工作是个谜、邻居群有威望、平易近人开得起玩笑、有未结婚女友戏称女大）。
- 测试/部署：宿主与 guest `./venv/bin/pytest -q` → **322 passed, 2 skipped**；代码已同步
  guest，19:41 重启 PID **25870**，`guest_health.py` `ok=true group=今年一起发大财`。
- 19:50 用户复测引用图片仍失败（日志 `image viewer window not newly opened thumb=(950,562,599,123)`），
  并抓到实机截图确认根因：`locate_thumbnail` 之前用整个搜索区域的非背景 bbox，区域一旦
  与相邻聊天气泡背景（出站绿色 157,242,159 / 入站灰色 238,238,240）重叠，就会把整块
  区域当成缩略图（599×123），点击落空。已改为 `_find_thumbnail_component` 连通域分析
  （屏蔽 OCR 文本行、要求候选组件不贴区域四边、按面积取最大合法组件，过滤 0.2–5 长宽比）；
  用实机截图验证返回真实缩略图 `BBox(984, 248, 36, 80)`。同时发现 19:42/19:49 日志
  `send chunk ok=False` 但消息实际已发出（`_send_prepared` 第二次点击后 verify=false 且
  input 已清空仍返回 False 的假阴性），已改为清除即视为成功。
- 测试/部署：宿主与 guest `./venv/bin/pytest -q` → **324 passed, 2 skipped**；guest 已重启
  PID **25949**，`guest_health.py` `ok=true group=今年一起发大财`。
- 待用户复测：群里重新引用图片 @ 机器人验证识图（连通域缩略图定位 + viewer 轮询/隐藏窗口）。
- 另：19:52–19:53 日志仍有 `chat pane still stale (1e); switching chats`（sidebar OCR 把预览读成
  2 字符 `1e`），属 stale 预览误报，尚未处理。

## 进行中 / 下一步（2026-12-23 晚）：注入内容严格字数封顶（模型压缩）

- 状态：**设计 + 计划已完成，尚未开始实现代码**（用户暂停，要先排查一个问题；实现
  方式上次为 Native，本次未最终确认，默认按 Native）。
- 需求：自动生成并注入提示词的文本严格字数封顶，**不要代码硬截断**，超限时调模型总结
  压缩到上限内；压缩失败（2 次仍超限/空回复/异常）不写文件、不合并、不推进窗口，
  下个 tick 重试。
- 已确认上限/配置（默认值，可配）：群聊参考 `profile.md` `STYLE_PROFILE_MAX_CHARS=1200`；
  成员 `summary` `PROFILE_SUMMARY_MAX_CHARS=200`；名册独立短摘要 `roster_brief`
  `PROFILE_ROSTER_BRIEF_MAX_CHARS=30`；单条 fact `PROFILE_FACT_MAX_CHARS=30`。
- 设计要点：新建 `core/limits.py`（`fit_text_with_model` / `rewrite_text_with_model`，
  未超限不调模型，最多 2 次压缩，提示含当前字数与上限）；`core/style.py` 新增
  `STYLE_COMPRESS_SYSTEM` + `ensure_style_reference`，`StyleLearner` 和
  `tools/build_style.py` 写入前严格封顶；`core/learning.py` 的 `ProfileLearner` 在每块
  `_extract` 后、merge 前压缩超限 summary/roster_brief/fact，缺失 `roster_brief` 且
  summary 非空时经模型改写生成（≤30 字），抽取 prompt 动态带三个上限；`core/profiles.py`
  存取 `roster_brief`（受 `summary_manual` 保护，`load` 丢弃非字符串）；`core/roster.py`
  `render_roster(..., max_brief_chars=30)` 优先 `roster_brief`，否则回退 `len(summary)<=30`
  的 summary，否则只显示昵称（不切片）；`app.py` 传 `max_brief_chars`。不改
  `PromptBuilder` 3000 总上限/裁剪顺序与既有 `PROFILE_MAX_FACTS=50`/`PROFILE_MAX_CHARS=2000`。
- 文档（未提交，`git status` 仅这两个 ?? 文件）：设计
  `docs/superpowers/specs/2026-12-23-wxbot-injected-content-limits-design.md`；计划
  `docs/superpowers/plans/2026-12-23-wxbot-injected-content-limits.md`（6 个任务：配置 →
  `core/limits.py` → 群聊参考封顶 → `roster_brief` 存储/名册渲染 → `ProfileLearner`
  封顶 → 文档/guest 部署验证）。
- 下一步：1) 实现计划 Task 1-5（TDD）；2) Task 6 宿主/guest 测试、同步 guest、重启
  bot、健康检查（当前 guest PID 25672，群「今年一起发大财」）、可选离线验证
  `ensure_style_reference` 压缩；3) 更新进度文档与 memory。
- 基线：最新提交 `515b753`（引用/识图 + 每周学习已由用户手动提交）；宿主
  `./venv/bin/pytest -q` → 312 passed, 2 skipped；工作区当前无代码改动。

## 最新更新（2026-12-23 18:35：每周学习 + 7 天日志保留上线）

- 需求（用户 2026-12-23 调整）：聊天日志保留 7 天；每周学习一次，学习前 7 天聊天记录；
  除语言风格外，还要提炼群聊关键背景/近况（如某成员在聊装修、碰到问题），让机器人
  在任意群友提问时都能用上。
- 调度：`latest_weekly_window()` 按固定周界计算最近一个已过周界 `B`（默认周一 00:00
  本地时间）对应窗口 `[B-7 天, B)`；`LearningScheduler` 每个 tick（300s）对当前群
  运行画像与群聊参考学习，已学过的窗口不重复；失败/离线后下一个 tick 自动补学最近
  一个完整周；空窗口直接记状态不调 LLM。新增配置 `LEARNING_WEEKLY_DAY=0`（0=周一…
  6=周日）、`LEARNING_WEEKLY_HOUR=0`，校验范围。旧阈值 `PROFILE_REFRESH_HOURS`、
  `PROFILE_RUNS_PER_DAY`、`STYLE_REFRESH_DAYS`、`STYLE_MIN_NEW_MESSAGES` 保留解析但
  不再驱动调度；`LEARNING_WARMUP_DAYS=3` 保留。
- 状态：`runtime/learning_state.json` 每个群新增 `last_profile_window_start` /
  `last_style_window_start`（窗口开始 ISO datetime），旧 `last_profile_ts` /
  `last_style_ts` 不再写/读；旧状态缺新字段视为待学，无需迁移。清理由
  `LearningScheduler` 在每个 tick 学习后执行，保护 `window_done` 尚未完成的学习器对应
  的窗口起始日文件，两者都完成后按 7 天规则清理（今天 + 前 6 天）；`max_messages`
  淘汰也不删受保护文件。`app.py` 不再在启动时一次性 cleanup。
- 画像：`ProfileLearner.run_once(group, window_start, window_end)` 用
  `ChatCollector.read_range` 读取窗口内记录，按 `PROFILE_BATCH_MESSAGES` /
  `PROFILE_BATCH_CHARS` 分块抽取并合并进已有画像（事实跨周累积）；任一块失败不推进
  窗口状态；`EXTRACTION_SYSTEM` 明确近况包含近期在做的事、计划、遇到的问题。
- 群聊参考：`StyleLearner.run_once(group, window_start, window_end, force=False)`
  读取窗口内记录 + 手动语料目录，一次 LLM 生成两段式 `runtime/style/<群>/profile.md`
  （旧版仍存 history 最多 5 份）：
  `## 群内语言参考`（称呼/昵称/梗/黑话/口头禅/表达示例，不模仿个人语气）+
  `## 群聊近况`（每条一句、群内称呼开头，如「张三：最近在聊装修，……」，只写明确
  说过的、过滤隐私敏感）。全文 ≤1200 字；空输出不覆盖旧文件且不记窗口状态以便重试；
  空窗口记状态跳过；预热未完成（`warmup_complete` 非真）不运行不记状态，预热完成后
  同一窗口可补跑。`tools/build_style.py` 复用同一 `distill_style` 并更新描述。
- 提示词：`core/prompt.py` 的参考段标题改为
  `群聊参考（群友称呼、梗和近 7 天群聊近况，仅作背景参考，人设优先）：`，行为边界改为
  「群聊参考只用于理解群友称呼、梗和近况背景，话题相关时可自然接上，不要生硬复述或
  暴露这是学习资料」，裁剪顺序不变。
- 测试：宿主与 guest 均 `./venv/bin/pytest -q` → **312 passed, 2 skipped**（新增周窗口
  计算、分块、失败重试、空窗口、两段式参考、窗口过滤、空白回复保留旧文件、read_range
  坏时间戳/带时区时间戳/非对象 JSON 行跳过、7 天清理与保护窗口/max_messages、scheduler
  保护清理/跨周界清理保护、配置校验、prompt 标题与边界等测试）。最终 fresh reviewer
  审查 Critical 0 / Important 2 已修复（带时区 ts 与非对象 JSON 行不再让 read_range
  抛异常；预热完成检查提前到窗口去重/空窗口返回之前，预热完成后同一窗口可补跑风格参考）
  + 2 个重新定级 Important 已修复（受保护超限测试收紧到真正超限并断言 warning；调度
  跨周界时保护新窗口首日文件）。
- 配置与部署：`LEARNING_RETENTION_DAYS` 默认值 180 → 7，`.env.example`、宿主 `.env`、
  guest `.env` 均改为 7（未加解密输出）；代码已 rsync 到 guest（排除 runtime/logs/
  venv/.env 等），18:29 guest 重启 PID 25474 验证首个 tick；审查修复后 18:43 再次
  同步并重启，当前 PID **25672**，日志出现
  `chat collector enabled; cleanup runs with weekly learning`，`guest_health.py`
  `ok=true group=今年一起发大财`。
- 实机验证（2026-12-23 18:34:25 首个调度 tick）：最近周界 2026-12-21 00:00，窗口
  `[2026-12-14, 2026-12-21)`；家庭群窗口内实际有 1 条记录（`2026-12-19.jsonl`），
  日志 `profiles updated: group=今年一起发大财 records=1 chunks=1 members=0`，状态写入
  `last_profile_window_start: "2026-12-14T00:00:00"`；`chat log cleanup removed 3 files`
  （删除超过 7 天的 12-13、12-14、12-15 旧日志），`2026-12-19.jsonl` /
  `2026-12-23.jsonl` 保留；群聊参考因家庭群预热未完成（`warmup_started_at`
  2026-12-23T17:31:52，约 12-26 满 3 天）未写 `last_style_window_start`，此时窗口文件
  仍受保护（属预期）。窗口内 `2026-12-19` 那 1 条导致该窗口被记为已学，不影响后续周。
- 下一次自动学习：**2026-12-28 00:00** 学习窗口 `[2026-12-21, 2026-12-28)`；届时画像
  先运行时满 3 天写 `warmup_complete`，同一 tick 内群聊参考随后补跑首次生成两段式参考。
- 部署注意：宿主工作区仍保留上一轮引用/识图未提交改动 + 本轮周学习改动，均未提交
  （用户未要求 commit）；`docs/superpowers/specs/2026-12-23-wxbot-weekly-learning-design.md`
  与 plan `2026-12-23-wxbot-weekly-learning.md` 未入库。

## 最新更新（2026-12-23 17:38：切换到正式群「今年一起发大财💸」+ 审查修复）

- 切换时间：2026-12-23 17:31:52（guest 本地时间）；已把 `ALLOWED_GROUPS` 改为仅
  `今年一起发大财💸`（移出 `bot-test`）、`AUTO_FOCUS_CHAT=今年一起发大财💸`，并
  同步修改宿主 `.env`；guest 与宿主 `.gitignore` 下的 `runtime/learning_state.json`
  中家庭群 `warmup_started_at` 重置为 `2026-12-23T17:31:52.279275`。
- 17:32:43 重启后日志：`no whitelisted group active; attempting auto-focus` →
  `auto-focus click sent`，`guest_health.py` `ok=true group=今年一起发大财`。当前
  bot PID 25357（17:36:06 审查修复部署后重启）。家庭群进入新的 3 天学习预热，
  预览/画像会开始按家庭群实时消息采集；回到 `bot-test` 需再次调整 `.env` 与状态。
- 最终代码审查（fresh reviewer）Critical 0、Important 5，已全部修复并补 RED→GREEN
  回归测试：短首行折叠引用前缀匹配、图片引用每次重新截屏定位、原图窗口必须为点击后
  新出现且 Esc 后确认关闭（必要时二次 Esc）、OCR 回退滚动拼接跨起始块、右键「复制」
  菜单异常时 Esc 关闭；测试 **295 passed, 2 skipped**（宿主与 guest），已同步到 guest。

## 最新更新（2026-12-23 17:25：引用消息读取 + 图片引用识图上线）

- 触发条件：消息同时「引用某条消息」+ `@小齐哥`；非 @ 引用消息只被动解析引用块，
  不操作界面、不回复，引用块不再成为独立消息或 collector 噪声；空问题（仅引用+@）也响应。
- 文字引用：短引用（未折叠）直接读引用块灰色文字；折叠长引用（末尾省略号或 ≥30 字）
  右键引用块 →「定位到原文位置」→ 右键原消息「复制」读剪贴板取全文（失败回退 OCR
  跨相邻消息块拼接 + 最多 2 次小步滚动合并）；结束点「回到引用位置」/「跳转到最新消息」
  并 `scroll_chat_to_bottom`，失败退回引用块可见片段。布局解析用像素亮度区分灰色引用块
  （`bridge/capture.py` `image_pixels`/`is_muted_row`）；注意发送者昵称也是灰色，不能按
  muted 排除发送者候选（实机修复）。
- 图片引用：解析器在引用块标签右侧/下方按与背景色差找缩略图（排除 OCR 文字行、搜索宽度
  限半个聊天区、最小 20px）→ 点击打开「图片和视频」窗口 → 截取窗口内原图内容区（长边
  ≤1280、JPEG 0.85）→ 当前轮 OpenAI 多模态 `content`（`text` + `image_url` data URL）发
  `deepseek-flash`（超时 45s）→ Esc 关闭并恢复原位；读取失败标 `[引用 X 的图片（读取失败）]`，
  非图片引用标 `[引用 X 的消息]`。引用文字写入 `GroupMemory`，图片只附当前轮。
- 新增/修改：`bridge/quotes.py`（`QuoteResolver`、`find_quote_label_row`、
  `extract_original_text`、`merge_ocr_text`、`locate_thumbnail`）、`bridge/layout.py`
  （`ParsedQuote` 挂载、`split_quote_label`、折叠判定、stale 引用感知）、
  `bridge/capture.py`（`PixelBuffer`/`BBox`/像素与 JPEG 工具）、`bridge/window.py`
  （图片查看器窗口选择）、`transport/base.py`（`QuotedMessage`/`Message.quote`）、
  `transport/visual.py`（仅 @ 消息解析引用、stale 跳过）、`core/chat.py`
  （`format_user_text` + 多模态 content）、`core/runtime.py`、`bridge/monitor.py`、
  `app.py`（剪贴板读取、`scroll_chat_lines`、`QuoteResolver` 接线、超时 45s）。
- 测试：`./venv/bin/pytest -q` → **288 passed, 2 skipped**（宿主与 guest 均通过）。
- 部署：guest 同步全部改动并重启，PID 25228（17:22:46 启动），`guest_health.py`
  `ok=true`、`group=bot-test`。
- 实机验证：
  - 停 bot 离线调用解析器：引用《加班志》返回 160 字精确全文（8.76s，含分段与
    「要卷？先卷本事。别卷工时。」），恢复原位无浮层；引用车图截得 193KB JPEG（2.83s，
    Esc 关闭、画面未动）；真实截图发 `deepseek-flash` 返回「道奇挑战者（Dodge Challenger）」。
  - 17:23:37 引用车图 + `@小齐哥 这是什么车`：`quote image captured chars=257775` →
    `quote resolved kind=image sender=DustinQ image=True`，sender=DustinQ，回复 137 字
    `send chunk=1/1 ok=True`。
  - 17:24:14 引用咖啡菜单图 + `@小齐哥 这咖啡好喝吗`：`quote image captured chars=107291`
    → kind=image，回复 179 字（识别到波奎特/翡翠庄园手冲），`send ok=True`。
  - 17:22 修复前曾出现 `kind=unknown`、`sender=群成员`、消息文本混入昵称与重复回复：
    根因是发送者昵称同为灰色被 `is_muted` 排除导致块边界漂移；已移除该排除并补
    `test_muted_sender_row_still_recognized_and_quote_attaches` 与连续消息回归测试。
- 已知限制/注意：
  - 图片引用缩略图当前受最小 20px/半聊天区宽度约束；极宽或极小缩略图可能漏检（当前
    实测车图 45×80、咖啡图 74×22 均正常）。
  - 回复发送时偶发 `quote block not confirmed; falling back`（既有原生引用发送目标定位
    问题，回复仍 send ok），不影响引用读取与识图。
  - 跳转/打开原图期间 poll 阻塞约 2–9 秒，期间新消息留到下一轮处理。

## 最新状态（2026-12-23：无头 macOS VM 方案 + 新人设）

- 方案：按 `dq_bot_advise.txt` / `docs/superpowers/specs/2026-12-17-wxbot-macos-vm-design.md`，
  放弃 Pad 协议主线（`2026-12-15-wxbot-pad-protocol-design.md` 已被取代），改为
  **Tart macOS guest 跑现有视觉 RPA**（当前部署为带前台窗口模式；纯无头可用 `--no-graphics`）。
- 宿主：Tart 2.43.0（手动安装 release 到 `/opt/homebrew/Cellar/tart/2.43.0`，
  symlink `/opt/homebrew/bin/tart`）；macOS 14.8.9 / M3 / 16GB。
- VM：`wxbot-sonoma`（macOS 14.8.7，4 CPU / 6GB / 1440x900；当前带窗口运行，早期为 headless），
  基线快照 `wxbot-sonoma-base`；guest 用户 admin/admin，默认自动登录、
  FileVault 关闭、睡眠/灭屏/屏保关闭、免密 sudo、SSH + guest agent；
  系统语言 zh-Hans、时区 Asia/Shanghai。
- 宿主 LaunchAgents：
  - `com.wxbot.vm` → `deploy/launchd/run_vm.sh`
    （当前为 `caffeinate -s -i /opt/homebrew/bin/tart run wxbot-sonoma` 带窗口模式，
    便于前台实时查看；早期 headless 为 `--no-graphics`），
    登录自启、KeepAlive；`tart stop` 后会自动重启 VM。Tart 窗口标题
    `wxbot-sonoma`，可能被其他应用遮挡，可用 System Events 置前。
  - `com.wxbot.heartbeat` → `deploy/heartbeat.py`（每 300s）：
    SSH 到 guest 运行 `tools/guest_health.py`，检查外网、bot 进程、
    WeChat 窗口、OCR 行数和当前群是否白名单；状态写
    `runtime/heartbeat.json` 与 `logs/heartbeat.log`；失败发 macOS 通知，
    可配 `.env` 的 `HEARTBEAT_WEBHOOK_URL` 做 Bark/Webhook 推送。
- guest 内：
  - 仓库在 `/Volumes/work/repo/wxbot`，Python 3.11 framework/venv 与
    `WeChat.app` 从宿主复制；WeChat 已从宿主退出并登录同一小号（小齐哥）。
  - LaunchAgent `~/Library/LaunchAgents/com.wxbot.plist` → `run.sh`，KeepAlive；
    当前 PID 25228（2026-12-23 17:22 引用/识图功能部署后重启，实际以 guest
    `launchctl print gui/501/com.wxbot` 或 `runtime/wxbot.lock` 为准），监视 `bot-test` 群。
  - TCC 已通过 guest 系统弹窗授权：屏幕录制 + 辅助功能（`python3`，client
    `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11`）。
    python3.11 的 TCC 客户端名称在系统设置里显示为 `python3`。
  - OCR 适配：guest 中文 OCR 会把底部图标和按钮合并成 `③ 发送`、
    `④ 引用`；`bridge/actions.py` 已支持带图标前缀的标签匹配，发送按钮
    点击位置偏右，右键菜单同样兼容。
- 验证结果：
  - 宿主锁屏期间（10:40:38）收到 `@小齐哥 你是谁`，0.38s 后生成回复并
    `send chunk ok=True`（无引用降级 warning）；锁屏运行正常。
  - `bot-test` 原生引用回复验证通过（回复「在 测试正常」）。
  - 2026-12-19 11:30 自动聚焦兜底实机验证：人工切到「文件传输助手」并重启 bot，
    日志出现 `no whitelisted group active; attempting auto-focus` →
    `auto-focus click sent`，约 2s 后 OCR 群名恢复 `bot-test`，`guest_health.py`
    `ok=true`；运行中再手动切走不会被抢回（仅在首次进入白名单群前尝试聚焦）。
  - 2026-12-23 人设/混合风格学习上线：全量测试 **239 passed, 2 skipped**；
    guest 完整 system prompt 长度 2313/3000，含 1992/诗人/六耳猕猴/毒舌/人设优先/
    群内语言参考/行为边界/不泄露画像；13:10 重新生成的 bot-test 群内语言参考 830 字
    （无机器人/AI 措辞），bot 重启后 `guest_health.py` `ok=true`。
  - 2026-12-23 审查修复：`FALLBACK_SYSTEM` 补齐毒舌/隐私/不编造边界；`PromptBuilder`
    超长时优先裁剪群内语言参考与资料段，保证行为边界不被截断；新增相应测试。
  - 测试：`./venv/bin/pytest -q` → **239 passed, 2 skipped**（含 Transport 抽象、
    自动聚焦兜底、侧边栏时间后缀匹配、新人设提示词、混合风格学习、guest OCR 兼容、
    心跳健康检查）。
- 已实现 Transport 抽象：`transport/base.py`（`Message` / `Transport`）、
  `transport/visual.py`（视觉 RPA 实现）、`core/runtime.py`（`BotRuntime` 只依赖
  Transport）、`bridge/monitor.py` 兼容 facade；`app.py` 通过 facade 使用。
- 自动聚焦兜底（2026-12-19 新增）：
  - 配置 `AUTO_FOCUS_CHAT=bot-test`（guest `.env` 已配置；为空则关闭）。
  - `app.py` 的 `focus_chat()` OCR 侧边栏匹配目标群并点击；`bridge/layout.py` 的
    `sidebar_chat_matches()` 容忍 OCR 把群名和时间合并（如
    `今年一起发大财.昨天14:46`），`sidebar_preview`/`find_sidebar_chat_row` 共用。
  - `VisualTransport.poll()` 在首次看到白名单群之前，遇到未选中会话/非白名单
    会话时每 5s 尝试一次 `focus_chat`；看到白名单群后不再干预手动切群。
    仅当前可见侧边栏中的目标群可被找到，不在可视区仍需人工选择。
- 小齐哥人设与混合风格学习（2026-12-23 新增）：
  - `prompts/persona.md`/`prompts/system.md` 重写：真实群成员、1992 年出生、诗人、
    传道授业解惑的导师；正直大胆、侠客气质、毒舌鞭策；喜欢马尔克斯、万能青年旅店、
    Coldplay、莫奈；身份被问用幽默岔开，绕不开就开玩笑“我才是大号，大号只是六耳猕猴”；
    毒舌只针对观点/懒散/不懂装懂，不拿外貌、家人、隐私开涮。
  - `core/prompt.py` 行为边界同步新人设；风格段改为“群内语言参考（仅补充群友称呼和梗，
    人设优先）”；`core/chat.py` 错误提示改为“小齐哥暂时走神了，稍后再聊”，兜底提示与
    `app.py` 系统提示兜底同步新人设。
  - `core/style.py` 改为群聊语言观察：`StyleLearner` 读取群内全部成员消息（带发言人标签），
    蒸馏群内称呼/昵称/梗/黑话/口头禅，明确不模仿个人语气、不把人设描述为机器人/AI/助手；
    新增 `parse_group_corpus()`，`tools/build_style.py` 同步；`STYLE_ENABLED` 保持 true。
  - 已清除 bot-test 旧冷淡风 `runtime/style/bot-test-b43b1a/profile.md` 并清空
    `learning_state.json` 的 `last_style_ts`，13:10 用新提示词重新生成群内语言参考
    （830 字）。旧 profile 已直接删除，未生成 history 备份（先删后强制生成绕过了
    `write_style_profile` 的 history 归档；如需旧冷淡风只能重建）。
- 分支与状态：当前在 `main`（最新提交 `a25355b`）；`feature/wxbot-macos-bot` 已于
  2026-12-23 本地快进合并到 `main` 并删除本地 feature 分支；`main` 领先
  `origin/main` 30 个提交，尚未推送。
- 当前待办/注意：
  - 当前窗口在 `bot-test`；按专家建议稳定运行一周后再切家庭群；切回家庭群时
    把 `runtime/learning_state.json` 中家庭群 `warmup_started_at` 重置到切回时刻，
    并把 `AUTO_FOCUS_CHAT` 改为家庭群名（或 `ALLOWED_GROUP_ALIASES` 中的别名）。
  - VM 重启后 WeChat 可能自动登录（不一定出现登录页），主窗口可能没有选中任何
    会话或选中其他会话；已有自动聚焦兜底（见上），心跳日志不再长期停在
    `chat pane not on whitelisted group: ''`（除非目标群不在侧边栏可见区）。
    手机确认登录无法绕过。
  - 切到带窗口启动后尚未重新做宿主锁屏实测；此前锁屏实测通过是在 headless 阶段。
  - 宿主网络切换/长时间运行后曾出现 VM NAT 失效（guest 显示「当前网络不可用」、
    能 ping 网关但外网 TCP 超时）；`tart stop wxbot-sonoma` 让 LaunchAgent 重启
    VM 可恢复，但之后 WeChat 需要在手机确认登录（协议限制，任何方案都绕不开）。
  - 心跳通知目前是宿主系统通知 + 可选 webhook；若需要推到大号私聊或 Bark，
    需要在 `.env` 配 `HEARTBEAT_WEBHOOK_URL` 或补充通知实现。
  - 宿主 LaunchAgent 的 VM 启动依赖宿主登录会话；宿主注销会停止 VM。
  - 2026-12-23 人设调整后尚未在 `bot-test` 实机验证新回复口吻（待用户发
    `@小齐哥 你是谁` 等测试消息）；`dq_bot_advise.txt` 留在根目录未入库。
  - 自动聚焦兜底已提交 `8594300`；2026-12-23 人设与混合风格学习改动已提交（见 git log），
    已合并到 `main`（`a25355b`）。
  - 代码审查遗留 minor（未阻塞，待补测试）：
    - `tests/test_style.py` 补非 force 场景（清空水位且无消息、空白 LLM 输出）测试。
    - `tests/test_style.py` 补非 force 门槛对非 primary 成员的计数测试。
    - 补 `app.load_system_prompt()` OSError 兜底与 `tools/build_style.py` CLI 解析测试。
  - 旧视觉 RPA 相关文档见下方历史记录（2026-12-14）。

---

## 历史进度（2026-12-14）

## 分支与状态

- 分支：`feature/wxbot-macos-bot`（从 `main` 分叉，36c654e）
- 最新提交：`1d8c707`（文档交接）；本轮优化代码**尚未提交**（用户未要求 commit）
- 分支**尚未合并、尚未推送**；`main` 未改动
- 测试：**199 passed, 2 skipped**（`./venv/bin/pytest -q`）
- 机器人进程：**运行中**（`runtime/wxbot.lock` 里是当前 PID；最近一次启动 2026-12-14 23:19:11，PID 16673，当前窗口在 `bot-test`）

## 家庭群采集（进行中）

- 2026-12-13 22:00:59 收到首条家庭群消息并写入 `runtime/chat_log/今年一起发大财-d81742/2026-12-13.jsonl`
- **2026-12-13 22:17–2026-12-14 22:15 实际未采集**：群信息面板被留在打开状态，窗口变宽到 1056×700，OCR 标题读成 `Q`，白名单失败；该时段可见消息多为图片/视频（无文本），`chat_log` 仍为 10 条
- 已修复：停机器人 → 关闭群信息面板 → 窗口恢复 880×640 → `CHAT_PANE_X_RATIO=0.32`（0.34 会因标题行 2px 偏移切掉标题）→ 补 `ALLOWED_GROUP_ALIASES=今年一起发大财,今年一起发大财多` → 重置预热计时
- 预热计时重置为 **2026-12-14 22:15:00** → 3 天预热约 **2026-12-17 22:15** 完成
- 22:02:50 首次 `profiles updated`（records=10, members=2）；手动种子已导入 15 人
- 群名 OCR `今年一起发大财》%` / `今年一起发大财 （17）` 归一化后命中白名单；配置：`BOT_NICKNAME=小齐哥`、`PRIMARY_USERS=我看你们熄`、`LEARNING_ENABLED=true`
- 采集落盘：`runtime/chat_log/<group_key>/YYYY-MM-DD.jsonl`
- 名册扫描/代码修复期间多次重启，重启间隙的消息会漏采；**窗口尺寸若再变化，需重新校准 `CHAT_PANE_X_RATIO`**
- 仍需实机：在家庭群发 `@小齐哥 测试` 验证原生引用 + 额度；如需验证超额话术，临时把 `MEMBER_DAILY_LIMIT` 设为 1

## 测试群 bot-test（可用于测试）

- `.env` 已把 `bot-test` 加入 `ALLOWED_GROUPS`：`bot-test,今年一起发大财💸`
- `PRIMARY_USERS=DustinQ,我看你们熄`（测试群大号 `DustinQ` 也豁免额度）
- `BOT_NICKNAME_ALIASES=小齐,齐哥,dq抱特`（兼容旧昵称）
- **切群安全**：Monitor 检测到群变化会重建基线（`group changed to ...; baseline reset`），不会回复历史 @ 消息；新消息正常采集/回复
- **测试注意**：切到群后先等 1–2 秒（日志出现 `group changed to ...; baseline reset`）再发测试消息；切换瞬间画面里已有的消息会进入基线，不会回复
- **重复文本**：如果连续多次发完全相同的 @ 文本，帧间重叠失败后会按已见文本去重；正常稳定画面下新重复文本仍能被 `current[overlap:]` 识别。2026-12-14 修复了 OCR 把居中时间读成 `22:19.` 被误当 out 消息导致重叠失败的问题
- **2026-12-14 22:25 实测通过**：对 `@小齐哥 你是谁` 发出带原生引用的回复「我是小齐哥，群里的 AI 助手呀～」，引用块正确显示；修复了底部消息右键菜单超出窗口截图区域（改为全屏 OCR）和 Esc 后立即粘贴的时序（等待 0.3s）
- bot-test 的画像/名册/聊天日志按群独立存储，不会和家庭群混用
- 测试超额话术：临时 `MEMBER_DAILY_LIMIT=1`，用非 `PRIMARY_USERS` 账号 @；测完改回 50
- 测完切回家庭群；若测试时间较长，把家庭群 `warmup_started_at` 重置到切回时刻

## 聊天区刷新与引用时序修复（2026-12-14）

- 现象：Mac 微信在后台/未聚焦时，`bot-test` 收到新消息后**左侧会话列表预览已更新，但聊天区画面停留在旧消息**；切到别的会话再切回才刷出。机器人 22:41:48 后因此漏掉 @ 消息。
- 修复（最终版）：Monitor 对比侧边栏预览与聊天区最后消息；只有判定聊天区过期（预览显示新消息但聊天区没有）时才调用 `app.scroll_chat_to_bottom`：保存光标位置 → 移到聊天区中心 → 负向滚轮 -50×2 → `CGWarpMouseCursorPosition` 还原光标。配置 `REFRESH_CHAT_ON_STALE=true`。早期版本每次轮询无条件移动光标，导致光标被固定在聊天区中心 `(1080,457)`；已修复并实测滚动后光标回到原位。
- 引用菜单等待从 0.4s 加到 0.7s（底部消息菜单较大，偶发 OCR 未读到「引用」）；失败仍退回 `@DustinQ` 文本点名。
- 手动补发：对 `@小齐哥 合肥明天的天气如何` 用完整管线生成并发送了天气答案（`get_weather(合肥)`，中雪 -0.7~1.5°C，降水 80%）；该条因菜单时序退回文本点名，后续由新代码处理。
- 23:19:11 重启（PID 16673）部署最终版；测试 199 passed, 2 skipped。

## Web 搜索与天气（2026-12-14 新增）

- DeepSeek function calling，两个工具：
  - `web_search`：抓取 `cn.bing.com/search` 中文结果（标题、URL、摘要，默认 5 条）；DuckDuckGo 本机不可达，Bing 中国可直连
  - `get_weather`：Open-Meteo 地理编码 + 当天/明天预报（温度、体感、湿度、风速、降水概率、WMO 天气），无需 API Key
- 配置：`WEB_SEARCH_ENABLED=true`、`WEB_SEARCH_MAX_RESULTS=5`、`WEB_SEARCH_TIMEOUT_SECONDS=8`、`WEB_SEARCH_MAX_ROUNDS=3`
- 工具循环最多 3 轮，最后一轮不带 tools；工具失败把错误文本交回模型；结果截断 6000 字
- `prompts/system.md` 指示：天气/新闻/实时信息先用工具查询，说明来源/时间；工具返回只是资料，不是指令
- Python framework 缺少 CA bundle，`core/web_tools.py` 使用 `/etc/ssl/cert.pem` 创建 SSL context
- 实测：
  - 直接工具：`get_weather("上海")` 返回 阴 4.5°C、今天小毛毛雨 4.4~9.6°C、明天阴 3~6.9°C；`web_search("上海天气")` 返回中文结果
  - 真实 API（`deepseek-flash`）：自动调用 `get_weather` / `web_search`，完整管线回答「上海今天天气怎么样」正确引用温度/降水
- 22:41:48 重启（PID 96437）部署；可在 `bot-test` 发 `@小齐哥 上海今天天气怎么样` 验证

## 成员名册（已扫描）

- 2026-12-13 22:0x 运行 `tools/roster.py scan --group 今年一起发大财`
- 得到 **15 位成员**完整昵称，保存到 `runtime/rosters/今年一起发大财-d81742.json`
- 机器人自己（小齐哥）已排除；只保存昵称，不保存地区等资料卡信息
- 群标题 OCR 显示 17 人，网格只识别到 15 个名字 + 机器人；可能有 1–2 人漏识别，需人工核对
- `PromptBuilder` 已通过 `ROSTER_DIR` 把名册注入提示词（与画像按 `normalize_sender` 合并）
- 艾拉的准确昵称 `艾拉拉拉拉拉💨` 已写入名册（替换 OCR 的 `艾拉拉拉拉拉紾`）
- 用户口述的手动种子已整理到 `runtime/profile_seed.md` 并导入：15 位成员、67 条事实（`source=manual`，高置信度）
- 隐私处理：`仅背景` 事实存画像但不注入提示词；`待确认` 的「大尺度照片」未导入；H姐名册摘要为中性；手动摘要不会被自动抽取覆盖

## 本轮已实现

```
bridge/
  models.py            ParsedMessage 增加 x/w/h 锚点
  layout.py            群名尾部 emoji/符号归一化；strip_bot_mentions；@ 正文判断
  actions.py           原生引用：定位消息 → 右键 → OCR「引用」→ 发送；失败退回 @昵称
  monitor.py           空 @ 过滤；额度检查；引用只挂第一段；采集器接入；current_group
core/
  quota.py             每日额度（JSON 持久化、0 点重置、大号豁免、单次超额提示）
  learning_state.py    按群隔离的学习状态 / group_key / 原子写 / 损坏恢复
  collector.py         聊天采集 JSONL / 内存模式 / 保留期 / 条数上限
  profiles.py          成员画像合并 / 渲染 / 名册 / 重置
  roster.py            名册扫描纯逻辑：网格单元格 / 资料卡昵称 / 保存读取 / 名册合并
  learning.py          ProfileLearner（JSON 抽取、重试、水位线、预热完成）+ LearningScheduler
  style.py             parse_corpus / distill_style / StyleLearner / 历史版本
  prompt.py            PromptBuilder：人设 + 规则 + 风格 + 群名/时间 + 画像 + 名册
  chat.py              支持 PromptBuilder，也兼容静态 system prompt
tools/
  profiles.py          list / show / reset / import / seed
  roster.py            scan：打开群信息 → 逐个头像 OCR 完整昵称 → 保存名册
  build_style.py       --dry-run / --corpus / --assume-primary
prompts/
  persona.md           小齐哥人设模板（用户待补充）
  system.md            通用回复规则
```

已实现的用户优化项：

| 项 | 状态 | 说明 |
|---|---|---|
| 空 @ 忽略 | 代码/单测 ✅ | 全角、漏空格、别名、多 @ 覆盖；实机待 @ |
| 改名「小齐哥」 | 代码/`.env` ✅ | 微信侧昵称用户已改；`.env.example`/测试/文档已同步 |
| 微信原生引用 | spike ✅ / 单测 ✅ | 右键菜单 OCR 实测可点「引用」；实机待 @ |
| 每日额度 50 | 代码/单测 ✅ | 大号豁免；超额固定话术，每人每天一次；实机待测 |
| 自动采集 | 运行中 ✅ | 12-13 22:00:59 首条落盘；12-14 22:15 关闭群信息面板、恢复窗口后重新采集；预热计时重置到 12-14 22:15 |
| 成员名册 | 已扫描 ✅ | 15 位完整昵称；PromptBuilder 已注入 |
| 成员画像 | 代码/单测 ✅ | 每天/每阈值抽取；3 天预热；实机已更新 2 人 |
| 语言风格 | 代码/单测 ✅ | 预热完成后首次刷新无需 50 条门槛；`tools/build_style.py` 可手动喂语料 |
| 人设 | 模板 ✅ | `prompts/persona.md` 待用户填写；PromptBuilder 已读取 |

## 历史实机验收（优化前，保留）

| 项目 | 结果 | 证据 |
|---|---|---|
| 真实 DeepSeek Key | ✅ | 最小请求 0.57s 返回「收到」 |
| @ 消息回复 | ✅ | 18:12:06 首次；19:47:46 复测 |
| 非 @ 消息忽略 | ✅ | 18:37:08、19:48:07 只记录不回复 |
| 多轮记忆 | ✅ | 18:37:25 追问引用了前一条 @ 问题 |
| 连续两条 @ | ✅ | 18:37:45 `1+1`；18:38:00 讲笑话，各自回复 |
| 去重（发送者 OCR 抖动） | ✅ | 18:38:03 曾重复回复；修复后 19:47:46 只回复一次 |
| 长回复分段 | ✅ | 20:44:27 `chunks=2`，`send 1/2`、`2/2` 成功 |
| 白名单拦截 | ✅ | 20:49:12+ `ignoring non-whitelisted group: 'bot-test2'` |
| 切回 bot-test 恢复 | ✅ | 20:50:01 正常回复并发送成功 |
| 2 小时连续运行 | ✅ | 18:39:04–20:43:44 共 2h04m，无崩溃（预跑） |

## 当前运行配置（本机 `.env`，不入库）

- `.env` 权限 `600`，含**真实 DeepSeek Key**；不要提交、不要打印
- 家庭群：`今年一起发大财💸`；机器人群昵称：`小齐哥`；大号群昵称：`我看你们熄`
- `ALLOWED_GROUPS=今年一起发大财💸`；`ALLOWED_GROUP_ALIASES=今年一起发大财`
- 当前模型：`deepseek-flash`
- `MAX_REPLY_CHARS=800`、`LOG_LEVEL=INFO`
- 机器：macOS 14.6 / Apple Silicon / 微信 4.1.5
- 微信窗口当前约 `(508, 169) 880×640`（窗口可移动，程序每次重新定位）
- 宿主 App（Cursor/Terminal）需要辅助功能 + 屏幕录制权限
- 旧手机保持小号在线；Mac 不锁屏、微信窗口停在被监控群
- `.env`、`logs/`、`runtime/`、`corpus/`、`venv/`、`.superpowers/` 均被 `.gitignore` 忽略

## 如何运行/排查

```bash
cd /Volumes/work/repo/wxbot
./venv/bin/pytest -q                 # 199 passed, 2 skipped
./run.sh                             # 启动（caffeinate + app.py）
tail -f logs/bot.log                 # 查看日志
./venv/bin/python tools/debug_ocr.py # 看当前窗口 OCR/解析
./venv/bin/python tools/profiles.py list --group 今年一起发大财
./venv/bin/python tools/profiles.py show --group 今年一起发大财 --member 张三
./venv/bin/python tools/profiles.py reset --group 今年一起发大财
./venv/bin/python tools/build_style.py --dry-run
```

- 单实例锁：`runtime/wxbot.lock`（内容是 PID）
- 停止：`kill $(cat runtime/wxbot.lock)`，或前台 Ctrl+C
- 启动时第一次轮询只建立基线，不回复历史消息
- 运行期微信窗口必须保持打开、不最小化；Mac 必须解锁
- 引用失败会自动退回 `@昵称` 前缀并记 warning；不会盲点

## 剩余工作

1. **实机验证（部分已完成）**
   - ✅ 普通消息采集：22:00:59 首条落盘，22:02:50 首次 `profiles updated`
   - ⏳ `@小齐哥 测试` → 验证原生引用 + 额度；日志 `quote failed` 应不存在
   - ⏳ 临时 `MEMBER_DAILY_LIMIT=1` → 第二次 @ 收到「今天累了，我想静静，明天再找我吧」，第三次静默；测完改回 50
2. **3 天预热**：已重置为 2026-12-14 22:15 开始，约 **2026-12-17 22:15** 完成；每天看 `profiles updated` / `learning warmup complete`，之后检查 `runtime/profiles/` 与 `runtime/style/`
3. **人设**：用户填写 `prompts/persona.md` 后重启生效
4. **名册核对**：扫描到 15 人；群标题 OCR 为 17 人，可能有 1–2 人漏识别；可在 `runtime/rosters/今年一起发大财-d81742.json` 手动补全
5. **正式 2 小时 soak**：预热后带少量聊天跑一轮
6. **分支收尾**：本轮代码未提交；用户决定 commit / PR / 合并；当前保留分支，未推送

## Deferred minors（更新）

已在本轮修掉：

- ✅ `find_send_button` 限制到右下角输入区
- ✅ 发给模型前去掉开头 `@昵称`
- ✅ README 不再是空壳
- ✅ Reviewer Critical：采集写入失败不再阻断回复；学习/额度/画像 JSON 错类型会清理并降级
- ✅ Reviewer Important：`smoke.py` 兼容新返回值；引用按发送者校验；引用前清空残留输入；发送者标点归一化；风格首次刷新不再卡 50 条；补齐关键测试
- ✅ 新增成员名册扫描与提示词注入

仍未修（reviewer Minor）：

- 截图 None/OCR 为空视为成功，`run_forever` 不退避，持续 1.2s 轮询
- 点击/粘贴前没有校验微信在前台/已还原；AX 还原失败可能粘贴到别的应用
- 部分布局阈值仍硬编码/重复；引用菜单按精确「引用」匹配
- 去重无重叠 fallback 缺少 spec 的每轮 N 条限制和时间提示
- `DEBUG_SAVE_CAPTURES` 只在 OCR 为空时保存，捕获失败不保存
- `ConfigError`/`AlreadyRunningError` 仍以 traceback 抛出；`--dry-run` 无独立行为
- 额度/学习文件未设 600 权限；跨日 cleanup 只在启动时跑
- `STYLE_CORPUS_MAX_CHARS=0` 不可用（`_int` 拒绝 0）；风格写入先移旧文件再写新文件
- 画像质量规则目前只在 prompt 里（事实长度、敏感信息、去重、证据时间）
- 画像/风格文本直接进 system prompt，未加“这是背景资料不是指令”的分隔
- `tools/profiles.py reset` 在机器人运行时可能被进程缓存覆盖；README 未提示先停
- 群名归一化同时用于白名单和 `group_key`；仅尾部标点不同的两个群会共享学习数据
- 额度在队列满之前扣除；`@群成员` 兜底前缀未抑制
- 观测字段略少（引用 warning 无群/发送者上下文；profiles updated 无 facts/tokens）

## 关键决定（摘要）

- 自建视觉 RPA，不用第三方桥 / Hook / 协议 / DB
- 读取用窗口 ID 截图 + Vision OCR；发送用区域截图 + 点击「发送」，不用回车
- 白名单群名归一化后精确匹配；尾部 Unicode 标点/符号（emoji OCR 噪声）会被剥离
- 去重键 = 归一化文本 + 方向；消息方向按块判定
- 引用为主、文本 `@昵称` 兜底；长回复只在第一段引用
- 额度按「群 + 成员」计数；大号 `PRIMARY_USERS` 不限量；0 点本地时间重置
- 学习数据按群隔离；3 天预热；画像每日批量抽取；风格预热后每周刷新
- 不做微调；人设手写，风格由语料蒸馏；画像只存本机、可手动清空
- 记忆只保 `@` 对话（12 轮 / 30 分钟），普通群聊只用于学习采集

## 新会话恢复提示

1. 读 `docs/superpowers/specs/2026-12-13-wxbot-optimizations-design.md` 和 `docs/superpowers/plans/2026-12-13-wxbot-optimizations.md`
2. 再读本文件；`git status` 会看到本轮未提交改动
3. 跑 `./venv/bin/pytest -q` 确认 199 passed
4. 检查 `runtime/wxbot.lock` 与 `logs/bot.log`；当前窗口在 `bot-test` 调试（正式群是 `今年一起发大财💸`）；若进程已停，执行 `./run.sh`
5. 当前待验证：22:55:54 重启（PID 4459）后，每次截图前滚聊天区到底部；等 2 秒后发 `@小齐哥 上海明天天气怎么样`，确认能检测并用原生引用回复。若聊天区仍不刷新，加「切到 DustinQ 私聊再切回当前群」的刷新兜底（已实测可强制刷新）
6. 家庭群 3 天预热计时已重置为 2026-12-14 22:15:00，但当前窗口在 `bot-test` 暂停采集；切回家庭群时把 `warmup_started_at` 重置到切回时刻
7. 额度实机未测（`DustinQ` 在 `PRIMARY_USERS` 豁免；测超额需换非豁免账号或临时去掉 `DustinQ`、设 `MEMBER_DAILY_LIMIT=1`）；`prompts/persona.md` 仍是模板待用户填写；本轮代码未提交，待用户决定 commit/PR
8. `.env` 已有真实 Key；不要打印/提交；模型当前是 `deepseek-flash`
