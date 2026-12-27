#!/usr/bin/env python3
"""体检默认只读。--apply 整理发布包并备份，--publish 登记已发布。"""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid
import tempfile

import assets
import backup
import project as pr

EMPTY = "（待填）"
SECTIONS = ("推荐标题", "正文", "关联词")
PLATFORM_FORMATS = {
    "小红书": ("3:4", "3x4"),
    "视频号": ("3:4", "3x4"),
    "抖音": ("9:16", "3x4"),
    "B站": ("16:9", "4x3"),
    "YouTube": ("16:9", "16x9"),
    "X": ("9:16", None),
}
X_WEB_COPY = {"width": 720, "height": 1280, "fps": 30}
MASTER_RESOLUTIONS = {(16, 9): (3840, 2160), (9, 16): (2160, 3840), (3, 4): (2880, 3840)}


def platform_table():
    lines = ["| 平台 | 上传视频 | 封面 |", "| --- | --- | --- |"]
    for platform, (video, cover) in PLATFORM_FORMATS.items():
        description = f"{cover.replace('x', ':')} 封面" if cover else f"{video} 视频首帧"
        upload = f"{video}（网页副本 {X_WEB_COPY['width']}×{X_WEB_COPY['height']}）" if platform == "X" else video
        lines.append(f"| {platform} | {upload} | {description} |")
    return "\n".join(lines)


def platform_checklist(old):
    _, _, previous = old.partition("## 平台清单\n")
    current, history = {}, []
    for line in previous.strip().splitlines():
        match = re.fullmatch(r"- \[([ xX])\] (.+?)\s*", line)
        if match and match[2] in PLATFORM_FORMATS:
            current[match[2]] = line
        elif match and match[2] == "快手":
            if match[1].lower() == "x":
                history.append("- 历史记录 · 快手已发布")
        else:
            history.append(line)
    lines = ["## 平台清单", ""]
    lines.extend(current.get(name, f"- [ ] {name}") for name in PLATFORM_FORMATS)
    if any(history):
        lines.extend(["", *history])
    return "\n".join(lines) + "\n"


def reject_sample(value):
    """Never treat the bundled five-platform example as approved copy."""
    text = json.dumps(value, ensure_ascii=False)
    if any(marker in text for marker in ("【虚构样例】", "PB08示例")):
        raise ValueError("文案含虚构样例，请由本人替换所有示例文字、话题和封面信息后核对")


def copy_fields(path, title, body, tags):
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    fields = []
    for label, value, end in zip(("(?:推荐)?标题", "正文", "(?:标签|关联词)"),
                                 (title, body, tags), ("正文", "(?:标签|关联词)", "文件")):
        boundary = rf"^## {end}[ \t]*$"
        if end == "文件":
            boundary += r"|\Z"
        match = re.search(rf"(?ms)^## {label}[ \t]*\n(.*?)(?={boundary})", old)
        if old and not match:
            raise ValueError("已有文案结构无法识别，请核对标题、正文和关联词")
        value = (match[1] if value is None and match else value or EMPTY).strip() or EMPTY
        if re.search(r"(?m)^## (?:推荐标题|标题|正文|关联词|标签|文件|平台清单)\s*$", value):
            raise ValueError("文案中存在与发布模板重复的二级标题")
        fields.append(value)
    reject_sample(fields)
    if len(fields[0]) > 20 or "\n" in fields[0]:
        raise ValueError("标题应为 20 字内的单行文字")
    if len(fields[1]) > 800:
        raise ValueError(f"正文共 {len(fields[1])} 字，最多 800 字（含标点、空格和换行）。请精简后重试。")
    if fields[2] != EMPTY:
        fields[2] = " ".join("#" + t for t in dict.fromkeys(re.findall(r"[^#，、,\s]+", fields[2]))) or EMPTY
    return fields, old


def file_list(work):
    video_names, cover_names = pr.delivery_names(work)
    names = video_names + list(cover_names.values())
    return [work / f for f in names if (work / f).is_file() and not (work / f).is_symlink()]


