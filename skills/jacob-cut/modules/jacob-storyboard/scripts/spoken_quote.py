"""Shared, file-only proof of which spoken words a storyboard actually quotes."""

from bisect import bisect_right
from difflib import SequenceMatcher
from fractions import Fraction
import hashlib
import json
import re
import unicodedata


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def idea(text):
    """Catch superficial rewording. Similar meaning still needs a reviewer."""
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def authored(text):
    return idea(text) not in {
        "",
        "待定",
        "待补",
        "略",
        "同上",
        "无",
        "占位",
        "todo",
        "tbd",
        "待确认",
        "同前",
    }


def spoken(text):
    # Never normalise numbers to words. Keep decimal points, negatives, units, percent and operators.
    text = unicodedata.normalize("NFC", text)
    text = text.translate(
        str.maketrans("０１２３４５６７８９％＋－．", "0123456789%+-.")
    )
    text = re.sub(r"(?<=\d)\s+(?=\d)", " ", text)
    text = re.sub(r"(?<!\d)\s+|\s+(?!\d)", "", text)
    text = re.sub(r"(?<!\d)[,，:：]|[,，:：.](?!\d)", "", text)
    return re.sub(r'[。！？!?；;、（）()“”「」『』"\u200b]', "", text)


def difference(raw, quoted, offsets, words, lo, hi, sid):
    start, stop = offsets[lo], offsets[hi]
    changes = SequenceMatcher(None, raw, quoted, autojunk=len(raw) > 800).get_opcodes()
    for op, a, b, u, v in changes:
        if op == "equal":
            continue
        # Context before and after a quoted passage is optional.
        if op == "delete" and (
            (a == 0 and b <= start) or (b == len(raw) and a >= stop)
        ):
            continue
        where = max(a, start) if a < start < b else a
        j = min(len(words) - 1, max(0, bisect_right(offsets, where) - 1))
        supplied = quoted[u:v][:24] or "缺失"
        return f"{sid} 原话不符，正文词序 {j}（从 0 起），{words[j][0]:.3f} 秒「{words[j][2]}」，引文差异「{supplied}」。回查完整原声，不能用显示字幕替代。"
    return f"{sid} 原话缺少镜内完整词组或未按词界引用，复查正文词序 [{lo}, {hi})"


def match_quote(cue, words, indices, start, stop, fps, sid, specified=None):
    """Require a contiguous word-boundary quote covering the shot and all its spoken anchors."""
    fps = Fraction(str(fps))
    require(
        indices
        and all(type(k) is int and 0 <= k < len(words) for k in indices)
        and indices == sorted(set(indices)),
        sid + " 原话缺少有效触发词序",
    )
    touched = [
        i
        for i, (a, b, _) in enumerate(words)
        if round(Fraction(str(a)) * fps) < stop
        and round(Fraction(str(b)) * fps) > start
    ]
    lo = min([indices[0], *touched])
    hi = max([indices[-1], *touched]) + 1
    offsets = [0]
    tokens = []
    for _, _, text in words:
        token = spoken(text)
        require(token, sid + " 词表含纯标点，请并入相邻原话")
        tokens.append(token)
        offsets.append(offsets[-1] + len(token))
    raw = "".join(tokens)
    quoted = spoken(cue)
    require(quoted, sid + " 原话为空")
    if specified is not None:
        require(
            type(specified) is list
            and len(specified) == 2
            and all(type(i) is int for i in specified)
            and 0 <= specified[0] <= lo < hi <= specified[1] <= len(words),
            sid + " 引用词序未覆盖镜内原话或触发词",
        )
    bounds = {offset: i for i, offset in enumerate(offsets)}
    matches = []
    for first in range(lo + 1):
        last = bounds.get(offsets[first] + len(quoted))
        if (
            last is None
            or last < hi
            or (specified is not None and specified != [first, last])
        ):
            continue
        if raw.startswith(quoted, offsets[first]):
            matches.append((first, last))
    if not matches:
        raise ValueError(difference(raw, quoted, offsets, words, lo, hi, sid))
    require(len(matches) == 1, sid + " 原话出现多次，请用 cue_range 指明起止词序")
    first, last = matches[0]
    payload = dict(
        fps=str(fps),
        frames=[start, stop],
        indices=indices,
        range=[first, last],
        words=words[first:last],
    )
    return dict(
        status="matched",
        word_range=[first, last],
        shot_words=[lo, hi],
        frames=[start, stop],
        sha256=hashlib.sha256(
            json.dumps(payload, sort_keys=True, allow_nan=False).encode()
        ).hexdigest(),
    )


def verify_quote(task, words, fps):
    sid = task["id"]
    claimed = task.get("quotation")
    indices = task.get("word_indices")
    if claimed is not None:
        require(
            isinstance(claimed, dict)
            and claimed.get("status") == "matched"
            and indices,
            sid + " 分镜尚无逐词依据，补齐原话后再交接",
        )
    if claimed is not None or (indices is not None and "cue" in task):
        require("span" in task and "cue" in task, sid + " 分镜缺原话或时间范围")
        start, end = (round(Fraction(str(t)) * fps) for t in task["span"])
        requested = claimed.get("word_range") if claimed else None
        actual = match_quote(
            task["cue"], words, indices, start, end, fps, sid, requested
        )
        require(
            claimed is None or claimed == actual,
            sid + " 引用词序、正文切点或词组时间已变，请重查",
        )
        return actual
    return None
