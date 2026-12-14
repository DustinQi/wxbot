# wxbot 优化设计：引用、额度、改名与自学习子系统

- **日期**：2026-12-13
- **状态**：草稿，待用户确认
- **关联文档**：
  - `docs/superpowers/specs/2026-12-13-wxbot-design.md`（原始设计）
  - `docs/superpowers/plans/2026-12-13-wxbot.md`（原始实现计划）
  - `docs/wxbot-progress.md`（当前进度）
- **目标环境**：macOS 14.6、微信 4.1.5、Python 3.11、DeepSeek API

## 1. 意图与背景

wxbot 已能在测试群 `bot-test` 稳定完成「看消息 → @ 检测 → DeepSeek 回复 → 点击发送」。接下来要进入 12 人的家庭群，因此需要解决五类体验/成本/个性化问题：

1. **归属感**：多人同时 @ 时，提问者要知道哪条回复是给自己的 → 微信原生引用。
2. **成本控制**：大号不限量，其他成员每日 50 次，0 点重置。
3. **身份**：机器人改名为「小齐哥」，不再是 `dq抱特`。
4. **说话像大号、但不是大号**：模仿大号语言风格，同时拥有独立背景人设；支持喂语料，并要求自动、自进化。
5. **认识家人**：通过群聊自动了解 12 位成员的背景、身份、爱好，用于个性化回复；拉群后先搜集学习约 3 天。

已确认的产品决定：

- 空 @（去掉 @ 和空白后无正文）直接忽略。
- 使用**微信原生引用**，不做纯文本点名作为主方案。
- 超额固定回复：`今天累了，我想静静，明天再找我吧`
- 机器人群昵称改为 `小齐哥`（用户已在微信侧修改，`.env` 的 `BOT_NICKNAME` 已改为 `小齐哥`）。
- 学习方案采用「本地语料 + 提示词蒸馏」，不做微调。
- 成员画像和语言风格都要自动化、持续自进化；大号的人设文档由用户提供。

**已通过 UI spike 验证（2026-12-13）**：微信 4.1.5 消息右键菜单可被 OCR 识别，菜单含「引用」；点击「引用」后输入框出现引用块，粘贴并点「发送」后，引用内容与回复一起发出。测试群实际发送成功（引用 `@dq抱特 回到测试群了吗？`，回复「引用功能测试」）。

## 2. 目标 / 非目标 / 反目标

### 2.1 目标

1. 机器人对群内 @ 消息的回复默认带微信原生引用；引用失败时退回文本点名并记录警告。
2. 非大号成员每日 50 次对话额度，本地时间 0 点重置；超额当天首次回复固定话术，之后静默。
3. 全仓库统一改名 `小齐哥`，支持 OCR 别名。
4. 空 @ 忽略，不调用模型、不占用额度、不进记忆。
5. 语言风格自动从大号语料中蒸馏，定期刷新，生成可读的 `runtime/style/<group_key>/profile.md`。
6. 成员画像被动采集、批量抽取、持续合并；大号发言也用于风格学习。
7. 拉群后 3 天为学习预热期：每天增量学习，第 3 天做一次整合；之后持续自进化。
8. 所有学习数据只存本机；可配置保留期、排除成员、手动查看/清空。
9. 学习失败不影响正常回复；所有学习动作有日志、可观测。
10. 保持现有 77+ 测试通过，并为新功能补单元测试。

### 2.2 非目标（v1）

- 不微调模型、不训练本地模型、不引入向量数据库/Embedding 检索。
- 不读取微信数据库、不导出历史聊天、不自动滚动加载更早消息。
- 不同时监控多个群；一次仍只监控当前打开的群。
- 不读图片/语音/视频/文件内容。
- 不让机器人冒充大号本人；不做自动加好友/拉群/群发。
- 不做 Web UI；查看/编辑画像用命令行工具。
- 不承诺「离线期间」的群聊也能学到；只学机器人运行且窗口停在该群时看到的消息。

### 2.3 反目标

- 引用失败时静默发送，导致提问者仍不知道回复给谁。
- 超额后每条都回「今天累了…」造成刷屏。
- 画像把猜测当事实，或记录健康、财务、政治、宗教、性取向等敏感推断。
- 把原始聊天、画像、API Key 提交到仓库或上传到 DeepSeek 以外的服务。
- 机器人自称是大号，或模仿大号到让家人误认。

## 3. 约束与现状

- 读取：窗口 ID 截图 + Vision OCR + 布局解析；发送：区域截图 + OCR 定位按钮 + CGEvent。
- 运行期微信窗口必须停留在被监控群、不最小化；Mac 解锁。
- 现有模块：`bridge/monitor.py` 轮询与待处理队列；`bridge/actions.py` 发送；`core/chat.py` 模型调用；`core/memory.py` 每群记忆；`config.py` 配置。
- 现有测试基线：`./venv/bin/pytest -q` → 77 passed, 2 skipped。
- `.env` 含真实 Key，已被 gitignore；不得打印/提交。
- 机器人进程当前未运行。

## 4. 方案选择

