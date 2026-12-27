"""Package a local phone study, one set of cues and anonymous A/B review for each pair."""

import argparse
import json
from pathlib import Path

from blind_review import prepare, probe
from check_plan import require
from portrait_study import FORMS, PLATFORMS, audio_id, overflow
from rehearsal_gallery import link
from review_container import study_basis
from shadow import sha
from workflow_dependencies import BASE
from workflow_project import load


def blind(root, c, view, idx):
    pair = root / c["study"][0] / view
    sub = (
        root
        / c["preview"][0]
        / ("sub.json" if c["slug"] == "handoff" else "subtitle.json")
    )
    d = (root / c["blind"][idx]).parent
    require(d.resolve().is_relative_to(root), "不能在此次试验外创建盲评")
    a, b = [pair / f / "审看.mp4" for f in FORMS]
    if not d.exists():
        prepare(a, b, d, sub)
    key = load(d / "评后对照.json")
    require(
        key["approval"] is False
        and key["cues"] == sha(sub)
        and set(key["inputs"]) == {"A", "B"},
        "盲评稿件或用途变化",
    )
    require(
        {sha(a), sha(b)} == {row["original"] for row in key["inputs"].values()},
        "盲评对应旧版本，请新建另一组",
    )
    for name, row in key["inputs"].items():
        require(sha(d / (name + ".mp4")) == row["muted"], "盲评视频被替换")
    return link(root, d / "index.html")


def previous(root, config, source, sheet):
    """Attach a frozen older render as a silent visual reference, never as a third blind entry."""
    folder = (root / config["folder"]).resolve()
    require(
        folder.is_relative_to(root) and folder != source.resolve(), "旧版目录不正确"
    )
    log = folder / "test.json"
    require(sha(log) == config["basis"], "旧版运行记录已变化")
    old = load(log)
    now = load(source / "test.json")
    a, b = old["case"], now["case"]
    n = sheet["cues"][-1][2]
    require(
        all(a[k] == b[k] for k in ("id", "master_sha256", "start", "frames"))
        and a["frames"] == n
        and a["start"] == sheet["source_frame"]
        and a["master_sha256"] == sheet["anchor"]["source_sha256"]
        and isinstance(sheet["focus_frame"], int)
        and 0 <= sheet["focus_frame"] < n
        and old["golden"] is False,
        "新旧样片并非同一底片、同一片段的参考版本",
    )
    words = load(folder / "sub.json")
    require(
        words == load(source / "sub.json")
        and words["frames"] == n
        and str(words["fps"]) == "30"
        and [
            [round(x["start"] * 30), round(x["end"] * 30), x["text"]]
            for x in words["cues"]
        ]
        == [r[1:] for r in sheet["cues"]],
        "历史字幕和本镜稿件不一致",
    )
    legacy_source = sha(folder / "speech.mp4")
    result = {"label": config["label"], "views": {}}
    for view in PLATFORMS:
        place = folder / "preview" / view
        movie = place / "审看.mp4"
        current = source / "preview" / view / "审看.mp4"
        trace = place / "局部.json"
        require(sha(trace) == config["placements"][view], "旧版落位来源变化")
        detail = load(trace)
        info = probe(movie)
        entry = old["results"][view]
        require(
            detail["source"] == legacy_source
            and entry["sha256"] == sha(movie) != now["results"][view]["sha256"]
            and entry["frames"] == n == int(info["nb_frames"])
            and info["avg_frame_rate"] == "30/1"
            and info == probe(current),
            "旧版实片、底片或帧数未对应",
        )
        x, y, w, h = detail["avatar"]
        change = detail["handoff_frame"]
        require(
            0 < w == h
            and 0 <= x <= info["width"] - w
            and 0 <= y <= info["height"] - h
            and 0 <= change < n,
            "历史坐标或交接帧超出片段",
        )
        result["views"][view] = {
            "file": link(root, movie),
            "box": detail["avatar"],
            "change": change,
            "focus": sheet["focus_frame"],
        }
    return result


