# /handoff 斜杠命令实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `.claude/commands/handoff.md` 创建项目级 `/handoff` 斜杠命令：只读检查当前需求进度与上下文是否落盘，提示用户手动保存/提交缺口，并输出可直接粘贴到新会话的开场白。

**Architecture:** 单个 Markdown 斜杠命令文件，frontmatter 限制为只读工具，正文用自然语言规定检查清单、缺口提示和开场白模板；不写任何脚本或代码。

**Tech Stack:** Claude Code 2.1 自定义斜杠命令（`.claude/commands/*.md`）。

**Spec:** `docs/superpowers/specs/2026-12-19-handoff-command-design.md`

## Global Constraints

- 命令全程只读：不得创建/修改/删除文件，不得执行 `git add`/`git commit`/`git push`。
- 发现缺口时只提示用户手动保存或提交，等待用户确认后再复查并生成开场白。
- 不读取或输出 `.env` 内容、API Key 等密钥。
- 不硬编码只适用于本仓库的文件名；优先发现 `docs/` 下的进度文档、spec、plan，找不到就明确报告。
- 本任务不提交 git：用户当前工作区有多处未提交改动，且尚未要求 commit。

## Review Focus

- 仓库没有进度文档或 spec 时，命令必须明确报告“未找到”，不得编造路径或内容。
- `/handoff` 不带参数、带需求名、带文档路径三种调用方式都要有合理行为。
- 工作区有未提交改动但进度文档未说明原因/状态时，应被标记为缺口。
- 项目 memory 目录不存在或不可读时，继续执行而不是报错中断。
- 开场白和输出中不得泄露 `.env` 或密钥内容；只允许提及文件名。

---

### Task 1: 创建 `.claude/commands/handoff.md`

**Files:**
- Create: `.claude/commands/handoff.md`

**Interfaces:**
- Consumes: 无
- Produces: 斜杠命令 `/handoff [需求名或文档路径（可选）]`，frontmatter 字段 `description`、`argument-hint`、`allowed-tools`；正文使用 `$ARGUMENTS`。

- [x] **Step 1: 写入并运行结构校验，确认当前失败**

运行以下一次性校验（不落盘测试文件）：

```bash
python3 - <<'PY'
from pathlib import Path
p = Path('.claude/commands/handoff.md')
assert p.exists(), 'missing command file'
text = p.read_text()
assert text.startswith('---\n'), 'missing frontmatter'
fm = text.split('---\n', 2)[1]
for key in ('description:', 'argument-hint:', 'allowed-tools:'):
    assert key in fm, f'missing frontmatter {key}'
assert 'Write' not in fm and 'Edit' not in fm, 'command must be read-only'
body = text.split('---\n', 2)[2]
for marker in ('$ARGUMENTS', 'git status', '只读', '手动保存', '开场白', '未找到', 'memory', '密钥', '未提交'):
    assert marker in body, f'missing body marker: {marker}'
print('handoff command OK')
PY
```

Expected: 在 Step 2 之前失败，报错 `AssertionError: missing command file`。

- [x] **Step 2: 创建 `.claude/commands/handoff.md`**

内容如下（逐字写入）：

````markdown
---
description: 检查当前需求进度与上下文是否已落盘，并生成新会话继续开发的开场白
argument-hint: [需求名或文档路径（可选）]
allowed-tools: Read, Glob, Grep, Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git branch:*), Bash(git rev-parse:*), Bash(pwd:*)
---

你正在执行 `/handoff`：在结束当前会话前，确认继续开发所需的进度和上下文已经落盘，并输出一段可直接粘贴到新会话的开场白。

用户参数：`$ARGUMENTS`
若参数为空，按当前分支、最近改动和进度文档顶部内容判断“当前需求”；若参数是文件路径，直接读取该文件；若参数是需求名，用它筛选相关文档。

## 硬性约束

- 全程只读：不要创建、修改或删除任何文件，不要执行 `git add`、`git commit`、`git push` 或其他写操作。
- 不要读取或输出 `.env` 内容、API Key、令牌等密钥；需要提及时只写文件名。
- 不要臆造文档里没有的进度或决定；找不到信息就明确写“未找到/缺失”。
- 用中文输出，除非用户使用其他语言。

## 第 1 步：收集上下文（只读）

1. 运行并查看：
   - `git branch --show-current`
   - `git status --short`
   - `git diff --stat`
   - `git log --oneline -5`
