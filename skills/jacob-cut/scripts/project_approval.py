"""Bind an actual project decision. A request never grants review or publication."""

import re
import unicodedata
from datetime import datetime, timezone
from hashlib import sha256

from check_plan import require
from workflow_dependencies import fingerprint
from workflow_project import load


def present(value):
    return isinstance(value, str) and value.strip().casefold() not in {
        "",
        "无",
        "待补",
        "待核",
        "未知",
        "待确认",
        "...",
        "todo",
        "tbd",
        "none",
        "pending",
    }


def statement(text, *, direct=False):
    """Reject pending, limited or contradictory wording in a recorded decision.

    This is never an approval detector. A person must first establish the speaker,
    the exact request being answered and the scope, then preserve the original text.
    """
    require(present(text), "无有效确认原话")
    quote = unicodedata.normalize("NFKC", text).casefold().strip()
    # Approving a storyboard can coexist with declining publication or a global default.
    # Ignore only a separate, explicit restriction on a downstream action. Keep the
    # complete original evidence in the decision record.
    restrictions = (
        r"(?:但|也)?(?:请)?(?:暂时不|暂不|先不|不要|不允许|不能|禁止|别|不)"
        r"(?:对外)?(?:发布|上传|推广|对外发|发出去|发片|切换正式流程|(?:提升|升|列|设|作|用作|当)(?:为|成)?(?:跨期|全局)?标准(?:案例|样片|样例)?)"
    )
    clauses = [v.strip() for v in re.split("[,。;!\n]+", quote)]
    statement_text = " ".join(v for v in clauses if not re.fullmatch(restrictions, v))
    plain = "".join(c for c in statement_text if c.isalnum())
    negative = (
        r"待核|待确|待审|待定|拒绝|退回|撤销|撤回|不同意|不确认|不批准|不通过|不授权|"
        r"不予|暂不|暂时不|确认不了|通过不了|还不能|不可以|不能定|不确定|尚未|先不|"
        r"(?:未|没(?:有)?|从没|无权|不曾)(?:明确|正式|说过?|表示|给出|给过)?"
        r"(?:同意|批准|授权|通过|看过|确认|获批|审过|决定|可以|许可|准许)|"
        r"(?:别|不要|不许|不能|不准|停止|暂缓)(?:先|再|直接|按|把|用|上|做|过|出|剪|确认|通过|批准|采用|制作|定稿|装配)|"
        r"先别|先保留|仅供|仅作|只作|只供|只当|仅参考|先参考|(?:留|用|作|当)(?:作|为|来)?参考|"
        r"(?:继续|仅供|仅用|还要|先做|只用来)(?:测试|试|复验)|只(?:看|校|核|审|确认|做)(?:一下|对)?(?:稿|文稿|字幕|台词|声音|音频|布局|版式|样片|草图|初案)|"
        r"(?:还|仍|再|先|需要|得|必须)(?:要|需|得)?(?:修改|调整|改|返工|看一看|测试)|"
        r"(?:先|需要|还要|请|麻烦|能否|可否|是否|帮我|给我|让我|等我|等你|询问|他问|如果|假如)(?:再|先|你|帮我|核对后)?(?:确认|审核|同意|批准|通过)|"
        r"确认(?:一下|收到|收悉|收到了|文稿|报告|稿件|数字|进度|情况|通知)|是否可以|能不能|可不可以|"
        r"后再(?:做|看|定|决定|剪|出片|确认)|取消确认|(?:尚|还)没|"
        r"如果|假如|是否|能否|等我|再确认|先试|只试|试用|仅测试|同意参考|用作试|试验用|样片看看|"
        r"没(?:有)?说|没有同意|(?:仅|只)(?:批准|同意|确认|通过)(?:文稿|字幕|封面|片头|声音|稿子)|"
        r"referenceonly|forreference|notapprov|notyet|notconfirm|dontapprove|pending|reject|decline|revok|withdraw|disapprov|unconfirm|unapprov"
    )
    require(
        not re.search(negative, plain)
        and not re.search(
            r"\b(?:not|no|never|cannot|don['’]?t|won['’]?t|can['’]?t|please confirm|please approve|if approved|would you|do you|test only|testing only|trial only|reference only|as a reference)\b",
            quote,
        )
        and "?" not in quote
        and not plain.endswith(("吗", "么", "呢", "是否")),
        "仅参考、退回、询问或未确定的意见不能用来批准分镜",
    )
    mandate = re.search(
        r"(?:直接|全程|全权|一键|自动|委托你|授权你|授权)(?:把这条|帮我|完成)?(?:剪完|出片|做完|完成剪辑|审稿并出片|制作成片)|剪完并验收|剪辑到成片|从剪辑到(?:成片|导出|发布)",
        plain,
    ) or re.search(
        r"\b(?:direct production|edit and deliver|produce the final (?:edit|video|cut))\b",
        quote,
    )
    if direct:
        require(mandate, "联动授权缺本期明确直接出片的委托，单次同意不能扩大范围")
        return
    require(
        not re.search(
            r"^(?:本期|我|这版|这份)?(?:只|仅)?(?:字幕|文稿|口播稿|片头|声音|封面|布局|版式|素材|标题)(?:已|可以|审核)?(?:确认|通过|同意|批准|没问题)$",
            plain,
        ),
        "仅确认其他环节，未确认分镜",
    )
    require(
        mandate
        or re.search(
            r"分镜可以|同意|批准|通过|可以用|可以做|就用|照此|按这[版个]|按此|定稿|没问题|可以出|可以剪|可以制作|核准|照这版|照这个|"
            r"确认(?:这版|该版|本版|这一版|本期|本次|这份分镜|分镜|方案|使用|采用|可用|可以|同意|交付|入选|制作|选用|开工|就用|按|后续制作)|"
            r"(?:分镜|本版|方案|这版|本期|已经|我已|已|我|明确)确认$",
            plain,
        )
        or re.search(r"\b(?:approved?|confirmed?|accepted?|yes|ok(?:ay)?)\b", quote)
        or plain in {"好", "行", "可以", "用这版", "确认"},
        "确认记录没有明确许可，请保留实际原话并复核范围",
    )


