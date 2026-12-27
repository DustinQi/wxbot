# wxbot 微信语音消息：可行性与方案（评估稿）

状态：**已实现并在测试群做过端到端验证；未向正式群发语音**。日期：2026-12-26。

> 实施注：最终没有新增 `send_voice` function tool，而是用确定性的
> `wants_voice_reply()` gate（明确请求词 + 否定句排除）进入语音模式；`ChatResult.voice_text`
> 交给 `BotRuntime._try_send_voice` 调 DeepSeek TTS，再交给 `VoiceMessageSender`。超长不拆
> 多条、直接回退文字；“语音已发送”由返回值和测试群截图验证，尚无自动气泡识别。

## 1. 目标与边界

用户明确要求机器人发语音时，把一段文字经 DeepSeek 语音合成转成音频，再用微信原生语音消息发出；其他场景默认仍发文字。先做到单条语音，最多 60 秒的微信限制内；失败回退文字，不制造假语音文件。

## 2. DSH「语音朗读」插件检查结果

- profile 中 `@deepseek-ai/dsh-read-aloud-bundle` 已启用（16:07 左右启用并 applied）。
- 它组合四条：`text-to-speech`、`text-to-speech-deepseek`、`read-aloud`、`ui-read-aloud`。
- 当前 profile 的 `cordis.patch.yml` 指定 `defaultProvider: deepseek-tts`、`voice: tide`（男声）。
- **它不是模型工具**：本会话 `cordis_inspect Tool.listTools` 没有 `text_to_speech`。插件 README 的「模型体验」明确写无工具、无 Session 事件。
- 它只支持界面上的朗读按钮：对**已完成并存储在 Session 里的 assistant 消息**做 `plan`/`synthesize`，按段合成并播放；`synthesize` 不接受任意文本，只接受已存消息的 `sessionId/messageId/seq/start/end`。因此不能直接给 wxbot 的任意文案合成，也不能由 guest 的 wxbot 进程调用。
- 目前没有从模型侧实际听到 DSH 朗读按钮（本会话 CUA 的辅助功能/屏幕录制权限未授予）。能确认的是插件注册、配置和文档；不能确认 UI 上当前是否显示可点朗读。

### 底层 TTS 接口实测

插件使用的 DeepSeek 后端可直接从 wxbot 所在环境用现有 `.env` 的 `DEEPSEEK_API_KEY` 调：

```
POST {DEEPSEEK_BASE_URL}/v1/tools/tts
Authorization: Bearer ...
Content-Type: application/json

{"text":"你好，我是小齐哥。","voice_id":"tide","format":"pcm","filter_markdown":false}
```

- 结果：HTTP 200，`content-type: audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1`。
- 返回 PCM 107520 字节 = 24 kHz × 16 bit × 单声道 × 2.24 秒；RMS 非零、peak=17689，确认不是空音频。
- 即：**TTS 本身可用，且不依赖 DSH 进程或 DSH 账号**。DSH 的朗读插件没有给 wxbot 提供 `text_to_speech` 工具，不建议为了这个功能给 DSH 写额外 HTTP 桥接；wxbot 直接调同一 API 更独立。
- API 文档/插件说明：按提交字符数计费，一个汉字计 2，每次请求最多 10000 单位（Provider 用 5000 code units 保守上限）；`voice_id` 可选 `stella`/`tide`；接口不支持语速调节。

## 3. wxbot 发送微信语音的可行性

已确认：

- guest 的微信版本是 **4.2.1**；Mac 端从 4.1.9 起支持发语音消息。截图确认输入框工具栏右下方有麦克风图标。
- guest 音频设备：`Apple Virtual Sound Device`，有 2 路输入/输出（48 kHz），是 Tart 虚拟声卡/主机麦克风通路，不是已确认的 loopback 录音设备。
- 当前没有安装 BlackHole/Soundflower/Loopback 等 loopback 驱动；`/Library/Audio/Plug-Ins/HAL` 为空。
- TCC 的 Microphone 授权目前只有 `org.python.python` 和 `tart-guest-agent`；**WeChat 没有麦克风授权记录**，首次用语音会弹权限请求。
- guest 可无密码 sudo，系统有 Swift/clang/afplay/afconvert，没有 ffmpeg/sox/brew。
- 当前 `Transport` 只有 `send_text` 和 `send_quote`；`ChatResult` 只有 `reply/error`，没有语音结果类型。这是新增集成点。

