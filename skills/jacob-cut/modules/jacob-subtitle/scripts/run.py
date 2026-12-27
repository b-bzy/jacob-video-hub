"""Display-only SRT handoff and alignment diagnostics."""

import re
import textwrap
import unicodedata
from fractions import Fraction
from pathlib import Path


# Keep signs, scale and the unit attached to their own quantity. Longer units win.
_CN = "零〇一二三四五六七八九十百千万亿两"
_COUNT = rf"(?:[0-9]+(?:\.[0-9]+)?(?:千|百万|千万|万亿|万|亿)?|[{_CN}]+(?:点[{_CN}]+)?)"
_UNIT = (
    r"个百分点|百分比|个小时|分钟|小时|个月|万元|亿元|毫秒|公里|千米|公斤|"
    r"分之|大类|大块|%|‰|篇|次|天|人|成|年|倍|元|秒|类|块|套|家|台|条|份|张|种|件|万|亿|岁|个|周|月|日|分|名|组"
)
_FEATURE = re.compile(
    rf"第{_COUNT}(?:{_UNIT})?|"
    rf"(?:正|负|[+\-])?{_COUNT}(?:多|余)?(?:{_UNIT})|"
    rf"(?:正|负|[+\-])?[0-9]+(?:\.[0-9]+)?(?:千|百万|千万|万亿|万|亿)?(?:多|余)?|"
    rf"(?:正|负|[+\-])?[{_CN}]*[十百千万亿][{_CN}]*(?:点[{_CN}]+)?(?:多|余)?|"
    rf"[{_CN}]+(?:多|余)|"
    r"可能|仅限|只有|不一定|将近|大约|至少|至多|不到|没有|不能|不会|不超过|不低于|不高于|并非|未必|"
    r"不可能|不足|超过|低于|高于|少于|多于|不少于|不多于|约(?=[0-9零一二三四五六七八九十两])|"
    r"几乎|大概|从未|未曾|未能|未达到|未达|还未|尚未|不是|不|没"
)


def protected(text):
    value = unicodedata.normalize("NFKC", text).replace("−", "-")
    # Punctuation does not create a measurement or move a sign to another number.
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", value)
    # In speech, view counts can use 个 followed by a redundant classifier.
    # Keep the quantity (including 多/余) and only align the classifier in that context.
    value = re.sub(
        rf"({_COUNT}(?:多|余)?)(?:个|次)(?:的)?(?:一个)?(?=播放|浏览|点击)",
        r"\1次",
        value,
    )
    return [m[0] for m in _FEATURE.finditer(value)]


def ms(h, m, s, f):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f)


def ts(value):
    h, r = divmod(value, 3600000)
    m, r = divmod(r, 60000)
    s, f = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02},{f:03}"


def read_srt(path):
    rows = []
    time = r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})"
    for cue in re.split(r"\n\s*\n", Path(path).read_text(encoding="utf-8-sig").strip()):
        lines = cue.splitlines()
        need(len(lines) >= 3 and lines[0].isdigit(), "SRT 段号或正文缺失")
        need(len(lines) <= 4, f"第 {lines[0]} 条实际断行超过两行")
        found = re.fullmatch(time + r"\s*-->\s*" + time, lines[1])
        need(found, "SRT 时点格式错误")
        rows.append(
            {
                "start": ms(*found.groups()[:4]) / 1000,
                "end": ms(*found.groups()[4:]) / 1000,
                "text": "".join(lines[2:]),
            }
        )
    return rows