| 决策点 | 备选 | 结论与原因 |
|---|---|---|
| 回复归属 | 原生引用 / 文本点名 / 混合 | **原生引用为主，文本点名兜底**。spike 已验证原生引用可行；文本兜底保证引用失败时不丢归属。 |
| 额度存储 | 内存 / JSON / SQLite | **JSON 原子文件**。单进程、数据极小；JSON 可读、易测试。SQLite 过重。 |
| 风格学习 | 微调 / RAG few-shot / 提示词蒸馏 | **提示词蒸馏**。DeepSeek 无需微调；语料只生成一份可审阅的 style profile；成本低、可控。RAG 留作以后。 |
| 画像学习 | 主动问答 / 手动维护 / 被动抽取 | **被动抽取 + 手动编辑/导入**。不打扰家人；抽取结果可审阅修正。 |
| 学习触发 | 每条消息调用 / 定时批量 | **定时 + 阈值批量**。避免每条消息都产生 token；日级更新符合家庭群节奏。 |
| 学习执行 | 主循环内同步 / 后台线程 | **后台 daemon 线程**。抽取可能耗时数秒到数十秒，不能阻塞看消息/回复。 |

## 5. 详细设计

### 5.1 空 @ 忽略

- 在 `bridge/layout.py` 增加：

```python
def strip_bot_mentions(text, nickname, aliases=()) -> str
def has_mention_content(text, nickname, aliases=()) -> bool
```

- `strip_bot_mentions`：先 `NFKC` 归一化，去掉 `@` 与昵称之间可能存在的空白（OCR 漏空格/多空格），删除所有 `@nickname` / `@alias` 片段，保留其余正文与换行；返回值去掉首尾空白。
- `has_mention_content`：`normalize_text(strip_bot_mentions(...))` 非空。
- `monitor._capture_new()`：`mentions_bot` 命中后，若 `has_mention_content` 为假：
  - 记 `info`：`ignoring empty mention from <sender>`；
  - 不入队、不调模型、不计额度、不进记忆。
- 有正文的消息：入队前把 `text` 替换为 `strip_bot_mentions` 的结果（修复原始 spec 7.3「去掉开头 @昵称」）；日志保留原始文本（截断）。
- 多行消息、多个 @、别名、全角 ＠、OCR 漏空格都要覆盖。

### 5.2 改名「小齐哥」

- `.env.example` 默认 `BOT_NICKNAME=小齐哥`；建议 `.env` 增加 `BOT_NICKNAME_ALIASES=小齐,齐哥`（只影响 @ 检测，不影响发送）。
- 更新测试中的机器人昵称与合成消息；保留历史 OCR fixture 中的 `@dq抱特` 仅作为真实截图文本时不做改写。
- 更新提示词、README/进度文档、工具默认文案。
- 验收时由大号在群里发 `@小齐哥 …` 确认检测成功；旧的 `@dq抱特` 历史消息不会被回复（启动基线）。

### 5.2.1 群名 emoji / OCR 噪声归一化

- 家庭群名 `今年一起发大财💸` 实测被 OCR 读成 `今年一起发大财》%`（尾部 emoji 变成标点/符号）。
- `normalize_group_name` 在去掉成员数括号后，继续去掉**尾部** Unicode 标点（P*）和符号（S*）字符，再做精确匹配。正文匹配仍然精确：`家庭群2` 不会命中 `家庭群`。
- 配置里的白名单名同样走这个归一化，所以 `今年一起发大财💸` 与 `今年一起发大财》%` 都能匹配。
- `.env` 可同时设置 `ALLOWED_GROUP_ALIASES=今年一起发大财` 作为额外保险。
- 测试覆盖：emoji 噪声匹配、带数字群名不误匹配、尾部正常标点群名仍精确。

### 5.3 原生引用回复

#### 5.3.1 数据与接口

- `bridge/models.py` 的 `ParsedMessage` 增加锚点信息：`x: float`、`w: float`、`h: float`（第一条文本行的 bbox），保留 `y`。用于发送时重新定位目标消息。
- `bridge/actions.py`：

```python
@dataclass(frozen=True)
class QuoteTarget:
    sender: str
    text: str       # 原始消息全文
    y: float        # 采集时的 y 提示

def find_quote_menu_item(rows) -> OcrRow | None
def locate_quote_target(rows, image_width, image_height, chat_pane_x_ratio, target) -> OcrRow | None

class Sender:
    def send_text(self, text: str, quote: QuoteTarget | None = None) -> bool
```

#### 5.3.2 发送流程

1. 取窗口、激活、还原、等待（沿用现有流程）。
2. 若有 `QuoteTarget`：
   1. 区域截图 + OCR（当前屏幕）。
   2. 重新定位目标消息：在聊天区内找「方向为 in、文本匹配」的气泡行。匹配用 `normalize_text` 后的第一行；若第一行过长/被 OCR 拆行，取最长可匹配前缀（≥4 字）。多个候选时取 `|row.y - target.y|` 最小者；若最小距离超过阈值（例如半个聊天区高度）视为找不到。
   3. 右键气泡中心 → 等 0.4–0.6s → 区域截图 + OCR → 找文本归一化后恰为 `引用` 的菜单项。
   4. 点击「引用」→ 等 0.5s → 截图确认输入区出现引用块（OCR 行包含目标文本或 `sender：` 前缀）。
   5. 引用成功：**不执行清空输入框**，直接粘贴回复。
   6. 任一步失败：按 Esc 关闭菜单/引用，清空输入框，退回纯文本发送，并在回复前加 `@{sender} `（可配置）；记 `warning`。
