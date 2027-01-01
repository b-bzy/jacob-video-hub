#!/usr/bin/env python3
"""用软链接安装 Jacob Video Hub。默认仅预览，保留已有文件与其他版本。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

HUB = Path(__file__).resolve().parents[1]
MAIN = ("video-production", "cut", "layout", "head", "cover", "publish")
MODULES = ("roughcut", "audio", "subtitle", "storyboard", "broll", "enhance", "cut-review")


def targets(root=None):
    root = root or HUB
    skills = root / "skills"
    return {
        "jacob-video-hub": root,
        **{f"jacob-{name}": skills / f"jacob-{name}" for name in MAIN},
        **{f"jacob-{name}": skills / "jacob-cut" / "modules" / f"jacob-{name}"
           for name in MODULES},
    }


def receipt_path(dest, root=None):
    # Distinguish simultaneous local releases, including ZIP installations.
    key = hashlib.sha256(os.fsencode(root or HUB)).hexdigest()[:16]
    return dest / f".jacob-video-hub-{key}.json"


def receipt(path):
    if not os.path.lexists(path):
        return {}
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > 16384):
        raise ValueError("安装清单类型、权限或大小异常，已停止操作。")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("schema") != 1
            or not isinstance(data.get("links"), dict)
            or set(data["links"]) - targets().keys()
            or not all(isinstance(record, list) and len(record) == 3
                       and all(type(item) is int for item in record)
                       for record in data["links"].values())):
        raise ValueError("无法核实安装清单，已停止操作。")
    return data["links"]


def save(path, prior, owned):
    if receipt(path) != prior:
        raise ValueError("安装清单已变化，请重新预览。")
    if not owned:
        if prior:
            path.unlink()
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                     dir=path.parent, delete=False) as temp:
        json.dump({"schema": 1, "links": owned}, temp)
    try:
        if prior:
            os.replace(temp.name, path)
        else:
            os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def fingerprint(link):
    data = link.lstat()
    return [data.st_dev, data.st_ino, data.st_ctime_ns]


def ours(link, target, record):
    return (link.is_symlink() and os.readlink(link) == str(target)
            and fingerprint(link) == record)


def run(args):
    dest = args.dest.expanduser().resolve()
    if dest.is_relative_to(HUB) or dest.exists() and not dest.is_dir():
        raise ValueError("请选择工具包外的技能目录。")
    path = receipt_path(dest)
    prior = receipt(path)
    owned = dict(prior)
    changes = {}
    conflicts = []
    for name, target in targets().items():
        if args.entry_only and name != "jacob-video-hub":
            continue
        link = dest / name
        if args.uninstall:
            if name in prior:
                if ours(link, target, prior[name]):
                    changes[name] = target
                else:
                    print("保留 · 链接已变更或不存在", name)
            continue
        if not args.entry_only and name == "jacob-video-hub":
            continue
        manifest = target / "SKILL.md"
        if not manifest.is_file() or manifest.resolve() != manifest:
            raise ValueError(f"{name} 缺少有效的包内 SKILL.md，请核对完整发行包。")
        if not os.path.lexists(link):
            changes[name] = target
        elif link.resolve() == target:
            print("保留 · 同一入口", name)
        else:
            conflicts.append(name)
    if conflicts:
        print("已有其他文件或版本，本次不安装任何入口。冲突项", "、".join(conflicts),
              file=sys.stderr)
        return 2
    if not changes:
        print("无需变更。")
        return 0
    operation = "解除" if args.uninstall else "创建"
    print(f"将{operation} {len(changes)} 个软链接", "、".join(changes))
    if not args.apply:
        print("仅预览。确认执行请加 --apply。")
        return 0
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.uninstall:
        for name, target in changes.items():
            link = dest / name
            if ours(link, target, prior[name]):
                link.unlink()
                del owned[name]
        save(path, prior, owned)
    else:
        created = {}
        try:
            for name, target in changes.items():
                link = dest / name
                link.symlink_to(target, target_is_directory=True)
                owned[name] = created[name] = fingerprint(link)
            save(path, prior, owned)
        except BaseException:
            for name, record in created.items():
                link = dest / name
                if ours(link, changes[name], record):
                    link.unlink()
            raise
    print(f"已{operation} {len(changes)} 个软链接。未复制配置或作品。")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dest", type=Path, default=Path.home() / ".agents" / "skills",
                        help="目标目录，默认 ~/.agents/skills")
    parser.add_argument("--entry-only", action="store_true", help="仅处理 jacob-video-hub 总入口")
    parser.add_argument("--apply", action="store_true", help="执行所列变更")
    parser.add_argument("--lock-sha256", help="按发行页的清单摘要核对整个安装包")
    parser.add_argument("--uninstall", action="store_true", help="仅解除当前包创建且未变动的软链接")
    try:
        args = parser.parse_args(argv)
        if args.lock_sha256 and not args.uninstall:
            sys.dont_write_bytecode = True
            from verify_package import verify
            verify(HUB, args.lock_sha256)
        return run(args)
    except (UnicodeError, json.JSONDecodeError):
        print("安装清单无法读取，原文件已保留。", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (RuntimeError, OSError):
        print("操作未完成，请检查 SKILL.md、目录权限、链接与安装清单。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
