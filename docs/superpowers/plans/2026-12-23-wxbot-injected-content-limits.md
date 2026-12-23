# 注入内容严格字数封顶（模型压缩） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 对周学习生成并注入提示词的文本做严格字数封顶（群聊参考 1200、成员 summary 200、名册短摘要 30、单条 fact 30），超限时调用模型压缩/重写而不是代码硬截断；压缩失败则不写入、下个 tick 重试。

**Architecture:** 新建 `core/limits.py` 提供 `fit_text_with_model` / `rewrite_text_with_model`（带字数和上限的压缩提示，最多 2 次，失败返回 None）。`core/style.py` 在 `distill_style` 后用 `ensure_style_reference` 严格封顶 `profile.md`；`core/learning.py` 的 `ProfileLearner` 在每块 `_extract` 后、merge 前压缩超限 summary/fact/roster_brief，并为缺失的 roster_brief 生成短摘要；`core/profiles.py` 存储 `roster_brief`，`core/roster.py` 名册优先显示它。

**Tech Stack:** Python 3.11、pytest、现有 DeepSeekClient（学习用 20s 超时）。

**Spec:** `docs/superpowers/specs/2026-12-23-wxbot-injected-content-limits-design.md`

## Global Constraints

- 测试命令 `./venv/bin/pytest -q`；基线 312 passed, 2 skipped，全部完成后仍须全绿。
- 严格封顶默认值：`STYLE_PROFILE_MAX_CHARS=1200`、`PROFILE_SUMMARY_MAX_CHARS=200`、`PROFILE_ROSTER_BRIEF_MAX_CHARS=30`、`PROFILE_FACT_MAX_CHARS=30`；字数按 Python `len(str)`（Unicode 字符数，strip 后）。
- 绝不对生成文本使用切片/硬截断；压缩失败（2 次后仍超限、空回复、调用异常）→ 学习失败：不覆盖旧 `profile.md`、不 merge 该块、不写窗口状态，下个 tick 重试。
- 未超限的文本不额外调用模型。
- 不改 `PromptBuilder` 的 3000 字总上限/裁剪顺序、不改 `PROFILE_MAX_FACTS=50`/`PROFILE_MAX_CHARS=2000`、不改周调度/清理逻辑。
- 不自动 `git add/commit`（用户未要求提交）；只改本计划列出的文件。

## Review Focus

- 压缩结果长度恰好等于上限（`len == max_chars`）应接受；`len == max_chars + 1` 必须重试/失败，不能落盘或合并。
- 模型压缩返回纯空白或调用抛异常时视为失败，不得用原超长文本兜底写入，也不得截断。
- 抽取 JSON 缺少 `roster_brief`（旧模型/输出省略）时应由 summary 经模型生成短摘要；summary 也为空时保持缺省；生成失败则整块失败重试。
- 旧/脏画像数据：`roster_brief` 非字符串应在 `load` 时丢弃；`render_roster` 遇到超长 brief 或超长 summary 绝不能让名册行超过 `max_brief_chars`（回退短 summary 或只显示昵称，不切字符串）。
- `fit_text_with_model` 对未超限文本（含首尾空白）必须直接返回 strip 结果且不调用模型；`rewrite_text_with_model` 无论长度都调用模型。

---

### Task 1: 配置——四个封顶阈值

**Files:**
- Modify: `config.py`（dataclass 字段与 `load_config`）
- Modify: `.env.example`（PROFILE / STYLE 段）
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: 现有 `_int(env, key, default)`（正整数校验，`<=0` 抛 `ConfigError`）。
- Produces: `Config.style_profile_max_chars: int = 1200`、`Config.profile_summary_max_chars: int = 200`、`Config.profile_roster_brief_max_chars: int = 30`、`Config.profile_fact_max_chars: int = 30`。

- [ ] **Step 1: 写失败测试**

