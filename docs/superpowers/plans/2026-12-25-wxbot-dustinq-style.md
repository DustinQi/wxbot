# DustinQ 语言风格模仿 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让群聊学习产出包含 DustinQ 语言风格段，并让机器人按该风格说话（身份/边界仍为小齐哥）。

**Architecture:** `StyleLearner` 在原有群聊样本外额外筛出模仿对象发言，传给三段式 `distill_style`；`PromptBuilder` 把风格段作为可见参考并改行为边界为「身份边界人设优先、语言风格模仿对象」；提示词预算升到 4000。

**Tech Stack:** Python 3.11, pytest。

**Spec:** `docs/superpowers/specs/2026-12-25-wxbot-dustinq-style-design.md`

## Global Constraints

- 不提交 git（工作区已有用户未提交改动）。
- 模仿对象通过 `STYLE_IMITATE_USERS` 配置，默认 `DustinQ`。
- 保留小齐哥身份/毒舌边界与隐私规则；风格段不写个人事实/隐私/辱骂模板。
- 部署后需手动重生成家庭群风格参考并验证提示词 ≤4000 含边界。

## Review Focus

- 无模仿对象样本时风格段应写「样本不足」，不能崩溃/误把群友话当 DustinQ。
- `STYLE_IMITATE_USERS` 自定义后标题与样本过滤一致。
- 单独群聊样本与模仿对象样本都传给 LLM，且群内语言参考仍不模仿其他个人。
- `PromptBuilder` 在旧 profile（无风格段）下仍不报错、不超限。
- 提示词超长裁剪行为保持：行为边界必须保留。

---

### Task 1: 配置项与提示词预算

**Files:**
- Modify: `config.py`, `.env.example`, `tests/test_config.py`

- [ ] **Step 1: Write failing tests**

```python
def test_config_style_imitate_users_default_and_custom():
    cfg = load_config(BASE)
    assert cfg.style_imitate_users == ("DustinQ",)
    cfg2 = load_config({**BASE, "STYLE_IMITATE_USERS": " DustinQ , 我看你们熄 "})
    assert cfg2.style_imitate_users == ("DustinQ", "我看你们熄")
```
（及更新 `prompt_max_chars == 4000`、新增 env 断言。）

- [ ] **Step 2: Run test to verify fails**

Run: `./venv/bin/pytest -q tests/test_config.py -k "style_imitate or prompt_max"`
Expected: FAIL（无 `style_imitate_users`、默认值 3000）。

- [ ] **Step 3: Implement**

- `_list(env, key, default="")` 支持默认值；`style_imitate_users = _list(env, "STYLE_IMITATE_USERS", "DustinQ") or ("DustinQ",)`
- `prompt_max_chars` 默认 4000。
- `.env.example` 增加 `STYLE_IMITATE_USERS=DustinQ`，`PROMPT_MAX_CHARS=4000`。

- [ ] **Step 4: Run test**

Run: `./venv/bin/pytest -q tests/test_config.py`
Expected: PASS。

---

### Task 2: 风格学习三段式与模仿样本

**Files:**
- Modify: `core/style.py`, `tests/test_style.py`, `tools/build_style.py`

**Interfaces:**
- Produces: `select_imitate_messages(messages: Sequence[str], users: Sequence[str]) -> list[str]`
- Produces: `distill_style(client, messages, max_chars, *, imitate_users=("DustinQ",), imitate_messages=None) -> str`

- [ ] **Step 1: Write failing tests**

- 更新既有 prompt 断言并新增：
```python
def test_distill_style_includes_imitate_style_section_and_samples():
    client = FakeClient("参考")
    distill_style(
        client,
        ["群友甲：今天吃啥", "DustinQ：别搞", "DustinQ：歇鸡"],
        100,
    )
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "## DustinQ 语言风格" in system
    assert "模仿对象发言样本" in user
    assert "DustinQ：别搞" in user

def test_select_imitate_messages_filters_by_user():
    msgs = ["群友甲：hi", "DustinQ：别搞", "我看你们熄：收到"]
    assert select_imitate_messages(msgs, ["DustinQ"]) == ["DustinQ：别搞"]

def test_style_learner_passes_imitate_samples(tmp_path):
    # append 群友甲 + DustinQ message, run force, assert user prompt has DustinQ message
```

