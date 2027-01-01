"""Switch only a verified installation's links between two existing Hub directories."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

sys.dont_write_bytecode = True
import install
from verify_package import verify

PREVIOUS = "cf7bf4e1df919275c0e907054c5795c69722adb90631a12ee894d847c9b2f48a"


@contextmanager
def locked(dest):
    fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def write_record(path, document, *, create=False):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        json.dump(document, temp, ensure_ascii=False)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        if create:
            os.link(temp.name, path)
        else:
            os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def inspect(root, dest):
    path = install.receipt_path(dest, root)
    records = install.receipt(path)
    targets = install.targets(root)
    for name, record in records.items():
        if not install.ours(dest / name, targets[name], record):
            raise ValueError("链接已变更，保留现状 " + name)
    return records


def move(link, before, after, identity, journal, transaction, direction):
    if not install.ours(link, before, identity):
        raise ValueError("切换期间入口有变化 " + link.name)
    pending = link.parent / (".jacob-link-" + uuid4().hex)
    pending.symlink_to(after, target_is_directory=True)
    try:
        if not install.ours(link, before, identity):
            raise ValueError("链接已变更 " + link.name)
        # Bind the actual staged inode before replacing it. A new link with the
        # same target still belongs to someone else if its identity differs.
        records = transaction[direction]
        records[link.name] = install.fingerprint(pending)[:2]
        write_record(journal, transaction)
        os.replace(pending, link)
        records[link.name] = install.fingerprint(link)
        write_record(journal, transaction)
    finally:
        pending.unlink(missing_ok=True)


def ensure_links(dest, after, records):
    """Check the complete selection before replacing any link."""
    if not records:
        raise ValueError("缺少本包创建的入口")
    for name in records:
        skill = after[name] / "SKILL.md"
        if not skill.is_file() or skill.resolve() != skill:
            raise ValueError("目标版本缺少入口 " + name)


def read_journal(journal):
    """Read only a regular, private journal of this user."""
    if journal.is_symlink() or not journal.is_file() or journal.stat().st_mode & 0o077:
        raise ValueError("恢复记录类型或权限异常")
    if journal.stat().st_uid != os.getuid() or journal.stat().st_size > 16384:
        raise ValueError("恢复记录所有者或大小异常")
    return json.loads(journal.read_text())


def restore(dest, start, end, journal):
    """Resume a failed upgrade using the recorded versions and exact original selection."""
    record = read_journal(journal)
    if (not isinstance(record, dict) or set(record) != {"from", "to", "links", "moved", "restored"}
            or record["from"] != str(start) or record["to"] != str(end)):
        raise ValueError("恢复记录与指定版本不符")
    before = install.targets(start)
    after = install.targets(end)
    saved = record["links"]
    if not isinstance(saved, dict) or not saved or set(saved) - before.keys():
        raise ValueError("恢复记录缺少有效入口")
    prior = install.receipt_path(dest, start)
    next_path = install.receipt_path(dest, end)
    old = install.receipt(prior)
    new = install.receipt(next_path)
    for group in ("links", "moved", "restored"):
        items = record[group]
        lengths = (3,) if group == "links" else (2, 3)
        if (not isinstance(items, dict) or set(items) - saved.keys()
                or not all(type(value) is list and len(value) in lengths
                           and all(type(n) is int for n in value) for value in items.values())):
            raise ValueError("恢复记录的身份集合无效")
    if new and new != record["moved"]:
        raise ValueError("新收据与切换记录不符")
    active = {}
    pending = []
    for name, original in saved.items():
        link = dest / name
        if not link.is_symlink() or link.lstat().st_uid != os.getuid():
            raise ValueError("恢复期间发现外部变更 " + name)
        actual = install.fingerprint(link)
        if link.readlink() == before[name]:
            recorded = record["restored"].get(name, original)
        elif link.readlink() == after[name]:
            recorded = record["moved"].get(name)
            pending.append(name)
        else:
            raise ValueError("恢复时入口指向第三方目标 " + name)
        # A rename can update ctime between the two journal writes. The staged
        # inode is the authority at this narrow interruption point.
        if not recorded or actual[:len(recorded)] != recorded:
            raise ValueError("恢复期间链接已被重建 " + name)
        active[name] = actual
    if old and old != saved and (pending or old != active):
        raise ValueError("原收据与恢复状态不符")
    for name in reversed(pending):
        move(dest / name, after[name], before[name], active[name], journal, record, "restored")
    links = {name: install.fingerprint(dest / name) for name in saved}
    if new:
        install.save(next_path, new, {})
    if old != links:
        install.save(prior, old, links)
    if inspect(start, dest) != links:
        raise ValueError("旧链接回读失败")
    journal.unlink()


def switch(dest, start, end, apply, journal):
    old = inspect(start, dest)
    if install.receipt(install.receipt_path(dest, end)):
        raise ValueError("目标目录已有安装记录，拒绝混用")
    before, after = install.targets(start), install.targets(end)
    ensure_links(dest, after, old)
    print("版本切换", len(old), "个受管入口", "、".join(sorted(old)))
    if not apply:
        print("仅预览。确认后加 --apply。")
        return
    transaction = {"from": str(start), "to": str(end), "links": old, "moved": {}, "restored": {}}
    write_record(journal, transaction, create=True)
    try:
        for name, record in old.items():
            move(dest / name, before[name], after[name], record, journal, transaction, "moved")
        owned = transaction["moved"]
        install.save(install.receipt_path(dest, end), {}, owned)
        install.save(install.receipt_path(dest, start), old, {})
        if inspect(end, dest) != owned:
            raise ValueError("安装后回读失败")
    except BaseException:
        restore(dest, start, end, journal)
        raise
    journal.unlink()
    print("切换完成。原安装包和工程版本锁保留在原处。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--from", dest="previous", type=Path, required=True,
                        help="原 v0.2.0 包根目录。保留至回退和旧工程续剪完成。")
    parser.add_argument("--dest", type=Path, default=Path.home() / ".agents" / "skills")
    parser.add_argument("--lock-sha256", required=True, help="从发行页独立获取的新版清单摘要")
    parser.add_argument("--apply", action="store_true", help="执行已预览的版本切换")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rollback", action="store_true", help="将本次新版入口切回旧包")
    mode.add_argument("--recover", action="store_true", help="恢复上一次中断前的入口")
    args = parser.parse_args(argv)
    previous = args.previous.expanduser().absolute()
    dest = args.dest.expanduser().absolute()
    current = install.HUB
    try:
        if (previous == current or previous.is_relative_to(current) or current.is_relative_to(previous)
                or not dest.is_dir() or dest.resolve() != dest
                or any(dest.is_relative_to(p) or p.is_relative_to(dest) for p in (current, previous))):
            raise ValueError("旧包、新包、技能目录须是三个独立的实际目录")
        if dest.stat().st_uid != os.getuid() or dest.stat().st_mode & 0o022:
            raise ValueError("技能目录权限或所有者异常")
        with locked(dest):
            verify(previous, PREVIOUS, legacy=True)
            verify(current, args.lock_sha256)
            start, end = (current, previous) if args.rollback else (previous, current)
            journal = dest / ".jacob-video-hub-upgrade.json"
            if args.recover:
                if not args.apply:
                    print("仅预览。确认恢复请加 --apply。")
                    return 0
                info = read_journal(journal)
                if info.get("from") == str(current):
                    start, end = current, previous
                restore(dest, start, end, journal)
                print("已恢复到上次切换前的版本。")
            else:
                if os.path.lexists(journal):
                    raise ValueError("发现未完成操作。先检查并使用 --recover。")
                switch(dest, start, end, args.apply, journal)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