def make_manifest(work, paths, *, video_details=None):
    day, status, name = pr.parse_folder(work.name)
    video_names, cover_names = pr.delivery_names(work)
    videos_by_ratio = {":".join(map(str, pr.video_aspect(n))): n for n in video_names}
    pairs = {}
    for platform, (aspect, cover) in PLATFORM_FORMATS.items():
        if aspect in videos_by_ratio:
            pairs[platform] = [videos_by_ratio[aspect]]
            if cover:
                pairs[platform].append(cover_names[cover])
    files = {p.name: {"bytes": p.stat().st_size, "sha256": pr.sha256(p)} for p in paths}
    pr.verify_finalization(work, files)
    release = work / pr.RELEASE
    record = pr.finalization(work)
    title_fields = {"cover_title": record["cover_title"]} if record else {}
    formats = {label: {"video": video, "cover": cover.replace("x", ":") if cover else video,
                       "cover_source": "image" if cover else "video_first_frame"}
               for label, (video, cover) in PLATFORM_FORMATS.items()}
    formats["X"]["web_upload_copy"] = dict(X_WEB_COPY)
    return dict(work=name, **title_fields, date=day, status=status, files=files,
                copy={"path": pr.RELEASE, "sha256": pr.sha256(release)} if release.is_file() else None,
                video_aspects={n: ":".join(map(str, pr.video_aspect(n))) for n in video_names if n in files},
                video_details=video_details or {},
                platform_formats=formats,
                platforms={k: v for k, v in pairs.items() if all(f in files for f in v)},
                missing=[f for f in video_names + list(cover_names.values()) if f not in files])


def render(work, fields, old, day, paths, *, video_details=None):
    release = "\n\n".join("## " + k + "\n\n" + v for k, v in zip(SECTIONS, fields)) + "\n"
    text = (f"# 发布材料 · {pr.parse_folder(work.name)[2]}\n\n- 日期：{day or '待定'}\n\n"
            + "## 六平台上传规格\n\n" + platform_table() + "\n\n")
    if video_details:
        text += "## 成片实测\n\n" + video_table(video_details) + "\n\n"
    text += release + "\n## 文件\n\n路径以作品目录为准。\n\n"
    text += "".join(f"- `{p.name}`\n" for p in paths)
    text += "\n" + platform_checklist(old)
    return text, release


def save_pack(work, path, fields, old, day, paths, *, video_details=None):
    if video_details is None:
        video_details = check_files(paths)
    text, release = render(work, fields, old, day, paths, video_details=video_details)
    if old and old != text:
        archive = pr.root_of(work) / pr.ARCHIVE
        archive.mkdir(exist_ok=True, parents=True)
        shutil.copy2(path, pr.available(archive / path.name))
    pr.write(path, text)
    pr.write(work / pr.RELEASE, release)
    manifest = make_manifest(work, paths, video_details=video_details)
    pr.write(path.with_name("上传清单.json"), pr.json_text(manifest))
    print("【发布材料】", work / pr.RELEASE)
    for label, text in zip(SECTIONS, fields):
        print(f"【{label}】\n{text}")
    for p in paths:
        print(p)
    if manifest["missing"]:
        print("缺少", "、".join(manifest["missing"]))
    return manifest, release


def release_inputs(work, path, title=None, body=None, tags=None):
    root_copy = work / pr.RELEASE
    source = root_copy if root_copy.is_file() else path
    fields, _ = copy_fields(source, title, body, tags)
    return fields, path.read_text(encoding="utf-8") if path.is_file() else ""


def export_media(work, sources):
    for name, source in sources.items():
        pr.replace(work, source)
        print(source.relative_to(work), "→", name)


def ensure_pack(workdir, title, body, tags, date):
    """Compatibility for the local-only draft helper. Never move, rename or push."""
    work = pr.safe_work(Path(workdir))
    path = pr.root_of(work) / pr.PACK
    fields, old = release_inputs(work, path, title, body, tags)
    sources = pr.missing_media(work)
    check_files([*file_list(work), *sources.values()])
    export_media(work, sources)
    paths = file_list(work)
    save_pack(work, path, fields, old, date, paths)
    return (str(work / pr.RELEASE), [p.name for p in paths if p.suffix == ".mp4"],
            [str(p) for p in paths if p.suffix == ".png"], fields[2].split(), "")


