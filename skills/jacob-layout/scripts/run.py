"""One immutable semantic layout trial, independent of the editor."""

import sys
from pathlib import Path

import semantic_layout as layout
from trial_io import cli, identity, need, read, runtime, schema, sha, write

NAME = "jacob-layout"
PREFIX = ""
FILES = ("版式.json",)
CHECKS = ("presenter", "captions", "focus", "navigation")


def project(
    clock, scenes, view, profile, settings, presenter_size=None, *, case, reason
):
    request = {
        "schema": 1,
        "case": case,
        "reason": reason,
        "clock": {
            "fps": clock["fps"],
            "frames": clock["frames"],
            "chapters": [
                {"start": r["start"], "name": r["name"]} for r in clock["chapters"]
            ],
        },
        "scenes": scenes,
        "view": view,
        "profile": profile,
        "settings": settings,
    }
    if presenter_size is not None:
        request["presenter_size"] = presenter_size
    schema("input", request)
    return request


def prepare(request, root=None):
    view = request["view"]
    scenes = request["scenes"]
    clock = request["clock"]
    settings = layout.validate_settings(view, request["settings"])
    track = layout.compile_track(
        clock, scenes, view, request["profile"], settings, request.get("presenter_size")
    )
    for s in track["scenes"]:
        presenter = s["presenter"]
        if s["mode"] in ("P4", "P5"):
            need(
                presenter is None,
                "精看或章节镜头须撤去讲者窗口 " + s["id"],
            )
        else:
            need(
                presenter
                and presenter["fit"] == "contain"
                and presenter["mask"] == "none",
                "缺人像或轮廓不符 " + s["id"],
            )
            w, h = presenter["source"]
            need(
                abs(w * presenter["h"] - h * presenter["w"]) <= max(w, h),
                "人物拉伸 " + s["id"],
            )
    return {"environment": runtime(), "settings": settings, "track": track}


def check_frames(track):
    points = set()
    for row in track["scenes"] + track["backgrounds"]:
        a, b = row["start_frame"], row["end_frame"]
        points.update((a, (a + b - 1) // 2, b - 1))
    return sorted(points)


def render(request, root, dest, plan):
    write(dest / "版式.json", {request["view"]: plan["track"]})


def inspect(request, root, dest, plan):
    track = plan["track"]
    path = dest / "版式.json"
    need(
        identity(read(path)) == identity({request["view"]: track}),
        "坐标、背景、帧段或文稿与重算不一致",
    )
    result = {
        k: track[k]
        for k in (
            "frames",
            "layout",
            "canvas",
            "fps",
            "profile",
            "scenes",
            "backgrounds",
            "phone_review",
        )
    }
    return result | {
        "schema": 1,
        "case": request["case"],
        "reason": request["reason"],
        "check_frames": check_frames(track),
        "asset_sha256": sha(path),
        "inputs_sha256": identity(request),
        "settings": plan["settings"],
        "status": "awaiting_review",
        "approval": False,
        "delivery": False,
    }


def commands(cmds):
    q = cmds.add_parser("bind")
    q.add_argument("input", type=Path)
    q.add_argument("request", type=Path)
    q.add_argument("--case", required=True)
    q.add_argument("--reason", required=True)
    q.add_argument("--view", required=True, choices=tuple(layout.GEOMETRY))
    q.add_argument("--profile", required=True, choices=("preview", "master"))
    q.add_argument("--style", type=Path, default=layout.ROOT / "presets/style.json")


def extra(a):
    doc = read(a.input)
    style = read(a.style)
    opts = layout.with_progress(style["layouts"][a.view], style.get("progress",{}))
    req = project(
        doc,
        doc["scenes"],
        a.view,
        a.profile,
        opts,
        doc.get("presenter_size"),
        case=a.case,
        reason=a.reason,
    )
    plan = prepare(req)
    write(a.request, req)
    return {
        "request": identity(req),
        "check_frames": check_frames(plan["track"]),
        "approval": False,
    }


if __name__ == "__main__":
    cli(sys.modules[__name__])
