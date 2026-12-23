# wxbot 引用消息读取与图片引用识图设计（2026-12-23）

## 背景与目标

群友 A 发了一段文字或一张图片，用户在群里引用 A 的消息并 @小齐哥 提问。
希望机器人能读到被引用的原文（长文要给全文），如果被引用的是图片则能看懂图片内容，
再结合用户的问题作答。

触发条件严格限定为：**消息同时包含「引用」和「@机器人」**。普通聊天图片、
只发图再单独 @ 都不触发识图。

## 目标

- 识别 incoming 消息里的引用块，把引用内容绑定到该条 @ 消息上。
- 引用文字：
  - 短引用（未折叠）直接使用引用块 OCR 文字，不操作界面；
  - 被折叠的长引用（带省略号或超过阈值）通过右键引用块 →「定位到原文位置」，
    读取原消息完整文字，然后返回原位置；
  - 定位失败时退回使用引用块里的可见片段。
- 引用图片：点击引用块里的缩略图打开微信「图片和视频」窗口，截取原图，
  以 data URL 形式随提问发给 `deepseek-flash`；结束后按 Esc 关闭窗口。
- 引用内容与提问一起进入当前轮请求；不污染聊天收集器、去重和日志。

## 非目标

- 不主动分析聊天里与 @ 无关的图片。
- 不处理引用语音、视频、文件、合并转发等类型（降级为引用块可见文字或忽略）。
- 不用聊天收集器回溯原文（用户明确选择走界面定位原文）。
- 不读微信本地数据库/缓存，不引入新模型、新 Key 或第三方桥。
- 不改人设、风格/画像学习、额度、web 工具、自动聚焦、心跳逻辑。

## 反目标

- 跳转原文或打开图片窗口期间，把历史消息（尤其是历史 @）当成新消息回复。
- 操作失败后让聊天停在滚动中间或图片窗口未关闭，影响后续轮询。
- 引用文字识别误伤普通消息（例如正文恰好以「某某：」开头）。

## 实测依据（2026-12-23，guest `bot-test`，WeChat macOS，1600/1760×1280 截图）

- 引用块显示在**消息气泡下方**：灰色小字、左侧一条浅灰竖线；第一行格式为
  「发送者：被引用文字」。图片引用的引用块只有「发送者：」+ 一个约 46×74 px
  的小缩略图（与发送者标签同一行，位于其右侧）。
- 通过像素采样可稳定区分引用文字与正文：正文文字最暗像素亮度约 23–39，
  引用文字约 160，聊天背景为 250（RGB 250,250,250）。
- 长文本引用会被折叠：样本中保留约 42 字，末尾带省略号（如《加班志》只显示到
  「只因领导…」）。
- 左键单击/双击引用文字块无跳转反应（仅悬停浅灰底）；**右键**弹出菜单仅一项
  「定位到原文位置」，点击后聊天滚动到原消息并显示全文，右下角出现「回到引用
  位置」按钮。`app.scroll_chat_to_bottom` 验证可滚回底部。
- 点击引用图片缩略图会打开独立的微信窗口「图片和视频」（owner 微信、layer 0，
  约 825×757），显示清晰原图（车牌/车型可辨）；Esc 可关闭，主聊天窗口恢复。
- 现有 `parse_messages` 把引用块当作独立消息（如 `DustinQ：`、`小齐哥：就这个群
  别的没有`），造成 collector 噪声，且这些消息因为没有 @机器人不会进入对话。
- `deepseek-flash`（DeepSeek-V4.1-Flash）`input_modalities` 为 `["text","image"]`；
  实测向 `/chat/completions` 发送 OpenAI 兼容的 `image_url`（base64 data URL）
  返回 200 并正确识别图片。模型会先输出 `reasoning_content`，未限制 `max_tokens`
  时正常返回 `content`；不要设置过小的 `max_tokens`。
- 人工滚动聊天时，现有机器人的 stale 检测会触发 `chat pane stale` 并尝试刷新，
  说明引用解析期间必须暂停把界面帧喂给消息解析/追踪。

