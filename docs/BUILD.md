# 构建、签名与复现说明

## 1. 先读：仓库能提供什么

本仓库只归档说明、元数据与补丁脚本，**不包含原始 APK、第三方源码、反编译树、DEX/dump、keystore、口令、构建中间产物或最终 APK**。最终 APK 只在 Releases 发布。以下命令用于说明历史构建方法和工具用法；由于部分人工步骤没有打包为脚本，本仓库不承诺从任意原始 APK 一键重建出与 Release 字节相同的包。

发布包的正式校验值仅针对 Release 附件。你用自己 keystore 重新签名后，APK SHA-256 一定不同；不要用自己的产物覆盖或冒充正式附件。

## 2. 工具链

| 工具 | 归档/建议版本 | 用途 |
| --- | --- | --- |
| JDK | **推荐 JDK 17 或 JDK 25（LTS，任选其一）** | `java`、`keytool`；确保它们来自同一 JDK |
| apktool | **3.0.3**，`apktool_3.0.3.jar` | 解码资源和 smali、回编 APK；强制重建时使用 `-f` |
| baksmali | **3.0.10 fat jar**，`baksmali-3.0.10-fat.jar` | 将 DEX 独立反汇编为 smali；注意不是缺少依赖的薄 jar |
| smali | **3.0.10 fat jar**，`smali-3.0.10-fat.jar` | 将 smali 独立汇编为 DEX，用于验证补丁文件 |
| uber-apk-signer | **1.3.0**，`uber-apk-signer-1.3.0.jar` | zipalign、使用自有 keystore 签名、验证 v1/v2/v3 |
| Python | **3.10+（推荐 3.11+；实际归档使用 3.14）** | 仅用标准库运行 `tools/*.py` |
| adb / Android Platform Tools | 与测试设备匹配 | 可选：安装、冷启动和日志验证 |

兼容性备注：归档发布包实际是在维护者本机的 **OpenJDK 11** 环境用上述第三方工具构建和验签的。这里把 JDK 17/25 列为推荐的现代 LTS 环境，但没有声称已在 17 或 25 下重新构建该 Release。若你的环境出现 apktool/签名工具与高版本 JDK 的模块或反射兼容问题，请使用工具自身声明支持的 JDK；不要降低安全设置来规避。

把三个 JAR 放在你自己的私有工具目录，不要提交进本仓库。以下 PowerShell 示例假定工具目录为 `C:\path\to\tools`、私有工作目录为 `C:\path\to\work`；请替换成自己的路径。

```powershell
$tools = 'C:\path\to\tools'
$work  = 'C:\path\to\work'
java -version
java -jar "$tools\apktool_3.0.3.jar" --version
java -jar "$tools\baksmali-3.0.10-fat.jar" --version
java -jar "$tools\smali-3.0.10-fat.jar" --version
java -jar "$tools\uber-apk-signer-1.3.0.jar" -v
```

## 3. 从私人工作树到可回编目录（历史流程概览）

1. 在你合法持有的原始包上自行完成解码、脱壳/DEX 分析。原包、壳库和原始反编译内容不应进入公开仓库。本项目使用 `libjiagu` 2020 样本的本地脱壳结果，筛选有效 DEX 后以 **baksmali 3.0.10 fat jar** 逐个反汇编，例如：

   ```powershell
   java -jar "$tools\baksmali-3.0.10-fat.jar" d -o "$work\smali_tmp\dex_XX" "$work\dump_fixed\classesXX.dex"
   ```

   `XX` 是按你的输入命名的示例占位；不要把私有绝对路径写进脚本或文档。

2. 去重/分桶脚本只处理**已经反汇编完成**的目录，不代替脱壳或 baksmali：

   ```powershell
   $env:LANZOOM_WORK_DIR  = "$work"
   $env:LANZOOM_DUMP_DIR  = "$work\dump_fixed"
   $env:LANZOOM_REPORTS_DIR = "$work\reports\apk_repair"
   python -B tools\process_dump_smali.py --build --overwrite
   ```

   它的输入布局、有效 DEX 集合和校验很严格；对不同的中间产物可能拒绝运行。`--overwrite` 只应用于你自己的临时输出目录，运行前核对环境变量。该脚本曾用于归档包的去重与审计，输出报告含私有元数据，不能提交。

