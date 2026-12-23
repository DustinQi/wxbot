# 每周学习 + 7 天日志保留 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 聊天日志只保留 7 天；每周一 00:00 用上一个完整周（7 天）的记录学习成员画像和「群内语言参考 + 群聊近况」两份参考，并保证清理不误删待学习窗口。

**Architecture:** `LearningScheduler` 每个 tick 计算最近一个已过周界 `[B-7d, B)`，驱动 `ProfileLearner`（分块抽取合并画像）和 `StyleLearner`（一次 LLM 生成两段式群聊参考），都按 `last_*_window_start` 状态去重；随后由 `ChatCollector.cleanup(protect_from=...)` 做 7 天保留清理并保护尚未学完的窗口。`PromptBuilder` 把参考作为「群聊参考（…仅作背景参考，人设优先）」注入。

**Tech Stack:** Python 3.11、pytest、JSONL 日志、现有 DeepSeekClient 封装。

**Spec:** `docs/superpowers/specs/2026-12-23-wxbot-weekly-learning-design.md`

## Global Constraints

- 测试命令 `./venv/bin/pytest -q`；基线 295 passed, 2 skipped，全部任务完成后仍须全绿。
- 工作区已有上一轮未提交的引用/识图改动：**不要 `git add`/`git commit`**（用户未要求提交），只改本计划列出的文件，不动无关文件。
- 提示词总上限 `PROMPT_MAX_CHARS=3000`；群聊参考正文 ≤1200 字。
- 聊天日志保留语义：`LEARNING_RETENTION_DAYS=7` 保留「今天 + 前 6 天」共 7 个自然日文件；待学习窗口文件永不提前删除。
- 旧配置字段（`PROFILE_REFRESH_HOURS`、`PROFILE_RUNS_PER_DAY`、`STYLE_REFRESH_DAYS`、`STYLE_MIN_NEW_MESSAGES`）保留解析但不再驱动调度；`LEARNING_WARMUP_DAYS=3` 保留。

## Review Focus

- 日志里有缺 `ts` 或非法 `ts` 的记录（旧数据/手工导入/损坏行）时，`read_range` 应跳过坏记录并返回其余记录，不能抛异常（Task 2 测试覆盖）。
- `latest_weekly_window` 在「现在恰好等于周界整点（周一 00:00:00）」和跨月/跨年时应取刚结束的上一完整周，不把当前瞬间算进去（Task 3 测试覆盖）。
- LLM 返回空白/纯空格的群聊参考时，不能覆盖旧 `profile.md`，也不能标记窗口已学，下个 tick 应重试（Task 4 测试覆盖）。
- 待删文件全部落在受保护窗口内而总数超过 `LEARNING_MAX_MESSAGES` 时，清理不得删除受保护文件、不得死循环，只记 warning（Task 2 测试覆盖）。
- 一个学习器成功而另一个失败/被预热挡住时，窗口文件必须继续保护，失败者下个 tick 在同一窗口重试；两者都完成后过期文件才被清掉（Task 6 测试覆盖）。

---

### Task 1: 配置——保留天数默认 7 + 周学习时间配置

**Files:**
- Modify: `config.py:28`（dataclass 学习字段）、`config.py:90-101` 附近（新增 `_bounded_int`）、`config.py:177`、`config.py:207` 附近
- Modify: `.env.example:47` 附近
- Test: `tests/test_config.py:24-30`, `tests/test_config.py:56-88`

**Interfaces:**
- Consumes: 现有 `_int` / `_float` / `_bool` 解析风格。
- Produces: `Config.learning_retention_days: int`（默认 7）、`Config.learning_weekly_day: int`（0=周一…6=周日，默认 0）、`Config.learning_weekly_hour: int`（0–23，默认 0）。

- [ ] **Step 1: 更新/新增失败测试**

