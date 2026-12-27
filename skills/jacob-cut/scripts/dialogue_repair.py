"""Recheck a real listen and render safe fixes beside the project, never over it."""

import importlib.util
from fractions import Fraction

from check_plan import require
from dialogue_review import check_review, read_fixes, require_source_edits
from project_source import verified
from source_pauses import RATE, inferred_words
from workflow_checks import dialogue_input, source_words
from workflow_dependencies import BASE, fingerprint
from workflow_project import load

MODULE = BASE / "modules/jacob-roughcut/scripts"


def cut_request(flow):
    root, project = flow.root, flow.project
    source = verified(root, project, flow.digest)
    clock = load(root / "正文.json")
    cuts = [{k: e[k] for k in ("in", "out", "reason", "speed")} for e in clock["edits"]]
    if not cuts:
        raise ValueError("请先填逐刀保留表，源时钟不能凭字幕推断")
    body = cuts
    cuts = sorted(body, key=lambda c: c["in"])
    request = {
        "source": str(source),
        "audio_track": project["audio_track"],
        "schema": 1,
        "fps": str(clock["fps"]),
        "cuts": cuts,
    }
    if body != cuts:
        request["story_order"] = [cuts.index(c) for c in body]
    imported = root / "备查/粗剪请求.json"
    terms = source_words(root)
    if terms is not None:
        info = load(terms)
        x = info if isinstance(info, dict) else {"words": info}
        require(
            x.get("audio_track", project["audio_track"]) == project["audio_track"]
            and Fraction(str(x.get("fps", clock["fps"])))
            == Fraction(str(clock["fps"])),
            "导入的词表与当前音轨或帧率不同",
        )
        if "cuts" in x:
            require(
                x.get("story_order", list(range(len(cuts)))) == request.get("story_order", list(range(len(cuts))))
                and [(c["in"], c["out"], c["speed"]) for c in x["cuts"]]
                == [(c["in"], c["out"], c["speed"]) for c in cuts],
                "导入的词表与当前剪口不同，先校准原话",
            )
        src_index = root / "全段听审/source/index.json"
        offset = 0
        if src_index.exists():
            ix = load(src_index)
            require(
                ix.get("words_sha256") == flow.digest(terms)
                and ix.get("media_sha256") == flow.digest(source)
                and ix.get("track") == project["audio_track"],
                "原声听审词界已变化，先重扫原片",
            )
            offset = ix["offset"]
        rows = x.get("words")
        if rows is None:
            rows = [w for seg in x.get("segments", []) for w in seg["words"]]
        require(rows, "缺少原声词界")
        triples = [
            (w["start"], w["end"], w["word"]) if isinstance(w, dict) else w
            for w in rows
        ]
        request["words"] = [
            [float(a) + offset, float(b) + offset, w] for a, b, w in triples
        ]
        for field in ("removed", "required_words", "target_seconds"):
            if field in x:
                request[field] = x[field]
        if terms != imported and imported.exists():
            orig = load(imported)
            require(
                orig.get("words") == request["words"],
                "两份原片词界有冲突，先统一原词和保护范围",
            )
            request["required_words"] = sorted(
                set(orig.get("required_words", [])) | set(x.get("required_words", []))
            )
            require(
                orig.get("removed", []) == request.get("removed", []), "原始删词表冲突"
            )
    else:
        # The locked body carries retained utterances, as opposed to display subtitles.
        # Protect all of these by default. A corrected, finer source transcript can be
        # submitted to the standalone renderer if a phrase contains the false start.
        w = sorted(inferred_words(clock, Fraction(str(clock["fps"]))),key=lambda row: row[1])
        request["words"] = [[a / RATE, b / RATE, text] for _, a, b, text in w]
        request["required_words"] = list(range(len(w)))
    return request


def finish(flow, stage, canvas=None):
    root = flow.root
    if stage == "final":
        require(canvas in flow.project["canvases"], "实片须指定本期一个画幅")
    else:
        require(
            canvas is None and stage in ("source", "rough"),
            "原声和粗剪共用，不指定画幅",
        )
    media, folder, stage, track, terms = dialogue_input(
        root, flow.project, flow.digest, canvas or stage
    )
    index = load(folder / "index.json")
    kw = {"words": terms, "offset": index["offset"] if stage == "source" else 0.0}
    issues = read_fixes(media, folder, stage, track, **kw)
    if not issues:
        record = check_review(media, folder, stage, track, **kw)
        if stage == "source":
            edits = load(root / "正文.json").get("edits", [])
            if edits:
                require_source_edits(record, folder, edits, terms)
        return "本段听审记录完整，其他阶段须按本版分别核实"
    req = cut_request(flow)
    fingerprint_id = fingerprint(
        [
            flow.digest(media),
            flow.digest(folder / "index.json"),
            flow.digest(folder / "review.json"),
            req,
            stage,
        ]
    )[:24]
    base = root / "口播返工"
    dst = base / fingerprint_id
    require(not base.is_symlink() and not dst.is_symlink(), "返工目录不接受链接")
    if dst.exists():
        raise ValueError(f"此轮已有返工结果，请复听新版本 {dst}，不要重复删除")
    spec = importlib.util.spec_from_file_location("jacob_refine", MODULE / "refine.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    result = helper.rebuild(req, issues, stage, dst, MODULE / "run.py")
    # No old media or clock is overwritten. A revision invalidates prior pass records.
    if flow.records.get("roughcut", {}).get("status") == "passed":
        flow.change(
            "roughcut",
            f"全片复听发现残留，已在口播返工目录重剪 {fingerprint_id}",
            reset=True,
        )
    return f"返工已生成 {result} 。新时间轴和底片需重新实听，原版保留，不继承验收。"
