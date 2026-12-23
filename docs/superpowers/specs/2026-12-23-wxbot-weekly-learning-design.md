# wxbot 每周学习 + 7 天日志保留 设计（2026-12-23）

替代 `docs/wxbot-progress.md` 顶部 TODO-2026-12-23（原「日志保留 1 天 + 每天 00:00 学习
前一天」）。用户 2026-12-23 调整需求为：**聊天日志保留 7 天；每周学习一次，学习前 7 天
的聊天记录**；学习产出除语言风格外，还要包含**群聊关键背景/近况**。

## 意图与原因

- 群聊日志只作为周度学习素材，不再长期保存（保护隐私、控制磁盘）。
- 学习频率降为每周一次，覆盖完整一周的消息，减少 LLM 调用频率并拿到更完整的语境。
- 机器人不仅要知道群友怎么说话，还要知道近一周群里发生过什么、谁在忙什么/遇到什么
  问题（例如「某成员在聊装修」「某成员碰到了问题」），这样任何群友提起时都能接得上。
  现有成员画像只注入**提问者本人**的资料，其他成员的近况机器人看不到；周度群聊参考
  会注入到每一轮提示词，解决这个缺口。

## 目标

1. 学习按固定周界触发：每周一 00:00（本地时间）学习上一个完整自然周
   `[上周一 00:00, 本周一 00:00)` 的聊天记录；星期/小时可配置。
2. 每个周窗口，画像和群聊参考各最多学习一次；启动/失败后自动补学最近一个完整周。
3. 聊天日志保留 7 个自然日（今天 + 往前 6 天），清理在运行期持续进行，且绝不删除
   尚未学习成功的当前周窗口文件。
4. 周度「群内语言参考」扩展为「群聊参考」：同时包含语言习惯（称呼/昵称/梗/黑话/
   口头禅）和近 7 天群聊近况（成员近期在做的事、计划、遇到的问题、正在聊的话题等
   关键背景），注入每轮 system prompt。

## 非目标

- 不改视觉 RPA、引用读取、图片识图、发送链路。
- 不做跨周长期事件追踪（超过保留期/学习窗口的话题自然消失）；长期事实仍由成员画像
  累积保存。
- 不新增向量库或复杂记忆检索；周度参考仍是注入 system prompt 的纯文本。
- 不删除旧配置字段（保留解析以兼容现有 `.env`，但旧阈值不再驱动调度）。

## 约束

- 提示词总长度上限 `PROMPT_MAX_CHARS`（默认 3000）不变；群聊参考正文仍控制在
  ≤1200 字，PromptBuilder 现有裁剪顺序（先丢名册、缩短提问者资料、再丢参考）不变。
- 学习失败不能影响机器人回复；学习数据按群隔离；日志清理必须有保护窗口。
- 现有 `.env`（宿主与 guest）里有 `LEARNING_RETENTION_DAYS=180`，需改为 7。
- 测试基线：295 passed, 2 skipped，改动后全部通过并补新测试。

## 方案选择

- **调度**：选「固定周界」——每周一 00:00 对应一个周界，tick 时若最近一个已过去周界
  对应的窗口还没学过就执行。备选「滚动 7 天」（距上次成功学习满 7 天才触发）会随重启
  漂移、窗口可能不满/重叠、与按天 JSONL 文件和清理难对齐，未选。
- **背景信息承载**：选「扩展现有周度群聊参考文件，同一文件内分
  `## 群内语言参考` 和 `## 群聊近况` 两段，由一次 LLM 调用生成」。备选一：新建独立
  learning/文件/digest 段——多一次调用、多一套配置与状态，收益有限；备选二：把近况
  塞进成员画像——画像只注入提问者本人且事实永久累积，不适合「近 7 天群级背景」。因此
  统一在一份每周重写的群聊参考里，旧版仍进 history。

## 详细设计

### 配置（`config.py` / `.env.example` / `.env`）

- `LEARNING_RETENTION_DAYS` 默认值 `180 → 7`；`.env.example` 与宿主/guest `.env`
  改为 `7`；`tests/test_config.py` 同步。
- 新增 `LEARNING_WEEKLY_DAY`（0=周一 … 6=周日，默认 `0`）和
  `LEARNING_WEEKLY_HOUR`（0–23，默认 `0`），校验非法值抛 `ConfigError`。可选写进
  `.env.example` 方便发现。
