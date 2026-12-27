"""Derive the minimum evidence locations from a verified body, tasks and selected shots.

Checks use zero-based body frames. Optional playback hints include per-view cover offsets.
This file never changes a project or records approval.
"""

import argparse
import json
import sys
from fractions import Fraction
from pathlib import Path

from check_plan import ERRORS, require, verify
from workflow_dependencies import fingerprint
from workflow_project import load

RELATION = {"mechanism", "cause", "comparison", "structure"}
REVIEW_RULES = {
    "candidate": "04 按需 机制、因果、对比、结构段",
    "subjects": "04 按需 线稿主体",
    "spacing": "04 按需 2048 宽线稿",
    "float_or_board": "05 按需 浮卡宽",
    "title": "05 按需 手写小标题",
    "pencil": "05 按需 笔尖与线条",
}


def applicable(checks, points):
    """Fail if a renamed check leaves a mandatory condition without a target."""
    required = {}
    for rule, prefix in REVIEW_RULES.items():
        keys = [k for k in checks if k.startswith(prefix)]
        require(len(keys) == 1, "清单已改名或条目重复，缺适用规则 " + rule)
        shots = points["required"][rule]
        if shots:
            required[keys[0]] = shots
    return required


def _title_plan():
    # Use the B-roll scanner from this engine, never a tool from the project being reviewed.
    scripts = Path(__file__).resolve().parents[1] / "modules/jacob-broll/scripts"
    sys.path.insert(0, str(scripts))
    try:
        import title_plan

        require(
            Path(title_plan.__file__).resolve().parent == scripts, "手写模块版本不符"
        )
        return title_plan
    finally:
        sys.path.pop(0)


def _scheduled(root, clock, brief, plan, table, offsets):
    result = _title_plan().scan(root)
    require(
        Fraction(str(result["fps"])) == Fraction(str(clock["fps"]))
        and result["frames"] == clock["frames"],
        "字效清单与正文时钟不同",
    )
    # Keep legacy short titles in the original shot checklist. No invented
    # keystrokes for unresolved or conflicting title windows.
    unresolved = {row["id"] for row in result["pending"]}
    cards = [row for row in result["cards"] if row["id"] not in unresolved]
    points = schedule(clock, brief, plan, table, cards=cards, cover_offsets=offsets)
    if unresolved:
        points["title_pending"] = result["pending"]
    return points


def _attach_titles(points, cards, segments, at, n, rate, offsets):
    """Keep one event per title even if the text persists over a shot boundary."""
    if not cards:
        return
    renderer = _title_plan()
    spans = [(task["id"], *map(at, task["span"])) for task in segments]
    titles = {}
    needed = set(points["required"]["title"])
    for card in cards:
        key = card["id"]
        require(
            isinstance(key, str) and key and key not in titles, "手写标题编号缺失或重复"
        )
        start, length = card["start"], card["frames"]
        require(
            type(start) is int
            and type(length) is int
            and 0 <= start < start + length <= n,
            key + " 手写标题超出正文",
        )
        stop = start + length
        timing = renderer.schedule(card, rate)
        keys, underline = timing["char_frames"], timing["underline"]
        onsets = [start + t for t in keys]
        first, last = onsets[0], onsets[-1]
        mark, done = start + underline[0], start + underline[1]
        require(start <= first <= last < mark < done <= stop, key + " 落字或划线帧无效")
        samples = {
            start - 1,
            start,
            first,
            last,
            mark - 1,
            mark,
            done - 1,
            stop - 1,
            stop,
        }
        # A title can start before the inset, or remain on screen into the next task.
        owners = []
        for sid, a, b in spans:
            if a < stop and start < b:
                owners.append(sid)
                needed.add(sid)
                samples.update((max(a, start), min(b, stop) - 1))
        require(owners, key + " 手写标题没有对应的正文任务")
        samples = sorted(f for f in samples if 0 <= f < n)
        for sid, a, b in spans:
            if samples[0] < b and a <= samples[-1]:
                shot = points["shots"][sid]
                shot["frames"] = sorted(
                    set(shot["frames"]).union(f for f in samples if a <= f < b)
                )
        titles[key] = dict(
            lines=card["lines"],
            span=[start, stop],
            shots=owners,
            fingerprint=fingerprint(card),
            key_frames=onsets,
            first_key=first,
            last_key=last,
            underline=[mark, done],
            frames=samples,
        )
        if offsets:
            titles[key]["playback_frames"] = {
                view: [f + shift for f in samples] for view, shift in offsets.items()
            }
    points["required"]["title"] = [sid for sid, _, _ in spans if sid in needed]
    points["handwriting"] = titles
    if offsets:
        points["cover_offsets"] = offsets


