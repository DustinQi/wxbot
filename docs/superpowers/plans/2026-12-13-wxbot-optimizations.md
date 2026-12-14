# wxbot 优化实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有视觉 RPA 基础上实现原生引用、每日额度、改名与自动学习子系统，并先让家庭群聊天采集连续运行 3 天。

**Architecture:** 保留现有「窗口截图 → Vision OCR → 布局解析 → 去重 → 回复/发送」主链路；新增按群隔离的聊天采集与后台学习线程（画像抽取 + 风格蒸馏），回复时由 PromptBuilder 拼装人设/风格/画像。所有微信 UI 操作仍是确定性代码，失败一律降级到纯文本发送并记日志。

**Tech Stack:** Python 3.11、pytest、openai SDK、python-dotenv、PyObjC（Quartz/AppKit/Vision）。不新增第三方依赖。

**Spec:** `docs/superpowers/specs/2026-12-13-wxbot-optimizations-design.md`

## Global Constraints

- 运行环境：macOS 14.6、微信 4.1.5、Python 3.11；测试命令 `./venv/bin/pytest -q`。
- 不新增第三方依赖；JSON/哈希/线程用标准库。
- 所有新增配置必须进 `Config` + `load_config`，并同步 `.env.example`。
- `.env` 含真实 Key，绝不打印、提交；`runtime/`、`corpus/`、`logs/` 保持 gitignore。
- 一次只监控当前打开的群；不自动切群。
- 学习日志只记计数/成员名，不记聊天原文。
- 引用/点击失败绝不盲点；必须降级为纯文本点名或普通发送并记 warning。
- 现有 77 个测试必须保持通过；每个任务先写失败测试再实现。
- **提交策略**：除非用户明确要求提交，不要执行 `git commit`/`git push`；计划中的 Commit 步骤是检查点，执行前先询问用户或跳过。任务完成以「测试全绿」为交付标准。

## Review Focus

1. 群名尾部 emoji 被 OCR 读成 `》%` 时，白名单仍必须精确命中 `今年一起发大财💸`，且 `家庭群2` 不能误命中 `家庭群`。
2. 空 @ 的全角 `＠`、OCR 漏空格、别名、多行/多 @ 变体不得调用模型、不得占额度。
3. 引用目标滚出屏幕、文本重复、右键菜单无「引用」时必须降级且不能引用错消息/重复发送。
4. 额度跨 0 点、进程重启、文件损坏、发送者为空/群成员时不得误锁大号或崩溃。
5. 学习数据必须按群隔离，bot-test 重置后不得把画像/风格/预热状态带进家庭群；学习 JSON 损坏或 DeepSeek 失败不得影响回复。

---

## Task 1: 群名归一化容忍尾部 emoji/符号

**Files:**
- Modify: `bridge/layout.py`（`normalize_group_name`）
- Test: `tests/test_layout.py`

**Interfaces:**
- Consumes: 现有 `normalize_group_name(title: str) -> str`、`group_allowed(title, allowed, aliases)`。
- Produces: 同一签名；行为变化：去掉成员数后，继续删除尾部 Unicode 标点（P*）和符号（S*）。

- [ ] **Step 1: 写失败测试**

```python
def test_group_allowed_tolerates_ocr_emoji_noise():
    assert group_allowed("今年一起发大财》%", ["今年一起发大财💸"])
    assert group_allowed("今年一起发大财💸", ["今年一起发大财"])
    assert not group_allowed("家庭群2", ["家庭群"])

def test_normalize_group_name_strips_trailing_symbols_only():
    assert normalize_group_name("bot-test （2）") == "bot-test"
    assert normalize_group_name("今年一起发大财》%") == "今年一起发大财"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest tests/test_layout.py -q`
Expected: 新增用例 FAIL（emoji 噪声未匹配）。

- [ ] **Step 3: 实现**

在 `normalize_group_name` 去掉成员数后，循环删除尾部字符，直到 `unicodedata.category(ch)[0] not in {"P", "S"}`；保留中间的标点/符号不动。注意不要删除尾部汉字/数字/字母。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_layout.py -q`
Expected: PASS（含原有测试）。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 2: 空 @ 忽略与 @ 昵称剥离

**Files:**
- Modify: `bridge/layout.py`
- Modify: `bridge/monitor.py`
- Test: `tests/test_layout.py`、`tests/test_monitor.py`

**Interfaces:**
- Produces:
  - `strip_bot_mentions(text: str, nickname: str, aliases: Sequence[str] = ()) -> str`
  - `has_mention_content(text: str, nickname: str, aliases: Sequence[str] = ()) -> bool`
  - `@dataclass(frozen=True) class PendingMessage: message: ParsedMessage; text: str`
- Consumes: `normalize_text`、`mentions_bot`。

- [ ] **Step 1: 写失败测试**

```python
def test_strip_bot_mentions_variants():
    assert strip_bot_mentions("@小齐哥 你好", "小齐哥") == "你好"
    assert strip_bot_mentions("＠小齐哥", "小齐哥") == ""
    assert strip_bot_mentions("@小齐哥　", "小齐哥") == ""
    assert strip_bot_mentions("@小齐哥 @别人 你好", "小齐哥") == "@别人 你好"
    assert strip_bot_mentions("@小齐 你好", "小齐哥", ["小齐"]) == "你好"

def test_has_mention_content():
    assert not has_mention_content("@小齐哥   ", "小齐哥")
    assert has_mention_content("@小齐哥 测试", "小齐哥")
