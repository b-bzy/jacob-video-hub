"""Discover authored, timed headline layers. Never treat dialogue or navigation as a title."""

import ast
import json
import math
import unicodedata
from fractions import Fraction
from pathlib import Path

VIEWS = {
    "horizontal": [1572, 964],
    "vertical": [1440, 880],
    "xiaohongshu": [1920, 1180],
}
EFFECT = (
    "header",
    "lines",
    "line_starts",
    "char_frames",
    "style",
    "mark",
    "underline",
    "key_db",
    "paper",
)
OPTIONS = (*EFFECT, "sizes", "boxes", "box", "size", "protected")
TITLE_FIELDS = (
    "title",
    "headline",
    "display_title",
    "lead_title",
    "board_title",
    "chapter_title",
    "section_title",
    "title_lines",
    "大字",
    "小标题",
    "提问大字",
    "结论大字",
)
KINDS = {
    "title",
    "headline",
    "lead",
    "big_text",
    "display_title",
    "chapter_title",
    "section_title",
    "section",
    "question",
    "point",
    "conclusion",
    "takeaway",
    "broll_title",
    "board_title",
    "title_card",
    "text_card",
    "大字",
    "观点",
    "提问",
    "结论",
    "转章",
    "章节标题",
    "图解小标题",
    "标题",
    "小标题",
}
SKIP = {
    "caption",
    "captions",
    "subtitle",
    "subtitles",
    "dialogue",
    "transcript",
    "quote",
    "navigation",
    "progress",
    "nav",
    "logo",
    "ui",
    "screen_text",
    "evidence_label",
    "label",
    "diagram_label",
    "watermark",
    "ocr",
    "字幕",
    "台词",
    "原屏",
    "进度条",
    "导航",
    "图内标注",
    "界面文字",
    "证据标签",
}
LISTS = (
    "cards",
    "title_cards",
    "text_cards",
    "titles",
    "text_layers",
    "layers",
    "scenes",
    "shots",
    "rows",
    "文字层",
    "字效清单",
)
SHEETS = ("字效清单.json", "文字轨.json", "标题清单.json", "titles.json")
TITLE_LISTS = ("cards", "title_cards", "text_cards", "titles", "字效清单")


def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sizes_for(card, canvases):
    sizes = card.get("sizes", {})
    boxes = card.get("boxes", {})
    selected = {}
    for view in canvases:
        box = boxes.get(view, card.get("box"))
        if box is not None:
            need(
                isinstance(box, list)
                and len(box) == 4
                and all(type(n) is int and n >= 0 for n in box),
                "文字区域应为 x、y、宽、高四个整数",
            )
        size = box[2:] if box else sizes.get(view, card.get("size", VIEWS.get(view)))
        need(
            isinstance(size, list)
            and len(size) == 2
            and all(type(n) is int and 200 <= n <= 8192 and n % 2 == 0 for n in size),
            f"{view} 字板需至少 200 像素的偶数尺寸",
        )
        if box and view in sizes:
            need(size == sizes[view], f"{view} 字板和上轨区域尺寸不符")
        selected[view] = size
    return selected


def lines_for(value):
    if isinstance(value, str):
        value = value.splitlines()
    need(
        isinstance(value, list)
        and 1 <= len(value) <= 2
        and all(isinstance(s, str) and s.isprintable() and s.strip() for s in value),
        "需一至两行可见原文",
    )
    return list(value)


def _glyphs(line):
    # Keep the same NFC and variation selector handling as engine.broll_title.
    units = []
    for char in unicodedata.normalize("NFC", line):
        if units and (
            unicodedata.combining(char)
            or 0xFE00 <= ord(char) <= 0xFE0F
            or 0xE0100 <= ord(char) <= 0xE01EF
        ):
            units[-1] += char
        else:
            units.append(char)
    return [c for c in units if not c.isspace()]


def timing(obj, fps, fallback=None):
    start = obj.get("start_frame", obj.get("start"))
    frames = obj.get("frames")
    seconds = obj.get("range", obj.get("span"))
    if seconds is None and "start_s" in obj:
        seconds = [obj["start_s"], obj["end_s"]]
    if start is None and seconds is not None:
        lo, hi = seconds
        start = round(Fraction(str(lo)) * fps)
        frames = round(Fraction(str(hi)) * fps) - start if frames is None else frames
    if start is None and fallback:
        start = fallback[0]
    if frames is None and "end_frame" in obj:
        frames = obj["end_frame"] - start
    if frames is None and fallback and start is not None:
        frames = sum(fallback) - start
    need(
        type(start) is int and start >= 0 and type(frames) is int and frames > 0,
        "缺正文起始帧和持续帧数",
    )
    return start, frames


