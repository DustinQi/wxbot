# wxbot 协议传输层改造设计（2026-12-15）

## 背景与目标

当前 wxbot 使用 macOS 视觉 RPA（窗口截图 + Vision OCR + CGEvent）监听家庭群并在
被 `@` 时回复。该方案有一个无法在代码内解决的硬限制：macOS 锁屏后，
`loginwindow` 拦截所有合成输入、窗口画面不再可靠刷新，机器人无法工作。
此外 OCR 受窗口尺寸、聊天区刷新、光标位置影响，长期维护成本高。

本次把「微信收发」从视觉 RPA 换成 **WeChatPadPro / GWPad 本地协议服务**，
继续只使用专用小号登录，不把大号暴露在自动化环境中。

### 成功标准

- Mac 锁屏、显示器关闭时，机器人仍能正常收消息、调用 DeepSeek、发送群回复。
- 保留现有核心能力：人设/提示词、画像、名册、聊天采集、学习预热、语言风格、
  每日额度、错误话术、长回复分段、原生引用（不支持时退回 `@昵称` 文本）、
  `web_search` / `get_weather` 工具。
- 只响应白名单群里的 `@` 消息；持续采集白名单群文本消息用于学习。
- 不依赖窗口截图、OCR、辅助功能、屏幕录制、鼠标键盘注入、窗口尺寸校准。

## 范围

### 本次做

- 新增协议传输层（`transport/`），对接 WeChatPadPro/GWPad HTTP API + 实时消息推送。
- 新增协议版运行入口和登录/探针工具，`run.sh` 切换到协议版。
- 把现有 `Monitor` 中与传输无关的逻辑（白名单、`@` 过滤、额度、采集、回复、
  引用降级、分段发送）迁移到协议运行时，并用单元测试覆盖。
- 现有视觉实现保留为 legacy（暂不删除），直到协议版在 `bot-test` 和家庭群
  实机验证通过。

### 本次不做

- 不自动回复私聊/公众号/非白名单群；不做好友、拉群、群管理等写操作。
- 不处理图片/语音/视频/文件消息（先忽略非文本消息，记 debug 日志）。
- 不多账号管理、不做 Web/小程序协议。
- 不迁移到企业微信或个人号官方 ClawBot（后者仅支持私聊，无法用于家庭群）。
- 不改动画像/学习/提示词等核心语义。

## 约束与风险

- **后端可用性**：GWPad 本地版官方要求 Linux x86-64 + Docker；本机是 Apple
  Silicon macOS。计划用本机虚拟化（Colima/Lima x86_64 模拟或等价方案）跑本地
  服务并通过 `127.0.0.1` 端口连接。**本地自托管是本次发布的硬要求**：聊天内容
  不离开本机，Cloud 只能由操作者显式改配置启用，绝不会自动切换；若本地模拟
  环境无法稳定运行，停止并回到方案讨论，不静默把家庭群消息发往第三方。
  服务端点/字段以实机 Swagger 和真实消息样本为准，先用 fixture 固化测试。
- **服务生命周期**：仓库提供 `deploy/gwpad/` 启动/健康检查/说明脚本（本机
  Colima x86_64 + Docker + GWPad 本地版）；wxbot 启动前检查 API 在线并要求
  小号已登录，连接失败时给出明确错误和重试日志。协议服务自身依赖 Docker
  restart policy 与启动脚本恢复；首期不隐式接管虚拟机编排，但提供可重复的
  启动命令与文档。
- **凭证**：需要用户在 gwpad.com 创建客户端密钥与账号 Access Token；密钥只
  写入 `.env`/本地服务配置，不提交、不打印日志。
- **封号风险**：只登录小号；停止当前 Mac 微信登录同一个小号，避免双登。
  沿用低频策略（仅白名单群 `@` 回复、每日额度），新增全局发送最小间隔/随机
  抖动；不做群发、拉人、自动加好友。大号永远不登录协议端。
- **登录态**：同一账号只允许协议端一个活跃实例；登录二维码需用户手机扫码；
  首次登录可能掉线，按后端指引重登；登录态由协议服务持久化。
- **隐私**：必须本地自托管，聊天内容不离开本机；协议服务本身为闭源二进制，
  需接受这一信任边界。Cloud 仅作为操作者显式配置的备选，不做自动降级。
  本地学习数据仍保存在 `runtime/`。

## 方案选择

已比较并放弃：

- **继续视觉 RPA + 防锁屏/VM**：用户明确不接受「永不锁屏」；VM 保留视觉
  OCR 脆弱性且资源开销更大。若未来只需要临时兜底，legacy 仍可手动运行。
- **Windows VM + WeChatFerry**：WeChatFerry 已停更并绑定旧版微信，Apple
  Silicon 上还要模拟 x64 注入，不推荐。
- **Gewechat / PadLocal**：Gewechat 已停维护下线；PadLocal 是付费第三方托管，
  消息经过第三方且不支持引用回复。
- **官方 iLink ClawBot**：仅支持私聊，不能加入个人微信群。

选定 **WeChatPadPro/GWPad 本地协议服务**，传输层通过接口隔离，必要时可换云端
或其它兼容网关。