## 方案选择

- **方案 A（已选）**：聊天窗内解析引用块；图片引用点缩略图截原图；
  折叠长文用右键「定位到原文位置」读全文。
  - 短引用直接读引用块；折叠长引用才触发界面跳转；图片引用点缩略图。
  - 失败降级到引用块可见文字（图片则只带文字标记），不查聊天记录。
- 方案 B（全部跳转原文）：每次滚动聊天，慢且容易打乱消息去重，不选。
- 方案 C（读微信本地缓存/数据库）：违背项目不依赖协议/数据库解密的约束，不选。

## 详细设计

### 1. 数据模型

`bridge/models.py`：

```python
@dataclass(frozen=True)
class ParsedQuote:
    sender: str                 # 引用块里的发送者显示名，如 "小齐哥" / "DustinQ"
    text: str                   # 引用块里可见的被引用文字（图片引用为空）
    truncated: bool             # 是否疑似折叠（末尾省略号或长度超过阈值）
    has_image_hint: bool        # 冒号后无文字（可能是图片/其他非文本）
    label_row: OcrRow           # 引用块第一行（发送者标签所在行），用于点击/右键
    rows: tuple[OcrRow, ...]    # 引用块的全部 OCR 行
```

`ParsedMessage` 增加可选字段 `quote: ParsedQuote | None = None`。

`transport/base.py`：

```python
@dataclass(frozen=True)
class QuotedMessage:
    sender: str
    text: str = ""                       # 完整被引用文字（或降级片段）
    image_data_url: str | None = None    # 图片引用的 data URL（读取失败时为 None）
    kind: Literal["text", "image", "unknown"] = "text"  # 引用类型

@dataclass(frozen=True)
class Message:
    group: str
    sender: str
    text: str
    is_at_me: bool = False
    msg_ref: Any = None
    quote: QuotedMessage | None = None
```

所有新字段都有默认值，保持现有 Transport 实现和测试兼容。

### 2. 引用块识别与解析（`bridge/layout.py`）

`parse_messages` 增加可选参数 `is_muted: Callable[[OcrRow], bool] | None`。
`VisualTransport` 用当前截图提供实现（见第 5 节像素工具）；其他调用方不传时
保持现有行为，不影响旧测试。

- 行分类：`is_muted(row)` 为真、且块内首行以「1–20 字符 + `:`/`：`」开头的
  文本块，视为引用块。发送者标签提取为冒号前文本，首行冒号后文本与同块后续行
  合并为引用文字（行间按现有习惯用 `\n` 连接）。冒号后为空时
  `has_image_hint=True`。
- 引用块不生成独立 `ParsedMessage`，而是挂到**上方最近一条消息**（同一气泡
  下方）：继承该消息的 `direction`；若上方没有消息块（例如引用块被滚到屏幕顶部），
  直接丢弃该引用块行。
- 注意：微信的发送者昵称（`DustinQ` 等）与引用块一样是灰色文字（`is_muted` 也为
  真），不能按灰色排除发送者候选；发送者识别继续用现有几何规则（昵称行 + 气泡行
  的 x 偏移与行距）。引用块仍按「整块灰色 + 首行是 1–20 字符发送者加冒号」识别。
  多行引用块用现有块合并规则（同 x、行距）聚成一块。
- 浮动按钮文案「回到引用位置」「跳转到最新消息」加入 `_SYSTEM_MARKERS` 噪声过滤，
  不会成为消息或干扰跳转后的解析。
- 折叠判定 `truncated`：规范化后的引用文字（去掉末尾空白）以 `…`/`...`/`⋯`
  或孤立的 `.` 结尾，或引用文字长度 ≥ 30 字（实测折叠约在 40 字以上，取 30
  更稳妥；多跳一次定位没有副作用）。
- 文本引用的 `sender` 保留去除首尾空白后的结果；冒号前文本必须在 1–20 字符内，
  否则不算引用块（避免把正文里的冒号句误判）。
