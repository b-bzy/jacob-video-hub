"""Read a single-shot rehearsal without inheriting a previous project's authority."""

from fractions import Fraction
from pathlib import Path

from check_plan import require, verify
from rehearsal_evidence import VIEWS, restore_runs
from shadow import sha
from workflow_project import load


def check_cues(expected, cues, fps):
    require(
        len(expected) == len(cues)
        and len(cues) > 0
        and all(
            [a, b, text]
            == [round(c["start"] * float(fps)), round(c["end"] * float(fps)), c["text"]]
            for (_, a, b, text), c in zip(expected, cues)
        ),
        "稿件与字幕请求的文字、顺序或时点不同",
    )


def check_identity(trial, sealed, measurements, source, ids):
    require(
        all(x["approval"] is False for x in (trial, sealed, measurements))
        and not trial.get("golden"),
        "只接收未批准的试剪，禁止带入审核结论",
    )
    require(trial["runs"] == sealed["run_ids"] == ids, "试剪与证据的运行编号不同")
    require(sha(source) == sealed["source"], "原片不是本次试剪的素材")
    require(trial["profile"] in ("preview", "master"), "未知试剪画质")


def read_inputs(root, proof, source, font):
    runs = restore_runs(root)
    test = load(root / "test.json")
    sealed = load(proof / "待审版本.json")
    measurements = load(proof / "复验结果.json")
    check_identity(
        test, sealed, measurements, source, {k: p.name for k, p in runs.items()}
    )
    profile = test["profile"]
    layout = load(runs["layout"] / "request.json")
    require(layout["profile"] == profile, "原始布局与试剪画质不符")
    brief, rows, version, _ = verify(proof / "任务.json", proof / "分镜.json")
    require(
        version == measurements["version"] == sealed["version"]
        and brief["source"] == sealed["source"]
        and brief["timeline"]
        == {"file": "正文.json", "sha256": sha(proof / "正文.json")},
        "试剪正文、证据与分镜版本不符",
    )
    require(
        len(rows) == 1
        and rows[0]["pick"] == "line_art"
        and brief["edit_mode"] == "board_rebuild",
        "仅支持单镜线稿、重新排版的试剪",
    )
    row = rows[0]
    shot = load(runs["broll"] / "input.json")
    old = load(runs["broll"] / "run.json")
    require(
        shot == load(root / "shot.json")
        and shot["shot"] == row["id"]
        and old["status"] == "verified-preview"
        and old["id"] == runs["broll"].name
        and old.get("confirmation") is None,
        "试剪镜头或状态不符",
    )
    require(sha(font) == old["objects"]["font"], "字体与试剪不符")
    expected = ["assets/overlay.mov", "assets/keys.wav", "assets/paper.wav"]
    require([row["asset"], *row["sounds"]] == expected, "试剪素材路径或顺序变化")
    op = next(o for o in row["options"] if o["type"] == "line_art")
    sketches = ["assets/still.png"] + [
        f"assets/beat-{i + 1:02d}.png" for i in range(len(shot["beats"]))
    ]
    require([op["sketch"], *op["frames"]] == sketches, "逐拍草图路径或数量不符")
    for rel in expected + [sketches[0]]:
        require(
            sha(proof / rel) == old["outputs"][Path(rel).name],
            "试剪复核素材已换 " + rel,
        )

    clock = load(proof / "正文.json")
    fps = Fraction(str(clock["fps"]))
    chapter = load(root / "chapters.json")
    require(
        all(
            chapter.get(k) == clock.get(k)
            for k in ("fps", "frames", "chapters", "seed", "highlights")
        ),
        "章节或进度轨种子有变",
    )
    checked = load(root / "稿件核对.json")
    subtitle = load(runs["subtitle"] / "request.json")
    check_cues(checked["cues"], subtitle["cues"], fps)
    speech = sha(root / "speech.mp4")
    require(
        speech == load(runs["mix"] / "run.json")["sources"]["source"],
        "人像底片与混音记录不符",
    )
    if "roughcut" in runs:
        raw = load(runs["roughcut"] / "output/result.json")
        require(
            raw["words"] == clock["words"] == subtitle["words"]
            and raw["edits"] == clock["edits"]
            and raw["frames"] == clock["frames"]
            and speech == sha(runs["roughcut"] / "output/底片.mp4")
            and sealed["source"]
            == checked["source_sha256"]
            == load(runs["roughcut"] / "run.json")["sources"]["source"]
            and "voice" in runs,
            "试剪剪口、原片、底片、人声或原话版本有变",
        )
    else:
        require(
            "voice" not in runs
            and test["case"]["master_sha256"] == sealed["source"]
            and clock["timing_basis"] == "原稿句级字幕"
            and clock["words"]
            == [
                [float(a / fps), float(b / fps), text]
                for _, a, b, text in checked["cues"]
            ]
            and len(clock["edits"]) == 1
            and clock["edits"][0]["source"] == "已混音横屏版"
            and clock["edits"][0]["in"] == float(checked["source_frame"] / fps)
            and clock["edits"][0]["out"]
            == float((checked["source_frame"] + clock["frames"]) / fps),
            "混音版来源、台词或镜头窗口不符",
        )
        clock["edits"][0]["source"] = source.name

    report = load(root / profile / "report.json")
    movies = {}
    for view in VIEWS:
        src = root / profile / view
        movies[view] = sha(src / "审看.mp4")
        result = measurements["views"][view]
        require(
            result["status"] == "awaiting_review"
            and report[view]["sha256"] == movies[view] == result["media"]
            and result["frames"] == clock["frames"],
            "试剪视频或待审信息不同 " + view,
        )
        require(
            load(src / "版式.json")[view]
            == load(runs["layout"] / view / "版式.json")[view],
            "试剪与原始版式不符 " + view,
        )
        if view != "horizontal":
            require(
                load(src / "局部.json")["source"] == speech, "人物源与底片不同 " + view
            )
    return (
        runs,
        clock,
        brief,
        row,
        sketches,
        {
            "profile": profile,
            "trial_version": version,
            "run_ids": sealed["run_ids"],
            "source": sealed["source"],
            "movies": movies,
            "timing_basis": clock["timing_basis"],
            "isolated_voice": "voice" in runs,
        },
    )