`tests/test_config.py` 新增：
```python
def test_injected_content_limit_config_defaults():
    cfg = load_config(BASE)
    assert cfg.style_profile_max_chars == 1200
    assert cfg.profile_summary_max_chars == 200
    assert cfg.profile_roster_brief_max_chars == 30
    assert cfg.profile_fact_max_chars == 30


def test_injected_content_limit_config_validation():
    cfg = load_config(
        {
            **BASE,
            "STYLE_PROFILE_MAX_CHARS": "900",
            "PROFILE_SUMMARY_MAX_CHARS": "150",
            "PROFILE_ROSTER_BRIEF_MAX_CHARS": "40",
            "PROFILE_FACT_MAX_CHARS": "25",
        }
    )
    assert cfg.style_profile_max_chars == 900
    assert cfg.profile_summary_max_chars == 150
    assert cfg.profile_roster_brief_max_chars == 40
    assert cfg.profile_fact_max_chars == 25
    for key in (
        "STYLE_PROFILE_MAX_CHARS",
        "PROFILE_SUMMARY_MAX_CHARS",
        "PROFILE_ROSTER_BRIEF_MAX_CHARS",
        "PROFILE_FACT_MAX_CHARS",
    ):
        with pytest.raises(ConfigError):
            load_config({**BASE, key: "0"})
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_config.py -q`
Expected: FAIL（Config 无新字段）。

- [ ] **Step 3: 实现配置**

`config.py`:
- `Config` 增加上述四个 `int` 字段（在 profile/style 相关字段附近）。
- `load_config` 用 `_int` 解析：
  ```python
  style_profile_max_chars=_int(env, "STYLE_PROFILE_MAX_CHARS", 1200),
  profile_summary_max_chars=_int(env, "PROFILE_SUMMARY_MAX_CHARS", 200),
  profile_roster_brief_max_chars=_int(
      env, "PROFILE_ROSTER_BRIEF_MAX_CHARS", 30
  ),
  profile_fact_max_chars=_int(env, "PROFILE_FACT_MAX_CHARS", 30),
  ```
- `.env.example`：在 PROFILE 段加 `PROFILE_SUMMARY_MAX_CHARS=200`、`PROFILE_ROSTER_BRIEF_MAX_CHARS=30`、`PROFILE_FACT_MAX_CHARS=30`；在 STYLE 段加 `STYLE_PROFILE_MAX_CHARS=1200`。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_config.py -q`
Expected: PASS。

---

### Task 2: 通用模型压缩工具 `core/limits.py`

**Files:**
- Create: `core/limits.py`
- Test: `tests/test_limits.py`（新建）

**Interfaces:**
- Consumes: `client.reply(messages)`（与 `core/style.py` / `core/learning.py` 相同的 LLM client 接口）。
- Produces:
  - `fit_text_with_model(client, text: str, max_chars: int, system_prompt: str, logger=None, *, label: str = "text", attempts: int = 2) -> str | None`
  - `rewrite_text_with_model(client, text: str, max_chars: int, system_prompt: str, logger=None, *, label: str = "text", attempts: int = 2, task: str = "压缩") -> str | None`

- [ ] **Step 1: 写失败测试**

`tests/test_limits.py` 新建：
```python
from __future__ import annotations

from core.limits import fit_text_with_model, rewrite_text_with_model


class RecordingLogger:
    def __init__(self):
        self.calls = []

    def warning(self, *args, **kwargs):
        self.calls.append(args)


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def reply(self, messages):
        self.calls.append(messages)
        value = self.replies.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def test_fit_text_returns_within_limit_without_model_call():
    client = FakeClient([])
    assert fit_text_with_model(client, "  短文本  ", 10, "sys") == "短文本"
    assert client.calls == []


def test_fit_text_accepts_exact_limit_and_compresses_over_limit():
    client = FakeClient(["短"])
    assert fit_text_with_model(client, "五个字符啊", 5, "sys") == "五个字符啊"
    assert client.calls == []

    client = FakeClient(["短"])
    assert fit_text_with_model(client, "六个字符啊啊", 5, "sys") == "短"
    assert len(client.calls) == 1
    assert client.calls[0][0] == {"role": "system", "content": "sys"}
    user = client.calls[0][1]["content"]
    assert "当前 6 字" in user
    assert "上限 5 字" in user
    assert "六个字符啊啊" in user


def test_fit_text_retries_with_shorter_candidate_then_succeeds():
    client = FakeClient(["还是太长的文本", "短"])
    assert fit_text_with_model(client, "原始超长文本内容", 3, "sys") == "短"
    assert len(client.calls) == 2
    assert "还是太长的文本" in client.calls[1][1]["content"]


