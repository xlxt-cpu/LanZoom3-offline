# 验证清单

本文区分**归档时的实测证据**与**建议在你自己设备上完成的交互验收**。最终 Release 做了安装、版本/签名核验以及 6 秒冷启动冒烟；没有声称已对每款手表、每个权限场景、每个菜单和所有第三方 SDK 完成动态回归。静态结论不能替代真机测试。

## 1. 发布包与签名

```powershell
$a = Get-Item .\patched_signed.apk
$a | Select-Object Name,Length
(Get-FileHash -LiteralPath $a.FullName -Algorithm SHA256).Hash.ToLower()

# 使用 uber-apk-signer 1.3.0；仅用于验证正式 Release 附件
java -jar C:\path\to\tools\uber-apk-signer-1.3.0.jar -y -a $a.FullName --verbose `
  --verifySha256 d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6
```

- [x] 归档正式包大小为 **23,751,433** 字节。
- [x] 正式包 SHA-256 为 `ec9134eea36d8b847ac80175e1b80446d9c6484b58367db43b0798b029079c8f`，与 [SHA256SUMS.txt](../release/SHA256SUMS.txt) 一致。
- [x] 正式包使用 release keystore 签出，zipalign 成功，v1/v2/v3 验签通过；证书 SHA-256 为 `d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6`。重建版请改为验证**你自己的证书指纹**，不要用此指纹校验自己的签名。

安装与版本：

```powershell
adb -s emulator-5554 install -r .\patched_signed.apk
adb -s emulator-5554 shell dumpsys package com.zstime.lanzoom3 | Select-String 'versionCode=|versionName='
```

- [x] 归档验证环境：`emulator-5554`；安装成功，最终强制重建后的安装包显示 `versionCode=174`、`versionName=1.7.3-offline`。
- 若出现 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`，说明旧签名不同；先备份再卸载旧版，不要把它误判为 APK 编译失败。

## 2. 冷启动冒烟

```powershell
adb -s emulator-5554 logcat -b main -c
adb -s emulator-5554 logcat -b system -c
adb -s emulator-5554 logcat -b crash -c
adb -s emulator-5554 logcat -b events -c
adb -s emulator-5554 shell am force-stop com.zstime.lanzoom3
adb -s emulator-5554 shell monkey -p com.zstime.lanzoom3 -c android.intent.category.LAUNCHER 1
Start-Sleep -Seconds 6
adb -s emulator-5554 shell pidof com.zstime.lanzoom3
adb -s emulator-5554 shell dumpsys activity activities | Select-String 'mResumedActivity'
adb -s emulator-5554 logcat -d | Select-String 'FATAL EXCEPTION|UnsatisfiedLinkError|OrangeConfigListenerV1'
```

**归档最终 Release 的观测**：清空 main/system/crash/events 缓冲后 force-stop、monkey 注入一次，等待 6 秒，应用 PID 为 `16472`，前台为 `com.zstime.lanzoom3/.S2.S2MainActivity`；最终日志过滤得到 `FATAL EXCEPTION=0`、`UnsatisfiedLinkError=0`、`OrangeConfigListenerV1=0`。日志共 222 行，包含正常的 Activity/进程启动记录；不同设备的时间和 PID 会不同。

建议确认：

- [ ] 至少等待 6 秒后进程仍存活，前台是 `S2MainActivity`，不是启动即退出或崩溃循环。
- [ ] 冷启动日志没有 `FATAL EXCEPTION`、`UnsatisfiedLinkError`。旧版加固入口常见的 `StubApp.getOrigApplicationContext` 等解析错误不应复现。
- [ ] 跳过 PushAgent 后不再出现由 `PushAgent$2.run → TaobaoRegister/OrangeConfig` 发出的 `OrangeConfigListenerV1` 背景堆栈。这只证明推送注册短路有效，不代表所有友盟统计或第三方网络活动都已停止。
- [ ] 若过滤到 `AndroidRuntime`，先看 PID/进程：`monkey` 工具自身的启动日志可能包含该标签，不等于应用崩溃。

## 3. 默认入口与八项菜单

全新安装或清除本应用私有数据后，在离线状态启动，等待 Splash 后进入 S2 主页。默认 `userMid=10001`、`guide=true`、`watchType=1`，应看到 `menu_text2` 的 8 项，顺序不得变化：