3. 无 `QuoteTarget` 或引用失败兜底：沿用现有「清空输入框 → 粘贴 → 点发送」流程。
4. 点「发送」前的按钮定位改为**只在底部输入区**找：`row.y >= INPUT_AREA_RATIO * image_height` 且 `row.x + row.w/2 >= chat_left + 0.55 * chat_width`。这同时修掉评审遗留的「消息气泡恰好是『发送』」误命中。
5. 发送验证沿用：右侧出现回复文本前缀，且输入区没有该文本。引用块不影响验证。
6. 第一次失败后点击「发送」重试一次；仍失败则返回 False，清空输入。
7. **分段回复**：长回复被 `MAX_REPLY_CHARS` 切成多段时，只对**第一段**做引用（或兜底 `@{sender} ` 前缀）；后续分段按普通消息发送。第一段失败则停止后续分段（沿用现有行为）。一次回复只做一次右键引用，避免重复引用和多次菜单操作。

#### 5.3.3 配置

```dotenv
QUOTE_MODE=native          # native | text | off
QUOTE_FALLBACK_MENTION=true
```

- `native`：尝试原生引用，失败退回文本点名。
- `text`：始终用 `@{sender} ` 前缀，不做右键。
- `off`：不引用、不加前缀。

#### 5.3.4 额度提示也走引用

超额固定话术同样是一个「回复」，如果目标消息还能定位，就带引用发送；失败则纯文本点名发送。这样成员能明确知道额度提示是给自己的。

### 5.4 每日额度

#### 5.4.1 数据结构与接口

新增 `core/quota.py`：

```python
@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    primary: bool
    used: int
    limit: int
    send_notice: bool   # 当天首次超额

class QuotaStore:
    def __init__(self, path, daily_limit, primary_users, clock, logger)
    def check_and_consume(self, group, sender) -> QuotaDecision
```

存储文件 `runtime/quota.json`：

```json
{
  "date": "2026-12-13",
  "counts": {"bot-test\u001fDustinQ": 3},
  "notified": {"bot-test\u001f张三": true}
}
```

- `\u001f` 为分隔符，避免群名/昵称包含普通分隔符。
- 每次检查前比较本地日期；跨日则清空 `counts` 与 `notified`。
- 写文件用「临时文件 + `os.replace`」，权限 600（能设置则设置）。
- 文件损坏：备份为 `quota.json.corrupt-<ts>`，重置空表并记 warning。
- 主循环单线程，无需锁；测试注入 `clock`。

#### 5.4.2 语义

- 大号（`PRIMARY_USERS`，逗号分隔，按 `normalize_text` 精确匹配）：
  - 不限量、不计数、不提示。
- 其他成员（含发送者为空/`群成员`）：
  - 在「通过空 @ 检查、准备入队调用模型」时计数 +1。
  - 模型失败/发送失败**不退额度**（token 可能已消耗）。
  - 未超额：正常入队。
  - 超额：当天首次 → 返回 `send_notice=True`，由 monitor 发送固定话术；之后 → 静默丢弃并记 info。
- 额度按「群 + 成员」隔离，为以后多群留结构。
- 同昵称多人无法区分：以 OCR 昵称为准，文档记录该限制。

#### 5.4.3 配置

```dotenv
PRIMARY_USERS=DustinQ        # 必填；大号在群里的昵称，可逗号分隔
MEMBER_DAILY_LIMIT=50
QUOTA_NOTICE_ENABLED=true
QUOTA_FILE=runtime/quota.json
```

- **v1 额度始终启用，不提供关闭开关**；启动时若 `PRIMARY_USERS` 为空：直接 `ConfigError`，避免全员被限额或大号被误限。测试时可把 `MEMBER_DAILY_LIMIT` 调大，而不是关功能。
- 固定话术常量：`今天累了，我想静静，明天再找我吧`

#### 5.4.4 monitor 集成顺序

```
新消息 → direction=in → 空 @ 检查 → 额度检查 → 入队 → 回复/引用发送
```

额度提示不进入待处理队列，直接尝试发送一次；发送失败只记日志，不重试到刷屏。

### 5.5 学习子系统（人设 / 风格 / 成员画像）

#### 5.5.1 总体结构

```
bridge/monitor.py
  └─ 每条新 in 消息 → ChatCollector.append()   (同步、只写本地 JSONL)
        └─ runtime/chat_log/<group_key>/YYYY-MM-DD.jsonl

core/learning.py（后台 daemon 线程，LearningScheduler）
  ├─ ProfileLearner：按时间/条数阈值批量抽取 → runtime/profiles/<group_key>.json
  └─ StyleLearner：预热期第 3 天 + 之后每周 → runtime/style/<group_key>/profile.md

core/prompt.py
  └─ PromptBuilder：persona + style + 当前群名/时间 + 提问者画像 + 群名册 + 规则

core/chat.py
  └─ 使用 PromptBuilder 组装 system prompt
```

- 学习线程只做文件读写 + DeepSeek 调用，不碰微信 UI，不影响监控主循环。
- 所有学习异常捕获后记日志，下一周期重试；绝不让主进程崩溃。
- 学习使用独立的 DeepSeek 客户端实例（同一配置），避免与回复请求互相影响。

#### 5.5.2 数据文件