def test_fit_text_fails_after_attempts_or_on_blank_and_error():
    client = FakeClient(["还是太长", "依然太长"])
    assert fit_text_with_model(client, "超长原文", 2, "sys") is None
    assert len(client.calls) == 2

    client = FakeClient(["   ", RuntimeError("boom")])
    logger = RecordingLogger()
    assert fit_text_with_model(
        client, "超长原文", 2, "sys", logger, label="测试"
    ) is None
    assert len(client.calls) == 2
    assert logger.calls


def test_rewrite_text_always_calls_model():
    client = FakeClient(["钓鱼达人"])
    result = rewrite_text_with_model(
        client, "喜欢钓鱼", 20, "sys", task="改写"
    )
    assert result == "钓鱼达人"
    assert len(client.calls) == 1
    assert "改写" in client.calls[0][1]["content"]
    assert "不超过 20 字" in client.calls[0][1]["content"]
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_limits.py -q`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现 `core/limits.py`**

- `rewrite_text_with_model`：
  - `current = str(text).strip()`；验证 `max_chars > 0`（否则 `ValueError`）。
  - 循环 `attempt in range(1, attempts + 1)`：
    - user 内容：`f"当前 {len(current)} 字，上限 {max_chars} 字。请在不新增信息、不编造的前提下{task}到不超过 {max_chars} 字，只输出结果文本：\n{current}"`
    - `messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user}]`
    - `client.reply(messages)` 异常：`logger.warning("%s compression attempt %d failed: %s", label, attempt, exc)`（logger 非空时）并 continue。
    - `candidate = str(raw).strip()`；若 `0 < len(candidate) <= max_chars` 返回 candidate。
    - 否则 logger.warning 记录尝试次数/长度/上限；若 `candidate` 非空，令 `current = candidate` 供下次重试。
  - 全部失败返回 `None`。
- `fit_text_with_model`：`cleaned = str(text).strip()`；`len(cleaned) <= max_chars` 直接返回 `cleaned`；否则调用 `rewrite_text_with_model(...)` 返回结果（含 `None`）。
- 注意：两个函数不修改传入文本、不做切片。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_limits.py -q`
Expected: PASS。

---

### Task 3: 群聊参考严格封顶（`StyleLearner` + `tools/build_style.py`）

**Files:**
- Modify: `core/style.py`（新增 `STYLE_COMPRESS_SYSTEM`、`ensure_style_reference`、`StyleLearner`）
- Modify: `tools/build_style.py`
- Test: `tests/test_style.py`

**Interfaces:**
- Consumes: `fit_text_with_model`（Task 2）、`Config.style_profile_max_chars`（Task 1）。
- Produces:
  - `STYLE_COMPRESS_SYSTEM: str`（含 `{max_chars}` 占位）
  - `ensure_style_reference(client, text: str, max_chars: int, logger=None) -> str`（返回空串表示失败；成功必满足 `len(result) <= max_chars`）。

- [ ] **Step 1: 写失败测试**

`tests/test_style.py`：
- 扩展 `FakeClient` 支持按队列返回（保持现有 `FakeClient("文字")` 用法）：
  ```python
  class FakeClient:
      def __init__(self, reply="这是风格指南"):
          self.replies = list(reply) if isinstance(reply, list) else [reply]
          self.calls = []

      def reply(self, messages):
          self.calls.append(messages)
          return self.replies.pop(0)
  ```
- import 增加 `ensure_style_reference`。
- 新增：
  ```python
  def test_ensure_style_reference_skips_model_when_within_limit():
      client = FakeClient("短参考")
      assert ensure_style_reference(client, "短参考", 1200) == "短参考"
      assert client.calls == []


  def test_style_learner_compresses_overlong_reference(tmp_path):
      long_ref = "## 群内语言参考\n" + "梗" * 1300
      short_ref = "## 群内语言参考\n短的\n## 群聊近况\n- 张三：在聊装修"
      client = FakeClient([long_ref, short_ref])
      learner, collector, state, client, _ = make_learner(
          tmp_path, client=client
      )
      collector.append(
          "g", "群友甲", "你好呀", ts=datetime(2026, 12, 13, 20, 0)
      )
      state.update_group("g", warmup_complete=True)
      assert learner.run_once("g", *WINDOW) is True
      path = tmp_path / "style" / group_key("g") / "profile.md"
      content = path.read_text(encoding="utf-8")
      assert content == short_ref
      assert len(content) <= 1200
      assert len(client.calls) == 2
      compress_system = client.calls[1][0]["content"]
      assert "## 群内语言参考" in compress_system
      assert "## 群聊近况" in compress_system
      assert "当前" in client.calls[1][1]["content"]


  def test_style_learner_keeps_old_profile_when_compression_fails(tmp_path):
      long_ref = "长" * 1300
      client = FakeClient([long_ref, "还是很长" * 400, "依然很长" * 400])
      learner, collector, state, client, _ = make_learner(
          tmp_path, client=client
      )
      collector.append(
          "g", "群友甲", "你好呀", ts=datetime(2026, 12, 13, 20, 0)
      )
      state.update_group("g", warmup_complete=True)
      path = tmp_path / "style" / group_key("g") / "profile.md"
      path.parent.mkdir(parents=True, exist_ok=True)
      path.write_text("old-reference", encoding="utf-8")
      assert learner.run_once("g", *WINDOW) is False
      assert path.read_text(encoding="utf-8") == "old-reference"
      assert "last_style_window_start" not in state.get_group("g")
      assert len(client.calls) == 3
  ```
