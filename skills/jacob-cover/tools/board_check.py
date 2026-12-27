#!/usr/bin/env python3
"""白板几何体检：形状能不能上封面，不靠肉眼，靠这条命令。

用法：
    python3 tools/board_check.py <config.json> [--aspect 3x4] [--verbose]

检查项（每画幅各跑一遍）：
    1. 节点数 ≤ 7（一块白板一个关系，再多就读不完）
    2. 所有文字/框都在卡片内（x≥0、x+w≤白板宽、y≥窗口栏、y+h≤白板高）
    3. 框与框、框与说明文字不重叠
    4. 缩到成片尺寸后，最小字号 ≥ 12px（16:9 会从 2048 缩到 1280）
    5. 窗口栏非空（header 有值，或显式 chrome=false）

退出码：0 全过 / 3 有必修项 / 2 配置读不懂。
"""
import sys, json
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL))
import layout            # noqa: E402
import diagram           # noqa: E402

MIN_FS = 12.0
MIN_OUT = {"4x3": 1.0, "3x4": 1.0, "16x9": 1280 / 2048, "9x16": 1.0}


def overlap(a, b, tol=2):
    return (a["x"] < b["x"] + b["w"] - tol and b["x"] < a["x"] + a["w"] - tol and
            a["y"] < b["y"] + b["h"] - tol and b["y"] < a["y"] + a["h"] - tol)


def validate_diagram(board):
    """Reject incomplete diagrams before rendering can supply example labels or drop nodes."""
    def need(condition, why):
        if not condition:
            raise ValueError("关系图 " + why)

    def text(label):
        return isinstance(label, str) and bool(label.strip()) and label.isprintable()

    def items(seq, least, most):
        return isinstance(seq, list) and least <= len(seq) <= most

    def label(obj, *, end=False):
        allowed = {"label", "note", "end"} if end else {"label", "note"}
        return (isinstance(obj, dict) and "label" in obj and set(obj) <= allowed
                and all(text(x) for x in obj.values()))

    shape = board.get("shape")
    c = board.get("content")
    fields = {"loopline": {"nodes", "loop"}, "funnel": {"top", "bands", "leak", "side"},
              "balance": {"left", "right"}, "split": {"root", "lanes"}, "arrows3": {"root", "lanes"}}
    need(isinstance(shape, str) and shape in fields, "请选择已支持的形态")
    need(set(board) <= {"type", "header", "content", "shape", "chrome"} and text(board.get("header")),
         "请提供窗口标题，禁止外部图片或无关字段覆盖图示")
    need(isinstance(c, dict) and set(c) <= fields[shape] | {"footer"}, "内容字段与形态不符")
    need("footer" not in c or text(c["footer"]), "底部说明不能为空")
    if shape == "loopline":
        nodes = c.get("nodes")
        need(items(nodes, 2, 6) and all(text(x) for x in nodes), "串行流程需 2 到 6 个非空文字节点")
        if "loop" in c:
            loop = c["loop"]
            need(isinstance(loop, dict) and set(loop) <= {"from", "to", "label"}
                 and len(nodes) >= 5 and ("label" not in loop or text(loop["label"])), "回环字段或节点数无效")
            a, b = loop.get("from"), loop.get("to")
            need(type(a) is int and type(b) is int and 0 <= b < a < len(nodes), "回环索引须从后向前")
    elif shape in ("split", "arrows3"):
        count = 2 if shape == "split" else 3
        lanes = c.get("lanes")
        need(text(c.get("root")) and items(lanes, count, count)
             and all(label(lane, end=shape == "split") for lane in lanes),
             f"需要起点及 {count} 个有标签的分支")
    elif shape == "balance":
        need(label(c.get("left")) and label(c.get("right")), "天平两侧均需要标签")
    else:
        need(items(c.get("top"), 2, 2) and items(c.get("bands"), 1, 3)
             and all(text(x) for x in c["top"] + c["bands"]), "漏斗需两个入口和一至三层文字")
        need("leak" not in c or label(c["leak"]), "出口需要标签")
        need("side" not in c or (items(c["side"], 1, 2) and all(label(x) for x in c["side"])),
             "侧支需要一至两个标签")


def check_aspect(cfg, aspect, verbose=False):
    board = cfg["board"]
    bw, bh = layout.board_size(aspect)
    problems, warns = [], []

    if board.get("type") != "diagram":
        if not board.get("header") and board.get("chrome", True):
            problems.append("窗口栏标题为空")
        return problems, warns, {}

    try:
        validate_diagram(board)
    except ValueError as exc:
        return [str(exc)], [], {"nodes": 0}
    shape = board["shape"]
    _, meta = diagram.generate(shape, board.get("content", {}), bw, bh,
                               layout.directory(cfg.get("style", "studio")) / "font.ttf",
                               layout.THEME, return_meta=True,
                               fs_boost=(2048 / 1280 if aspect == "16x9" else 1.0))
    boxes = meta["boxes"]
    bar = int(bh * 0.135)
    scale = MIN_OUT[aspect]

    if meta["nodes"] > 7:
        problems.append(f"节点 {meta['nodes']} > 7，一块白板装不下一个关系")
    if not board.get("header") and board.get("chrome", True):
        problems.append("窗口栏标题为空")

    for b in boxes:
        if b["x"] < -1 or b["y"] < bar - 1 or b["x"] + b["w"] > bw + 1 or b["y"] + b["h"] > bh + 1:
            problems.append(f"出界：{b['text']!r} @ ({b['x']},{b['y']}) {b['w']}x{b['h']}")
        eff = b["fs"] * scale
        if eff < MIN_FS:
            warns.append(f"字太小：{b['text']!r} 成片约 {eff:.0f}px")
        if verbose:
            print(f"    {b['kind']:4s} {b['text']!r:28s} x={b['x']:5d} y={b['y']:4d} "
                  f"{b['w']:4d}x{b['h']:2d}  fs={b['fs']:.0f} → {eff:.0f}px")

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a["kind"] == "text" and b["kind"] == "text":
                continue
            if overlap(a, b):
                problems.append(f"重叠：{a['text']!r} ↔ {b['text']!r}")
    return problems, warns, {"nodes": meta["nodes"], "boxes": len(boxes)}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__); sys.exit(2)
    cfg = json.loads(Path(args[0]).read_text())
    verbose = "--verbose" in sys.argv
    only = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--aspect=")), None)
    aspects = [only] if only else cfg.get("aspects", ["4x3", "3x4", "16x9", "9x16"])

    bad = False
    for aspect in aspects:
        problems, warns, info = check_aspect(cfg, aspect, verbose)
        tag = "PASS" if not problems else "FAIL"
        print(f"[{aspect}] {tag}  节点={info.get('nodes')}  元素={info.get('boxes', '-')}")
        for w in warns:
            print(f"    ⚠ {w}")
        for p in problems:
            print(f"    ✗ {p}"); bad = True
    print("ALL PASS" if not bad else "HAS FAILURES")
    sys.exit(3 if bad else 0)


if __name__ == "__main__":
    main()