| 路径 | 内容 | 保留 |
|---|---|---|
| `runtime/chat_log/<group_key>/YYYY-MM-DD.jsonl` | `{ts, group, sender, text}`，只存当前监控群的 in 消息 | 默认 180 天或 20 万条，先到者清理 |
| `runtime/profiles/<group_key>.json` | 成员画像（结构化事实） | 持久，手动清空 |
| `runtime/style/<group_key>/profile.md` | 蒸馏后的风格指南 + 示例 | 覆盖更新，保留最近 5 个历史版本 |
| `runtime/style/<group_key>/history/` | 旧风格文件 | 最近 5 个 |
| `runtime/learning_state.json` | 按群保存的水位线、预热开始/完成时间、上次刷新时间 | 持久 |
| `corpus/`（可选，gitignore） | 用户显式提供的全局风格语料 | 用户管理 |

`<group_key>`：归一化群名的安全化写法（非法路径字符替换为 `_`，最多 40 字）加 `-` 和群名 SHA1 前 6 位；文件内部同时保存原始群名。学习**只消费当前监控群**的聊天日志和画像；`corpus/` 是用户显式提供的全局风格语料，可用于任意群。重置工具按群清理。

画像 JSON 结构：

```json
{
  "group": "家庭群",
  "members": {
    "张三": {
      "summary": "一句话概括",
      "facts": [
        {
          "text": "喜欢钓鱼",
          "evidence": "张三：周末又去钓鱼了",
          "source_ts": "2026-12-14T10:00:00+08:00",
          "confidence": 0.9,
          "first_seen": "...",
          "last_seen": "..."
        }
      ],
      "updated_at": "..."
    }
  },
  "updated_at": "..."
}
```

- `summary` 由抽取结果生成，最多 100 字；`facts` 每人最多 50 条、总字符不超过 2000。
- 冲突：同一主题的新事实覆盖旧事实（保留 `last_seen` 较新者），并在日志记录；不做复杂推理。
- 去重：事实文本归一化后相同或高度相似（前缀/包含）不重复添加。
- 手动编辑：`tools/profiles.py show/list/edit/reset`；JSON 可直接改，工具负责校验。

#### 5.5.3 聊天采集

- `ChatCollector`：
  - monitor 对每条新 in 消息调用 `append(group, sender, text, ts)`；非 @ 消息也采集。
  - 写每日 JSONL；`ts` 用本地时区 ISO8601。
  - 跳过空文本、系统消息（布局层已过滤）、机器人自己（direction=out）。
  - 排除名单 `LEARNING_EXCLUDED_MEMBERS` 中的成员不写入。
  - 启动与跨日时清理过期日志；单文件按天切分，避免无限增长。
- 已知限制：只能看到当前群窗口内的消息；离线/切群/锁屏期间的消息学不到。需要历史冷启动时，用户可提供简单行格式的聊天文本（`昵称: 内容` / `[昵称] 内容`），走 `tools/profiles.py import --format=text`；微信原生导出格式不在 v1，需要解析器时按样例另加。

#### 5.5.4 成员画像抽取（ProfileLearner）

- 触发条件（满足其一）：
  - 距上次抽取 ≥ `PROFILE_REFRESH_HOURS`（默认 24h），且自水位线以来有新消息；
  - 新消息数 ≥ `PROFILE_BATCH_MESSAGES`（默认 200）。
- 每次处理：
  1. 从 `runtime/chat_log/<group_key>/` 读取水位线之后的消息，取最近 `PROFILE_BATCH_MESSAGES` 条（默认 200，上限 600），总字符上限 `PROFILE_BATCH_CHARS`（默认 40000）。
  2. 读取当前 group 画像的 `summary` + `facts` 作为上下文（不带 evidence 原文，减少 token）。
  3. 调用 DeepSeek，要求只输出 JSON：

```json
{
  "members": {
    "张三": {
      "summary": "一句话",
      "facts": [
        {"text": "喜欢钓鱼", "evidence": "周末又去钓鱼了", "confidence": 0.9}
      ]
    }
  }
}
```

  4. 抽取规则（写进 prompt）：
     - 只记录成员**明确说出**的身份、关系、称呼、爱好、近况、习惯。
     - 不推测；不记录敏感信息（健康、财务、政治、宗教、性取向等），除非成员自己明确说且对家庭对话有必要。
     - 事实要短（≤30 字），可带一句证据原文（≤60 字）。
     - 与现有画像重复的不再输出；冲突时输出新事实。
  5. 合并：按成员名归一化匹配；追加新事实、更新 `last_seen`；超过条数/字符上限时删除最旧或最低置信度的。
  6. 原子写回；推进水位线；记录 `profiles updated: members=N facts=+M skipped=K tokens=...`。
  7. JSON 解析失败：重试一次；仍失败则本周期跳过，水位线不推进。
- 预热期：
  - `LEARNING_WARMUP_DAYS=3`（默认）。第一次启动学习时记录 `warmup_started_at`。
  - 前 3 天按 24h 增量抽取；每次抽取都会把现有画像 summary/facts 作为上下文并合并，因此日常抽取本身就是增量整合，v1 不再额外做一次全量整合。
  - 预热完成由预热期结束后的第一次成功抽取设置（`warmup_complete=true`，日志 `learning warmup complete`）；如果群里持续没有新消息，完成时间相应顺延。
  - 之后继续按日增量更新，不重置。
