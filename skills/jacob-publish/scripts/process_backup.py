"""Only explicitly selected starting materials may accompany the final deliverables."""
from pathlib import Path
import re

import backup
import project as pr

INITIAL = "初始文件"
TEXT = {".txt", ".md", ".srt", ".vtt", ".excalidraw"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
MEDIA = {".mp4", ".mov", ".m4a", ".wav", ".mp3", ".mkv", ".webm"}


def stage(work, add):
    # This is a curated flat inbox. Never walk the production tree, even on retry.
    base = work / pr.PROCESS
    raw = base / "05_过程素材" / "原片"
    selected = base / INITIAL
    if any(p.is_symlink() for p in (base, raw.parent, raw, selected)):
        raise backup.BackupError("初始文件目录不可为链接")
    candidates = []
    for folder in (selected, raw):
        if not folder.exists():
            continue
        if not folder.is_dir():
            raise backup.BackupError("请核查初始文件目录")
        for p in sorted(folder.iterdir()):
            if folder == raw and p.suffix.lower() not in MEDIA:
                continue
            candidates.append(p)
    seen = set()
    for source in candidates:
        if source.name.startswith("."):
            continue
        if source.is_symlink():
            raise backup.BackupError("初始文件不可为链接")
        if source.is_dir():
            continue
        ext = source.suffix.lower()
        if (not source.is_file() or ext not in TEXT | IMAGES | MEDIA or
                re.search(r'[\x00-\x1f\\]|凭据|密钥|密码|cookie|credential|secret|token', source.name, re.I)
                or backup.SENSITIVE.search(source.name)):
            raise backup.BackupError("请检查初始文件名称、格式及授权")
        key = source.name.casefold()
        if key in seen:
            raise backup.BackupError("初始文件重名，请先核对")
        seen.add(key)
        data = None
        if ext in TEXT:
            try:
                text = source.read_text(encoding="utf-8")
            except UnicodeError as exc:
                raise backup.BackupError("初始文稿编码无效") from exc
            if backup.SENSITIVE.search(re.sub(r'[A-Za-z0-9+/=]{180,}', '', text)):
                raise backup.BackupError("初始文件疑似含路径、联系方式或凭据")
        elif ext == ".png":
            data = backup.clean_png(source)
        add(source, Path(INITIAL) / source.name, data)
