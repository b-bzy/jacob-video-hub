"""Evidence checks for the candidate project. Technical measurements do not imply sign-off."""

import hashlib
import re
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from check_plan import require
from workflow_dependencies import BASE
from workflow_project import load, save

TEMPLATE = BASE / "references/08-checklist.md"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checklist():
    headings = []
    for line in TEMPLATE.read_text().splitlines():
        if line.startswith("## "):
            stage = line[3:5]
        if line.startswith("- [ ] "):
            headings.append(stage + " " + line[6:])
    require(
        headings and len(headings) == len(set(headings)), "核对表模板为空或检查项重名"
    )
    return dict.fromkeys(headings, "")


def real_text(text):
    if not isinstance(text, str):
        return False
    compact = "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )
    if compact in {
        "",
        "通过",
        "待核",
        "无",
        "todo",
        "tbd",
        "ok",
        "none",
        "pending",
        "待办",
        "未做",
        "没测",
        "未测",
        "yes",
        "已核",
        "已核对",
    }:
        return False
    return not re.search(
        r"(?:待|稍后|之后|稍晚|尚需)(?:再|逐条|逐刀|人工|实际)?(?:复听|回听|试听|听审)|"
        r"(?:未|没(?:有)?)(?:实际|认真|人工|逐项|逐刀)?(?:复听|回听|试听|听过|听清|听完|听$)|"
        r"待复核|待补|待验|待审|待听|待确认|未复核|未复听|未检查|未核实|未实测|未测量|未通过|不通过|"
        r"未核对|没核对|暂未查|没有检查|没检查|还没听|尚未看|待实测|稍后看|之后再听|未听审|暂未实测|"
        r"稍后补|未做(?:手机|真机|检查|实测|复核)|未在(?:手机|真机)|尚未验证|notchecked|notreviewed|notmeasured|pendingreview|notverified|placeholder",
        compact,
    )


def validate_notes(notes, items, points=None):
    from review_points import applicable

    mandatory = applicable(items, points) if points is not None else {}
    require(
        notes.keys() == items.keys(), "清单缺项或标准有变化，请对照本版清单重新核对"
    )
    missing = []
    passed = {}
    for key, value in notes.items():
        state, sep, proof = str(value).partition("｜")
        ok = state == "通过" or (
            state == "不适用" and key[3:].startswith("按需 ") and key not in mandatory
        )
        if not ok or not sep or not real_text(proof):
            hint = "，本期涉及 " + "、".join(mandatory[key]) if key in mandatory else ""
            missing.append(key + hint)
        elif state == "通过":
            label = "".join(
                c
                for c in unicodedata.normalize("NFKC", proof).casefold()
                if c.isalpha()
            )
            if not label:
                missing.append(key + "，请附实际观察")
            passed.setdefault(label, []).append(key)
    require(not missing, "待复核 " + str(len(missing)) + " 项\n" + "\n".join(missing))
    repeated = [group for group in passed.values() if len(group) > 1]
    require(
        not repeated,
        ("整表重复" if len(passed) == 1 else "通过依据重复")
        + "，允许共用材料，请写明各项实际观察 "
        + str(repeated),
    )


def frame_points(clock, fps):
    n = clock["frames"]
    return sorted(
        {
            0,
            n // 2,
            n - 1,
            *[min(n - 1, round(c["start"] * float(fps))) for c in clock["chapters"]],
        }
    )