```

Monitor 测试：

```python
def test_empty_mention_is_ignored():
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥", 500))]
    )
    mon.tick(); mon.tick()
    assert chat.calls == [] and sender.sent == []

def test_mention_is_stripped_before_chat():
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))]
    )
    mon.tick(); mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]
```

（`make_monitor` 的 `BASE` 本任务仍可用旧昵称；Task 6 统一改名。）

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_layout.py tests/test_monitor.py -q`
Expected: ImportError / 断言失败。

- [ ] **Step 3: 实现**

- `strip_bot_mentions`：先 `NFKC`；对每个 target 构造 `@\s*` + 昵称字符间允许 `\s*` 的正则（`re.IGNORECASE`），删除所有匹配；返回 `strip()` 后的文本。只删除机器人自己的 @，保留其他 @。
- `has_mention_content`：`bool(normalize_text(strip_bot_mentions(...)))`。
- `monitor._capture_new`：`mentions_bot` 命中后先算 `cleaned`；若 `normalize_text(cleaned)` 为空，记 `info`（`ignoring empty mention from %s`）并 `continue`；否则 `self._pending.append(PendingMessage(message, cleaned))`。
- `monitor.tick`：从 `PendingMessage.text` 调用 chat；引用/日志仍用 `message`。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_layout.py tests/test_monitor.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 3: 学习状态存储（按群隔离）

**Files:**
- Create: `core/learning_state.py`
- Test: `tests/test_learning_state.py`

**Interfaces:**
- Produces:

```python
def group_key(group: str) -> str
class LearningState:
    def __init__(self, path: str, clock: Callable[[], datetime] = datetime.now, logger=None)
    def get_group(self, group: str) -> dict[str, Any]
    def update_group(self, group: str, **fields: Any) -> dict[str, Any]
    def clear_group(self, group: str) -> None
    def clear_all(self) -> None
```

- `group_key`：`normalize_group_name` 后把非 `[\w一-鿿-]` 替换为 `_`，截断 40 字，末尾加 `-` + SHA1 前 6 位。
- JSON 结构：`{"version": 1, "groups": {"<group_key>": {"group": "<原始群名>", ...}}}`；原子写（tmp + `os.replace`）。
- 损坏文件：重命名为 `<path>.corrupt-<ts>`，重置 `{"version": 1, "groups": {}}`，记 warning。

- [ ] **Step 1: 写失败测试**

```python
def test_group_key_is_stable_and_safe():
    assert group_key("今年一起发大财💸") == group_key("今年一起发大财💸")
    assert "/" not in group_key("a/b")
    assert group_key("a") != group_key("b")

def test_state_persists_and_clears(tmp_path):
    path = str(tmp_path / "state.json")
    s1 = LearningState(path)
    s1.update_group("bot-test", warmup_started_at="t0")
    s2 = LearningState(path)
    assert s2.get_group("bot-test")["warmup_started_at"] == "t0"
    s2.clear_group("bot-test")
    assert LearningState(path).get_group("bot-test") == {}

def test_corrupt_state_is_backed_up(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{bad", encoding="utf-8")
    s = LearningState(str(path), logger=RecordingLogger())
    assert s.get_group("g") == {}
    assert list(tmp_path.glob("state.json.corrupt-*"))
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning_state.py -q`
Expected: ModuleNotFoundError。

- [ ] **Step 3: 实现**

用 `Path.read_text`/`write_text` + `os.replace`；`get_group` 返回副本；`update_group` 合并字段并写回；`clear_group`/`clear_all` 删除条目并写回。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_learning_state.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 4: 聊天采集器

**Files:**
- Create: `core/collector.py`
- Test: `tests/test_collector.py`

**Interfaces:**
- Produces:

```python
class ChatCollector:
    def __init__(self, store_chat_log: bool, chat_log_dir: str,
                 excluded_members: Sequence[str], max_messages: int,
                 retention_days: int, state: LearningState,
                 logger, clock: Callable[[], datetime] = datetime.now)
    def append(self, group: str, sender: str, text: str,
               ts: datetime | None = None) -> None
    def read_since(self, group: str, since_iso: str | None,
                   limit: int, max_chars: int | None = None) -> list[dict]
    def recent(self, group: str, limit: int) -> list[dict]
    def cleanup(self) -> int
```

- 每条：`{"ts": isoformat, "group": group, "sender": sender, "text": text}`，写 `runtime/chat_log/<group_key>/YYYY-MM-DD.jsonl`。
- `store_chat_log=False`：只进内存 `deque(maxlen=max(1000, limit))`，不落盘。
- 排除名单按 `normalize_text(sender)` 精确匹配；空文本跳过。
- 某群第一次 `append` 时，若 state 无记录，写 `collector_started_at` 和 `warmup_started_at`（同一时刻）。
- `cleanup`：删除超过 `retention_days` 的日文件；按文件行数从旧到新删，直到总行数 ≤ `max_messages`。

- [ ] **Step 1: 写失败测试**