- 普通消息（含现有全部用例）在 `quote is None` 时行为与之前完全一致。

### 3. 引用解析器（新模块 `bridge/quotes.py`）

`QuoteResolver` 负责需要操作界面的部分，依赖通过构造参数注入以便测试：
`get_window`、`capture_window`、`capture_screen`、`ocr`、`image_size`、`click`、
`right_click`、`press_escape`、`activate`、`sleep`、`find_viewer_window`、
`restore_bottom`（复用 `app.scroll_chat_to_bottom`）、`scroll_chat`（小步滚动）、
`read_clipboard`（读取右键「复制」后的文本）以及 `logger`。

#### 3.1 文字引用：折叠长文定位原文

`resolve_text(sender, snippet, truncated) -> str`（内部重新截屏定位标签行/原消息）：

1. 若 `truncated` 为假：直接返回 `snippet`，不做任何界面操作。
2. 折叠时：
   - 重新截取当前窗口，OCR 定位该引用块标签行（灰色行，规范化文本以
     `sender：` 开头且包含引用文字前几个字），以适配轮询期间新消息把内容顶上去
     的情况；
   - 将标签行中心换算为屏幕坐标，右键 → 等待约 0.7s → 截全屏并 OCR →
     找到包含「定位到原文位置」的菜单项（全屏图像坐标按 `screen_size / image_size`
     换算）→ 左键点击 → 等待约 0.8s 让聊天跳到原消息；
   - **首选**：在跳转画面里找到原消息首行（同一侧、规范化文本是引用文字前缀的
     行），右键 → 菜单里找到「复制」→ 读取调试机的剪贴板字符串，校验其规范化
     文本以引用前缀开头后返回全文。剪贴板复制能精确拿到跨段/超长/被浮动按钮
     遮挡的原文，比 OCR 可靠。找不到复制菜单、剪贴板为空或不匹配时走下面的
     OCR 回退。
   - **OCR 回退**：截取主窗口并 OCR，重跑 `parse_messages`（同样带 `is_muted`）
     得到跳转画面里的消息列表；引用文字首部可能跨多个消息块（微信长消息/分段
     会被 `parse_messages` 拆成多个相邻块，实测《加班志》被拆成 5 块）。从文本
     是引用前缀的那一块开始，拼接后续同方向（同发送者）且垂直间距在段落范围内
     的相邻块，直到内容覆盖引用前缀，返回拼接文本；对非常长的原文可再向下做
     最多 2 次小步滚动并截图，按行去重合并（`merge_ocr_text`），仍无法完整时
     返回已取到的内容。
   - 无论成功失败都在 `finally` 中返回原位：优先 OCR 找到「回到引用位置」按钮并
     点击；若画面出现「跳转到最新消息」按钮也点击它（新消息在跳转期间到达时
     会保留该按钮）；然后调用 `restore_bottom`（`scroll_chat_to_bottom`）；
     等待约 0.5s。恢复期间不把中间画面交给 `MessageTracker`。
   - 任意一步失败（菜单没出现、菜单项找不到、原消息匹配不到、定位超时）：按 Esc
     关闭菜单（若打开）、恢复原位、记录 warning，并返回引用块可见的 `snippet`
     （去掉末尾省略号后保留原样，或按原样返回）。
3. 日志记录 `quote text resolved via jump chars=…` 或
   `quote text jump failed; using snippet`；不打印被引用全文（遵循现有
   `LOG_MESSAGE_TEXT` 风格，摘要即可）。

#### 3.2 图片引用：缩略图 → 原图窗口 → data URL

`resolve_image(sender, image, rows, label_row=None) -> ImageQuoteResult(is_image, data_url)`：

