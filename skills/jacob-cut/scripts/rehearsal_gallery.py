"""Build an offline review page next to a local manifest. Never writes approvals."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote


def check(expr, reason):
    if not expr:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def link(root, path):
    check(
        path.is_file() and path.resolve().is_relative_to(root), f"目录外或缺文件 {path}"
    )
    return "./" + quote(str(path.relative_to(root)))


def item(root, definition):
    out = {key: definition[key] for key in ("name", "hint", "marks")}
    out["slug"] = definition.get("slug", "")
    out["versions"] = {}
    previous = None
    for kind in ("preview", "master"):
        media, proofs = [root / d for d in definition[kind]]
        cfg = read(media / "稿件核对.json")
        summary = read(proofs / "复验结果.json")
        state = read(proofs / "待审版本.json")
        timeline = read(proofs / "正文.json")
        shot = read(proofs / "分镜.json")[0]
        beats = shot["options"][0]["beats"]
        n = timeline["frames"]
        check(str(timeline["fps"]) == "30" and n > 0, "仅用于 30fps 试剪")
        check(not summary["approval"] and not state["approval"], "请使用待审版")
        key = [
            cfg["id"],
            cfg["cues"],
            cfg["illustration"],
            n,
            beats,
            state["source"],
            cfg.get("anchor"),
            cfg.get("focus_frame"),
        ]
        check(previous in (None, key), "预览和高清未使用同一正文、素材或逐拍方案")
        previous = key
        check(
            all(0 <= a < b <= n for _, a, b, _ in cfg["cues"])
            and all(0 <= f < n for f, _ in out["marks"]),
            "台词或定位超出片长",
        )
        out.update(cues=cfg["cues"], frames=n, art=cfg["illustration"])
        ver = {
            "draft": link(root, media / "稿件核对.json"),
            "story": link(root, proofs / "分镜.json"),
            "beats": [
                [
                    round(t * 30),
                    text,
                    action,
                    link(root, proofs / f"assets/beat-{i:02}.png"),
                ]
                for i, (t, text, action) in enumerate(beats, 1)
            ],
        }
        for view in ("vertical", "xiaohongshu", "horizontal"):
            movie = media / kind / view / "审看.mp4"
            data = summary["views"][view]
            ledger = read(proofs / view / "试剪核对.json")
            report = read(proofs / view / "主板与停留.json")
            check(
                ledger["formal"] is False
                and len(ledger["items"]) == 24
                and ledger["version"] == state["version"] == data["version"],
                "复核表与当前版本不符",
            )
            check(
                data["media"] == ledger["media"] == report["movie"] == digest(movie),
                "媒体摘要不一致",
            )
            check(
                report["measured_window"] == data["measured"] == cfg["illustration"]
                and n == data["frames"] == report["frames"]
                and not report["bad_frames"],
                "图解、字幕或帧数有差异",
            )
            check(
                report["caption_changes"] == [a for _, a, b, _ in cfg["cues"]],
                "成片字幕变化与稿件不符",
            )
            ver[view] = {
                "movie": link(root, movie),
                "proof": link(root, proofs / view / "试剪复核.md"),
                "metrics": link(root, proofs / view / "主板与停留.json"),
                "ledger": ledger["items"],
                "size": report["canvas"],
                "hold": data["max_hold"],
                "lufs": data["lufs"],
                "peak": data["peak"],
            }
        out["versions"][kind] = ver
    return out


def build(manifest, name, *, related=None):
    root = manifest.resolve().parent
    dest = root / name
    check(dest.suffix == ".html" and dest.parent == root, "输出必须是本地同目录网页")
    config = read(manifest)
    suite = related is not None
    related = config.get("links", []) if related is None else related
    result = {
        "suite": suite,
        "cases": [item(root, x) for x in config["cases"]],
        "links": [[k, link(root, root / v)] for k, v in related],
    }
    check(result["cases"], "没有试剪")
    template = (
        Path(__file__).resolve().parent.parent / "references/rehearsal.html"
    ).read_text()
    content = json.dumps(result, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    with dest.open("x", encoding="utf-8") as f:
        f.write(template.replace("__DATA__", content))
    return dest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("name", nargs="?", default="试剪总览.html")
    args = p.parse_args()
    print(build(args.manifest, args.name))
