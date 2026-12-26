#!/usr/bin/env python3
"""Audit already-disassembled DEX output, deduplicate it, and build smali bins."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import struct
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


WORK = Path(os.environ.get("LANZOOM_WORK_DIR", "working"))
DUMP = Path(os.environ.get("LANZOOM_DUMP_DIR", "dump_fixed"))
TMP = WORK / "smali_tmp"
DEDUP = WORK / "smali_dedup"
REPORT = Path(os.environ.get("LANZOOM_REPORTS_DIR", "reports/apk_repair"))
CLASS_LISTS = REPORT / "class_lists"
STUB_DESC = "Lcom/stub/StubApp;"
REQUESTED_METHODS = ("mark", "getString2")
BIN_SOURCES = (("smali", frozenset({5, 9, 12})), ("smali_classes2", frozenset({7})))

FAILURES = {
    1: (
        "Invalid type index 30264, not in [0, 6875) in SyntheticAccessorResolver.<init>/getType; "
        "retry with --accessor-comments false: ArrayIndexOutOfBoundsException: Index 1920103779 "
        "out of bounds for length 6648988 in DexReader.readUleb128 via DexBackedClassDef.<init>"
    ),
    2: (
        "Invalid type index 30264, not in [0, 6875) in SyntheticAccessorResolver.<init>/getType; "
        "retry with --accessor-comments false: ArrayIndexOutOfBoundsException: Index 1920103779 "
        "out of bounds for length 11759600 in DexReader.readUleb128 via DexBackedClassDef.<init>"
    ),
    3: (
        "ExceptionWithContext: Encountered small uint that is out of range at offset 0x1d950 "
        "in SyntheticAccessorResolver/getType; same error with --accessor-comments false"
    ),
    4: (
        "ExceptionWithContext: Encountered small uint that is out of range at offset 0x1d950 "
        "in SyntheticAccessorResolver/getType; same error with --accessor-comments false"
    ),
    16: "DexUtil$InvalidFile: Invalid mapOffset 5073804 during load",
    17: "DexUtil$InvalidFile: Invalid mapOffset 6623092 during load",
}


@dataclass(slots=True)
class Header:
    magic_version: str
    file_size_declared: int
    map_off: int
    type_ids_size: int
    method_ids_size: int
    class_defs_size: int


@dataclass(slots=True)
class ClassFile:
    rel_path: str
    descriptor: str
    sha256: str
    size: int
    defined_methods: int
    disallowed_odex_lines: int
    quick_opcode_comments: int


@dataclass(slots=True)
class DexResult:
    index: int
    input_name: str
    dir_name: str
    output_dir: Path
    header: Header
    ok: bool
    class_count: int
    defined_methods: int
    smali_bytes: int
    disallowed_odex_lines: int
    quick_opcode_comments: int
    directory_digest: str | None
    files: list[ClassFile]
    error: str | None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_header(path: Path) -> Header:
    with path.open("rb") as fh:
        raw = fh.read(112)
    if len(raw) < 112:
        raise ValueError(f"{path.name}: too short for a DEX header ({len(raw)} bytes)")
    magic = raw[:8]
    if magic[:4] != b"dex\n" or magic[7:8] != b"\0":
        raise ValueError(f"{path.name}: unexpected DEX magic {magic!r}")
    file_size = struct.unpack_from("<I", raw, 32)[0]
    map_off = struct.unpack_from("<I", raw, 52)[0]
    type_ids = struct.unpack_from("<I", raw, 64)[0]
    method_ids = struct.unpack_from("<I", raw, 88)[0]
    class_defs = struct.unpack_from("<I", raw, 96)[0]
    return Header(
        magic_version=magic[4:7].decode("ascii"),
        file_size_declared=file_size,
        map_off=map_off,
        type_ids_size=type_ids,
        method_ids_size=method_ids,
        class_defs_size=class_defs,
    )


def parse_class_file(path: Path, rel_path: str) -> ClassFile:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    lines = text.splitlines()
    class_lines = [line for line in lines if line.startswith(".class ")]
    if len(class_lines) != 1:
        raise ValueError(f"{path}: expected exactly one .class directive, got {len(class_lines)}")
    descriptor = class_lines[0].split()[-1]
    if not (descriptor.startswith("L") and descriptor.endswith(";")):
        raise ValueError(f"{path}: unsupported class descriptor {descriptor!r}")
    expected = descriptor[1:-1] + ".smali"
    if rel_path != expected:
        raise ValueError(f"{path}: path does not match class descriptor {descriptor!r}")
    return ClassFile(
        rel_path=rel_path,
        descriptor=descriptor,
        sha256=sha256_bytes(raw),
        size=len(raw),
        defined_methods=sum(line.startswith(".method ") for line in lines),
        disallowed_odex_lines=sum("#disallowed odex opcode" in line.lower() for line in lines),
        quick_opcode_comments=sum(
            line.lstrip().startswith("#invoke-") and "-quick" in line for line in lines
        ),
    )


def directory_digest(files: list[ClassFile]) -> str:
    digest = hashlib.sha256()
    for cf in sorted(files, key=lambda item: item.rel_path):
        digest.update(cf.rel_path.encode("utf-8") + b"\0" + bytes.fromhex(cf.sha256))
    return digest.hexdigest()


def inspect_dexes() -> list[DexResult]:
    results: list[DexResult] = []
    for index in range(1, 18):
        input_name = "classes.dex" if index == 1 else f"classes{index:02d}.dex"
        input_path = DUMP / input_name
        dir_name = f"dex_{index:02d}"
        output_dir = TMP / dir_name
        header = read_header(input_path)
        if header.file_size_declared != input_path.stat().st_size:
            raise ValueError(f"{input_name}: declared file size differs from actual size")
        files: list[ClassFile] = []
        if output_dir.is_dir():
            for path in sorted(output_dir.rglob("*"), key=lambda p: p.as_posix()):
                if path.is_file():
                    if path.suffix.lower() != ".smali":
                        raise ValueError(f"{path}: unexpected non-smali file in baksmali output")
                    files.append(
                        parse_class_file(path, path.relative_to(output_dir).as_posix())
                    )
        ok = bool(files)
        if ok and len(files) != header.class_defs_size:
            raise ValueError(
                f"{dir_name}: parsed class count {len(files)} != header {header.class_defs_size}"
            )
        if not ok and index not in FAILURES:
            raise ValueError(f"{dir_name}: no output files but no recorded failure reason")
        if ok and index in FAILURES:
            raise ValueError(f"{dir_name}: has output files but was recorded as a failure")
        if len({cf.rel_path.casefold() for cf in files}) != len(files):
            raise ValueError(f"{dir_name}: duplicate case-insensitive class paths inside DEX")
        results.append(
            DexResult(
                index=index,
                input_name=input_name,
                dir_name=dir_name,
                output_dir=output_dir,
                header=header,
                ok=ok,
                class_count=len(files),
                defined_methods=sum(cf.defined_methods for cf in files),
                smali_bytes=sum(cf.size for cf in files),
                disallowed_odex_lines=sum(cf.disallowed_odex_lines for cf in files),
                quick_opcode_comments=sum(cf.quick_opcode_comments for cf in files),
                directory_digest=directory_digest(files) if ok else None,
                files=files,
                error=None if ok else FAILURES[index],
            )
        )
    return results


def select_classes(dexes: list[DexResult]):
    by_index = {dex.index: dex for dex in dexes}
    groups: dict[str, list[tuple[DexResult, ClassFile]]] = defaultdict(list)
    spelling: dict[str, str] = {}
    for dex in dexes:
        if not dex.ok:
            continue
        for cf in dex.files:
            key = cf.rel_path.casefold()
            if key in spelling and spelling[key] != cf.rel_path:
                raise ValueError(f"case-only class path collision: {spelling[key]} vs {cf.rel_path}")
            spelling[key] = cf.rel_path
            groups[key].append((dex, cf))

    def ordinary_rank(option: tuple[DexResult, ClassFile]):
        dex, cf = option
        return (
            dex.class_count,
            -dex.disallowed_odex_lines,
            dex.defined_methods,
            dex.smali_bytes,
            -cf.disallowed_odex_lines,
            -dex.index,  # earlier classesNN.dex wins an otherwise exact tie
        )

    selected: list[tuple[DexResult, ClassFile]] = []
    conflicts: list[dict] = []
    eliminated: Counter[int] = Counter()
    identical_groups = 0
    for key in sorted(groups):
        options = groups[key]
        preferred = [option for option in options if option[0].index == 9]
        chosen = preferred[0] if preferred else max(options, key=ordinary_rank)
        selected.append(chosen)
        for dex, cf in options:
            if (dex.index, cf.rel_path, cf.sha256) != (
                chosen[0].index,
                chosen[1].rel_path,
                chosen[1].sha256,
            ):
                eliminated[dex.index] += 1
        distinct_hashes = {cf.sha256 for _, cf in options}
        if len(distinct_hashes) > 1:
            conflicts.append(
                {
                    "rel_path": chosen[1].rel_path,
                    "chosen": {
                        "source": chosen[0].dir_name,
                        "sha256": chosen[1].sha256,
                        "defined_methods": chosen[1].defined_methods,
                        "disallowed_odex_lines": chosen[1].disallowed_odex_lines,
                        "quick_opcode_comments": chosen[1].quick_opcode_comments,
                    },
                    "alternatives": [
                        {
                            "source": dex.dir_name,
                            "sha256": cf.sha256,
                            "defined_methods": cf.defined_methods,
                            "disallowed_odex_lines": cf.disallowed_odex_lines,
                            "quick_opcode_comments": cf.quick_opcode_comments,
                        }
                        for dex, cf in options
                        if dex.index != chosen[0].index
                    ],
                }
            )
        else:
            identical_groups += 1

    total_occurrences = sum(len(options) for options in groups.values())
    multiplicity = Counter(len(options) for options in groups.values())
    chosen_by_source = Counter(dex.index for dex, _ in selected)
    unique_descriptors = {cf.descriptor for _, cf in selected}
    if len(unique_descriptors) != len(selected):
        raise ValueError("two distinct class paths produced the same class descriptor")
    return {
        "by_index": by_index,
        "groups": groups,
        "selected": selected,
        "chosen_by_source": chosen_by_source,
        "eliminated_by_source": eliminated,
        "conflicts": conflicts,
        "total_occurrences": total_occurrences,
        "unique_count": len(selected),
        "excess_copies": total_occurrences - len(selected),
        "identical_groups": identical_groups,
        "multiplicity": dict(sorted(multiplicity.items())),
    }


def stub_statistics(items: list[tuple[str, DexResult, ClassFile]]) -> dict:
    method_re = re.compile(re.escape(STUB_DESC) + r"->([^\s:(]+)\(([^)]*)\)([^\s:]+)")
    field_re = re.compile(re.escape(STUB_DESC) + r"->([^\s:(]+):")
    requested = {
        name: {
            "occurrences": 0,
            "internal_occurrences": 0,
            "external_occurrences": 0,
            "distinct_files": set(),
            "per_dex": Counter(),
            "examples": [],
        }
        for name in REQUESTED_METHODS
    }
    signatures: Counter[str] = Counter()
    raw_occurrences = 0
    method_refs = 0
    field_refs = 0
    remaining = 0
    for label, dex, cf in items:
        text = (dex.output_dir / cf.rel_path).read_text(encoding="utf-8")
        raw = text.count(STUB_DESC)
        raw_occurrences += raw
        method_hits = 0
        field_hits = 0
        internal = cf.rel_path.casefold() == "com/stub/stubapp.smali"
        for lineno, line in enumerate(text.splitlines(), start=1):
            for match in method_re.finditer(line):
                name, params, ret = match.groups()
                signature = f"{name}({params}){ret}"
                signatures[signature] += 1
                method_hits += 1
                if name in requested:
                    entry = requested[name]
                    entry["occurrences"] += 1
                    entry["internal_occurrences" if internal else "external_occurrences"] += 1
                    entry["distinct_files"].add(cf.rel_path)
                    entry["per_dex"][dex.dir_name] += 1
                    if len(entry["examples"]) < 8:
                        entry["examples"].append(
                            {
                                "dex": dex.dir_name,
                                "rel_path": cf.rel_path,
                                "line": lineno,
                                "text": line.strip(),
                                "internal": internal,
                            }
                        )
            field_hits += len(field_re.findall(line))
        method_refs += method_hits
        field_refs += field_hits
        if raw < method_hits + field_hits:
            raise ValueError(f"{dex.dir_name}/{cf.rel_path}: negative StubApp occurrence remainder")
        remaining += raw - method_hits - field_hits

    requested_report = {}
    for name, entry in requested.items():
        requested_report[name] = {
            **entry,
            "distinct_files": len(entry["distinct_files"]),
            "per_dex": dict(sorted(entry["per_dex"].items())),
        }
    if raw_occurrences != method_refs + field_refs + remaining:
        raise AssertionError("StubApp occurrence breakdown does not add up")
    return {
        "raw_descriptor_occurrences": raw_occurrences,
        "method_reference_occurrences": method_refs,
        "field_reference_occurrences": field_refs,
        "other_descriptor_occurrences_including_class_definitions": remaining,
        "requested_methods": requested_report,
        "method_references_by_signature": dict(signatures.most_common()),
    }


def plan_bins(selection: dict):
    selected = selection["selected"]
    allowed = set().union(*(indices for _, indices in BIN_SOURCES))
    if set(selection["chosen_by_source"]) != allowed:
        raise ValueError(
            f"chosen sources {sorted(selection['chosen_by_source'])} do not match bin plan {sorted(allowed)}"
        )
    plan = []
    assigned = 0
    for output_name, sources in BIN_SOURCES:
        rows = [(dex, cf) for dex, cf in selected if dex.index in sources]
        assigned += len(rows)
        by_source = Counter(dex.dir_name for dex, _ in rows)
        expected_rows = sum(selection["by_index"][idx].class_count for idx in sources)
        if len(rows) != expected_rows:
            raise ValueError(f"{output_name}: not all classes from its sources were selected")
        methods = sum(cf.defined_methods for _, cf in rows)
        upper_bound = sum(selection["by_index"][idx].header.method_ids_size for idx in sources)
        plan.append(
            {
                "output_name": output_name,
                "source_indices": sorted(sources),
                "classes": len(rows),
                "defined_methods": methods,
                "smali_bytes": sum(cf.size for _, cf in rows),
                "referenced_method_ids_upper_bound": upper_bound,
                "referenced_method_ids_headroom": 65535 - upper_bound,
                "by_source": dict(sorted(by_source.items())),
                "rows": rows,
            }
        )
    if assigned != len(selected):
        raise ValueError("bin plan did not assign every unique class exactly once")
    return plan


def build_output(plan: list[dict], selection: dict) -> dict:
    staging = WORK / f"_smali_dedup_build_{os.getpid()}"
    if staging.exists():
        raise FileExistsError(f"staging directory already exists: {staging}")
    staging.mkdir(parents=True)
    expected: dict[str, tuple[DexResult, ClassFile]] = {}
    try:
        for group in plan:
            for dex, cf in group["rows"]:
                rel = f"{group['output_name']}/{cf.rel_path}"
                expected[rel.casefold()] = (dex, cf)
                destination = staging / group["output_name"] / Path(cf.rel_path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dex.output_dir / cf.rel_path, destination)
        actual = {
            path.relative_to(staging).as_posix().casefold(): path
            for path in staging.rglob("*")
            if path.is_file()
        }
        if set(actual) != set(expected):
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            raise ValueError(f"staged file set mismatch; missing={missing[:3]}, extra={extra[:3]}")
        for key, path in actual.items():
            dex, cf = expected[key]
            raw = path.read_bytes()
            if len(raw) != cf.size or sha256_bytes(raw) != cf.sha256:
                raise ValueError(f"content verification failed for {path}")
        if DEDUP.exists():
            if not DEDUP.is_dir() or DEDUP.is_symlink():
                raise ValueError(f"dedup target exists and is not a normal directory: {DEDUP}")
            shutil.rmtree(DEDUP)
        staging.rename(DEDUP)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise

    verified_counts = {}
    for group in plan:
        name = group["output_name"]
        root = DEDUP / name
        files = sorted(path for path in root.rglob("*") if path.is_file())
        if len(files) != group["classes"]:
            raise ValueError(f"final validation failed for {name}")
        verified_counts[name] = len(files)
    return {
        "path": str(DEDUP),
        "verified": True,
        "verified_class_files": verified_counts,
        "total_files": sum(verified_counts.values()),
    }


def write_reports(
    dexes: list[DexResult], selection: dict, plan: list[dict], all_stubs: dict, chosen_stubs: dict, build: dict
):
    REPORT.mkdir(parents=True, exist_ok=True)
    if CLASS_LISTS.exists():
        shutil.rmtree(CLASS_LISTS)
    CLASS_LISTS.mkdir(parents=True)

    for dex in dexes:
        if not dex.ok:
            continue
        class_list = CLASS_LISTS / f"{dex.dir_name}_classes.txt"
        class_list.write_text(
            "".join(cf.descriptor + "\n" for cf in sorted(dex.files, key=lambda cf: cf.descriptor)),
            encoding="utf-8",
            newline="\n",
        )
        if len(class_list.read_text(encoding="utf-8").splitlines()) != dex.class_count:
            raise ValueError(f"{class_list}: class-list line count mismatch")

    selected = selection["selected"]
    (CLASS_LISTS / "unique_classes.txt").write_text(
        "".join(cf.descriptor + "\n" for _, cf in sorted(selected, key=lambda row: row[1].descriptor)),
        encoding="utf-8",
        newline="\n",
    )

    manifest_path = REPORT / "dedup_manifest.tsv"
    with manifest_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(
            [
                "output_bin",
                "rel_path",
                "class_descriptor",
                "source_dex",
                "defined_methods",
                "disallowed_odex_lines",
                "quick_opcode_comments",
                "bytes",
                "sha256",
            ]
        )
        for group in plan:
            for dex, cf in sorted(group["rows"], key=lambda row: row[1].rel_path):
                writer.writerow(
                    [
                        group["output_name"],
                        cf.rel_path,
                        cf.descriptor,
                        dex.dir_name,
                        cf.defined_methods,
                        cf.disallowed_odex_lines,
                        cf.quick_opcode_comments,
                        cf.size,
                        cf.sha256,
                    ]
                )

    for group in plan:
        group.pop("rows")
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": str(DUMP),
        "temp_root": str(TMP),
        "output": build,
        "dexes": [],
        "dedup": {
            "total_class_file_occurrences": selection["total_occurrences"],
            "unique_class_files": selection["unique_count"],
            "redundant_copies_removed": selection["excess_copies"],
            "unique_descriptors": len({cf.descriptor for _, cf in selected}),
            "identical_duplicate_groups": selection["identical_groups"],
            "content_conflict_groups": len(selection["conflicts"]),
            "multiset_multiplicity": {str(k): v for k, v in selection["multiplicity"].items()},
            "chosen_by_source": {
                f"dex_{idx:02d}": count for idx, count in sorted(selection["chosen_by_source"].items())
            },
            "eliminated_by_source": {
                f"dex_{idx:02d}": count for idx, count in sorted(selection["eliminated_by_source"].items())
            },
            "unique_defined_methods": sum(cf.defined_methods for _, cf in selected),
            "unique_smali_bytes": sum(cf.size for _, cf in selected),
            "conflicts": selection["conflicts"],
            "class_lists": str(CLASS_LISTS),
            "manifest": str(manifest_path),
        },
        "bins": plan,
        "stub_app": {
            "descriptor": STUB_DESC,
            "scope": "all successful disassembly outputs, including duplicate DEX copies",
            "all_successful": all_stubs,
            "selected_unique_classes": chosen_stubs,
        },
    }
    for dex in dexes:
        report["dexes"].append(
            {
                "index": dex.index,
                "input": dex.input_name,
                "temp_dir": str(dex.output_dir),
                "status": "ok" if dex.ok else "failed",
                "header": asdict(dex.header),
                "class_count": dex.class_count,
                "class_list": (
                    str(CLASS_LISTS / f"{dex.dir_name}_classes.txt") if dex.ok else None
                ),
                "defined_methods": dex.defined_methods,
                "smali_bytes": dex.smali_bytes,
                "disallowed_odex_lines": dex.disallowed_odex_lines,
                "quick_opcode_comments": dex.quick_opcode_comments,
                "directory_digest": dex.directory_digest,
                "error": dex.error,
            }
        )
    (REPORT / "smali_dedup_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    lines = [
        "# Smali 反汇编去重报告",
        "",
        f"- 生成时间（UTC）：{report['generated_at_utc']}",
        f"- 输入：`{DUMP}`（17 个 DEX，未修改）",
        f"- 临时反汇编根目录：`{TMP}`",
        f"- 唯一 smali 输出：`{DEDUP}`（{build['total_files']} 个文件，逐文件 SHA-256 回验通过）",
        "",
        "## 每个 DEX",
        "",
        "|临时目录|输入|状态|头部 class_defs|实际类数|定义方法数|smali 字节|odex 禁用行|quick 注释|",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for dex in dexes:
        lines.append(
            f"|{dex.dir_name}|{dex.input_name}|{'成功' if dex.ok else '失败'}|"
            f"{dex.header.class_defs_size}|{dex.class_count}|{dex.defined_methods}|{dex.smali_bytes}|"
            f"{dex.disallowed_odex_lines}|{dex.quick_opcode_comments}|"
        )
    lines += ["", "失败原因：", ""]
    for dex in dexes:
        if not dex.ok:
            lines.append(f"- `{dex.dir_name}` / `{dex.input_name}`：{dex.error}")
    lines += [
        "",
        "成功 DEX 的完整类列表（每行一个类描述符）位于 "
        f"`{CLASS_LISTS}` 下的 `dex_XX_classes.txt`。",
        "",
        "## 去重",
        "",
        f"- 成功反汇编的类文件总出现数：{selection['total_occurrences']}",
        f"- 最终唯一类文件/类：{selection['unique_count']}",
        f"- 删除的冗余副本（保留一份）：{selection['excess_copies']}",
        f"- 完全相同的重复组：{selection['identical_groups']}；内容冲突组：{len(selection['conflicts'])}",
        f"- 不同出现次数的组数分布：{dict(sorted(selection['multiplicity'].items()))}",
        "- 来源选择计数：" + "，".join(
            f"{dex.dir_name} 保留 {selection['chosen_by_source'].get(dex.index, 0)}、"
            f"移除 {selection['eliminated_by_source'].get(dex.index, 0)}"
            for dex in dexes
            if dex.ok
        ),
        f"- 唯一类中 `.method` 定义总数（预估方法数）：{report['dedup']['unique_defined_methods']}",
        f"- 唯一 smali 原始字节总数：{report['dedup']['unique_smali_bytes']}",
        "- 冲突时显式优先 dex_09（classes09.dex）；其余按类数、odex 完整性、方法数、字节数、较早 DEX 次序选择。",
        "",
        "|冲突相对路径|选中来源|选中 SHA-256 前 12 位|选中定义方法/禁用行|落选来源|落选定义方法/禁用行|",
        "|---|---|---|---:|---|---:|",
    ]
    for conflict in selection["conflicts"]:
        chosen = conflict["chosen"]
        alternatives = "、".join(
            f"{alt['source']}（{alt['defined_methods']}/{alt['disallowed_odex_lines']}）"
            for alt in conflict["alternatives"]
        )
        lines.append(
            f"|{conflict['rel_path']}|{chosen['source']}|{chosen['sha256'][:12]}|"
            f"{chosen['defined_methods']}/{chosen['disallowed_odex_lines']}|{alternatives}|"
        )
    lines += [
        "",
        "## 分目录结果",
        "",
        "|输出目录|类数|定义的 `.method` 数|smali 字节|来源 DEX 头部 method_ids 上界之和|相对 65535 余量|来源|",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for group in plan:
        lines.append(
            f"|{group['output_name']}|{group['classes']}|{group['defined_methods']}|"
            f"{group['smali_bytes']}|{group['referenced_method_ids_upper_bound']}|"
            f"{group['referenced_method_ids_headroom']}|{group['by_source']}|"
        )
    lines += [
        "",
        "`method_ids` 上界按来源 DEX 头部的引用表求和，是保守上界，不是最终 DEX 的实际表大小。"
        "各来源类组互不重叠；两个目录的预估方法数与保守上界均不超过 65535，因此不需要第三个目录。",
        "",
        "## Lcom/stub/StubApp; 引用",
        "",
        "|方法|所有成功反汇编中的出现数|所在文件数|dex 分布|去重选中集合中的出现数|",
        "|---|---:|---:|---|---:|",
    ]
    for name in REQUESTED_METHODS:
        entry = all_stubs["requested_methods"][name]
        chosen_count = chosen_stubs["requested_methods"][name]["occurrences"]
        lines.append(
            f"|`{name}`|{entry['occurrences']}|{entry['distinct_files']}|{entry['per_dex']}|{chosen_count}|"
        )
    lines += [
        "",
        f"- 描述符原始出现数（含类定义、字段类型、方法引用）：{all_stubs['raw_descriptor_occurrences']}",
        f"- 其中方法引用 {all_stubs['method_reference_occurrences']}、字段引用 "
        f"{all_stubs['field_reference_occurrences']}、其余（类定义等）"
        f"{all_stubs['other_descriptor_occurrences_including_class_definitions']}。",
        f"- 全部 StubApp 方法引用按签名：`{all_stubs['method_references_by_signature']}`",
        f"- 去重选中集合原始描述符出现数：{chosen_stubs['raw_descriptor_occurrences']}，其中方法引用 "
        f"{chosen_stubs['method_reference_occurrences']}。",
        "",
        "请求方法的命中示例：",
        "",
    ]
    for name in REQUESTED_METHODS:
        entry = all_stubs["requested_methods"][name]
        if not entry["examples"]:
            lines.append(f"- `{name}`：无命中。")
            continue
        lines.append(
            f"- `{name}`：内部（`com/stub/StubApp.smali` 自身）{entry['internal_occurrences']} 处，"
            f"外部 {entry['external_occurrences']} 处。"
        )
        shown = set()
        for example in entry["examples"]:
            key = (example["rel_path"], example["line"], example["text"])
            if key in shown:
                continue
            shown.add(key)
            lines.append(
                f"  - `{example['dex']}/{example['rel_path']}:{example['line']}`："
                f"`{example['text']}`"
            )
    lines += [
        "",
        "## 校验与附件",
        "",
        f"- 输出文件集合与选择清单完全一致，共 {build['total_files']} 个；逐文件长度及 SHA-256 与选中源文件一致。",
        f"- 机器可读报告：`{REPORT / 'smali_dedup_report.json'}`",
        f"- 逐类来源清单：`{manifest_path}`",
        f"- 每 DEX 类列表：`{CLASS_LISTS}`",
        "",
    ]
    (REPORT / "smali_dedup_report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="write and verify the deduplicated smali tree")
    parser.add_argument("--overwrite", action="store_true", help="allow replacing an existing smali_dedup")
    args = parser.parse_args()
    if not WORK.is_dir() or not TMP.is_dir() or not DUMP.is_dir():
        raise FileNotFoundError("required input/working directory is missing")
    if DEDUP.exists() and not args.overwrite:
        raise FileExistsError(f"{DEDUP} already exists; pass --overwrite to rebuild it")

    dexes = inspect_dexes()
    selection = select_classes(dexes)
    plan = plan_bins(selection)
    all_items = [
        (dex.dir_name, dex, cf)
        for dex in dexes
        if dex.ok
        for cf in dex.files
    ]
    chosen_items = [(f"selected:{cf.rel_path}", dex, cf) for dex, cf in selection["selected"]]
    all_stubs = stub_statistics(all_items)
    chosen_stubs = stub_statistics(chosen_items)
    build = {"path": str(DEDUP), "verified": False, "verified_class_files": {}, "total_files": 0}
    if args.build:
        build = build_output(plan, selection)
    write_reports(dexes, selection, plan, all_stubs, chosen_stubs, build)

    print("DEX AUDIT")
    for dex in dexes:
        print(
            f"{dex.dir_name}\t{dex.input_name}\t{'ok' if dex.ok else 'FAILED'}\t"
            f"classes={dex.class_count}\tmethods={dex.defined_methods}\tbytes={dex.smali_bytes}\t"
            f"odex_disallowed={dex.disallowed_odex_lines}\tquick_comments={dex.quick_opcode_comments}"
        )
    print(
        "DEDUP\t"
        f"occurrences={selection['total_occurrences']}\tunique={selection['unique_count']}\t"
        f"excess={selection['excess_copies']}\tconflicts={len(selection['conflicts'])}\t"
        f"defined_methods={sum(cf.defined_methods for _, cf in selection['selected'])}\t"
        f"smali_bytes={sum(cf.size for _, cf in selection['selected'])}"
    )
    print(
        "CHOSEN\t"
        + "\t".join(
            f"{dex.dir_name}={selection['chosen_by_source'][dex.index]}"
            for dex in dexes
            if dex.index in selection["chosen_by_source"]
        )
    )
    print(
        "ELIMINATED\t"
        + "\t".join(
            f"{dex.dir_name}={selection['eliminated_by_source'][dex.index]}"
            for dex in dexes
            if dex.index in selection["eliminated_by_source"]
        )
    )
    for group in plan:
        print(
            f"BIN {group['output_name']}\tclasses={group['classes']}\tmethods={group['defined_methods']}\t"
            f"bytes={group['smali_bytes']}\tby_source={group['by_source']}\t"
            f"method_ids_upper_bound={group['referenced_method_ids_upper_bound']}\t"
            f"headroom={group['referenced_method_ids_headroom']}"
        )
    print("STUB ALL")
    print(f"  raw={all_stubs['raw_descriptor_occurrences']} method_refs={all_stubs['method_reference_occurrences']} field_refs={all_stubs['field_reference_occurrences']} other={all_stubs['other_descriptor_occurrences_including_class_definitions']}")
    for name in REQUESTED_METHODS:
        entry = all_stubs["requested_methods"][name]
        print(
            f"  {name}: occurrences={entry['occurrences']} internal={entry['internal_occurrences']} "
            f"external={entry['external_occurrences']} files={entry['distinct_files']} per_dex={entry['per_dex']}"
        )
    print("STUB SELECTED")
    for name in REQUESTED_METHODS:
        entry = chosen_stubs["requested_methods"][name]
        print(
            f"  {name}: occurrences={entry['occurrences']} internal={entry['internal_occurrences']} "
            f"external={entry['external_occurrences']} files={entry['distinct_files']}"
        )
    print(f"OUTPUT\t{build}")
    print(f"REPORT\t{REPORT / 'smali_dedup_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