1. 先判断是否真的是图片引用：在引用块区域内（标签行右侧及下方、排除标签文字
   自身 bbox 以及同区域内的 OCR 文字行 bbox）寻找与聊天背景色
   （实测 RGB 250,250,250）色差超过阈值的像素，取最大连通块或非背景像素的
   包围盒，要求宽、高均 ≥ 20 px（截图坐标系）、长宽比在合理范围（约 0.2–5）。
   文字引用的内容已被 OCR 行覆盖，因此减去 OCR 行 bbox 后不会把普通引用文字
   误判为缩略图。找不到则视为非图片，返回 `None`（后续按无图引用降级）。
   —— 非目标类型（视频/文件等）若恰好也渲染成缩略图，会进入点击流程；是否
   真当图片处理由下一步的窗口校验决定，校验不过则降级。
2. 激活微信窗口（`activate`），点击缩略图包围盒中心，等待约 1.0–1.5s。
3. 通过 `find_viewer_window`（`bridge/window.py` 新增：列出微信进程的 layer 0
   窗口，排除主窗口 id，优先生成标题为「图片和视频/图片/视频」的窗口）找到原图
   窗口；如未找到，或找不到新出现的微信窗口，记录 warning、按 Esc 关闭可能的
   残留并返回 `None`。若新窗口标题不像图片查看器（不是「图片和视频/图片/视频」），
   同样按 Esc 关闭并返回 `None`，避免截错窗口。
4. 截取原图窗口图片：优先按窗口 id 用现有 `capture_window_image` 方式捕获；
   若窗口捕获失败则截全屏并按窗口 bounds 裁剪。在窗口截图内按近白背景找最大
   非背景区域作为图片内容区域裁剪（找不到就用整个窗口截图）。把图片缩放到长边
   ≤ 1280 px、编码为 JPEG（质量约 0.85；窗口捕获异常时可退 PNG），生成
   `data:image/jpeg;base64,...` data URL。控制单图 payload 大小（估算 ≤ 1 MB）。
5. `finally` 中按 Esc 关闭图片窗口，等待约 0.6s；必要时再按一次 Esc；确认主窗口
   仍在且聊天画面未被滚动。
6. 日志记录 `quote image captured bytes=… size=…x…`，不打印 data URL。

#### 3.3 解析时机与轮询

- **只有 `is_at_me` 为真的消息才调用解析器做界面操作**（严格符合「引用 + @」
  触发条件）。`parse_messages` 仍对所有消息被动解析并挂上 `ParsedQuote`（这样
  引用块不会变成独立消息或 collector 噪声），但非 @ 消息只走原有收集/忽略流程，
  不点击、不跳转、不截图、不回复。剥离 @ 后没有额外文字（只有引用）的 @ 消息
  仍然响应；没有 @ 的引用消息不回复。
- 对需要解析的 @ 消息：
  - `has_image_hint` 为真：调用 `resolve_image` 得到 data URL；得到图片时
    `QuotedMessage(sender, text="", image_data_url=…, kind="image")`；图片引用
    但读取/编码失败时为 `kind="image", image_data_url=None`（见第 5 节标记格式）；
  - 有文字：按 `truncated` 决定是否 `resolve_text`；若缩略图检测判定为图片引用，
    不做文字跳转；文字引用得到 `kind="text"`；
  - 既无文字也无图片：`kind="unknown"`（语音/文件/转发等非目标类型）。
- 解析是阻塞的（典型仅折叠长文或图片引用才发生，约 2–4 秒）。解析期间不调用
  `MessageTracker.observe`，也不把跳转/窗口画面作为消息输入；恢复原位后正常
  返回本批 `Message`，期间新到的消息留在屏幕上，下一次 poll 继续发现。
- 同一批出现多条带引用消息时，每条解析前都重新截屏定位，避免坐标过期。
- 解析过程中遇到任何异常都捕获并降级（保留文字片段或无图），不让 `poll()` 抛出。
- stale 检测需要引用感知：
  - `preview_is_stale` 的可见文本集合除 `message.text` 外也包含
    `message.quote.text`（以及引用发送者标签），这样侧边栏预览显示被引用内容或
    `[图片]`（开头 `[` 原本就跳过）时不会误判 stale；
  - 若当前帧里存在 @ 机器人的 incoming 消息，跳过 stale 的 `baseline(messages)`
    重置与延迟返回，直接进入 `observe`/解析流程，避免把刚到达的 @ 消息标记为
    已见而丢弃（尤其是「只有引用 + @」或图片引用的消息）。
