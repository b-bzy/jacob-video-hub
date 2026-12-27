"""Remove inherited source chapters from a preview without re-encoding its picture or sound."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from check_plan import require
from shadow import sha
from workflow_dependencies import fingerprint, lock
from workflow_project import load, save

VIEWS = ("horizontal", "vertical", "xiaohongshu")
DROP_CHAPTERS = ("-map_chapters", "-1")


def inspect(path, *, packets=False):
    query = ["ffprobe", "-v", "error", "-show_chapters", "-show_streams"]
    if packets:
        query += ["-show_packets", "-show_data_hash", "sha256"]
    keys = (
        "stream=index,codec_type,codec_tag_string,codec_name,time_base,extradata_hash,"
        "channels,sample_rate,width,height,pix_fmt,sample_aspect_ratio,color_range,"
        "color_space,color_primaries,color_transfer,nb_frames,start_time,duration"
        ":chapter=id,start_time,end_time:chapter_tags=title"
    )
    if packets:
        keys += ":packet=stream_index,pts,dts,duration,size,flags,data_hash"
    return json.loads(
        subprocess.check_output([*query, "-show_entries", keys, "-of", "json", path])
    )


def require_plain(doc):
    require(
        [s["codec_type"] for s in doc["streams"]] == ["video", "audio"]
        and not doc.get("chapters"),
        "本地审看片应仅保留画面和声音，不能带入旧章节或额外轨道",
    )


def check_av(movie):
    require_plain(inspect(movie))


def compare(before, after):
    old = inspect(before, packets=True)
    new = inspect(after, packets=True)
    require_plain(new)
    require(
        old["chapters"]
        and [s["codec_type"] for s in old["streams"][:2]] == ["video", "audio"]
        and all(
            s["codec_type"] == "data" and s.get("codec_tag_string") == "text"
            for s in old["streams"][2:]
        ),
        "本修正只适用于继承了原片章节的单音轨试剪",
    )
    require(old["streams"][:2] == new["streams"], "音视频编码参数或起止时间不同")
    packets = [p for p in old["packets"] if p["stream_index"] in (0, 1)]
    require(
        {p["stream_index"] for p in packets} == {0, 1}
        and all("data_hash" in p for p in packets)
        and packets == new["packets"],
        "音视频包或时间戳改变",
    )
    return {
        "before": sha(before),
        "after": sha(after),
        "removed": old["chapters"],
        "streams": fingerprint(new["streams"]),
        "packets": len(packets),
        "packet_sha256": fingerprint(packets),
    }


def rewrap(before, after):
    require(not after.exists(), "请保留原有版本")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            before,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            *DROP_CHAPTERS,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            after,
        ],
        check=True,
    )
    return compare(before, after)


def study_basis(base, case, profile):
    """Only a verified container-only child can reuse studies of its parent."""
    current = (base / case[profile][0]).resolve()
    if not case.get("study_source"):
        return sha(current / "test.json")
    old = (base / case["study_source"][profile]).resolve()
    require(
        old != current
        and all(p.is_relative_to(base.resolve()) for p in [old, current]),
        "试排上游位置错误",
    )
    a, b = [load(t / "test.json") for t in (old, current)]
    record = load(current / "封装核对.json")
    require(
        record["kind"] == "discard-source-chapters"
        and record["approval"] is False
        and record["source_test"] == sha(old / "test.json")
        and b["container_proof"] == sha(current / "封装核对.json")
        and a["profile"] == b["profile"] == profile
        and a["runs"] == b["runs"]
        and a["case"] == b["case"]
        and all(t["approval"] is False and not t.get("golden") for t in [a, b]),
        "旧试排与本次封装修正的来源不同",
    )
    for name in (
        "speech.mp4",
        "shot.json",
        "稿件核对.json",
        "layout.json",
        "chapters.json",
        "mix.json",
    ):
        require(
            sha(old / name) == sha(current / name), "封装之外的试剪输入有变 " + name
        )
    caption = "sub.json" if (old / "sub.json").is_file() else "subtitle.json"
    require(sha(old / caption) == sha(current / caption), "字幕请求改变")
    for view in VIEWS:
        evidence = record["views"][view]
        movies = [t / profile / view / "审看.mp4" for t in (old, current)]
        require(
            evidence["before"] == a["results"][view]["sha256"]
            and evidence["after"] == b["results"][view]["sha256"]
            and compare(*movies) == evidence,
            "试排的底片、声音或正文时间被替换 " + view,
        )
    return record["source_test"]


def repair(src, dst):
    from audit_board import audit
    from audit_effects import inspect as sound
    from layout_render import audit_portrait
    from rehearsal_evidence import restore_runs
    from shadow import launch

    src, dst = src.resolve(), dst.resolve()
    state = load(src / "test.json")
    profile = state["profile"]
    require(
        not dst.exists()
        and not dst.is_relative_to(src)
        and state["approval"] is False
        and not state.get("golden")
        and profile in ("preview", "master")
        and "container_proof" not in state
        and state["results"] == load(src / profile / "report.json"),
        "从未经批准的原试剪另建目录",
    )
    runs = restore_runs(src)
    require(
        state["runs"] == {k: v.name for k, v in runs.items()},
        "技术记录与实际运行不一致",
    )
    for view in VIEWS:
        movie = src / profile / view / "审看.mp4"
        require(
            sha(movie) == state["results"][view]["sha256"]
            and inspect(movie)["chapters"],
            "预期的原片或继承章节缺失 " + view,
        )
    require(not (src / "确认.json").exists(), "禁止复制确认")
    # Copy the test inputs and exact upstream runs, never the old review store.
    dst.mkdir(parents=True)
    for name in (
        "speech.mp4",
        "shot.json",
        "稿件核对.json",
        "layout.json",
        "mix.json",
        "chapters.json",
        "story.json",
        "recipe.json",
        "voice.json",
        "roughcut.json",
        "sub.json",
        "subtitle.json",
        "案例筛选.json",
        "对源.json",
        "timing.json",
        "线稿对应原声.wav",
        "线稿时段人声.wav",
        "音效对话.json",
    ):
        item = src / name
        if item.is_file():
            shutil.copyfile(item, dst / name)
    for folder in runs.values():
        shutil.copytree(folder, dst / folder.relative_to(src))
    shutil.copytree(src / "broll/objects", dst / "broll/objects")
    save(dst / "runs.json", {k: str(dst / p.relative_to(src)) for k, p in runs.items()})
    restore_runs(dst)
    require(sound(dst) == load(src / "音效对话.json"), "实际音轨或音效变化")
    record = {
        "kind": "discard-source-chapters",
        "approval": False,
        "source_test": sha(src / "test.json"),
        "original_lock": state["lock"],
        "scope": "仅重新封装审看片。正文进度条保留，未继承任何真人结论。",
        "views": {},
    }
    for name in VIEWS:
        view = src / profile / name
        out = dst / profile / name
        out.mkdir(parents=True)
        for f in view.iterdir():
            if f.is_file() and f.name not in (
                "审看.mp4",
                "review.json",
                "主板实测.json",
                "人物窗实测.json",
            ):
                shutil.copyfile(f, out / f.name)
        movie = out / "审看.mp4"
        record["views"][name] = rewrap(view / movie.name, movie)
        report = state["results"][name]
        prev = view / "check/runs" / report["review"]
        previous = load(prev / "output/result.json")
        require(
            previous["status"] == "awaiting_review"
            and previous["sha256"] == report["sha256"],
            "原技术检查不匹配",
        )
        req = load(prev / "request.json")
        req.update(media=str(movie), expected_sha=sha(movie))
        save(out / "review.json", req)
        new = launch(
            "cut-review",
            out / "review.json",
            out / "check",
            parent=prev.name,
            reason="去除源文件遗留的章节，逐包核对声音和画面",
        )
        require(new["status"] == "awaiting_review", "封装后需重查")
        report.update(review=new["run"], sha256=sha(movie), status=new["status"])
        if name != "horizontal":
            plan = load(out / "版式.json")[name]
            n = req["frames"]
            camera = audit_portrait(
                movie,
                dst / "speech.mp4",
                plan,
                load(dst / "layout.json")["crops"]["face"],
                n,
                {0, n // 2, n - 1, *req["check_frames"]},
            )
            require(
                not camera["bad_frames"] and camera == report["portrait"],
                "人物在换封装后变化",
            )
            save(out / "人物窗实测.json", camera)
    audit(dst, profile)
    save(dst / profile / "report.json", state["results"])
    save(dst / profile / "chapters.json", load(dst / "chapters.json"))
    save(dst / profile / "runs.json", load(dst / "runs.json"))
    save(dst / "封装核对.json", record)
    state.pop("elapsed", None)
    state.pop("durations", None)
    state.update(
        lock=lock(), container_proof=sha(dst / "封装核对.json"), approval=False
    )
    save(dst / "test.json", state)
    return record


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    print(json.dumps(repair(**vars(p.parse_args())), ensure_ascii=False, indent=2))
