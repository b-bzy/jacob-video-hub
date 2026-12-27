"""Portable, versioned contracts. All frame numbers except start are local to the shot."""

import hashlib
from datetime import datetime, timezone
import re
import json
import math
import os
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return Path(path).read_text(encoding="utf-8")


def load(path):
    return json.loads(read(path))


def save(path, obj):
    path = Path(path)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete=False
    ) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    os.replace(f.name, path)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def need(ok, why):
    if not ok:
        raise ValueError(why)


def schema(kind, value):
    """Validate the local, deliberately small JSON Schema vocabulary without a network dependency."""

    def visit(rule, x, path):
        typ = rule.get("type")
        types = {
            "integer": (int,),
            "string": (str,),
            "object": (dict,),
            "array": (list,),
            "number": (float, int),
        }
        if typ:
            need(type(x) in types[typ], f"{path} 应为 {typ}")
        if "enum" in rule:
            need(x in rule["enum"], path + " 版本或取值不支持")
        if isinstance(x, str):
            need(len(x.strip()) >= rule.get("minLength", 0), path + " 不能为空")
        if isinstance(x, (int, float)):
            need(
                math.isfinite(x)
                and rule.get("minimum", -math.inf)
                <= x
                <= rule.get("maximum", math.inf),
                path + " 超出范围",
            )
        if isinstance(x, list):
            need(
                rule.get("minItems", 0) <= len(x) <= rule.get("maxItems", math.inf),
                path + " 数量不符",
            )
            if "items" in rule:
                for i, item in enumerate(x):
                    visit(rule["items"], item, f"{path}[{i}]")
        if isinstance(x, dict):
            for key in rule.get("required", []):
                need(key in x, path + " 缺 " + key)
            for k, v in x.items():
                if k in rule.get("properties", {}):
                    visit(rule["properties"][k], v, path + "." + k)
                elif rule.get("additionalProperties") is False:
                    raise ValueError(path + " 未声明字段 " + k)

    visit(load(ROOT / "schemas" / (kind + ".json")), value, kind)


def validate(x):
    from engine.broll_title import title_events
    from engine.broll_pencil import direction_for

    schema("input", x)
    fps = Fraction(x["fps"])
    need(12 <= fps <= 120, "fps 不支持")
    w, h = x["size"]
    need(
        not (w % 2 or h % 2) and w * h * x["frames"] <= 2_000_000_000,
        "像素预算超限或画布非偶数",
    )
    n = x["title_frames"]
    letters = title_events([x["title"]], fps)
    need(
        (letters and n > letters[-1]["frame"] + math.ceil(fps / 5))
        or (x["title"] == "" and n == 0),
        "标题窗口过短，退回分镜",
    )
    end = n
    reveals = set()
    exact = {c["frame"] for c in x["beats"] if c["frame"] == c["spoken"]}
    for i, s in enumerate(x["strokes"]):
        a, b = s["span"]
        need(end <= a < b <= x["frames"], f"第 {i + 1} 笔越界、重叠或标题仍在场 @{a}")
        need(
            all(0 <= u < w and 0 <= v < h for u, v in s["points"]),
            f"第 {i + 1} 笔超出画布",
        )
        need(len(set(map(tuple, s["points"]))) > 1, "空笔路")
        try:
            direction_for(s["points"], w, h, x.get("ink_weight", "regular"))
        except ValueError as exc:
            raise ValueError(f"第 {i + 1} 笔 @{a} {exc}") from exc
        if "fill_at" in s:
            t = s["fill_at"]
            path = s["points"]
            area = sum(x1 * y2 - y1 * x2 for (x1, y1), (x2, y2) in zip(path, path[1:]))
            need(
                "fill" in s and path[0] == path[-1] and area != 0,
                f"第 {i + 1} 笔延迟上色需要填色和非空闭合笔路",
            )
            need(
                b <= t < x["frames"] and t in exact,
                f"第 {i + 1} 笔上色 @{t} 须在闭合后并对齐原话起帧",
            )
            reveals.add(t)
        end = b
    starts = [s["span"][0] for s in x["strokes"]]
    last = -1
    for cue in x["beats"]:
        at = cue["frame"]
        need(
            last < at
            and (at in starts or at in reveals)
            and cue["spoken"] < x["frames"]
            and abs(at - cue["spoken"]) <= fps / 5,
            f"{cue['word']} 触发偏移 @{at}",
        )
        last = at
    need(x["beats"][0]["frame"] == starts[0], "首笔必须有原话依据")
    return fps


