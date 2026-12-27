"""Carry key terms through SRT re-edits. Reuse the standalone checker without editing captions."""

import subprocess
import sys
import tempfile
from pathlib import Path

from check_plan import require
from workflow_dependencies import BASE
from workflow_project import load, save


def guards(runs):
    from shadow import sha

    request = runs["subtitle"] / "request.json"
    require(
        load(request.parent / "run.json")["input"] == sha(request),
        "本次字幕请求发生变化",
    )
    original = load(request)
    # A string list, never a second editable set of timestamps.
    terms = [s for cue in original["cues"] for s in cue.get("protect", [])]
    terms.extend(original.get("terms", []))
    return {
        "terms": list(dict.fromkeys(terms)),
        "max_chars": original.get("max_chars", 18),
    }


def check_subtitle(root, clock, settings):
    sentence = clock.get("timing_basis") == "原稿句级字幕"
    request = {
        "schema": 1,
        "fps": str(clock["fps"]),
        "frames": clock["frames"],
        "words": clock["words"],
        "srt": str((root / "字幕.srt").resolve()),
        "terms": settings.get("terms", []),
        "max_chars": settings.get("max_chars", 18),
        "timing": "sentence" if sentence else "word",
    }
    module = BASE / "modules/jacob-subtitle/scripts/run.py"
    with tempfile.TemporaryDirectory() as temp:
        parent = Path(temp)
        save(parent / "input.json", request)
        proc = subprocess.run(
            [sys.executable, module, "run", parent / "input.json", parent / "run"],
            capture_output=True,
            text=True,
            check=False,
        )
        target = parent / "run/result.json"
        require(target.is_file(), "退回校词 " + proc.stderr[:320])
        report = load(target)
        require(
            proc.returncode == 0
            and not report["issues"]
            and report["status"]
            == ("needs_word_timing" if sentence else "awaiting_review"),
            "字幕与稿件不符，退回校词 " + str(report["issues"][:6]),
        )
        return {
            "basis": clock.get("timing_basis", "word"),
            "status": report["status"],
            "count": report["count"],
            "max_error_ms": report["max_error_ms"],
            "timing_review": report["timing_review"],
            "terms": settings.get("terms", []),
        }
