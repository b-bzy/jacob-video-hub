"""Route only undersampled or visibly impaired regions to the independent planner."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

from check_plan import require
from layout_plan import MASTER_CANVASES
from workflow_project import load

MODULE = Path(__file__).resolve().parents[1] / "modules/jacob-enhance"


def _region(view, name, kind, slot, span=None):
    """Use the actual source crop. Missing metadata is a request to inspect."""
    crop = slot.get("crop_src")
    source = slot.get("source")
    if source is not None:
        require(type(source) is list and len(source) == 2
                and all(type(n) is int and n > 0 for n in source),
                "源图尺寸必须为正整数宽高 " + name)
    if crop is not None:
        if isinstance(crop, dict):
            crop = [crop.get(k) for k in ("x", "y", "w", "h")]
        require(isinstance(crop, list) and len(crop) == 4
                and all(type(n) is int for n in crop)
                and min(crop[:2]) >= 0 and min(crop[2:]) > 0,
                "裁区必须是有效的 [x,y,w,h] " + name)
        if source is not None:
            require(crop[0] + crop[2] <= source[0] and crop[1] + crop[3] <= source[1],
                    "裁区超出源图范围 " + name)
        # Fixed A-roll boxes are produced from the measured source by layout_plan.
        # A semantic slot with no original size cannot establish its crop bounds.
        if source is not None or span is None:
            source = crop[2:]
    target = slot.get("target")
    if target is None and "w" in slot and "h" in slot:
        target = [slot["w"], slot["h"]]
    row = dict(view=view, id=name, kind=kind, source=source, target=target)
    if span:
        row["frames"] = span
    if "observation" in slot:
        row["observation"] = slot["observation"]
    return row


def regions(view, layout, hints=None):
    """Evaluate picture and presenter independently, even when they share a shot."""
    for scene in layout.get("scenes", []):
        span = [scene["start_frame"], scene["end_frame"]]
        name = scene["id"]
        if scene.get("presenter"):
            yield _region(view, name, "presenter", scene["presenter"], span)
        slot = scene.get("content")
        if not slot:
            continue
        kind = slot.get("kind") or slot.get("type") or scene.get("content_kind")
        if slot.get("editable") is True or kind in (
            "title", "line_art", "subtitle", "text", "vector", "labels", "progress"
        ):
            kind = "editable"
        elif kind in ("image", "screenshot"):
            kind = "evidence"
        elif kind in ("recording", "screen_recording", "screen_capture"):
            kind = "screen"
        elif not kind:
            observed = (hints or {}).get((view, name), set())
            kind = next(iter(observed)) if len(observed) == 1 else "unknown"
        if kind not in ("screen", "evidence", "footage", "editable"):
            kind = "unknown"
        yield _region(view, name, kind, slot, span)
    if "aroll" in layout:
        yield _region(view, "aroll", "footage", layout["aroll"])


def route(flow, status, observations=None):
    """An advisory side path. Never change the stage graph, project, or source media."""
    report = dict(invoked=False, rendered=False, approval=False, items=[], pending=[])
    if status["goal"] not in ("compose", "review") or status["profile"] != "master":
        return dict(report, reason="仅高清合成工程自动分流，预览与单项工作沿用原流程")
    stages = status["stages"]
    if stages["roughcut"]["status"] != "passed" or status["source"]["status"] != "verified":
        return dict(report, reason="待原片与粗剪就绪")
    rules = runpy.run_path(str(MODULE / "scripts/policy.py"))
    inspect = rules["decisions"]
    hints, manual = {}, {}
    if observations is not None:
        from module_io import load as strict_load

        manual = inspect(strict_load(observations))
        for view, name, kind in manual:
            if kind != "presenter":
                hints.setdefault((view, name), set()).add(kind)
    # Layout boxes alone do not identify their content. Only use the chosen
    # type of a current storyboard entry, never a layout mode, topic or filename.
    board = flow.root / "分镜.json"
    if stages.get("storyboard", {}).get("status") == "passed" and board.is_file():
        require(not board.is_symlink(), "分镜类型核对不接受链接")
        for shot in load(board):
            chosen = {"line_art": "editable", "evidence": "evidence"}.get(shot.get("pick"))
            if chosen:
                for view in flow.project["canvases"]:
                    hints.setdefault((view, shot["id"]), set()).add(chosen)
    rows = []
    for view in flow.project["canvases"]:
        if stages["layout:" + view]["status"] != "passed":
            report["pending"].append(view)
            continue
        layout = load(flow.root / view / "版式.json")[view]
        rows.extend(regions(view, layout, hints))
    if not rows and observations is None:
        return dict(report, reason="等待版式或本次实测区域")
    # Unknown material must not be sent to Enhance, even if the pixel counts
    # suggest a confident keep/plan decision. Ask for a typed observation first.
    known = [row for row in rows if row["kind"] != "unknown"]
    decisions = inspect(dict(schema=1, items=known))
    for row in rows:
        if row["kind"] == "unknown":
            key = row["view"], row["id"], row["kind"]
            require(key not in decisions, "内容槽重复 " + row["id"])
            decisions[key] = dict(row, action="inspect",
                                  reason="内容类型待核，请核对分镜选项或用 quality --input 补充素材类型和实测裁区")
    if manual:
        for key, row in manual.items():
            view = row["view"]
            require(view in flow.project["canvases"], "观察记录不属于本期画幅")
            if key in decisions:
                original = decisions[key]
                for field in ("source", "target", "frames"):
                    if row.get(field) is not None and original.get(field) is not None:
                        require(original[field] == row[field], "手填区域与当前版式不符 " + field)
                    elif row.get(field) is None and field in original:
                        row[field] = original[field]
            raw = {k: v for k, v in row.items() if k not in ("action", "reason")}
            if raw.get("target"):
                require(all(x <= y for x, y in zip(raw["target"], MASTER_CANVASES[view])),
                        "目标区域超过当前画布")
            decisions.update(inspect(dict(schema=1, items=[raw])))
    low = [{k: v for k, v in row.items() if k not in ("action", "reason")}
           for row in decisions.values() if row["action"] == "plan"]
    if low:
        result = subprocess.run(
            [sys.executable, "-B", str(MODULE / "scripts/run.py"), "-"],
            input=json.dumps(dict(schema=1, items=low)),
            text=True, capture_output=True, timeout=10,
        )
        require(result.returncode == 0, result.stderr.strip() or "画质建议未生成")
        answer = json.loads(result.stdout)
        require(answer["skill"] == "jacob-enhance" and answer["rendered"] is False
                and answer["approval"] is False and len(answer["items"]) == len(low),
                "增强模块应只返回本次低清区域的建议")
        for before, after in zip(low, answer["items"]):
            key = rules["identify"](before)
            require(after["action"] == "plan" and all(after[k] == v for k, v in before.items()),
                    "增强建议与本次输入不符")
            decisions[key]["advice"] = after["advice"]
        report["invoked"] = True
    report["items"] = list(decisions.values())
    return report