2. 查找并阅读进度文档：在仓库中查找 `docs/*progress*.md`、`docs/**/*progress*.md`、`docs/**/*进度*.md`、`PROGRESS.md`、`HANDOFF.md` 等；优先使用参数指定的文件，否则选与当前需求最相关、最新的一个，重点读其顶部“最新状态”部分。
3. 查找相关设计与计划：查看 `docs/superpowers/specs/*.md` 和 `docs/superpowers/plans/*.md`（或其他仓库既有约定），按日期和主题选出与当前需求相关的 spec 与 plan，并记录阅读顺序。
4. 检查项目 memory：若存在 `~/.claude/projects/<当前工作目录将 / 替换为 ->/memory/MEMORY.md` 及同目录相关文件，阅读其中与当前需求相关的内容；目录不存在则记为“未找到项目 memory”，不要报错中断。
5. 若参数指向具体文件，补读该文件。

## 第 2 步：核对落盘情况

逐项检查以下内容，判断是否已在文件（或 memory）中记录，且内容是否与当前工作区状态一致：

1. 当前需求目标与范围
2. 已完成、进行中、下一步（可执行的顺序）
3. 关键决定与理由
4. 未验证项、已知问题/阻塞、环境与运行态注意事项
5. 未提交改动：改了哪些文件、为什么未提交、是否已完成或进行中（对照 `git status` 与 `git diff --stat`）
6. 相关设计 spec / 计划 plan 的路径与阅读顺序
7. 测试与验证基线（命令与最近一次结果）
8. 当前会话中新产生、但文档/ memory 尚未记录的决定或进展（如有）

输出一张检查表，每项标注：

- `✅ 已落盘` + 文件路径（或 memory）
- `⚠️ 缺失` + 具体缺什么
- `⚠️ 可能过时` + 哪个文件哪部分与当前状态不一致

## 第 3 步：处理缺口

如果存在任何 `⚠️` 项：

1. 汇总输出：
   - **建议手动写入**：目标文件路径（如进度文档顶部）+ 需要补充的内容摘要；如有需要，也提示更新 memory。
   - **建议手动提交**：涉及哪些文件、可能需要的提交说明；只给建议，不执行。
2. 明确告诉用户：“以上内容需要你手动保存或提交。我不会自动修改文件或执行提交。处理完成后告诉我，我会复查并生成新会话开场白。”
3. 暂停并等待用户回复。用户确认已处理后，快速复查 `git status` 和相关文件，再进入第 4 步；用户若表示不处理直接继续，则在开场白中把剩余缺口写进注意事项。

## 第 4 步：输出新会话开场白

检查通过（或用户确认继续）后，输出一段自包含的开场白，放在可直接复制的代码块中，前面注明“以下开场白可直接粘贴到新会话：”。开场白至少包含：

```text
请先阅读以下文件，然后继续开发：
1. <进度文档路径>（重点看顶部最新状态）
2. <相关 spec 路径>
3. <相关 plan 路径（如有）>
4. <项目 memory 摘要（如有）>

当前状态：
- 分支：<分支名>；工作区：<干净 / 未提交（列出关键文件）>
- 需求目标：<一句话>
- 已完成：<要点>
- 关键决定：<要点及理由>
- 下一步（按顺序）：<可执行步骤>
- 注意事项 / 已知问题：<环境、运行态、风险>
- 测试基线：<命令> → <最近结果>

请先读完上述文档，确认 git 状态和测试基线，然后从“下一步”第一项开始继续；不要重复已完成的工作。
```

要求：

- 内容必须来自实际读到的文档和 git 状态，不编造。
- 不包含 `.env` 内容或任何密钥。
- 如果用户选择带着未解决缺口继续，在“注意事项”中列出这些缺口。
- 输出开场白后，可以补一句提醒用户复制到新会话。
````

- [x] **Step 3: 运行结构校验，确认通过**

Run: 与 Step 1 相同的 `python3 - <<'PY' ...` 校验命令。
Expected: 输出 `handoff command OK`。

- [x] **Step 4: 人工复查文件**

Run: `sed -n '1,20p' .claude/commands/handoff.md`
Expected: frontmatter 含三字段且没有写工具；正文含只读约束、检查表、缺口处理、开场白模板。不执行 git 提交。

- [x] **Step 5: 说明调用方式**

告知用户：Claude Code 需重新加载会话/重启后才能在 `/` 菜单中看到 `/handoff`；可执行 `/handoff`、`/handoff 当前需求名` 或 `/handoff docs/wxbot-progress.md` 验证实际输出。
