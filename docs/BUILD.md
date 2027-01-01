# 构建和验证

使用 Windows x64、PowerShell 7、Python 3.13、Go 1.27.4、JDK 17、Edge 和 WebView2。安装 Android SDK 36、Build Tools 36.0.0 和 NDK 27.1.12297006。将 ANDROID_HOME 指向无空格的 SDK 路径。建议使用全新的源码目录。

```pwsh
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -r requirements.txt
Push-Location mobile/net
go build -trimpath -ldflags="-s -w" -o ../linknet.exe .
Pop-Location
python -m PyInstaller --clean --noconfirm CodexLink.spec
python installer/build.py
```

在 dist 下生成伴侣程序和当前用户安装器。安装器构建脚本在临时目录测试解包、校验与覆盖。可运行 `dist/CodexLink.exe --check-build` 自检 WebView2。

## Android

默认使用本机的 Android 调试证书。以下命令只在证书缺失时创建测试证书。使用独立测试设备，调试证书无法覆盖发布版。

```pwsh
$ks = Join-Path $HOME '.android/debug.keystore'
if (!(Test-Path -LiteralPath $ks)) {
  New-Item -ItemType Directory -Force -Path (Split-Path $ks)
  keytool -genkeypair -keystore $ks -storepass android -keypass android -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=Android Debug'
}
python mobile/build_android.py
python -X utf8 -B acceptance/run.py prompts rc beta wheel reading 099 098 mobile 096 097 history 095 094 controls
```

测试从 mobile/CodexLink.apk 读取实际页面。另有 `python -X utf8 -B acceptance/run.py server integrated`，依赖安装在本机的商店版 Codex，测试使用临时数据和模拟服务。请单独测试真机锁屏、切网、权限撤销、设备重启和真实升级。

## 独立发行

维护分支时请将 release-config.json 中的仓库、版本及公钥更换为自己的配置，保持 AndroidManifest.xml、安装器和双端版本一致，递增 Android versionCode。Android 使用 LINK_KEYSTORE、LINK_KEY_PASS 和可选的 LINK_LINEAGE。签名文件、密码、旧证书轮换材料和更新私钥均不得提交。

在独立发布目录放入 CodexLink.apk 和 CodexLink-Setup.exe。运行 `python release_manifest.py <目录> --key <外部私钥文件> --notes <说明>` 生成 release.json。更新清单使用 RSA SHA-256 签名，公钥是 Base64 编码的 DER SubjectPublicKeyInfo。发布时保留文件名，附带许可、第三方声明和校验文件，标签为 v 加版本号，测试版设置为预发布。流水线只验证构建，不持有发布密钥。

发布后同步维护 main 分支下的 `updates/channels.json`。列表使用 GitHub Releases 的 tag_name、draft、prerelease 字段。只列已发布的版本，保留最新正式版和最新测试版。列表仅用于发现版本，客户端仍会从相应发布页下载并校验签名清单。

Windows 正式打包顺序为先构建伴侣，再使用自己的证书签署 CodexLink.exe，运行 installer/build.py 嵌入已签名的伴侣，最后签署安装器并重新生成 release.json 和 SHA256SUMS.txt。自建发行版请同步更改 CodexLink.spec 和 installer/Setup.cs 中的发布者信息。普通构建和自动化测试无需发布者证书。
