#!/usr/bin/env python3
"""Apply the two requested, unambiguous offline-mode edits to apktool_out.

WebActivity and FeedbackActivity lack the requested lifecycle methods; this
script deliberately does not invent overrides or patch their shared BaseActivity.
"""
from __future__ import annotations

import hashlib
import os
import json
import shutil
from pathlib import Path


ROOT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
REPORT_DIR = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
BACKUP = REPORT_DIR / "offline_patch_backup"
REPORT = REPORT_DIR / "offline_feature_patches_applied.json"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


targets = {
    "main": ROOT / r"smali\com\zstime\lanzoom3\S2\S2MainActivity.smali",
    "umeng": ROOT / r"smali\com\zstime\lanzoom3\common\helper\UmengHelper.smali",
    "web": ROOT / r"smali\com\zstime\lanzoom3\common\view\WebActivity.smali",
    "feedback": ROOT / r"smali\com\zstime\lanzoom3\common\view\main\activity\FeedbackActivity.smali",
}

original = {key: path.read_bytes() for key, path in targets.items()}
before = {key: digest(data) for key, data in original.items()}

# These hashes pin the exact checked input state to avoid stacking a patch twice.
EXPECTED = {
    "main": "e6b190331b0a2e327f1b52424fe3b71eecc5d2fc5b50e34ab63a56ea980bf721",
    "umeng": "928cdd387b86e25c073ea2279fd0fa4b0aa98503dec785b435c82bc4bde50e4c",
    "web": "7368138844cc7d204489c78e0318a350dd574885072a617a8ae7f23ddc2e6226",
    "feedback": "16e81fcd7f43d56453172e411c6b846215ede82350a8704671734f2e695e5e44",
}
assert before == EXPECTED, f"input changed: {before!r}"


def normalized(key: str) -> str:
    text = original[key].decode("utf-8")
    assert "\r\n" in text
    return text.replace("\r\n", "\n")


def save_backup(key: str, path: Path) -> Path:
    rel = path.relative_to(ROOT)
    destination = BACKUP / rel
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(original[key])
    assert destination.read_bytes() == original[key]
    return destination


report = {
    "root": str(ROOT),
    "patches": [],
    "skipped": [],
    "modified_files": [],
}

# 1. S2MainActivity.onItemClick: the only ChangeWatchActivity target in this class.
key = "main"
path = targets[key]
text = normalized(key)
old = """    new-instance p1, Landroid/content/Intent;

    const-class p2, Lcom/zstime/lanzoom3/common/view/login/ChangeWatchActivity;

    invoke-direct {p1, p0, p2}, Landroid/content/Intent;-><init>(Landroid/content/Context;Ljava/lang/Class;)V

    invoke-direct {p0, p1}, Lcom/zstime/lanzoom3/S2/S2MainActivity;->startA(Landroid/content/Intent;)V"""
new = """    invoke-static {p0}, Lcom/lanzoom3/library/utils/ToastUtil;->getInstance(Landroid/content/Context;)Lcom/lanzoom3/library/utils/ToastUtil;

    move-result-object p1

    const-string p2, "离线版已移除该功能"

    invoke-virtual {p1, p2}, Lcom/lanzoom3/library/utils/ToastUtil;->showShort(Ljava/lang/String;)V

    return-void"""
