# 群聊学习加入 DustinQ 语言风格模仿（设计）

## 意图

用户希望机器人「小齐哥」在群里说话时模仿 DustinQ 的语言风格、口头禅、语气等。此前
（2026-12-20 人设设计）为了避免与新人设冲突，风格学习被改成只提炼群内称呼/梗且「人设优先」；
本需求改为方案 A：**身份、价值观和毒舌边界仍属小齐哥，但说话语气、句式、口头禅和用词以
DustinQ 的语言风格参考为准**（覆盖原来的诗人/侠客口吻）。

## 约束

- 模仿对象可配置：`STYLE_IMITATE_USERS`（逗号分隔，默认 `DustinQ`）。
- 只提炼语言风格（语气、句式、常用词/口头禅、标点、调侃方式、简短示例），不写入 DustinQ
  的个人事实/隐私；保留小齐哥原有边界（不拿外貌、家人、隐私开涮，不把粗口变成辱骂模板）。
- 群聊参考仍包含「群内语言参考」「群聊近况」；新增 `## {模仿对象} 语言风格` 一段。
- 提示词预算：`PROMPT_MAX_CHARS` 默认 3000 → 5000（实测新版群聊参考 1457 字后，DustinQ /
  我看你们熄 提问提示词分别为 3592 / 3864，留出画像增长余量），保证人设、行为边界与风格参考
  不被裁掉；群聊参考输出控制在 ≤1500 字。
- 不提交 git；部署到 guest 后手动用现有 12-23/12-24 日志重新生成家庭群参考并验证提示词长度。

## 改动点

1. `core/style.py`
   - `STYLE_SYSTEM` 改成三段式输出说明（群内语言参考 / `{模仿对象} 语言风格` / 群聊近况），
     允许且要求模仿对象风格段提炼语言风格；保留机器人身份忽略与隐私规则。
   - 新增 `select_imitate_messages(messages, users)` 从 `发送者：内容` 样本中筛出模仿对象发言。
   - `distill_style(client, messages, max_chars, *, imitate_users, imitate_messages)`：
     system 使用动态标题，user 中同时提供「群聊样本」与「模仿对象发言样本」。
   - `StyleLearner` 读取 `config.style_imitate_users`，传入过滤后的模仿对象样本；日志补充
     imitate 数量。
2. `config.py` / `.env.example`
   - 新增 `style_imitate_users`（`STYLE_IMITATE_USERS`，默认 `DustinQ`）。
   - `PROMPT_MAX_CHARS` 默认改为 4000。
3. `core/prompt.py`
   - `PromptBuilder` 接收 `style_imitate_users`（默认 `("DustinQ",)`）；风格段标题注明
     群友称呼/梗/近况仅作背景参考、语言风格模仿目标、身份边界人设优先。
   - 行为边界改为：身份/价值观/毒舌边界以小齐哥人设为准；说话语气、句式、口头禅和用词模仿
     群聊参考中的模仿对象语言风格；群内称呼/梗/近况仅作背景参考、可自然接上。
4. `prompts/system.md`、`prompts/persona.md`
   - 说话方式改为参考 DustinQ 语言风格（保留身份、毒舌边界，不再强调侠客/诗人腔调）。
5. `app.py`、`tools/build_style.py`
   - 把 `config.style_imitate_users` 传给 `PromptBuilder` / `distill_style`。
6. 测试：`test_style.py`、`test_prompt.py`、`test_config.py` 更新/新增三段式、样本过滤、
   可配置模仿对象、提示词边界断言。
7. 部署与数据：同步 guest，手动用清洗后的 12-23+12-24 日志重新生成家庭群
   `runtime/style/今年一起发大财-d81742/profile.md`，验证包含 `## DustinQ 语言风格`、
   提示词 ≤4000 且含关键边界；重启 bot 并做健康检查。

## 非目标

- 不改成员画像抽取规则；不改周学习调度/窗口/状态语义；不改聊天触发、工具、配额。
- 不把 DustinQ 的隐私事实写进风格参考；不改其他群的人设。
