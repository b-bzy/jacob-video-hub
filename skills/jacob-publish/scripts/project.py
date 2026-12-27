"""One work directory. Only explicitly named releases leave the process tree."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

PROCESS = "过程文件"
ASSETS = Path("05_过程素材")
ARCHIVE = "06_归档"
NOTE = "00_作品说明.md"
PACK = Path("04_发布材料/发布材料.md")
RELEASE = PACK.name
COVERS = {"3x4": "封面_小红书抖音_3x4.png", "4x3": "封面_B站_4x3.png",
          "16x9": "封面_视频号快手YouTube_16x9.png"}
FIRST = "封面_首帧_1080x1920_小红书抖音.png"
FINALIZATION = Path("03_封面文件/定稿与首帧.json")
VIDEO_FORMATS = {
    "horizontal": ("_横屏B站版.mp4", (16, 9), "16x9", "_横屏首帧.png"),
    "vertical": ("_竖屏版.mp4", (9, 16), "3x4", "_竖屏首帧.png"),
    "xiaohongshu": ("_小红书3x4版.mp4", (3, 4), "3x4", "_小红书首帧.png"),
}
LEGACY = {NOTE, "01_稿件", "02_视频文件", "03_封面文件", "04_发布材料", "05_过程素材", ARCHIVE}
SLOTS = ["01_封面迭代", "02_人像与抠图", "03_生成脚本", "04_卡通素材", "05_字体与图标",
         "06_证据帧", "07_备选封面", "08_视频预览与小样", "09_字幕与校对", "其他"]


def parse_folder(name):
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\|(制作中|已发布)-(.+)", name)
    if m:
        return m.groups()
    m = re.fullmatch(r"(制作中|已发布)\|(.+)-(\d{4}-\d{2}-\d{2})", name)
    if m:
        return m[3], m[1], m[2]
    return None, None, name


def validate(name, day):
    if not name.strip() or name.startswith(".") or re.search(r'[|/\\\x00-\x1f`]', name) or name in {".", ".."}:
        raise ValueError("作品名无效")
    if day and date.fromisoformat(day).isoformat() != day:
        raise ValueError("日期格式须为 YYYY-MM-DD")


def videos(name, *, xiaohongshu=False):
    slots = VIDEO_FORMATS.values() if xiaohongshu else list(VIDEO_FORMATS.values())[:2]
    return [name + slot[0] for slot in slots]


def video_aspect(filename):
    for suffix, aspect, _, _ in VIDEO_FORMATS.values():
        if filename.endswith(suffix):
            return aspect
    raise ValueError("视频文件名缺少标准画幅后缀")


def title_stem(title):
    name = "".join(part.strip() for part in title.splitlines())
    name = name.translate(str.maketrans('/\\:*?"<>|', '／＼：＊？＂＜＞｜'))
    validate(name, None)
    if len(os.fsencode(name)) > 190 or name.endswith((".", " ")):
        raise ValueError("封面标题无法作为安全文件名")
    return name


def named_covers(stem):
    return {aspect: stem + "_" + suffix for aspect, suffix in COVERS.items()}


def finalization(work):
    path = root_of(work) / FINALIZATION
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema") not in (1, 2):
            raise ValueError("无法读取定稿与首帧版本")
        return data
    return None


def delivery_names(work):
    record = finalization(work)
    if record is not None:
        stem = title_stem(record["cover_title"])
        return videos(stem, xiaohongshu=record["schema"] == 2), named_covers(stem)
    return videos(parse_folder(work.name)[2]), COVERS


def verify_finalization(work, files):
    record = finalization(work)
    if record is None:
        return
    names, covers = delivery_names(work)
    if set(files) != set(names) | set(covers.values()) or files != record["files"]:
        raise ValueError("定稿封面或视频已变化，请以最新封面重新生成并验收首帧")
    if record["schema"] == 2:
        for (direction, (_, aspect, cover_aspect, _)), name in zip(VIDEO_FORMATS.items(), names):
            opening = record["opening"].get(direction, {})
            w, h = opening.get("size", [0, 0])
            if (opening.get("video") != name or opening.get("cover") != covers[cover_aspect]
                    or min(w, h) <= 0 or w * aspect[1] != h * aspect[0]):
                raise ValueError("定稿的首帧记录缺少对应画幅或封面")


def root_of(work):
    return work / PROCESS if (work / PROCESS).is_dir() else work


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def same_file(a, b):
    a, b = Path(a), Path(b)
    return a.is_file() and b.is_file() and a.stat().st_size == b.stat().st_size and sha256(a) == sha256(b)


def write(path, text):
    if path.is_symlink():
        raise ValueError("拒绝写入链接")
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def note(work, name, day, status):
    base = root_of(work)
    path = base / NOTE
    stamp = "发布日期" if status == "已发布" else "开工日"
    header = f"> 文件夹：`{work.name}`　｜　状态：**{status}**　｜　日期：{day}（{stamp}）"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^> 文件夹：.*?（(?:开工日|发布日期)）", lambda _: header, text)
        text = re.sub(r"(?m)^- \*\*状态\*\*：(制作中|已发布)", "- **状态**：" + status, text)
    else:
        text = f"# 作品 · {name}\n\n{header}\n\n- **状态**：{status}\n- **目标平台**：\n"
    write(path, text)
    index = base / ASSETS / "素材索引.json"
    if index.exists():
        data = json.loads(index.read_text(encoding="utf-8"))
        data["folder"] = work.name
        for item in data.get("items", []):
            if item.get("kind") == "cover" and item.get("file") in COVERS.values():
                item.update(dir=".", rel=item["file"])
        write(index, json_text(data))
        md = index.with_suffix(".md")
        if md.exists():
            content = re.sub(r"^# 素材索引 · .*", lambda _: "# 素材索引 · " + work.name, md.read_text(encoding="utf-8"))
            for cover in COVERS.values():
                content = content.replace("03_封面文件/" + cover, cover)
            write(md, content)


def new_work(name, day, root):
    validate(name, day)
    work = root / f"{day}|制作中-{name}"
    if root.is_dir() and any(p.is_dir() and parse_folder(p.name)[1] and parse_folder(p.name)[2] == name
                            for p in root.iterdir()):
        raise ValueError("已有同名作品，请在原目录更新")
    work.mkdir(parents=True)
    base = work / PROCESS
    for part in ["01_稿件", "03_封面文件", PACK.parent, ARCHIVE, *(ASSETS / s for s in SLOTS)]:
        (base / part).mkdir(parents=True)
    note(work, name, day, "制作中")
    write(base / ASSETS / "素材索引.json", json_text(dict(folder=work.name, name=name, date=day, items=[])))
    write(base / ASSETS / "素材索引.md", f"# 素材索引 · {work.name}\n")
    write(base / ASSETS / "素材链接.md", "# 素材链接\n")
    print(work)


def safe_work(work):
    if not work.is_dir() or work.is_symlink():
        raise ValueError("请指定真实的单个作品目录")
    work = work.resolve()
    if not (parse_folder(work.name)[1] or (root_of(work) / NOTE).is_file()):
        raise ValueError("缺少作品命名或作品说明，拒绝整理上级工作区")
    for folder, dirs, files in os.walk(work):
        for name in dirs + files:
            p = Path(folder) / name
            if p.is_symlink() or name == ".git" or not (p.is_file() or p.is_dir()):
                raise ValueError(f"作品含链接、特殊文件或子仓库，请先核对 {p.relative_to(work)}")
    return work


def target_for(p):
    if p.name in LEGACY:
        return Path(p.name)
    if p.is_dir():
        return Path("工作文件") / p.name
    if p.name == FIRST:
        return Path("03_封面文件") / p.name
    ext = p.suffix.lower()
    if ext in {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}:
        d = SLOTS[7]
    elif ext in {".srt", ".vtt", ".ass"}:
        d = SLOTS[8]
    elif ext in {".png", ".jpeg", ".jpg", ".gif", ".webp", ".svg"}:
        d = SLOTS[0] if re.search(r"封面|首帧|cover", p.name, re.I) else "图片"
    elif ext in {".py", ".sh", ".js"}:
        d = SLOTS[2]
    elif ext in {".md", ".doc", ".docx", ".pdf", ".txt"}:
        return Path("01_稿件") / p.name
    else:
        d = "其他"
    return ASSETS / d / p.name


def available(path, reserved=()):
    base = path
    n = 1
    while path.exists() or path in reserved:
        path = base.with_name(f"{base.stem}-旧版{n}{base.suffix}")
        n += 1
    return path


def cover_name(name, covers=COVERS):
    return {f"正式封面_{aspect}.png": final for aspect, final in covers.items()}.get(name, name)


def missing_media(work, overrides=()):
    """Find only explicitly named deliveries. Never promote an archive or a preview."""
    videos_for_work, covers_for_work = delivery_names(work)
    finals = videos_for_work + list(covers_for_work.values())
    base = root_of(work)
    dirs = [work, base / "03_封面文件", base / "02_视频文件"]
    if base != work:
        dirs.extend([work / "03_封面文件", work / "02_视频文件"])
    found = {}
    for directory in dirs:
        if not directory.is_dir():
            continue
        for source in sorted(directory.iterdir()):
            name = cover_name(source.name, covers_for_work)
            if name not in finals or name in overrides or (work / name).is_file() or not source.is_file():
                continue
            if name in found and not same_file(source, found[name]):
                raise ValueError(f"有多个不同的定稿候选，请用 --replace 指定 {name}")
            found.setdefault(name, source)
    return found


def plan(work):
    base = work / PROCESS
    videos_for_work, covers_for_work = delivery_names(work)
    finals = videos_for_work + list(covers_for_work.values()) + [RELEASE]
    moves, reserved, cleanup = [], set(), []

    def schedule(src, dest):
        if dest.exists() or dest in reserved:
            if src.is_dir() and dest.is_dir() and src.name in LEGACY:
                for child in sorted(src.iterdir()):
                    schedule(child, dest / child.name)
                cleanup.append(src)
                return
            if src.is_dir() or src.name in LEGACY or src.parent != work:
                raise ValueError(f"目录或文件冲突，保留原件，请先核对 {src.relative_to(work)}")
            dest = available(dest, reserved)
        reserved.add(dest)
        moves.append((src, dest))

    if base.exists() and not base.is_dir():
        raise ValueError("过程文件必须是目录")
    for src in sorted(work.iterdir()):
        if src.name.startswith(".") or src.name == PROCESS or src.name in finals:
            continue
        schedule(src, base / target_for(src))
    return moves, cleanup


def replace(work, source):
    """Explicit replacement only. Copy first, then preserve old file and atomically swap."""
    if source.is_symlink() or not source.is_file():
        raise ValueError("替换源须为真实文件")
    videos_for_work, covers_for_work = delivery_names(work)
    name = cover_name(source.name, covers_for_work)
    if name not in videos_for_work + list(covers_for_work.values()):
        raise ValueError("请提供标准命名的定稿")
    dest = work / name
    if same_file(source, dest):
        return
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        staged = Path(tmp) / name
        shutil.copy2(source, staged)
        if not same_file(source, staged):
            raise ValueError("复制后校验失败")
        if dest.exists():
            archive = work / PROCESS / ARCHIVE
            archive.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, available(archive / dest.name))
        os.replace(staged, dest)


def apply(work, moves, cleanup):
    for src, dst in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            raise ValueError("目标已存在，拒绝覆盖 " + dst.name)
        src.rename(dst)
    for empty in cleanup:
        empty.rmdir()
    for part in (PACK.parent, "01_稿件", "03_封面文件", ASSETS, ARCHIVE):
        (work / PROCESS / part).mkdir(parents=True, exist_ok=True)
