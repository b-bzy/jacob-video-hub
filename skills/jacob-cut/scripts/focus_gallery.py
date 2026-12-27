"""Package same-time camera and number studies without importing a review decision."""

import argparse
import itertools
import json
import os
from pathlib import Path
from urllib.parse import quote

from blind_review import prepare
from check_plan import require
from feedback_review import validate_pair
from focus_study import same_words, validate
from number_cues import compare_labels
from portrait_study import FORMS, PLATFORMS, audio_id
from review_container import study_basis
from shadow import sha
from workflow_dependencies import BASE, lock
from workflow_project import load, save


def verify_trial(directory, key, ref, metadata, sheet, counts):
    info = metadata["views"][key]
    folder = directory / key
    video = folder / "审看.mp4"
    old = ref / "审看.mp4"
    require(
        info["control"] == sha(old)
        and info["media"] == sha(video)
        and info["audio"] == audio_id(video) == audio_id(old),
        "试排文件版本或音轨变化 " + key,
    )
    n = sheet["cues"][-1][2]
    a, b = sheet["illustration"]
    require(
        metadata["approval"] is False
        and info["status"] == "awaiting_review"
        and info["visible"] == n - b + a
        and info["hidden"] == b - a
        and metadata["frames"] == n
        and metadata["illustration"] == [a, b],
        "试排状态或人物帧段错误",
    )
    geometry = load(folder / "动静分段.json")
    old_log = load(ref / "逐句落位.json")
    log = load(folder / "逐句落位.json")
    if counts:
        require(geometry == load(ref / "动静分段.json"), "数字试验不可改变人物布局")
        changed = compare_labels(old_log, log, metadata["counts"], n)
        evidence = load(folder / "数字位置.json")
        require(
            evidence["changed"] == changed
            and evidence["control"] == info["control"]
            and evidence["omitted_prompts"] == metadata["counts"]["omit_prompts"],
            "数字位置记录不一致",
        )
    else:
        validate(load(ref / "试排坐标.json"), geometry, n, [a, b])
        same_words(old_log, log)
    camera = load(folder / "讲者实测.json")
    text = load(folder / "图文实测.json")
    both = load(folder / "同帧复核.json")
    review = load(folder / "check/runs" / info["review"] / "output/result.json")
    require(
        not camera["bad_frames"]
        and not text["bad_frames"]
        and not both["bad"]
        and text["changes"] == text["expected"] == info["changes"]
        and text["measured"] == [a, b]
        and text["changes"]["caption"] == [r[1] for r in sheet["cues"]]
        and camera["visible_frames"] == both["camera_frames"] == info["visible"]
        and camera["hidden"] == both["body_window"] == [a, b]
        and [*camera["window"], camera["radius"]] == info["box"]
        and both["frames"] == n == text["frames"] == camera["frames"],
        "画面或台词记录有差异",
    )
    require(
        review["sha256"] == info["media"]
        and review["body_frames"] == n
        and review["status"] == "awaiting_review"
        and not any(i["severity"] == "blocker" for i in review["issues"]),
        "技术实测与当前版本不符",
    )
    require(
        all(sha(folder / row["file"]) == row["sha256"] for row in log), "文字底图已变化"
    )
    return {**info, "lufs": review["lufs"], "peak": review["true_peak_dbtp"]}


def pair_for(first, second, where, subtitle):
    if not where.exists():
        prepare(first, second, where, subtitle)
    pair = validate_pair(where, subtitle)
    require(
        pair["approval"] is False
        and pair["cues"] == sha(subtitle)
        and set(pair["inputs"]) == {"A", "B"}
        and {sha(first), sha(second)}
        == {x["original"] for x in pair["inputs"].values()}
        and all(
            v["muted"] == sha(where / (k + ".mp4")) for k, v in pair["inputs"].items()
        ),
        "盲评对应文件已改变，请为新版另建一组",
    )
    return pair["pair"]


def compare_script(trial, evidence, cues):
    from rehearsal_evidence import restore_runs

    doc = load(evidence / "正文.json")
    sealed = load(evidence / "任务.json")
    require(
        sha(evidence / "正文.json") == sealed["timeline"]["sha256"]
        and doc["frames"] == cues[-1][2],
        "原稿与时间表校验不符",
    )
    if doc["timing_basis"] == "原稿句级字幕":
        require(
            doc["words"] == [[a / 30, b / 30, t] for _, a, b, t in cues],
            "同版字幕、台词不一致",
        )
        return [r[-1] for r in cues]
    run = restore_runs(trial)["roughcut"]
    raw = load(run / "output/result.json")
    recipe = load(trial / "recipe.json")
    require(
        sha(trial / "recipe.json") == load(trial / "test.json")["recipe"]
        and raw["words"] == doc["words"],
        "录屏配方或口播估记与本版不符",
    )
    return group_spoken(raw, recipe["captions"], cues)


