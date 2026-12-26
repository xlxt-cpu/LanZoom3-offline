from __future__ import annotations

import hashlib
import os
import json
import shutil
from datetime import datetime
from pathlib import Path


REPORT_DIR = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
APKTOOL_OUT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
BACKUP_DIR = REPORT_DIR / "business_patch_backup"
AUDIT_JSON = REPORT_DIR / "business_patches_applied.json"

PATCHES = [
    {
        "id": "getGuide-default-true",
        "relative_path": Path("smali/com/zstime/lanzoom3/common/SPCommon.smali"),
        "method": ".method public getGuide()Z",
        "old": "    const/4 v2, 0x0",
        "new": "    const/4 v2, 0x1",
        "expected_new_line": 243,
    },
    {
        "id": "getUserMid-default-10001",
        "relative_path": Path("smali/com/zstime/lanzoom3/common/SPCommon.smali"),
        "method": ".method public getUserMid()Ljava/lang/Long;",
        "old": "    const-wide/16 v2, -0x1",
        "new": "    const-wide/16 v2, 0x2711",
        "expected_new_line": 541,
    },
    {
        "id": "splash-target-S2MainActivity",
        "relative_path": Path("smali/com/zstime/lanzoom3/common/view/SplashActivity.smali"),
        "method": ".method private startActivity()V",
        "old": "    const-class v1, Lcom/zstime/lanzoom3/common/view/main/activity/ConnectWatchActivity;",
        "new": "    const-class v1, Lcom/zstime/lanzoom3/S2/S2MainActivity;",
        "expected_new_line": 385,
    },
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def patch_one(file_state: dict[Path, dict], patch: dict) -> dict:
    path = APKTOOL_OUT / patch["relative_path"]
    if path not in file_state:
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            raise RuntimeError(f"Unexpected UTF-8 BOM, refusing to silently strip it: {path}")
        if b"\r\n" in raw:
            newline = "\r\n"
        elif b"\n" in raw:
            newline = "\n"
        else:
            raise RuntimeError(f"No line ending detected: {path}")
        text = raw.decode("utf-8")
        file_state[path] = {
            "raw": raw,
            "lines": text.split(newline),
            "newline": newline,
            "patches": [],
        }

    state = file_state[path]
    lines = state["lines"]
    method_starts = [i for i, line in enumerate(lines) if line.strip() == patch["method"]]
    if len(method_starts) != 1:
        raise RuntimeError(f"{patch['method']}: expected one method, got {len(method_starts)}")
    start = method_starts[0]
    end_candidates = [i for i in range(start + 1, len(lines)) if lines[i].strip() == ".end method"]
    if not end_candidates:
        raise RuntimeError(f"{patch['method']}: missing .end method")
    end = end_candidates[0]

    old_hits = [i for i in range(start, end) if lines[i] == patch["old"]]
    new_hits = [i for i in range(start, end) if lines[i] == patch["new"]]
    if len(old_hits) == 1:
        index = old_hits[0]
        lines[index] = patch["new"]
        status = "patched"
    elif not old_hits and new_hits:
        # startActivity() already contains other references to S2MainActivity,
        # so idempotency is keyed on the old target line being absent.
        status = "already_patched"
        index = new_hits[0] if patch["expected_new_line"] - 1 not in new_hits else patch["expected_new_line"] - 1
    else:
        raise RuntimeError(
            f"{patch['id']}: expected exactly one old line or an existing new line, old={len(old_hits)}, new={len(new_hits)}"
        )

    line_number = index + 1
    if line_number != patch["expected_new_line"]:
        raise RuntimeError(
            f"{patch['id']}: expected line {patch['expected_new_line']}, got {line_number}"
        )
    state["patches"].append(
        {
            "id": patch["id"],
            "method": patch["method"],
            "line": line_number,
            "old": patch["old"].strip(),
            "new": patch["new"].strip(),
            "status": status,
        }
    )
    return {"id": patch["id"], "status": status, "line": line_number}


def main() -> None:
    file_state: dict[Path, dict] = {}
    outcomes = [patch_one(file_state, patch) for patch in PATCHES]
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    records = []
    for path, state in file_state.items():
        before = state["raw"]
        after = state["newline"].join(state["lines"]).encode("utf-8")
        changed = before != after
        backup_path = BACKUP_DIR / path.relative_to(APKTOOL_OUT)
        if changed:
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            if not backup_path.exists():
                shutil.copy2(path, backup_path)
                if backup_path.read_bytes() != before:
                    raise RuntimeError(f"Backup verification failed: {backup_path}")
            path.write_bytes(after)
            if path.read_bytes() != after:
                raise RuntimeError(f"Post-write verification failed: {path}")
        records.append(
            {
                "path": str(path),
                "backup": str(backup_path) if backup_path.exists() else None,
                "sha256_before": sha256(before),
                "sha256_after": sha256(after),
                "changed": changed,
                "patches": state["patches"],
            }
        )

    report = {"timestamp": now, "apktool_out": str(APKTOOL_OUT), "files": records}
    AUDIT_JSON.parent.mkdir(parents=True, exist_ok=True)
    AUDIT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for outcome in outcomes:
        print(f"{outcome['status']}: {outcome['id']} at line {outcome['line']}")
    for record in records:
        print(f"{record['path']} changed={record['changed']} sha256={record['sha256_after']}")
    print(f"audit: {AUDIT_JSON}")


if __name__ == "__main__":
    main()