def schedule(card, fps):
    """Reproduce the actual renderer timing, also used for review points."""
    fps = Fraction(str(fps))
    counts = [len(_glyphs(row)) for row in card["lines"]]
    starts = card.get("line_starts")
    seq = card.get("char_frames")
    if starts is not None:
        need(len(starts) == len(counts), "逐行时间与行数不符")
    if seq is None:
        frame = round((0.30 if card.get("header") else 0.10) * fps)
        step = max(1, round(0.10 * fps))
        seq = []
        for i, n in enumerate(counts):
            if starts is not None:
                frame = starts[i]
            seq.extend(frame + j * step for j in range(n))
            frame += (n + 1) * step
    need(
        isinstance(seq, list)
        and len(seq) == sum(counts)
        and all(type(n) is int and n >= 0 for n in seq)
        and all(a < b for a, b in zip(seq, seq[1:])),
        "逐字触发帧缺失、重叠或顺序错误",
    )
    if starts is not None:
        need(
            list(starts) == [seq[sum(counts[:i])] for i in range(len(counts))],
            "首字与行入点不符",
        )
    first = seq[-1] + round(0.20 * fps) + 1
    at, end = card.get("underline", [first, first + max(3, round(0.34 * fps))])
    need(
        type(at) is int
        and type(end) is int
        and first <= at < end - 1
        and end + math.ceil(0.55 * fps) <= card["frames"],
        "时长不足，须保留末字回弹、黄线和阅读时间",
    )
    return {"char_frames": seq, "underline": [at, end]}


def _legacy(root, clock, rows, fps):
    """Read the legacy renderer's literal titles without importing or executing a project."""
    file = root / "装配.py"
    if not file.is_file() or not rows:
        return []
    src = file.read_text(encoding="utf-8-sig")
    if not all(k in src for k in ("DEFAULTS", "LESSONS", "lead_image")):
        return []
    values = {}
    for n in ast.parse(src).body:
        if (
            isinstance(n, ast.Assign)
            and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Name)
        ):
            name = n.targets[0].id
            if name in ("DEFAULTS", "LESSONS"):
                values[name] = ast.literal_eval(n.value)
    chapters = clock.get("chapters", [])
    need(len(chapters) == len(values["DEFAULTS"]), "旧版大字与章节不一致")
    start = 0
    for view in VIEWS:
        file = root / view / "装配坐标.json"
        if file.is_file():
            start = max(start, int(load(file).get("head", [0, 0])[1]))
    edges = {start, clock["frames"]}
    scenes = []
    for obj in rows:
        a, n = timing(obj, fps)
        edges.update((a, a + n))
        scenes.append((a, a + n, obj))
    points = [round(Fraction(str(t["start"])) * fps) for t in chapters]
    edges.update(points)
    result = []
    marks = sorted(e for e in edges if e >= start)
    for lo, hi in zip(marks, marks[1:]):
        active = next((obj for a, b, obj in scenes if a <= lo < b), None)
        ix = max(i for i, f in enumerate(points) if f <= lo)
        lines = values["LESSONS"][active["name"]] if active else values["DEFAULTS"][ix]
        # One to four frame gaps at chapter boundaries cannot carry a new title.
        if hi - lo <= round(0.16 * fps) and result and not active:
            result[-1]["frames"] += hi - lo
            continue
        row = dict(start=lo, frames=hi - lo, lines=list(lines))
        if active is not None:
            row["legacy_shot"] = active.get("id", active.get("shot"))
        result.append(row)
    return result


def _coverage(selected, disabled):
    covered = [(c["start"], c["start"] + c["frames"]) for c in selected] + disabled
    intervals = []
    for lo, hi in sorted(covered):
        if intervals and intervals[-1][1] >= lo:
            intervals[-1] = (intervals[-1][0], max(hi, intervals[-1][1]))
        else:
            intervals.append((lo, hi))
    return intervals


def _gaps(first, last, intervals, index=0):
    holes = []
    cursor = first
    for i in range(index, len(intervals)):
        a, b = intervals[i]
        if a >= last:
            break
        if cursor < a:
            holes.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < last:
        holes.append([cursor, last])
    return holes


