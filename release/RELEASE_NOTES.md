# v1.7.3-offline (174)

LanZoom3 离线修改版（个人归档，非官方）的正式归档版本。它不是 LanZoom 官方发行物，也不代表原厂商对修改版的认可或支持。

## 发布附件

- **APK**：`patched_signed.apk`，仅作为本项目 GitHub Releases 的附件发布，不放入 Git 仓库。
- **版本**：`1.7.3-offline`，versionCode `174`。
- **大小**：23,751,433 字节。
- **SHA-256**：`ec9134eea36d8b847ac80175e1b80446d9c6484b58367db43b0798b029079c8f`。
- **签名**：v1/v2/v3，release 证书 SHA-256 `d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6`，alias `lanzoom_release`。证书指纹用于识别这个归档包；keystore 与私钥不公开，维护者应本地离线备份。重新编译、重签或使用其他密钥的包不会与上述附件相同。

校验文件见 [SHA256SUMS.txt](SHA256SUMS.txt)。在包含 APK 的目录中核对：

```powershell
Get-FileHash -Algorithm SHA256 .\patched_signed.apk
```

摘要应为上面的 64 位十六进制值（不区分大小写）。

## 变更摘要

- **去除加固壳依赖并整理多 DEX**：对个人样本的 `libjiagu` 2020 壳做离线逆向与 DEX 整理；从有效 DEX 去重，保留两套承载业务代码的 DEX，移除壳工具类，恢复真实 Application 初始化。
- **真实 Application 与最小兼容桩**：Manifest 的 `android:name` 使用 `com.zstime.lanzoom3.base.App`；极简 `StubApp` 提供旧接口兼容桩，不参与登录绕过或网络请求。
- **离线进入默认 S2 主界面**：默认 `userMid=10001`、`guide=true`、`watchType=1`；Splash 不再等待广告结果，使用本地延迟初始化后跳转。此定位不适用于在线账号或 S4/S2c 默认配置。
- **稳定性修复**：`PermissionActivity` 两个 native 方法替换为 Java 实现；移除 9 个业务 native 声明与 4 个社交 SDK Activity 的空 native `onCreate`；给 `S2WidgetsHelpActivity.changStep` 增加空用户列表保护。
- **JNI 离线公式**：`JNIUtils` 不再加载步数库，纯 smali 计算距离 `height × steps × 0.0045`（米）与热量 `a × b × 0.0005`；热量方法在业务 DEX 无调用点，结果不用于医疗或精度认证。
- **首次启动默认用户**：数据库初始化后幂等补齐 `ZSUser._id=1`（sex=0、height=160、stepObject=1000、weight=70、walk=100），避免默认进入运动/身体测量时因用户不存在或关键字段为空而崩溃。
- **离线入口与隐私相关收敛**：保留“更换表带”菜单占位但点击仅提示“离线版已移除该功能”；在 `UmengHelper.initUM` 中保留基础统计配置并提前返回，绕过 `PushAgent.register` 及后续通知处理；为 WebView、意见反馈、解绑、应用更新和手动固件检查增加离线拦截或短路。
- **发布元数据**：版本名 `1.7.3-offline`，versionCode `174`，最终以维护者 release keystore 签名。仓库不含 keystore、原始包、反编译源码、DEX 或构建产物。

按模块的精确修改见 [修改明细](../docs/CHANGES.md)。

## 安装

> 升级前请备份需要的个人数据。本归档包使用不同于原正式包的签名，不能覆盖安装原签名版本；先卸载旧版会清除其应用数据。若重建并用自己的密钥签名，同样要确认与已装版本签名是否一致。

```powershell
adb install .\patched_signed.apk
# 若设备上已有不同签名且你已确认可清除数据：
# adb uninstall com.zstime.lanzoom3
# adb install .\patched_signed.apk
```

只安装来源与校验值可信的 Release 附件。安装后可用 `adb shell dumpsys package com.zstime.lanzoom3` 检查 `versionCode=174`、`versionName=1.7.3-offline`。重建命令与自备 keystore 签名方法见 [构建说明](../docs/BUILD.md)。

## 验证范围

- 归档发布执行了 **zipalign、v1/v2/v3 验签、覆盖安装、强制停止后 monkey 冷启动、等待 6 秒检查 PID/前台 Activity/logcat**。最终观测为前台 `com.zstime.lanzoom3/.S2.S2MainActivity`，应用存活；当次过滤没有 `FATAL EXCEPTION`、`UnsatisfiedLinkError` 或 `OrangeConfigListenerV1`。
- 这是冷启动冒烟，不是全功能认证。八项菜单逐项检查、权限框允许/拒绝回调、离线 Toast 与返回行为、JNI 显示值、默认用户行和 BLE 功能请按 [验证清单](../docs/VERIFY.md) 在自有环境检查。
- 公开补丁脚本是归档过程的元数据，带有原始中间态指纹校验，不是从原包一键重建最终 APK 的安装器。不要直接对唯一副本运行；先备份，使用自己的构建环境与签名密钥。

## 已知问题与限制

- **纯离线定位**：需在线账号的登录、注册、云同步、推送注册、意见反馈提交、固件下载升级及应用内更新不可用；修改版不提供替代服务器、账号或云端备份。
- **仅默认 S2 路径**：S4/S2c 路径未作为默认可达目标验证；`watchType=1` 之外的菜单长度与索引行为不在支持范围。
- **真实硬件依赖**：手表连接、校时、闹钟、震动、测量、固件信息等需要兼容手表、BLE、权限及相应固件；模拟器冷启动通过不代表硬件功能可用。
- **第三方 SDK 与服务**：第三方 SDK、商标和内容归原厂商。项目仅作个人学习与备份，不保证与未来服务器、Android 版本或 ROM 兼容，不提供官方支持与担保；详见 [安全说明](../SECURITY.md) 与 [许可及适用范围](../LICENSE)。