- 吞吐保护：如果积压消息超过一次处理上限，只处理最近一批，水位线推进到已处理位置；跳过的消息计数并记 warning。每日最多处理 `PROFILE_RUNS_PER_DAY`（默认 3）批，避免 token 失控。

#### 5.5.5 语言风格蒸馏（StyleLearner）

- 语料来源：
  1. `corpus/**/*.txt|md`（用户提供）；
  2. `runtime/chat_log/<group_key>/` 中大号的发言（`PRIMARY_USERS`）。
- 解析格式（工具支持）：
  - 每行 `昵称: 内容` / `昵称：内容`；
  - 每行 `[昵称] 内容`；
  - 纯文本文件视为主角本人消息（`--assume-primary`）；
  - 空行忽略。
- `tools/build_style.py`：
  - 读取语料，过滤出大号消息；去掉纯 @、链接、系统提示；
  - 采样/分块，单次最多 `STYLE_CORPUS_MAX_CHARS`（默认 100000 字符，可调大；用户要求不限制时设为 0 表示分块全量处理）；
  - 调用 DeepSeek，输出：
    - 语气、句长、标点/表情习惯、口头禅、称呼习惯、幽默方式、安慰方式；
    - 与家人说话的正式程度；
    - 6 组简短的「家人问 → 大号会怎么答」示例（不包含隐私事实）；
    - 总长度 ≤ 1500 字。
  - 写 `runtime/style/<group_key>/profile.md`，旧文件进 `runtime/style/<group_key>/history/`（保留 5 个）。
  - 支持 `--dry-run` 打印蒸馏结果，不写文件。
- 自动刷新：
  - 预热完成后的**首次**刷新只要有语料就执行，不要求 `STYLE_MIN_NEW_MESSAGES`；
  - 之后每 `STYLE_REFRESH_DAYS=7` 天，且大号新增消息 ≥ `STYLE_MIN_NEW_MESSAGES=50` 时刷新；
  - 失败保留旧文件，记日志；下一周期重试。
- 风格只影响「怎么说」，不影响「说什么」；人设仍由 persona 文档定义。

#### 5.5.6 人设（用户提供）

- 用户整理一份小齐哥的信息文档；实现时放到 `prompts/persona.md`（或由工具从用户文档导入）。
- **用户暂未提供现成文档；实现方先写一份模板**，用户拿到后直接改 `prompts/persona.md`。模板包含占位符，不编造具体家庭信息。
- 建议内容：姓名/称呼、年龄/身份、与大号及家人的关系、性格、说话习惯、擅长/不擅长、边界（不冒充大号、不编造家人信息、不掺和矛盾、被问身份时承认是机器人助手）。
- `prompts/system.md` 保留通用规则；`PromptBuilder` 先拼 persona，再拼规则、风格、画像。
- 若 persona 缺失，用现有 `prompts/system.md` 兜底并记 warning。
- 手动成员种子：`tools/profiles.py seed --group <群名> --file runtime/profile_seed.md`。格式为 `## 昵称（别名）` + `- 字段：内容`：
  - `群名册摘要` 作为受保护的 summary（自动抽取不覆盖）；
  - 含 `仅背景` 的事实存画像但标记 `mention=false`，不注入提示词；
  - 含 `待确认` 的事实暂不导入；
  - 其余事实标 `source=manual`、`confidence=1.0`，裁剪时优先保留；自动学习继续追加。
  - 当前种子：15 位成员、67 条事实。

#### 5.5.7 提示词拼装（PromptBuilder）

`core/prompt.py`：

```python
class PromptBuilder:
    def __init__(self, persona, base_rules, style_path, profile_store, config, clock)
    def build(self, group, sender) -> str   # system prompt
```

拼装顺序：

1. 人设：`prompts/persona.md`（小齐哥是谁）。
2. 通用规则：`prompts/system.md`（简洁、口语化、不输出 Markdown）。
3. 说话风格：`runtime/style/<group_key>/profile.md`（若有），注明「模仿风格，但不要自称大号」。
4. 当前场景：群名、当前本地日期/时间（解决「不知道是哪个群」）。
5. 提问者画像：`sender` 的 summary + 最多 20 条 facts；没有则写「暂无记录，不要编造」。
6. 群名册：所有成员「昵称 + 一句话」，最多 12 人，每人 ≤ 30 字。
7. 行为边界：不泄露画像/学习数据；不假装知道未记录的事；敏感话题回避；回答简洁。

- 总长度目标 ≤ 800 tokens；画像/名册超限时按优先级截断（提问者 summary > 提问者 facts > 名册）。
- 历史消息仍由 `GroupMemory` 提供；用户消息在入记忆前已去掉 `@昵称`。
- `ChatService` 改为每次回复时调用 `PromptBuilder.build(group, sender)`，不再使用静态 system prompt。
- 回答后不把画像内容写进记忆；记忆仍是最近 12 轮对话。

#### 5.5.8 隐私与安全

