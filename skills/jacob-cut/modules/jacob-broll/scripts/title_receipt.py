"""Read-only matching of an MP4 to its original project and encoded hand-lettering checks."""

import hashlib
import subprocess
from pathlib import Path
from title_plan import need, load


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def audio_digest(path):
    return subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            path,
            "-map",
            "0:a:0",
            "-c:a",
            "copy",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ],
        text=True,
    ).strip()


def locate(movie):
    """Do not guess by filename alone, and never execute the project's Python files."""
    current = digest(movie)
    receipt = movie.parent / "结果.json"
    if receipt.is_file():
        result = load(receipt)
        for view, data in result.get("videos", {}).items():
            if data.get("sha256") == current:
                need(
                    data.get("passed")
                    and result.get("state") == "checked"
                    and view in result["layers"],
                    "此视频仍有未决文字检查",
                )
                for f, token in result["files"].items():
                    path = movie.parent / f
                    need(
                        path.resolve().is_relative_to(movie.parent)
                        and path.is_file()
                        and digest(path) == token,
                        "本批次文字或视频已变化",
                    )
                from title_video import verify_batch

                verified = verify_batch(movie.parent, view)
                need(verified["sha256"] == current, "影片与实际复测版本不匹配")
                return movie.parent / "字效清单.json", {
                    "view": view,
                    "sha256": current,
                    "report": str(receipt),
                    "mode": "batch",
                    "motion_rechecked": {
                        "keys": verified["keys"],
                        "markers": len(verified["cards"]),
                    },
                    "fps": result["videos"][view]["fps"],
                    "frames": data["body_frames"],
                    "count": len(data["cards"]),
                    "keys": result["keys"],
                }
    for path in sorted((movie.parent / "过程文件").glob("*/正式交付核对.json")):
        doc = load(path)
        for item in doc.get("videos", []):
            if item.get("sha256") == current:
                folder = path.parent
                view = item["view"]
                need(
                    Path(view).name == view and view not in (".", ".."), "画幅记录无效"
                )
                record = load(folder / "画面实测" / (view + ".json"))
                mix = load(folder / "键声核验.json")
                need(
                    record["sha256"] == current
                    and record["passed"]
                    and not record["anomalies"],
                    "原导出字效核验未通过或版本变化",
                )
                need(
                    digest(folder / "字效清单.json")
                    == mix["original_files"]["字效清单.json"],
                    "字效清单和混音记录不一致",
                )
                need(
                    digest(folder / "字轨" / view / "track.json")
                    == record["track_sha256"],
                    "实际画幅时间轴已变化",
                )
                need(
                    digest(folder / "交付人声.m4a") == mix["outputs"]["交付人声.m4a"]
                    and item["audio"]
                    == audio_digest(movie)
                    == audio_digest(folder / "交付人声.m4a"),
                    "实片音频与已验收键声混音不同",
                )
                return folder, {
                    "view": view,
                    "sha256": current,
                    "report": str(path),
                    "mode": "delivery",
                    "movie_path": str(movie),
                    "cover_frames": record["cover_frames"],
                    "fps": mix["fps"],
                    "frames": record["body_frames"],
                    "count": record["cards"],
                    "keys": record["letter_onsets"],
                    "markers": record["marker_onsets"],
                    "checked_frames": record["checked_frames"],
                }
    raise ValueError(
        "没有匹配这条 MP4 的字效验收记录。请从可编辑工程或画面逐章识别，不能判定效果已加入。"
    )


def confirm(evidence, summary, root):
    need(
        summary["state"] == "planned"
        and summary["count"] == evidence["count"]
        and summary["keys"] == evidence["keys"],
        "清单和成片标题数量不一致",
    )
    if evidence["mode"] == "delivery":
        groups = load(root / "画面实测" / (evidence["view"] + ".json"))["groups"]
        mix = load(root / "键声核验.json")
        keyed = {r["id"]: r for r in mix["cards"]}
        need(
            len(keyed) == len(groups) == summary["count"] == evidence["markers"],
            "黄线、字板或声音有遗漏",
        )
        for cue in summary["titles"]:
            g = groups[cue["id"]]
            need(
                g["lines"] == cue["lines"]
                and g["start"] == cue["start"]
                and g["frames"] == cue["frames"]
                and g["yellow_expected"] == cue["underline"]
                and g["yellow_start"] == cue["underline"][0]
                and [x[0] for x in g["events"]]
                == cue["keys"]
                == keyed[cue["id"]]["absolute_keys"],
                "实测画面、轻键声和清单不匹配 " + cue["id"],
            )
        from title_motion import verify_png_track

        path = Path(evidence["movie_path"])
        evidence["motion_rechecked"] = verify_png_track(
            path, root, evidence["view"], summary, evidence["cover_frames"]
        )
        need(digest(path) == evidence["sha256"], "实测途中成片已变化")
    summary.update(state="verified_record", evidence=evidence)