- `PROFILE_REFRESH_HOURS`、`PROFILE_RUNS_PER_DAY`、`STYLE_REFRESH_DAYS`、
  `STYLE_MIN_NEW_MESSAGES` 保留解析但不再影响学习调度；`PROFILE_BATCH_MESSAGES`、
  `PROFILE_BATCH_CHARS` 仍用于画像分块，`STYLE_CORPUS_MAX_CHARS` 仍用于参考语料上限，
  `LEARNING_WARMUP_DAYS`、`LEARNING_CHECK_SECONDS` 保留。

### 周窗口计算与补学

- 工具函数（`core/learning.py`）：给定 `now`、weekday、hour 算出最近一个 ≤ now 的周界
  `B`（本地 naive datetime，整点整分整秒）；窗口为 `[B - 7 天, B)`。
- `LearningScheduler` 每个 tick：取 `group = group_provider()`；无群返回。算出当前
  最近完整周窗口，依次调用 profile、style learner；异常吞掉并记日志。时钟可注入
  便于测试。
- 启动或某次失败后，只要该窗口还没学成功，下一个 tick 自动重试同一窗口；不追溯更早
  的窗口（保留期只有 7 天，更早窗口也已过期）。空窗口（没有记录）视为该窗口已学习，
  记状态但不调 LLM，避免每 5 分钟重复读盘。
- 学习器通过 `state.get_group(group)` 里的 `last_profile_window_start` /
  `last_style_window_start`（窗口开始 ISO datetime）判断是否已学当前窗口；缺失时视为
  待学（旧状态无需迁移）。成功后写对应字段；旧字段 `last_profile_ts`、`last_style_ts`
  保留不动、不再参与调度。

### 画像学习（`ProfileLearner` / `core/learning.py`）

- 读取 `[window_start, window_end)` 全部记录（collector 新增 `read_range`），按
  `PROFILE_BATCH_MESSAGES` / `PROFILE_BATCH_CHARS` 顺序切块；每块用现有
  `_extract`（现有画像上下文 + 该块聊天记录）抽取并 `store.merge` 合并进已有画像，
  事实跨周累积。
- 任意一块抽取/合并失败：不写 `last_profile_window_start`，返回 False，下个 tick 重试
  整个窗口（已合并的块重复合并是幂等的）；全部成功才写状态并记
  `profiles updated: group=… records=… chunks=… members=…`。
- 空窗口：直接写 `last_profile_window_start` 并返回 False（不调 LLM）。
- `EXTRACTION_SYSTEM` 明确「近况」包含「近期在做的事、计划、遇到的问题」。
- 预热完成逻辑保持现状：成功抽取后若距 `warmup_started_at` 满
  `LEARNING_WARMUP_DAYS` 则写 `warmup_complete`。旧「每天 3 次/24h/批量阈值」逻辑移除。

### 群聊参考学习（`StyleLearner` / `core/style.py`）

- 读取窗口内记录（沿用 `limit=5000`、`STYLE_CORPUS_MAX_CHARS`），外加
  `STYLE_CORPUS_DIR` 手动语料（若存在）；消息格式 `发送者：内容`。
- 空窗口/无正文：写 `last_style_window_start`，返回 False，不调 LLM、不覆盖旧文件。
- 预热门槛保持：`not warmup_complete` 时不运行且**不写**窗口状态（预热完成后、同一
  窗口内仍可补跑一次）；`force` 跳过门槛（`tools/build_style.py` 行为不变）。
- `STYLE_SYSTEM` 改为同时提炼两部分并按固定标题输出，全文仍 ≤1200 字：
  ```
  ## 群内语言参考
  （只提炼群内称呼、昵称/绰号、高频梗和黑话、口头禅、互动方式、少量群友表达示例；
   不模仿任何个人语气；忽略机器人/AI 身份讨论）
  ## 群聊近况
  - 姓名/群内称呼：一句话近况或事件（例如「张三：最近在聊装修，……」「李四：最近遇到了……」
  ```
  规则：只写记录里明确说过的，不猜测不编造；只写对群聊有用的关键背景（近期在做的事、
  计划、遇到的问题/困难、正在聊的话题），每条一句、带群内称呼；不写健康、财务、政治、
  宗教、性取向、真实姓名、住址、联系方式等隐私和敏感内容；不要把「小齐哥」写成机器人/
  AI/助手。
- 输出写回原路径 `runtime/style/<group_key>/profile.md`（history 归档、最多 5 份不变），
  并写 `last_style_window_start`；日志 `style refreshed: group=… chars=… messages=… path=…`。