- 若恢复原位后侧边栏预览与当前画面短暂不一致，现有的 `scroll`/`switch` 刷新
  仍作为兜底。

### 4. 像素与图像工具（`bridge/capture.py`）

新增可测试的纯函数/工具（不新增依赖，使用现有 Quartz/CoreGraphics）：

- `image_pixels(image)` / 像素采样：将 `CGImage` 绘入 RGBA bitmap context，供
  局部区域采样（可复用一次绘制结果，避免每行重复绘制）。
- `row_text_luminance(pixels, width, height, row) -> float | None`：在 OCR 行 bbox
  内过滤接近背景色的像素，取最暗 5%–10% 像素的平均亮度。用于 `is_muted`：
  亮度高于阈值（约 100，阈值为常量，按实测 23–39 vs 160 留足余量）判定为灰色
  引用文字。仅对候选引用行调用以控制开销。
- `find_non_background_bbox(pixels, region, background, tolerance, min_size)`：
  在给定区域内找非背景像素包围盒，用于缩略图定位和原图内容裁剪。
- `crop_image(image, x, y, w, h)`、`resize_image(image, max_edge)`、
  `encode_image_data_url(image, format="jpeg", quality=0.85) -> str`：生成带
  `data:` 前缀的 base64 字符串。
- `find_wechat_windows(pid)`（`bridge/window.py`）：返回窗口列表，供
  `find_viewer_window` 排除主窗口、选择新出现的原图窗口。

### 5. 对话与多模态接入

- `core/chat.py`：`ChatService.handle_group_message(group, sender, text, quote=None)`。
  - 构造文字表示 `display_text`（按 `quote.kind` 区分，`{text}` 为用户提问，
    可以为空——只有引用+@时也响应）：
    - `text` 且有引用文字：`[引用 {quote.sender} 的消息：{quote.text}]\n{text}`；
    - `image` 且 `image_data_url` 非空（图片会随请求附上）：
      `[引用 {quote.sender} 的图片]\n{text}`；
    - `image` 但 `image_data_url` 为空（读取/编码失败）：
      `[引用 {quote.sender} 的图片（读取失败）]\n{text}`，不附图片；
    - `unknown`（语音/文件/转发等，或无文字无图）：
      `[引用 {quote.sender} 的消息]\n{text}`，不附图片。
    只有真正拿到了图片才写「图片」并附图，避免模型凭空编造图片内容。
  - 记忆策略：`GroupMemory.append_user` 存 `display_text`（纯文本）。图片本身
    不写入历史，只在当前轮请求里附带，避免历史膨胀；后续追问依靠助手回复文本。
  - 请求构造：system + 历史；若 `quote.image_data_url` 存在，当前这条用户消息的
    `content` 用 OpenAI 多模态数组：
    ```python
    [
        {"type": "text", "text": display_text},
        {"type": "image_url", "image_url": {"url": quote.image_data_url}},
    ]
    ```
    历史消息仍为纯文本。请求成功后 `append_assistant` 逻辑不变。
  - 接口失败策略：多模态请求若返回 `DeepSeekError`（超时、4xx/5xx、模型不支持
    图片等），沿用现有统一处理返回 `ERROR_NOTICE` 并记录错误，**不做**自动去掉
    图片重试（避免重复调用/重复消耗额度）；降级只覆盖请求前的捕获/编码失败
    （见上方标记格式）。当前部署配置 `deepseek-flash` 已验证支持图片输入；
    若未来配置了纯文本模型，图片请求会走该失败路径。
- `core/deepseek.py`：`reply(messages)` 和工具循环已经透传 `messages`，
  只需确认多模态 `content` 列表可用并补测试；不设置 `max_tokens`（防止
  `deepseek-flash` 的 reasoning 占满额度导致 content 为空）。
