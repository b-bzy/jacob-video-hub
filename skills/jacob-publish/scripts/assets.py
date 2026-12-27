"""Local media catalogue. Candidates are copied, never moved or sent over the network."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys

import catalog
from project import ASSETS, PROCESS, parse_folder, root_of, sha256, write, json_text

LIB = "剪辑素材库"
SKIP = {"node_modules", "venv", "__pycache__", "06_归档", "04_发布材料", "03_封面文件",
        "02_视频文件", "03_生成脚本", "02_人像与抠图", LIB, "skills", "原片", "缓存", "候选帧"}
RISK = re.compile(r"隐私|私密|个人信息|通讯录|身份证|密码|凭据|密钥|银行卡|客户名单|私聊|聊天记录|"
                  r"token|cookie|secret|password|credential|private|signature|config|\.env", re.I)
REJECT = re.compile(r"底片|母版|原片|首帧|横屏B站版|竖屏版|小红书3x4版|正式封面|封面_|联络表|总览|一览|缩略|thumb|contact.?sheet", re.I)
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".svg", ".excalidraw", ".gif"}
DOCS = {".md", ".txt", ".pdf", ".docx", ".srt", ".vtt"}
CLIPS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def workspace(work):
    for p in (work, *work.parents):
        if (p / "AGENTS.md").is_file() and (p / "jacob-publish").is_dir():
            return p
    return work.parent


def project_key(work, root):
    return str(work.parent.relative_to(root) / parse_folder(work.name)[2])


def classify(path, rel):
    ext = path.suffix.lower()
    if REJECT.search(path.name) or RISK.search(str(rel)):
        return
    size = path.stat().st_size
    if not size or size > 96 * 1024**2:
        return
    if ext in DOCS and size <= 8 * 1024**2:
        if ext not in {".pdf", ".docx"}:
            from backup import SENSITIVE
            if SENSITIVE.search(path.read_text(encoding="utf-8", errors="ignore")):
                return
        if re.search(r"索引|链接|作品说明|发布材料|提示词|README|AGENTS|SKILL|校验|日志", path.name, re.I):
            return
        return "参考文档", {}
    if ext in IMAGES and size <= 24 * 1024**2:
        if ext in {".svg", ".excalidraw"}:
            return "线稿", {}
        try:
            from PIL import Image
            with Image.open(path) as im:
                w, h = im.size
                if max(w, h) < 480 or min(w, h) < 180:
                    return
                im.verify()
            return "图片", {"width": w, "height": h}
        except ImportError:
            return "图片", {"check": "待核尺寸"}
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            return
    if ext in CLIPS:
        try:
            result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                                     "-show_entries", "stream=codec_type,width,height:format=duration",
                                     "-of", "json", str(path)], timeout=12, capture_output=True, check=True)
            data = json.loads(result.stdout)
            sec = float(data["format"]["duration"])
            v = next(s for s in data["streams"] if s["codec_type"] == "video")
            if 0.5 <= sec <= 60 and max(v["width"], v["height"]) >= 480:
                return "视频片段", {"seconds": round(sec, 3), "width": v["width"], "height": v["height"]}
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, StopIteration):
            print("跳过未能探测的短片，请检查 ffprobe 和文件", path.name, file=sys.stderr)


def eligible(work):
    base = root_of(work)
    dirs = [base / ASSETS, base / "01_稿件", base / "工作文件"]
    if not any(d.is_dir() for d in dirs):
        if (work / ".git").exists() or (work / "jacob-publish").is_dir() or (work / "SKILL.md").exists():
            raise ValueError("只可采集单个作品或明确的过程资料目录")
        dirs = [base]
    for d in dirs:
        if not d.is_dir() or d.is_symlink():
            continue
        for folder, children, files in os.walk(d):
            children[:] = sorted(c for c in children if c not in SKIP and not c.startswith(".")
                                 and not (Path(folder) / c).is_symlink()
                                 and not (Path(folder) / c / ".git").exists())
            for name in sorted(files):
                p = Path(folder) / name
                if not name.startswith(".") and not p.is_symlink() and p.is_file():
                    yield p


def index_at(lib):
    index = lib / "索引.json"
    if lib.is_symlink() or index.is_symlink():
        raise ValueError("素材库和索引不能为链接")
    return json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}


def collect(work, root=None, picks=(), tags="", only=()):
    if work.is_symlink() or not work.is_dir() or (work / PROCESS).is_symlink():
        raise ValueError("请选择真实的作品目录")
    work = work.resolve()
    root = root.resolve() if root else workspace(work)
    if (work == root or root not in work.parents or LIB in work.relative_to(root).parts
            or (work / ".git").exists() or (work / "SKILL.md").exists()):
        raise ValueError("素材来源须为工作区内的项目，不能是素材库")
    key = project_key(work, root)
    lib = root / LIB
    if lib.is_symlink():
        raise ValueError("素材库不能是链接")
    lib.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(lib / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = index_at(lib)
        added = count = 0
        matched = set()
        for path in eligible(work):
            rel = path.relative_to(work)
            if only and str(rel) not in only:
                continue
            meta = classify(path, rel)
            if not meta:
                continue
            kind, attrs = meta
            digest = sha256(path)
            count += 1
            matched.add(str(rel))
            item = records.get(digest)
            if item is None:
                safe = re.sub(r"[^\w.-]", "_", path.stem)[:38]
                item = records[digest] = {"kind": kind, "file": f"{kind}/{safe}-{digest[:16]}{path.suffix.lower()}",
                                          "sources": [], "tags": [], "picked": False, **attrs}
                added += 1
            dest = lib / item["file"]
            if dest.parent != lib / kind or dest.is_symlink() or dest.parent.is_symlink():
                raise ValueError("素材索引路径异常")
            dest.parent.mkdir(mode=0o700, exist_ok=True)
            if not dest.exists():
                with tempfile.TemporaryDirectory(dir=lib) as tmp:
                    staged = Path(tmp) / "copy"
                    shutil.copyfile(path, staged)
                    if sha256(staged) != digest:
                        raise ValueError("素材仍在写入，请稍后重试")
                    staged.rename(dest)
            elif sha256(dest) != digest:
                raise ValueError("素材库文件已被改写，保留原件，请核查 " + dest.name)
            source = {"project": key, "path": str(path.relative_to(root_of(work)))}
            if source not in item["sources"]:
                item["sources"].append(source)
            if str(rel) in picks:
                item["picked"] = True
                item["tags"] = sorted(set(item["tags"] + re.findall(r"[^，,、\s]+", tags)))
        write(lib / "索引.json", json_text(records))
        catalog.render(lib, records)
        if (set(picks) | set(only)) - matched:
            raise ValueError("指定素材未通过筛选，核对项目相对路径、格式、大小或隐私限制")
        print(f"本地素材库 · 本次命中 {count}，新增 {added}，总计 {len(records)}", file=sys.stderr)
    return lib


def words(text):
    terms = set(re.findall(r"[a-z0-9]{2,}|[一-鿿]+", text.lower()))
    return terms | {s[i:i+2] for s in terms if re.match("[一-鿿]", s) for i in range(len(s)-1)}


def search(lib, query, work=None, limit=12, kind=None):
    hits = []
    current = project_key(work, lib.parent) if work else None
    terms = words(query)
    for digest, item in index_at(lib).items():
        if kind and item["kind"] != kind:
            continue
        local = any(s["project"] == current for s in item["sources"])
        if not local and not item["picked"]:
            continue
        text = " ".join(item["tags"] + [s["path"] + " " + s["project"] for s in item["sources"]])
        score = len(terms & words(text))
        if terms and not score:
            continue
        p = lib / item["file"]
        if not p.is_file() or p.is_symlink() or p.parent.is_symlink() or p.resolve().parent.parent != lib.resolve():
            continue
        hits.append((score, item["picked"], local, str(p), digest, item))
    result = []
    for score, picked, local, p, digest, item in sorted(hits, reverse=True):
        if sha256(p) != digest:
            continue
        result.append(dict(item, file=p, sha256=digest, same_project=local))
        if len(result) >= limit:
            break
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("collect", "suggest", "search"))
    ap.add_argument("work", type=Path, nargs="?")
    ap.add_argument("--root", type=Path)
    ap.add_argument("--pick", action="append", default=[], help="目检后标记可跨项目复用的相对路径")
    ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--tags", default="")
    ap.add_argument("--query", default="")
    ap.add_argument("--kind", choices=["图片", "线稿", "视频片段", "参考文档"])
    ap.add_argument("--limit", type=int, default=12)
    a = ap.parse_args()
    if a.action != "search" and not a.work:
        ap.error("需要作品目录")
    if a.action in {"collect", "suggest"}:
        lib = collect(a.work, a.root, a.pick, a.tags, a.only)
    else:
        lib = (a.root or (workspace(a.work.resolve()) if a.work else Path.cwd())).resolve() / LIB
    if a.action != "collect":
        result = search(lib, a.query, a.work.resolve() if a.work else None, a.limit, a.kind)
        print(json_text(result))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as exc:
        raise SystemExit(str(exc)) from None
