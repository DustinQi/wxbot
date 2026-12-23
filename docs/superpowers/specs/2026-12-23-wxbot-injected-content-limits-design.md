# 注入内容严格字数封顶设计（模型压缩，2026-12-23）

用户 2026-12-23 要求：对自动生成并注入提示词的内容做**严格字数封顶**，但**不要代码硬截断**，
超限时让模型再总结/压缩到上限以内；用户确认：成员 `summary` 上限 200 字，群成员名册
单独使用 30 字短摘要。

## 意图与原因

| 内容 | 现状问题 | 严格上限（默认） |
|---|---|---|
| 群聊参考 `runtime/style/<群>/profile.md` | 1200 字只在 `STYLE_SYSTEM` 里要求，代码不校验，模型超长会原样落盘 | `STYLE_PROFILE_MAX_CHARS=1200` |
| 成员摘要 `summary` | 无代码级长度限制 | `PROFILE_SUMMARY_MAX_CHARS=200` |
| 名册短摘要 `roster_brief` | 不存在；名册直接显示 summary，200 字 × 17 人会撑爆 prompt | `PROFILE_ROSTER_BRIEF_MAX_CHARS=30` |
| 单条事实 `fact.text` | 只在抽取提示词里要求 ≤30 字 | `PROFILE_FACT_MAX_CHARS=30` |

- 群聊参考来自每周窗口 `[B-7 天, B)` 的群聊记录（+手动语料目录），固定两段
  `## 群内语言参考` + `## 群聊近况`；每次周学习覆盖重写，旧版进 history。
- 成员画像 `runtime/profiles/<群>.json` 每个成员有 `summary` 与 `facts[]`；`summary`
  注入「提问者资料」头部并（旧数据回退）用于名册，`facts[].text` 是逐条注入的原子事实
  （如「喜欢钓鱼」「最近在聊装修」）。`render_roster` 每行显示 `昵称：短摘要`。

## 目标 / 非目标

目标：
1. 上述四类文本落盘/注入前必须严格 ≤ 对应上限；绝不在代码里切字符串。
2. 超限时调用模型压缩/重写（最多 2 次），每次告诉模型当前字数和上限；正常未超限
   不增加 LLM 调用。
3. 名册使用独立 `roster_brief`（≤30 字）；`提问者资料` 继续用 `summary`（≤200 字）。
4. 压缩失败（2 次后仍超限、返回空白或调用异常）→ 本次学习失败：不覆盖旧
   `profile.md`、不合并该块/该次提取的画像、不推进窗口状态，下一个调度 tick 重试。

非目标：
- 不改 `PromptBuilder` 的 `PROMPT_MAX_CHARS=3000` 总上限与既有裁剪顺序（最后防线）；
  不调整人设/系统提示词文件。
- 不改 `PROFILE_MAX_FACTS=50` / `PROFILE_MAX_CHARS=2000` 的 facts 结构裁剪。
- 不改周调度、日志保留、清理保护、窗口计算。

## 方案选择

- **选：模型后处理压缩**。生成结果超限 → 用同一学习用 `DeepSeekClient` 发压缩请求
  （系统提示要求不新增信息、保留关键点、按指定格式；用户消息带当前字数与上限），
  最多 2 次；返回结果仍超限/空白/异常 → 失败不写入（下次 tick 重试）。
- **未选：代码硬截断**——用户明确要求不要；会截断句子，破坏两段式参考或事实语义。
- **未选：超限即丢弃旧版本/跳过本周**——用户希望用模型总结保留信息。

## 详细设计

### 1. 通用压缩工具（`core/limits.py` 新建）

```python
def fit_text_with_model(
    client,
    text: str,
    max_chars: int,
    system_prompt: str,
    logger=None,
    *,
    label: str = "text",
    attempts: int = 2,
) -> str | None:
    """strip 后 len <= max_chars 直接返回；否则调模型压缩。返回 None 表示失败。"""
```
- 未超限：直接 `text.strip()`，不调用模型。
- 超限：循环最多 `attempts` 次，消息为
  `[{"role":"system","content": system_prompt}, {"role":"user","content": f"当前 {len(current)} 字，上限 {max_chars} 字。请在不新增信息、不编造的前提下压缩到不超过 {max_chars} 字，只输出压缩后的文本：\n{current}"}]`；
  取回复 `.strip()`；`0 < len <= max_chars` 时返回；否则把该回复作为下一轮 `current` 继续（若为空保留原 `current`）并记 warning；调用异常记 warning 继续下一次；全部失败返回 `None`。
- 另提供 `rewrite_text_with_model(client, text, max_chars, system_prompt, logger, *, label, attempts=2) -> str | None`：逻辑同上但**总是**调用模型（用于由 summary 生成缺失的 `roster_brief`）。

### 2. 群聊参考严格封顶（`core/style.py` / `tools/build_style.py`）

- 新增 `STYLE_COMPRESS_SYSTEM`：要求在不新增信息、不编造、不写隐私敏感内容的前提下，
  压缩到 ≤ `{max_chars}` 字，保留 `## 群内语言参考` 与 `## 群聊近况` 两段结构及群友
  称呼、常用梗、近况关键事实，只输出参考正文。
- 新增 `ensure_style_reference(client, text, max_chars, logger=None) -> str`：
  调用 `fit_text_with_model(..., system_prompt=STYLE_COMPRESS_SYSTEM.format(max_chars=max_chars), label="style reference")`；
  返回 `""` 表示失败。