def group_spoken(raw, rows, cues):
    ids = raw["source_word_indices"]
    require(
        len(ids) == len(set(ids)) == len(raw["words"])
        and len(rows) == len(cues)
        and all(c["from"] in ids for c in rows),
        "已删词组或字幕数量不符",
    )
    starts = [ids.index(r["from"]) for r in rows] + [len(ids)]
    require(
        starts[0] == 0 and all(a < b for a, b in itertools.pairwise(starts)),
        "片段顺序有变",
    )
    result = []
    for a, b, row, cue in zip(starts, starts[1:], rows, cues):
        words = raw["words"][a:b]
        text = "".join(w[2] for w in words)
        require(
            row["text"] == cue[-1]
            and all(k in text and k in cue[-1] for k in row["protect"]),
            "限定语或数字与本期字幕不一致 " + cue[-1],
        )
        result.append(text)
    return result


def gallery(manifest, folder, *, include_numbers=True, preview=False, navigation=None):
    base = manifest.parent.resolve()
    folder = folder.resolve()
    require(folder.is_dir() and folder.is_relative_to(base), "请在试剪目录内打包")

    def link(p):
        require(
            p.resolve().is_relative_to(base) and p.is_file(),
            "文件不在本地试剪中 " + str(p),
        )
        return quote(os.path.relpath(p, folder))

    data = []
    proof = {"approval": False, "lock": lock(), "manifest": sha(manifest), "cases": {}}
    for case in load(manifest)["cases"]:
        slug = case["slug"]
        require(
            slug.isascii() and slug.isalnum() and slug not in proof["cases"],
            "案例编号重复或无法定位",
        )
        versions = proof["cases"][slug] = {}
        entry = {
            k: case[k] for k in ("slug", "name", "why", "sourceNote", "eyes", "marks")
        }
        entry["pairs"] = {}
        data.append(entry)
        targets = ["实片"]
        if include_numbers and (folder / "数量词" / (slug + "-preview")).exists():
            targets.append("数量词")
        for idx, profile in enumerate(("preview", "master")):
            code = slug + "-" + profile
            trial = base / case[profile][0]
            sheet = load(trial / "稿件核对.json")
            start, end = sheet["illustration"]
            n = sheet["cues"][-1][2]
            contract = {
                "frames": n,
                "cues": sheet["cues"],
                "spoken": compare_script(trial, base / case[profile][1], sheet["cues"]),
                "window": [start, end],
                "focus": sheet["focus_frame"],
            }
            if not idx:
                entry.update(contract)
            else:
                require(
                    all(entry[k] == v for k, v in contract.items()),
                    "预览与高清的文稿或动作不同",
                )
            speaker = base / case["study"][idx]
            subtitle = trial / (
                "sub.json" if (trial / "sub.json").exists() else "subtitle.json"
            )
            basis = study_basis(base, case, profile)
            for target in targets:
                numbers = target == "数量词"
                kind = "counts" if numbers else "speaker"
                root = folder / target / code
                control = folder / "实片" / code if numbers else speaker
                report = load(root / "收窗对照.json")
                require(
                    report["basis"] == basis
                    and report["profile"] == profile
                    and report["lock"]["commit"]
                    and bool(report.get("counts")) == numbers,
                    "试排原片、引擎或画质不符",
                )
                if numbers:
                    values = report["counts"]["observations"]
                    require(
                        entry.get("observations", values) == values,
                        "两档清晰度的数量词不同",
                    )
                    entry["observations"] = values
                bucket = versions[code + "-" + kind] = {
                    "cut": report["lock"],
                    "layout": report["layout"],
                    "items": {},
                }
                for view in PLATFORMS:
                    for form in FORMS:
                        key = view + "/" + form
                        meta = verify_trial(
                            root, key, control / key, report, sheet, numbers
                        )
                        bucket["items"][key] = meta
                        p = entry["pairs"].setdefault(kind + "/" + key, {})
                        a, b = [parent / key / "审看.mp4" for parent in [control, root]]
                        p[profile] = [link(a), link(b)]
                        if profile == "preview":
                            pair = (
                                folder
                                / "盲评"
                                / (slug + "-" + kind + "-" + view + "-" + form)
                            )
                            meta["blind"] = pair_for(a, b, pair, subtitle)
                            p.update(
                                {
                                    "blind": link(pair / "index.html"),
                                    "rect": meta["box"],
                                    "safe": meta["safe"],
                                    "changes": meta["changes"]["summary"],
                                }
                            )
                        else:
                            require(
                                p["changes"] == meta["changes"]["summary"],
                                "预览与高清的提示不同",
                            )
        require(
            len(
                {
                    m["audio"]
                    for item in versions.values()
                    for m in item["items"].values()
                }
            )
            == 1,
            "同一镜头不同清晰度声音不同",
        )
    require(data, "缺案例")
    template = (BASE / "references/focus-review.html").read_text()
    if preview:
        return data, proof
    page = folder / "对照.html"
    require(
        not page.exists() and not (folder / "成组核验.json").exists(),
        "本次对照页已存在，请保留旧版",
    )
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    from review_suite import personalize

    template = personalize(template, navigation)
    with page.open("x", encoding="utf-8") as fh:
        fh.write(template.replace("__INPUT__", payload))
    proof["page"] = sha(page)
    save(folder / "成组核验.json", proof)
    return page


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("folder", type=Path)
    print(gallery(**vars(p.parse_args())))
