#!/usr/bin/env python3
"""Offline only. Inspect one explicit delivery without creating jobs or persistent state."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import subprocess
from pathlib import Path

import prepare_drafts as drafts
import project as pr


def check_platform(label, package):
    """Share the platform adapter's local rules without creating handoff files."""
    if label == "X":
        # build_package has checked the text budget. No conversion, login or API call.
        return
    tool = Path(__file__).resolve().with_name("intake_rules.mjs")
    result = subprocess.run(
        ["node", str(tool), drafts.SLOTS[label][0]],
        input=json.dumps(package, ensure_ascii=False).encode(),
        env={"PATH": os.environ["PATH"], "LANG": "en_US.UTF-8"},
        capture_output=True, timeout=60,
    )
    if result.returncode or not result.stdout:
        raise ValueError("需要可用的 Node.js 18+ 和同版离线平台校验模块")
    report = json.loads(result.stdout)
    if report.get("valid") is not True:
        raise ValueError("平台校验未通过，" + "，".join(report["errors"]))


def check(work, labels=None):
    selected = list(drafts.SLOTS if labels is None else dict.fromkeys(labels))
    if not selected or set(selected) - drafts.SLOTS.keys():
        raise ValueError("只可选抖音、视频号、B站、YouTube 或 X")
    work = pr.safe_work(work)
    manifest, fields, settings, done = drafts.inputs(work, inspect=False)
    results = {}
    for label in selected:
        _, aspect, slots = drafts.SLOTS[label]
        try:
            if label in done:
                raise ValueError("本平台已登记发布，不重复准备")
            options = settings.get(label, {})
            package = drafts.build_package(work, manifest, fields, label, options)
            check_platform(label, package)
            results[label] = {
                "status": "LOCAL_ONLY", "video": aspect,
                "covers": {ratio: "专用" if ratio in options.get("covers", {}) else "通用"
                           for ratio in slots},
                "copy": "本期覆盖" if options else "根层文案",
            }
        except drafts.ERRORS as exc:
            results[label] = {"status": "BLOCKED", "reason": str(exc)}
    return {"status": "LOCAL_ONLY" if all(r["status"] == "LOCAL_ONLY" for r in results.values())
            else "BLOCKED", "platforms": results, "uploaded": False, "published": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("work", type=Path, help="本人指定的单个本机作品目录")
    parser.add_argument("--platform", action="append", choices=drafts.SLOTS)
    args = parser.parse_args()
    try:
        report = check(args.work, args.platform)
    except drafts.ERRORS as exc:
        report = {"status": "BLOCKED", "reason": str(exc), "uploaded": False, "published": False}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] == "BLOCKED")


if __name__ == "__main__":
    sys.exit(main())