def measure(movie, fps, n, size, cover, identity):
    """Run the standalone read-only reviewer. Keep any required listening/phone judgments pending."""
    request = {
        "schema": 1,
        "fps": str(fps),
        "frames": n,
        "size": list(size),
        "cover": cover,
        "media": str(movie.resolve()),
        "expected_sha": identity,
    }
    module = BASE / "modules/jacob-cut-review/scripts/run.py"
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        save(path / "input.json", request)
        cmd = [sys.executable, module, "run", path / "input.json", path / "output"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        result = path / "output/result.json"
        require(result.is_file(), "实片复核器没有生成结果 " + proc.stderr[:400])
        report = load(result)
        issues = [x for x in report["issues"] if x["severity"] == "blocker"]
        require(
            proc.returncode == 0
            and not issues
            and report["status"] == "awaiting_review"
            and report["sha256"] == identity
            and report["body_frames"] == n,
            "实片技术检查退回 " + str(issues or proc.stderr[:400]),
        )
        return {"lufs": report["lufs"], "true_peak_dbtp": report["true_peak_dbtp"]}


def project_context(root, movie, approval, fps, cover, identity, brief, rows, table):
    from layout_plan import MASTER_CANVASES, PREVIEW_CANVASES
    from review_points import project_schedule

    project = load(root / "project.json")
    view = movie.parent.name
    require(view in project["canvases"], "审看画幅不在委托内")
    profile = project["profile"]
    size = (MASTER_CANVASES if profile == "master" else PREVIEW_CANVASES)[view]
    clock = load(root / "正文.json")
    points = frame_points(clock, fps)
    measurement = measure(
        movie, fps, clock["frames"], size, cover, identity["media_sha256"]
    )
    return {
        **identity,
        "project": project["id"],
        "view": view,
        "profile": profile,
        "size": list(size),
        "fps": str(fps),
        "frames": clock["frames"],
        "cover": cover,
        "check_frames": points,
        "review_points": project_schedule(
            root, clock, brief, rows, table, cover_offsets={view: cover}
        ),
        "timeline_sha256": digest(root / "正文.json"),
        "approval_sha256": digest(approval),
        "subtitle_sha256": digest(root / "字幕.srt"),
        "layout_sha256": digest(movie.parent / "版式.json"),
        "template_sha256": digest(TEMPLATE),
        "measured": measurement,
    }


def blank(identity):
    out = {"版本": identity, "逐项依据": checklist()}
    if isinstance(identity, dict) and "project" in identity:
        out.update(
            {
                "真机复核": {
                    "机型": "",
                    "平台": "",
                    "核对人": "",
                    "时间": "",
                    "实看片段帧": [],
                    "观察": "",
                },
                "声音复听": {"核对人": "", "首帧": None, "结束帧": None, "观察": ""},
                "字幕实测": {"最大误差毫秒": None, "问题或抽查帧": None, "依据": ""},
            }
        )
        if "review_points" in identity:
            from review_points import pending

            points = identity["review_points"]
            out.update(pending(points))
            out["字幕实测"]["分点绝对误差毫秒"] = {
                str(k): None for k in points["captions"]
            }
    return out


def validate_observations(data):
    from fractions import Fraction

    version = data["版本"]
    if not isinstance(version, dict) or "project" not in version:
        return
    n = version["frames"]
    fps = Fraction(version["fps"])
    phone = data.get("真机复核", {})
    require(
        all(
            real_text(phone.get(k)) for k in ("机型", "平台", "核对人", "时间", "观察")
        ),
        "待复核真机、平台、审看者、时间或遮挡情况",
    )
    model = " ".join(str(phone[k]) for k in ("机型", "平台", "观察"))
    require(
        not re.search(
            "仅模拟|模拟器|浏览器模拟|模拟遮挡通过|桌面代替|仿真|emulat|simulat",
            model,
            re.IGNORECASE,
        ),
        "真机复核不能使用模拟结果",
    )
    stamp = datetime.fromisoformat(phone["时间"])
    require(
        stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc),
        "真机记录缺时区或时间异常",
    )
    observed = phone.get("实看片段帧")
    require(
        isinstance(observed, list)
        and all(type(f) is int and 0 <= f < n for f in observed)
        and set(version["check_frames"]).issubset(observed),
        "真机复核缺首中尾或切章帧",
    )
    listen = data.get("声音复听", {})
    a, b = listen.get("首帧"), listen.get("结束帧")
    require(
        type(a) is int
        and type(b) is int
        and 0 <= a < b <= n
        and min(n, round(5 * fps)) <= b - a <= round(15 * fps)
        and all(real_text(listen.get(k)) for k in ("观察", "核对人")),
        "缺 5 至 15 秒声音小样和原声的实际复听，短于 5 秒需听全段",
    )
    sub = data.get("字幕实测", {})
    peak = sub.get("最大误差毫秒")
    f = sub.get("问题或抽查帧")
    require(
        type(peak) in (int, float)
        and 0 <= peak <= 200
        and type(f) is int
        and 0 <= f < n
        and real_text(sub.get("依据")),
        "字幕实测缺依据、位置或误差超过 200 毫秒",
    )
    if "review_points" in version:
        from review_points import validate_points

        validate_points(data, version["review_points"], real_text)


def report_check(path, record):
    lines = path.read_text().strip().splitlines()
    fields = ("作品", "时间", "镜头", "音频", "台词", "版式", "结论")
    mapping = {}
    for line in lines:
        name, sep, text = line.partition("｜")
        if sep and name in fields:
            require(name not in mapping, "验收栏目重复 " + name)
            mapping[name] = text
    require(
        all(k in mapping and real_text(mapping[k]) for k in fields[:-1])
        and lines[-1].strip() == "结论｜通过",
        "验收报告须含实测栏目与真实结论，请查看验收草稿",
    )
    version = record["版本"]
    require(
        all(
            x in mapping["作品"]
            for x in (
                version["media_sha256"],
                version["plan"],
                version["timeline_sha256"],
                version["view"],
            )
        ),
        "报告与本片、版本、时间表或画幅不同",
    )


def draft(path, version):
    """Only create a pending report, beside the checklist, on its first creation."""
    if not isinstance(version, dict) or "project" not in version:
        return
    target = path.with_name("验收草稿.md")
    if target.exists():
        return
    values = version["measured"]
    lines = [
        f"作品｜{version['view']} · {version['profile']} · 审看.mp4 · {version['media_sha256']} · 分镜 {version['plan']} · 正文 {version['timeline_sha256']}",
        f"时间｜{version['fps']} fps，正文 {version['frames']} 帧，额外封面 {version['cover']} 帧，待补首尾与字幕误差",
        "镜头｜待补计划和实测占比、批注与全屏、互斥、最长静止及动作检查",
        f"音频｜{values['lufs']} LUFS，{values['true_peak_dbtp']} dBTP，待补速度、停顿处置及复听",
        "台词｜待补专名、图标及线稿与原话的对应",
        f"版式｜待补坐标来源、真机和遮挡，需回看正文帧 {version['check_frames']}",
        "结论｜待复核",
    ]
    with target.open("x", encoding="utf-8") as out:
        out.write("\n\n".join(lines) + "\n")
