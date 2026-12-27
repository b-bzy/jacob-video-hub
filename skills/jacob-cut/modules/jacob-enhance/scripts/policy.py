"""Shared metadata rules. No media access or model loading."""

KINDS = ("presenter", "footage", "screen", "evidence", "editable")
VIEWS = ("horizontal", "vertical", "xiaohongshu")
ISSUES = ("blur", "noise", "compression", "small_text")


def pair(value):
    return (isinstance(value, list) and len(value) == 2
            and all(type(n) is int and n > 0 for n in value))


def identify(row):
    if not isinstance(row, dict) or set(row) - {
        "id", "view", "kind", "source", "target", "observation", "frames"
    }:
        raise ValueError("区域字段无效")
    if not isinstance(row.get("id"), str) or not row["id"].strip():
        raise ValueError("请指明区域或镜头 id")
    if row.get("kind") not in KINDS or row.get("view") not in VIEWS:
        raise ValueError("画幅或素材类型无效")
    if "frames" in row:
        span = row["frames"]
        if not (isinstance(span, list) and len(span) == 2
                and all(type(i) is int for i in span) and 0 <= span[0] < span[1]):
            raise ValueError("正文帧范围无效")
    return row["view"], row["id"], row["kind"]


def classify(row):
    identify(row)
    source, target = row.get("source"), row.get("target")
    if any(v is not None and not pair(v) for v in (source, target)):
        raise ValueError("源裁区和显示尺寸必须是正整数宽高")
    cue = row.get("observation", "auto")
    if cue not in ("auto", "clear", *ISSUES):
        raise ValueError("未知清晰度观察结论")
    if row["kind"] == "editable":
        return "native", "按目标画布重新渲染可编辑层"
    if cue == "clear":
        return "keep", "本次实看确认清楚"
    if cue in ISSUES:
        return "plan", cue
    if source is None or target is None:
        return "inspect", "缺少有效裁区或实际显示尺寸"
    if any(a < b for a, b in zip(source, target)):
        return "plan", "有效裁区像素不足"
    return "keep", "像素足够，沿用原素材"


def decisions(request):
    if not (isinstance(request, dict) and set(request) == {"schema", "items"}
            and type(request["schema"]) is int and request["schema"] == 1
            and isinstance(request["items"], list)):
        raise ValueError("需要 schema 1 和 items 数组")
    result = {}
    for row in request["items"]:
        key = identify(row)
        if key in result:
            raise ValueError("区域重复 " + str(key))
        action, reason = classify(row)
        result[key] = dict(row, action=action, reason=reason)
    return result
