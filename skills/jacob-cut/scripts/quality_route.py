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


def regions(view, layout):
    """Source dimensions describe the actual crop, never the full recorded desktop."""
    for scene in layout.get("scenes", []):
        slot = scene.get("presenter")
        if slot:
            yield dict(view=view, id=scene["id"], kind="presenter",
                       source=slot.get("source"), target=[slot["w"], slot["h"]],
                       frames=[scene["start_frame"], scene["end_frame"]])
    if "aroll" in layout:
        slot = layout["aroll"]
        crop = slot.get("crop_src")
        yield dict(view=view, id="aroll", kind="footage",
                   source=crop[2:4] if crop else None, target=[slot["w"], slot["h"]])


def route(flow, status, observations=None):
    """An advisory side path. Never change the stage graph, project, or source media."""
    report = dict(invoked=False, rendered=False, approval=False, items=[], pending=[])
    if status["goal"] not in ("compose", "review") or status["profile"] != "master":
        return dict(report, reason="仅高清合成工程自动分流，预览与单项工作沿用原流程")
    stages = status["stages"]
    if stages["roughcut"]["status"] != "passed" or status["source"]["status"] != "verified":
        return dict(report, reason="待原片与粗剪就绪")
    rows = []
    for view in flow.project["canvases"]:
        if stages["layout:" + view]["status"] != "passed":
            report["pending"].append(view)
            continue
        layout = load(flow.root / view / "版式.json")[view]
        rows.extend(regions(view, layout))
    if not rows and observations is None:
        return dict(report, reason="等待版式或本次实测区域")
    rules = runpy.run_path(str(MODULE / "scripts/policy.py"))
    inspect = rules["decisions"]
    decisions = inspect(dict(schema=1, items=rows))
    if observations is not None:
        from module_io import load as strict_load

        for key, row in inspect(strict_load(observations)).items():
            view = row["view"]
            require(view in flow.project["canvases"], "观察记录不属于本期画幅")
            if key in decisions:
                original = decisions[key]
                for field in ("source", "target", "frames"):
                    if field in row and original.get(field) is not None:
                        require(original[field] == row[field], "手填区域与当前版式不符 " + field)
                    elif field not in row and field in original:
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