| 索引 | 菜单文字 | 默认 S2 的预期行为／边界 |
| --- | --- | --- |
| 0 | 震动提醒 | 打开对应提醒设置页；真正让手表震动需已连接兼容设备。 |
| 1 | 运动 | 打开运动/计步页面，应能使用默认 ZSUser（见第 6、7 节）；真实传感器数据依赖硬件。 |
| 2 | 手表校时 | 未连接时提示当前手表未连接；校时需要 BLE 和真实设备。 |
| 3 | 手表管理 | 打开管理页，可继续验证第 4、7 节的离线入口。 |
| 4 | 闹钟提醒 | 打开闹钟页前同样受连接状态限制；真实闹钟需手表。 |
| 5 | 更换表带 | **保留此菜单项**；点击仅 Toast“离线版已移除该功能”，停留在主界面，不启动联网表带页。 |
| 6 | 手表震动 | 依据本地版本/设备状态进入设置或探测版本；实际震动需硬件。 |
| 7 | 意见反馈 | 离线时走第 4 节拦截，不保留白屏反馈页。 |

- [ ] 逐项检查“菜单数量、顺序、点击行为”；改变索引会触发错误功能，故项目有意保留第 5 项占位而不是删除。
- [ ] 点击第 5 项后确认菜单列表仍完整，Toast 只提示一次，无 `ChangeWatchActivity` 页面启动或网络请求。
- 归档最终发布仅自动验证了前台进入 S2Main；这张表是人工验收脚本，不应写成所有项目均已实机点验。BLE/震动/校时/测量必须在有真实兼容手表时另行验证。

## 4. 离线拦截与禁用入口

用飞行模式或关闭 Wi‑Fi/移动数据，确认系统确实无可用网络；不要只用 `ping` 判断，Android 的 `NetUtil.networkEnable()` 读取系统网络状态。

| 场景 | 操作 | 预期 |
| --- | --- | --- |
| 意见反馈 | 主界面点第 8 项“意见反馈” | `FeedbackActivity.initView` 先判网，Toast **“离线模式不可用”**，`finish()` 返回主界面；无白屏、无网络请求。 |
| WebView | 主界面 → 手表管理 → 说明/使用说明入口（`ctv_instructions`） | `WebActivity.initView` 先判网，Toast **“离线模式无法加载网页”**，`finish()`；不会把透明空白 WebView 留在前台。 |
| 应用内更新检查 | 离线时触发启动后软件更新检查或回主流程的相关事件 | `S2MainActivity.checkSoftVersion` 入口直接返回，不弹更新对话框。它不是每次启动都必经的 UI 按钮，若未触发该事件，没有日志是正常的。 |
| 解除绑定 | 手表管理 → 解绑/解除绑定页面，按原流程点确认按钮 | `S2DeleteWatchActivity.onClick` 的默认 S2 删除分支在 `delete()` 前 Toast **“离线版禁用解绑”** 并返回；不得进入需要在线校验的删除流程。**不要在已绑定的真实手表上以在线状态做破坏性测试。** |
| 固件检查 | 手表管理 → 检查固件升级（`rl_version`） | 离线点击时入口先 Toast **“离线模式不可用”** 并返回，不出现等待固件服务器的进度框。该守卫针对手动点击检查；不要把自动检查或 BLE OTA 当作离线可用。 |
| 推送注册 | 冷启动后看日志／通知权限行为 | `UmengHelper.initUM` 在 `PushAgent` 获取前返回；`register`、通知点击和消息处理器不执行。仍保留的友盟统计初始化不等同于推送注册成功。 |

- [ ] 对意见反馈和 WebView 分别记录一次 Toast、返回后的前台 Activity 和日志，确认是主动 `finish` 而非崩溃。
- [ ] 如需测试在线分支，仅在你有网络且有对应服务时进行；上游域名、接口或账号服务是否可用不受本归档保证。离线守卫不应被理解为完整的网络访问控制。

## 5. 权限回调

`PermissionActivity` 是透明权限宿主页。触发系统权限对话框的时机取决于 Android 版本、首次安装状态和具体功能，不是打开任意页面都会出现。

1. 清空应用数据或全新安装，启动后进入一个会请求运行时权限的功能，观察系统权限框。
2. 分别选择“允许”与“拒绝”，确认宿主页不出现 `UnsatisfiedLinkError`，回调被送达且页面正常结束，原业务流程按结果继续或返回。
3. 抓取当次启动后的日志：

   ```powershell
   adb -s emulator-5554 logcat -d | Select-String 'UnsatisfiedLinkError|PermissionActivity|No implementation found'
   ```

预期实现：`onCreate` 是普通 `protected` 方法，调用 `Activity.onCreate`、原状态栏初始化、读取 `KEY_INPUT_PERMISSIONS` 并在无监听器/参数时 `finish`；否则调用 `requestPermissions(..., 1)`。`onRequestPermissionsResult` 是普通回调，调用静态 `sPermissionListener` 后清空引用并 `finish`。`requestPermission` 的 NEW_TASK 启动和权限检查器重试逻辑未重写。

