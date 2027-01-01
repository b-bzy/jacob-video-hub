"""Verify a Hub export offline, optionally against a separately trusted manifest digest."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "modules.lock.json"


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("清单包含重复字段")
        result[key] = value
    return result


def valid_name(name):
    path = PurePosixPath(name)
    return (name == path.as_posix() and not path.is_absolute() and name != "."
            and not {"..", ".git", ".venv", "__pycache__"}.intersection(path.parts)
            and not any(c in name for c in "\\:\n\r\t\0") and name != MANIFEST)


def regular(item):
    info = item.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("不接受链接或非普通文件 " + item.name)
    return info


def inventory(root, *, legacy=False):
    observed = {}
    directories = set()
    pending = [root]
    while pending:
        folder = pending.pop()
        for path in folder.iterdir():
            if path.is_symlink():
                raise ValueError("包内不接受链接 " + path.name)
            if legacy and folder == root and path.name in (".git", ".venv"):
                continue
            if path.is_dir():
                if not legacy and stat.S_IMODE(path.stat().st_mode) != 0o755:
                    raise ValueError("发行目录权限变化 " + path.name)
                directories.add(path.relative_to(root).as_posix())
                pending.append(path)
                continue
            info = regular(path)
            name = path.relative_to(root).as_posix()
            if name != MANIFEST:
                observed[name] = "100" + format(stat.S_IMODE(info.st_mode), "03o")
    return observed, directories


def verify(root=ROOT, expected=None, *, legacy=False):
    root = Path(root).absolute()
    if root.resolve() != root or not root.is_dir():
        raise ValueError("安装根目录无效或含链接")
    if not legacy and stat.S_IMODE(root.stat().st_mode) != 0o755:
        raise ValueError("发行根目录应为 0755")
    manifest = root / MANIFEST
    info = regular(manifest)
    if stat.S_IMODE(info.st_mode) != 0o644:
        raise ValueError("清单应为 0644")
    raw = manifest.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("发行清单与独立核准摘要不符")
    lock = json.loads(raw, object_pairs_hook=unique)
    keys = {"algorithm", "version", "files"} | (set() if legacy else {"modes"})
    if not isinstance(lock, dict) or set(lock) != keys or lock["algorithm"] != "sha256":
        raise ValueError("发行清单格式不符")
    files = lock["files"]
    if not isinstance(files, dict) or not files or not all(
            valid_name(k) and isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
            for k, v in files.items()):
        raise ValueError("清单包含空表、非法路径或摘要")
    observed, directories = inventory(root, legacy=legacy)
    expected_dirs = {parent.as_posix() for name in files
                     for parent in PurePosixPath(name).parents if parent.as_posix() != "."}
    if directories != expected_dirs:
        raise ValueError("发行目录缺失或多出未登记目录")
    if set(files) != set(observed):
        raise ValueError("发行文件缺失或多出未登记文件")
    if not legacy and (lock["modes"] != observed or not set(observed.values()) <= {"100644", "100755"}):
        raise ValueError("发行文件权限变化")
    if lock["version"] != (root / "VERSION").read_text().strip():
        raise ValueError("VERSION does not match the release manifest")
    for name, wanted in files.items():
        if file_hash(root / name) != wanted:
            raise ValueError("Release file mismatch: " + name)
    if file_hash(manifest) != digest:
        raise ValueError("核验期间清单变化")
    return lock["version"], len(files), digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--lock-sha256", help="从发行页取得的清单文件 SHA-256")
    args = parser.parse_args(argv)
    try:
        version, count, digest = verify(expected=args.lock_sha256)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print("OK", version, count, "release files")
    if args.lock_sha256:
        print("核对的清单摘要", digest)
    else:
        print("仅检查本地文件一致性。核对发行来源请加 --lock-sha256。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