def validate_standard(item):
    """Only match the exact explicitly reviewed example. Never infer permission from text."""
    need(re.fullmatch(r"[A-Za-z0-9_-]+", item["id"]), "案例编号不正确")
    folder = ROOT / "examples" / item["id"]
    meta = load(folder / "case.json")
    review = load(folder / "review.json")
    schema("review", review)
    need(
        all(
            meta.get(k) == item.get(k)
            for k in (
                "kind",
                "id",
                "skill",
                "scene",
                "relation",
                "ratio",
                "density",
                "version",
                "exclude",
                "approval",
                "input",
                "asset",
            )
        ),
        "案例目录和索引冲突",
    )
    fields = ("scene", "relation", "ratio", "density")
    stamp = datetime.fromisoformat(review["time"])
    need(
        stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc),
        "审核时间缺少时区或是未来时间",
    )
    note = review["evidence"].strip()
    need(
        review["case"] == item["id"]
        and review["version"] == item["version"]
        and review["asset"] == item["asset"]
        and item["approval"] == "approved"
        and item["input"] == review["input"] == digest(folder / "input/shot.json")
        and review["applies_to"] == {k: item[k] for k in fields}
        and all(
            re.fullmatch("[0-9a-f]{64}", review[k])
            for k in ("asset", "input", "evidence_sha256")
        )
        and review["evidence_sha256"] == hashlib.sha256(note.encode()).hexdigest(),
        "标准案例版本或确认记录不符",
    )
    check_permission(review)
    req = load(folder / "input/shot.json")
    need(all(req[k] == item[k] for k in fields), "案例场景和输入不一致")
    # A reviewer cannot identify a different movie by keeping the old file name.
    # Private files stay in the local object store. No copy into an installed skill.
    library = os.environ.get("JACOB_BROLL_CASES")
    if library:
        path = Path(library) / review["asset"]
    else:
        path = folder / "expected" / "approved.mp4"
    need(
        path.is_file() and path.stat().st_size > 0 and digest(path) == review["asset"],
        "找不到已确认的同版样片，按授权恢复原文件 " + item["id"],
    )
    return {"asset": review["asset"], "review": digest(folder / "review.json")}