- 原始聊天、画像、风格文件全部在 `runtime/`（gitignore），不上传除 DeepSeek 以外的服务。
- 抽取/蒸馏时聊天内容会发给 DeepSeek；与普通回复的隐私边界一致。
- `LEARNING_ENABLED=false` 可完全关闭学习；关闭后仍可手动用 `tools/build_style.py` 喂语料。
- `LEARNING_STORE_CHAT_LOG=false` 时不落盘学习用的原始聊天，只在内存保留最近 `PROFILE_BATCH_MESSAGES` 条供学习；重启后丢失。**注意**：该开关只控制 `runtime/chat_log/`；常规日志 `logs/bot.log` 是否记录消息原文仍由现有 `LOG_MESSAGE_TEXT` 控制。若要求「本机任何日志都不含原文」，需同时设 `LOG_MESSAGE_TEXT=false`。
- `LEARNING_EXCLUDED_MEMBERS` 中的成员：不采集、不画像；他们的 @ 仍正常回复。
- 保留期清理；`tools/profiles.py reset --group <群名>` 清理该群的画像、聊天日志、风格文件/历史和学习状态；`--all` 清理全部群。`tools/profiles.py import --format=text` 可导入简单行格式的聊天文本；微信原生导出格式不在 v1，需要时再加解析器。
- 建议用户在家庭群说明「小齐哥会看群聊来了解大家」，尊重家人知情权。
- 抽取 prompt 禁止敏感推断；画像只作为软上下文，模型不确定时应回避。
- 日志默认不打印画像事实原文；只记录条数/成员名/耗时。

#### 5.5.9 成本与容量建议（用户要求给出建议）

用户表示本地文件大小不设限；以下是建议默认值，均可配置：

| 项目 | 建议默认 | 理由 |
|---|---|---|
| 原始聊天保留 | 180 天或 200,000 条 | 12 人家庭群约 50–300 条/天；180 天约 1–5 万条、几 MB；足够画像热身且控制隐私暴露 |
| 单日日志文件 | 按天切分 | 便于清理与按水位线读取 |
| 画像/人 | 50 条事实、2000 字 | 12 人约 24 KB；注入时再截断，避免 prompt 膨胀 |
| 注入画像 | 提问者 summary + ≤20 条事实 + 12 人名册，≤800 tokens | 控制每次回复成本 |
| 单次画像抽取 | 200 条 / 40,000 字，最多 600 条 | 一次调用可控；积压按批处理 |
| 每日抽取批次 | ≤3 批 | 防 token 失控 |
| 风格语料单次 | 100,000 字符；设为 0 则分块全量 | 足够覆盖几个月发言；超大语料分块蒸馏 |
| 风格 profile | ≤1500 字 + 6 示例 | 直接进 system prompt，不宜过长 |
| 风格历史版本 | 5 个 | 可回滚 |

成本量级（deepseek-flash，按每天 200 条群消息、每天 1 次抽取估算）：抽取约 1–2 万输入 tokens/天、几百输出 tokens；风格蒸馏每周一次，约几万输入 tokens/周；相对每次回复的历史上下文，增量很小。实际以 DeepSeek 账单为准。

#### 5.5.10 可观测性

- 新增日志事件：
  - `learning collector: appended group=%s sender=%s chars=%d`
  - `profiles updated: group=%s members=%d facts=%+d skipped=%d`
  - `style refreshed: chars=%d examples=%d corpus_chars=%d`
  - `learning warmup started/complete`
  - 学习失败：`learning profile refresh failed: ...` / `style refresh failed: ...`
  - 引用失败：`quote failed: ...; falling back to text mention`
  - 额度：`quota exceeded group=%s sender=%s used=%d` / `quota notice sent`
- 不打印聊天原文；`LOG_MESSAGE_TEXT=true` 仅影响常规新消息日志，学习日志只记计数。

#### 5.5.11 学习数据的归属与重置

- **按群隔离**：聊天日志、画像、风格文件和预热/水位线状态都按 `<group_key>` 分组。采集器只写入当前监控群（机器人只能看到当前群）；`ProfileLearner` / `StyleLearner` 只读取当前群的日志和产物，不会把 bot-test 的数据带进家庭群。
- **预热按群计算**：某个群第一次开始学习时记录该群的 `warmup_started_at`；`warmup_complete` 也是该群自己的状态。切换到家庭群后从零开始 3 天预热，不会继承 bot-test 的完成标记。
- **重置语义**：`tools/profiles.py reset --group <群名>` 删除该群的：
  - `runtime/profiles/<group_key>.json`
  - `runtime/chat_log/<group_key>/`
  - `runtime/style/<group_key>/`（含 history）
  - `runtime/learning_state.json` 中该群的条目
  - 进程内的采集缓冲与画像缓存

  `--all` 清理所有群。`corpus/` 是用户显式提供的全局语料，默认不删；需要时加 `--include-corpus`。
- **官方流程**：bot-test 验收完成后执行 `tools/profiles.py reset --group bot-test`，再切换家庭群配置；家庭群从空画像、空风格、未预热状态开始。
- v1 风格按群独立；如果以后希望多个群共享同一套「大号风格」，再增加 `STYLE_SCOPE=global`，不在本期实现。
- **切群基线**：`ALLOWED_GROUPS` 可以配置多个群；当当前聊天从 A 群切到 B 群时，`MessageTracker` 重建基线并记日志 `group changed to B; baseline reset`，不会把 B 群画面里的历史 @ 当成新消息回复。

#### 5.5.12 成员名册扫描（新增）