```python
def test_append_writes_daily_jsonl(tmp_path):
    state = LearningState(str(tmp_path / "state.json"))
    c = ChatCollector(True, str(tmp_path / "chat"), (), 100, 180,
                      state, RecordingLogger())
    c.append("bot-test", "DustinQ", "hello",
             ts=datetime(2026, 12, 13, 21, 0))
    files = list((tmp_path / "chat").rglob("*.jsonl"))
    assert len(files) == 1
    assert json.loads(files[0].read_text("utf-8").splitlines()[0])["text"] == "hello"
    assert state.get_group("bot-test")["warmup_started_at"]

def test_excluded_member_is_not_stored(tmp_path):
    ...

def test_memory_only_mode(tmp_path):
    ...

def test_cleanup_removes_old_files_and_caps_messages(tmp_path):
    ...

def test_read_since_filters_and_limits(tmp_path):
    ...
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_collector.py -q`
Expected: ModuleNotFoundError。

- [ ] **Step 3: 实现**

按接口实现；读文件按日期排序；`read_since` 用 ISO 字符串比较，取最后 `limit` 条并可选按累计字符截断（从尾部保留）；`recent` 是 `read_since(..., None, limit)`。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_collector.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 5: 采集接入 monitor/app 并启动家庭群采集

**Files:**
- Modify: `config.py`
- Modify: `bridge/monitor.py`
- Modify: `app.py`
- Modify: `.env`（本机，不提交）
- Test: `tests/test_monitor.py`、`tests/test_config.py`

**Interfaces:**
- `Config` 新增：`learning_enabled: bool`、`learning_store_chat_log: bool`、`chat_log_dir: str`、`learning_retention_days: int`、`learning_max_messages: int`、`learning_excluded_members: tuple[str, ...]`。
- `MonitorDeps` 新增：`collector: ChatCollector | None = None`。
- `Monitor.current_group: str | None` 属性（最近一次成功解析的群名）。
- `build_monitor` 在 `learning_enabled` 时构造 `LearningState("runtime/learning_state.json")` + `ChatCollector`，启动时执行一次 `cleanup()`。

- [ ] **Step 1: 写失败测试**

```python
def test_collector_receives_non_at_and_at_messages():
    # FakeCollector records append calls
    # frame: hello, then @小齐哥 测试
    # assert appends == [("bot-test", "DustinQ", "hello"),
    #                    ("bot-test", "DustinQ", "@小齐哥 测试")]

def test_collector_disabled_does_not_append():
    ...

def test_collector_config_defaults():
    cfg = load_config(BASE)
    assert cfg.learning_enabled is True
    assert cfg.learning_store_chat_log is True
    assert cfg.chat_log_dir == "runtime/chat_log"
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_monitor.py tests/test_config.py -q`
Expected: 断言/属性失败。

- [ ] **Step 3: 实现**

- `config.py` 增加字段与解析（`_bool`/`_int`/`_list`/`_str`），默认值按设计文档。
- `monitor._capture_new`：解析出 `title` 后设置 `self._current_group = title`；对每个 `tracker.observe` 的 `direction == "in"` 消息，在日志之后、@ 过滤之前调用 `if self._deps.collector: self._deps.collector.append(message.group, message.sender, message.text)`。
- `app.build_monitor` 构造 collector；`main` 启动时 `collector.cleanup()`。
- 更新 `.env`：`ALLOWED_GROUPS=今年一起发大财💸`、`ALLOWED_GROUP_ALIASES=今年一起发大财`、`PRIMARY_USERS=我看你们熄`、`BOT_NICKNAME_ALIASES=小齐,齐哥`、`LEARNING_ENABLED=true`、`LEARNING_STORE_CHAT_LOG=true`、`CHAT_LOG_DIR=runtime/chat_log`、`LEARNING_RETENTION_DAYS=180`、`LEARNING_MAX_MESSAGES=200000`、`LEARNING_EXCLUDED_MEMBERS=`。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 5: 启动家庭群采集（操作步骤）**

1. 确认微信窗口停在「今年一起发大财💸」。
2. `cd /Volumes/work/repo/wxbot && ./run.sh`（后台或前台均可）。
3. `tail -f logs/bot.log` 确认：`wechat window`、无 `ignoring non-whitelisted group`、有新消息日志。
4. `ls runtime/chat_log/*/` 确认当天 JSONL 增长，首条记录含 `ts/group/sender/text`。
5. 在 `docs/wxbot-progress.md` 记录「家庭群采集开始时间」。
6. **3 天计时从首次成功写入开始。**

- [ ] **Step 6: 提交检查点（用户授权后才执行）**

---

## Task 6: 改名清理与小齐哥人设模板

**Files:**
- Modify: `.env.example`、`prompts/system.md`、`tests/test_config.py`、`tests/test_monitor.py`、`README.md`（若存在）
- Create: `prompts/persona.md`
- Test: `tests/test_config.py`、`tests/test_monitor.py`

**Interfaces:**
- 无新接口；测试中的机器人昵称统一为 `小齐哥`，消息文本用 `@小齐哥 …`。
- `prompts/persona.md` 是 PromptBuilder（Task 15）读取的人设文件，包含占位符。

- [ ] **Step 1: 写失败测试/断言**

更新 `BASE["BOT_NICKNAME"] = "小齐哥"`，monitor 用例的 `@dq抱特` 改为 `@小齐哥`；运行旧测试应因昵称不匹配而失败（若仍用旧常量）。

- [ ] **Step 2: 实现**

- `.env.example`：`BOT_NICKNAME=小齐哥`、`BOT_NICKNAME_ALIASES=小齐,齐哥`。
- `prompts/system.md`：保留通用规则，可加一句「你的名字是小齐哥」。
- 新建 `prompts/persona.md` 模板：