def check_permission(review):
    """Reject contradictory records. Never treat an ambiguous response as consent."""
    import unicodedata

    def fold(value):
        return "".join(
            c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum()
        )

    quote = unicodedata.normalize("NFKC", review["evidence"]).strip().casefold()
    plain, scope = (fold(review[k]) for k in ("evidence", "scope"))
    invalid = re.compile(
        r"待确|待核|待审|待定|拒绝|退回|撤销|撤回|仅供|只作|只做|只供|仅作|仅参考|作为参考|保留为参考|"
        r"继续测试|继续试|不同意|未同意|没同意|没有同意|没有授权|没有确认|没有批准|无法同意|无权同意|不打算|没打算|不想|不应|别把|没通过|不跨期|不确认|未确认|没确认|未批准|不批准|不通过|未通过|"
        r"暂不|暂时不|不要|未授权|不授权|不可以|不能|别用|先不|先别|不是|不当|不作|不用|不设|"
        r"不升|未看|还没|不确定|再改|还要改|只限|仅限(?:本|这)|[仅只].{0,6}(?:本|这)(?:期|次|片|条)|"
        r"仅本|本期专用|单期|留作参考|先保留|考虑一下|不予|未决定|取消|尚未|"
        r"notapprov|notaccept|notconfirm|notyet|revoke|withdraw|reject|decline|pending|"
        r"projectonly|thisprojectonly|onetimeonly|forreference|referenceonly|^tbd$|^none$|^未知$|^无$"
    )
    # A question can provide the scope of a short answer but never be its own answer.
    unresolved = (
        r"能否|是否|可否|如果|假如|等我|待回复|尚待|先试|再定|再议|再说|另议|"
        r"没(?:有)?说|没决定|还没有决定|请确认|请批准|帮我确认|确认一下|确认收到|"
        r"可以试|不打算|我没提过|以后再|日后再|do(?:es)?you|wouldyou|pleaseconfirm|"
        r"pleaseapprove|canthis|canyou|couldyou|undecided|mightapprove|ifapproved"
    )
    need(
        plain
        and scope
        and not re.search(unresolved,plain)
        and not any(invalid.search(v) for v in (scope, plain))
        and not re.search(r"\b(?:not|no|never|don['’]?t|cannot|can['’]?t)\b", quote)
        and "?" not in quote
        and not plain.endswith(("吗", "么", "呢", "吧")),
        "仅参考或未确认的记录不能作为标准",
    )
    need(
        fold(review["basis"])
        not in ("", "待补", "待定", "未知", "无", "todo", "none", "tbd", "pending"),
        "标准案例须能回查实际决定",
    )
    scope_words = r"跨期|跨项目|以后|今后|后续同类|同类.{0,6}标准|标准案例|标准样[片例]|全局标准|长期复用|golden|crossproject|futureprojects"
    # Direct answers such as "可以" require the actual version-specific question.
    question = unicodedata.normalize("NFKC", review.get("question", ""))
    asked = fold(question)

    def names_exactly(key):
        ident = re.escape(unicodedata.normalize("NFKC", review[key]))
        return re.search(
            r"(?<![A-Za-z0-9._-])" + ident + r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])",
            question,
        )

    explicit = re.search(scope_words, plain) and re.search(
        r"确认|同意|批准|就用|可以|定为|列为|作为|设为|按这|沿用|复用|用这|采用|照这|approve|accept|confirm|use",
        plain,
    )
    answer = (
        plain
        in {
            "同意",
            "确认",
            "批准",
            "可以",
            "用这版",
            "就用这版",
            "好",
            "是",
            "yes",
            "approved",
            "confirmed",
            "ok",
        }
        and re.search(scope_words, asked)
        and not invalid.search(asked)
        and names_exactly("case")
        and names_exactly("version")
    )
    need(explicit or answer, "未确认同版样片可作跨期标准，不能靠项目内同意晋升")


def choices(x):
    """Explain every included/excluded entry. Entries cannot approve this job."""
    matches, excluded, seen = [], [], set()
    for item in load(ROOT / "examples/index.json"):
        ident = item["id"]
        need(
            ident not in seen and re.fullmatch(r"[A-Za-z0-9_-]+", ident),
            "案例编号重复或无效",
        )
        seen.add(ident)
        kind = item["kind"]
        core = {k: item[k] for k in ("id", "version", "kind")}
        miss = [k for k in ("scene", "relation", "ratio", "density") if item[k] != x[k]]
        if kind not in ("Reference", "Golden"):
            excluded.append(core | {"reason": "回归、反例和边界条件不直接套用"})
            continue
        if "scene" in miss or "relation" in miss or (kind == "Golden" and miss):
            excluded.append(core | {"reason": "不匹配 " + "、".join(miss)})
            continue
        if kind == "Golden":
            core.update(validate_standard(item))
        else:
            need(
                item["approval"] in ("pending", "reference-only"),
                "参考案例不能携带标准授权",
            )
            folder = ROOT / "examples" / ident
            meta = load(folder / "case.json")
            need(
                all(meta.get(k) == v for k, v in item.items())
                and meta.get("source", "").strip(),
                "参考案例索引、范围或出处冲突 " + ident,
            )
            core["source"] = meta["source"]
        matched = [
            k for k in ("scene", "relation", "ratio", "density") if k not in miss
        ]
        core.update(matched=matched, exclude=item["exclude"], different=miss)
        matches.append((len(matched), kind == "Golden", core))
    ordered = [m[2] for m in sorted(matches, key=lambda t: t[:2], reverse=True)]
    excluded.extend(v | {"reason": "匹配排序在前三项之后"} for v in ordered[3:])
    return {"selected": ordered[:3], "excluded": excluded, "approval": False}


def select(x):
    return choices(x)["selected"]