def _legacy_remainder(legacy, selected, disabled, excluded, pending, replacement):
    """A sheet may supersede a span. A whole-table change requires its own consent."""
    if not selected and not disabled and replacement is None:
        return legacy
    intervals = _coverage(selected, disabled)
    # Never pool confirmation across sheets, storyboard rows or muted windows.
    confirmed = False
    if replacement is not None:
        missing = _gaps(
            legacy[0]["start"],
            legacy[-1]["start"] + legacy[-1]["frames"],
            _coverage(replacement, []),
        )
        if missing:
            pending.append(
                dict(
                    id="replace_all",
                    uncovered=missing,
                    reason="整表替换须由同一份非空清单完整覆盖旧标题，请核实未覆盖帧",
                )
            )
        else:
            confirmed = True
    result = []
    occupied = {c["id"] for c in selected}
    affected = []
    index = 0
    for row in legacy:
        first = row["start"]
        last = first + row["frames"]
        name = f"legacy-{first}"
        while name in occupied:
            name += "-"
        while index < len(intervals) and intervals[index][1] <= first:
            index += 1
        if index == len(intervals) or intervals[index][0] >= last:
            result.append(dict(row, id=name))
            continue
        a, b = intervals[index]
        if a <= first and b >= last:
            segment = dict(id=name, span=[first, last])
            if row.get("legacy_shot") is not None:
                segment["shot"] = row["legacy_shot"]
            affected.append(segment)
            # Keep existing partial-merge plan hashes stable for prior receipts.
            reason = "已确认整表替换" if confirmed else "该时段已由明确选择覆盖"
            excluded.append(dict(id=name, reason=reason, span=[first, last]))
            continue
        # A partial replacement leaves an unknown reveal/exit boundary. Do not
        # shorten the writer's line, drop uncovered frames or invent a new cue.
        pending.append(
            dict(
                id=name,
                source="装配.py/静态字板",
                lines=row["lines"],
                span=[first, last],
                uncovered=_gaps(first, last, intervals, index),
                reason="新旧标题部分重叠，请核实未覆盖帧的原文、保留范围或明确关闭",
            )
        )
    if not confirmed and len(affected) == len(legacy):
        # A one-to-one copy of the complete legacy text and clock is lossless.
        def signature(card):
            return card["start"], card["frames"], tuple(card["lines"])

        mirrored = {signature(c) for c in selected}
        if any(signature(c) not in mirrored for c in legacy):
            pending.append(
                dict(
                    id="legacy-all",
                    source="装配.py/静态字板",
                    count=len(affected),
                    affected=affected,
                    reason="旧标题已全部覆盖。请复核各段，仅在确认整表替换后设置 replace_all=true",
                )
            )
    return result