```markdown
# 小齐哥

你是「小齐哥」，家庭群里的 AI 助手，不是大号本人。

## 背景
- 身份/关系：<待补充，例如：家里的晚辈/亲戚>
- 年龄/职业：<待补充>
- 性格：<待补充，默认：随和、幽默、关心家人>

## 说话方式
- 像家里人一样口语化、简短。
- <待补充：常用称呼、口头禅>

## 边界
- 不冒充大号，不编造家人信息。
- 被问是不是真人时，承认自己是 AI 助手。
- 不掺和家庭矛盾，不讨论敏感话题。
```

- [ ] **Step 3: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 4: 提交检查点（用户授权后才执行）**

---

## Task 7: 引用基础（消息锚点 + 发送按钮底部限制）

**Files:**
- Modify: `bridge/models.py`
- Modify: `bridge/layout.py`（`parse_messages` 填充锚点）
- Modify: `bridge/actions.py`（`find_send_button`）
- Test: `tests/test_layout.py`、`tests/test_actions.py`

**Interfaces:**
- `ParsedMessage` 新增字段（带默认值，保持旧构造可用）：`x: float = 0.0`、`w: float = 0.0`、`h: float = 0.0`。
- `find_send_button(rows, input_top: float | None = None, min_x: float | None = None) -> OcrRow | None`；两个参数都为 `None` 时保持旧行为；给定后只接受 `row.y >= input_top` 且 `row.x + row.w/2 >= min_x`。

- [ ] **Step 1: 写失败测试**

```python
def test_parsed_message_has_anchor_bbox():
    msgs = parse_messages(ROWS, 1896, 1416, "bot-test", 0.34)
    assert msgs[1].x == 832 and msgs[1].w == 240

def test_find_send_button_prefers_bottom_input_area():
    rows = [OcrRow("发送", 700, 400, 50, 30),
            OcrRow("发送", 1639, 1195, 51, 28)]
    assert find_send_button(rows, input_top=1280 * 0.76, min_x=0).y == 1195
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_layout.py tests/test_actions.py -q`
Expected: 属性/参数错误。

- [ ] **Step 3: 实现**

- `parse_messages` 构造 `ParsedMessage` 时传入 `x=first_row.x, w=first_row.w, h=first_row.h`。
- `find_send_button` 增加可选参数 `input_top`/`min_x`；给定后过滤；`Sender` 调用时传 `height * INPUT_AREA_RATIO` 和 `chat_left + 0.55 * chat_width`。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_layout.py tests/test_actions.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 8: 引用定位与菜单识别

**Files:**
- Modify: `bridge/actions.py`
- Test: `tests/test_actions.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class QuoteTarget:
    sender: str
    text: str
    y: float

def find_quote_menu_item(rows: Sequence[OcrRow]) -> OcrRow | None
def locate_quote_target(rows, image_width, image_height,
                        chat_pane_x_ratio, target: QuoteTarget) -> OcrRow | None
```

- `find_quote_menu_item`：`normalize_text(row.text) == "引用"`。
- `locate_quote_target`：只考虑聊天区、`row.y >= TITLE_HEIGHT_RATIO*image_height`、`row.x + row.w/2 <= chat_left + 0.55*chat_width`；匹配 `target.text` 第一行归一化文本（`in` 双向包含，要求匹配串 ≥4 字或整行）；多个候选取 `|row.y - target.y|` 最小；最小距离 > `0.5*image_height` 视为找不到。

- [ ] **Step 1: 写失败测试**

用 spike 的菜单行作为 fixture：

```python
QUOTE_MENU_ROWS = [
    OcrRow("@小齐哥 回到测试群了吗？", 764.3, 242.3, 346.5, 48.2),
    OcrRow("复制", 1007.9, 291.0, 58.8, 33.5),
    OcrRow("引用", 1007.9, 840.6, 58.8, 33.4),
    OcrRow("发送", 1639.8, 1195.7, 51.2, 30.7),
]
```

