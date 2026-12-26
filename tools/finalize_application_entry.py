from __future__ import annotations

import hashlib
import os
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


APKTOOL_OUT = Path(os.environ.get("LANZOOM_APKTOOL_OUT", "apktool_out"))
STUB = APKTOOL_OUT / "smali/com/stub/StubApp.smali"
MANIFEST = APKTOOL_OUT / "AndroidManifest.xml"
REPORT_DIR = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
BACKUP = REPORT_DIR / "business_patch_backup" / "final_entry"
OUTPUT = REPORT_DIR / "final_entry_audit.json"

OLD_APP_NAME = "android.app.Application"
NEW_APP_NAME = "com.zstime.lanzoom3.base.App"
OLD_ATTR = f'android:name="{OLD_APP_NAME}"'
NEW_ATTR = f'android:name="{NEW_APP_NAME}"'
EXPECTED_COUNTS = {"smali": 4876, "smali_classes2": 5332}

# UTF-8 without BOM and LF line endings. Exactly six public methods.
STUB_TEXT = """.class public Lcom/stub/StubApp;
.super Landroid/app/Application;

.method public constructor <init>()V
    .locals 0

    invoke-direct {p0}, Landroid/app/Application;-><init>()V
    return-void
.end method

.method public static mark()V
    .locals 0

    return-void
.end method

.method public static interface11(I)V
    .locals 0

    return-void
.end method

.method public static getOrigApplicationContext(Landroid/content/Context;)Landroid/content/Context;
    .locals 0

    return-object p0
.end method

.method public static getString2(I)Ljava/lang/String;
    .locals 1

    const-string v0, ""
    return-object v0
.end method

.method public static getString2(Ljava/lang/String;)Ljava/lang/String;
    .locals 1

    const-string v0, ""
    return-object v0
.end method
"""