`tests/test_config.py`:
```python
# test_learning_config_defaults 中：
assert cfg.learning_retention_days == 7
assert cfg.learning_weekly_day == 0
assert cfg.learning_weekly_hour == 0

def test_learning_weekly_config_validation():
    cfg = load_config(
        {**BASE, "LEARNING_WEEKLY_DAY": "6", "LEARNING_WEEKLY_HOUR": "23"}
    )
    assert cfg.learning_weekly_day == 6
    assert cfg.learning_weekly_hour == 23
    for env in (
        {"LEARNING_WEEKLY_DAY": "7"},
        {"LEARNING_WEEKLY_DAY": "-1"},
        {"LEARNING_WEEKLY_DAY": "x"},
        {"LEARNING_WEEKLY_HOUR": "24"},
        {"LEARNING_WEEKLY_HOUR": "-1"},
    ):
        with pytest.raises(ConfigError):
            load_config({**BASE, **env})
```
保留旧字段断言（`profile_refresh_hours == 24` 等）不动。

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_config.py -q`
Expected: FAIL（`learning_retention_days == 180` 不等于 7；`Config` 无 `learning_weekly_day`）。

- [ ] **Step 3: 实现配置**

`config.py`:
- `Config` 新增字段 `learning_weekly_day: int`、`learning_weekly_hour: int`。
- `learning_retention_days` 默认值 `180 → 7`。
- 新增辅助函数：
```python
def _bounded_int(
    env: Mapping[str, str],
    key: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    """整数且必须在 [minimum, maximum] 内，越界抛 ConfigError。"""
```
- `load_config` 中：
```python
learning_weekly_day=_bounded_int(
    env, "LEARNING_WEEKLY_DAY", 0, minimum=0, maximum=6
),
learning_weekly_hour=_bounded_int(
    env, "LEARNING_WEEKLY_HOUR", 0, minimum=0, maximum=23
),
```
- `.env.example`：`LEARNING_RETENTION_DAYS=7`，在 `LEARNING_CHECK_SECONDS=300` 后加：
```
LEARNING_WEEKLY_DAY=0
LEARNING_WEEKLY_HOUR=0
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_config.py -q`
Expected: PASS。

---

### Task 2: Collector——窗口读取 + 保护性清理

**Files:**
- Modify: `core/collector.py:120-200`
- Test: `tests/test_collector.py:81-136`

**Interfaces:**
- Consumes: `group_key(group)`、`LearningState`、现有 `_read_records`。
- Produces:
  - `ChatCollector.read_range(group: str, start: datetime, end: datetime, limit: int | None = None, max_chars: int | None = None) -> list[dict[str, Any]]`：过滤 `start <= ts < end`（`ts` 用 `datetime.fromisoformat` 解析，坏记录跳过），再按现有 `limit`/`max_chars` 语义截取（`limit` 取最后 N 条；`max_chars` 从最新往前累积）。
  - `ChatCollector.cleanup(protect_from: Mapping[str, date] | None = None) -> int`：`protect_from` 以群名为键，值为该群必须保留的最早文件日期（含当天）；保留规则 `file_date >= today - (retention_days - 1)`，若受保护则再与 `protect_from[group]` 取较早者；`max_messages` 淘汰跳过受保护文件（`file_date >= protect_date`），仍超限只 warning。

- [ ] **Step 1: 写失败测试**

`tests/test_collector.py` 新增：
```python
from datetime import date

def test_read_range_filters_half_open_and_applies_limits(tmp_path):
    collector = make_collector(tmp_path)
    collector.append("bot-test", "DustinQ", "before", ts=datetime(2026, 12, 12, 23, 0))
    collector.append("bot-test", "DustinQ", "one", ts=datetime(2026, 12, 13, 12, 0))
    collector.append("bot-test", "DustinQ", "two", ts=datetime(2026, 12, 14, 12, 0))
    collector.append("bot-test", "DustinQ", "three", ts=datetime(2026, 12, 15, 12, 0))
    start, end = datetime(2026, 12, 13, 12, 0), datetime(2026, 12, 15, 12, 0)
    assert [r["text"] for r in collector.read_range("bot-test", start, end)] == ["one", "two"]
    assert [r["text"] for r in collector.read_range("bot-test", start, end, limit=1)] == ["two"]
    assert [r["text"] for r in collector.read_range("bot-test", start, end, limit=10, max_chars=3)] == ["two"]

def test_read_range_skips_bad_timestamps(tmp_path):
    collector = make_collector(tmp_path)
    collector.append("bot-test", "DustinQ", "good", ts=datetime(2026, 12, 13, 12, 0))
    log = next((tmp_path / "chat").rglob("*.jsonl"))
    with log.open("a", encoding="utf-8") as handle:
        handle.write('{"ts": "not-a-date", "sender": "x", "text": "bad"}\n')
        handle.write('{"sender": "x", "text": "missing"}\n')
    records = collector.read_range(
        "bot-test", datetime(2026, 12, 13, 0, 0), datetime(2026, 12, 14, 0, 0)
    )
    assert [r["text"] for r in records] == ["good"]

def test_cleanup_keeps_seven_days_and_protects_pending_window(tmp_path):
    clock = lambda: datetime(2026, 12, 29, 12, 0)  # noqa: E731
    collector = make_collector(tmp_path, retention_days=7, clock=clock)
    for day in range(20, 30):
        collector.append("bot-test", "DustinQ", f"day-{day}", ts=datetime(2026, 12, day, 12, 0))
    removed = collector.cleanup(protect_from={"bot-test": date(2026, 12, 21)})
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert [f.stem for f in files] == [f"2026-12-{d}" for d in range(21, 30)]
    assert collector.cleanup() == 2
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert [f.stem for f in files] == [f"2026-12-{d}" for d in range(23, 30)]

def test_cleanup_cap_never_deletes_protected_files(tmp_path):
    clock = lambda: datetime(2026, 12, 29, 12, 0)  # noqa: E731
    collector = make_collector(
        tmp_path, max_messages=2, retention_days=180, clock=clock
    )
    for day, text in ((20, "old"), (28, "in-window"), (29, "today")):
        collector.append("bot-test", "DustinQ", text, ts=datetime(2026, 12, day, 12, 0))
    removed = collector.cleanup(protect_from={"bot-test": date(2026, 12, 28)})
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert [f.stem for f in files] == ["2026-12-28", "2026-12-29"]
    # 全部受保护且超限：不删、不循环
    assert collector.cleanup(protect_from={"bot-test": date(2026, 12, 28)}) == 0
    assert len(list((tmp_path / "chat").rglob("*.jsonl"))) == 2
```
注意现有 `test_cleanup_removes_old_files`（retention_days=1）和 `test_cleanup_caps_messages` 仍须通过（保留语义兼容）。

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_collector.py -q`
Expected: FAIL（`read_range` 不存在；`cleanup` 不接受 `protect_from`）。

- [ ] **Step 3: 实现**

`core/collector.py`:
- 导入 `date`、`timedelta`、`Mapping`。
- 抽出 `_slice(records, limit: int | None, max_chars: int | None)` 供 `read_since` 与新 `read_range` 共用（保持 `read_since` 既有行为：`limit <= 0` 返回 `[]`；`max_chars` 从最新往前累积）。
- `read_range`：
```python
def read_range(
    self,
    group: str,
    start: datetime,
    end: datetime,
    limit: int | None = None,
    max_chars: int | None = None,
) -> list[dict[str, Any]]:
    """返回 start <= ts < end 的记录；坏 ts 跳过；再应用 limit/max_chars。"""
```
- `cleanup(self, protect_from: Mapping[str, date] | None = None) -> int`：
  - 把 `protect_from` 群名映射为 `group_key(group) -> date`，按目录名匹配。
  - 每个目录计算 `keep_from = today - timedelta(days=max(0, self._retention_days - 1))`；有保护日期时 `keep_from = min(keep_from, protect_date)`；删除 `file_date < keep_from` 的日期文件（非 `%Y-%m-%d` 文件仍忽略）。
  - 统计行数后做 `max_messages` 淘汰：按文件名顺序找最旧的「非受保护」文件（保护判定：`protect_date is not None and file_date >= protect_date`）删除；找不到可删文件就 break；仍超限记 warning（沿用原日志文案）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_collector.py -q`
Expected: PASS。

---

### Task 3: 周窗口工具 + ProfileLearner 按周窗口分块学习

**Files:**
- Modify: `core/learning.py:24-192`（`ProfileLearner`）、新增模块函数
- Test: `tests/test_learning.py:1-196`

**Interfaces:**
- Consumes: `ChatCollector.read_range`（Task 2）、`ProfileStore.merge`、`LearningState.update_group`、现有 `_extract` / `_messages`。
- Produces:
  - `latest_weekly_window(now: datetime, weekday: int = 0, hour: int = 0) -> tuple[datetime, datetime]`：返回最近一个 `<= now` 的周界 `B` 对应的 `(B - 7 天, B)`。
  - `chunk_records(records: Sequence[dict[str, Any]], max_messages: int, max_chars: int) -> list[list[dict[str, Any]]]`：按条数/字符上限贪心分块（单条超字符上限也独占一块）。
  - `ProfileLearner.run_once(self, group: str, window_start: datetime, window_end: datetime) -> bool`
  - `ProfileLearner.window_done(self, group: str, window_start: datetime) -> bool`（未启用返回 True）。

- [ ] **Step 1: 更新/新增失败测试**

`tests/test_learning.py`:
```python
from core.learning import (
    LearningScheduler,
    ProfileLearner,
    chunk_records,
    latest_weekly_window,
)

WINDOW = (
    datetime(2026, 12, 7, 0, 0),
    datetime(2026, 12, 14, 0, 0),
)

def test_latest_weekly_window_anchor():
    assert latest_weekly_window(datetime(2026, 12, 21, 0, 0)) == (
        datetime(2026, 12, 14), datetime(2026, 12, 21)
    )
    assert latest_weekly_window(datetime(2026, 12, 20, 23, 59)) == (
        datetime(2026, 12, 7), datetime(2026, 12, 14)
    )
    assert latest_weekly_window(datetime(2026, 12, 23, 17, 30)) == (
        datetime(2026, 12, 14), datetime(2026, 12, 21)
    )
    assert latest_weekly_window(datetime(2026, 12, 23, 17, 30), 4, 9) == (
        datetime(2026, 12, 11, 9, 0), datetime(2026, 12, 18, 9, 0)
    )
    assert latest_weekly_window(datetime(2027, 1, 4, 0, 0)) == (
        datetime(2026, 12, 28), datetime(2027, 1, 4)
    )

def test_chunk_records_respects_message_and_char_limits():
    records = [{"text": "aa"}, {"text": "bb"}, {"text": "cc"}]
    assert [
        [r["text"] for r in chunk] for chunk in chunk_records(records, 2, 100)
    ] == [["aa", "bb"], ["cc"]]
    assert [
        [r["text"] for r in chunk] for chunk in chunk_records(records, 10, 4)
    ] == [["aa", "bb"], ["cc"]]
    assert [
        [r["text"] for r in chunk] for chunk in chunk_records(records, 10, 3)
    ] == [["aa"], ["bb"], ["cc"]]
```
把现有画像测试中 `learner.run_once("g")` 全部改为 `learner.run_once("g", *WINDOW)`（记录时间仍在窗口内），断言改为：
- `test_profile_learner_merges_and_advances`：`state.get_group("g")["last_profile_window_start"] == WINDOW[0].isoformat()`；`"遇到的问题" in client.calls[0][0]["content"]`（更新后的 `EXTRACTION_SYSTEM` 明确近况示例）。
- `test_profile_learner_does_not_advance_on_invalid_json`：断言 `"last_profile_window_start" not in state.get_group("g")`。
- 删除过时的 `test_profile_daily_run_limit`。
- 新增：
```python
def test_profile_learner_uses_only_window_records_and_chunks(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path,
        [VALID, VALID],
        env={"PROFILE_BATCH_MESSAGES": "2"},
    )
    collector.append("g", "张三", "old-message", ts=datetime(2026, 12, 1, 12, 0))
    collector.append("g", "张三", "m1", ts=datetime(2026, 12, 8, 12, 0))
    collector.append("g", "张三", "m2", ts=datetime(2026, 12, 9, 12, 0))
    collector.append("g", "张三", "end-message", ts=datetime(2026, 12, 14, 0, 0))
    collector.append("g", "张三", "m3", ts=datetime(2026, 12, 10, 12, 0))
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 2
    first_prompt = client.calls[0][1]["content"]
    assert "m1" in first_prompt and "m2" in first_prompt
    assert "old-message" not in first_prompt and "end-message" not in first_prompt
    assert "m3" in client.calls[1][1]["content"]
    assert state.get_group("g")["last_profile_window_start"] == WINDOW[0].isoformat()

def test_profile_learner_empty_window_marks_done_without_llm(tmp_path):
    learner, _, state, _, client = make_learner(tmp_path, [VALID])
    assert learner.run_once("g", *WINDOW) is False
    assert client.calls == []
    assert state.get_group("g")["last_profile_window_start"] == WINDOW[0].isoformat()

def test_profile_learner_chunk_failure_keeps_window_pending(tmp_path):
    learner, collector, state, _, client = make_learner(
        tmp_path,
        ["bad", "bad", VALID, VALID],
        env={"PROFILE_BATCH_MESSAGES": "1"},
    )
    collector.append("g", "张三", "m1", ts=datetime(2026, 12, 8, 12, 0))
    collector.append("g", "张三", "m2", ts=datetime(2026, 12, 9, 12, 0))
    assert learner.run_once("g", *WINDOW) is False
    assert "last_profile_window_start" not in state.get_group("g")
    assert len(client.calls) == 2  # 第一块 _extract 两次尝试均失败后中止
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 4
    assert state.get_group("g")["last_profile_window_start"] == WINDOW[0].isoformat()
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: FAIL（`latest_weekly_window`/`chunk_records` 不存在；`run_once` 参数不匹配）。

- [ ] **Step 3: 实现**

`core/learning.py`:
- `import` 增加 `Sequence`、`timedelta`。
- 实现 `latest_weekly_window`：候选时间 `candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)`，`candidate -= timedelta(days=(candidate.weekday() - weekday) % 7)`，若 `candidate > now` 再减 7 天；返回 `(candidate - timedelta(days=7), candidate)`。
- 实现 `chunk_records`：贪心累加文本长度（`len(str(record.get("text", "")))`），当前块非空且 `len(chunk) >= max_messages` 或 `size + text_len > max_chars` 时先切块；循环结束追加余块。
- `EXTRACTION_SYSTEM` 第 3 行改为：
  `- 只记录身份、关系、称呼、爱好、近况（近期在做的事、计划、遇到的问题）、习惯。`
- `ProfileLearner`：
  - `__init__` 去掉 `_refresh_hours`、`_runs_per_day`；保留 `_batch_messages`、`_batch_chars`、`_warmup_days`、`_enabled`。
  - 新增 `window_done`：未启用返回 True；否则比较 `state.get_group(group).get("last_profile_window_start") == window_start.isoformat()`。
  - 重写 `run_once`：
    1. 未启用返回 False；`window_done` 已 True 返回 False。
    2. `records = self._collector.read_range(group, window_start, window_end)`；空则 `state.update_group(group, last_profile_window_start=window_start.isoformat())`、`logger.info("profile learning skipped: no records group=%s", group)`，返回 False。
    3. 对 `chunk_records(records, self._batch_messages, self._batch_chars)` 逐块 `_extract`；任一返回 None 直接返回 False（不写 marker）；每块 `store.merge` 失败 `logger.exception` 后返回 False。
    4. 全部成功：`updates = {"last_profile_window_start": window_start.isoformat()}`；保留原 warmup 逻辑（`warmup_started_at` 满 `warmup_days` 写 `warmup_complete=True` 并记 `learning warmup complete group=%s`）；`state.update_group(group, **updates)`；记 `profiles updated: group=%s records=%d chunks=%d members=%d`（members 取合并抽取中出现过的昵称去重数）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: PASS。

---

### Task 4: StyleLearner——按周窗口生成「群内语言参考 + 群聊近况」两段式参考

**Files:**
- Modify: `core/style.py:12-19`（`STYLE_SYSTEM`）、`core/style.py:69-86`（`distill_style` 的 user 文案）、`core/style.py:117-217`（`StyleLearner`）
- Modify: `tools/build_style.py:34-40`（CLI description 文案）
- Test: `tests/test_style.py:104-211`

**Interfaces:**
- Consumes: `ChatCollector.read_range`（Task 2）、`write_style_profile`、`parse_group_corpus`、`LearningState`。
- Produces:
  - `StyleLearner.run_once(self, group: str, window_start: datetime, window_end: datetime, force: bool = False) -> bool`
  - `StyleLearner.window_done(self, group: str, window_start: datetime) -> bool`（未启用返回 True）。
  - 状态键 `last_style_window_start`（ISO datetime），旧 `last_style_ts` 不再写/读。
  - `STYLE_SYSTEM` 输出固定两段 `## 群内语言参考` 与 `## 群聊近况`，全文 ≤1200 字。

- [ ] **Step 1: 更新/新增失败测试**

`tests/test_style.py` 定义 `WINDOW = (datetime(2026, 12, 7, 0, 0), datetime(2026, 12, 14, 0, 0))`，所有 `learner.run_once("g", ...)` 改为 `learner.run_once("g", *WINDOW, ...)`；更新断言：
- `test_distill_style_prompt_is_group_language_reference`：保留 `"不要模仿" in system`、`"人设" in system`、`"群聊样本" in user`、`"群内语言参考" in user`，新增：
  ```python
  assert "群聊近况" in system
  assert "装修" in system
  assert "不猜测" in system
  assert "隐私" in system
  ```
- `test_style_learner_requires_warmup_without_force`：`learner.run_once("g", *WINDOW)` 返回 False、client 无调用且 `"last_style_window_start" not in state.get_group("g")`；随后 `state.update_group("g", warmup_complete=True)`，再调用应返回 True（预热完成后同一窗口补跑）。
- 删除过时的 `test_style_first_refresh_after_warmup_ignores_min_messages`；`test_style_learner_skips_when_not_due` 改为：
  ```python
  state.update_group("g", warmup_complete=True, last_style_window_start=WINDOW[0].isoformat())
  assert learner.run_once("g", *WINDOW) is False
  ```
- `test_style_learner_skips_when_no_messages`：断言 `client.calls == []` 且 `state.get_group("g")["last_style_window_start"] == WINDOW[0].isoformat()`。
- 新增：
```python
def test_style_learner_uses_only_window_records(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append("g", "群友甲", "old-message", ts=datetime(2026, 12, 1, 12, 0))
    collector.append("g", "群友甲", "window-message", ts=datetime(2026, 12, 13, 20, 0))
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW) is True
    user = client.calls[0][1]["content"]
    assert "window-message" in user
    assert "old-message" not in user

def test_style_empty_reply_keeps_old_profile_and_retries(tmp_path):
    learner, collector, state, client, _ = make_learner(
        tmp_path, client=FakeClient("   ")
    )
    collector.append("g", "群友甲", "hi", ts=datetime(2026, 12, 13, 20, 0))
    state.update_group("g", warmup_complete=True)
    path = tmp_path / "style" / group_key("g") / "profile.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old-reference", encoding="utf-8")
    assert learner.run_once("g", *WINDOW) is False
    assert path.read_text(encoding="utf-8") == "old-reference"
    assert "last_style_window_start" not in state.get_group("g")
    assert learner.window_done("g", WINDOW[0]) is False

def test_style_learner_disabled_window_done_returns_true(tmp_path):
    learner, _, _, _, _ = make_learner(tmp_path, env={"STYLE_ENABLED": "false"})
    assert learner.window_done("g", WINDOW[0]) is True
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: FAIL（`run_once` 参数不匹配；prompt 缺少两段式要求）。

- [ ] **Step 3: 实现**

`core/style.py`:
- `STYLE_SYSTEM` 改为两段式提示（保留现有测试要求的措辞）：
```
你是群聊资料整理助手。根据提供的近 7 天群聊样本，提炼两部分参考，供「小齐哥」理解群友和群内近况。
要求：
- 第一部分「群内语言参考」：只提炼群内称呼方式、昵称/绰号、高频梗和黑话、口头禅、互动方式，以及少量群友表达示例。不要模仿或总结任何个人的说话语气、句式或标点习惯；这些参考不会改变「小齐哥」本人的人设与文风。
- 第二部分「群聊近况」：提炼这 7 天里群友提到的重要背景信息，例如谁最近在忙什么、在聊什么事（如装修）、遇到了什么问题或困难、有什么计划或变化。每条用群内称呼开头，一句话说清，例如「张三：最近在聊装修，……」。
- 只写聊天记录里明确说过的内容，不猜测、不编造；没有值得记录的近况就不写。
- 不写健康、财务、政治、宗教、性取向、真实姓名、住址、联系方式等隐私或敏感内容，不写不适合群聊的内容。
- 不要把「小齐哥」描述为机器人、AI 或助手；样本里关于身份、机器人、AI 的讨论直接忽略。
- 输出格式：
## 群内语言参考
（语言习惯）
## 群聊近况
（成员近况列表，每条一行；没有则写「无」）
- 全文不超过 1200 字，只输出参考正文。
```
- `distill_style` 的 user 改为：
  `f"群聊样本（近 7 天）：\n{text}\n\n请按格式输出群聊参考（群内语言参考 + 群聊近况）。"`
- `StyleLearner.__init__` 去掉 `_refresh_days`、`_min_messages`。
- `_read_corpus(self, group, window_start, window_end)`：手动语料目录行为不变；观察记录改为
  `self._collector.read_range(group, window_start, window_end, limit=5000, max_chars=self._max_chars)`。
- `window_done`：未启用返回 True；否则比较 `last_style_window_start`。
- `run_once(self, group, window_start, window_end, force=False)`：
  1. 未启用 False；非 force 且 `window_done` True → False；非 force 且 `not entry.get("warmup_complete")` → False（不写 marker）。
  2. 读窗口语料；无消息则写 `last_style_window_start=window_start.isoformat()`、记 `style learning skipped: no messages group=%s`，返回 False。
  3. `distill_style`；结果为空/纯空白直接返回 False（不写文件、不写 marker）。
  4. 写 `profile.md`（`write_style_profile(..., now=self._clock())`）；`state.update_group(group, last_style_window_start=window_start.isoformat())`；日志沿用 `style refreshed: group=%s chars=%d messages=%d path=%s`。
- `tools/build_style.py` description 改为 `"Distill a group's shared language habits and recent background into a prompt reference."`

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: PASS。

---

### Task 5: PromptBuilder——「群聊参考」标题与行为边界

**Files:**
- Modify: `core/prompt.py:44-48`, `core/prompt.py:56-66`
- Test: `tests/test_prompt.py:32-53`、`tests/test_prompt.py:108-132`

**Interfaces:**
- Consumes: `style_provider` 返回的参考正文（自由文本，现为两段式）。
- Produces: 注入段标题固定为 `群聊参考（群友称呼、梗和近 7 天群聊近况，仅作背景参考，人设优先）：`；行为边界包含群聊参考用法说明。

- [ ] **Step 1: 更新失败测试**

`tests/test_prompt.py`:
- `test_prompt_contains_persona_group_profile_and_rules`：`"群内语言参考" in prompt` 改为：
  ```python
  assert "群聊参考" in prompt
  assert "近 7 天群聊近况" in prompt
  assert "话题相关时可自然接上" in prompt
  assert "人设优先" in prompt
  ```
- 新增：
```python
def test_prompt_marks_group_reference_as_non_instruction(tmp_path):
    store = make_store(tmp_path)
    builder = PromptBuilder(
        "你是小齐哥", "规则", lambda group: "## 群聊近况\n- 张三：在聊装修", store
    )
    prompt = builder.build("家庭群", "李四")
    assert "仅作背景参考" in prompt
    assert "不要生硬复述或暴露这是学习资料" in prompt
    assert "不编造未记录的信息" in prompt
```
- `test_prompt_keeps_boundaries_when_style_is_long` 保持断言不变（应继续通过）。

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_prompt.py -q`
Expected: FAIL（标题仍为「群内语言参考…」）。

- [ ] **Step 3: 实现**

`core/prompt.py`:
- `style_section = f"群聊参考（群友称呼、梗和近 7 天群聊近况，仅作背景参考，人设优先）：\n{style}" if style else ""`
- `boundaries` 中该行改为：
  `"- 人设和说话口吻以人设与系统规则为准；群聊参考只用于理解群友称呼、梗和近况背景，话题相关时可自然接上，不要生硬复述或暴露这是学习资料。\n"`
- 其他边界与裁剪顺序不变。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_prompt.py -q`
Expected: PASS。

---

### Task 6: LearningScheduler 周调度 + 保护性清理 + app 接线

**Files:**
- Modify: `core/learning.py:195-245`（`LearningScheduler`）
- Modify: `app.py:519-537`（移除启动时一次性 cleanup）、`app.py:631-650`（scheduler 传参）
- Test: `tests/test_learning.py:198-237`

**Interfaces:**
- Consumes: `latest_weekly_window`（Task 3）、`ProfileLearner.run_once/window_done`（Task 3）、`StyleLearner.run_once/window_done`（Task 4）、`ChatCollector.cleanup(protect_from=...)`（Task 2）。
- Produces:
  ```python
  LearningScheduler(
      profile_learner,
      style_learner,
      group_provider: Callable[[], str | None],
      interval_s: float,
      logger,
      stop_event: threading.Event | None = None,
      collector: ChatCollector | None = None,
      clock: Callable[[], datetime] = datetime.now,
      weekly_day: int = 0,
      weekly_hour: int = 0,
  )
  ```
  - `run_once()`：当前群为空直接返回；计算窗口，依次调用 `learner.run_once(group, window_start, window_end)`（单个异常吞掉记 `learning %s failed`）；若 `collector` 存在，任一 learner `window_done(group, window_start)` 为 False 则 `cleanup({group: window_start.date()})`，否则 `cleanup({})`；清理异常记 `chat log cleanup failed`；清理删除 >0 时记 `chat log cleanup removed %d files`。

- [ ] **Step 1: 更新/新增失败测试**

`tests/test_learning.py` 更新 `FakeLearner`：
```python
class FakeLearner:
    def __init__(self, fail=False, done=True):
        self.fail = fail
        self.done = done
        self.calls = []

    def run_once(self, group, window_start, window_end):
        self.calls.append((group, window_start, window_end))
        if self.fail:
            raise RuntimeError("boom")
        return True

    def window_done(self, group, window_start):
        return self.done
```
- `test_scheduler_runs_once_and_swallows_errors`：传 `clock=lambda: datetime(2026, 12, 23, 17, 30)`，断言 `profile.calls == [("g", datetime(2026, 12, 14), datetime(2026, 12, 21))]`、`style.calls` 相同；`profile.fail` 不影响 style 被调用。
- `test_scheduler_skips_without_group`：`FakeLearner.calls == []` 保持。
- 新增 `test_scheduler_protects_pending_window_and_cleans_after_done(tmp_path)`（2026-12-28 是周一）：
  ```python
  clock = lambda: datetime(2026, 12, 28, 12, 0)  # noqa: E731
  state = LearningState(str(tmp_path / "state.json"))
  collector = ChatCollector(
      True, str(tmp_path / "chat"), (), 1000, 7, state,
      RecordingLogger(), clock=clock,
  )
  for day in (20, 21, 28):
      collector.append("g", "张三", f"m{day}", ts=datetime(2026, 12, day, 10, 0))
  # 画像已完成、群聊参考未完成：仍要保护窗口起始日 12-21
  profile, style = FakeLearner(done=True), FakeLearner(done=False)
  scheduler = LearningScheduler(
      profile, style, lambda: "g", 300, RecordingLogger(),
      collector=collector, clock=clock,
  )
  scheduler.run_once()
  assert profile.calls[0][1:] == (datetime(2026, 12, 21), datetime(2026, 12, 28))
  names = sorted(p.name for p in (tmp_path / "chat").rglob("*.jsonl"))
  assert names == ["2026-12-21.jsonl", "2026-12-28.jsonl"]
  style.done = True
  scheduler.run_once()
  names = sorted(p.name for p in (tmp_path / "chat").rglob("*.jsonl"))
  assert names == ["2026-12-28.jsonl"]
  ```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: FAIL（scheduler 调用参数不匹配；无保护清理逻辑）。

- [ ] **Step 3: 实现**

`core/learning.py`:
- `LearningScheduler.__init__` 增加关键字参数 `collector=None`、`clock=datetime.now`、`weekly_day=0`、`weekly_hour=0`，保存为私有属性。
- `run_once()` 按 Interfaces 描述实现；用 `latest_weekly_window(self._clock(), self._weekly_day, self._weekly_hour)` 计算窗口。
- `cleanup` 调用包裹 try/except 并记 `self._logger.exception("chat log cleanup failed")`。

`app.py`:
- `build_monitor` 中删除：
  ```python
  removed = collector.cleanup()
  logger.info("chat collector enabled; cleaned %d old files", removed)
  ```
  改为 `logger.info("chat collector enabled; cleanup runs with weekly learning")`。
- `LearningScheduler(...)` 增加：
  ```python
  collector=collector,
  weekly_day=config.learning_weekly_day,
  weekly_hour=config.learning_weekly_hour,
  ```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_learning.py tests/test_app.py -q`
Expected: PASS。

- [ ] **Step 5: 全量测试**

Run: `./venv/bin/pytest -q`
Expected: 全部通过（无 failed/error；skipped 维持 2 个左右）。

---

### Task 7: 文档、宿主/guest 部署与实机验证

**Files:**
- Modify: `docs/wxbot-progress.md`（顶部 TODO 标为完成，新增最新更新段）
- Modify（不入库）：宿主 `.env`、guest `/Volumes/work/repo/wxbot/.env`
- 同步：guest `/Volumes/work/repo/wxbot/` 工作树

**Interfaces:**
- Consumes: 前 6 个任务完成的代码；`~/.ssh/wxbot_vm_ed25519` 密钥；guest LaunchAgent `gui/501/com.wxbot`。
- Produces: 运行中的 guest bot 使用新周学习调度与 7 天保留配置，进度文档与实机结果一致。

- [ ] **Step 1: 更新宿主 `.env`**

Run:
```bash
cd /Volumes/work/repo/wxbot
sed -i '' 's/^LEARNING_RETENTION_DAYS=.*/LEARNING_RETENTION_DAYS=7/' .env
grep '^LEARNING_RETENTION_DAYS=' .env
```
Expected: 输出 `LEARNING_RETENTION_DAYS=7`（不要 cat `.env` 全文，含密钥）。

- [ ] **Step 2: 同步代码到 guest 并更新 guest `.env`**

Run（排除运行数据/密钥/虚拟环境）:
```bash
KEY=~/.ssh/wxbot_vm_ed25519
SSH="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=8"
rsync -az -e "$SSH" \
  --exclude='.git' --exclude='.env' --exclude='venv' --exclude='runtime' \
  --exclude='logs' --exclude='.superpowers' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='*.pyc' --exclude='.DS_Store' \
  ./ admin@192.168.64.2:/Volumes/work/repo/wxbot/
$SSH admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && sed -i '' 's/^LEARNING_RETENTION_DAYS=.*/LEARNING_RETENTION_DAYS=7/' .env && grep '^LEARNING_RETENTION_DAYS=' .env"
```
Expected: guest 输出 `LEARNING_RETENTION_DAYS=7`。

- [ ] **Step 3: guest 跑全量测试**

Run:
```bash
$SSH admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && ./venv/bin/pytest -q"
```
Expected: 与宿主一致全部通过。

- [ ] **Step 4: 重启 guest bot 并检查健康**

Run:
```bash
$SSH admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && launchctl kickstart -k gui/501/com.wxbot"
sleep 5
$SSH admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && cat runtime/wxbot.lock && tail -n 30 logs/bot.log && ./venv/bin/python tools/guest_health.py"
```
Expected: 新 PID；日志出现 `wxbot starting`、`chat collector enabled; cleanup runs with weekly learning`；`guest_health.py` 返回 `ok: true` 且群为「今年一起发大财」。

- [ ] **Step 5: 等首个调度 tick（≤300s）验证状态与清理**

Run:
```bash
$SSH admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && grep -E 'profile learning skipped|style learning skipped|chat log cleanup|profiles updated' logs/bot.log | tail -n 10 && python3 -c \"import json;d=json.load(open('runtime/learning_state.json'));print(json.dumps(d['groups'].get('今年一起发大财-d81742',{}), ensure_ascii=False, indent=2))\" && ls runtime/chat_log/今年一起发大财-d81742/"
```
Expected（2026-12-23 周三部署）：最近周界是 2026-12-21 00:00，窗口 `[2026-12-14, 2026-12-21)`；家庭群该窗口无记录 → 日志出现 `profile learning skipped: no records`，家庭群状态新增 `last_profile_window_start == "2026-12-14T00:00:00"`；超过 7 天的旧日志（如家庭群 `2026-12-13.jsonl`）被清理，新的 2026-12-23 日志保留。style 因家庭群预热未完成不写窗口状态（属预期）。

- [ ] **Step 6: 更新 `docs/wxbot-progress.md`**

顶部 TODO-2026-12-23 标记为已完成，并新增「最新更新（2026-12-23：每周学习 + 7 天日志保留）」段，记录：用户调整后的需求（7 天日志、每周一 00:00 学上一完整周、参考包含语言风格 + 近 7 天群聊近况）、新增配置、状态字段、参考两段式格式、清理保护规则、测试结果、guest 部署 PID 与验证结果、下一次自动学习时间（2026-12-28 00:00 学 `[12-21, 12-28)`）。