def reference_box(directory, view, entry, frames):
    actual = load(directory / "人物窗实测.json")
    plan = load(directory / "版式.json")[view]

    def rect(box):
        return [box[k] for k in ("x", "y", "w", "h")]

    require(
        actual == entry["portrait"]
        and not actual["bad_frames"]
        and actual["frames"] == frames
        and actual["window"] == rect(plan["b"])
        and actual["radius"] == plan["b"]["radius"],
        "规范版人物与解码实测不一致",
    )
    return {k: rect(plan[k]) for k in ("b", "progress_bar", "subtitle")}


def checked_guides(regions, canvas, radius, guard=None):
    """Show only measured or reserved areas. Never give the legacy render a new plan."""
    from itertools import combinations

    def disjoint(a, b):
        x, y, w, h = a
        i, j, u, v = b
        return x + w <= i or i + u <= x or y + h <= j or j + v <= y

    require(
        set(regions) == {"nav", "summary", "board", "camera", "caption"},
        "版面需要五块区域",
    )
    for key, rect in regions.items():
        x, y, w, h = rect
        require(
            all(type(k) is int for k in rect)
            and 0 <= x < x + w <= canvas[0]
            and 0 <= y < y + h <= canvas[1],
            "显示区域越界 " + key,
        )
    for a, b in combinations(regions, 2):
        require(disjoint(regions[a], regions[b]), "区域相互遮挡 " + a + " / " + b)
    x, y, w, h = regions["camera"]
    require(
        w == h and isinstance(radius, int) and 0 < radius * 2 <= w, "人物方窗或圆角无效"
    )
    if guard:
        i, j, u, v = guard
        require(
            i < x
            and j < y
            and x + w < i + u
            and y + h < j + v
            and all(disjoint(guard, r) for k, r in regions.items() if k != "camera"),
            "其他内容占用了人物净空",
        )
    return {"regions": regions, "radius": radius, "guard": guard}


def baseline_guides(directory, view, record, base):
    plan = load(directory / "版式.json")[view]
    local = load(directory / "局部.json")

    def rect(box):
        return [box[k] for k in ("x", "y", "w", "h")]

    camera = plan["b"]
    panels = plan["a"]["boxes"]
    require(
        len(panels) == 2
        and panels == record["panels"]
        and local["avatar"] == base["b"]
        and local["radius"] == camera["radius"]
        and local["guard"] == camera["guard"],
        "版式、合成记录和局部坐标不同",
    )
    return checked_guides(
        {
            "nav": base["progress_bar"],
            "summary": rect(panels[0]),
            "board": rect(panels[1]),
            "camera": base["b"],
            "caption": base["subtitle"],
        },
        list(map(int, plan["canvas"].split("x"))),
        camera["radius"],
        rect(camera["guard"]),
    )