（检查原有测试：`FakeClient` 列表兼容后旧测试仍应通过。）

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: FAIL（`ensure_style_reference` 不存在；超长参考被原样写入）。

- [ ] **Step 3: 实现**

`core/style.py`:
- import `fit_text_with_model` from `core.limits`。
- 新增常量：
  ```
  STYLE_COMPRESS_SYSTEM = """你在压缩一份群聊参考。请在不新增信息、不编造的前提下，把下面的参考压缩到不超过 {max_chars} 字：
  - 保留「## 群内语言参考」和「## 群聊近况」两个标题结构；
  - 优先保留群友称呼、常用梗、近况中的关键事实；
  - 不写隐私或敏感内容，不把「小齐哥」描述为机器人、AI 或助手；
  - 只输出压缩后的参考正文，不要解释。"""
  ```
- 新增：
  ```python
  def ensure_style_reference(
      client, text: str, max_chars: int, logger=None
  ) -> str:
      """返回严格 <= max_chars 的参考；失败返回空串。"""
  ```
  内部 `fit = fit_text_with_model(client, text, max_chars, STYLE_COMPRESS_SYSTEM.format(max_chars=max_chars), logger, label="style reference")`；返回 `fit or ""`。
- `StyleLearner.__init__` 增加 `self._profile_max_chars = config.style_profile_max_chars`。
- `StyleLearner.run_once`：在 `distill_style` 非空检查之后、写文件之前：
  ```python
  profile = ensure_style_reference(
      self._client, profile, self._profile_max_chars, self._logger
  )
  if not profile:
      return False
  ```
  之后沿用现有写文件/状态/日志逻辑（`chars=len(profile)` 会是压缩后长度）。

`tools/build_style.py`：
- import `ensure_style_reference`。
- `distill_style` 结果非空后调用 `profile = ensure_style_reference(client, profile, config.style_profile_max_chars, logging.getLogger("style"))`；为空则 `print("参考超过字数上限且压缩失败")` 并 `return 1`；后续 `--dry-run`/写入使用压缩后结果。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: PASS。

---

### Task 4: 画像 `roster_brief` 存储与名册渲染

**Files:**
- Modify: `core/profiles.py`（`load` / `merge`）
- Modify: `core/roster.py`（`render_roster`）
- Modify: `app.py`（roster_provider 传 `max_brief_chars`）
- Test: `tests/test_profiles.py`、`tests/test_roster.py`

**Interfaces:**
- Consumes: `Config.profile_roster_brief_max_chars`（Task 1）。
- Produces:
  - 成员画像 JSON 成员对象新增可选 `roster_brief: str`。`ProfileStore.merge` 保存规则与 summary 一致：`not member.get("summary_manual") or incoming.get("summary_manual")`；`load` 丢弃非字符串 `roster_brief`。
  - `render_roster(scanned: Sequence[str], profiles: dict, max_members: int = 30, *, max_brief_chars: int = 30) -> str`：每行显示 `昵称：短摘要` 或仅 `昵称`；短摘要优先 `roster_brief`（且长度 `<= max_brief_chars`），否则回退 `summary`（仅当 `len(summary) <= max_brief_chars`），否则空（不截断）。

- [ ] **Step 1: 写失败测试**

