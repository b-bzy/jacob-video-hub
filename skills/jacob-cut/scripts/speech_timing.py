"""Map authored cue starts and chapter names to the same cut as the voice."""

import itertools

from check_plan import require


def align(case, body):
    ids = body["source_word_indices"]
    words = body["words"]
    require(
        ids
        and len(ids) == len(words)
        and all(type(i) is int and i >= 0 for i in ids)
        and ids == sorted(set(ids)),
        "原片词序和底片不一致",
    )
    clock = dict(zip(ids, words))
    require(body["fps"] == "30", "该试验的手绘笔速与音频采样只适用 30 fps")
    fps = 30
    total = body["frames"]

    def frame(key):
        require(type(key) is int and key in clock, f"触发词 {key} 已被剪掉")
        return round(clock[key][0] * fps)

    # Give connected captions a shared boundary. Split a longer natural breath evenly.
    rows = case["captions"]
    require(rows and rows[0]["from"] == ids[0], "字幕起点应为第一处保留原话")
    require(
        all(type(item["from"]) is int and item["from"] in clock for item in rows),
        "字幕起点指向删除的词",
    )
    require(
        [item["from"] for item in rows] == sorted({item["from"] for item in rows}),
        "字幕起点重复或倒序",
    )
    require(
        3 <= len(case["chapters"]) <= 7 and case["chapters"][0]["from"] == ids[0],
        "章节从第一处原话开始，共 3 至 7 章",
    )
    boundaries = [0.0]
    for item in rows[1:]:
        k = item["from"]
        pos = ids.index(k)
        prior = words[pos - 1][1]
        at = clock[k][0]
        # A shared edge at the midpoint minimizes the larger of the two timing errors.
        # Preserve the exact speech timestamps in words. Never retime audio to improve this score.
        boundaries.append(round((prior + at) / 2, 3))
    boundaries.append(total / fps)
    require(all(a < b for a, b in itertools.pairwise(boundaries)), "字幕起点重复或倒序")
    cues = [
        {"start": a, "end": b, "text": row["text"], "protect": row["protect"]}
        for row, a, b in zip(rows, boundaries, boundaries[1:])
    ]
    sub = {
        "schema": 1,
        "fps": "30",
        "frames": total,
        "words": words,
        "cues": cues,
        "max_chars": 13,
    }
    chapters = {
        "fps": "30",
        "frames": total,
        "seed": "governance-pilot-1",
        "chapters": [
            {"name": ch["name"], "start": (frame(ch["from"]) / fps if i else 0)}
            for i, ch in enumerate(case["chapters"])
        ],
    }
    starts = [c["start"] for c in chapters["chapters"]]
    require(
        all(a < b for a, b in zip(starts, starts[1:] + [total / fps])),
        "章节时点重复、乱序或越界",
    )
    return sub, chapters, clock, frame


def illustration(case, body, clock, frame, stop_word, profile="preview"):
    """Derive the single shot from source word indices. There is no layout dependency."""
    import math

    require(profile in ("preview", "master"), "未知图解画质")
    story = case["story"]
    beats = story["beats"]
    total = body["frames"]
    begin = frame(beats[0]["from"])
    end = frame(stop_word)
    require(0 < begin < end < total, "线稿入出点不合法")
    # Allocate a fresh timing for each authored group, keeping at least one hold frame per group.
    spans = [frame(row["from"]) - begin for row in beats] + [end - begin]
    strokes = []
    events = []
    multiple = 4 if profile == "master" else 1
    for k, (a, b) in enumerate(zip(spans, spans[1:])):
        group = beats[k]["strokes"]
        require(b - a > len(group) * 2, "触发词之间的落笔时间不足")
        events.append(dict(word=clock[beats[k]["from"]][2], frame=a, spoken=a))
        lengths = [
            sum(math.dist(u, v) for u, v in zip(st["points"], st["points"][1:]))
            for st in group
        ]
        require(min(lengths) > 0, "空笔路")
        budget = min(b - a - 1, max(7, round((b - a) * 0.82)))
        extra = budget - 2 * len(group)
        require(extra >= 0, "该语速会丢失笔画，请重做分镜")
        t = a
        for idx, stroke in enumerate(group):
            stop = (
                a
                + 2 * (idx + 1)
                + round(extra * sum(lengths[: idx + 1]) / sum(lengths))
            )
            strokes.append(
                stroke
                | dict(
                    span=[t, stop],
                    points=[[multiple * x, multiple * y] for x, y in stroke["points"]],
                )
            )
            t = stop
    shot = dict(
        schema=1,
        shot="raw-" + case["case"],
        scene="explainer",
        relation=story["relation"],
        ratio="16:9",
        density="medium",
        fps="30",
        start=begin,
        frames=end - begin,
        size=[768 * multiple, 432 * multiple],
        title="",
        title_frames=0,
        beats=events,
        strokes=strokes,
        reason=story["idea"],
    )
    proposal = dict(
        schema=1,
        mode="propose",
        fps="30",
        frames=total,
        actions=[b["action"] for b in beats],
        words=body["words"],
        word_indices=[body["source_word_indices"].index(b["from"]) for b in beats],
        question=story["question"],
        cue="".join(w[2] for w in body["words"]),
        cue_range=[0, len(body["words"])],
        need=story["relation"],
        visible=story["visible"],
        alternative=story["alternative"],
        sketch="still.png",
        asset="overlay.mov",
        shot=shot,
    )
    return shot, proposal