METHOD_DEF = re.compile(r"^\.method\s+.+?\s+([A-Za-z0-9_$<>]+\([^)]*\)\S+)\s*$", re.M)
METHOD_REF = re.compile(
    r"Lcom/stub/StubApp;->([A-Za-z0-9_$<>]+)(\([^)]*\)[^\s,]+)"
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    BACKUP.mkdir(parents=True, exist_ok=True)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    # Back up the exact pre-write bytes before touching either target.
    old_stub_bytes = STUB.read_bytes()
    old_manifest_bytes = MANIFEST.read_bytes()
    stub_backup = BACKUP / "StubApp.before_final.smali"
    manifest_backup = BACKUP / "AndroidManifest.before_final.xml"
    if not stub_backup.exists():
        stub_backup.write_bytes(old_stub_bytes)
    if not manifest_backup.exists():
        manifest_backup.write_bytes(old_manifest_bytes)
    original_stub_bytes = stub_backup.read_bytes()
    original_manifest_text = manifest_backup.read_bytes().decode("utf-8")
    assert original_manifest_text.count(OLD_ATTR) == 1
    assert original_manifest_text.count(NEW_ATTR) == 0

    stub_bytes = STUB_TEXT.encode("utf-8")
    STUB.write_bytes(stub_bytes)

    old_manifest_text = old_manifest_bytes.decode("utf-8")
    application_lines = [line for line in old_manifest_text.splitlines() if "<application " in line]
    assert len(application_lines) == 1
    if old_manifest_text.count(OLD_ATTR) == 1:
        assert application_lines[0].count(OLD_ATTR) == 1
        new_manifest_text = old_manifest_text.replace(OLD_ATTR, NEW_ATTR)
        assert new_manifest_text.replace(NEW_ATTR, OLD_ATTR) == old_manifest_text
        manifest_already_at_target = False
    else:
        assert OLD_ATTR not in old_manifest_text
        assert application_lines[0].count(NEW_ATTR) == 1
        new_manifest_text = old_manifest_text
        manifest_already_at_target = True
    new_manifest_bytes = new_manifest_text.encode("utf-8")
    MANIFEST.write_bytes(new_manifest_bytes)

    # Repair an accidentally nested classes2 tree only when the top-level tree is absent.
    nested = APKTOOL_OUT / "smali" / "smali_classes2"
    proper = APKTOOL_OUT / "smali_classes2"
    nested_present_before = nested.is_dir()
    moved_nested_tree = False
    if nested.is_dir():
        if proper.exists():
            raise RuntimeError("Both nested and top-level smali_classes2 exist; refusing to merge")
        nested.rename(proper)
        moved_nested_tree = True
    assert proper.is_dir()
    assert not nested.exists()

    counts = {}
    for root in EXPECTED_COUNTS:
        counts[root] = sum(1 for _ in (APKTOOL_OUT / root).rglob("*.smali"))
    assert counts == EXPECTED_COUNTS, counts

    # Validate the written class and extract its complete method list.
    final_stub_bytes = STUB.read_bytes()
    final_stub_text = final_stub_bytes.decode("utf-8")
    assert final_stub_text == STUB_TEXT
    assert not final_stub_bytes.startswith(b"\xef\xbb\xbf")
    lines = final_stub_text.splitlines()
    assert lines[:2] == [
        ".class public Lcom/stub/StubApp;",
        ".super Landroid/app/Application;",
    ]
    definitions = METHOD_DEF.findall(final_stub_text)
    expected = [
        "<init>()V",
        "mark()V",
        "interface11(I)V",
        "getOrigApplicationContext(Landroid/content/Context;)Landroid/content/Context;",
        "getString2(I)Ljava/lang/String;",
        "getString2(Ljava/lang/String;)Ljava/lang/String;",
    ]
    assert definitions == expected, definitions
    assert final_stub_text.count(".method ") == 6
    assert final_stub_text.count(".end method") == 6

    # Scan every smali method reference to StubApp under both class roots.
    refs = defaultdict(lambda: {"count": 0, "files": set(), "by_root": Counter(), "examples": []})
    for root in ("smali", "smali_classes2"):
        for path in sorted((APKTOOL_OUT / root).rglob("*.smali")):
            rel = path.relative_to(APKTOOL_OUT).as_posix()
            text = path.read_text(encoding="utf-8-sig")
            for lineno, line in enumerate(text.splitlines(), 1):
                for method_name, descriptor in METHOD_REF.findall(line):
                    signature = method_name + descriptor
                    entry = refs[signature]
                    entry["count"] += 1
                    entry["files"].add(rel)
                    entry["by_root"][root] += 1
                    if len(entry["examples"]) < 5:
                        entry["examples"].append(
                            {"path": rel, "line": lineno, "text": line.strip()}
                        )

    defined_set = set(definitions)
    references = {}
    for signature, entry in sorted(
        refs.items(), key=lambda item: (-item[1]["count"], item[0])
    ):
        references[signature] = {
            "count": entry["count"],
            "file_count": len(entry["files"]),
            "by_root": dict(entry["by_root"]),
            "resolves_to_new_stub": signature in defined_set,
            "examples": entry["examples"],
        }
    unresolved = {
        signature: entry["count"]
        for signature, entry in references.items()
        if not entry["resolves_to_new_stub"]
    }
    total_refs = sum(entry["count"] for entry in references.values())
    unresolved_count = sum(unresolved.values())

    # Decode raw bytes so CRLF is neither normalized nor rewritten.
    final_manifest_text = MANIFEST.read_bytes().decode("utf-8")
    app_line_no = next(
        i
        for i, line in enumerate(final_manifest_text.splitlines(), 1)
        if "<application " in line
    )
    app_line = final_manifest_text.splitlines()[app_line_no - 1]
    names = re.findall(r'android:name="([^"]+)"', app_line)
    assert names == [NEW_APP_NAME], names
    assert NEW_ATTR in app_line
    assert OLD_ATTR not in final_manifest_text
    assert final_manifest_text == new_manifest_text
    assert final_manifest_text == original_manifest_text.replace(OLD_ATTR, NEW_ATTR)

    report = {
        "rebuilt": False,
        "stub_app": {
            "path": str(STUB),
            "superclass": "android.app.Application",
            "public_methods": definitions,
            "method_count": len(definitions),
            "bytes": len(final_stub_bytes),
            "has_utf8_bom": False,
            "sha256": sha256(final_stub_bytes),
            "before_sha256": sha256(original_stub_bytes),
            "before_backup": str(stub_backup),
        },
        "manifest": {
            "path": str(MANIFEST),
            "application_line": app_line_no,
            "application_name": NEW_APP_NAME,
            "previous_application_name": OLD_APP_NAME,
            "only_application_name_changed": True,
            "sha256": sha256(new_manifest_bytes),
            "before_sha256": sha256(manifest_backup.read_bytes()),
            "before_backup": str(manifest_backup),
        },
        "smali_file_counts": counts,
        "nested_smali_classes2_present_before": nested_present_before,
        "moved_nested_tree": moved_nested_tree,
        "stub_method_references": references,
        "stub_reference_occurrences": total_refs,
        "unresolved_method_references": unresolved,
        "unresolved_reference_occurrences": unresolved_count,
        "all_stub_method_references_resolve": unresolved_count == 0,
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
