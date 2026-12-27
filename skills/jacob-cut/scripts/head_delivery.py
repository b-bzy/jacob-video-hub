"""Optional full-frame opening, versioned separately by the Head specialist."""

import json
from fractions import Fraction
from pathlib import Path

from check_plan import require
from partner_trial import RELEASES, invoke, package as partner_package
from workflow_project import load, save

HEAD_COMMIT = RELEASES["head"]["commit"]
HEAD_PACKAGE = RELEASES["head"]["content"]
ZOOMS = ("lock140", "lock140-1.5s", "lock140-3s")
CHOICES = {
    "01",
    "02",
    "03",
    "04",
    "05",
    "06",
    "07",
    "vlog-curtain",
    "01-slow-push",
    "02-beat-morph",
    "03-iris",
    "04-back-title",
    "05-text-first",
    "06-flash",
    "07-asong-b",
    "replace-preview",
    "delayed-preview",
    "standalone",
}
ASSETS = [
    "record.json",
    "request.json",
    "result.json",
    "head.mp4",
    "head.mp4.json",
    "片头.json",
]


def visual_only(style):
    if style:
        require(
            not any(
                str(style.get(k)) in CHOICES
                for k in ("mode", "effect", "style", "preset", "choice")
            ),
            "创意片头只做试映，不能自动接入已锁正文",
        )
    if not style or style.get("mode") != "lock_zoom":
        return False
    require(
        set(style) == {"mode", "directory", "source", "scene", "preset"}
        and style["preset"] in ZOOMS
        and style["scene"] in ("talking_head", "screen_plus", "board_rebuild")
        and Path(style["directory"]).is_absolute()
        and style["source"],
        "等长变焦需明确模块目录、正文源、场景和预设，不可添加声音事件",
    )
    return True


def package(repo):
    return partner_package("head", repo)[1]


def call(repo, *args):
    return invoke("head", *args, repo=repo, zoom=True)


def trial(x, out):
    from shadow import sha

    directory = Path(x["directory"]).resolve()
    require(x["package"] == HEAD_PACKAGE and x["module"] == "head", "不是指定的片头包")
    require(
        set(x)
        == {
            "schema",
            "module",
            "source",
            "source_sha256",
            "frames",
            "body_frames",
            "fps",
            "preset",
            "scene",
            "directory",
            "package",
            "script_sha256",
            "preset_sha256",
        },
        "请按片头示例提交声明过的输入",
    )
    package(directory)
    require(
        sha(directory / "scripts/opening_zoom.py") == x["script_sha256"],
        "锁场引擎已变更",
    )
    require(
        x["preset"] in ZOOMS
        and sha(directory / "presets" / (x["preset"] + ".json")) == x["preset_sha256"],
        "片头预设变更",
    )
    request = {
        k: x[k]
        for k in (
            "schema",
            "source",
            "source_sha256",
            "frames",
            "body_frames",
            "fps",
            "preset",
            "scene",
        )
    }
    request["source"] = str(Path(request["source"]).resolve(strict=True))
    save(out / "head-input.json", request)
    bundle = out / "head"
    rec = call(directory, "run", out / "head-input.json", bundle)
    result = call(directory, "verify", bundle)
    require(
        rec["approval"] is False
        and rec["status"] == result["status"] == "awaiting_review"
        and result["delivery"] is False,
        "片头预演不得登记通过",
    )
    plan = load(bundle / "片头.json") | {"asset": "head/head.mp4"}
    save(out / "片头.json", plan)
    return {
        "window": plan,
        "status": "awaiting_review",
        "approval": False,
        "source": result["source_sha256"],
        "body_frames": x["body_frames"],
        "run_id": rec["id"],
        "review_frames": result["check_frames"],
        "copied_packets": result["audio_packets"],
    }