`tests/test_profiles.py` 新增：
```python
def test_roster_brief_merge_and_update(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "长摘要",
                    "roster_brief": "钓鱼达人",
                    "facts": [],
                }
            }
        },
    )
    assert (
        store.load("g")["members"]["张三"]["roster_brief"] == "钓鱼达人"
    )
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "新摘要",
                    "roster_brief": " 新短摘要 ",
                    "facts": [],
                }
            }
        },
    )
    assert (
        store.load("g")["members"]["张三"]["roster_brief"] == "新短摘要"
    )


def test_manual_summary_protects_roster_brief(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "手动摘要",
                    "summary_manual": True,
                    "facts": [],
                }
            }
        },
    )
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "自动摘要",
                    "roster_brief": "自动短摘要",
                    "facts": [],
                }
            }
        },
    )
    member = store.load("g")["members"]["张三"]
    assert member["summary"] == "手动摘要"
    assert "roster_brief" not in member


def test_load_drops_non_string_roster_brief(tmp_path):
    import json
    from core.learning_state import group_key

    directory = tmp_path
    directory.mkdir(exist_ok=True)
    path = directory / f"{group_key('g')}.json"
    path.write_text(
        json.dumps(
            {
                "group": "g",
                "members": {
                    "张三": {
                        "summary": "x",
                        "roster_brief": 123,
                        "facts": [],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    store = ProfileStore(str(tmp_path), 50, 2000)
    member = store.load("g")["members"]["张三"]
    assert "roster_brief" not in member
```

`tests/test_roster.py` 新增：
```python
def test_render_roster_prefers_brief_and_never_emits_long_summary():
    text = render_roster(
        ["邵大健", "一颗苹果", "李四", "王五", "赵六"],
        {
            "一颗苹果、": {
                "summary": "这是一个很长很长的摘要" * 10,
                "roster_brief": "爱喝茶",
                "facts": [],
            },
            "李四": {"summary": "爱看球", "facts": []},
            "王五": {"summary": "超长摘要" * 20, "facts": []},
            "赵六": {
                "summary": "短摘要",
                "roster_brief": "这是一个超过上限的短摘要",
                "facts": [],
            },
        },
        max_brief_chars=6,
    )
    assert "一颗苹果：爱喝茶" in text
    assert "李四：爱看球" in text
    assert "王五" in text and "王五：" not in text
    assert "赵六：短摘要" in text
    assert "很长很长" not in text
    assert "超过上限" not in text
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_profiles.py tests/test_roster.py -q`
Expected: FAIL（roster_brief 未保存；render_roster 不接受 `max_brief_chars` 且仍显示长 summary）。

- [ ] **Step 3: 实现**

`core/profiles.py`:
- `load` 清理成员时：若 `"roster_brief" in member and not isinstance(member["roster_brief"], str)` → `member.pop("roster_brief", None)`。
- `merge` 在 summary 处理块之后：
  ```python
  roster_brief = incoming.get("roster_brief")
  if isinstance(roster_brief, str) and roster_brief.strip():
      if not member.get("summary_manual") or summary_manual:
          member["roster_brief"] = roster_brief.strip()
  ```
- `_trim` 不改（summary/brief 不计入 facts 字符预算以外逻辑保持不变）。

`core/roster.py`:
- `render_roster` 增加关键字参数 `*, max_brief_chars: int = 30`。
- `append` 内计算短摘要：
  - `roster_brief = str(member.get("roster_brief", "")).strip()` 若 `0 < len(roster_brief) <= max_brief_chars` 使用；
  - 否则取 `summary = str(member.get("summary", "")).strip()`，若 `0 < len(summary) <= max_brief_chars` 使用；
  - 否则 brief 为空，`lines.append(name)`。
- 不切片字符串。

