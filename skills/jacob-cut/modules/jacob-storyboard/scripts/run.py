"""Inspect legacy shot tables and convert selected authored beats into a Cut-compatible proposal."""

import csv
import re
from fractions import Fraction
from pathlib import Path
from spoken_quote import authored, idea, match_quote


def subtitle_time(code):
    match = re.fullmatch(r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})", code)
    need(match is not None, "SRT 时间码无效 " + code)
    h, m, s, ms = map(int, match.groups())
    return Fraction(3600 * h + 60 * m + s) + Fraction(ms, 1000)


def check_captions(request, rows, shots):
    """Match one explicit SRT cue per slash-separated phrase. Never infer a cover offset."""
    if "srt" not in request:
        need("cover_frames" not in request, "封面偏移需要对应的 SRT")
        return
    offset = Fraction(request.get("cover_frames", 0), 1) / Fraction(request["fps"])
    blocks = re.split(
        r"\n\s*\n", Path(request["srt"]).read_text(encoding="utf-8-sig").strip()
    )
    pos = 0
    prior = None
    tolerance = Fraction(1, 1000)
    for row, shot in zip(rows, shots, strict=True):
        first = pos + 1
        starts = []
        sid = shot["id"]
        for label in row["口播"].split(" / "):
            pos += 1
            key = f"{sid} 字幕第 {pos} 条"
            need(pos <= len(blocks), key + " 缺失")
            block = blocks[pos - 1].splitlines()
            need(
                len(block) >= 3 and block[0].strip() == str(pos),
                key + " 编号或内容异常",
            )
            codes = block[1].split("-->")
            need(len(codes) == 2, key + " 时间码无效")
            a, b = [subtitle_time(code.strip()) - offset for code in codes]
            need(a < b and (prior is None or prior <= a), key + " 时间重叠或倒序")
            need(
                "".join(block[2:]).strip() == label.strip() and label.strip(),
                key + " 与镜头表口播不符，回查显示稿",
            )
            prior = b
            starts.append(a)
        u, v = Fraction(row["起始秒"]), Fraction(row["结束秒"])
        delta = [starts[0] - u, prior - v]
        need(
            max(map(abs, delta)) <= tolerance,
            f"{sid} 字幕第 {first}–{pos} 条与镜头表边界不符，请核对 cover_frames、时钟和字幕版本",
        )
        shot["captions"] = dict(
            first=first,
            last=pos,
            cover_frames=request.get("cover_frames", 0),
            boundary_ms=[round(float(x * 1000), 3) for x in delta],
        )
    need(pos == len(blocks), "字幕存在未匹配的末尾，先核对镜头表版本")


def inspect_table(x):
    fps = Fraction(x["fps"])
    rows = list(
        csv.DictReader(Path(x["table"]).read_text(encoding="utf-8-sig").splitlines())
    )
    need(rows and fps > 0 and x["frames"] > 0, "缺镜头或帧率无效")
    keys = set()
    end = 0
    last = -1000
    active = marks = 0
    results = []
    for row in rows:
        sid = row["镜号"]
        need(sid.strip() and sid not in keys, "镜号为空或重复 " + sid)
        keys.add(sid)
        a, b = (round(Fraction(row[k]) * fps) for k in ["起始秒", "结束秒"])
        need(
            a == end and a < b <= x["frames"], f"{sid} 第 {a} 帧与上个出点 {end} 不衔接"
        )
        end = b
        kind = row["镜头类型"]
        need(
            kind in ("线稿", "原片局部", "批注", "保留原片"), sid + " 未知类型 " + kind
        )
        risks = []
        for key in ("问题", "口播", "选择依据"):
            need(row[key].strip(), sid + " 缺 " + key)
        if kind != "保留原片":
            if not authored(row["备选思路"]) or idea(row["备选思路"]) == idea(
                row["选择依据"]
            ):
                risks.append("缺不同表达候选")
            va, vb = [round(Fraction(row[k]) * fps) for k in ("视觉入点", "视觉出点")]
            need(a <= va < vb <= b, sid + " 视觉入出点越界")
            if (va - last) / fps < Fraction(3, 10):
                risks.append(f"与上一镜仅间隔 {va - last} 帧")
            last = vb
            if kind == "批注":
                marks += vb - va
            else:
                active += vb - va
            if kind == "线稿":
                risks.append("回查线稿、逐拍原话与实际出镜")
            elif not row["原片证据"].strip():
                risks.append("补证据来源")
        if kind == "保留原片" and re.search(
            "因为|区别|但是|所以|分为|分成|轮到", row["口播"]
        ):
            risks.append("复核关系，不能直接归为铺垫")
        results.append(
            {
                "id": sid,
                "span": [a, b],
                "question": row["问题"],
                "pick": kind,
                "review": risks,
            }
        )
    need(end == x["frames"], "镜头表和当前正文长度不一致")
    check_captions(x, rows, results)
    return {
        "shots": results,
        "planned_frames": active,
        "annotation_frames": marks,
        "coverage": round(active / end, 5),
        "status": "needs_review",
    }


