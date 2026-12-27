"""Compare an earlier layout's count reveals to a reviewed, source-bound estimate of spoken numbers."""

import copy
from decimal import ROUND_HALF_UP, Decimal

from check_plan import require
from shadow import sha
from workflow_project import load


def validate(raw, specification):
    require(
        specification["schema"] == 1
        and specification["approval"] is False
        and specification["fps"] == 30
        and str(raw["fps"]) == "30"
        and specification["basis"].strip(),
        "仅限记录来由的 30 fps 试排",
    )
    words = dict(zip(raw["source_word_indices"], raw["words"], strict=True))
    points = specification["observations"]
    require(
        len(points) > 0 and len({p["label"] for p in points}) == len(points),
        "数字标记缺失或重复",
    )
    prev = -1
    for p in points:
        require(p["source_word"] in words, "原词被剪掉")
        start, end, text = words[p["source_word"]]
        require(
            text == p["spoken"] and (p["label"].split("次")[0] in text),
            "原词与数字、限定词不符 " + text,
        )
        t = Decimal(str(p["at_seconds"]))
        frame = int((t * 30).to_integral_value(rounding=ROUND_HALF_UP))
        require(
            prev < frame == p["heard_frame"] < raw["frames"]
            and round(start * 30) - 2 <= frame < round(end * 30) + 2
            and abs(p["render_frame"] - frame) <= 2
            and p["detail"].strip(),
            "标记顺序、音节位置或显示误差超限 " + p["label"],
        )
        prev = frame
    for prompt in specification["omit_prompts"]:
        a, b = prompt["span"]
        require(
            0 <= a < b <= raw["frames"]
            and b - a < 15
            and prompt["text"].endswith("篇？")
            and any(
                p["role"] == prompt["role"] and p["render_frame"] == b for p in points
            ),
            "只允许收起数字前少于半秒的指定问题",
        )


def retime(manuscript, points):
    updated = copy.deepcopy(manuscript)
    events = updated["sequence"]
    for p in points:
        before, after = p["original_frame"], p["render_frame"]
        if p["role"] == "结论":
            require(
                before == after == updated["timing"]["out"]
                and p["label"] == updated["closing"][1],
                "不能借数量修改结论或讲者回场",
            )
            continue

        def active(row):
            return row["rows"][row["active"] - 1] if row["active"] else []

        key = [p["role"], p["label"]]
        found = next((i for i, row in enumerate(events) if active(row) == key), None)
        require(
            found is not None and events[found]["at"] == before,
            "原数字或第一次出现时间不同 " + p["label"],
        )
        if before == after:
            continue
        prior, current = events[found - 1], events[found]
        require(
            0 < found
            and prior["active"] == current["active"]
            and prior["at"] <= after < before
            and active(prior)[0] == p["role"]
            and active(prior)[1].endswith("？"),
            "数量提示不得越过前一条语义或改变角色",
        )
        if after == prior["at"]:
            prior["rows"] = copy.deepcopy(current["rows"])
        else:
            events.insert(found, {**copy.deepcopy(current), "at": after})
    return updated


def adjusted(root, runs, manuscript, control, spec):
    data = load(spec)
    require(
        sha(root / "recipe.json") == data["recipe_sha256"]
        and sha(runs["voice"] / "output/人声.wav") == data["voice_sha256"],
        "独立人声或配方变化，重新复听",
    )
    raw = load(runs["roughcut"] / "output/result.json")
    validate(raw, data)
    old = load(control / "收窗对照.json")
    require(
        old["approval"] is False
        and old["basis"] == sha(root / "test.json")
        and old["frames"] == raw["frames"]
        and not old.get("counts"),
        "须比较原收窗试排",
    )
    return retime(manuscript, data["observations"]), data, old


def compare_labels(old, new, spec, n):
    """Check the exact old/new words at each frame. Only planned reveals may differ."""

    def expand(log):
        result = []
        for row in log:
            start, stop = row["span"]
            require(start == len(result) < stop <= n, "台词时间表缺帧或重叠")
            result.extend([row["labels"]] * (stop - start))
        require(len(result) == n, "台词时间表没有覆盖正文")
        return result

    windows = [
        p for p in spec["observations"] if p["original_frame"] != p["render_frame"]
    ]
    for i, (a, b) in enumerate(zip(expand(old), expand(new))):
        active = [p for p in windows if p["render_frame"] <= i < p["original_frame"]]
        hidden = [q for q in spec["omit_prompts"] if q["span"][0] <= i < q["span"][1]]
        if hidden:
            prompt = hidden[0]
            require(
                not active
                and len(hidden) == 1
                and [r[1] for r in a if r[0] == "summary"]
                == [prompt["role"], prompt["text"]]
                and [r for r in a if r[:2] != ["summary", prompt["text"]]] == b,
                f"指定短问题以外的内容有变化 @{i}",
            )
            continue
        if not active:
            require(a == b, f"无关画面文字或坐标变化 @{i}")
            continue
        require(
            len(active) == 1
            and [r for r in a if r[0] != "summary"]
            == [r for r in b if r[0] != "summary"],
            f"台词或导航变化 @{i}",
        )
        point = active[0]
        prev = [r for r in a if r[0] == "summary"]
        now = [r for r in b if r[0] == "summary"]
        require(
            len(prev) == len(now) == 2
            and prev[0] == now[0]
            and prev[1][1].endswith("？")
            and [r[1] for r in now] == [point["role"], point["label"]],
            f"数字、提要或坐标不符 @{i}",
        )
    return [[p["render_frame"], p["original_frame"]] for p in windows]
