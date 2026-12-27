"""Whole-timeline Jacob handwriting. Input is a title layer sheet or an editable project."""

import hashlib
import json
import tempfile
from fractions import Fraction
from pathlib import Path

import handwriting
import title_plan
from title_plan import load, need, scan, schedule, sizes_for, VIEWS


def arguments(parser):
    parser.add_argument(
        "source", type=Path, help="工程目录、字效清单或含计时标题的 JSON"
    )
    parser.add_argument("output", nargs="?", type=Path, help="新目录，缺省在工程旁创建")
    parser.add_argument(
        "--scan-only", action="store_true", help="只扫描，打印全片清单和待处理项"
    )
    parser.add_argument(
        "--layers-only", action="store_true", help="只出透明轨与键声，不导出 MP4"
    )
    parser.add_argument("--voice", type=Path, help="与正文零点对齐的原人声")
    parser.add_argument("--fonts", type=Path, help="Excalidraw 字体目录")
    parser.add_argument(
        "--video", type=Path, help="已留出字板位置且未混入本次键声的底稿"
    )
    parser.add_argument("--canvas", choices=VIEWS, default="horizontal")
    parser.add_argument(
        "--box",
        nargs=4,
        type=int,
        metavar=("X", "Y", "W", "H"),
        help="本版共用安全文字区",
    )
    parser.add_argument("--cover-frames", type=int, choices=[0, 1], default=0)
    parser.add_argument(
        "--paper", help="覆盖旧静态文字的纯色底，如 #EFF5F6；省略时只叠透明文字"
    )
    parser.add_argument("--fps", type=Fraction)
    parser.add_argument("--frames", type=int)
    parser.add_argument(
        "--verify", type=Path, help="重查已生成的批次和实际输出，拒绝过期清单"
    )


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def plan_for(args):
    path = args.source.resolve(strict=True)
    evidence = None
    if path.is_file() and path.suffix.lower() != ".json":
        from title_receipt import locate

        need(
            args.scan_only,
            "请用 --scan-only 核对已交付 MP4。制作新版本需从可编辑文字层和未叠字的底稿开始。",
        )
        path, evidence = locate(path)
    plan = scan(
        path,
        fps=evidence["fps"] if evidence else args.fps,
        frames=evidence["frames"] if evidence else args.frames,
    )
    cues = []
    for item in plan["cards"]:
        try:
            timing = schedule(item, plan["fps"])
        except (ValueError, TypeError, KeyError, IndexError):
            continue
        first = item["start"]
        cues.append(
            {
                "id": item["id"],
                "lines": item["lines"],
                "start": first,
                "frames": item["frames"],
                "keys": [first + x for x in timing["char_frames"]],
                "underline": [first + x for x in timing["underline"]],
            }
        )
    state = (
        "needs_review"
        if plan["pending"]
        else "planned"
        if cues
        else "no_editable_titles"
    )
    summary = {
        "state": state,
        "fps": plan["fps"],
        "frames": plan["frames"],
        "count": len(cues),
        "keys": sum(len(c["keys"]) for c in cues),
        "sources": plan["sources"],
        "pending": plan["pending"],
        "excluded": plan["excluded"],
        "titles": cues,
        "plan_sha256": hashlib.sha256(
            json.dumps(plan, sort_keys=True).encode()
        ).hexdigest(),
    }
    if not cues:
        summary["note"] = (
            "未找到能安全渲染的计时大字。请逐章检查可编辑标题或源画面，普通字幕不会自动转换。"
        )
    if evidence:
        from title_receipt import confirm

        confirm(evidence, summary, path)
    return path, plan, summary


