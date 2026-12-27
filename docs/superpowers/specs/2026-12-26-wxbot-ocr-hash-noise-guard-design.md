# OCR 误读「艹」为 `#` 的防护（2026-12-26）

## 根因

- 用户确认 DustinQ 原话是「艹，逆子」，其中「艹」是语气词。
- Vision OCR 把「艹」误识别成 `#`，`runtime/chat_log/.../2026-12-23.jsonl` 中该条记为 `#，逆子`（原始 OCR 记录保留不改写）。
- DustinQ 语言风格学习把错误样本当成本人标点习惯，2026-12-25 的运行期 `runtime/style/今年一起发大财-d81742/profile.md` 学到「偶尔用『#』」。
- 模型按画像模仿时把 `#` 扩写成 `#求你了` 一类话题标签结尾。**代码从未新增自动追加话题的逻辑**；这是 OCR 噪声 → 风格画像 → 模型模仿的链路。

## 修复原则

原始聊天日志保留用于审计，不改写历史 OCR 文本；在「送进模型学习/上下文」和「模型输出发送」两侧同时防护，避免同类问题再进入画像或出现在群里。

## 实现

### 1. `core/hashtag_guard.py`

- `sanitize_style_sample(text)`（学习/历史工具输入）：
  - 将 OCR 误读的独立井号语气词（`#，` / `＃，` / `#、` 等，含 `DustinQ：#，逆子` 前缀形式）还原为 `艹` → `DustinQ：艹，逆子`；
  - 移除样本中其余 `#` / `＃`，真实广告话题标签也不会被学成模仿对象的标点或口头禅；
  - 常规文本不变。
- `strip_outgoing_hashtag_artifacts(text)`（模型回复发送前）：
  - OCR 式 `#，逆子` → `艹，逆子`；
  - 删除 `#求你了`、`＃求你了`、`#求你了#` 等话题标签/井号式结尾（含句中话题标签）；
  - 保留普通文本、`C#` / `F#` 等技术写法、URL fragment `/#section`、emoji 键帽 `#️⃣`；
  - 不改写模型正常内容，只处理井号类噪声。

### 2. 风格学习侧 `core/style.py`

- `distill_style` 在拼接群聊样本与模仿对象样本前逐条调用 `sanitize_style_sample`；`StyleLearner` 和 `tools/build_style.py` 共用该入口。
- `STYLE_SYSTEM_TEMPLATE` 增补：样本来自 OCR，可能有错字/乱码/标点误识别（如「艹」被读成 `#`）；只提炼有把握的稳定习惯，绝对不要把 `#`、`＃`、井号当成人物的标点、口头禅、话题标签或示例，也不要输出话题标签。

### 3. 历史查询 `core/history_tools.py`

- `format_chat_history` 把展示文本先经 `sanitize_style_sample`，因此 `get_chat_history` 工具给模型的上下文是 `艹，逆子`，不会再看到错误 `#，逆子`；关键词搜索也基于清洗后的文本。

### 4. 回复发送侧 `core/chat.py` / `core/prompt.py`

- `ChatService` 对原生/本地/回退回复在写入记忆前先 `strip_outgoing_hashtag_artifacts`，再做原有 emoji 清洗；坏结尾不会发到群里，模型记忆也只保存清理后的正文。
- `PromptBuilder` 行为边界新增：不要用 `#` 或 `＃` 生成话题标签、井号开头或井号结尾，不要把 OCR 误识别的 `#` 当标点模仿。
- `FALLBACK_SYSTEM` 同步禁止 `#`/`＃` 话题标签。

### 5. 运行期画像清理（guest，不入库）

- 修改前备份当前画像到 guest `/tmp/wxbot_style_profile_before_ocr_hash_guard_20261226-145819.md`。
- 将 `profile.md` 第 11 行：
  - 旧：`标点：问号多，少用句号，逗号短断，偶尔用「#」；「哦？」可单独成句。`
  - 新：`标点：问号多，少用句号，逗号短断；「哦？」可单独成句。`
- 校验正文中不再有 `#`/`＃`。`history/` 旧版本保留作审计，不会加载进提示词；下次学习输入已净化，不会再学回该错误。

## 测试与验证

- 新增 `tests/test_hashtag_guard.py` 6 条；`tests/test_style.py` 2 条（distill 样本净化/画像不教 `#`）；`tests/test_history_tools.py` 1 条；`tests/test_chat.py` 1 条 + 原生清洗断言；`tests/test_prompt.py` 提示词断言。宿主与 guest 全量 **585 passed, 2 skipped**。
- guest 同步后、重启前离线真实 API：提示词 4918/5000，`偶尔用「#」` 不在提示词中，防 OCR `#` 边界指令存在；回复「…这次就饶你一回 [捂脸] …」无 `#`、无假话题，error=None。
- 部署：备份 guest 源码 `/tmp/wxbot_pre_ocr_hash_guard_backup_20261226-145819.tar.gz`；rsync 代码/测试/文档（不动 `.env/runtime/logs/venv`）；`launchctl kickstart -k gui/501/com.wxbot` PID **35022 → 35204**（runs=27，14:58:40 启动）；guest health `ok=true rows=33`，宿主心跳 `2026-12-26T14:58:44 ok`。