`app.py`：
- `build_monitor` 中 `render_roster(...)` 调用增加 `max_brief_chars=config.profile_roster_brief_max_chars`。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_profiles.py tests/test_roster.py -q`
Expected: PASS。

---

### Task 5: `ProfileLearner` 严格封顶 summary / roster_brief / fact

**Files:**
- Modify: `core/learning.py`（`EXTRACTION_SYSTEM`、`ProfileLearner.__init__/_messages/_constrain_extracted/run_once`）
- Test: `tests/test_learning.py`

**Interfaces:**
- Consumes: `fit_text_with_model` / `rewrite_text_with_model`（Task 2）、四个 Config 字段（Task 1）、`ProfileStore.merge` 保存 `roster_brief`（Task 4）。
- Produces: `ProfileLearner` 处理后返回的 `extracted` 中每个成员 `summary` 长度 ≤ `PROFILE_SUMMARY_MAX_CHARS`、`roster_brief`（有 summary 时一定存在）长度 ≤ `PROFILE_ROSTER_BRIEF_MAX_CHARS`、每条 `facts[].text` 长度 ≤ `PROFILE_FACT_MAX_CHARS`；任一压缩失败整块返回 None（不 merge、不推进窗口）。

- [ ] **Step 1: 更新/新增失败测试**

`tests/test_learning.py`:
- 把 `VALID` 中成员加上 `"roster_brief": "钓鱼爱好者"`（现有测试因此不会触发 brief 生成调用）。
- `test_profile_learner_merges_and_advances` 增加断言：
  ```python
  assert "summary 不超过 200 字" in client.calls[0][0]["content"]
  assert "roster_brief（名册短摘要）不超过 30 字" in client.calls[0][0]["content"]
  assert (
      store.load("g")["members"]["张三"]["roster_brief"]
      == "钓鱼爱好者"
  )
  ```
- 新增：
  ```python
  def test_profile_learner_compresses_overlong_fields(tmp_path):
      overlong = json.dumps(
          {
              "members": {
                  "张三": {
                      "summary": "长" * 250,
                      "roster_brief": "短" * 40,
                      "facts": [
                          {
                              "text": "事" * 40,
                              "evidence": "原话",
                              "confidence": 0.9,
                          }
                      ],
                  }
              }
          },
          ensure_ascii=False,
      )
      learner, collector, state, store, client = make_learner(
          tmp_path,
          [overlong, "压缩摘要", "压缩短摘要", "压缩事实"],
      )
      collector.append(
          "g", "张三", "最近在聊装修", ts=datetime(2026, 12, 13, 20, 0)
      )
      assert learner.run_once("g", *WINDOW) is True
      assert len(client.calls) == 4
      assert "当前 250 字" in client.calls[1][1]["content"]
      assert "上限 200 字" in client.calls[1][1]["content"]
      member = store.load("g")["members"]["张三"]
      assert member["summary"] == "压缩摘要"
      assert member["roster_brief"] == "压缩短摘要"
      assert member["facts"][0]["text"] == "压缩事实"


  def test_profile_learner_generates_missing_roster_brief(tmp_path):
      no_brief = json.dumps(
          {
              "members": {
                  "张三": {"summary": "喜欢钓鱼", "facts": []}
              }
          },
          ensure_ascii=False,
      )
      learner, collector, state, store, client = make_learner(
          tmp_path, [no_brief, "钓鱼达人"]
      )
      collector.append(
          "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
      )
      assert learner.run_once("g", *WINDOW) is True
      assert len(client.calls) == 2
      assert "名册短摘要" in client.calls[1][0]["content"]
      assert "喜欢钓鱼" in client.calls[1][1]["content"]
      assert (
          store.load("g")["members"]["张三"]["roster_brief"]
          == "钓鱼达人"
      )


  def test_profile_learner_compression_failure_keeps_window_pending(tmp_path):
      overlong = json.dumps(
          {
              "members": {
                  "张三": {
                      "summary": "长" * 250,
                      "roster_brief": "钓鱼达人",
                      "facts": [],
                  }
              }
          },
          ensure_ascii=False,
      )
      learner, collector, state, store, client = make_learner(
          tmp_path, [overlong, "还是长" * 80, "依然长" * 80]
      )
      collector.append(
          "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
      )
      assert learner.run_once("g", *WINDOW) is False
      assert len(client.calls) == 3
      assert store.load("g")["members"] == {}
      assert "last_profile_window_start" not in state.get_group("g")


  def test_profile_learner_roster_brief_generation_failure_retries(tmp_path):
      no_brief = json.dumps(
          {
              "members": {
                  "张三": {"summary": "喜欢钓鱼", "facts": []}
              }
          },
          ensure_ascii=False,
      )
      learner, collector, state, store, client = make_learner(
          tmp_path, [no_brief, "超" * 100, "还是超" * 100]
      )
      collector.append(
          "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
      )
      assert learner.run_once("g", *WINDOW) is False
      assert len(client.calls) == 3
      assert store.load("g")["members"] == {}
      assert "last_profile_window_start" not in state.get_group("g")


  def test_profile_learner_empty_summary_skips_roster_brief(tmp_path):
      empty_summary = json.dumps(
          {
              "members": {
                  "张三": {"summary": "", "facts": []}
              }
          },
          ensure_ascii=False,
      )
      learner, collector, state, store, client = make_learner(
          tmp_path, [empty_summary]
      )
      collector.append(
          "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
      )
      assert learner.run_once("g", *WINDOW) is True
      assert len(client.calls) == 1
      assert "roster_brief" not in store.load("g")["members"]["张三"]
  ```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: FAIL（超长字段未压缩、roster_brief 缺失未生成、prompt 文案未变）。

- [ ] **Step 3: 实现**

`core/learning.py`:
- import `fit_text_with_model, rewrite_text_with_model` from `core.limits`。
- `EXTRACTION_SYSTEM` 改为带占位符模板（JSON 大括号写成 `{{` `}}`）：
  ```
  你是家庭群资料整理助手。根据聊天记录和现有画像，只提取成员明确说过的信息。
  规则：
  - 只记录身份、关系、称呼、爱好、近况（近期在做的事、计划、遇到的问题）、习惯。
  - 不猜测；没有明确说过的不要写。
  - 不记录敏感信息：健康、财务、政治、宗教、性取向等，除非成员自己明确说出且对家庭对话必要。
  - 每条事实不超过 {fact_max} 字；summary 不超过 {summary_max} 字；roster_brief（名册短摘要）不超过 {brief_max} 字；重复的事实不要输出。
  - 只输出 JSON，不要解释，格式：
  {{"members": {{"昵称": {{"summary": "成员摘要", "roster_brief": "名册短摘要", "facts": [{{"text": "事实", "evidence": "原话", "confidence": 0.9}}]}}}}}}
  ```
- 新增模块常量提示：
  ```python
  SUMMARY_COMPRESS_SYSTEM = "请在不新增信息、不编造的前提下，把下面的成员摘要压缩到不超过 {max_chars} 字，保留身份、关系和近期关键信息。只输出压缩后的摘要，不要解释。"
  BRIEF_WRITE_SYSTEM = "请根据下面的成员摘要写出一条不超过 {max_chars} 字的名册短摘要，不新增信息、不编造，适合显示在群成员列表里。只输出短摘要，不要解释。"
  BRIEF_COMPRESS_SYSTEM = "请在不新增信息、不编造的前提下，把下面的名册短摘要压缩到不超过 {max_chars} 字。只输出压缩后的短摘要，不要解释。"
  FACT_COMPRESS_SYSTEM = "请在不新增信息、不编造的前提下，把下面的成员事实压缩到不超过 {max_chars} 字，保留原意。只输出压缩后的事实，不要解释。"
  ```
- `ProfileLearner.__init__`：保存 `self._summary_max = config.profile_summary_max_chars`、`self._brief_max = config.profile_roster_brief_max_chars`、`self._fact_max = config.profile_fact_max_chars`。
- `_messages`：system content 用 `EXTRACTION_SYSTEM.format(fact_max=self._fact_max, summary_max=self._summary_max, brief_max=self._brief_max)`。
- 新增 `_constrain_extracted(self, group: str, extracted: dict[str, Any]) -> dict[str, Any] | None`：
  - 遍历 `extracted.get("members", {})`；非 dict 成员跳过（或忽略）；对每个成员构造新 dict：
    - `summary`：`str(...).strip()`；`len > self._summary_max` → `fit_text_with_model(self._client, summary, self._summary_max, SUMMARY_COMPRESS_SYSTEM.format(max_chars=self._summary_max), self._logger, label=f"summary:{name}")`；None → 返回 None；否则替换。
    - `roster_brief`：strip 字符串；`len > self._brief_max` → `fit_text_with_model(..., BRIEF_COMPRESS_SYSTEM..., label=f"roster_brief:{name}")`；None → None。若空且 `summary` 非空 → `rewrite_text_with_model(self._client, summary, self._brief_max, BRIEF_WRITE_SYSTEM.format(max_chars=self._brief_max), self._logger, label=f"roster_brief:{name}", task="改写")`；None → None。结果非空时写入 `roster_brief`。
    - `facts`：遍历列表，dict 项复制；`text = str(...).strip()`；`len > self._fact_max` → `fit_text_with_model(..., FACT_COMPRESS_SYSTEM..., label=f"fact:{name}")`；None → None；否则替换 `text`。
  - 返回 `dict(extracted)` + `members` 替换后的字典。
- `run_once`：每块 `_extract` 成功后调用 `extracted = self._constrain_extracted(group, extracted)`；为 None 时 `self._logger.warning("profile extraction exceeded limits group=%s", group)` 并 `return False`；然后才 `store.merge`。成员集合统计可继续用 constrain 后的 members。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: PASS。

- [ ] **Step 5: 全量测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿（原 312 passed, 2 skipped + 新增测试；无 failed/error）。

---

### Task 6: 文档、guest 部署与实机验证

**Files:**
- Modify: `docs/wxbot-progress.md`（顶部新增最新更新段）
- 同步 guest `/Volumes/work/repo/wxbot/`（rsync，排除 runtime/logs/venv/.env 等）

**Interfaces:**
- Consumes: Tasks 1-5 的代码；`~/.ssh/wxbot_vm_ed25519`；guest LaunchAgent `gui/501/com.wxbot`；guest `.env` 中真实 DeepSeek 配置。
- Produces: 运行中的 guest bot 使用新严格封顶逻辑；进度文档记录完整。

- [ ] **Step 1: 宿主全量测试**

Run: `cd /Volumes/work/repo/wxbot && ./venv/bin/pytest -q`
Expected: 全部通过。

- [ ] **Step 2: 同步 guest 并跑 guest 测试**

Run:
```bash
cd /Volumes/work/repo/wxbot
KEY=$HOME/.ssh/wxbot_vm_ed25519
rsync -az -e "ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=8" \
  --exclude='.git' --exclude='.env' --exclude='venv' --exclude='runtime' \
  --exclude='logs' --exclude='.superpowers' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='*.pyc' --exclude='.DS_Store' \
  ./ admin@192.168.64.2:/Volumes/work/repo/wxbot/
ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=8 admin@192.168.64.2 \
  "cd /Volumes/work/repo/wxbot && ./venv/bin/pytest -q"
