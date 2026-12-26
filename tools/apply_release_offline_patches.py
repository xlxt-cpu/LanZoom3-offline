#!/usr/bin/env python3
"""Apply the release offline restrictions and version bump, with pinned inputs and backups."""
from __future__ import annotations

import hashlib
import os
import json
from pathlib import Path


ROOT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
REPORT_DIR = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
BACKUP = REPORT_DIR / "release_patch_backup"
REPORT = REPORT_DIR / "release_patches_applied.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(rel: str, expected: str) -> tuple[Path, bytes, str, str]:
    path = ROOT / rel
    raw = path.read_bytes()
    assert sha(raw) == expected, f"pinned input hash mismatch: {path} got {sha(raw)}"
    assert not raw.startswith(b"\xef\xbb\xbf"), f"unexpected BOM: {path}"
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    assert text.replace("\n", newline).encode("utf-8") == raw, f"non-canonical line endings: {path}"
    return path, raw, text, newline


def save(info: dict, patched: str, newline: str) -> None:
    rel, path, original_raw = info["rel"], info["path"], info["raw"]
    backup = BACKUP / rel
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(original_raw)
    assert backup.read_bytes() == original_raw
    output = patched.replace("\n", newline).encode("utf-8")
    assert output.decode("utf-8").replace("\r\n", "\n") == patched
    path.write_bytes(output)
    assert path.read_bytes() == output
    info.update(
        after_sha256=sha(output),
        backup=str(backup),
        after_bytes=len(output),
        after_lines=len(patched.splitlines()),
    )
    assert info["after_sha256"] != info["before_sha256"]
    info.pop("raw")
    info["path"] = str(info["path"])


def offline_guard(label: str, message: str | None) -> str:
    lines = [
        "    invoke-static {}, Lcom/lanzoom3/library/utils/NetUtil;->networkEnable()Z",
        "    move-result v0",
        f"    if-nez v0, {label}",
    ]
    if message is not None:
        lines += [
            "    invoke-static {p0}, Lcom/lanzoom3/library/utils/ToastUtil;->getInstance(Landroid/content/Context;)Lcom/lanzoom3/library/utils/ToastUtil;",
            "    move-result-object v0",
            f'    const-string v1, "{message}"',
            "    invoke-virtual {v0, v1}, Lcom/lanzoom3/library/utils/ToastUtil;->showShort(Ljava/lang/String;)V",
        ]
    lines += ["    return-void", f"    {label}"]
    return "\n".join(lines)


report = {"root": str(ROOT), "patches": [], "version_bump": {}}

# 1) S2DeleteWatchActivity: only the unbind button branch is guarded. The back
# button branch above this label remains untouched. v0/v1 already exist.
rel = r"smali\com\zstime\lanzoom3\S2\view\menu\activity\S2DeleteWatchActivity.smali"
path, raw, text, nl = load(rel, "d6cb955c73dd7db5814e0042b9afd541ead8d0b761b75d82948cf6184503ec4d")
info = dict(id="S2DeleteWatchActivity.onClick.unbindOfflineGuard", rel=rel, path=path, raw=raw, before_sha256=sha(raw), before_bytes=len(raw), before_lines=len(text.splitlines()), registers_before=5, registers_after=5, registers_adjustment="none", register_reason="registers=5, two incoming parameters p0/p1 occupy two registers, v0/v1/v2 are locals; guard uses only v0/v1 and keeps p0 unchanged")
label = ":cond_unbind_online"
assert label not in text
old = "    .line 65\n    :cond_15\n    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2DeleteWatchActivity;->delete()V"
assert text.count(old) == 1
guard = offline_guard(label, "离线版禁用解绑")
new = "    .line 65\n    :cond_15\n" + guard + "\n    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2DeleteWatchActivity;->delete()V"
patched = text.replace(old, new, 1)
assert patched.replace(guard + "\n", "", 1) == text
lines = patched.splitlines()
first = lines.index(guard.splitlines()[0]) + 1
info.update(guard_first_line=first, guard_last_line=first + len(guard.splitlines()) - 1, message="离线版禁用解绑", online_label=label, original_delete_line=lines.index("    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2DeleteWatchActivity;->delete()V") + 1)
save(info, patched, nl)
report["patches"].append(info)

# 2a) S2MainActivity.checkSoftVersion: offline returns before Date/SP calls or network.
rel = r"smali\com\zstime\lanzoom3\S2\S2MainActivity.smali"
path, raw, text, nl = load(rel, "6a4bc383aa841ead74beeba17952f3d9581e9954ab2c63d470ab19dcc9dcef7c")
info = dict(id="S2MainActivity.checkSoftVersion.offlineReturn", rel=rel, path=path, raw=raw, before_sha256=sha(raw), before_bytes=len(raw), before_lines=len(text.splitlines()), registers_before=6, registers_after=6, registers_adjustment="none", register_reason="registers=6, one incoming this parameter and five locals v0..v4; guard uses existing v0 only; p0 unchanged")
label = ":cond_check_soft_online"
assert label not in text
old = ".method private checkSoftVersion()V\n    .registers 6\n\n    .line 689\n"
assert text.count(old) == 1
guard = offline_guard(label, None)
new = ".method private checkSoftVersion()V\n    .registers 6\n\n" + guard + "\n\n    .line 689\n"
patched = text.replace(old, new, 1)
assert patched.replace(guard + "\n\n", "", 1) == text
lines = patched.splitlines()
first = lines.index(guard.splitlines()[0]) + 1
info.update(guard_first_line=first, guard_last_line=first + len(guard.splitlines()) - 1, message=None, online_label=label, original_first_business_line=lines.index("    .line 689") + 1)
save(info, patched, nl)
report["patches"].append(info)