def video_table(details):
    lines = ["| 画幅 | 实测分辨率 | 帧率 | 编码 | 高分辨率画布目标 |", "| --- | --- | --- | --- | --- |"]
    for name, item in details.items():
        ratio = pr.video_aspect(name)
        target = MASTER_RESOLUTIONS[ratio]
        width, height = item["width"], item["height"]
        fps = item["fps"].removesuffix("/1")
        goal = f"{target[0]}×{target[1]}"
        passed = "达标" if item["meets_canvas_target"] else "低于目标"
        lines.append(f"| {ratio[0]}:{ratio[1]} | {width}×{height} | {fps} | {item['codec']} | {goal} · {passed} |")
    return "\n".join(lines)


def require_high_resolution(work, details):
    record = pr.finalization(work)
    stem = pr.title_stem(record["cover_title"]) if record else pr.parse_folder(work.name)[2]
    for name in pr.videos(stem, xiaohongshu=True):
        if name not in details:
            raise ValueError("高分辨率交付缺少成片 " + name)
        item = details[name]
        if not item["meets_canvas_target"]:
            target = MASTER_RESOLUTIONS[pr.video_aspect(name)]
            raise ValueError(f"{name} 实测 {item['width']}×{item['height']}，目标 {target[0]}×{target[1]}。"
                             "请回到剪辑母版高分辨率渲染。")


def check_files(paths):
    details = {}
    for p in paths:
        if not p.stat().st_size:
            raise ValueError("文件为空 " + p.name)
        if p.suffix == ".png":
            raw = backup.clean_png(p)
            width = int.from_bytes(raw[16:20], "big")
            height = int.from_bytes(raw[20:24], "big")
            w, h = map(int, p.stem.split("_")[-1].split("x"))
            if not width or not height or abs(width / height - w / h) > 0.01:
                raise ValueError("封面比例不匹配 " + p.name)
        else:
            try:
                result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                                         "-select_streams", "v:0", "-show_entries",
                                         "stream=width,height,codec_name,avg_frame_rate,bit_rate:format=duration,format_name",
                                         "-of", "json", str(p)],
                                        capture_output=True, timeout=30, check=True)
                probe = json.loads(result.stdout)
                stream = probe["streams"][0]
                w, h = stream["width"], stream["height"]
                ratio_w, ratio_h = pr.video_aspect(p.name)
                if ("mp4" not in probe["format"]["format_name"] or float(probe["format"]["duration"]) <= 0
                        or min(w, h) <= 0 or w * ratio_h != h * ratio_w):
                    raise ValueError()
                target_w, target_h = MASTER_RESOLUTIONS[(ratio_w, ratio_h)]
                bitrate = stream.get("bit_rate", "")
                details[p.name] = {
                    "width": w, "height": h, "fps": stream.get("avg_frame_rate", ""),
                    "codec": stream.get("codec_name", ""),
                    "bitrate_bps": int(bitrate) if bitrate.isdecimal() else None,
                    "meets_canvas_target": w >= target_w and h >= target_h,
                }
            except (KeyError, IndexError, ValueError, subprocess.SubprocessError, OSError):
                raise ValueError("检查 ffprobe、视频方向及可读性 " + p.name) from None
    return details


def transfer(work, path, manifest, release, public_target=None, include_initial=None):
    try:
        import full_backup
        backup.configured()
        identity = path.with_name(".work-id")
        if not identity.exists():
            pr.write(identity, uuid.uuid4().hex)
        wid = identity.read_text().strip()
        result = full_backup.upload_many([(work, manifest, release, wid)], public_target=public_target,
                                         include_initial=include_initial)
        print("GitHub 备份 ·", result)
    except (OSError, backup.BackupError) as exc:
        print(f"本地包已保存，GitHub 备份未完成。{exc}", file=sys.stderr)
        return 2
    return 0