- 目的：微信群成员网格会把长昵称截断（如 `我是…`、`一颗..`），机器人只能学到发过言的人。手动扫描一次资料卡，拿到完整昵称。
- 工具：`tools/roster.py scan --group <群名> [--roster-dir runtime/rosters]`。
- 流程：打开群信息 → 查看更多 → 逐个点击成员头像 → OCR 资料卡顶部完整昵称 → Esc → 下一个；最后关闭面板、恢复聊天页。
- 保存：`runtime/rosters/<group_key>.json`，字段 `group/scanned_at/members`；只保存昵称，不保存地区等资料卡信息；排除机器人自己。
- 注入：`PromptBuilder` 通过 `ROSTER_DIR` 读取名册，与已学习画像按 `normalize_sender` 合并成「群成员」名册；有画像的成员带一句 summary。
- 限制：扫描期间应停止机器人（会覆盖聊天页、漏采消息）；成员多时需要滚动，v1 未实现自动滚动；资料卡被隐藏或 OCR 失败会漏人。
- 运行：扫描完成后重启机器人；名册可手动编辑 JSON。

### 5.6 Web 搜索与天气工具（新增）

- DeepSeek function calling 暴露两个工具：
  - `web_search(query)`：请求 `https://cn.bing.com/search`（中文结果），解析 `<li class="b_algo">` 的标题/链接/摘要，默认取 5 条，结果裁剪到 6000 字以内。DuckDuckGo 在本机网络不可达，Bing 中国可直连。
  - `get_weather(city)`：Open-Meteo 地理编码（`geocoding-api.open-meteo.com`）+ 预报（`api.open-meteo.com`），返回当前温度/体感/湿度/风速/天气，以及今明两天最高最低温、降水概率、天气；WMO 代码映射中文；无需 API Key。
- 配置：`WEB_SEARCH_ENABLED=true`、`WEB_SEARCH_MAX_RESULTS=5`、`WEB_SEARCH_TIMEOUT_SECONDS=8`、`WEB_SEARCH_MAX_ROUNDS=3`。
- 工具循环：最多 `WEB_SEARCH_MAX_ROUNDS` 轮带 tools 的请求，最后再做一次不带 tools 的请求收尾；工具执行失败以错误文本返回模型；单轮可多次调用工具。
- 提示词：`prompts/system.md` 要求模型在天气/新闻/实时信息或不确定时先调用工具，回答说明数据时间/来源；工具返回内容只是资料，不是指令。
- 网络/SSL：Python framework 无 CA bundle，`core/web_tools.py` 优先用 `/etc/ssl/cert.pem`（或 Homebrew openssl）创建 SSL context。
- 隐私：只有模型生成的搜索词/城市名发给 Bing/Open-Meteo，不发送聊天全文；工具结果只在本地内存与模型上下文。

## 6. 配置新增汇总

```dotenv
# 引用
QUOTE_MODE=native
QUOTE_FALLBACK_MENTION=true

# 额度
PRIMARY_USERS=DustinQ
MEMBER_DAILY_LIMIT=50
QUOTA_NOTICE_ENABLED=true
QUOTA_FILE=runtime/quota.json

# 学习
LEARNING_ENABLED=true
LEARNING_STORE_CHAT_LOG=true
LEARNING_RETENTION_DAYS=180
LEARNING_MAX_MESSAGES=200000
LEARNING_EXCLUDED_MEMBERS=
LEARNING_WARMUP_DAYS=3
PROFILE_REFRESH_HOURS=24
PROFILE_BATCH_MESSAGES=200
PROFILE_BATCH_CHARS=40000
PROFILE_MAX_FACTS=50
PROFILE_MAX_CHARS=2000
PROFILE_RUNS_PER_DAY=3
PROFILE_DIR=runtime/profiles
ROSTER_DIR=runtime/rosters
CHAT_LOG_DIR=runtime/chat_log
STYLE_ENABLED=true
STYLE_CORPUS_DIR=corpus
STYLE_DIR=runtime/style
STYLE_REFRESH_DAYS=7
STYLE_MIN_NEW_MESSAGES=50
STYLE_CORPUS_MAX_CHARS=100000
PERSONA_PATH=prompts/persona.md
```

- `PRIMARY_USERS` 为必填（额度始终启用）；`.env.example` 用 `DustinQ` 示例，切换到家庭群时改成大号在家庭群的昵称。
- 学习产物全部按群隔离（见 5.5.2 的 `<group_key>`）；`STYLE_DIR` 下按群分目录。
- 新配置都要有校验与 `.env.example` 示例；路径统一相对仓库根目录。

## 7. 错误处理与降级

| 场景 | 处理 |
|---|---|
| 引用目标找不到/滚出屏幕 | 退回 `@{sender} ` 文本点名发送，记 warning |
| 右键菜单无「引用」/OCR 失败 | 按 Esc、清空输入、退回文本点名 |
| 引用块未出现 | 清空输入，退回文本点名 |
| 发送按钮误命中消息气泡 | 只接受底部输入区的「发送」 |
| 额度文件损坏 | 备份 + 重置，记 warning；当日可能多发 |
| 额度提示发送失败 | 只记日志，不重复尝试刷屏 |
| 画像抽取 JSON 无效 | 重试一次；失败跳过本周期，不推进水位线 |
| 学习线程异常 | 捕获、记日志、下一周期重试；主循环不受影响 |
| 语料为空/文件不可读 | 跳过风格刷新，保留旧 profile |
| 画像/风格路径不可写 | 记 error；回复功能继续（无画像/无风格） |
| 群名/昵称 OCR 抖动 | 现有归一化 + 别名；额度按归一化昵称 |
| 机器人被移出白名单群 | 现有逻辑：不解析、不发送；学习也不采集 |