def pair(root, c):
    result = {k: c[k] for k in ("name", "slug", "why", "sourceNote", "marks", "eyes")}
    versions = []
    reference = None
    for i, profile in enumerate(["preview", "master"]):
        folder = root / c["study"][i]
        source = root / c[profile][0]
        audit = load(folder / "试排摘要.json")
        manuscript = load(source / "稿件核对.json")
        require(
            audit["manuscript"] == manuscript
            and audit["basis"] == study_basis(root, c, profile)
            and audit["approval"] is False
            and audit["profile"] == profile,
            "稿件或来源版本不符",
        )
        identity = [
            manuscript["id"],
            manuscript["cues"],
            manuscript["illustration"],
            manuscript["focus_frame"],
            manuscript.get("anchor"),
            manuscript.get("source_sha256"),
            manuscript.get("source_frame"),
        ]
        require(not reference or reference == identity, "预览、高清未锁同一台词")
        reference = identity
        checks = load(source / "test.json")["results"]
        frames = manuscript["cues"][-1][2]
        require(
            0 <= c["eyes"] < frames and all(0 <= f < frames for f, _ in c["marks"]),
            "试排定位点超出本镜",
        )
        result.update(
            frames=frames, cues=manuscript["cues"], art=manuscript["illustration"]
        )
        data = {}
        for view in PLATFORMS:
            old = source / profile / view / "审看.mp4"
            require(sha(old) == checks[view]["sha256"], "原规范版已变化")
            track = audio_id(old)
            base = reference_box(old.parent, view, checks[view], frames)
            data[view] = {"baseline": link(root, old), "baselineBox": base["b"]}
            data[view]["baselineGuides"] = baseline_guides(
                old.parent, view, checks[view], base
            )
            for f in FORMS:
                k = view + "/" + f
                p = folder / k
                record = audit["views"][k]
                movie = p / "审看.mp4"
                info = probe(movie)
                coordinates = load(p / "试排坐标.json")
                dia = load(p / "图文复验.json")
                person = load(p / "人物复验.json")
                require(
                    record["media"] == sha(movie)
                    and track == record["audio"] == audio_id(movie),
                    "音视频版本与验看不符",
                )
                require(
                    record["frames"] == int(info["nb_frames"]) == frames
                    and record["measured"] == manuscript["illustration"]
                    and info["avg_frame_rate"] == "30/1",
                    "帧数或画面时点变化",
                )
                require(
                    not dia["bad_frames"]
                    and dia["changes"] == record["changes"] == dia["expected"]
                    and dia["changes"]["caption"] == [x[1] for x in manuscript["cues"]]
                    and dia["measured"] == record["measured"]
                    and (
                        not isinstance(manuscript["focus_frame"], int)
                        or dia["changes"]["summary"] == [0, manuscript["focus_frame"]]
                    )
                    and dia["frames"] == person["frames"] == frames
                    and coordinates["profile"] == profile
                    and coordinates["platform"] == PLATFORMS[view]
                    and coordinates["form"] == f
                    and coordinates["approval"] is False
                    and person["radius"] == coordinates["radius"]
                    and not person["bad_frames"]
                    and record["box"]
                    == person["window"]
                    == coordinates["regions"]["camera"],
                    "存在未通过的画面检查",
                )
                safe = coordinates["safe"]
                before = {k: overflow(v, safe) for k, v in base.items()}
                after = {
                    k: overflow(v, safe) for k, v in coordinates["regions"].items()
                }
                require(
                    [info["width"], info["height"]] == coordinates["canvas"]
                    and coordinates["canvas"]
                    == data[view].get("canvas", coordinates["canvas"])
                    and set(after) == {"nav", "caption", "summary", "camera", "board"}
                    and record["safe"] == safe == data[view].get("safe", safe)
                    and record["baseline_overflow"] == before
                    and record["trial_overflow"] == after
                    and not any(any(x) for x in after.values()),
                    "画布尺寸或预留范围有误",
                )
                data[view][f] = link(root, movie)
                data[view][f + "Box"] = record["box"]
                data[view][f + "Guides"] = checked_guides(
                    coordinates["regions"], coordinates["canvas"], coordinates["radius"]
                )
                data[view]["safe"] = safe
                data[view]["overflow"] = before
                data[view]["canvas"] = coordinates["canvas"]
            data[view]["report"] = link(root, folder / "试排摘要.json")
        if profile == "preview" and "previous" in c:
            result["previous"] = previous(root, c["previous"], source, manuscript)
        versions.append(data)
    result["blind"] = [blind(root, c, v, i) for i, v in enumerate(PLATFORMS)]
    result["versions"] = versions
    return result


def build(manifest, output, *, navigation=None):
    root = manifest.resolve().parent
    dest = root / output
    require(
        dest.suffix == ".html" and dest.parent == root and not dest.exists(),
        "请选择同目录下的新网页名",
    )
    config = load(manifest)
    doc = [pair(root, c) for c in config["cases"]]
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    template = (BASE / "references/portrait_review.html").read_text()
    from review_suite import personalize

    template = personalize(template, navigation)
    with dest.open("x", encoding="utf-8") as f:
        f.write(template.replace("__DATA__", payload))
    return dest


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("manifest", type=Path)
    a.add_argument("name", default="人物窗与文稿.html", nargs="?")
    args = a.parse_args()
    print(build(args.manifest, args.name))