```
Expected: 宿主/guest 测试数一致全绿。

- [ ] **Step 3: 重启 guest bot 并检查健康**

Run:
```bash
ssh -i $KEY ... admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && launchctl kickstart -k gui/501/com.wxbot"
sleep 6
ssh ... admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && echo PID=\$(cat runtime/wxbot.lock) && tail -n 8 logs/bot.log && ./venv/bin/python tools/guest_health.py"
```
Expected: 新 PID、日志出现 `wxbot starting` 与 `chat collector enabled; cleanup runs with weekly learning`、`guest_health.py` `ok=true` 且群为「今年一起发大财」。

- [ ] **Step 4: 可选实机验证模型压缩（不改运行时文件）**

Run:
```bash
ssh -i $KEY ... admin@192.168.64.2 "cd /Volumes/work/repo/wxbot && ./venv/bin/python - <<'PY'
import logging, os
from dotenv import load_dotenv
from config import load_config
from core.deepseek import DeepSeekClient
from core.style import ensure_style_reference
load_dotenv('.env')
cfg = load_config(os.environ)
client = DeepSeekClient(api_key=cfg.deepseek_api_key, model=cfg.deepseek_model, base_url=cfg.deepseek_base_url, timeout_s=20.0, max_attempts=3, logger=logging.getLogger('style'))
text = '## 群内语言参考\n' + ('群友称呼和梗的说明内容。' * 150) + '\n## 群聊近况\n' + ('张三：最近在聊装修的事情。' * 50)
out = ensure_style_reference(client, text, cfg.style_profile_max_chars)
print('input', len(text.strip()), 'output', len(out))
print('has_headings', '## 群内语言参考' in out and '## 群聊近况' in out)
PY"
```
Expected: `output <= 1200` 且 `has_headings True`（若模型调用失败则记录实际输出并说明，不写任何运行时文件）。

- [ ] **Step 5: 更新 `docs/wxbot-progress.md`**

顶部新增「最新更新（2026-12-23：注入内容严格字数封顶）」段，记录：用户要求（严格封顶、模型总结压缩、不硬截断）、四个上限与配置名、`core/limits.py` 压缩策略/失败重试语义、群聊参考与画像字段变化（`summary≤200`、`roster_brief≤30`、`fact≤30`、名册优先 brief）、测试结果、guest 部署 PID/健康检查与可选压缩实机验证结果、工作区未提交说明。