## 8. 测试与验收

### 8.1 单元测试（无需真实微信）

- 空 @：`strip_bot_mentions` / `has_mention_content` 的全角、漏空格、多行、别名、多 @ 用例；monitor 不调用 chat。
- 引用：
  - `locate_quote_target`：多行、重复文本、滚动后 y 偏移、找不到时返回 None。
  - `find_quote_menu_item`：用 spike 的菜单 OCR 行 fixture（含「引用」）验证。
  - `Sender.send_text(quote=...)`：用 fake deps 验证顺序（右键→点引用→不清空→粘贴→底部发送→验证）；引用失败走文本点名；发送按钮只在底部命中。
- 额度：首次计数、超额、跨日重置、大号豁免、同日只提示一次、重启后持久化、文件损坏恢复、空发送者。
- 学习：
  - collector 写 JSONL、排除成员、按天切分、保留期清理；
  - profile 合并/去重/上限/冲突、summary 生成、损坏恢复；
  - PromptBuilder 有/无画像、名册截断、群名/时间注入、@ 去掉；
  - 风格解析器、蒸馏 fake client、历史版本保留；
  - scheduler 触发阈值/水位线/失败不推进。
- config：新增必填/默认/非法值。

### 8.2 实机验收（bot-test）

1. 启动后不回复历史消息（基线）。
2. 大号发 `@小齐哥 测试一下` → 收到带引用的回复；引用内容正确。
3. 用第二个成员（或改名模拟）发 @ → 回复引用该成员消息；额度计数。
4. 把 `MEMBER_DAILY_LIMIT` 临时设为 1 → 第二次 @ 收到固定话术；第三次静默；次日 0 点后恢复（或改日期测试）。
5. 空 @ → 不回复、不计数。
6. 引用失败注入（临时遮挡/改窗口）→ 文本点名兜底，不重复发送。
7. 非 @ 消息只采集、不回复；画像日志增长。
8. 手动 `tools/build_style.py --dry-run` → 生成风格摘要；写入后回复风格变化可感知。
9. `tools/profiles.py show` → 画像内容合理、无敏感推断；`reset` 可清空。
10. 关闭学习后不产生学习文件；重新开启恢复。

### 8.3 家庭群验收

1. 切换 `.env`：`ALLOWED_GROUPS=家庭群名`、`BOT_NICKNAME=小齐哥`、`PRIMARY_USERS=大号群昵称`；微信打开家庭群。
2. 拉机器人进群后连续运行 3 天（预热期）：每天检查画像/风格日志；第 3 天确认 `learning warmup complete`。
3. 抽查 3–5 位成员的画像，请用户确认无冒犯/错误；必要时手动修正。
4. 让不同成员 @ 小齐哥，确认引用、个性化称呼、额度、超额话术。
5. 预热后跑 2 小时 soak（沿用原验收），确认无崩溃、内存/日志正常。
6. 确认 `.env`、`runtime/`、`corpus/` 未被提交；日志不含 Key。

## 9. 实施顺序

1. **基础清理**：空 @ 忽略；改名；@ 昵称剥离；群名注入（小改动，先行）。
2. **原生引用**：ParsedMessage 锚点、Sender 引用流程、发送按钮底部限制、兜底；先在本机 spike 代码基础上实现并补测试。
3. **每日额度**：QuotaStore + monitor 集成 + 固定话术 + 配置。
4. **学习采集**：ChatCollector + 配置 + 日志（先让数据积累）。
5. **画像学习**：ProfileLearner + 工具 + PromptBuilder 注入。
6. **风格学习**：StyleLearner + `tools/build_style.py` + 人设文件。
7. **验收**：bot-test 实机；`tools/profiles.py reset --group bot-test` 重置测试学习数据；家庭群切换 + 3 天预热 + 2 小时 soak。
8. **收尾**：进度文档、README、分支合并/PR 由用户决定。

依赖关系：2 依赖 1 的 `ParsedMessage` 改动；3 可独立；4 是 5/6 的前置；5/6 共用 prompt 拼装。每一步都应保持测试全绿。

## 10. 待用户确认/补充

设计本身已按下述默认定稿；以下 1–4 已由用户确认，5–7 是我的默认决定，如有不同意见再改。

1. `PRIMARY_USERS=我看你们熄`（大号在家庭群的群昵称）。
2. 家庭群名 `今年一起发大财💸`；小号在家庭群的昵称已改为 `小齐哥`（用户确认）。
3. 小齐哥的人设文档：用户暂无现成文档，实现方先写 `prompts/persona.md` 模板，用户后续修改。
4. 用户语料：暂时没有；先把机器人放在家庭群运行 3 天，靠自动采集学习。v1 仍支持 `昵称: 内容` / `[昵称] 内容` 的简单行格式；微信原生导出格式需要样例后再加解析器。
5. **已定**：所有回复都引用（含大号）；如只想引用非大号，改 `QUOTE_MODE` 的扩展配置。
6. **已定**：超额提示每人每天只发一次，之后静默。
7. **已定**：学习默认落盘原始聊天（180 天/20 万条），全程本地；建议在家庭群向家人说明「小齐哥会看群聊来了解大家」。

## 11. 审批

- [ ] 用户已审阅并批准本设计
- [ ] 批准后进入实现计划（superpowers:writing-plans）