结论：**TTS 高可行；发语音是中等可行，主要工作量在系统音频路由和 UI 自动化，不在 DeepSeek。**

微信没有公开的桌面发语音 API。社区方案都是：TTS 音频 → 虚拟声卡（BlackHole 等）→ 微信从虚拟麦克风录音 → 微信原生发出语音气泡。参考 haoyeshen/WecVoice-auto（Windows）、GHSaiMo/WeChatBridge-public（macOS，说明可用 BlackHole+SwitchAudioSource+ffmpeg 发 voice）。

## 4. 推荐方案（待批后实施）

### 4.1 生成侧

- 新增 `core/voice.py`：TTS API 客户端、纯文本清理、WAV 封装/时长计算、显式语音意图 gate。
- 调用现有 `DEEPSEEK_API_KEY`/`DEEPSEEK_BASE_URL`，默认 `voice_id=tide`；把返回 PCM(24k/16bit/单声道) 用 Python 标准库 `wave` 包装为临时 WAV，并计算 `字节数 / 48000` 秒。
- 文本清理去掉 emoji、微信黄脸码、Markdown、括注动作和链接；语音不朗读“哈哈”“[捂脸]”等。
- 单条硬上限以**合成后时长**为准，建议 55 秒（留微信录制/编码余量）；超过时按句子拆成多条或回退文字。不要只按字数估算。
- 合成/下载失败：不发送，回退文字；临时文件用 `try/finally` 删除。

### 4.2 触发与模型接口

建议给模型新增一个 `send_voice` function tool（只在 `VOICE_ENABLED=true` 时注册）。工具参数 `text`，由模型在用户**明确要求**“发语音/用语音说/发条语音”时调用；一轮最多接受 1 条。文本不要直接把工具执行当发送：`VoiceToolbox` 只在 tool context 中挂起一个 `VoiceRequest`，由 `ChatService` 返回新的可选 `voice` 结果，交给 `BotRuntime` 在生成结束后发送。这样：
- 正常聊天不会调用；
- 一轮最多一条；
- 异步工具循环中不会在聊天窗做 UI 操作；
- 失败可由 runtime 统一回退文字；
- 发送成功后把语音稿作为 assistant 消息写入 `GroupMemory`，下一轮可继续聊。
- 需要扩展 `ChatResult`（例如 `voice: VoiceRequest | None`）和 `Transport` 协议；新路径 `send_voice(group, audio_path)`。
- 备选：做特殊指令前缀（如 `/voice`）更好测，但自然度差；不建议。

### 4.3 微信发送侧（主要风险）

在 guest 安装 BlackHole 2ch（或等价 loopback，需系统音频 HAL 驱动；要用户同意）并配置默认输入/输出：

1. 确认当前群是白名单群且窗口在前台（沿用现有检查）。
2. 将系统默认输入切到 BlackHole 2ch；必要时也把默认输出切到 BlackHole 并用 `afplay`/AVFoundation 播放临时 WAV（不走扬声器）。
3. 用**实测稳定的方式**触发微信录音：4.2.1 输入栏的麦克风按钮，或按住的 Option/Alt（具体左/右、按钮的精确位置需要一次测试群试验验证）。保持按住 → 播放全部音频 → 释放，触发微信原生发送。
4. 轮询检测新出的右对齐语音气泡（这张截图和现有消息解析器只认文字，语音条要新增检测）。发送确认不能只看输入框清空。
5. `finally` 一定恢复原输入/输出设备；失败或设备不可用必须在触发录音前中止（否则可能录进主机环境音）。禁止回退到扬声器外放。
6. 首次会触发 macOS 麦克风授权：用户要在 guest 图上点允许；或由用户先在系统设置里给 WeChat 授权。授权前不进入自动发送流程。

### 4.4 配置与开关

建议新增（默认关闭/保守）：

```
VOICE_ENABLED=false               # 设置/测试群验证后再逐群启用
VOICE_TTS_VOICE=tide
VOICE_MAX_SECONDS=55
VOICE_TTS_TIMEOUT_SECONDS=30
VOICE_INPUT_DEVICE=BlackHole 2ch
```

不把 DSH 插件依赖写进 wxbot。`voice_id` 用配置，不把 API key 写入文档或日志。

## 5. 验证顺序