def context(path, args):
    folder = path if path.is_dir() else path.parent
    root = folder / "装配" if (folder / "装配/正文.json").is_file() else folder
    parent = root.parent if root.name == "装配" else root
    config = load(path) if path.is_file() else {}
    config = config if isinstance(config, dict) else {}
    for directory in dict.fromkeys((parent, root)):
        spec = directory / "手写装配.json"
        if spec.is_file():
            config = load(spec)
            folder = directory
            break
    settings = config.get("views", {})
    need(
        isinstance(settings, dict) and set(settings) <= set(VIEWS),
        "views 只接受已知的画幅名",
    )
    if args.video:
        settings = {
            args.canvas: {
                "video": str(args.video.resolve(strict=True)),
                "box": args.box,
                "cover_frames": args.cover_frames,
                "paper": args.paper,
            }
        }
    elif args.box:
        settings = {args.canvas: {"box": args.box, "paper": args.paper}}
    elif not settings:
        for view in VIEWS:
            video = root / view / "无标题底稿.mp4"
            if video.is_file():
                settings[view] = {"video": str(video)}
        if not settings and (root / "无标题底稿.mp4").is_file():
            settings[args.canvas] = {"video": str(root / "无标题底稿.mp4")}
    if not settings:
        project = (
            load(root / "project.json") if (root / "project.json").is_file() else {}
        )
        settings = {v: {} for v in project.get("canvases", [args.canvas])}
    need(settings and set(settings) <= set(VIEWS), "请提供有效的目标画幅")
    out = {}
    for view, spec in settings.items():
        need(isinstance(spec, dict), "请为每版提供独立配置")
        job = dict(spec)
        if args.layers_only:
            job.pop("video", None)
        if job.get("video"):
            job["video"] = str((folder / job["video"]).resolve(strict=True))
            master = Path(job["video"])
            receipt = master.parent / "结果.json"
            if receipt.is_file():
                previous = load(receipt).get("videos", {})
                need(
                    not any(
                        item.get("sha256") == sha(master) for item in previous.values()
                    ),
                    "这条视频已合入文字和键声，请使用未加字效的底稿",
                )
        if "cover_frames" not in job:
            job["cover_frames"] = args.cover_frames
        need(
            type(job["cover_frames"]) is int and job["cover_frames"] in (0, 1),
            "首帧偏移只能是 0 或 1",
        )
        # Only explicitly designated title slots can be overlaid on a source video.
        layout = root / view / "装配坐标.json"
        if layout.is_file():
            rule = load(layout)
            if not job.get("box"):
                job["box"] = rule.get("title_box")
            protected = [
                rule[k]
                for k in ("face", "nav", "text", "protected_screen")
                if rule.get(k)
            ]
            job["protected"] = list(job.get("protected", [])) + protected
        out[view] = job
    voice = args.voice or (folder / config["voice"] if config.get("voice") else None)
    if voice is None:
        voice = next(
            (root / n for n in ("人声.wav", "干声.wav") if (root / n).is_file()), None
        )
    if voice is not None:
        voice = voice.resolve(strict=True)
    return parent, voice, out


def overlap(a, b):
    x, y, w, h = a
    u, v, m, n = b
    return x < u + m and u < x + w and y < v + n and v < y + h


def slots(plan, jobs):
    for item in plan["cards"]:
        for view, job in jobs.items():
            box = item.get("boxes", {}).get(view) or item.get("box") or job.get("box")
            if job.get("video"):
                need(
                    box is not None,
                    f"{view} {item['id']} 缺安全文字区，请从版式取位，勿覆盖原屏",
                )
            if box is not None:
                need(
                    isinstance(box, list)
                    and len(box) == 4
                    and all(type(k) is int and k >= 0 for k in box),
                    "文字区须为非负整数 x y w h",
                )
                quoted = item.get("protected", [])
                if isinstance(quoted, dict):
                    quoted = quoted.get(view, [])
                need(
                    not any(
                        overlap(box, b) for b in list(job.get("protected", [])) + quoted
                    ),
                    f"{view} {item['id']} 字板遮住保留区域，请调整位置",
                )
                size = sizes_for({"box": box}, [view])[view]
            else:
                size = sizes_for(item, [view])[view]
            yield item, view, box, size


def verify(directory, summary, voice, jobs, *, recheck=True):
    folder = directory.resolve(strict=True)
    report = load(folder / "结果.json")
    need(
        report["plan_sha256"] == summary["plan_sha256"],
        "全片标题已变动，不能复用旧记录",
    )
    need(
        report["jobs"] == jobs and report["voice"] == (sha(voice) if voice else None),
        "装配条件已变化",
    )
    for file, token in report["files"].items():
        path = folder / file
        need(
            path.resolve().is_relative_to(folder)
            and not path.is_symlink()
            and sha(path) == token,
            "输出已变化 " + file,
        )
    videos = {v for v, j in jobs.items() if j.get("video")}
    need(set(report["videos"]) == videos, "交付画幅不完整")
    need(set(report["layers"]) == set(jobs), "缺画幅字效")
    for view, job in jobs.items():
        layers = report["layers"][view]
        need(len(layers) == len(summary["titles"]), "全片文字板数量错误")
        for expected, item in zip(summary["titles"], layers, strict=True):
            need(
                all(item[k] == expected[k] for k in ("id", "start", "frames")),
                "标题与时间不匹配",
            )
            for k in ("keys", "events", "overlay"):
                need(item[k] in report["files"], "字效缺少对应的资源 " + k)
            events = load(folder / item["events"])
            need(
                [e["frame"] + item["start"] for e in events["events"]]
                == expected["keys"]
                and [n + item["start"] for n in events["underline"]]
                == expected["underline"],
                "逐字或黄线时钟不一致",
            )
        if view in videos:
            result = report["videos"][view]
            need(
                result["passed"]
                and result["source_sha256"] == sha(Path(job["video"]))
                and result["sha256"] == sha(folder / result["file"])
                and len(result["cards"]) == len(layers),
                "成片待复查或原底稿发生变化 " + view,
            )
            if recheck:
                from title_video import verify_batch

                verify_batch(folder, view, expected=summary["titles"])
    return report