- [x] 静态检查：发布源码树中的两个方法均无 `native` 修饰，原 `Java_com_yanzhenjie_permission_PermissionActivity_onCreate` 缺失导致 `UnsatisfiedLinkError` 的路径已替换；另有 9 个业务 native 方法和 4 个社交 SDK 空 native `onCreate` 被移除。
- [ ] 动态检查：至少完成一次允许、一次拒绝的完整 UI 回调测试并确认无崩溃。归档发布最终只做冷启动，未自动完成此项，不能把静态修复表述成回调已实机全测。

## 6. JNI 公式与计步显示

最终的 `JNIUtils` 是纯 smali Java 数值实现，不加载 `libsmartmovt_util_step.so`，也没有剩余 native 方法。设两个整型参数为 `a`、`b`：

| 方法 | 返回 double | 说明 |
| --- | --- | --- |
| `getDistance(a,b)` | `(double)a × (double)b × 0.0045` | `a` 为身高 cm、`b` 为步数，结果为米。 |
| `getCalorie(a,b)` | `(double)a × (double)b × 0.0005` | 纯计算；原业务 DEX 中没有该方法的调用点。 |

建议校验值：

- `getDistance(160, 1000) = 720.0` 米；`StepActivity` 再除以 `1000.0`，显示前为 `0.72` km。
- 静态检查调用点：`StepActivity.getDistance(I)` 从 `ZSUser` 读取 `height` 后调用 `JNIUtils.getDistance(height, steps)`；未再调用 `getCalorie`。可在自己的调试构建用日志/单步断点观测该 double，或仅做汇编后公式核对。
- 在足够步数使显示行更新时，核对公里数符合身高与步数公式；真实计步依赖手表同步和硬件，模拟器不会凭空产生可靠步数。
- [x] 归档阶段已做公式字节码及反汇编核对；[ ] 真机步数精度未由本归档做计量认证，结果仅用于离线兼容显示，不应作医疗或运动测量依据。

## 7. 默认 ZSUser

`App.onCreate` 在 `DBHelper.initDB()` 之后、其他业务初始化继续之前，对 Id=1 做一次存在性查询；不存在才插入并落库。默认值：

| 列 | 字段 | 默认值 |
| --- | --- | --- |
| `_id` | `id` | `1` |
| `SEX` | `sex` | `0` |
| `HEIGHT` | `height` | `160` |
| `STEP_OBJECT` | `stepObject` | `1000` |
| `WEIGHT` | `weight` | `70` |
| `WALK` | `walk` | `100` |
| `AVATAR` | `avatar` | `NULL` |
| `NICK_NAME` | `nickName` | `NULL` |

在允许调试／root 的自有测试构建中可检查数据库 `/data/data/com.zstime.lanzoom3/databases/lanzoom3`（具体拉取方式取决于构建和系统权限）：

```sql
SELECT _id, SEX, HEIGHT, STEP_OBJECT, WEIGHT, WALK, AVATAR, NICK_NAME
FROM ZSUSER WHERE _id = 1;
```

预期恰为一行 `1 | 0 | 160 | 1000 | 70 | 100 | NULL | NULL`。归档开发阶段的数据库快照已观察到上述数值；最终发布默认使用同一 App 初始化逻辑。

- [ ] 全新安装/清除数据后首次启动，进入“运动”页面不再因无 `ZSUser` 的用户列表 `get(0)` 或默认身高/体重/目标解箱而立即崩溃。
- [ ] 强制停止并再次启动，Id=1 仍只有一行；已有 Id=1 时启动补齐逻辑不覆盖。若通过你的测试流程修改了该用户数据，重启后不应被种子重置。
- 此补齐只负责 Id=1 的默认数据存在性，不自动修复旧数据库里任意被手工篡改为 NULL 的字段；有异常旧数据时请在你自己的备份上另行处理。

## 8. 归档前隐私与发布检查

- [x] 仓库只含说明、校验元数据和脱敏后的补丁脚本；不提交 APK、keystore、原始包、反编译树、dump、构建中间产物、日志、报告或缓存。
- [x] 公开脚本不含真实口令、私钥、原始 APK 个人绝对路径或第三方 SDK 配置值；构建示例只用环境变量/交互提示。
- [ ] 发布前由维护者再次运行文件清单与秘密扫描，核对 Release 附件大小/哈希与 `SHA256SUMS.txt` 一致；不要 push 或上传任何私有备份。