- `find_quote_menu_item` 返回「引用」行。
- `locate_quote_target(..., QuoteTarget("DustinQ", "@小齐哥 回到测试群了吗？", 250))` 返回消息行。
- 同文本在别处（如 out 右侧）不匹配；找不到返回 None；重复文本取 y 最近。

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_actions.py -q`
Expected: ImportError。

- [ ] **Step 3: 实现**

按接口实现纯函数，不做任何点击。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_actions.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 9: Sender 原生引用发送与降级

**Files:**
- Modify: `bridge/actions.py`
- Test: `tests/test_actions.py`

**Interfaces:**
- `ActionDeps` 新增（放末尾，带默认值以兼容旧测试）：`right_click: Callable[[float, float], None] = lambda x, y: None`、`press_escape: Callable[[], None] = lambda: None`、`quote_mode: str = "native"`、`quote_fallback_mention: bool = True`。
- `Sender.send_text(self, text: str, quote: QuoteTarget | None = None) -> bool`。

发送流程（quote 非空且 mode=native）：
1. 区域截图 + OCR → `locate_quote_target`；找不到 → 降级。
2. 右键中心 → sleep 0.4 → 截图 + OCR → `find_quote_menu_item`；找不到 → `press_escape()` → 降级。
3. 点击「引用」→ sleep 0.5 → 截图 + OCR；输入区（`y > INPUT_AREA_RATIO*height`）若无目标文本行 → 降级。
4. 成功：**不清空输入框**，直接粘贴。
5. 降级：`press_escape()`、清空输入框、`text = f"@{quote.sender} {text}"`（仅当 fallback 开启），走普通发送。
6. `quote_mode == "text"`：直接加 `@sender ` 前缀，不做右键。`quote_mode == "off"`：纯文本。
7. 后续分段不传 quote，由 monitor 决定。

- [ ] **Step 1: 写失败测试**

扩展 `FakeDeps`：`right_clicks`、`escapes`、`quote_mode`、`quote_fallback_mention`。构造 OCR 序列：

```python
def test_sender_native_quote_happy_path():
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [target, OcrRow("引用", 1007, 840, 58, 33)]
    quote_input = [OcrRow("@小齐哥 测试", 600, 1100, 300, 30),
                   OcrRow("回复", 640, 1019, 100, 30)]
    send = [OcrRow("发送", 1639, 1195, 51, 28)]
    out = [OcrRow("回复", 1414, 819, 171, 33), PLACEHOLDER]
    deps = FakeDeps([ [target], menu, quote_input, send, out ])
    assert Sender(deps).send_text("回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)) is True
    assert deps.right_clicks == 1
    assert deps.clear_calls == 0
    assert deps.paste_calls == ["回复"]

def test_sender_quote_fallback_when_target_missing():
    deps = FakeDeps([ [], [SEND], [OUT, PLACEHOLDER] ])
    assert Sender(deps).send_text("回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)) is True
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert deps.clear_calls == 1

def test_sender_quote_fallback_when_menu_missing():
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    deps = FakeDeps([ [target], [target], [SEND], [OUT, PLACEHOLDER] ])
    assert Sender(deps).send_text("回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)) is True
    assert deps.escapes == 1
    assert deps.paste_calls == ["@DustinQ 回复"]
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_actions.py -q`
Expected: TypeError（send_text 不接受 quote）。

- [ ] **Step 3: 实现**

把现有 `send_text` 拆成 `_prepare_quote(...) -> bool` 和 `_send_prepared(text, quoted) -> bool`；普通路径保持现有「点击输入框 → 清空 → 粘贴 → 发送 → 验证 → 重试」顺序。引用成功路径跳过输入框点击/清空。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_actions.py -q`
Expected: PASS（含原有发送测试）。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 10: Monitor 引用接入与配置

**Files:**
- Modify: `config.py`
- Modify: `bridge/actions.py`（`ActionDeps` 默认值）
- Modify: `bridge/monitor.py`
- Modify: `app.py`（`right_click_at`、`press_escape`）
- Test: `tests/test_monitor.py`、`tests/test_config.py`

**Interfaces:**
- `Config` 新增：`quote_mode: str`（默认 `native`）、`quote_fallback_mention: bool`（默认 `True`）。启动校验 `quote_mode in {"native","text","off"}`。
- `Monitor.tick`：`chunks` 第一段传 `QuoteTarget(pending.message.sender, pending.message.text, pending.message.y)`，后续传 `None`。
- `app.build_sender` 传入 `right_click=right_click_at`、`press_escape=press_escape`、`quote_mode=config.quote_mode`、`quote_fallback_mention=config.quote_fallback_mention`。

- [ ] **Step 1: 写失败测试**

```python
class FakeSender:
    def __init__(self):
        self.sent = []
        self.quotes = []
    def send_text(self, text, quote=None):
        self.sent.append(text); self.quotes.append(quote); return True

def test_long_reply_quotes_only_first_chunk():
    # reply 长度超过 MAX_REPLY_CHARS -> 2 段
    # assert sender.quotes[0] is not None
    # assert sender.quotes[1] is None

def test_quote_mode_off_disables_quote():
    # config QUOTE_MODE=off
    # assert quotes == [None]
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_monitor.py tests/test_config.py -q`
Expected: 断言失败。

- [ ] **Step 3: 实现**

- `config.py` 增加字段与校验。
- monitor 按上述传参；`FakeSender` 更新。
- `app.py` 增加：

```python
def right_click_at(x, y): ...  # kCGEventRightMouseDown/Up + kCGMouseButtonRight
def press_escape(): ...        # keycode 53 down/up
```

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 5: 实机验证（bot-test 或家庭群，需用户配合发一条 @）**

确认引用块出现、回复发送成功、引用失败时出现 `@昵称` 前缀。记录日志 `quote failed`。

- [ ] **Step 6: 提交检查点（用户授权后才执行）**

---

## Task 11: 每日额度存储

**Files:**
- Create: `core/quota.py`
- Test: `tests/test_quota.py`

**Interfaces:**
- Produces:

```python
QUOTA_NOTICE = "今天累了，我想静静，明天再找我吧"

@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    primary: bool
    used: int
    limit: int
    send_notice: bool

class QuotaStore:
    def __init__(self, path: str, daily_limit: int,
                 primary_users: Sequence[str],
                 clock: Callable[[], datetime] = datetime.now,
                 logger=None)
    def check_and_consume(self, group: str, sender: str) -> QuotaDecision
```

- JSON：`{"date": "YYYY-MM-DD", "counts": {"<group_key>\x1f<normalized_sender>": n}, "notified": {...}}`。
- 跨本地日期重置；大号匹配 `normalize_text` 后不限量/不计数；非大号每次调用 +1；超额当天首次 `send_notice=True`，之后 False。
- 原子写；损坏备份为 `.corrupt-<ts>` 并重置。

- [ ] **Step 1: 写失败测试**

```python
def test_primary_user_is_unlimited(tmp_path):
    q = QuotaStore(str(tmp_path/"q.json"), 1, ["我看你们熄"], clock=lambda: NOW)
    for _ in range(5):
        d = q.check_and_consume("g", "我看你们熄")
        assert d.allowed and d.primary

def test_limit_and_single_notice(tmp_path):
    q = QuotaStore(str(tmp_path/"q.json"), 1, [], clock=lambda: NOW)
    assert q.check_and_consume("g", "张三").allowed
    second = q.check_and_consume("g", "张三")
    assert not second.allowed and second.send_notice
    third = q.check_and_consume("g", "张三")
    assert not third.allowed and not third.send_notice

def test_resets_next_day_and_persists(tmp_path):
    ...

def test_corrupt_file_recovers(tmp_path):
    ...
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_quota.py -q`
Expected: ModuleNotFoundError。

- [ ] **Step 3: 实现**

按接口实现；sender 为空或 `群成员` 时按该字符串计数；`group_key` 从 `core.learning_state` 导入。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_quota.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 12: Monitor 额度集成与固定话术

**Files:**
- Modify: `config.py`
- Modify: `bridge/monitor.py`
- Modify: `app.py`
- Modify: `.env`（本机）
- Test: `tests/test_monitor.py`、`tests/test_config.py`

**Interfaces:**
- `Config` 新增：`primary_users: tuple[str, ...]`（必填，空则 `ConfigError`）、`member_daily_limit: int=50`、`quota_notice_enabled: bool=True`、`quota_file: str="runtime/quota.json"`。
- `MonitorDeps` 新增：`quota: QuotaStore | None = None`。
- `_capture_new` 顺序：`in` → 空 @ 检查 → `quota.check_and_consume` → 超额：`send_notice` 时 `sender.send_text(QUOTA_NOTICE, quote=QuoteTarget(...))`，否则静默；未超额 → 入队。
- 额度提示不进入待处理队列。

- [ ] **Step 1: 写失败测试**

```python
def test_quota_blocks_extra_messages_and_sends_notice_once():
    # limit 1; frame with two @ messages
    # assert len(chat.calls) == 1
    # assert sender.sent == [QUOTA_NOTICE]
    # third message -> no more notice

def test_primary_user_not_limited():
    # PRIMARY_USERS=DustinQ; 3 messages -> 3 chat calls
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_monitor.py -q`
Expected: 断言失败。

- [ ] **Step 3: 实现**

- config 字段/校验；`.env` 增加 `PRIMARY_USERS=我看你们熄`、`MEMBER_DAILY_LIMIT=50`、`QUOTA_NOTICE_ENABLED=true`、`QUOTA_FILE=runtime/quota.json`。
- monitor 集成；app 构造 `QuotaStore` 并注入。
- 额度提示的 quote 用 `pending.message` 的原始 sender/text/y；发送失败只记日志。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 13: 成员画像存储

**Files:**
- Create: `core/profiles.py`
- Test: `tests/test_profiles.py`

**Interfaces:**
- Produces:

```python
class ProfileStore:
    def __init__(self, profile_dir: str, max_facts: int, max_chars: int,
                 clock: Callable[[], datetime] = datetime.now, logger=None)
    def load(self, group: str) -> dict
    def merge(self, group: str, extracted: dict) -> dict
    def render_context(self, group: str, sender: str, max_facts: int = 20) -> str
    def roster(self, group: str, max_members: int = 12) -> str
    def reset(self, group: str) -> None
```

- 文件 `runtime/profiles/<group_key>.json`；结构见设计 5.5.2。
- `merge` 接受 `{"members": {name: {"summary": str, "facts": [{"text","evidence","confidence"}]}}}`；按归一化事实文本去重；更新 `last_seen`；空 summary 保留旧值；超过上限按置信度/新旧裁剪。
- `render_context` 返回提问者 summary + 最多 20 条 facts；无记录返回空串。
- `roster` 返回最多 12 行「昵称：summary」。
- 损坏 JSON：备份 `.corrupt-<ts>` 并返回空结构。

- [ ] **Step 1: 写失败测试**

```python
def test_merge_new_and_duplicate_facts(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge("g", {"members": {"张三": {"summary": "喜欢钓鱼",
        "facts": [{"text": "喜欢钓鱼", "evidence": "周末去钓鱼", "confidence": 0.9}]}}})
    store.merge("g", {"members": {"张三": {"summary": "",
        "facts": [{"text": "喜欢钓鱼", "evidence": "又去钓鱼", "confidence": 0.8},
                  {"text": "住在杭州", "evidence": "我在杭州", "confidence": 0.7}]}}})
    data = store.load("g")
    assert data["members"]["张三"]["summary"] == "喜欢钓鱼"
    assert len(data["members"]["张三"]["facts"]) == 2

def test_render_context_and_roster(tmp_path):
    ...

def test_reset(tmp_path):
    ...
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_profiles.py -q`
Expected: ModuleNotFoundError。

- [ ] **Step 3: 实现**

按接口实现；原子写；字符上限按 facts 顺序累计，超出时丢弃最低置信度/最旧。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_profiles.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 14: 画像抽取学习器

**Files:**
- Create: `core/learning.py`
- Test: `tests/test_learning.py`

**Interfaces:**
- Produces:

```python
class ProfileLearner:
    def __init__(self, client, collector: ChatCollector, state: LearningState,
                 store: ProfileStore, config, logger,
                 clock: Callable[[], datetime] = datetime.now)
    def run_once(self, group: str) -> bool
```

- 触发：`last_profile_ts` 之后有新消息，且（距上次 ≥ `profile_refresh_hours` 或新消息数 ≥ `profile_batch_messages`）。
- 本任务同时给 `Config` 增加：`learning_warmup_days: int=3`、`profile_refresh_hours: float=24`、`profile_batch_messages: int=200`、`profile_batch_chars: int=40000`、`profile_max_facts: int=50`、`profile_max_chars: int=2000`、`profile_runs_per_day: int=3`、`profile_dir: str="runtime/profiles"`。
- 每日批次限制：状态里维护 `profile_runs_date` / `profile_runs_count`；跨日重置；达到 `profile_runs_per_day` 后当天不再抽取，日志记 `profile daily batch limit reached`。
- 预热完成：每次成功抽取后检查 `warmup_started_at` + `learning_warmup_days`；到期且尚未完成时写 `warmup_complete=True` 并记 `learning warmup complete`。
- 读取最近 `profile_batch_messages` 条、总字符 ≤ `profile_batch_chars`。
- 调用 `client.reply(messages)`；消息包含抽取提示 + 现有画像 summary/facts + 聊天记录。
- 解析 JSON（去掉 ```json 围栏）；`store.merge`；`state.update_group(group, last_profile_ts=<最后一条 ts>)`；日志计数。
- 失败：重试一次；仍失败返回 False，不推进水位线。
- 抽取提示必须写死以下规则：只记录明确说过的身份/关系/爱好/近况；不猜测；不记录敏感信息（健康/财务/政治/宗教/性取向）；事实 ≤30 字；重复不输出。

- [ ] **Step 1: 写失败测试**

```python
def test_profile_learner_merges_and_advances(tmp_path):
    # FakeClient returns JSON string
    # run_once -> True; store contains fact; state.last_profile_ts == last ts

def test_profile_learner_skips_without_new_messages(...)
def test_profile_learner_does_not_advance_on_invalid_json(...)
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: ModuleNotFoundError / 属性错误。

- [ ] **Step 3: 实现**

按接口实现；解析失败先重试一次，仍失败记 warning 并返回 False。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 15: PromptBuilder 与 ChatService 集成

**Files:**
- Create: `core/prompt.py`
- Modify: `core/chat.py`
- Modify: `app.py`
- Test: `tests/test_prompt.py`、`tests/test_chat.py`

**Interfaces:**
- Produces:

```python
class PromptBuilder:
    def __init__(self, persona: str, base_rules: str, style_provider,
                 profile_store: ProfileStore, clock: Callable[[], datetime] = datetime.now)
    def build(self, group: str, sender: str) -> str
```

- `style_provider(group) -> str` 返回风格文本（Task 16 实现；本任务可传 `lambda group: ""`）。
- 本任务给 `Config` 增加：`persona_path: str="prompts/persona.md"`、`prompt_max_chars: int=3000`。
- `build` 依次拼：persona、base_rules、style、当前群名/日期、提问者画像、群名册、行为边界；总字符上限 `prompt_max_chars`，超限按「名册 → facts → summary」顺序截断。
- `ChatService.__init__(client, memory, prompt_builder, error_notice_in_group=True)`；`handle_group_message` 调用 `prompt_builder.build(group, sender)` 作为 system 消息。
- 兼容：若传入字符串，仍可作为静态 system prompt（测试/旧调用可继续用）。

- [ ] **Step 1: 写失败测试**

```python
def test_prompt_contains_persona_group_profile_and_rules(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge("家庭群", {"members": {"张三": {"summary": "喜欢钓鱼", "facts": []}}})
    b = PromptBuilder("你是小齐哥", "简洁口语化", lambda g: "风格：短句",
                      store, clock=lambda: datetime(2026, 12, 13, 21, 0))
    prompt = b.build("家庭群", "张三")
    assert "小齐哥" in prompt and "家庭群" in prompt
    assert "喜欢钓鱼" in prompt and "2026" in prompt

def test_prompt_omits_unknown_profile(...)
def test_chat_uses_builder(...)
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_prompt.py tests/test_chat.py -q`
Expected: ModuleNotFoundError / TypeError。

- [ ] **Step 3: 实现**

按接口实现；`app.load_system_prompt` 改为加载 persona + system.md 并构造 PromptBuilder。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 16: 风格蒸馏与工具

**Files:**
- Create: `core/style.py`
- Create: `tools/build_style.py`
- Test: `tests/test_style.py`

**Interfaces:**
- Produces:

```python
def parse_corpus(text: str, primary_users: Sequence[str],
                 assume_primary: bool = False) -> list[str]
def distill_style(client, messages: Sequence[str], max_chars: int) -> str
class StyleLearner:
    def __init__(self, client, collector, state, config, logger,
                 clock: Callable[[], datetime] = datetime.now)
    def run_once(self, group: str, force: bool = False) -> bool
```

- `parse_corpus` 支持 `昵称: 内容`、`昵称：内容`、`[昵称] 内容`；`assume_primary=True` 时整行都是大号发言。
- `distill_style` 的提示要求输出 ≤1500 字风格指南 + 6 组示例；调用 `client.reply`。
- `StyleLearner.run_once`：预热完成或距上次 ≥ `style_refresh_days`，且新大号消息 ≥ `style_min_new_messages` 或 `force`；读取 `corpus/` + 当前群 collector 中的大号消息；写 `runtime/style/<group_key>/profile.md`，旧文件进 history 保留 5 个。
- 本任务给 `Config` 增加：`style_enabled: bool=True`、`style_corpus_dir: str="corpus"`、`style_dir: str="runtime/style"`、`style_refresh_days: int=7`、`style_min_new_messages: int=50`、`style_corpus_max_chars: int=100000`。
- `tools/build_style.py --dry-run` 打印、不写文件；支持 `--group`、`--corpus`。

- [ ] **Step 1: 写失败测试**

```python
def test_parse_corpus_formats():
    text = "我看你们熄: 好的\n[x] hi\n[我看你们熄] 走起\n随便一行"
    assert parse_corpus(text, ["我看你们熄"]) == ["好的", "走起"]
    assert parse_corpus("a\nb", [], assume_primary=True) == ["a", "b"]

def test_style_learner_writes_profile_and_history(tmp_path):
    # FakeClient returns "风格指南"
    # run_once(force=True) -> file exists, history on second run
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: ModuleNotFoundError。

- [ ] **Step 3: 实现**

按接口实现；文件原子写；历史只留 5 个。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest tests/test_style.py -q`
Expected: PASS。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 17: 学习调度器与 app 接线

**Files:**
- Modify: `core/learning.py`
- Modify: `app.py`
- Modify: `config.py`
- Test: `tests/test_learning.py`、`tests/test_config.py`

**Interfaces:**
- `LearningScheduler(profile_learner, style_learner, group_provider: Callable[[], str | None], interval_s: float, logger, stop_event=None)`：
  - `run_once()`：取 group；若 None 跳过；分别调用两个 learner；捕获所有异常并记日志。
  - `start()` 启动 daemon 线程，循环 `stop_event.wait(interval_s)`；`stop()` 置位。
- `Config` 新增：`learning_check_seconds: float`（默认 300）。其余学习配置字段已在 Task 5/14/15/16 增加。
- `app.build_monitor`：构造第二个 `DeepSeekClient` 给学习器；构造 `ProfileStore`、`ProfileLearner`、`StyleLearner`、`LearningScheduler`；`main` 启动 scheduler，退出时 `stop()`。
- `PromptBuilder` 的 `style_provider` 读取 `runtime/style/<group_key>/profile.md`，缺失返回空串。

- [ ] **Step 1: 写失败测试**

```python
def test_scheduler_runs_once_and_swallows_errors():
    # Fake learners record calls; one raises -> other still called; no exception escapes

def test_scheduler_skips_without_group():
    ...
```

- [ ] **Step 2: 运行确认失败**

Run: `./venv/bin/pytest tests/test_learning.py -q`
Expected: 属性错误。

- [ ] **Step 3: 实现**

按接口实现；线程为 daemon；`stop()` 幂等。app 的 scheduler 在 `signal` 退出时停止。

- [ ] **Step 4: 运行测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿。

- [ ] **Step 5: 提交检查点（用户授权后才执行）**

---

## Task 18: 管理工具、文档与最终验收

**Files:**
- Create: `tools/profiles.py`
- Modify: `docs/wxbot-progress.md`、`.env.example`、`README.md`（若存在）
- Test: 手工验收 + 现有测试

**Interfaces:**
- `tools/profiles.py` 子命令：
  - `list --group <群名>`：列出成员与事实数。
  - `show --group <群名> --member <昵称>`：打印 summary + facts。
  - `reset --group <群名> | --all [--include-corpus]`：清理学习数据。
  - `import --group <群名> --format=text <path>`：导入简单行格式到 chat_log。
- 更新 `.env.example` 全部新配置；更新进度文档记录家庭群采集开始时间和 3 天预热状态。

- [ ] **Step 1: 实现 CLI（先写最小测试或手工验证）**

用 `argparse`；直接调用 `LearningState`/`ProfileStore`/`ChatCollector`；不打印原始聊天（show 打印画像事实）。

- [ ] **Step 2: 运行全量测试**

Run: `./venv/bin/pytest -q`
Expected: 全绿（原 77 + 新增）。

- [ ] **Step 3: bot-test / 家庭群验收**

按设计文档 8.2/8.3 逐项执行：空 @、引用、额度（临时调小）、超额话术、画像/风格、reset、3 天预热、2 小时 soak。记录证据到 `docs/wxbot-progress.md`。

- [ ] **Step 4: 提交检查点（用户授权后才执行）**

---

## 自检记录

- **Spec 覆盖**：群名 emoji（Task 1）、空 @（Task 2）、改名/人设（Task 6）、引用（Task 7-10）、额度（Task 11-12）、采集（Task 3-5）、画像（Task 13-14）、提示词（Task 15）、风格（Task 16）、调度/接线（Task 17）、工具/验收（Task 18）。
- **类型一致性**：`QuoteTarget` 在 Task 8 定义、Task 9/10 使用；`PendingMessage` 在 Task 2 定义、Task 9/10 使用；`ChatCollector` 在 Task 4 定义、Task 5/14/16 使用；`LearningState` 在 Task 3 定义、Task 4/11/14/16/17 使用；`ProfileStore` 在 Task 13 定义、Task 14/15/17 使用。
- **Review Focus 对应测试**：Task 1（emoji）、Task 2（空 @ 变体）、Task 8/9（引用降级）、Task 11（额度边界）、Task 3/4/13/14（学习隔离与损坏）。