- `core/runtime.py`：
  - `_ingest`：剥离 @ 后文字为空但 `message.quote is not None` 时不再忽略，
    仍然入队（`PendingMessage` 保留 `Message` 以便取 `quote`）。
  - 调用 `handle_group_message(..., quote=message.quote)`；日志补充
    `quote=text|image|none`、`quote_chars`，不打印 data URL 或长原文。
  - 收集器：仍只记录 `message.text`（提问本身）；引用块不再作为独立消息进入
    collector；文本引用的原文已在它最初出现时（若为 incoming）被收集，不重复。
  - `transport/base.py` 的 `Message.msg_ref` 仍是回复时引用的目标，不受影响。
- `app.py`：构造 `QuoteResolver`（复用 `click_at`/`right_click_at`/
  `press_escape`/`capture_full_screen`/`scroll_chat_to_bottom`/`find_wechat_window`
  等现有函数）并注入 `MonitorDeps` → `VisualTransport`；聊天用 `DeepSeekClient`
  的 `timeout_s` 从 20s 提到 45s（图片 + reasoning 可能超过 20s），其余参数不变。
- 不新增必填环境变量；阈值、等待时间、图片压缩参数作为模块常量（可测试）。

### 6. 测试计划

单元测试（不依赖真实界面，使用 fake 依赖/合成像素）：

- `tests/test_layout.py`：
  - 文字引用块（短引用）挂到上方气泡，不产生独立消息，`quote.sender/text` 正确；
  - 多行引用合并、折叠判定（省略号/长度阈值）；
  - 图片引用（冒号后为空）`has_image_hint=True`，标签行保留；
  - 引用块在屏幕最上方无前置消息时被丢弃；
  - 发送者冒号正文（超长/无冒号）不误判；
  - outgoing 消息后的引用块被挂到 outgoing，不进入 incoming；
  - 现有全部布局用例不变。
- 新增 `tests/test_quotes.py`：
  - 像素工具：合成 CGImage/像素数据验证 `is_muted` 亮度阈值、缩略图 bbox 定位、
    背景排除、data URL 编码/缩放/长边限制；条件允许时用纯 Python 构造小图。
  - `QuoteResolver`：短引用不触发任何点击；折叠引用触发右键→菜单点击→跳转读取
    原文→恢复原位（调用「回到引用位置」或 scroll 兜底）；菜单缺失/原消息缺失
    降级到片段且恢复原位；图片引用点击缩略图→找到 viewer 窗口→捕获→Esc 关闭；
    viewer 未出现时按 Esc 并降级；解析异常不抛出。
  - `find_viewer_window` 在多窗口列表里排除主窗口并选中最合适的微信窗口。
- `tests/test_chat.py` / `tests/test_deepseek.py`：
  - 带文字引用时记住的 user 文本包含引用，请求 content 仍为字符串；
  - 带图片引用时当前轮 content 为多模态数组且包含 image_url，历史消息仍是字符串；
  - 空问题 + 引用仍调用模型；DeepSeekClient 传透 content 数组且工具调用路径正常。
- `tests/test_runtime.py` / `tests/test_monitor.py`：
  - quote 字段从 Transport 传到 ChatService；collector 不收到引用行；
  - 空 @ + quote 不被丢弃；无 quote 的行为与之前一致。
- `tests/test_window.py`：窗口选择辅助函数。
- 全量 `./venv/bin/pytest -q` 保持通过（当前 239 passed, 2 skipped）。

实机验证（部署到 guest 后，在 `bot-test`）：

1. 引用一条短文字消息 + `@小齐哥 问题`：无界面跳转，回答能引用原文内容。
2. 引用一条长文字消息（如《加班志》）+ `@小齐哥`：日志出现跳转定位、读到全文、
   回到原位；回答基于完整原文；无重复回复历史 @；无 stale 刷新死循环。
3. 引用图片（车图）+ `@小齐哥 这是什么车`：缩略图点击 → 原图窗口 → 识别出
   车型/相关描述；图片窗口关闭，聊天画面停在原位。
