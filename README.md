<div align="center">

<img src="docs/icon.png" width="88" height="88" alt="LanZoom3 Offline">

# LanZoom3 · 离线修改版

去除 libjiagu 2020 加固、绕过失效服务器登录，并针对 S2 手表本地使用场景完成稳定性与离线降级修补。

基于 `com.zstime.lanzoom3` 1.7.3 的个人归档版本；默认 S2 设备类型，保留本地 SQLite、BLE 与核心计步能力，移除对线上服务器的启动依赖。

[![Download APK](https://img.shields.io/badge/Download_APK-v1.7.3--offline-0090ff?style=for-the-badge&logo=android&logoColor=white)](../../releases/latest)
[![GitHub Release Assets](https://img.shields.io/badge/GitHub_Release_Assets-APK_%26_SHA256-24292f?style=for-the-badge&logo=github&logoColor=white)](../../releases/latest)

![release](https://img.shields.io/badge/release-v1.7.3--offline%20(174)-e03131?style=flat-square)
![platform](https://img.shields.io/badge/platform-Android%20%7C%20S2%20Default-1971c2?style=flat-square)
![shell](https://img.shields.io/badge/shell-libjiagu%202020%20Removed-2f9e44?style=flat-square)
![offline](https://img.shields.io/badge/status-Offline%20Ready-0ca678?style=flat-square)
![storage](https://img.shields.io/badge/storage-Local%20SQLite%20%2B%20Prefs-495057?style=flat-square)
![notice](https://img.shields.io/badge/notice-Non--Official%20Archive-868e96?style=flat-square)

[下载](#下载安装) · [修改内容](#修改摘要) · [校验与签名](#发布包) · [已知限制](#已知限制)

</div>

---

## 下载安装

- **最终 APK**：请在 GitHub Releases 附件中下载 `patched_signed.apk`
- **版本**：`1.7.3-offline` / `versionCode 174`
- **大小**：`23,751,433` 字节
- **SHA-256**：
  ```text
  ec9134eea36d8b847ac80175e1b80446d9c6484b58367db43b0798b029079c8f# LanZoom3 离线修改版（非官方）

> **非官方声明**：这是对应用所做兼容性修复的离线修改版本，仅用于个人学习与备份。与原应用开发者、LanZoom、手表厂商、友盟及其他 SDK 厂商均无关联。原应用、第三方 SDK、商标与相关代码的版权归各自权利人所有。

本仓库只公开说明、元数据和经脱敏的补丁脚本；原始 APK、反编译源码、DEX/dump、构建产物、签名材料不在 Git 中。可安装 APK 仅在项目的 GitHub Releases 页面中作为附件提供。

## 发布包

| 项目 | 值 |
| --- | --- |
| 应用包名 | `com.zstime.lanzoom3` |
| 版本名 | `1.7.3-offline` |
| 版本号 / versionCode | `174` |
| Release 附件文件名 | `patched_signed.apk` |
| APK 大小 | 23,751,433 字节 |
| APK SHA-256 | `ec9134eea36d8b847ac80175e1b80446d9c6484b58367db43b0798b029079c8f` |
| 签名证书 SHA-256 | `d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6` |
| 私钥别名 | `lanzoom_release` |
| Keystore | **不公开**；由维护者本地离线备份 |

APK 不进仓库，发布时上传到 Releases 的 `patched_signed.apk`。释放校验清单见 [release/SHA256SUMS.txt](release/SHA256SUMS.txt)，变更摘要见 [release/RELEASE_NOTES.md](release/RELEASE_NOTES.md)。

## 安装

1. 先备份需要的个人数据。此修改版的签名与原正式包不同，若设备上已装同名旧签名版本，`adb install -r` 可能出现 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`。此时须先卸载旧版再安装，会清除旧版的应用数据。
2. 安装 Release 中的 `patched_signed.apk`：

   ```powershell
   adb install patched_signed.apk
   ```

3. 建议核对文件与签名。APK 哈希必须与上表完全一致；重新签名或重新编译的包不会再得到相同的 APK 哈希。
4. 这是修改版，不是官方升级包。不要覆盖系统应用，也不要在未备份的设备上尝试升级测试。

## 修改摘要

- **加固壳与多 DEX**：对个人包做 `libjiagu` 2020 加固壳的脱壳分析，整理并去重 DEX；保留两套实际承载业务代码的 DEX，移除壳工具类，消除启动时对壳 Application 的依赖。
- **真实 Application 与最小兼容壳**：Manifest 指向真实 `com.zstime.lanzoom3.base.App`；`StubApp` 仅保留最小兼容桩（应用上下文、标记、旧接口空实现和空字符串），保证初始化与 `APPContextHelper` 能建立。
- **登录绕过与默认配置**：`SPCommon` 的默认 `userMid` 为 `10001`（10001 十进制）、`guide=true`、`watchType=1`；Splash 跳过广告结果驱动的推进，按延迟直达 `S2MainActivity`，无需在线账号即可进入默认 S2 主界面。
- **生命周期与稳定性**：把权限 `PermissionActivity` 的原生回调改为 Java 实现；将 9 个业务 native 声明和 4 个社交 SDK Activity 的空 native `onCreate` 改为可执行的父类调用；给 `S2WidgetsHelpActivity.changStep` 补上空用户列表保护。
- **步数与脱壳残余 JNI**：将 `JNIUtils` 改为纯 smali 双精度计算，不再加载 `libsmartmovt_util_step.so`：距离（米）为 `height(cm) × steps × 0.0045`，热量为两个整数参数乘积的 `0.0005` 倍。
- **首次启动默认用户**：`App.onCreate` 在数据库初始化后幂等补齐 `ZSUser._id=1`（sex=0、height=160、stepObject=1000、weight=70、walk=100），避免首次进入运动/测量页时查询为空。
- **聚焦离线体验**：移除“更换表带”入口行为但保留菜单占位；在 `UmengHelper.initUM` 中提前返回以跳过 `PushAgent` 注册及通知处理器；WebView、意见反馈、离线解绑、应用更新和手动固件检查均增加离线拦截或短路；详见 [docs/CHANGES.md](docs/CHANGES.md)。
- **版本与发布签名**：版本更新为 `1.7.3-offline` / `174`，使用维护者私有的 release keystore 对最终 APK 做 v1/v2/v3 签名；keystore 不随仓库分发。

## 已知限制

- **纯离线定位**：登录、注册、云同步、推送注册、意见反馈提交、固件升级和应用内应用更新不可用。提供验证码、邮箱等第三方登录的页面也不应被视为可用的在线服务。
- **默认仅针对 S2 设备类型**：`watchType=1`，S4/S2c 仅保留原有代码路径，未作为本归档的默认可达目标验证。
- **硬件能力必须由真实兼容手表提供**：蓝牙连接、校时、闹钟、震动、运动/身体测量等依赖手表固件和 BLE 链路；模拟器冷启动成功不代表这些功能已通过硬件测试。
- **权限与兼容性**：Android 版本、厂商 ROM、存储/通知/附近设备权限策略都会影响行为。权限对话框出现时仍须由使用者本人决定是否授权；本项目不绕过系统授权。
- **验证范围**：最终发布包在模拟器上完成了安装、签名检查、版本检查和冷启动冒烟验证；完整的 8 项菜单逐项回归、权限回调及所有硬件功能仍应按 [docs/VERIFY.md](docs/VERIFY.md) 在自有设备上验证。离线版是局部代码修复，不等于所有原生缺陷或所有第三方 SDK 行为都已解决。
- **第三方权利**：第三方 SDK 的许可、隐私和商标权归原厂商，本仓库不授予再分发原始 SDK/反编译代码的权利，也不提供任何官方支持或担保。使用风险由使用者自行承担。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| [docs/CHANGES.md](docs/CHANGES.md) | 按模块列出的修改明细与版本信息 |
| [docs/BUILD.md](docs/BUILD.md) | 工具链、示例命令、脚本用途和重新签名说明 |
| [docs/VERIFY.md](docs/VERIFY.md) | 冷启动、菜单、权限、离线拦截、JNI 与默认用户校验清单 |
| [release/RELEASE_NOTES.md](release/RELEASE_NOTES.md) | Release 附件说明、安装、校验和已知问题 |
| [release/SHA256SUMS.txt](release/SHA256SUMS.txt) | 正式 APK 的 SHA-256 清单 |
| [tools/](tools/) | 仅补丁脚本 `*.py`，已去除私有绝对路径；不含二进制或凭证 |
| [SECURITY.md](SECURITY.md) | 安全边界、签名与发布物识别 |
| [LICENSE](LICENSE) | MIT 许可及适用范围说明 |

## 安全与反馈

请不要在 Issue、PR 或附件中上传 APK、原始包、反编译结果、keystore、签名口令、设备隐私数据或其他人的个人信息。本项目不提供现成 keystore，也不接受任何真实密钥材料。安装即表示你理解这是个人非官方修改版并自行承担风险。