1. 用单元测试覆盖 TTS 请求构造、PCM 时长、文本清理、意图 gate、55 秒拆句、失败回退、Transport 接口。
2. 离线 TTS 冒烟：只调 API 保存 WAV，`afinfo` 验证格式/时长（已完成一个小样：2.24 秒）。
3. 在**测试群**（不用正式群）安装 BlackHole 并做一次 2 秒语音；先观察是否弹出 WeChat 麦克风授权，确认语音气泡、时长、内容正确。
4. 再验证第二组：长文本拆句、引用/并发输入不打断、失败回退、默认输入设备能恢复。
5. 人工听过后才把 `VOICE_ENABLED=true` 放正式群；任何失败都应退回现有文字链路，不改变其他发送/学习/额度逻辑。

## 6. 实施结果

TTS 生成、BlackHole 回环、微信 4.2.1 语音消息发送均已在测试群验证；`VOICE_ENABLED=true`
已写入 guest `.env`，`VOICE_ENABLED` 代码默认仍为 false。测试群发过 4"/8"/9" 语音气泡，
随后文字消息发送和音频设备恢复均成功。当前只发单条语音；超过 55 秒或链路失败回退文字。
未向正式群发送测试语音。详细实现与部署状态见 `docs/wxbot-progress.md` 的 16:35 条目。

## 7. 实测补充：微信缓存启动时的麦克风

微信 4.2.1 即使在录音前临时切默认输入为 BlackHole，仍可能沿用启动时缓存的输入设备，
表现为语音气泡正常、但录进静音。修复环境：在系统默认输入为 BlackHole 2ch 时退出并重开
微信（需要手机确认登录），之后用微信「语音转文字」验证 4" 测试语音得到「你好，我是小齐哥。」。
此后默认输入保持 BlackHole、默认输出恢复 Apple Virtual；`VoiceMessageSender` 会在发送时
临时切输入/输出到 BlackHole 再恢复。**重启微信前必须先确保默认输入是 BlackHole**。

试听后发现声音存在但很小：CoreAudio VolumeScalar=1.0、系统音量 100、非 mute，源 TTS PCM
平均约 -22 dBFS。为匹配微信语音的常见响度，`VOICE_GAIN_DB` 默认 9（0–24），写入 WAV 前
做 tanh 软限幅放大（2.24s 样本 RMS 2580→6442）。该值可在 `.env` 调；若仍偏小先升到
12–15 再试听。2026-12-26 17:14 用户听过 9 dB 的 bot-test 语音后仍偏小，guest 已设
`VOICE_GAIN_DB=15.0`；按同样限幅估算 2.24s 样本 RMS≈11902。

17:17 用户反馈 15 dB 有噪声，恢复 9 dB。17:25 新增 lookahead limiter 候选：
`apply_voice_limiter(pcm, drive_db=30, ceiling=0.88)`（4ms lookahead/0.5ms attack/2ms
release）对同一 TTS 得到 RMS≈-9.7dBFS、peak −1.1dBFS，接近 15dB tanh 的响度；只发
bot-test 验证，尚未切到生产调用链。

## 8. 最终落地（2026-12-26 17:40 后）

用户确认本地播放 60dB limiter WAV 很响，而微信里仍小 → 瓶颈在微信录制/回放；实测把
默认输出保持 Apple Virtual、只把输入设 BlackHole，并用 sounddevice 直接指定 BlackHole
输出 48 kHz 双声道 WAV 后，**30 dB limiter 版本音量足够且明显更干净**。据此生产切换：

- `synthesize_voice` 改用 `apply_voice_limiter(pcm, gain_db)`（默认 drive 30），并转
  48 kHz 双声道 WAV。
- `VoiceMessageSender` 不再把默认输出切成 BlackHole：它只切输入；用
  `play_wav_direct(path, "BlackHole 2ch")`（sounddevice RawOutputStream）直达播放。
  如果发现当前默认输出仍是 BlackHole，则切到 `VOICE_OUTPUT_DEVICE`（默认 Apple
  Virtual Sound Device）且不再切回。
- `VOICE_OUTPUT_DEVICE` 含义改为非回声输出；`VOICE_GAIN_DB` 的上限 60、默认 30。
- `requirements.txt` 增 `sounddevice`。`VOICE_ENABLED=true`、`VOICE_GAIN_DB=30` 在 guest。
