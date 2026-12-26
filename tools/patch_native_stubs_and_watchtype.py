#!/usr/bin/env python3
"""Patch the authorized business-layer native declarations and SPCommon default.

Only writes inside the apktool_out directory selected by LANZOOM_APKTOOL_OUT.
Backups and audit files are written under LANZOOM_REPORTS_DIR (default:
reports/apk_repair).
No APK build, signing, installation, or device action is performed.
"""

from __future__ import annotations

import hashlib
import os
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
REPORTS = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
BACKUP = REPORTS / "native_stub_backup"
SPCOMMON = "smali/com/zstime/lanzoom3/common/SPCommon.smali"
JNIUTILS = "smali_classes2/com/smartmovt/sleepstatus/jni/JNIUtils.smali"
ON_CREATE = "onCreate(Landroid/os/Bundle;)V"
ON_PERMISSION = "onRequestPermissionsResult(I[Ljava/lang/String;[I)V"


# (smali path relative to ROOT, visibility, native method signature, exact .super)
TARGETS = [
    ("smali/com/zstime/lanzoom3/common/view/login/ChangeWatchActivity.smali", "protected", ON_CREATE, "Landroid/support/v7/app/AppCompatActivity;"),
    ("smali/com/zstime/lanzoom3/S2/view/menu/activity/S2WatchInfoActivity.smali", "protected", ON_CREATE, "Lcom/zstime/lanzoom3/base/BaseActivity;"),
    ("smali/com/zstime/lanzoom3/S2/S2MainActivity.smali", "public", ON_PERMISSION, "Lcom/zstime/lanzoom3/base/BaseActivity;"),
    ("smali/com/zstime/lanzoom3/common/view/GuideActivity.smali", "protected", ON_CREATE, "Landroid/support/v7/app/AppCompatActivity;"),
    ("smali/com/zstime/lanzoom3/S2c/S2cMainActivity.smali", "public", ON_PERMISSION, "Lcom/zstime/lanzoom3/base/BaseActivity;"),
    ("smali/com/zstime/lanzoom3/S4/S4MainActivity.smali", "public", ON_PERMISSION, "Lcom/zstime/lanzoom3/base/BaseActivity;"),
    ("smali/com/zstime/lanzoom3/common/view/main/activity/RemoteControlPictureActivity.smali", "public", ON_PERMISSION, "Lcom/zstime/lanzoom3/base/BaseActivity;"),
    ("smali/com/zstime/lanzoom3/S4/helper/dfu/S4NotificationActivity.smali", "protected", ON_CREATE, "Lcom/zstime/bluetooth/sdk/dfu/S4DFUbaseActivity;"),
    ("smali/com/zstime/bluetooth/sdk/dfu/S4DFUbaseActivity.smali", "protected", ON_CREATE, "Landroid/support/v7/app/AppCompatActivity;"),
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inventory() -> list[dict]:
    records = []
    for path in sorted(ROOT.rglob("*.smali")):
        text = path.read_text(encoding="utf-8-sig")
        class_match = re.search(r"^\.class\s+.*?(\S+)\s*$", text, re.M)
        super_match = re.search(r"^\.super\s+(\S+)", text, re.M)
        for match in re.finditer(r"^\.method\s+([^\r\n]+)", text, re.M):
            header = match.group(1)
            if re.search(r"(?<!\w)native(?!\w)", header):
                records.append(
                    {
                        "relative_path": path.relative_to(ROOT).as_posix(),
                        "line": text.count("\n", 0, match.start()) + 1,
                        "signature": header,
                        "super": super_match.group(1) if super_match else None,
                        "class": class_match.group(1) if class_match else None,
                    }
                )
    return records


def write_tsv(path: Path, records: list[dict]) -> None:
    columns = ["relative_path", "line", "signature", "super", "class"]
    lines = ["\t".join(columns)]
    lines += ["\t".join(str(row[column]) for column in columns) for row in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def replacement_block(visibility: str, signature: str, superclass: str, newline: str) -> str:
    count = 2 if signature == ON_CREATE else 4
    registers = "p0, p1" if signature == ON_CREATE else "p0, p1, p2, p3"
    lines = [
        f".method {visibility} {signature}",
        f"    .registers {count}",
        "",
        f"    invoke-super {{{registers}}}, {superclass}->{signature}",
        "",
        "    return-void",
        ".end method",
    ]
    return newline.join(lines)


def main() -> None:
    assert ROOT.is_dir() and (ROOT / "AndroidManifest.xml").is_file()
    assert not BACKUP.exists(), f"Refusing to overwrite existing backup: {BACKUP}"
    assert not (REPORTS / "native_patch_report.json").exists(), "Report already exists; already applied?"
    REPORTS.mkdir(parents=True, exist_ok=True)

    before = inventory()
    targets_by_file = {path: (vis, sig, sup) for path, vis, sig, sup in TARGETS}
    targeted_before = [r for r in before if r["relative_path"] in targets_by_file]
    assert len(targeted_before) == len(TARGETS), (len(targeted_before), targeted_before)
    assert {r["relative_path"] for r in targeted_before} == set(targets_by_file)
    for row in targeted_before:
        vis, sig, sup = targets_by_file[row["relative_path"]]
        assert row["signature"] == f"{vis} native {sig}", row
        assert row["super"] == sup, row

    # Prepare every edit and validate all original bytes before writing anything.
    planned = []
    for relative, visibility, signature, superclass in TARGETS:
        path = ROOT / relative
        raw = path.read_bytes()
        newline = "\r\n" if raw.count(b"\r\n") else "\n"
        text = raw.decode("utf-8")
        lines = text.splitlines(keepends=True)
        old_header = f".method {visibility} native {signature}"
        hits = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == old_header]
        assert len(hits) == 1, (relative, hits)
        start = hits[0]
        end = next(i for i in range(start + 1, len(lines)) if lines[i].rstrip("\r\n") == ".end method")
        old_block = "".join(lines[start : end + 1]).rstrip("\r\n")
        assert raw.count(b".method") == len(re.findall(r"^\.method\s", text, re.M))
        new_block = replacement_block(visibility, signature, superclass, newline)
        # Keep any bytes following the final method terminator exactly as they were.
        remainder = "".join(lines[end + 1 :])
        new_text = "".join(lines[:start]) + new_block + newline + remainder
        planned.append(
            {
                "relative_path": relative,
                "old_header": old_header,
                "new_header": f".method {visibility} {signature}",
                "method_signature": signature,
                "super": superclass,
                "method_line_before": start + 1,
                "old_block": old_block,
                "new_block": new_block,
                "old_bytes": raw,
                "new_bytes": new_text.encode("utf-8"),
                "newline": "CRLF" if newline == "\r\n" else "LF",
            }
        )

    sp = ROOT / SPCOMMON
    sp_raw = sp.read_bytes()
    sp_text = sp_raw.decode("utf-8")
    sp_lines = sp_text.splitlines(keepends=True)
    sp_start = next(i for i, line in enumerate(sp_lines) if line.rstrip("\r\n") == ".method public getWatchType()I")
    sp_end = next(i for i in range(sp_start + 1, len(sp_lines)) if sp_lines[i].rstrip("\r\n") == ".end method")
    old_default = "    const/4 v2, 0x0"
    new_default = "    const/4 v2, 0x1"
    defaults = [i for i in range(sp_start + 1, sp_end) if sp_lines[i].rstrip("\r\n") == old_default]
    assert len(defaults) == 1, defaults
    default_index = defaults[0]
    line_ending = "\r\n" if sp_lines[default_index].endswith("\r\n") else "\n"
    sp_lines[default_index] = new_default + line_ending
    new_sp_bytes = "".join(sp_lines).encode("utf-8")
    sp_change = {
        "relative_path": SPCOMMON,
        "line": default_index + 1,
        "before": old_default.strip(),
        "after": new_default.strip(),
        "old_bytes": sp_raw,
        "new_bytes": new_sp_bytes,
    }

    # Backups are made before the first in-place write.
    for entry in planned:
        backup_path = BACKUP / entry["relative_path"]
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / entry["relative_path"], backup_path)
        assert backup_path.read_bytes() == entry["old_bytes"]
        (ROOT / entry["relative_path"]).write_bytes(entry["new_bytes"])
    sp_backup = BACKUP / SPCOMMON
    sp_backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(sp, sp_backup)
    assert sp_backup.read_bytes() == sp_raw
    sp.write_bytes(new_sp_bytes)

    # Read independently from disk for the final audit.
    after = inventory()
    patches = []
    for entry in planned:
        path = ROOT / entry["relative_path"]
        final_bytes = path.read_bytes()
        final_text = final_bytes.decode("utf-8")
        assert entry["new_block"] in final_text
        assert entry["old_header"] not in final_text
        patches.append(
            {
                "relative_path": entry["relative_path"],
                "method_signature": entry["method_signature"],
                "super": entry["super"],
                "method_line_before": entry["method_line_before"],
                "old_header": entry["old_header"],
                "new_header": entry["new_header"],
                "before_sha256": sha256(entry["old_bytes"]),
                "after_sha256": sha256(final_bytes),
                "newline": entry["newline"],
                "backup": str(BACKUP / entry["relative_path"]),
                "old_block": entry["old_block"],
                "new_block": entry["new_block"],
            }
        )
    final_sp_bytes = sp.read_bytes()
    assert new_sp_bytes == final_sp_bytes
    final_sp_text = final_sp_bytes.decode("utf-8")
    sp_after_start = next(i for i, line in enumerate(final_sp_text.splitlines()) if line == ".method public getWatchType()I")
    assert final_sp_text.splitlines()[sp_after_start + 8].strip() == "const/4 v2, 0x1"

    jni_path = ROOT / JNIUTILS
    jni_bytes = jni_path.read_bytes()
    jni_text = jni_bytes.decode("utf-8")
    jni_checks = {
        "getCalorie": all(token in jni_text for token in ["getCalorie(II)D", "int-to-double", "0x3f40624dd2f1a9fcL", "0.0005", "return-wide v0"]),
        "getDistance": all(token in jni_text for token in ["getDistance(II)D", "int-to-double", "0x3f726e978d4fdf3bL", "0.0045", "return-wide v0"]),
        "zero_stub_absent": "const-wide/16 v0, 0x0" not in jni_text,
        "native_absent": " native " not in jni_text,
    }
    assert all(jni_checks.values()), jni_checks

    expected_after = len(before) - len(TARGETS)
    assert len(after) == expected_after, (len(before), len(after), expected_after)
    assert all(r["relative_path"] not in targets_by_file for r in after)
    assert (ROOT / SPCOMMON).read_bytes() == new_sp_bytes
    assert jni_path.read_bytes() == jni_bytes

    write_tsv(REPORTS / "native_inventory_before.tsv", before)
    write_tsv(REPORTS / "native_inventory_after.tsv", after)
    count_before = Counter(r["relative_path"] for r in before)
    count_after = Counter(r["relative_path"] for r in after)
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "root": str(ROOT),
        "native_before": len(before),
        "native_after": len(after),
        "files_with_native_before": len(count_before),
        "files_with_native_after": len(count_after),
        "native_removed": len(before) - len(after),
        "native_before_by_root": dict(Counter(r["relative_path"].split("/", 1)[0] for r in before)),
        "native_after_by_root": dict(Counter(r["relative_path"].split("/", 1)[0] for r in after)),
        "native_after_by_file": dict(sorted(count_after.items(), key=lambda item: (-item[1], item[0]))),
        "patches": patches,
        "spcommon_change": {
            "relative_path": SPCOMMON,
            "line": sp_change["line"],
            "before": sp_change["before"],
            "after": sp_change["after"],
            "before_sha256": sha256(sp_raw),
            "after_sha256": sha256(final_sp_bytes),
            "backup": str(sp_backup),
        },
        "jnius_path": str(jni_path),
        "jnius_sha256": sha256(jni_bytes),
        "jnius_modified": False,
        "jnius_checks": jni_checks,
        "jnius_current_content": jni_text,
        "apk_rebuilt": False,
    }
    (REPORTS / "native_patch_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Human-readable full inventory: every residual native declaration is listed.
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in after:
        grouped[row["relative_path"]].append(row)
    md = [
        "# APK native 声明审计与最小实现补丁报告",
        "",
        f"- 目标工程：`{ROOT}`",
        f"- 修改前 native：**{len(before)}** 个，分布于 **{len(count_before)}** 个文件。",
        f"- 已处理指定业务方法：**{len(patches)}** 个。",
        f"- 修改后残留 native：**{len(after)}** 个，分布于 **{len(count_after)}** 个文件。",
        "- 本任务仅修改反编译文件；未回编、未签名、未安装。",
        "",
        "## 1. 已处理的方法",
        "",
        "| 文件（相对 apktool_out） | 新方法签名 | 对应父类 | 旧 SHA-256 → 新 SHA-256 |",
        "|---|---|---|---|",
    ]
    for patch in patches:
        md.append(f"| `{patch['relative_path']}` | `{patch['new_header'][7:]}` | `{patch['super']}` | `{patch['before_sha256']}` → `{patch['after_sha256']}` |")
    md += [
        "",
        "每个方法的精确替换块见 `native_patch_report.json` 的 `patches[].old_block` / `new_block`。",
        "",
        "## 2. SPCommon 默认手表类型",
        "",
        f"`{SPCOMMON}` 第 {sp_change['line']} 行（`getWatchType()I` 内）：",
        "",
        "```diff",
        f"- {sp_change['before']}",
        f"+ {sp_change['after']}",
        "```",
        "",
        f"SHA-256：`{sha256(sp_raw)}` → `{sha256(final_sp_bytes)}`。",
        "",
        "## 3. JNIUtils 当前状态（未修改）",
        "",
        f"`{JNIUTILS}` 已是双精度公式实现，不是返回 0.0 的空桩；本任务未改动该文件。SHA-256：`{sha256(jni_bytes)}`。",
        "",
        "```smali",
        jni_text.rstrip(),
        "```",
        "",
        "## 4. 修改后残留 native 全量清单",
        "",
        "格式：`相对文件路径:行号 — 方法声明（超类）`。",
        "",
    ]
    for relative in sorted(grouped):
        md.append(f"### `{relative}`（{len(grouped[relative])}）")
        md.append("")
        for row in grouped[relative]:
            md.append(f"- 第 {row['line']} 行 — `{row['signature']}`（`{row['super']}`）")
        md.append("")
    (REPORTS / "native_audit_report.md").write_text("\n".join(md) + "\n", encoding="utf-8", newline="\n")

    print(json.dumps({"native_before": len(before), "native_after": len(after), "patched_methods": len(patches), "files_after": len(count_after), "sp_line": sp_change["line"], "jni_modified": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