def scan(root, *, fps=None, frames=None):
    path = Path(root).expanduser().resolve(strict=True)
    folder = path if path.is_dir() else path.parent
    project = folder / "装配" if (folder / "装配/正文.json").is_file() else folder
    context = project.parent if project.name == "装配" else project
    legacy_project = (project / "装配.py").is_file() and (project / "分镜.json").is_file()
    if path.is_file() and legacy_project and path.name in (
        *SHEETS,
        "分镜.json",
        "任务.json",
        "正文.json",
        "实际.json",
    ):
        # A file and its enclosing legacy project must yield the same coverage.
        return scan(project, fps=fps, frames=frames)

    def optional(file, default):
        return load(file) if file.is_file() else default

    raw = load(path) if path.is_file() else {}
    if (
        path.is_dir()
        and not (project / "正文.json").is_file()
        and (path / "result.json").is_file()
    ):
        result = load(path / "result.json")
        if (
            isinstance(result, dict)
            and isinstance(result.get("row"), dict)
            and "task" in result
        ):
            return scan(path / "result.json", fps=fps, frames=frames)
    doc = raw if isinstance(raw, dict) else {}
    clock = optional(project / "正文.json", {})
    rate = Fraction(str(fps or doc.get("fps") or clock.get("fps") or 30))
    length = frames if frames is not None else doc.get("frames", clock.get("frames"))
    need(10 <= rate <= 120, "请提供真实正文帧率")
    if clock:
        need(
            rate == Fraction(str(clock["fps"])) and length == clock["frames"],
            "清单与正文时钟不一致",
        )
    include_project = path.is_dir() or legacy_project
    rows = optional(project / "分镜.json", []) if include_project else []
    task = (
        optional(project / "任务.json", {})
        if include_project or path.name == "分镜.json"
        else {}
    )
    spans = {s["id"]: s.get("span") for s in task.get("segments", []) if "id" in s}
    found = []
    pending = []
    excluded = []
    disabled = []
    sources = []
    replacements = []

    def visit(row, origin, *, explicit=False, idx=0):
        tag = f"{origin}[{idx}]"
        try:
            need(isinstance(row, dict), "文字条目应为对象")
            tag = str(row.get("id", row.get("shot", tag)))
            need("replace_all" not in row, "replace_all 只能放在标题清单顶层")
            kind = str(row.get("role", row.get("kind", row.get("type", "")))).lower()
            if kind not in SKIP and (
                row.get("handwriting") is False or row.get("text_card") is False
            ):
                muted = dict(row)
                if tag in spans:
                    muted.setdefault("span", spans[tag])
                start, count = timing(muted, rate)
                disabled.append((start, start + count))
            if (
                kind in SKIP
                or row.get("enabled") is False
                or row.get("handwriting") is False
                or row.get("visible") is False
            ):
                excluded.append(dict(id=tag, reason=kind or "已停用"))
                return
            picked = next(
                (
                    op
                    for op in row.get("options", [])
                    if op.get("type") == row.get("pick")
                ),
                {},
            )
            values = {**picked, **row}
            inner = values.get("text_card")
            if inner is False:
                excluded.append(dict(id=tag, reason="明确关闭"))
                return
            if inner is not None:
                need(isinstance(inner, dict), "text_card 应为对象")
            payload = inner if inner is not None else values
            title = next((payload[k] for k in TITLE_FIELDS if k in payload), None)
            if title is None and (explicit or inner is not None or kind in KINDS):
                title = payload.get("lines", payload.get("text"))
            if (
                title is None
                and values.get("labels")
                and values.get("content")
                and values.get("start_frame") is not None
            ):
                title = values["labels"]
            if title is None or title == "":
                if (
                    inner is not None
                    or kind in KINDS
                    or (explicit and "title" not in values)
                ):
                    raise ValueError("标题原文缺失")
                excluded.append(dict(id=tag, reason="非显示标题"))
                return
            if isinstance(title, dict):
                payload = {**payload, **title}
                title = title.get("lines", title.get("text"))
            parent = values.copy()
            if tag in spans and not parent.get("span"):
                parent["span"] = spans[tag]
            fallback = None
            if inner is not None or payload is not values:
                try:
                    fallback = timing(parent, rate)
                except ValueError:
                    pass
            when = {**payload}
            if origin.endswith("实际.json") and "span" in when and "start" not in when:
                if "in" in when and "out" in when:
                    when["range"] = [when["in"], when["out"]]
                elif all(type(n) is int for n in when["span"]):
                    when["start_frame"], when["end_frame"] = when["span"]
            if tag in spans and "span" not in when:
                when["span"] = spans[tag]
            lo, n = timing(when, rate, fallback)
            if "title_frames" in payload:
                duration = payload["title_frames"]
                need(
                    type(duration) is int and 0 < duration <= n,
                    "标题帧长无效或超出镜头",
                )
                n = duration
            if length is not None:
                need(lo + n <= length, "标题超出正文")
            card = {k: payload[k] for k in OPTIONS if k in payload}
            name = values.get("id", values.get("shot", f"T{len(found) + 1:03d}"))
            card.update(
                id=str(name), start=lo, frames=n, lines=lines_for(title), source=origin
            )
            if "title_box" in values:
                card.setdefault("box", values["title_box"])
            if "boxes" in values:
                card.setdefault("boxes", values["boxes"])
            if values.get("labels") and isinstance(values.get("content"), list):
                card.setdefault("box", values["content"])
            if "size" in card and "title_frames" in payload and not explicit:
                card.pop("size")
            if "key_db" in card:
                need(-40 <= float(card["key_db"]) <= 0, "键声增益范围有误")
            if card.get("style", "classic") not in ("classic", "wave"):
                raise ValueError("未知字效")
            if "mark" in card:
                need(
                    card["mark"] and card["lines"][-1].count(card["mark"]) == 1,
                    "重点词应在末行唯一出现",
                )
            if "sizes" in card:
                sizes_for(card, list(card["sizes"]))
            if "boxes" in card:
                sizes_for(card, list(card["boxes"]))
            if "box" in card:
                sizes_for(card, ["default"])
            found.append(card)
        except (
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            ZeroDivisionError,
        ) as exc:
            pending.append(dict(id=tag, source=origin, reason=str(exc)))

    def collect(items, origin, explicit=False):
        need(isinstance(items, list), f"{origin} 应为数组")
        sources.append(origin)
        for i, row in enumerate(items):
            visit(row, origin, explicit=explicit, idx=i)

    def from_doc(doc, origin):
        if isinstance(doc, list):
            collect(
                doc,
                origin,
                origin
                not in ("分镜.json", "实际.json", "字幕断句.json", "文字轨.json"),
            )
            return
        need(isinstance(doc, dict), "需要包含标题与时间码的工程或 JSON")
        replace_all = doc.get("replace_all", False)
        keys = [k for k in LISTS if k in doc]
        if "replace_all" in doc and (
            type(replace_all) is not bool
            or len(keys) != 1
            or keys[0] not in TITLE_LISTS
            or "row" in doc
            or "task" in doc
        ):
            pending.append(
                dict(id=origin, reason="replace_all 须为单份标题清单顶层的布尔值")
            )
            replace_all = False
        if "fps" in doc:
            need(rate == Fraction(str(doc["fps"])), "文字清单帧率与正文不一致")
        if length is not None and keys and "frames" in doc:
            need(doc["frames"] == length, "文字清单长度与正文不一致")
        if "row" in doc and "task" in doc:
            row, shot = doc["row"], doc["task"]
            need(row["id"] == shot["id"], "提案的任务与镜号不一致")
            for key in ("title", "title_frames", "text_card"):
                if key in row and key in shot:
                    need(row[key] == shot[key], "提案的任务和分镜标题版本冲突")
            collect([{**shot, **row}], origin + "/row")
            return
        for k in keys:
            if k == "scenes" and isinstance(doc.get(k), dict):
                labels = {
                    sid: scene.get("labels")
                    for sid, scene in doc[k].items()
                    if scene.get("labels")
                }
                grouped = {}
                for view in VIEWS:
                    layout = optional(project / view / "版式.json", {}).get(view, {})
                    for scene in layout.get("scenes", []):
                        sid = scene["id"]
                        if sid not in labels or not scene.get("content"):
                            continue
                        box = scene["content"]
                        if isinstance(box, dict):
                            box = [box[k] for k in ["x", "y", "w", "h"]]
                        bounds = scene["start_frame"], scene["end_frame"]
                        title = grouped.setdefault(
                            sid,
                            dict(
                                id=sid,
                                lines=labels[sid],
                                start_frame=bounds[0],
                                end_frame=bounds[1],
                                boxes={},
                            ),
                        )
                        need(
                            (title["start_frame"], title["end_frame"]) == bounds,
                            "各版文字时钟不一致",
                        )
                        title["boxes"][view] = box
                for sid in labels.keys() - grouped.keys():
                    pending.append(dict(id=sid, reason="语义标题缺时间或文字槽"))
                collect(list(grouped.values()), origin + "/scenes", True)
            else:
                before = len(found)
                collect(doc[k], origin + "/" + k, k in TITLE_LISTS)
                if replace_all:
                    replacements.append(found[before:])
                    if not replacements[-1] or len(replacements) > 1:
                        pending.append(
                            dict(id=origin, reason="仅一份非空标题清单可确认整表替换")
                        )
        if not keys and any(k in doc for k in ("lines", "title", "text_card")):
            visit(doc, origin, explicit=True)
            sources.append(origin)

    if path.is_file():
        from_doc(raw, path.name)
    if include_project:
        locations = list(dict.fromkeys((context, project)))
        for directory in locations:
            for name in SHEETS:
                item = directory / name
                if item.is_file():
                    from_doc(load(item), name)
        if rows:
            collect(rows, "分镜.json")
        for p in [project / "实际.json", *(project / v / "实际.json" for v in VIEWS)]:
            if p.is_file():
                items = load(p)
                if isinstance(items, list):
                    for i, item in enumerate(items):
                        if any(item.get(k) for k in (*TITLE_FIELDS, "text_card")):
                            visit(item, str(p.relative_to(project)), idx=i)
        for obj, origin in [(clock, "正文.json"), (task, "任务.json")]:
            for k in LISTS:
                if k in obj:
                    collect(
                        obj[k],
                        origin + "/" + k,
                        k in ("titles", "text_cards", "cards", "title_cards"),
                    )
        # Storyboard hands the same title to both task and row. The selected
        # row owns display options, including deliberate opt-outs. Do not
        # resurrect a label from the task after a row was muted or retyped.
        decisions = {r["id"]: r for r in rows if isinstance(r, dict) and "id" in r}
        for seg in task.get("segments", []):
            if "text_card" not in seg and not any(k in seg for k in TITLE_FIELDS):
                continue
            row = decisions.get(seg.get("id"), {})
            kind = str(row.get("role", row.get("kind", row.get("type", "")))).lower()
            if kind in SKIP or any(
                row.get(k) is False
                for k in ("text_card", "handwriting", "enabled", "visible")
            ):
                continue
            if "text_card" in row or any(k in row for k in TITLE_FIELDS):
                for key in ("title", "title_frames", "text_card"):
                    if key in row and key in seg and row[key] != seg[key]:
                        pending.append(
                            dict(id=row["id"], reason="任务和已选分镜的标题或时钟冲突")
                        )
                        break
                continue
            visit(seg, "任务.json/segments")
        for i, chapter in enumerate(clock.get("chapters", [])):
            if chapter.get("display_title") or chapter.get("text_card"):
                chapter = dict(chapter)
                title = chapter.get("display_title")
                if title is True:
                    chapter["display_title"] = chapter["name"]
                chapters = clock["chapters"]
                start = round(Fraction(str(chapter["start"])) * rate)
                stop = (
                    round(Fraction(str(chapters[i + 1]["start"])) * rate)
                    if i + 1 < len(chapters)
                    else length
                )
                visit(
                    dict(chapter, start=start, frames=stop - start),
                    "正文.json/chapters",
                    idx=i,
                )
        try:
            legacy = _legacy(project, clock, rows, rate)
            if legacy:
                remainder = _legacy_remainder(
                    legacy,
                    found,
                    disabled,
                    excluded,
                    pending,
                    replacements[0] if len(replacements) == 1 else None,
                )
                collect(remainder, "装配.py/静态字板", True)
        except (
            ValueError,
            KeyError,
            TypeError,
            SyntaxError,
            StopIteration,
            IndexError,
        ) as exc:
            pending.append(dict(id="旧版字板", reason=str(exc)))

    # Identical adjacent display runs carry one set of keystrokes, including runs spanning shots.
    cards = []
    for card in sorted(found, key=lambda c: c["start"]):
        last = cards[-1] if cards else None
        if last and card["start"] <= last["start"] + last["frames"]:
            same = all(
                card.get(k) == last.get(k)
                for k in (
                    "lines",
                    "header",
                    "box",
                    "boxes",
                    "sizes",
                    "style",
                    "key_db",
                    "mark",
                    "paper",
                )
            )
            if same and (
                card["start"] == last["start"]
                or card["start"] == last["start"] + last["frames"]
            ):
                if card["start"] == last["start"] and any(
                    card.get(k) != last.get(k)
                    for k in ("frames", "line_starts", "char_frames", "underline")
                ):
                    pending.append(
                        dict(id=card["id"], reason="同一标题存在不同的时长或触发帧")
                    )
                elif card["start"] != last["start"]:
                    last["frames"] += card["frames"]
                excluded.append(
                    dict(id=card["id"], reason="同一处延续", merged_into=last["id"])
                )
                continue
            if card["start"] < last["start"] + last["frames"]:
                pending.append(dict(id=card["id"], reason="标题窗口重叠 " + last["id"]))
        if any(c["id"] == card["id"] for c in cards):
            pending.append(dict(id=card["id"], reason="标题编号重复"))
        cards.append(card)
    for card in cards:
        try:
            schedule(card, rate)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            pending.append(dict(id=card["id"], reason=str(exc)))
    if length is None and cards:
        length = max(c["start"] + c["frames"] for c in cards)
    if length is not None:
        need(type(length) is int and length > 0, "正文总帧数不正确")
    return {
        "fps": str(rate),
        "frames": length,
        "cards": cards,
        "sources": sources,
        "excluded": excluded,
        "pending": pending,
    }