## 架构

```
protocol_app.py / protocol runtime
 ├─ PadTransport (transport/padpro.py)      HTTP/WS 与协议服务通信
 │   ├─ 登录状态 / 扫码二维码 / 实时消息流 / 发送文本 + 引用
 │   └─ 重连、退避、ticket 刷新、消息 id 去重
 ├─ BotRuntime (core/runtime.py)
 │   ├─ 白名单匹配（群名归一化/别名）
 │   ├─ @ 检测与剥离（结构化 mention + 文本兜底）
 │   ├─ 启动基线（忽略连接前历史消息）
 │   ├─ 额度检查与超额提示
 │   ├─ ChatCollector 采集 + LearningScheduler 分组
 │   └─ ChatService → split_reply → 发送（仅首段引用，失败退回 @昵称）
 └─ 保留核心：ChatService / PromptBuilder / ProfileStore / StyleLearner /
     QuotaStore / GroupMemory / web_tools / config / logging
```

### 传输接口

`transport/` 定义与微信后端无关的数据模型和接口：

- `IncomingMessage`：`message_id`、`group_id`、`group_name`、`sender_id`、
  `sender_name`、`text`、`timestamp`、`mentions`（可选结构化 @ 列表）、
  `quote`（可选被引用消息信息）。
- `PadTransport`：
  - `get_login_qr()` / `get_login_status()`：给登录工具使用。
  - `listen(on_message)`：长连接/轮询接收消息；断线自动重连（1/2/5/10/30s
    退避，每次重连重新获取短期 WebSocket ticket）；收到会话失效/强制下线时
    记录 error 并停止重试等待人工处理。
  - `send_text(group_id, text, quote=None, mention=None) -> bool`：发送文本；
    后端不支持引用或引用失败时由运行时降级为 `@sender 文本`。
- 具体 HTTP 路径、请求/响应 JSON 字段在联调时按真实 Swagger/样本确认，
  适配器内集中封装，不在核心逻辑里散落字段名。消息解析以 fixture 单测覆盖。

### API 契约（已核对 GWPad Cloud Swagger，本地版同路径）

- 认证：请求头 `X-Access-Token`（本地版）或 `X-Cloud-Access-Token`（Cloud）；
  本地 API Base `http://127.0.0.1:18062/api`，Cloud Base
  `https://api.wechatpadpro.com/v1`。本地版与 Cloud 只是 base/header/WS URL 不同。
- 登录：
  - `POST /Login/GetQR`，body `{"DeviceName": "...", "oversea": false}` →
    `Data.Uuid`、`Data.QrBase64`（Data URL）、`Data.ExpiredTime`。
  - `GET /Login/CheckQR?uuid=<Uuid>` 查询扫码状态。
  - `GET /Login/GetLoginStatus?autoLogin=false` → `Data.online`、`Data.wxid` 等。
- 实时消息：
  - `POST /Runtime/WebSocketTicket`（body `{}`）→ `Data.ticket`（一次性、约 5 分钟）。
  - 连接 `${PAD_WS_BASE}/ws/sync?ticket=<ticket>`；消息事件按
    `wechatpad.message.v2` 推送，聊天消息含 `reply_context`。
  - 首次连接/同步前可调用 `POST /Msg/StartAutoSync`；启动后用真实消息样本
    固化 v2 解析 fixture。
- 发送：
  - `POST /Msg/SendTxt`，body `{"ToWxid": group_id, "Content": text, "Type": 1,
    "At": member_wxid?}`（`At` 可选，群聊 @ 成员用）。
  - `POST /Msg/Quote`，body `{"content": text, "reply_context": 原消息.reply_context}`
    （服务端缓存原文 24h；失败/缺失时降级为 `SendTxt` 文本或 `@昵称`）。
  - 登录工具的二维码可用 `tools/pad_login.py` 保存 `QrBase64` 为 PNG 或打印
    `QrUrl` 供手机扫码。
- 群信息/成员名：消息事件内应带群显示名与发送者昵称；若只有 wxid，适配器
  按需调用 `POST /Group/GetChatRoomInfo`、`/Group/GetChatRoomMemberDetail`
  并缓存映射，避免每个事件都查接口。

### 核心运行时

- **白名单**：复用 `normalize_group_name` 与 `ALLOWED_GROUPS`/`ALLOWED_GROUP_ALIASES`；
  群名来自事件中的群显示名，缺失时按群 id 查询/缓存。未命中直接忽略。
  **群身份沿用归一化显示名**（保持现有画像/学习/名册/聊天日志路径兼容）；
  群 id 仅用于发送和缓存映射。已知限制：同名群会共享白名单与学习数据，属于
  个人家庭群可接受的取舍；未来可加可选的 `ALLOWED_GROUP_IDS` 绑定。
- **多群同时监听**：协议层天然可同时收到所有白名单群消息；不再需要「当前窗口」。
  采集按群名落盘（保持现有 `runtime/chat_log/<group_key>/` 结构）。