def inspect(root, style, clock, digest):
    from workflow_checks import media

    plan = load(root / "片头.json")
    fps = Fraction(str(clock["fps"]))
    total = clock["frames"]
    rel = plan["asset"]
    asset = (root / rel).resolve(strict=True)
    require(
        asset.is_relative_to(root.resolve()) and asset.is_file(), "片头文件必须在工程内"
    )
    a, b = [Fraction(str(plan[key])) * fps for key in ("in", "out")]
    frames = round(b) - round(a)
    require(
        0 <= a < b
        and b <= total + Fraction(1, 1000)
        and frames > 0
        and all(abs(t - round(t)) <= Fraction(1, 1000) for t in (a, b)),
        "片头入出秒和正文帧不符",
    )
    media(asset, fps, frames, audio=False)
    require(
        not any(
            str(plan.get(k)) in CHOICES
            for k in ("mode", "effect", "style", "preset", "choice")
        ),
        "片头试映需重新规划开场，禁止借用旧版交接",
    )
    require(
        not (asset.name == "preview.mp4" and (asset.parent / "record.json").exists()),
        "试映文件不能直接替换正文",
    )
    if not visual_only(style):
        require(
            plan.get("effect") not in ZOOMS and style.get("preset") not in ZOOMS,
            "锁场变焦需按 lock_zoom 接收同版记录",
        )
        return [rel]
    require(a == 0 and rel == "head/head.mp4", "锁场片头只能替换开头的等长窗口")
    source = (root / style["source"]).resolve(strict=True)
    require(
        source.is_relative_to(root.resolve()) and source != asset and source.is_file(),
        "片头正文源须是工程内另一份母版",
    )
    bundle = root / "head"
    review = bundle / "review.json"
    files = ["head/" + f for f in [*ASSETS, "review.json"]]
    for f in files:
        path = (root / f).resolve()
        require(
            path.is_relative_to(root.resolve()) and path.is_file(),
            "片头缺本版复核或交接文件 " + f,
        )
    repo = Path(style["directory"])
    result = call(repo, "verify", bundle, "--source", source)
    require(
        result["source_sha256"] == digest(source)
        and result["asset_sha256"] == digest(asset)
        and result["body_frames"] == total
        and result["frames"] == frames
        and Fraction(result["fps"]) == fps
        and result["scene"] == style["scene"]
        and result["preset"] == style["preset"]
        and plan == load(bundle / "片头.json") | {"asset": rel},
        "本次窗口、场景、母版或片头交接与计划不符",
    )
    verdict = call(repo, "check-review", bundle, review, "--source", source)
    require(
        verdict["decision"] == "reviewed" and verdict["approval"] is False,
        "本版片头尚未复核或已退回，保留原画，核实取景与接缝后再决定",
    )
    return files + [style["source"]]


def request(repo, source, scene, preset, fps, body_frames, frames):
    from shadow import sha

    require(preset in ZOOMS, "不支持该片头预设")
    package(repo)
    return dict(
        schema=1,
        module="head",
        source=str(source.resolve(strict=True)),
        source_sha256=sha(source),
        scene=scene,
        preset=preset,
        fps=fps,
        body_frames=body_frames,
        frames=frames,
        directory=str(repo.resolve()),
        package=HEAD_PACKAGE,
        script_sha256=sha(repo / "scripts/opening_zoom.py"),
        preset_sha256=sha(repo / "presets" / (preset + ".json")),
    )


if __name__ == "__main__":
    import argparse
    from check_plan import ERRORS

    parser = argparse.ArgumentParser(
        description="从剪辑记录生成头部窗口请求，输出到新文件"
    )
    for name in ("repo", "source", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--scene",
        required=True,
        choices=("talking_head", "screen_plus", "board_rebuild"),
    )
    parser.add_argument("--preset", required=True, choices=ZOOMS)
    parser.add_argument("--fps", required=True)
    parser.add_argument("--body-frames", type=int, required=True)
    parser.add_argument("--frames", type=int, required=True)
    a = parser.parse_args()
    try:
        data = request(
            a.repo, a.source, a.scene, a.preset, a.fps, a.body_frames, a.frames
        )
        with a.output.open("x", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
    except ERRORS as exc:
        parser.exit(2, "退回 " + str(exc) + "\n")