assert text.count(old) == 1
patched = text.replace(old, new)
assert "ChangeWatchActivity" not in patched
assert patched.count("invoke-direct {p0, p1}, Lcom/zstime/lanzoom3/S2/S2MainActivity;->startA(Landroid/content/Intent;)V") == text.count("invoke-direct {p0, p1}, Lcom/zstime/lanzoom3/S2/S2MainActivity;->startA(Landroid/content/Intent;)V") - 1
lines = patched.splitlines()
toast_line = next(i for i, line in enumerate(lines, 1) if 'const-string p2, "离线版已移除该功能"' in line)
assert lines[toast_line - 5].strip() == "invoke-static {p0}, Lcom/lanzoom3/library/utils/ToastUtil;->getInstance(Landroid/content/Context;)Lcom/lanzoom3/library/utils/ToastUtil;"
assert lines[toast_line + 1].strip() == 'invoke-virtual {p1, p2}, Lcom/lanzoom3/library/utils/ToastUtil;->showShort(Ljava/lang/String;)V'
assert lines[toast_line + 3].strip() == "return-void"
backup_main = save_backup(key, path)
new_bytes = patched.replace("\n", "\r\n").encode("utf-8")
assert new_bytes.decode("utf-8").replace("\r\n", "\n") == patched
path.write_bytes(new_bytes)
assert path.read_bytes() == new_bytes
report["patches"].append({
    "id": "S2MainActivity.ChangeWatchActivity",
    "status": "patched",
    "file": str(path),
    "method": "onItemClick(Landroid/widget/AdapterView;Landroid/view/View;IJ)V",
    "method_branch": "position == 5 (:cond_da)",
    "original_body_lines": [5598, 5604],
    "replaced_instructions": 5,
    "new_instructions": 5,
    "new_key_lines": {
        "ToastUtil.getInstance": toast_line - 4,
        "message": toast_line,
        "ToastUtil.showShort": toast_line + 2,
        "return_void": toast_line + 4,
    },
    "matching_ChangeWatchActivity_jumps_in_file_before": 1,
    "remaining_ChangeWatchActivity_references_in_file_after": patched.count("ChangeWatchActivity"),
    "before_sha256": before[key],
    "after_sha256": digest(new_bytes),
    "backup": str(backup_main),
})
report["modified_files"].append(str(path))

# 2. UmengHelper.initUM: return after all three stat configuration groups and
# before PushAgent.getInstance/callback construction/register/notification hooks.
key = "umeng"
path = targets[key]
text = normalized(key)
old = """    invoke-static {v0, v1}, Lcom/umeng/socialize/PlatformConfig;->setQQZone(Ljava/lang/String;Ljava/lang/String;)V

    .line 56
    invoke-static {p0}, Lcom/umeng/message/PushAgent;->getInstance(Landroid/content/Context;)Lcom/umeng/message/PushAgent;"""
new = """    invoke-static {v0, v1}, Lcom/umeng/socialize/PlatformConfig;->setQQZone(Ljava/lang/String;Ljava/lang/String;)V

    return-void

    .line 56
    invoke-static {p0}, Lcom/umeng/message/PushAgent;->getInstance(Landroid/content/Context;)Lcom/umeng/message/PushAgent;"""