- `tools/build_style.py` 复用同一 `distill_style`，输出自动变为两段式（更新其描述文案）。

### 提示词注入（`core/prompt.py` / `app.py`）

- 风格段标题改为类似
  `群聊参考（群友称呼、梗和近 7 天群聊近况，仅作背景参考，人设优先）：`。
- 行为边界更新：
  - 「人设和说话口吻以人设与系统规则为准；群聊参考只用于理解群友称呼、梗和近况背景，
    话题相关时可自然接上，不要生硬复述或暴露这是学习资料。」
  - 保留「不编造未记录的信息」「不泄露画像或学习数据」。
- `load_style_profile` 路径不变；旧版无标题的自由文本参考仍可用，下次周学习会重写。
- 裁剪顺序不变。群聊参考仍 ≤1200 字控制在 `PROMPT_MAX_CHARS=3000` 预算内。

### 日志读取与清理（`core/collector.py` / `app.py` / 调度器）

- 新增 `ChatCollector.read_range(group, start, end, limit=None, max_chars=None)`：按记录
  `ts` 解析为 datetime 过滤 `start <= ts < end`，再沿用现有 `limit`/`max_chars` 截取语义
  （`limit` 取最后 N 条；`max_chars` 从最新往前累积）。`read_since` 保留供现有调用。
- `cleanup(protect_from: dict[str, date] | None = None)`：
  - 保留规则：保留日期文件 `file_date >= today - (LEARNING_RETENTION_DAYS - 1)`
    （默认 7 天 = 今天 + 前 6 天）；若该群在 `protect_from` 中且保护日期更早，则保留
    `file_date >= protect_from[group]`。
  - `max_messages` 淘汰同样不得删除受保护文件；仍超限只记 warning。
  - 现有 `retention_days=1` 测试语义不变（只保留当天）。
- 清理从「仅启动时执行一次」改为 **在 `LearningScheduler.run_once()` 学习之后每个 tick
  执行一次**；调度器调用 `collector.cleanup(protect_from)`：当前活动群本周窗口开始日
  未完成（画像或群聊参考任一未写窗口状态）时保护该日期；两者都完成后不再保护，旧文件
  按 7 天规则被清掉。`app.build_monitor` 移除启动时的一次性 `cleanup()` 调用（启动日志
  改在调度器首次清理时输出/保留 collector 启用日志即可）。

### 测试（新增/调整）

- `tests/test_learning.py`：周窗口计算（恰在周界、周界前后、自定义星期/小时）；画像按
  窗口读取、跨块抽取合并、失败不推进状态、空窗口标记完成不调 LLM、同窗口不重复运行、
  旧状态缺字段视为待学。
- `tests/test_style.py`：两段式 prompt 断言；窗口过滤（只含窗口内消息）；空窗口标记/
  不覆盖旧文件；预热门槛与补跑；同窗口不重复。
- `tests/test_collector.py`：`read_range` 边界（含起不含止、跨文件、limit/max_chars）；
  cleanup 7 天保留、保护窗口日期不被删、学习完成后可删、max_messages 不动受保护文件。
- `tests/test_prompt.py`：新标题与行为边界文案；裁剪仍能保住边界。
- `tests/test_learning.py` scheduler：tick 时补学/清理保护、时钟注入。
- `tests/test_config.py`：retention 默认 7、新周配置默认值/校验。

### 部署与验证

1. 宿主实现 + 全量测试通过（目标 295+ passed, 2 skipped）。
2. 同步到 guest；guest `.env` 与宿主 `.env` 改 `LEARNING_RETENTION_DAYS=7`（可加
   `LEARNING_WEEKLY_DAY=0`、`LEARNING_WEEKLY_HOUR=0`），重启 bot。
3. 检查日志：周中启动会先把最近一个已过周界（周一）的窗口判空/或补学，随后等下一个
   周一 00:00（家庭群下一次：2026-12-28 00:00 学 `[12-21, 12-28)`，实际记录从
   12-23 晚开始）。清理日志确认旧日志按 7 天删除且当前窗口受保护。
4. 更新 `docs/wxbot-progress.md`（TODO-2026-12-23 标为完成，记录配置/部署/验证）。

## 待确认

- 无阻塞项；如对上述默认（周一 00:00、两段式同一文件、近况只在最近 7 天窗口内有效、
  参考正文 ≤1200 字）有不同意见请指出。