def last_withdrawal(state):
    return next(
        (
            e
            for e in reversed(state["history"])
            if e["action"] == "invalidate" and "approval" in e["affected"]
        ),
        None,
    )


def target(root, version):
    """Scope decisions to one project, the displayed version, source and withdrawal epoch."""
    state = load(root / "state.json")
    source = state["stages"].get("roughcut", {})
    require(source.get("status") == "passed", "先核对本工程的底片与原片")
    event = last_withdrawal(state)
    project = load(root / "project.json")
    scope = {
        "project": project["id"],
        "version": version,
        "scope": "project-storyboard",
        "source": source["snapshot"]["files"]["原片"],
        "body": source["snapshot"]["files"]["底片.mp4"],
        "withdrawal": fingerprint(event) if event else None,
    }
    return {**scope, "request": fingerprint(scope)}


def request(flow):
    from check_plan import verify

    require("approval" in flow.graph, "本次范围只到设计或诊断，不登记确认")
    require(
        flow.status()["stages"]["storyboard"]["status"] == "passed", "先复核当前分镜"
    )
    root = flow.root
    _, _, version, _ = verify(root / "任务.json", root / "分镜.json")
    return {**target(root, version), "status": "request-only", "approval": False}


def validate(root, record, version):
    require(
        record.get("decision") == "approved" and record.get("version") == version,
        "无有效确认记录或版本已变化",
    )
    statement(record.get("confirmation"))
    if not (root / "versions.lock").exists():
        return
    expected = target(root, version)
    require(
        record.get("request") == expected["request"]
        and record.get("scope") == expected["scope"],
        "确认来自其他工程、其他版本或已被撤回，请先查 approval-request",
    )
    require(
        all(present(record.get(k)) for k in ("reviewer", "time", "evidence")),
        "缺审核主体、带时区的时间或依据位置",
    )
    stamp = datetime.fromisoformat(record["time"])
    require(
        stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc),
        "审核时间缺时区或晚于当前时间",
    )
    event = last_withdrawal(load(root / "state.json"))
    if event:
        require(stamp > datetime.fromisoformat(event["time"]), "需撤回后的真实新决定")
    require(
        record.get("authority") in ("user", "delegated"),
        "确认来源必须是用户或明确授权的联动",
    )
    if record["authority"] == "delegated":
        delegation = record.get("delegation", {})
        require(
            delegation.get("project") == expected["project"]
            and delegation.get("scope") == "direct-production"
            and present(delegation.get("instruction"))
            and present(delegation.get("basis"))
            and present(delegation.get("file"))
            and record.get("review_mode") in ("self", "independent"),
            "缺本期直接出片委托、配置、审核方式或依据",
        )
        statement(delegation["instruction"], direct=True)
        config = (root / delegation["file"]).resolve()
        require(
            config.is_relative_to(root.resolve())
            and config.is_file()
            and config.stat().st_size
            and sha256(config.read_bytes()).hexdigest() == delegation.get("sha256"),
            "联动配置缺失或内容变化",
        )
    else:
        require("delegation" not in record, "用户确认不能混入自动审稿登记")