def render(plan, summary, voice, jobs, folder, fonts):
    fonts = handwriting.find_fonts(fonts)
    letters = "".join(
        row.get("header", "") + "".join(row["lines"]) for row in plan["cards"]
    )
    glyphs = handwriting.fonts_for(letters, fonts)
    rate = Fraction(plan["fps"])
    layers = {v: [] for v in jobs}
    videos = {}
    cache = {}
    timings = {}
    spoken = voice
    shift = 0
    if not spoken:
        base = next((j for j in jobs.values() if j.get("video")), None)
        if base:
            spoken = Path(base["video"])
            shift = base["cover_frames"]
    signature = sha(voice) if voice else None
    for card, view, box, size in slots(plan, jobs):
        spec = {k: card[k] for k in title_plan.EFFECT if k in card}
        spec.update(size=size, frames=card["frames"], fps=str(rate))
        spec.setdefault("key_db", -8)
        spec.setdefault("style", "classic")
        key = (card["id"], *size)
        if key not in cache:
            asset = folder / "字轨" / f"{len(cache) + 1:04d}"
            handwriting.render(
                spec,
                asset,
                fonts,
                spoken,
                Fraction(card["start"] + shift, 1) / rate,
                glyphs=glyphs,
                preview=False,
            )
            token = sha(asset / "keys.wav")
            need(timings.setdefault(card["id"], token) == token, "不同画幅的键声不一致")
            cache[key] = asset
        asset = cache[key]
        item = {
            "id": card["id"],
            "start": card["start"],
            "frames": card["frames"],
            "box": box,
            "paper": card.get("paper", jobs[view].get("paper")),
        }
        for k, n in [
            ("overlay", "overlay.mov"),
            ("events", "events.json"),
            ("keys", "keys.wav"),
        ]:
            item[k] = str((asset / n).relative_to(folder))
        layers[view].append(item)
    for view, job in jobs.items():
        if not job.get("video"):
            continue
        from title_video import compose

        movie = folder / (view + ".mp4")
        inputs = [
            dict(row, **{k: folder / row[k] for k in ("overlay", "keys", "events")})
            for row in layers[view]
        ]
        result = compose(
            Path(job["video"]),
            movie,
            inputs,
            rate,
            plan["frames"],
            cover_frames=job["cover_frames"],
        )
        result["file"] = movie.name
        videos[view] = result
    need(not voice or signature == sha(voice), "运行期间人声变化")
    save(folder / "字效清单.json", plan["cards"])
    save(folder / "逐处时间.json", summary)
    files = {
        str(f.relative_to(folder)): sha(f) for f in folder.rglob("*") if f.is_file()
    }
    state = (
        "layers_only"
        if not videos
        else "checked"
        if len(videos) == len(jobs) and all(x["passed"] for x in videos.values())
        else "needs_review"
    )
    report = {
        "state": state,
        "plan_sha256": summary["plan_sha256"],
        "jobs": jobs,
        "voice": signature,
        "layers": layers,
        "files": files,
        "videos": videos,
        "keys": summary["keys"],
        "count": summary["count"],
        "published": False,
        "approval": False,
    }
    save(folder / "结果.json", report)
    return report


def execute(args):
    source, plan, summary = plan_for(args)
    if args.scan_only:
        if args.output:
            args.output.mkdir(parents=True, exist_ok=False)
            save(args.output / "逐处时间.json", summary)
        if summary["state"] not in ("planned", "verified_record"):
            raise ValueError(json.dumps(summary, ensure_ascii=False))
        return summary
    need(
        summary["state"] == "planned",
        summary.get("note", "有未决字板") + " " + str(summary["pending"]),
    )
    parent, voice, jobs = context(source, args)
    list(slots(plan, jobs))
    if args.verify:
        out = args.verify.resolve(strict=True)
        report = verify(out, summary, voice, jobs)
    else:
        out = args.output or parent / "手写整片" / summary["plan_sha256"][:14]
        need(
            not out.exists() and not out.is_symlink(),
            "输出目录已存在，请用 --verify 检查该批次或换新目录",
        )
        out = out.resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            target = Path(tmp) / "batch"
            target.mkdir()
            report = render(plan, summary, voice, jobs, target, args.fonts)
            need(
                plan_for(args)[2]["plan_sha256"] == summary["plan_sha256"],
                "扫描后原文或时间表已变更",
            )
            need(context(source, args)[1:] == (voice, jobs), "导出时画幅或位置已变更")
            if report["state"] != "needs_review":
                verify(target, summary, voice, jobs, recheck=False)
            target.rename(out)
    need(
        report["state"] != "needs_review",
        f"成片核验未通过或缺版，请检查 {out / '结果.json'}",
    )
    return {
        "state": report["state"],
        "count": report["count"],
        "keys": report["keys"],
        "canvases": list(jobs),
        "videos": {k: str(out / r["file"]) for k, r in report["videos"].items()},
        "report": str(out / "结果.json"),
        "note": "已检查各版成片，还需复听。"
        if report["videos"]
        else "仅生成透明轨和键声，没有合成视频。",
    }