assert text.count(old) == 1
patched = text.replace(old, new)
lines = patched.splitlines()
# Restrict all structural assertions to initUM, leaving helper methods untouched.
start = lines.index(".method public static initUM(Landroid/content/Context;)V")
end = lines.index(".end method", start)
method_lines = lines[start:end]
idx = method_lines.index("    return-void", 20)
assert all(x in method_lines[:idx] for x in (
    "    invoke-static {v0}, Lcom/umeng/commonsdk/UMConfigure;->setLogEnabled(Z)V",
    "    invoke-static {p0, v1, v0}, Lcom/umeng/commonsdk/UMConfigure;->init(Landroid/content/Context;ILjava/lang/String;)V",
    "    invoke-static {p0, v0}, Lcom/umeng/analytics/MobclickAgent;->setScenarioType(Landroid/content/Context;Lcom/umeng/analytics/MobclickAgent$EScenarioType;)V",
    "    invoke-static {v0, v1}, Lcom/umeng/socialize/PlatformConfig;->setWeixin(Ljava/lang/String;Ljava/lang/String;)V",
    "    invoke-static {v0, v1, v2}, Lcom/umeng/socialize/PlatformConfig;->setSinaWeibo(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V",
    "    invoke-static {v0, v1}, Lcom/umeng/socialize/PlatformConfig;->setQQZone(Ljava/lang/String;Ljava/lang/String;)V",
))
assert method_lines[idx - 2].strip() == "invoke-static {v0, v1}, Lcom/umeng/socialize/PlatformConfig;->setQQZone(Ljava/lang/String;Ljava/lang/String;)V"
assert method_lines[idx - 1].strip() == ""
assert method_lines[idx + 2].strip() == ".line 56"
assert method_lines[idx + 3].strip() == "invoke-static {p0}, Lcom/umeng/message/PushAgent;->getInstance(Landroid/content/Context;)Lcom/umeng/message/PushAgent;"
# One newly inserted early return plus the original final return in unreachable code.
assert sum(x.strip() == "return-void" for x in method_lines) == 2
# The original tail is retained byte-for-byte as unreachable code.
assert patched.count("invoke-virtual {p0, v0}, Lcom/umeng/message/PushAgent;->register(Lcom/umeng/message/IUmengRegisterCallback;)V") == 1
assert patched.count("invoke-virtual {p0, v0}, Lcom/umeng/message/PushAgent;->setNotificationClickHandler(Lcom/umeng/message/UHandler;)V") == 1
assert patched.count("invoke-virtual {p0, v0}, Lcom/umeng/message/PushAgent;->setMessageHandler(Lcom/umeng/message/UHandler;)V") == 1
assert patched.replace("    return-void\n\n", "", 1) == text
backup_umeng = save_backup(key, path)
new_bytes = patched.replace("\n", "\r\n").encode("utf-8")
assert new_bytes.decode("utf-8").replace("\r\n", "\n") == patched
path.write_bytes(new_bytes)
assert path.read_bytes() == new_bytes
insert_line = start + idx + 1
report["patches"].append({
    "id": "UmengHelper.initUM.skipPushAgent",
    "status": "patched",
    "file": str(path),
    "method": "public static initUM(Landroid/content/Context;)V",
    "insertion": "after PlatformConfig.setQQZone, before PushAgent.getInstance and the entire original push tail",
    "new_key_lines": {
        "return_void": insert_line,
        "unreachable_PushAgent_getInstance": insert_line + 3,
        "unreachable_PushAgent_register": insert_line + 12,
        "unreachable_setNotificationClickHandler": insert_line + 20,
        "unreachable_setMessageHandler": insert_line + 28,
    },
    "retained_before_return": [
        "UMConfigure.setLogEnabled",
        "UMConfigure.init",
        "MobclickAgent.setScenarioType",
        "PlatformConfig.setWeixin",
        "PlatformConfig.setSinaWeibo",
        "PlatformConfig.setQQZone",
    ],
    "retained_original_push_tail": True,
    "before_sha256": before[key],
    "after_sha256": digest(new_bytes),
    "backup": str(backup_umeng),
})
report["modified_files"].append(str(path))

# 3. WebActivity: do not fabricate an onCreate override or alter BaseActivity.
report["skipped"].append({
    "id": "WebActivity.offlineOnCreate",
    "status": "skipped",
    "file": str(targets["web"]),
    "reason": "No onCreate method is declared in WebActivity.smali; the class has no NetUtil or ToastUtil references. Its inherited BaseActivity.onCreate was not modified.",
    "declared_methods": [
        "constructor <init>", "access$000", "startActivity", "getContentLayoutId",
        "initView", "onBackPressed", "onDestroy",
    ],
    "unchanged_sha256": before["web"],
})

# 4. FeedbackActivity: no onCreate/initData; existing checks are not equivalent.
report["skipped"].append({
    "id": "FeedbackActivity.offlineEntry",
    "status": "skipped",
    "file": str(targets["feedback"]),
    "reason": "No onCreate or initData method is declared in FeedbackActivity.smali. Existing networkEnable checks inside deleteFeedback/feedBack/feedList only guard individual operations and do not finish the activity on entry, so they are not equivalent and were left unchanged.",
    "declared_methods": [
        "constructor <init>", "access$000..access$900", "deleteFeedback", "feedBack",
        "feedList", "OnAdd", "OnDelete", "OnImageListener", "OnImageVideo",
        "getContentLayoutId", "initView", "onActivityResult", "onClick", "onDestroy",
        "upImageView",
    ],
    "existing_networkEnable_lines": [268, 353, 608, 1050],
    "unchanged_sha256": before["feedback"],
})

# Independent post-write check: skipped inputs untouched; changed inputs match.
for key, path in targets.items():
    after = digest(path.read_bytes())
    report.setdefault("post_write_sha256", {})[key] = after
assert report["post_write_sha256"]["web"] == before["web"]
assert report["post_write_sha256"]["feedback"] == before["feedback"]
assert report["post_write_sha256"]["main"] != before["main"]
assert report["post_write_sha256"]["umeng"] != before["umeng"]
REPORT_DIR.mkdir(parents=True, exist_ok=True)
REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
