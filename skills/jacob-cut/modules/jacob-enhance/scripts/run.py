#!/usr/bin/env python3
"""Standalone, metadata-only selection and planning."""
import argparse
import json
import sys
from pathlib import Path

from policy import decisions


def plan(request):
    rows = list(decisions(request).values())
    for row in rows:
        if row["action"] != "plan":
            continue
        if row["kind"] in ("presenter", "footage"):
            row["advice"] = "取同帧高质量源或缩小显示区。没有替代源时保留原片并标注局限。"
        else:
            row["advice"] = "补取真实截图、补录或重排证据。保留原字、数字及操作，不合成细节。"
    return dict(schema=1, skill="jacob-enhance", items=rows,
                rendered=False, approval=False, source_modified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", help="本地请求 JSON 或 -")
    args = parser.parse_args()
    try:
        raw = sys.stdin.read() if args.request == "-" else Path(args.request).read_text("utf-8")
        print(json.dumps(plan(json.loads(raw)), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"画质请求退回 {exc}\n")
