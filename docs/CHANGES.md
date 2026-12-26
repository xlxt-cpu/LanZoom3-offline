# 修改明细

## v1.7.3-offline (versionCode 174)

相对原始 `com.zstime.lanzoom3` 1.7.3（versionCode 173），本归档版本按模块记录如下。这里只描述修改，不包含原始或反编译代码。部分步骤是在私有工作树中人工完成的，公开脚本并非从原始 APK 一键重建的完整流水线，详见 [BUILD.md](BUILD.md)。

### 1. 加固壳、DEX 与 Application 入口

| 模块 | 变更 |
| --- | --- |
| 加固壳分析 | 对个人持有的加固样本做 `libjiagu` 2020 脱壳与本地分析，整理候选 DEX；仅把能够成功反汇编且指令可用于重建的有效输出纳入去重。该过程及原包、壳库、dump 均不公开。 |
| DEX 去重 | 17 个候选 DEX 中 11 个有效；按 smali 相对路径去重，有效反汇编中共 20,449 个类记录、10,214 个唯一类，移除 10,235 个重复记录。按 `classes.dex`/`classes2.dex` 的引用上限拆成两个安装包内 DEX，而不是把每个 dump 直接拼入 APK。 |
| 壳工具类清理 | 删除 `smali/com/qihoo/util/` 下 6 个加固壳辅助类（DtcLoader、Configuration、QHDialog 及混淆文件等）；最终主 smali 目录 4,876 个类，第二目录 5,332 个类。第三方业务组件中仍存在的 `com.qihoo.*` 包不等同于已删除的启动壳工具，未作“全 APK 零 qihoo 字符串”的宣称。 |
| 最小 Stub | 将 `smali/com/stub/StubApp.smali` 改写为继承 `android.app.Application` 的 784 字节极简桩，仅 6 个 public 方法：`<init>`、空实现 `mark()`、空实现 `interface11(I)`、原样返回入参的 `getOrigApplicationContext(Context)`、以及返回空字符串的两个 `getString2` 重载。全树对 `StubApp` 的 381 处方法引用均解析到这些方法。 |
| Manifest / 真实 App | `AndroidManifest.xml` 的 `application android:name` 最终设为 `com.zstime.lanzoom3.base.App`，使 `App.onCreate` 真正执行；它负责保存进程实例、建立 `APPContextHelper` 的 Context、初始化崩溃处理和数据库、继续原有 SDK/业务初始化及注册 Activity 生命周期回调。 |
| 上下文桥接 | `StubApp.getOrigApplicationContext` 返回传入的 Context，供残留的原加固入口调用点使用；`APPContextHelper.setContext` 仍被 `App.onCreate` 调用，避免后续业务取 Context 时未初始化。 |

### 2. 离线默认值、启动路径与菜单

| 模块 | 变更 |
| --- | --- |
| `SPCommon.getGuide()` | 默认值由 `false` 改为 `true`，无历史偏好时视为已完成引导。 |
| `SPCommon.getUserMid()` | 默认 Long 由 `-1L` 改为 `0x2711`，即十进制的 `10001`，让启动流程按已有本地用户继续。 |
| `SPCommon.getWatchType()` | 默认值由 `0` 改为 `1`，对应默认 S2 风格菜单和主页路径。 |
| `SplashActivity` | 保留布局、状态栏、功能表初始化和延迟机制，但原网络广告结果驱动的初始化分支改为直接安排本地 `init(1500)`；同时把启动目标中的 `ConnectWatchActivity` 改为 `S2MainActivity`。配合上述默认值，全新安装无需登录/绑定引导即可在延迟后进入 S2 主页。 |
| `S2MainActivity.onItemClick` | `watchType=1` 时使用 8 项菜单数组。保留“更换表带”菜单项与索引；其位置 5 的原 `ChangeWatchActivity` 启动分支改为 `ToastUtil.showShort("离线版已移除该功能")` 后 `return-void`。菜单仍为：震动提醒、运动、手表校时、手表管理、闹钟提醒、更换表带、手表震动、意见反馈。 |

### 3. 权限、JNI 与稳定性

