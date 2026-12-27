"""按作品原片指纹轮播，预选只读，交付后再登记。"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
COVER = ROOT / "jacob-cover"
sys.path.insert(0, str(COVER / "tools"))
import pick_style
from authorized_packs import directory

STATE = pick_style.STATE.parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def candidates():
    complete = [
        name for name in pick_style.complete_packs()
        if all((directory(name) / file).is_file()
               for file in ("font.ttf", "bg-16x9.png", "bg-4x3.png"))
    ]
    return list(reversed(pick_style.build_order(complete)))


def history():
    used = set()
    videos = {}
    content = os.environ.get("JACOB_CONTENT_ROOT")
    for file in (Path(content).glob("*/过程文件/03_封面文件/封面轮播.json") if content else ()):
        entry = read(file)
        used.update(entry.get("history", []))
        used.update(entry.get("previous_styles", {}))
        if entry.get("source_sha256") and entry.get("style"):
            videos[entry["source_sha256"]] = entry["style"]
            used.add(entry["style"])
    for directory in (STATE,):
        pipeline = read(directory / "pipeline_styles.json")
        videos.update(pipeline.get("videos", {}))
        used.update(pipeline.get("used", []))
        used.update(pipeline.get("videos", {}).values())
        rotation = read(directory / "style_rotation.json")
        used.update(row["style"] for row in rotation.get("picks", []) if row.get("style"))
    return videos, used


def choose(key, replace, order, videos, used):
    if order == ["studio"] and key not in videos:
        return "studio"
    if key in videos and not replace:
        return videos[key]
    return next((name for name in order if name not in used), None)


def run():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--replace", action="store_true")
    cli.add_argument("--record", metavar="STYLE")
    cli.add_argument("--covers", type=Path, help="本期通过分层排版检查的目录，登记时使用")
    cli.add_argument("--chosen", action="store_true", help="人工已选款，可登记本轮尚未使用的款式")
    args = cli.parse_args()
    with args.source.open("rb") as stream:
        key = hashlib.file_digest(stream, "sha256").hexdigest()
    order = candidates()
    if not args.record:
        videos, used = history()
        print(json.dumps({"style": choose(key, args.replace, order, videos, used),
                          "used": sorted(used), "available": [s for s in order if s not in used]}))
        return
    from cover_contract import check

    if not args.covers:
        cli.error("登记时传入 --covers 本期封面目录，先核对人物、背景与四幅成图")
    try:
        check(args.covers, source_sha256=key, style=args.record)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.error(f"封面未通过验收，轮播记录未变更 · {exc}")
    path = STATE / "pipeline_styles.json"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        videos, used = history()
        selected = choose(key, args.replace, order, videos, used)
        if args.chosen and args.record in order and args.record not in used and (key not in videos or args.replace):
            selected = args.record
        if args.record not in (selected, videos.get(key)):
            cli.error("该款已用或轮播顺序变化，请重新选款")
        state = read(path)
        state.setdefault("videos", {})[key] = args.record
        state["used"] = sorted(used | {args.record})
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as tmp:
            json.dump(state, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        os.replace(tmp.name, path)
        print(args.record)


if __name__ == "__main__":
    run()