def run(a):
    today = date.today().isoformat()
    if a.include_initial and (not a.backup_only or not a.public_target):
        raise ValueError("本期包含初始文件需同时指定 --backup-only 和 --public-target")
    if a.public_target is not None:
        if not a.backup_only or a.public_target != backup.configured():
            raise ValueError("目标校验须使用 --backup-only 和已配置的 owner/repo")
    if a.backup_only and (a.local_only or a.new or a.manifest_only or a.apply or a.publish or a.replace):
        raise ValueError("--backup-only 用于已有作品，不与归位、换版或登记发布同时执行")
    if a.new:
        if (a.work or a.manifest_only or a.apply or a.publish or a.replace or a.require_uhd
                or any(x is not None for x in (a.title, a.body, a.tags))):
            raise ValueError("--new 只能用于建项")
        pr.new_work(a.new, a.date or today, a.root)
        return 0
    if not a.work:
        raise ValueError("请指定作品目录，或使用 --new")
    work = pr.safe_work(a.work)
    if a.manifest_only:
        if any((a.publish, a.apply, a.title, a.tags, a.body, a.date, a.replace)):
            raise ValueError("--manifest-only 用已有文案刷新定稿入口和上传清单")
        pack = pr.root_of(work) / pr.PACK
        release = work / pr.RELEASE
        text = None
        if release.is_file() or pack.is_file():
            fields, old = release_inputs(work, pack)
            _, text = render(work, fields, old, None, [])
        sources = pr.missing_media(work)
        video_details = check_files([*file_list(work), *sources.values()])
        if a.require_uhd:
            require_high_resolution(work, video_details)
        export_media(work, sources)
        if text is not None:
            pr.write(release, text)
        paths = file_list(work)
        path = pack.with_name("上传清单.json")
        pr.write(path, pr.json_text(make_manifest(work, paths, video_details=video_details)))
        clips, covers = pr.delivery_names(work)
        print(path, "已在根目录的定稿", len(paths), "/", len(clips) + len(covers))
        return 0
    old_day, status, name = pr.parse_folder(work.name)
    status = status or "制作中"
    pr.validate(name, old_day)
    pr.validate(name, a.date)
    if a.backup_only:
        path = pr.root_of(work) / pr.PACK
        fields, old = release_inputs(work, path, a.title, a.body, a.tags)
        sources = pr.missing_media(work)
        paths = file_list(work)
        video_details = check_files([*paths, *sources.values()])
        if a.require_uhd:
            require_high_resolution(work, video_details)
        clips, covers = pr.delivery_names(work)
        if EMPTY in fields or len(paths) + len(sources) != len(clips) + len(covers):
            raise ValueError("备份需要标题、正文、关联词和全部已定稿媒体")
        export_media(work, sources)
        paths = file_list(work)
        manifest, release = save_pack(work, path, fields, old, old_day or a.date or today, paths,
                                      video_details=video_details)
        return transfer(work, path, manifest, release, a.public_target, True if a.include_initial else None)
    moves, cleanup = pr.plan(work)
    for src, dest in moves:
        print(src.relative_to(work), "→", dest.relative_to(work))
    if not (a.apply or a.publish or a.replace or any(x is not None for x in (a.title, a.body, a.tags))):
        for name, source in pr.missing_media(work).items():
            print(source.relative_to(work), "→", name, "（复制）")
        clips, covers = pr.delivery_names(work)
        video_details = check_files(file_list(work))
        if video_details:
            print(video_table(video_details))
        if a.require_uhd:
            require_high_resolution(work, video_details)
        print("只读体检 · 一级目录媒体", len(file_list(work)), "/", len(clips) + len(covers),
              "· 发布材料", "齐全" if (work / pr.RELEASE).is_file() else "待归位")
        return 0
    # A fresh Hub install stays local, including in non-interactive sessions.
    if not a.local_only and not backup.CONFIG.exists():
        a.local_only = True
        print("尚未配置个人 GitHub 目标。本次只整理本地文件。")
    base = pr.root_of(work)
    path = base / pr.PACK
    if not path.exists() and (work / pr.PACK).exists():
        path = work / pr.PACK
    fields, old = release_inputs(work, path, a.title, a.body, a.tags)
    if status == "已发布":
        day = old_day
    elif a.publish:
        day, status = a.date or today, "已发布"
    else:
        day = old_day or today
    destination = work.with_name(f"{day}|{status}-{name}")
    if destination != work and destination.exists():
        raise ValueError("目标作品已存在，已取消改名和整理")
    if a.publish and EMPTY in fields:
        raise ValueError("发布登记需要完整标题、正文和标签")
    # Validate all inputs before moving any files.
    files = {p.name: p for p in file_list(work)}
    video_names, cover_names = pr.delivery_names(work)
    replacements = {}
    for source in a.replace:
        if (source.is_symlink() or not source.is_file() or
                (work in source.resolve().parents and work / pr.PROCESS not in source.resolve().parents)):
            raise ValueError("--replace 使用过程文件或作品目录外的标准命名定稿，保留源文件")
        key = pr.cover_name(source.name, cover_names)
        if key not in video_names + list(cover_names.values()):
            raise ValueError("替换文件名不符合定稿规范")
        replacements[key] = source.resolve()
    sources = pr.missing_media(work, overrides=replacements)
    files.update(sources)
    files.update(replacements)
    if pr.finalization(work):
        pr.verify_finalization(work, {
            key: {"sha256": pr.sha256(path), "bytes": path.stat().st_size}
            for key, path in files.items()
        })
    if a.publish and len(files) != len(video_names) + len(cover_names):
        raise ValueError("未齐备该作品的定稿视频与三张正式封面，不登记已发布")
    video_details = check_files(files.values())
    if a.require_uhd:
        require_high_resolution(work, video_details)
    for idx in (work / pr.ASSETS / "素材索引.json", work / pr.PROCESS / pr.ASSETS / "素材索引.json"):
        if idx.is_file():
            obj = json.loads(idx.read_text(encoding="utf-8"))
            if not isinstance(obj, dict) or not isinstance(obj.get("items"), list) or not all(isinstance(i, dict) for i in obj["items"]):
                raise ValueError("旧素材索引无效。请先保留并修复原索引")
    export_media(work, sources)
    pr.apply(work, moves, cleanup)
    for source in replacements.values():
        pr.replace(work, source)
    if destination != work:
        work.rename(destination)
        work = destination
    pr.note(work, name, day, status)
    path = work / pr.PROCESS / pr.PACK
    paths = file_list(work)
    manifest, release = save_pack(work, path, fields, old, day if status == "已发布" else a.date, paths)
    try:
        assets.collect(work)
    except (ValueError, OSError, KeyError) as err:
        print("本地素材入库失败，请单独重试", err, file=sys.stderr)
    if a.local_only:
        print("仅本地整理，未备份")
        return 0
    return transfer(work, path, manifest, release, a.public_target)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", nargs="?", type=Path)
    ap.add_argument("--root", type=Path, default=Path.cwd(), help="新建作品的上级目录")
    for arg in ("title", "body", "tags", "date", "new"):
        ap.add_argument("--" + arg)
    ap.add_argument("--replace", type=Path, action="append", default=[], help="替换定稿，旧版归档，可重复")
    ap.add_argument("--manifest-only", action="store_true", help="保持原目录，把现有定稿和发布文案补到根层并刷新本地清单")
    ap.add_argument("--apply", action="store_true", help="整理、生成文案与清单、入库，已配置时备份")
    ap.add_argument("--publish", action="store_true", help="已收到发布回执时登记状态")
    ap.add_argument("--local-only", action="store_true", help="本次不运行 GitHub 备份")
    ap.add_argument("--require-uhd", action="store_true", help="检查三版成片是否达到各自的高分辨率画布目标")
    ap.add_argument("--backup-only", "--full-backup", dest="backup_only", action="store_true", help="仅同步定稿、发布文案与已选初始文件")
    ap.add_argument("--include-initial", action="store_true", help="仅本期额外同步确认过的初始文件")
    ap.add_argument("--public-target", metavar="OWNER/REPO", help="兼容旧命令，可选校验目标与当前配置一致")
    try:
        return run(ap.parse_args())
    except (OSError, ValueError, backup.BackupError, EOFError) as exc:
        print("操作未完成 ·", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