def schedule(clock, brief, plan, table=None, *, cards=None, cover_offsets=None):
    rate = Fraction(str(clock["fps"]))
    n = clock["frames"]
    require(rate > 0 and type(n) is int and n > 0, "无效正文时钟")

    def at(t):
        return round(rate * Fraction(str(t)))

    for view, offset in (cover_offsets or {}).items():
        require(
            view in ("horizontal", "vertical", "xiaohongshu")
            and type(offset) is int
            and offset in (0, 1),
            "画幅或封面帧偏移无效",
        )
    segments = brief["segments"]
    require(segments and len(segments) == len(plan), "任务与分镜不一致")
    selected = [row["id"] for row in plan if row["pick"] != "hold"]
    if table is not None:
        require(selected == [r["id"] for r in table], "实轨和选用镜头不一致")
    track = {r["id"]: r for r in table or []}
    special = {key: [] for key in REVIEW_RULES}
    shots = {}
    for task, row in zip(segments, plan, strict=True):
        sid = row["id"]
        require(
            isinstance(sid, str) and sid and sid == task["id"] and sid not in shots,
            "镜头标识重复或错位",
        )
        actual = track.get(sid)
        visible = row["pick"] != "hold"
        limits = row["range"] if visible else task["span"]
        appearance = next(o for o in row["options"] if o["type"] == row["pick"])
        if actual is not None:
            require(
                actual["kind"] == row["pick"] and actual["layout"] == row["layout"],
                sid + " 实轨和方案不一致",
            )
            limits = [actual["in"], actual["out"]]
            require(
                all(
                    abs(Fraction(str(actual_t)) - Fraction(str(plan_t))) * rate
                    <= 1 + rate * Fraction("0.000001")
                    for actual_t, plan_t in zip(limits, row["range"], strict=True)
                ),
                sid + " 实轨出入点与分镜超过一帧",
            )
        a, b = map(at, limits)
        require(0 <= a < b <= n, sid + " 未覆盖有效正文帧")
        cues = (
            [at(o[0]) for o in appearance.get("beats", [])]
            if row["pick"] == "line_art"
            else []
        )
        if actual is not None and row["pick"] == "line_art":
            require(len(actual["beat_times"]) == len(cues), sid + " 实轨缺动作")
            require(
                all(limits[0] <= t < limits[1] for t in actual["beat_times"]),
                sid + " 实轨动作超出本镜",
            )
            cues = list(map(at, actual["beat_times"]))
        require(all(a <= t < b for t in cues), sid + " 动作不在本镜帧内")
        # For a hold selected in a relationship scene, still look back at the spoken cue.
        spoken = [at(o[0]) for o in task.get("anchors", [])]
        require(all(0 <= t < n for t in spoken), sid + " 原话落在正文外")
        samples = sorted(
            t for t in {a - 1, a, (a + b) // 2, b - 1, b, *cues, *spoken} if 0 <= t < n
        )
        shots[sid] = dict(span=[a, b], spoken=spoken, actions=cues, frames=samples)
        if task["need"] in RELATION:
            special["candidate"].append(sid)
        if row["pick"] == "line_art":
            for key in ("subjects", "spacing", "pencil"):
                special[key].append(sid)
        if row["layout"] == "float" or row["pick"] == "line_art":
            special["float_or_board"].append(sid)
        if any(
            src.get(k)
            for src in (row, appearance, actual or {})
            for k in ("title", "title_frames")
        ):
            special["title"].append(sid)
    cuts = [edit["body_frames"][0] for edit in clock["edits"][1:]]
    require(
        cuts == sorted(set(cuts)) and all(type(t) is int and 0 < t < n for t in cuts),
        "剪口位置重复或越界",
    )
    captions = sorted({0, n // 2, n - 1, *(f for t in cuts for f in (t - 1, t))})
    result = {
        "basis": "actual" if table is not None else "plan",
        "cuts": cuts,
        "captions": captions,
        "shots": shots,
        "required": special,
    }
    if cards is None:
        cards = [
            dict(row["text_card"], id=row["id"])
            for row in plan
            if "text_card" in row and row["text_card"] is not False
        ]
    _attach_titles(result, cards, segments, at, n, rate, cover_offsets)
    return result


def project_schedule(root, clock, brief, plan, table=None, *, cover_offsets=None):
    from source_pauses import project

    points = _scheduled(root, clock, brief, plan, table, cover_offsets)
    points["source_pauses"] = project(root, clock)
    return points


def pending(points):
    from source_pauses import pending as pending_pauses

    result = {
        "切口复听": {str(t): "" for t in points["cuts"]},
        "逐镜抽查": {sid: {"实看帧": [], "观察": ""} for sid in points["shots"]},
    }
    if "source_pauses" in points:
        result["原片停顿"] = pending_pauses(points["source_pauses"])
    return result


def validate_points(data, points, evidence):
    if "source_pauses" in points:
        from source_pauses import validate

        validate(data, points["source_pauses"], evidence)
    observations = data.get("逐镜抽查", {})
    cuts = data.get("切口复听", {})
    require(
        isinstance(cuts, dict) and set(cuts) == {str(t) for t in points["cuts"]},
        "逐刀复听记录与正文剪口不符",
    )
    for t, result in cuts.items():
        require(evidence(result), "缺末字、首音及气口观察，正文第 " + t + " 帧")
    require(
        isinstance(observations, dict)
        and observations.keys() == points["shots"].keys(),
        "逐镜抽查与本版镜头不符",
    )
    n = data["版本"]["frames"]
    for sid, target in points["shots"].items():
        item = observations[sid]
        fields = item.get("实看帧")
        require(
            isinstance(fields, list)
            and all(type(f) is int and 0 <= f < n for f in fields),
            sid + " 记录中的正文帧无效",
        )
        missing = sorted(set(target["frames"]) - set(fields))
        require(not missing, sid + " 缺实看片段，正文帧 " + str(missing))
        require(evidence(item.get("观察")), sid + " 缺逐镜观察")
    subtitle = data["字幕实测"]
    samples = subtitle.get("分点绝对误差毫秒", {})
    require(
        isinstance(samples, dict)
        and set(samples) == {str(t) for t in points["captions"]},
        "字幕实测缺首中尾或剪口两侧",
    )
    for t, offset in samples.items():
        require(
            type(offset) in (int, float) and 0 <= offset <= 200,
            "字幕误差缺失或超过 200 毫秒，正文第 " + t + " 帧",
        )
    high = subtitle["最大误差毫秒"]
    require(high >= max(samples.values()), "字幕最大误差小于逐点实测")
    key = str(subtitle["问题或抽查帧"])
    if key in samples:
        require(samples[key] == high, "字幕最大误差与问题帧实测不一致")


def inspect(root, *, cover_offsets=None):
    from project_review import checklist, digest

    brief, plan, version, _ = verify(root / "任务.json", root / "分镜.json")
    require(brief["timeline"]["file"] == "正文.json", "请指定同一正文时钟")
    clock = load(root / "正文.json")
    # A standalone storyboard has no source/audio ownership. A locked project must re-scan.
    required = (
        project_schedule(root, clock, brief, plan, cover_offsets=cover_offsets)
        if (root / "project.json").exists() or (root / "versions.lock").exists()
        else _scheduled(root, clock, brief, plan, None, cover_offsets)
    )
    items = checklist()
    return {
        "source": "计划待核，实轨核对时重新计算",
        "original_audit": "原片低电平已扫描，待复听"
        if "source_pauses" in required
        else "单独分镜，未核对原片音轨",
        "approval": False,
        "delivery": False,
        "timeline": digest(root / "正文.json"),
        "plan": version,
        "fps": clock["fps"],
        "frames": clock["frames"],
        "conditional": applicable(items, required),
        "points": required,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument(
        "--cover-offset",
        action="append",
        default=[],
        metavar="VIEW=0|1",
        help="仅用于播放器定位，可逐画幅指定，例如 vertical=1",
    )
    try:
        args = parser.parse_args()
        offsets = {}
        for value in args.cover_offset:
            view, _, raw = value.partition("=")
            require(
                view not in offsets and raw in ("0", "1"), "画幅重复或封面帧偏移无效"
            )
            offsets[view] = int(raw)
        print(
            json.dumps(
                inspect(args.project.resolve(), cover_offsets=offsets),
                ensure_ascii=False,
                indent=2,
            )
        )
    except (*ERRORS, StopIteration) as exc:
        parser.exit(2, "退回 " + str(exc) + "\n")