3. 将筛选出的 smali 放入你自己的 `apktool_out`（主目录 `smali`、第二 DEX 目录 `smali_classes2`），按下面顺序在**确切的中间状态**应用历史补丁。最终 `apktool_out` 不公开。清理加固壳工具类、建立最小 `StubApp`、写入 `JNIUtils` 公式、补齐默认 `ZSUser` 等部分阶段有人工补丁或私有工具，其中并非每一步都有随仓库发布的独立脚本。

4. 使用 apktool 3.0.3 回编。归档时曾发现仅改 `apktool.yml` 后普通增量构建未把新版本写入二进制 Manifest；使用 `-f` 强制重建后，安装包才显示 `versionCode 174` / `versionName 1.7.3-offline`：

   ```powershell
   java -jar "$tools\apktool_3.0.3.jar" b -f "$work\apktool_out" -o "$work\patched_unsigned.apk"
   ```

5. 用**自己的 keystore** 签名（下一节），再安装到你控制的测试设备。

### 独立 smali 工具示例

apktool 自己会调用其内置 smali 回编；额外的 fat jar 可用于逐文件验证或处理已导出的 smali：

```powershell
# 示例：独立反汇编一个 DEX 到私人目录
java -jar "$tools\baksmali-3.0.10-fat.jar" d -o "$work\check\out" "$work\input.dex"

# 示例：将一套 smali 汇编为 DEX（验证语法/指令；输出路径自定）
java -jar "$tools\smali-3.0.10-fat.jar" a -o "$work\check\synthetic.dex" "$work\check\smali"

# 检查新建 DEX 的 smali 是否可回读
java -jar "$tools\baksmali-3.0.10-fat.jar" d -o "$work\check\roundtrip" "$work\check\synthetic.dex"
```

这些独立命令不会替你处理多 DEX、资源表或签名；正式 APK 仍由自有的 `apktool_out` 回编并重新签名。

## 4. 补丁脚本（仅历史分阶段补丁）

`tools/` 只放 7 个脱敏的 `*.py`，均为标准库脚本。它们原样记录历史补丁逻辑，只是去掉了私有绝对路径；没有测试框架、网络逻辑、密钥或原始包数据。请先阅读脚本头部的哈希、备份和目标方法约束。

| 脚本 | 作用与关键限制 |
| --- | --- |
| `process_dump_smali.py` | 读取已反汇编的 DEX 目录；审计、去重并写出 `smali` / `smali_classes2` 分桶和报告。输入固定、可覆盖私有输出；不是脱壳器。 |
| `finalize_application_entry.py` | 写入 784 字节、6 个 public 方法的最小 `StubApp`，将 Manifest 的 `android:name` 从 `android.app.Application` 改为真实 App，并审计引用。它是基于旧 Manifest/旧桩历史状态的一次性脚本，不要假设可在最终树上重跑。 |
| `apply_business_patches.py` | 按方法边界和行号约束修改 `SPCommon.getGuide`、`getUserMid` 默认值，以及 Splash 内部启动目标；写备份和 JSON 审计。 |
| `patch_native_stubs_and_watchtype.py` | 将 9 个业务 native 方法替换为父类调用，并把 `SPCommon.getWatchType` 默认改为 1。它会拒绝覆盖已有备份/报告，是一次性脚本。它不改 JNI 公式。 |
| `apply_offline_feature_patches.py` | 将默认 S2 主菜单“更换表带”行为改为 Toast；在 `UmengHelper.initUM` 的 `PushAgent` 调用前返回。历史首次运行时 Web/Feedback 因没有请求的 onCreate/initData 被明确跳过，后续由下一个脚本补上。 |
| `apply_offline_entry_guards.py` | 在 `WebActivity.initView` 与 `FeedbackActivity.initView` 开头插入离线网络守卫；输入哈希固定，运行一次后原件哈希改变，不应重跑。 |
| `apply_release_offline_patches.py` | 在默认 S2 的解绑、应用更新检查、手动固件检查入口加离线守卫；将 4 个社交 SDK Activity 的空 native `onCreate` 改为 Java 父类调用；把 `apktool.yml` 改为 `174` / `1.7.3-offline`。强绑定前一阶段哈希，一次运行。 |

这些脚本没有封装权限 `PermissionActivity` 的完整重写、`JNIUtils` 最终公式、默认 `ZSUser` 写入等全部人工步骤；因此不能仅靠按顺序运行七个脚本从原包自动得到发布包。脚本的哈希校验是历史输入指纹，不是安全性或兼容性的担保。