def proposal(x):
    shot = x["shot"]
    fps = Fraction(x["fps"])
    need(Fraction(shot["fps"]) == fps, "帧率不匹配")
    a, b = shot["start"], shot["start"] + shot["frames"]
    need(0 <= a < b <= x["frames"], "分镜超出正文")
    beats = shot["beats"]
    need(
        len(beats) >= 2
        and len(x["actions"]) == len(beats)
        and all(authored(a) for a in x["actions"])
        and len(set(map(idea, x["actions"]))) == len(beats),
        "关系段需至少两拍，动作逐一对应",
    )
    need(
        authored(shot["reason"])
        and authored(x["alternative"])
        and idea(x["alternative"]) != idea(shot["reason"]),
        "缺备选或只改了空白和标点",
    )
    need(
        "relation" not in shot or x["need"] == shot["relation"],
        "需求与镜头关系类型不符",
    )
    need(
        x["need"] in ["mechanism", "structure", "comparison", "cause"],
        "只接受关系类图解，事实证明使用可查证素材",
    )
    need(
        authored(x["question"]) and authored(x["visible"]) and x["cue"].strip(),
        "缺问题、已有信息或原话",
    )
    keys = []
    actions = []
    last = last_speech = -1
    cursor = 0
    indices, words = x.get("word_indices"), x.get("words")
    if indices is not None or words is not None:
        need(
            indices
            and words
            and len(indices) == len(beats)
            and indices == sorted(set(indices))
            and 0 <= indices[0] <= indices[-1] < len(words),
            "触发词缺失、重复或没有指向本次词表",
        )
        prior = 0
        for a0, b0, term in words:
            need(
                prior <= a0 < b0 <= float(x["frames"] / fps) + 0.001 and term.strip(),
                "本次词表乱序、越界或为空",
            )
            prior = b0
    for i, (beat, action) in enumerate(zip(beats, x["actions"])):
        f = beat["frame"]
        spoken = beat["spoken"]
        word = beat["word"]
        need(
            last < f < shot["frames"]
            and last_speech < spoken < shot["frames"]
            and abs(f - spoken) <= fps / 5
            and word.strip()
            and x["cue"].find(word, cursor) >= 0
            and action.strip(),
            word + " 原话或时点不符",
        )
        cursor = x["cue"].index(word, cursor) + len(word)
        last_speech = spoken
        if indices is not None:
            at, _, actual = words[indices[i]]
            need(
                actual == word and round(at * fps) == a + spoken,
                f"第 {i + 1} 拍 {word} 与正文词表第 {indices[i]} 项或原声帧不符",
            )
        keys.append([float((a + spoken) / fps), word])
        actions.append([float((a + f) / fps), word, action])
        last = f
    span = [float(t / fps) for t in (a, b)]
    task = {
        "id": shot["shot"],
        "span": span,
        "question": x["question"],
        "cue": x["cue"],
        "need": x["need"],
        "anchors": keys,
    }
    if indices is not None:
        task["word_indices"] = indices
        task["quotation"] = match_quote(
            x["cue"], words, indices, a, b, fps, shot["shot"], x.get("cue_range")
        )
    else:
        need("cue_range" not in x, "标注引用范围需要先提供词表和触发词序")
        task["quotation"] = {"status": "needs_word_timing"}
    options = [
        {
            "type": "line_art",
            "sketch": x["sketch"],
            "idea": shot["reason"],
            "beats": actions,
        },
        {"type": "concept", "idea": x["alternative"]},
    ]
    row = {
        "id": shot["shot"],
        "pick": "line_art",
        "visible": x["visible"],
        "layout": "inset",
        "reason": shot["reason"],
        "range": span,
        "asset": x["asset"],
        "options": options,
    }
    return {
        "task": task,
        "row": row,
        "status": "needs_review",
        "checks": ["静音读图", "原话与来源", "构图遮挡", "动作节奏"]
        + ([] if indices is not None else ["补齐原话词组时间和触发词序，不能交接"]),
    }


def process(x, out):
    need(x["mode"] in ("audit", "propose"), "mode 应为 audit 或 propose")
    if x["mode"] == "audit":
        need(
            not set(x).difference(
                ("schema", "mode", "fps", "frames", "table", "srt", "cover_frames")
            ),
            "镜头表检查不接受提案字段",
        )
        return inspect_table(x)
    need(
        not {"srt", "table", "cover_frames"}.intersection(x),
        "提案不使用旧镜头表、字幕或封面偏移",
    )
    return proposal(x)


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


if __name__ == "__main__":
    from module_io import entry

    raise SystemExit(entry(process, __doc__))