# 2b) S2WatchManageActivity.onClick: guard only the firmware-check click arm.
rel = r"smali\com\zstime\lanzoom3\S2\view\menu\activity\S2WatchManageActivity.smali"
path, raw, text, nl = load(rel, "7a9c15726aa51083de1e29625f8158d3a92c064175a47fb58406edf9bda37183")
info = dict(id="S2WatchManageActivity.onClick.firmwareCheckOfflineGuard", rel=rel, path=path, raw=raw, before_sha256=sha(raw), before_bytes=len(raw), before_lines=len(text.splitlines()), registers_before=4, registers_after=4, registers_adjustment="none", register_reason="registers=4, two incoming parameters and two locals v0/v1; guard uses existing v0 for boolean/Toast object and v1 for the message; p0 unchanged")
label = ":cond_fw_online"
assert label not in text
old = "    .line 142\n    :cond_82\n    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2WatchManageActivity;->checkversion()V"
assert text.count(old) == 1
guard = offline_guard(label, "离线模式不可用")
new = "    .line 142\n    :cond_82\n" + guard + "\n    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2WatchManageActivity;->checkversion()V"
patched = text.replace(old, new, 1)
assert patched.replace(guard + "\n", "", 1) == text
lines = patched.splitlines()
first = lines.index(guard.splitlines()[0]) + 1
info.update(guard_first_line=first, guard_last_line=first + len(guard.splitlines()) - 1, message="离线模式不可用", online_label=label, original_checkversion_line=lines.index("    invoke-direct {p0}, Lcom/zstime/lanzoom3/S2/view/menu/activity/S2WatchManageActivity;->checkversion()V") + 1)
save(info, patched, nl)
report["patches"].append(info)

# 3) Four remaining empty native onCreate declarations. Keep protected.
native_targets = [
    (r"smali\com\umeng\socialize\media\WBShareCallBackActivity.smali", "d9e30a6f86900a8036aa7059e3fd9943f98d74683a905b6a103bf43eb26c82cf"),
    (r"smali_classes2\com\sina\weibo\sdk\share\WbShareTransActivity.smali", "7a191ddb7712ac35d64e6a6e2f7b398f89fcb38bd0070290350d3b62a89ff59d"),
    (r"smali_classes2\com\tencent\connect\common\AssistActivity.smali", "7b8dfd2c8db17d0dee78b5fa0382402c231ee0f36958712e9982bb6f70b15583"),
    (r"smali_classes2\com\tencent\tauth\AuthActivity.smali", "f0db3ece05e187c78794c7f2166dccfac02bd4b3969bee4ce2ebcf5ccaaa45aa"),
]
old = ".method protected native onCreate(Landroid/os/Bundle;)V\n.end method"
new = "\n".join([
    ".method protected onCreate(Landroid/os/Bundle;)V",
    "    .locals 2",
    "",
    "    invoke-super {p0, p1}, Landroid/app/Activity;->onCreate(Landroid/os/Bundle;)V",
    "",
    "    return-void",
    ".end method",
])
for rel, expected in native_targets:
    path, raw, text, nl = load(rel, expected)
    assert text.count(old) == 1
    patched = text.replace(old, new, 1)
    assert patched.replace(new, old, 1) == text
    lines = patched.splitlines()
    method_line = lines.index(".method protected onCreate(Landroid/os/Bundle;)V") + 1
    info = dict(id="native_onCreate_to_Activity_super", rel=rel, path=path, raw=raw, before_sha256=sha(raw), before_bytes=len(raw), before_lines=len(text.splitlines()), status="patched", method="protected onCreate(Landroid/os/Bundle;)V", method_line=method_line, locals=2, invoke_super_line=method_line + 3, return_void_line=method_line + 5, access="protected")
    save(info, patched, nl)
    report["patches"].append(info)

# 4) Version bump in apktool.yml, preserving its original LF line endings.
rel = "apktool.yml"
path, raw, text, nl = load(rel, "614ac501db4c52751ef2a36fc8021d29873e5df83433f8fa680f556617b8d772")
assert text.count("  versionCode: 173\n") == 1
assert text.count("  versionName: 1.7.3\n") == 1
patched = text.replace("  versionCode: 173\n", "  versionCode: 174\n", 1).replace("  versionName: 1.7.3\n", "  versionName: 1.7.3-offline\n", 1)
assert patched.replace("  versionCode: 174\n", "  versionCode: 173\n", 1).replace("  versionName: 1.7.3-offline\n", "  versionName: 1.7.3\n", 1) == text
info = dict(rel=rel, path=path, raw=raw, before_sha256=sha(raw), before_bytes=len(raw), before_lines=len(text.splitlines()))
save(info, patched, nl)
yl = patched.splitlines()
info.update(versionCode=174, versionName="1.7.3-offline", versionCode_line=yl.index("  versionCode: 174") + 1, versionName_line=yl.index("  versionName: 1.7.3-offline") + 1)
report["version_bump"] = info

REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
