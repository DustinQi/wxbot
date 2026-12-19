# wxbot 无头 macOS VM 运行方案（2026-12-17）

## 结论

放弃 Pad 协议主线（见 `2026-12-15-wxbot-pad-protocol-design.md`，已被本方案取代），
改用 **Apple Virtualization.framework 的无头 macOS guest + 现有视觉 RPA**。
guest 有独立的 WindowServer、登录会话和 TCC 权限，宿主锁屏/显示器关闭不影响
guest 内截图、OCR、CGEvent、剪贴板；现有业务核心（DeepSeek、画像、学习、额度、
工具调用、原生引用）基本原样运行。

## 选型

- **Tart 2.43.0**（openai/tart，FSL-1.1-ALv2）：CLI 友好，支持 `--no-graphics`、
  clone 快照；宿主 macOS 14.8.9 可用（Lume 的 Homebrew 公式要求 macOS ≥ 15，
  暂不作为首选）。UTM 作为备用。实际部署为带窗口 `tart run wxbot-sonoma`
  （2026-12-19 按要求改为主机前台实时查看）；需要纯无头时改回 `--no-graphics` 即可。
- guest：`ghcr.io/cirruslabs/macos-sonoma-base:latest`（macOS 14，与宿主同代；
  默认凭证 admin/admin，自带 guest agent）。
- 资源：给 guest 4–6GB 内存、4 CPU；宿主 16GB 偏紧但可用；磁盘剩余充足。

## guest 配置要点

- 关闭 FileVault、开启自动登录；关闭屏保和锁屏密码。
- `sudo pmset -a sleep 0 displaysleep 0 disksleep 0`。
- 给机器人进程授予辅助功能 + 屏幕录制权限（需在 guest GUI 手动授权一次）。
- 机器人用用户级 LaunchAgent 启动（不能用 LaunchDaemon，拿不到 GUI 会话），
  KeepAlive 自动拉起；固定 guest 分辨率后重新校准 OCR 参数。
- 宿主机用 LaunchAgent 启动 VM，并配合 `caffeinate -s` 防止系统睡眠；宿主不能
  注销（注销会结束 VM），锁屏无妨。

## 运维

- 心跳：定期检查 guest 内微信窗口存在、OCR 能读到会话列表；失败通过大号私聊
  或 Bark 通知。
- 小号手机保持可扫码；Mac 微信偶尔要求手机确认登录。
- 配置稳定后 `tart clone` 保存基线快照。

## 迁移顺序

1. 建 guest，手动登录小号（手机扫码/确认）。
2. 宿主锁屏，在 guest 里跑一轮 `bot-test` 收发、引用回复用例，确认截图持续刷新。
3. 通过后配置自动登录、LaunchAgent、心跳和快照。
4. 稳定运行一周后再切换家庭群。

## 代码抽象（已完成第一版）

`transport/base.py` 定义 `Message` / `Transport` 接口：

```
Message(group, sender, text, is_at_me=False, msg_ref=None)
Transport: active_group / poll() -> list[Message] | None /
           send_text(group, text) / send_quote(group, msg_ref, text)
```

- `transport/visual.py`：现有视觉 RPA 的第一个 Transport 实现（窗口截图、OCR、
  去重、聊天区刷新兜底、QuoteTarget）。
- `core/runtime.py`：`BotRuntime` 只依赖 Transport 接口，负责白名单外逻辑、
  @ 过滤、空 @、额度、采集、回复分段、首段引用和发送时序。
- `bridge/monitor.py` 保留为兼容 facade，把旧 `MonitorDeps` 接到
  `VisualTransport + BotRuntime`；现有 205 个测试继续通过。
- 待办：guest 验证通过后，补充 VM 启动/心跳脚本和 LaunchAgent 配置。

## 验证记录（待填）

- [ ] guest 内微信登录是否触发额外风控
- [ ] 宿主锁屏后 guest 内截图/回复持续正常
- [ ] bot-test 完整收发 + 原生引用
- [ ] 一周稳定后切家庭群