4. 引用不存在/已撤回的消息、或菜单缺失：降级到可见片段，bot 不崩溃、不卡在
   滚动画面。
5. 检查 bot.log 中没有把 `DustinQ：` 等引用块记成新消息，collector 无对应噪声。

## 风险与降级

- 微信主题/字号若变化：`is_muted` 阈值和缩略图颜色检测可能失效；此时引用块会被
  当作普通消息（回到现状），不会导致错误回复，只表现为功能未生效。日志记录
  未识别到引用块的情况便于排查。
- 定位原文菜单/窗口操作失败：始终 `finally` 按 Esc/恢复到底部，返回片段降级；
  `poll()` 捕获全部异常，不阻塞机器人主循环。最好为每个操作设置短等待上限，
  避免卡死。
- 操作期间有新消息到达：恢复后下一轮 poll 会发现；期间不 ingest 跳转画面，
  防止旧 @ 被重复回复。
- 图片捕获/编码/压缩失败：不附图片，`kind="image", image_data_url=None`，提示词
  用 `[引用 xxx 的图片（读取失败）]`，并记录 warning；若 DeepSeek 接口本身报错
  （包括图片过大被拒绝），按现有错误路径返回 `ERROR_NOTICE`，不重试无图请求。
- 长原消息超过一屏：最多补滚动 2 次拼接，仍不全时用已取到的部分（可接受，
  典型引用长度在一屏内）。

## 留给实现

- 具体常量取值（等待时间、像素阈值、最大图片尺寸/质量、长度阈值 30 的最终值）
  可微调，但需在测试中固化并在实机验证。
- 引用文字在提示词里的确切标点和格式可微调（保持清晰标明「引用」即可）。
- 解析器内部辅助函数的拆分与命名。
- 长消息多屏拼接的细节（按规范化文本去重）。
- 是否记录调试截图（失败时保存到现有 capture 目录）可复用现有
  `debug_save_captures` 机制。

## 已做决定（实现方默认采用，评审可指出问题）

- **只有引用 + @ 才触发**；剥离 @ 后没有额外文字（只有引用）也响应。
- **界面解析只对 `is_at_me` 的消息执行**；非 @ 消息里的引用块仍被被动解析并
  挂到消息上（仅用于避免引用块变成独立消息/collector 噪声），不产生任何
  点击、跳转、截图或回复。没有 @ 的引用消息不回复。
- 引用内容无可用文字/图片时的标记：图片引用且拿到图片才写「图片」并附图；
  图片读取失败写「图片（读取失败）」；语音/文件/转发或空引用写「引用 xxx 的
  消息」；`QuotedMessage.kind` 区分 `text/image/unknown`。
- 图片引用判定在「非背景缩略图包围盒」之外，扣除 OCR 文字行 bbox，并校验打开
  的窗口是图片查看器；校验失败按 Esc 关闭并降级为 `unknown`/无图。
- 多模态 DeepSeek 请求失败不自动降级重试，统一返回现有 `ERROR_NOTICE`；
  只有请求前的捕获/编码失败才降级标记。当前配置模型 `deepseek-flash` 已验证
  支持图片输入。
- 引用文字并入 `display_text` 写入 `GroupMemory`；引用图片不写入历史，只在当前
  轮请求中附加，历史记录保留 `[引用 xxx 的图片]` 文本标记。
- collector 只记录提问文字，不记录引用原文；引用块不再成为独立 collector 消息。
- stale 检测引用感知：可见文本加入引用文字；当前帧存在 @ 机器人的消息时不做
  stale baseline 重置，避免丢弃刚到达的 @ 消息。
- 折叠长引用定位失败时退回引用块可见片段，不再查聊天收集器。
- 聊天用 DeepSeekClient 超时提高到 45s，不设置 `max_tokens`。
- 图片发送前按内容裁剪、长边 ≤ 1280、JPEG 0.85 生成 data URL。
- 不新增配置项/环境变量。