- **启动基线（进程级）**：进程启动时记录启动时间（留 5 秒时钟偏差容差）；
  早于进程启动时间的消息全部忽略（不回复、不采集），避免重启后回复或学习历史。
  进程存活期间断线/重连/重新登录后补齐的消息仍按正常消息处理，并用
  `message_id` 去重。这样短暂掉线期间的 `@` 不会被丢弃，重启前的历史不会触发回复。
- **@ 规则**：若后端提供结构化 mention/at 列表，优先按机器人 wxid/昵称判断；
  否则沿用 `mentions_bot`/`strip_bot_mentions`（含别名、全角 @、空 @ 过滤）。
- **去重**：按协议 `message_id` 维护 LRU 已处理集合（覆盖重连重放）；无 id 时
  退回（规范化文本 + 发送者 + 方向）短期去重。机器人自己发出的消息忽略。
- **额度**：沿用 `QuotaStore.check_and_consume`；超额时同一人每天一次固定话术，
  可通过引用或 `@sender` 发送。
- **采集/学习**：非 `@` 文本消息也写入 `ChatCollector`；采集异常不阻断回复。
  学习调度器按白名单群逐群遍历（把现有 `group_provider` 扩展为可返回单个群或
  群列表，保持现有单群调用兼容），保持现有按群隔离的 `LearningState`/画像/
  风格路径和 `warmup_started_at` 语义。
- **发送**：`split_reply(max_reply_chars)`；第一段在 `QUOTE_MODE=native` 时带
  引用（`/Msg/Quote` + 原消息 `reply_context`），否则按 `text`/`off`/fallback
  配置加 `@sender`；每段发送之间加入 `SEND_MIN_INTERVAL_SECONDS`（默认 1s）
  与随机抖动；发送失败记录日志并继续后续段/下条消息，不崩溃。
- **发送结果三分**：传输层返回 `sent` / `failed` / `unknown`。只有确定未被
  服务端接受的 `failed`（如明确 HTTP 4xx、业务 Code 拒绝、连接建立前失败）
  才允许从原生引用降级到文本；请求已发出后超时/断线等 `unknown` 情况记录
  warning 并**不重试、不降级**，优先保证群里不重复回复。不引入持久重试队列。
- **防风控**：只回复白名单群中真正 @ 机器人的文本；不主动发送、不私聊、
  不调用任何群管理/好友接口；每日额度沿用并建议初期调低。
- **错误处理**：所有 Gateway 响应统一检查 HTTP 状态与 `Success`/`Code`
  信封；失败时记录 `Code`/`CodeValue`/`Message`（绝不记录 token），发送失败
  不崩溃；带 `retry_after_seconds`/429 时退避；登录失效（logout/长期
  `online=false`）停止自动发送并记录 error，等待重新扫码。

### 运行与配置

- 新增 `protocol_app.py`（或等价入口）和 `tools/pad_login.py`、`tools/pad_probe.py`；
  `run.sh` 改为 `caffeinate -i ./venv/bin/python protocol_app.py`（锁屏/灭屏可用，
  仅防系统休眠；不依赖 `-d`）。
- `.env` 新增（示例放 `.env.example`，真实值不入库）：
  - `PAD_API_BASE=http://127.0.0.1:18062/api`
  - `PAD_WS_BASE=ws://127.0.0.1:18089`
  - `PAD_ACCESS_TOKEN=`（小号对应的本地 Access Token）
  - `PAD_HTTP_TIMEOUT_SECONDS=10`
  - `SEND_MIN_INTERVAL_SECONDS=1.0`、`SEND_JITTER_SECONDS=0.5`
- 消息文本、token 不写日志；`LOG_MESSAGE_TEXT` 控制是否打印消息内容。
- 运行期状态：最近处理的消息 id、群 id→群名缓存等放内存即可；长期数据仍由
  现有 collector/profiles/quota/learning_state 管理。

## 测试与验收

- 单元测试（`pytest -q` 全绿）：
  - 消息解析 fixture：群/发送者/@ mention/引用/非文本/自身消息。
  - 运行时行为：白名单过滤、空 @、别名、多群采集、启动基线不回复历史、
    message_id 去重、额度超额与提示、引用成功/降级、分段只引用首段、
    采集失败不阻断、重连退避与收到会话失效。
  - 传输层 HTTP 请求/响应与 WebSocket 重连逻辑用本地 fake server 或注入
    fake client 测试；凭证不泄露到日志。
- 实机验收（先 `bot-test` 再家庭群）：
  1. 协议服务本地启动，小号扫码登录在线（Mac 微信退出同账号）。
  2. 解锁状态下 `@小齐哥 测试` 得到回复，原生引用成功（或降级文本记录 warning）。
  3. **锁屏状态下**发 `@小齐哥 上海明天天气怎么样`，1–2 分钟内收到正确回复。
  4. 多群：家庭群和 bot-test 都能采集/回复；非白名单群与私聊不响应。
  5. 连续运行观察无崩溃、无重复回复；日志无 token/敏感信息。
- 回滚：协议版验证前保留 legacy 视觉版代码和启动方式；协议版出问题时停止协议
  进程，不删除现有 `runtime/` 数据。