- [ ] **Step 2: Run tests to verify fails**

Run: `./venv/bin/pytest -q tests/test_style.py`
Expected: FAIL（无新参数/段落/函数）。

- [ ] **Step 3: Implement in `core/style.py`**

- `STYLE_SYSTEM_TEMPLATE` 输出三段：`## 群内语言参考`、`## {imitate_label} 语言风格`、`## 群聊近况`；
  保留「不要模仿」（其他个人）、「人设」、「装修」、「不猜测」、「隐私」、
  「不要把「小齐哥」描述为机器人」、`AI 或助手` 等既有语句；总字数上限写 1500。
- `select_imitate_messages(messages, users)`：用 `_LINE_RE` 提取发送者，`sender_matches` 匹配。
- `distill_style(... imitate_users=("DustinQ",), imitate_messages=None)`：生成动态 system；user
  包含「群聊样本（近 7 天）：...」「模仿对象发言样本（{label}）：...」。
- `StyleLearner.__init__` 保存 `self._imitate_users = tuple(getattr(config, "style_imitate_users", ("DustinQ",)))`；
  `run_once` 传 `imitate_users` 与 `imitate_messages=select_imitate_messages(messages, ...)`；
  日志增加 `imitate=%d`。
- `tools/build_style.py` 传 `imitate_users=config.style_imitate_users`。

- [ ] **Step 4: Run tests**

Run: `./venv/bin/pytest -q tests/test_style.py`
Expected: PASS。

---

### Task 3: 提示词与人设文案

**Files:**
- Modify: `core/prompt.py`, `prompts/system.md`, `prompts/persona.md`, `app.py`, `tests/test_prompt.py`

- [ ] **Step 1: Write failing tests**

```python
def test_prompt_iimitation_boundary(tmp_path):
    store = make_store(tmp_path)
    builder = PromptBuilder(
        "你是小齐哥", "规则", lambda group: "## DustinQ 语言风格\n- 口头禅：别搞",
        store,
    )
    prompt = builder.build("家庭群", "张三")
    assert "DustinQ 语言风格" in prompt
    assert "说话语气" in prompt and "模仿" in prompt
    assert "身份、价值观和毒舌边界" in prompt
    assert "仅作背景参考" in prompt
```
（并更新既有断言以包含 "DustinQ"/"语言风格"。）

- [ ] **Step 2: Run tests to verify fails**

Run: `./venv/bin/pytest -q tests/test_prompt.py`
Expected: FAIL。

- [ ] **Step 3: Implement**

- `PromptBuilder.__init__` 增加 `style_imitate_users: Sequence[str] = ("DustinQ",)`；`build` 组装
  `imitate_label = "、".join(...) or "模仿对象"`。
- 风格段标题：`群聊参考（群友称呼、梗、近 7 天群聊近况仅作背景参考；{label} 语言风格用于模仿；身份边界以人设优先）：`
- 行为边界替换原「人设和说话口吻…」一行：
  - `身份、价值观和毒舌边界以小齐哥人设与系统规则为准；说话语气、句式、口头禅和用词模仿群聊参考中的 {label} 语言风格。`
  - `群聊参考里的群友称呼、梗和近况只用于理解背景，话题相关时可自然接上，不要生硬复述或暴露这是学习资料。`
- `prompts/system.md`、`prompts/persona.md` 说话方式改为参考 DustinQ 语言风格，保留身份与边界。
- `app.py` 构造 `PromptBuilder` 时传 `style_imitate_users=config.style_imitate_users`。

- [ ] **Step 4: Run tests**

Run: `./venv/bin/pytest -q tests/test_prompt.py tests/test_app.py`
Expected: PASS。

---

### Task 4: 全量测试、部署与重生成风格参考

- [ ] 宿主 `./venv/bin/pytest -q` 全绿。
- [ ] 同步改动文件到 guest 对应目录，guest 全量 pytest 全绿。
- [ ] 在 guest 用手动清洗脚本（12-23+12-24 记录）重生成
  `runtime/style/今年一起发大财-d81742/profile.md`（含 `## DustinQ 语言风格`）；确保
  DustinQ 样本 55 条左右且忽略夹带引用；验证 `PromptBuilder.build` 长度 ≤4000 含关键段。
- [ ] 重启 guest bot，记录 PID 与 `guest_health.py` 结果；更新 docs/model memory。