### 环境变量与路径

公开版已移除个人盘符/目录和私有工作区引用。所有相对默认值都相对于**你运行脚本时的当前目录**：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `LANZOOM_APKTOOL_OUT` | `apktool_out` | 你自己的待回编目录 |
| `LANZOOM_REPORTS_DIR` | `reports/apk_repair` | 报告与补丁前备份的输出目录 |
| `LANZOOM_WORK_DIR` | `working` | 仅 `process_dump_smali.py` 的工作根 |
| `LANZOOM_DUMP_DIR` | `dump_fixed` | 仅该脚本的已反汇编/待处理根；按脚本约定准备，不要指向不相关目录 |

建议把 `LANZOOM_REPORTS_DIR` 设到工作树的私有临时目录。补丁备份可能包含原 smali 片段或私有路径，报告可能含文件列表，已被 `.gitignore` 排除，**不要提交或公开**。脚本执行前请自行审查；运行结果以你的环境为准。

## 5. 使用自己的 keystore 签名（必须）

仓库不含口令、私钥或现成 keystore，也不应把官方发布证书的 SHA-256 当成自己的签名身份。请用自己的密钥库，例如一次性创建仅用于测试的个人密钥：

```powershell
keytool -genkeypair -keystore "$work\my-release.keystore" -alias my-release `
  -keyalg RSA -keysize 4096 -validity 10000 -storetype PKCS12
```

`keytool` 会交互式要求口令。不要将口令写到命令行明文参数、脚本或仓库；妥善离线备份你自己的 keystore 和口令。丢失私钥后，无法为已安装你的签名的包发布可覆盖更新。

签名示例（推荐不传口令参数，让工具提示输入；不要把密码写进命令历史）：

```powershell
$env:LANZOOM_KEYSTORE = "$work\my-release.keystore"
$env:LANZOOM_KEY_ALIAS = 'my-release'
java -jar "$tools\uber-apk-signer-1.3.0.jar" `
  -a "$work\patched_unsigned.apk" -o "$work\signed_out" `
  --ks "$env:LANZOOM_KEYSTORE" --ksAlias "$env:LANZOOM_KEY_ALIAS"
```

- 若省略 `--ks`，uber-apk-signer 会使用或内置 debug 密钥；这不适合长期个人归档，也与正式 Release 证书不同。
- 上面的命令不传 `--ksPass` / `--ksKeyPass`，由工具提示输入。需要非交互时请自行以安全方式提供，不要把真实密码写进仓库脚本、示例或提交历史。
- 输出目录中的实际文件名以工具日志为准；签名完成后核验，并只把你自己的构建改名为你发布使用的名称。正式归档附件 `patched_signed.apk` 仅由维护者用私有 release keystore 生成。
- APK 的 v1/v2/v3 验签通过只说明签名结构和完整性，不代表应用安全或厂商认可。

验证你的签名／摘要示例：

```powershell
$apk = Get-ChildItem "$work\signed_out" -Filter '*signed*.apk' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
Get-FileHash -LiteralPath $apk.FullName -Algorithm SHA256
java -jar "$tools\uber-apk-signer-1.3.0.jar" -y -a $apk.FullName --verbose
```

若要与正式归档的证书指纹比较，可加 `--verifySha256 d31ff1d1e192ffb5462e6f11a8006f77f68e64a664822ef6211acb2fb24ad5a6`；仅正式 Release 附件应匹配，而任何人重建的 APK 都不应预期与此私钥对应证书相同。APK 文件哈希必须用 `Get-FileHash` 与 [release/SHA256SUMS.txt](../release/SHA256SUMS.txt) 对照；证书指纹不是 APK 文件哈希。

## 6. 安装前检查

- 确认只安装自己构建并签名的包，或来自官方 Releases 的正式附件；不要把测试 debug 签名的包发布成 Release。
- 签名与旧安装包不同则需要先卸载旧版，会清除私有数据，请先备份。仅 `adb install -r` 不能绕过签名不一致。
- 不要把 `*.apk`、`*.keystore`、`*.jks`、`*.dex`、`*.log`、`apktool_out/`、`signed_out/`、`dump_*`、`original*`、`build/` 或私有报告强制加入 Git；`.gitignore` 已覆盖这些类别。
- 向公开仓库提交前运行 `git status --short`、`git ls-files` 和秘密扫描，确认只有文档、校验清单与已脱敏脚本。