- `StyleLearner.run_once`：`distill_style` 后调用 `ensure_style_reference`；
  返回 `""` 时直接 return False（不写文件、不写 `last_style_window_start`、不覆盖旧文件）。
- `tools/build_style.py`：`distill_style` 后同样调用 `ensure_style_reference`
  （使用 `config.style_profile_max_chars`）；失败打印错误并返回 1，不写文件。
- 原 `distill_style` 签名和行为保持不变（现有调用/测试可继续）。

### 3. 成员画像严格封顶与 `roster_brief`（`core/learning.py` / `core/profiles.py` / `core/roster.py` / `app.py`）

- 配置（`config.py` / `.env.example`）新增：
  - `STYLE_PROFILE_MAX_CHARS=1200`
  - `PROFILE_SUMMARY_MAX_CHARS=200`
  - `PROFILE_ROSTER_BRIEF_MAX_CHARS=30`
  - `PROFILE_FACT_MAX_CHARS=30`
- `EXTRACTION_SYSTEM` 的 JSON 格式增加 `roster_brief`，并把限制改为从配置读取：
  summary ≤ `PROFILE_SUMMARY_MAX_CHARS` 字、roster_brief ≤ `PROFILE_ROSTER_BRIEF_MAX_CHARS` 字、
  每条 fact ≤ `PROFILE_FACT_MAX_CHARS` 字。实现上把 `EXTRACTION_SYSTEM` 改为包含这些数字的
  生成函数/模板（`ProfileLearner._messages` 用实例配置构建），保持现有「只输出 JSON」格式。
- `ProfileLearner` 新增 `_constrain_extracted(group, extracted) -> dict | None`，在每块
  `_extract` 成功后、`store.merge` 之前执行：
  - 逐个成员遍历（非 dict 成员跳过/丢弃保持现有容错）：
    - `summary`：超上限 → `fit_text_with_model`（system 提示：压缩成员摘要，保留身份、关系、
      近期关键信息，不新增信息，只输出摘要）；失败返回 None。空摘要保留为空。
    - `roster_brief`：缺失/空且有 `summary` → `rewrite_text_with_model`（system 提示：
      根据成员摘要写出不超过 N 字的名册短摘要，只输出短摘要）；超上限 → `fit_text_with_model`
      （同一短摘要提示）；失败返回 None。`summary` 也为空且无 brief 时保持缺省。
    - `facts`：逐条 `text` 超上限 → `fit_text_with_model`（system 提示：压缩事实，保留原意，
      不新增信息，只输出事实）；失败返回 None；短文本原样。
  - 返回新的（或修改后的）抽取 dict；任一字段失败则整个 chunk 失败，`run_once` 不 merge、
    不推进窗口状态，下一个 tick 重试（沿用现有失败重试语义）。
- `ProfileStore.merge`：保存/更新 `roster_brief`（字符串 strip；非空且 `summary_manual` 保护规则
  与 summary 一致：`not member.get("summary_manual") or incoming.get("summary_manual")` 时才写）。
  `load` 清理非字符串 `roster_brief`（丢弃该字段）。
- `render_roster(scanned, profiles, max_members=30, *, max_brief_chars=30)`：
  每行摘要优先 `roster_brief`；无 `roster_brief` 时回退 `summary`（仅当 `len(summary) <= max_brief_chars`），
  否则只显示昵称（不截断字符串）。`app.py` 调用传入
  `max_brief_chars=config.profile_roster_brief_max_chars`。
- `render_context` 不变（仍用 200 字上限的 summary + 最多 20 条 facts）。

### 4. 测试

- 新建 `tests/test_limits.py`：未超限不调模型；超限压缩成功返回短文本并调用 1 次；
  首次仍超限带更新文本重试；2 次失败/空回复/异常返回 None；user 消息包含当前字数与上限。
- `tests/test_style.py`：超限参考触发压缩并写入压缩结果、标记窗口；压缩失败不覆盖旧文件、
  不写窗口状态；`ensure_style_reference` 的 system prompt 含两段结构要求。
- `tests/test_learning.py`：抽取输出 summary/brief/fact 超限时分别走模型压缩；
  缺失 roster_brief 时由 summary 重写生成；压缩失败整块失败不 merge/不推进窗口；
  抽取 prompt 含动态上限数值。
- `tests/test_profiles.py`：`roster_brief` 合并/手动摘要保护/加载清理；
- `tests/test_roster.py`：优先 brief、回退 ≤30 字 summary、过长 summary 只显示昵称、
  max_brief_chars 生效。
- `tests/test_config.py`：四个新配置默认值与正整数校验。
- 既有 312 passed, 2 skipped 全部保持通过。

### 5. 部署与验证

1. 宿主全量测试通过。
2. 同步 guest、guest 全量测试通过、重启 bot、`guest_health.py` ok。
3. 可选离线实机验证：用 guest `.env` 的 DeepSeek client 对一段 >1200 字的合成文本调用
   `ensure_style_reference`，确认返回长度 ≤1200 且保留两段标题（不写运行时文件）。
4. 更新 `docs/wxbot-progress.md` 记录本次改动与测试结果。
5. 默认值即可，无需修改 `.env`（`.env.example` 补新配置项）。
