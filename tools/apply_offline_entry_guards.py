#!/usr/bin/env python3
"""Insert offline-entry guards at the start of WebActivity/FeedbackActivity initView."""
from __future__ import annotations

import hashlib
import os
import json
from pathlib import Path


ROOT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
REPORT_DIR = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
BACKUP = REPORT_DIR / "offline_entry_backup"
REPORT = REPORT_DIR / "offline_entry_patches_applied.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


targets = [
    {
        "id": "WebActivity.initView.offlineGuard",
        "rel": r"smali\com\zstime\lanzoom3\common\view\WebActivity.smali",
        "before": "7368138844cc7d204489c78e0318a350dd574885072a617a8ae7f23ddc2e6226",
        "registers": 8,
        "params": 1,
        "label": ":cond_web_online",
        "message": "离线模式无法加载网页",
    },
    {
        "id": "FeedbackActivity.initView.offlineGuard",
        "rel": r"smali\com\zstime\lanzoom3\common\view\main\activity\FeedbackActivity.smali",
        "before": "16e81fcd7f43d56453172e411c6b846215ede82350a8704671734f2e695e5e44",
        "registers": 3,
        "params": 1,
        "label": ":cond_feedback_online",
        "message": "离线模式不可用",
    },
]

report = {"root": str(ROOT), "patches": []}
for item in targets:
    path = ROOT / item["rel"]
    before_bytes = path.read_bytes()
    before_sha = sha(before_bytes)
    assert before_sha == item["before"], f"unexpected input for {path}: {before_sha}"
    assert not before_bytes.startswith(b"\xef\xbb\xbf")
    original = before_bytes.decode("utf-8").replace("\r\n", "\n")
    assert "\r\n" not in original

    registers = item["registers"]
    # A non-static method has one incoming parameter. Its p0 is the highest
    # register (v(registers-1)); the guard needs only two low locals v0/v1.
    local_count = registers - item["params"]
    assert local_count >= 2
    assert f":cond_feedback_online" not in original
    assert item["label"] not in original

    method_decl = ".method protected initView()V"
    registers_line = f"    .registers {registers}"
    assert original.count(method_decl) == 1
    assert registers_line in original.splitlines()
    prefix = f"{method_decl}\n{registers_line}\n\n"
    assert original.count(prefix) == 1
    needle = prefix + "    .line "
    assert original.count(needle) == 1

    guard = "\n".join([
        "    invoke-static {}, Lcom/lanzoom3/library/utils/NetUtil;->networkEnable()Z",
        "    move-result v0",
        f"    if-nez v0, {item['label']}",
        "    invoke-static {p0}, Lcom/lanzoom3/library/utils/ToastUtil;->getInstance(Landroid/content/Context;)Lcom/lanzoom3/library/utils/ToastUtil;",
        "    move-result-object v0",
        f'    const-string v1, "{item["message"]}"',
        "    invoke-virtual {v0, v1}, Lcom/lanzoom3/library/utils/ToastUtil;->showShort(Ljava/lang/String;)V",
        "    invoke-virtual {p0}, Landroid/app/Activity;->finish()V",
        "    return-void",
        f"    {item['label']}",
    ])
    patched = original.replace(prefix, prefix + guard + "\n\n", 1)
    # Exactly one block was added; removing it byte-for-byte restores the input.
    assert patched.replace(guard + "\n\n", "", 1) == original
    assert patched.count("Lcom/lanzoom3/library/utils/NetUtil;->networkEnable()Z") == original.count(
        "Lcom/lanzoom3/library/utils/NetUtil;->networkEnable()Z"
    ) + 1
    assert patched.count("Landroid/app/Activity;->finish()V") == original.count(
        "Landroid/app/Activity;->finish()V"
    ) + 1

    lines = patched.splitlines()
    method_idx = lines.index(method_decl)
    assert lines[method_idx + 1] == registers_line
    guard_start = method_idx + 3  # zero-based index of first inserted instruction
    expected = guard.splitlines()
    assert lines[guard_start:guard_start + len(expected)] == expected
    assert lines[guard_start + len(expected)] == ""
    assert lines[guard_start + len(expected) + 1].startswith("    .line ")
    # Original `.line` directive and original first runtime instruction now follow the label.
    original_lines = original.splitlines()
    orig_method_idx = original_lines.index(method_decl)
    assert original_lines[orig_method_idx + 3].startswith("    .line ")
    assert lines[guard_start + len(expected) + 1:guard_start + len(expected) + 3] == original_lines[orig_method_idx + 3:orig_method_idx + 5]

    backup = BACKUP / item["rel"]
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(before_bytes)
    assert backup.read_bytes() == before_bytes
    after_bytes = patched.replace("\n", "\r\n").encode("utf-8")
    assert after_bytes.decode("utf-8").replace("\r\n", "\n") == patched
    path.write_bytes(after_bytes)
    assert path.read_bytes() == after_bytes
    after_sha = sha(after_bytes)
    assert after_sha != before_sha

    # Report line numbers are one-based.
    first = guard_start + 1
    info = {
        "id": item["id"],
        "status": "patched",
        "file": str(path),
        "method": "protected initView()V",
        "method_line": method_idx + 1,
        "registers_before": registers,
        "registers_after": registers,
        "registers_adjustment": "none",
        "register_reason": f"{registers} total registers, {local_count} locals, one non-static parameter p0; v0/v1 are existing low locals and p0 is unchanged. No register renumbering needed.",
        "original_first_instruction_line": orig_method_idx + 5,
        "patched_original_first_instruction_line": method_idx + 5 + len(expected) + 1,
        "inserted_lines": {
            "networkEnable": first,
            "move_result_v0": first + 1,
            "if_ne_z_online": first + 2,
            "ToastUtil_getInstance": first + 3,
            "move_result_object_v0": first + 4,
            "message": first + 5,
            "ToastUtil_showShort": first + 6,
            "Activity_finish": first + 7,
            "return_void": first + 8,
            "online_target_label": first + 9,
        },
        "message": item["message"],
        "label": item["label"],
        "before_lines": len(original_lines),
        "after_lines": len(lines),
        "before_sha256": before_sha,
        "after_sha256": after_sha,
        "backup": str(backup),
    }
    report["patches"].append(info)

REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
