<img align="right" src="docs/codex-link.png" width="88" alt="眨眼的 Codex Link">

# Codex Link

**出门前给 Codex 安排了半小时的活，回家才发现，它第一分钟就有个问题。**

> 要保留旧版登录页吗？

要。

就这一个字，我在楼下等电梯的时候就能回。

所以有了 **Codex Link**。你在 Windows 电脑上跟 Codex 聊到哪儿，掏出 Android 手机就能接着聊。它有问题，你随手就能回。它想跑条命令，你看完再决定。任务还在跑，也能补一句「哦对了，刚才忘了说……」

[下载安装包](https://github.com/binlin0120/Codex-Link/releases) · [看 19 秒演示](docs/CodexLink-demo.mp4) · [首次连接](docs/START.md) · [常见问题](docs/FAQ.md)

<p align="center">
  <img width="30%" src="docs/home.png" alt="滑动选择最近的对话">
  <img width="30%" src="docs/beta-files.png" alt="浏览项目文件">
  <img width="30%" src="docs/beta-diff.png" alt="分段查看文件差异">
</p>

<sub>手机界面使用示例数据，依次为最近对话、项目文件和代码差异。</sub>

## 拿快递这一路

- **等电梯**　在手机首页翻到刚才的对话，看看 Codex 忙到哪儿了。
- **刚出楼门**　手机响了。点开通知，回它一个「要」。
- **排队取件**　从相册发张圈好的截图，比来回解释「左边那个，再往右一点」省事多了。
- **往回走**　它想跑测试。看一眼命令，点「允许」。
- **回到家**　在电脑上打开同一条对话，翻了翻这一路追加的需求。好像只有快递是按原计划来的。

## 怎么连上

1. **电脑**　用 Windows x64，装好 WebView2 和微软商店版 Codex。登录成功后，保存工作，从托盘退出 Codex。打开 Windows 伴侣，点「共享启动 Codex」。
2. **手机**　用 Android 9 或以上的 ARM64 手机，装好 APK。两端都内置了 Tailscale，登录同一个 Tailscale 网络即可。
3. **配对**　手机选电脑，电脑核对手机编号并确认。在手机打开最近的对话，对一下两边最后一条消息。

输入框旁的「＋」可以发图片、视频和文件。查找消息、编辑长文或重新同步，点对话右上角的「⋯」。想置顶、改名、归档或删除，进「管理对话」。

想在锁屏时收到提醒，记得允许系统通知，在应用里打开后台连接和提问、审批提醒。让电脑保持联网、共享运行。你可以下楼，电脑先别睡。

<details>
<summary>还有几个顺手的功能</summary>

- 长按对话可以置顶，也能按正文搜索。想在没信号时翻翻最近的文字，可以在设置里开启离线阅读。
- 「设备」页第二张卡显示当前账号可查的 Codex 额度和重置时间。用中转站的话，在电脑伴侣的「设备与连接 → 中转站余额」里，可以手动记余额，也可以填自己的只读查询接口。
- 手机能预览图片、PDF、音视频和部分 Office 内容。传文件中途断线，重新连接后可以按[续传说明](docs/FAQ.md)接着传。

</details>

<details>
<summary>版本、升级与配对权限</summary>

正式版 **1.0.0**，安装包和 `SHA256SUMS.txt` 见[发布页](https://github.com/binlin0120/Codex-Link/releases)。手机点「设置 → 关于与更新」，电脑展开「版本更新」即可检查更新，想尝鲜就勾选「包含测试版」。旧测试包迁移请看[升级指南](docs/START.md)。

配对后，手机可以查看这台电脑上各账号的本地 Codex 对话并发起操作。对话里的附件、生成图和本地文件链接可以直接打开，包括项目外文件。共用电脑时请留意可见范围。换手机时，记得在伴侣里撤销旧设备的长期授权并取消配对。

Windows 伴侣和安装器使用「林琛」自签名 Authenticode 证书，Windows 可能显示未知发布者。证书 SHA-256 为 `5832baf4a4f3033915a4b1c134fda6bfdd4c0e5be1beffeaa39b9e2b452bb81f`。Android 包名为 `io.github.binlin0120.codexlink`，Android 发布证书 SHA-256 为 `a8dae0b3bb41d165b0dd6ede3649e5f32c11ab8f416b96db20e863f0a3ad3b01`。

两端通过 Tailscale 连接，更新从 GitHub 获取。电脑端日志在 `%LOCALAPPDATA%\CodexLink`。提交问题时记得遮住对话内容、个人路径、设备编号和密钥。

</details>

---

社区独立开发 · [构建与验证](docs/BUILD.md) · [反馈问题](https://github.com/binlin0120/Codex-Link/issues) · [MIT](LICENSE) · [第三方声明](THIRD-PARTY-NOTICES.txt)