def process(x, out):
    fps = Fraction(x["fps"])
    frames = x["frames"]
    need(fps > 0 and type(frames) is int and frames > 0, "时间参数无效")
    need(("srt" in x) != ("cues" in x), "请选择一个字幕来源")
    cues = read_srt(x["srt"]) if "srt" in x else x["cues"]
    words = x.get("words", [])
    sentence = x.get("timing") == "sentence"
    terms = x.get("terms", [])
    need(not terms or words, "必留词缺原声词表")
    transcript = "".join(w[2] for w in words)
    for term in terms:
        need(term.strip() and term in transcript, f"必留词不在正文词表中 {term}")
    limit = x.get("max_chars", 18)
    need(type(limit) is int and limit > 0 and cues, "字幕为空或行宽无效")
    glossary = x.get("glossary", {})
    need(all(k.strip() and v.strip() for k, v in glossary.items()), "空词条")
    mapping = (
        re.compile("|".join(map(re.escape, sorted(glossary, key=len, reverse=True))))
        if glossary
        else None
    )
    last = 0
    issues = []
    changes = []
    lines = []
    offsets = []
    per_cue = []
    prior = -1
    for start, end, word in words:
        need(
            prior <= start < end
            and 0 <= start
            and end <= float(frames / fps) + 0.001
            and word.strip(),
            "词表越界或乱序",
        )
        prior = end
    matched = 0
    for i, cue in enumerate(cues, 1):
        a, b = [round(cue[k] * 1000) for k in ("start", "end")]
        text = cue["text"].strip()
        need(
            last <= a < b <= round(frames * 1000 / fps) + 1
            and text
            and "\n" not in text,
            f"第 {i} 条重叠、越界或为空",
        )
        last = b
        display = mapping.sub(lambda m: glossary[m[0]], text) if mapping else text
        if display != text:
            changes.append({"cue": i, "from": text, "to": display})
        if words:
            local = [w for w in words if a <= round(w[0] * 1000) < b]
            matched += len(local)
            if not local:
                issues.append([i, "缺原声对应"])
                continue
            delta = max(
                abs(a - round(local[0][0] * 1000)), abs(b - round(local[-1][1] * 1000))
            )
            offsets.append(delta)
            per_cue.append(
                {
                    "cue": i,
                    "in_ms": a - round(local[0][0] * 1000),
                    "out_ms": b - round(local[-1][1] * 1000),
                    "max_error_ms": delta,
                    "review_over_two_frames": delta > 2000 / fps,
                }
            )
            if delta > 200:
                issues.append([i, "偏移超过 0.2 秒", delta])
            raw = "".join(w[2] for w in local)
            if protected(raw) != protected(display):
                issues.append([i, "核对数字与限定语", raw, display])
            required = set(terms) | set(cue.get("protect", []))
            if required:

                def positions(value, required=required):
                    return [
                        t
                        for _, t in sorted(
                            (m.start(), token)
                            for token in required
                            for m in re.finditer(re.escape(token), value)
                        )
                    ]

                if positions(raw) != positions(display):
                    issues.append(
                        [
                            i,
                            "必留词缺失、增加或换序",
                            positions(raw),
                            positions(display),
                        ]
                    )
            for token in cue.get("protect", []):
                need(
                    isinstance(token, str) and token.strip() and token in raw,
                    f"第 {i} 条保留词与原声不符",
                )
                if raw.count(token) != display.count(token):
                    issues.append([i, "必留语义变化", token, raw, display])
        elif cue.get("protect"):
            issues.append([i, "保留词缺原话，无法检验"])
        wrapped = textwrap.wrap(display, width=limit, break_on_hyphens=False)
        if len(wrapped) > 2:
            issues.append([i, "超过两行"])
        lines.append(f"{i}\n{ts(a)} --> {ts(b)}\n" + "\n".join(wrapped))
    if matched != len(words):
        issues.append([None, "存在未被任何字幕覆盖的词", len(words) - matched])
    if out and len(lines) == len(cues):
        (out / "字幕.srt").write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    return {
        "status": "blocked"
        if issues
        else ("awaiting_review" if words and not sentence else "needs_word_timing"),
        "issues": issues,
        "changes": changes,
        "count": len(cues),
        "word_count": len(words),
        "verified_offsets_ms": [] if sentence else offsets,
        "timing_review": [] if sentence else per_cue,
        "max_error_ms": None if sentence else max(offsets, default=None),
    }


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


if __name__ == "__main__":
    from module_io import entry

    raise SystemExit(entry(process, __doc__))