| 模块 | 变更 |
| --- | --- |
| `com.yanzhenjie.permission.PermissionActivity` | 原 `native onCreate` 与 `native onRequestPermissionsResult` 均改为普通 smali Java 方法。`onCreate` 调父类、初始化状态栏并读取 `KEY_INPUT_PERMISSIONS`；无监听器或权限数组则收尾，否则调用系统 `requestPermissions(..., 1)`。`onRequestPermissionsResult` 把结果交给已注册的 `sPermissionListener`，清空静态引用并 `finish()`。保留原有请求入口、透明主题和权限检查器逻辑。 |
| `JNIUtils` | 原实现加载 `libsmartmovt_util_step.so` 并声明 native 方法。最终改为不加载任何 native 库的纯 smali 实现：`getCalorie(a,b) = (double)a × (double)b × 0.0005`；`getDistance(heightCm,steps) = (double)heightCm × (double)steps × 0.0045`，单位为米。`StepActivity` 调用距离方法后除以 1000.0 显示公里；原 DEX 中没有 `getCalorie` 调用点。 |
| 业务 native 清理 | 9 个业务层 native 声明替换为父类可执行实现：`ChangeWatchActivity.onCreate`、`S2WatchInfoActivity.onCreate`、`GuideActivity.onCreate`、`S2MainActivity.onRequestPermissionsResult`、`S2cMainActivity.onRequestPermissionsResult`、`S4MainActivity.onRequestPermissionsResult`、`RemoteControlPictureActivity.onRequestPermissionsResult`、`S4NotificationActivity.onCreate`、`S4DFUbaseActivity.onCreate`。回调类方法调用对应父类后返回，权限回调不再因查找不存在的 JNI 导出而抛 `UnsatisfiedLinkError`。 |
| 社交 SDK Activity | Release 阶段另将 `WBShareCallBackActivity.onCreate`、`WbShareTransActivity.onCreate`、`AssistActivity.onCreate`、`AuthActivity.onCreate` 四个空 native 方法改为普通 `protected onCreate(Bundle)`，只调用 `Activity.onCreate` 后返回，避免某些入口的 native 绑定异常。 |
| `S2WidgetsHelpActivity.changStep` | 在读取 `ZSUserDao` 查询列表后、调用 `List.get(0)` 前检查 `size() <= 0`，无用户时直接返回，避免空列表 `IndexOutOfBoundsException`。这是针对该路径的保护，不表示所有 Activity 的可空字段都已穷尽加固。 |

### 4. 首次启动数据

- `App.onCreate` 在 `DBHelper.getInstance().initDB()` 后、继续其他业务初始化前，同步检查 `ZSUserDao.load(1L)`；仅当 `_id=1` 用户不存在时构造默认 `ZSUser` 并 `insertOrReplace`。重复启动不会覆盖已有 Id=1 的记录。
- 默认行：`_id=1`、`sex=0`、`height=160` cm、`stepObject=1000`、`weight=70`、`walk=100`、`avatar=null`、`nickName=null`。
- 原因：运动、身体测量和若干同步回调整数解箱或读取 `List.get(0)`；默认行在 `.initDB()` 之后、Activity 创建之前可用，避免首次安装无账号时立即崩溃。数据库为本地 SQLite `lanzoom3`，该补齐逻辑不联网。

### 5. 离线体验与入口收敛（默认 S2 路径）

| 模块 | 变更 |
| --- | --- |
| `WebActivity.initView` | 方法首部检查 `NetUtil.networkEnable()`；离线时 `ToastUtil.showShort("离线模式无法加载网页")`、调用 `finish()` 并返回，避免加载失败后只留标题栏和白屏。在线分支保留原 WebView 设置与加载逻辑。 |
| `FeedbackActivity.initView` | 方法首部检查 `NetUtil.networkEnable()`；离线时 `ToastUtil.showShort("离线模式不可用")`、调用 `finish()` 并返回，不初始化反馈列表、上传或提交控件行为。 |
| `UmengHelper.initUM` | 保留 `UMConfigure.init`、`MobclickAgent.setScenarioType` 和 PlatformConfig 的已有配置，但在获取 `PushAgent` 前插入 `return-void`，使 `PushAgent.register`、通知点击处理器和消息处理器全部不可达。此改动是跳过推送注册，不是删除友盟统计 SDK 或全面禁止其初始化。 |
| `S2MainActivity.checkSoftVersion` | 方法入口检查网络；离线直接返回，不发起应用更新版本查询、不弹应用内更新框。在线路径保留原日期节流与版本比较行为。 |
| `S2DeleteWatchActivity.onClick` | 默认 S2 解绑/删除确认路径在进入实际 `delete()` 前检查网络；离线 Toast `"离线版禁用解绑"` 并返回，避免走到需要在线校验的删除流程。 |
| `S2WatchManageActivity.onClick` | 点击固件检查 `rl_version` 的原分支前检查网络；离线 Toast `"离线模式不可用"` 并返回，不再等待远端固件接口。自动检查/实际 BLE OTA 的原逻辑未整体重写。 |

说明：这些是入口守卫和局部短路，不是系统防火墙；在线路径中仍存在原应用和第三方 SDK 的网络调用。S2c/S4 未作为此发布默认路径逐项加入同等拦截，亦未承诺它们的所有在线功能离线可用。

### 6. 版本与发布签名

- `apktool.yml` 的 `versionInfo` 更新为 `versionCode: 174`、`versionName: 1.7.3-offline`，强制重新构建，使最终二进制 Manifest 与安装包元数据一致。
- 最终未签名包经 `uber-apk-signer 1.3.0` zipalign、使用私有 release keystore 签名并校验 v1/v2/v3；签名证书 SHA-256 `d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6`，别名 `lanzoom_release`。Keystore、口令及私有备份不进入仓库或 Release。
- 发布产物名 `patched_signed.apk`，大小 23,751,433 字节，SHA-256 `ec9134eea36d8b847ac80175e1b80446d9c6484b58367db43b0798b029079c8f`。重新编译或换 keystore 签名会产生不同的 APK 哈希。
- 最终模拟器冷启动进入 `com.zstime.lanzoom3/.S2.S2MainActivity`；发布包的完整人工验收范围见 [VERIFY.md](VERIFY.md)。
