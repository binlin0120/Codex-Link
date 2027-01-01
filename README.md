# Codex Link

用 Android 手机接着处理 Windows 电脑上的 Codex 对话。电脑运行原版 Codex，手机可以看进度、追加指令、回答问题、处理审批和查看文件修改。

**1.0.0-beta.4 公开测试** · [下载 Windows 伴侣](https://github.com/binlin0120/Codex-Link/releases/download/v1.0.0-beta.4/CodexLink-Setup.exe) · [下载 Android APK](https://github.com/binlin0120/Codex-Link/releases/download/v1.0.0-beta.4/CodexLink.apk) · [版本与校验文件](https://github.com/binlin0120/Codex-Link/releases)

<p align="center">
  <img width="30%" src="docs/home.png" alt="滑动选择最近的对话">
  <img width="30%" src="docs/beta-files.png" alt="浏览项目文件">
  <img width="30%" src="docs/beta-diff.png" alt="分段查看文件差异">
</p>

[查看手机操作演示（约 19 秒）](docs/CodexLink-demo.mp4) · [配对、通知和文件常见问题](docs/FAQ.md)

图片和视频来自使用示例数据的界面测试。项目独立维护，与 OpenAI、Tailscale 无隶属关系。使用 Codex 所需的账号、服务和费用由使用者自行安排。

## 第一次连接

1. 在 Windows x64 上安装并运行一次微软商店版 Codex，完成登录。电脑需要 Edge WebView2。先保存任务并从托盘退出原版 Codex，再安装并打开 Codex Link 伴侣。
2. 通过伴侣启动共享 Codex，按提示登录 Tailscale。在 Android 9 及以上的 ARM64 手机上安装 APK，登录同一网络。两端内置网络组件。
3. 在手机上选中自己的电脑，在电脑端核对手机编号后确认配对。先打开一条已有对话，确认两边显示一致。
4. 需要后台提醒时，在手机系统中允许通知，并在应用中打开审批提醒和后台连接。部分手机需要单独允许后台耗电。连接常驻通知和审批提醒分开控制。

## 使用要点

- 首页滑动查看最近对话。按项目查找会话，查看任务状态，输入草稿按电脑区分。
- 当前对话收到问题或审批会自动弹卡。多个请求依次显示。手动收起后，可从聊天右上角菜单重新打开。应用在后台且连接正常时，可通过通知回到相关对话。静音时间、系统限制和断网会影响送达。
- 可上传附件、预览项目文件和分段读取差异。恢复中断的传输时会校验已有内容。
- 配对后手机能读取对话并发起操作。长期授权会扩大手机权限。仅对自己控制的设备开启，丢失设备时立即在电脑上撤销授权、取消配对，并在 Tailscale 管理设备。
- 手机连接依赖电脑在线及共享会话运行。手机离线时请先检查伴侣状态、网络账号与后台限制。原版 Codex 更新可能影响兼容性。

## 更新与隐私

两端在「版本更新」中可手动检查更新。要接收预发布版，请打开「包含测试版」。安装前会核对仓库、版本、更新清单签名、包大小与 SHA-256。手机还会核对包名、签名和版本号。结束共享后再更新电脑端。Android 安装需系统确认。

首次下载请核对发布页的 `SHA256SUMS.txt`。Windows 伴侣和安装器使用「林琛」自签名 Authenticode 证书，Windows 可能显示未知发布者。证书 SHA-256 为 `5832baf4a4f3033915a4b1c134fda6bfdd4c0e5be1beffeaa39b9e2b452bb81f`。请勿自行导入系统根信任库。Android 包名为 `dev.codex.linkprobe`，Android 发布证书 SHA-256 为 `a8dae0b3bb41d165b0dd6ede3649e5f32c11ab8f416b96db20e863f0a3ad3b01`。

共享流量通过 Tailscale 网络连接两端。更新检查会访问 GitHub。发布接口暂不可用时，应用会读取同仓库的备用版本列表。两条路径使用相同的更新签名和安装包校验。电脑状态和日志保存在 `%LOCALAPPDATA%\CodexLink`，旧安装可能沿用 `CodexLinkTest`。卸载电脑伴侣保留配对和偏好。提交问题前请移除个人路径、对话内容、设备编号、登录链接与密钥。不要公开上传完整数据目录。

## 开发

见 [构建和验证](docs/BUILD.md)。项目自有代码采用 [MIT](LICENSE) 许可。第三方组件沿用各自许可，详见 [第三方声明](THIRD-PARTY-NOTICES.txt)。
