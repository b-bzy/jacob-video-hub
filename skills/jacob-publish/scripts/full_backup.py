"""GitHub handoff for finalized media, release copy and production files."""

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import subprocess as sp

import backup
import project as pr
import process_backup

LIMIT = 8 * 1024**2


def attribute_rule(rel):
    pattern = re.sub(r"([*?\[\]\\])", r"\\\1", str(rel))
    return json.dumps("/" + pattern, ensure_ascii=False) + " filter=lfs diff=lfs merge=lfs -text"


def stage(work, root, manifest, release, identity, *, include_initial=True):
    if not re.fullmatch("[0-9a-f]{32}", identity):
        raise backup.BackupError("作品编号不合法")
    work = pr.safe_work(work)
    dest = root / "works" / identity
    name = pr.parse_folder(work.name)[2]
    if backup.SENSITIVE.search(name + "\n" + manifest.get("cover_title", "") + "\n" + release):
        raise backup.BackupError("作品名或发布文案疑似含个人信息或凭据")
    videos, cover_names = pr.delivery_names(work)
    covers = set(cover_names.values())
    expected = manifest.get("files", {})
    pr.verify_finalization(work, expected)
    if set(expected) != set(videos) | covers or manifest.get("missing"):
        raise backup.BackupError("备份需要齐备本项目的定稿成片和三张正式封面")
    if "（待填）" in release or not release.strip():
        raise backup.BackupError("备份需要完整发布文案")
    copy = work / pr.RELEASE
    if not copy.is_file() or copy.read_text(encoding="utf-8") != release:
        raise backup.BackupError("根层发布文案已改动，请刷新发布包")

    dest.mkdir(parents=True)
    pointers, attributes = {}, []

    def add(source, relative, data=None):
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if data is not None:
            target.write_bytes(data)
            payload = target
        else:
            payload = source
        size = payload.stat().st_size
        digest = pr.sha256(payload)
        if size > LIMIT and relative.name not in covers:
            if payload == target:
                payload = root.parent / "normalized" / digest
                payload.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, payload)
            pointers[digest] = payload
            attributes.append(relative)
            target.write_text(
                f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {size}\n",
                encoding="ascii",
            )
        elif data is None:
            shutil.copyfile(source, target)
            if pr.sha256(target) != digest:
                raise backup.BackupError("文件在复制时发生变化，请重新备份")

    for filename in [*videos, *sorted(covers)]:
        source = work / filename
        if not source.is_file():
            raise backup.BackupError("定稿必须是根层的实际文件")
        if expected[filename] != {"sha256": pr.sha256(source), "bytes": source.stat().st_size}:
            raise backup.BackupError("定稿发生变化，请刷新发布包")
        add(source, Path(filename), backup.clean_png(source) if filename in covers else None)
    (dest / pr.RELEASE).write_text(release, encoding="utf-8")
    if include_initial:
        process_backup.stage(work, add)
    if attributes:
        (dest / ".gitattributes").write_text(
            "".join(attribute_rule(n) + "\n" for n in sorted(attributes)), encoding="utf-8")
    return pointers


def lfs_exe():
    local = (
        Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/libexec/git-core/git-lfs"
    )
    return shutil.which("git-lfs") or (str(local) if local.is_file() else None)


def put_lfs(tmp, pointers, repo):
    if not pointers:
        return
    exe = lfs_exe()
    if not exe:
        raise backup.BackupError("请先安装 Git LFS，再重试成片备份")
    for oid, src in pointers.items():
        obj = tmp / "lfs/objects" / oid[:2] / oid[2:4] / oid
        obj.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, obj)
        if pr.sha256(obj) != oid:
            raise backup.BackupError("大文件已变更，取消推送")
    for key, val in [
        ("lfs.activitytimeout", "600"),
        ("lfs.dialtimeout", "60"),
        ("lfs.concurrenttransfers", "8"),
        ("lfs.ssh.automultiplex", "false"),
    ]:
        backup.git(tmp, "config", key, val)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=20",
    )
    try:
        command = [exe, "push", "--object-id", "origin", "--stdin"]
        data = ("\n".join(pointers) + "\n").encode()
        print(f"Git LFS 核对并传输 {len(pointers)} 个大文件，共 {sum(p.stat().st_size for p in pointers.values()) / 2**20:.1f} MiB", flush=True)
        sp.run(command, input=data, env=env, cwd=tmp, stdout=sp.DEVNULL,
               stderr=sp.DEVNULL, check=True, timeout=14400)
    except (OSError, sp.CalledProcessError, sp.TimeoutExpired) as exc:
        raise backup.BackupError(
            "Git LFS 未传完，未更新作品目录。请检查网络与配额后重试。"
        ) from None


def commit(tmp, root, repo, ids, *, pointers=None, public_target=None, preserve_initial=False):
    git = backup.git
    if public_target is not None and public_target != repo:
        raise backup.BackupError("指定仓库与当前配置不一致")
    parent = git(tmp, "ls-remote", "origin", backup.BRANCH)
    parent = parent.split()[0] if parent else None
    if parent:
        git(
            tmp,
            "fetch",
            "--no-tags",
            "--depth=1",
            "--filter=blob:none",
            "origin",
            backup.BRANCH,
            timeout=600,
        )
        if git(tmp, "rev-parse", "FETCH_HEAD") != parent:
            raise backup.BackupError("远端发生变化，请重试")
        git(tmp, "read-tree", parent)
    previous_objects = set()
    removals = []
    root_attributes = root / ".gitattributes"
    existing = (git(tmp, "show", parent + ":.gitattributes")
                if parent and git(tmp, "ls-tree", parent, "--", ".gitattributes") else "")
    marker = re.compile(r"(?ms)^# jacob-publish ([0-9a-f]{32})\n.*?^# end jacob-publish \1(?:\n|$)")
    blocks = {m[1]: m[0].rstrip() for m in marker.finditer(existing)}
    existing = marker.sub("", existing).rstrip()
    for wid in ids:
        rel = Path("works") / wid
        staged = root / rel
        prefix = str(rel) + "/"
        attr = staged / ".gitattributes"
        start, end = f"# jacob-publish {wid}", f"# end jacob-publish {wid}"
        old_block = blocks.pop(wid, "")
        rules = []
        if attr.is_file():
            rules = [attribute_rule(rel / f.relative_to(staged)) for f in staged.rglob("*")
                     if f.is_file() and f.stat().st_size < 256 and f.read_bytes().startswith(b"version https://git-lfs.")]
        if preserve_initial:
            initial_prefix = '"/' + prefix + process_backup.INITIAL + "/"
            rules.extend(line for line in old_block.splitlines() if line.startswith(initial_prefix))
        if rules:
            blocks[wid] = "\n".join((start, *sorted(set(rules)), end))

        if not parent:
            continue
        previous = git(tmp, "ls-tree", "-r", "-z", parent, "--", prefix)
        for record in previous.split("\0"):
            if not record:
                continue
            info, name = record.split("\t", 1)
            if preserve_initial and name.startswith(prefix + process_backup.INITIAL + "/"):
                continue
            previous_objects.add(info.split()[-1])
            # Replace only this work. Other works and all prior commits are preserved.
            removals.append("0 " + "0" * 40 + "\t" + name + "\0")
    attribute_text = "\n".join(filter(None, [existing, *(blocks[k] for k in sorted(blocks))]))
    if attribute_text:
        root_attributes.write_text(attribute_text + "\n", encoding="utf-8")
    elif parent and git(tmp, "ls-tree", parent, "--", ".gitattributes"):
        removals.append("0 " + "0" * 40 + "\t.gitattributes\0")
    bookkeeping = {root / "works" / wid / ".gitattributes" for wid in ids}
    paths = [f for f in sorted(root.rglob("*")) if f.is_file() and f not in bookkeeping]
    # Hash only the explicit staging tree, without global filters or user hooks.
    hashes = git(
        tmp,
        "hash-object",
        "-w",
        "--no-filters",
        "--stdin-paths",
        data="".join(str(p) + "\n" for p in paths).encode(),
        timeout=600,
    ).splitlines()
    if len(paths) != len(hashes):
        raise backup.BackupError("文件数校验失败")
    entries = "".join(removals) + "".join(
        "100644 " + h + "\t" + str(f.relative_to(root)) + "\0"
        for h, f in zip(hashes, paths)
    )
    git(tmp, "update-index", "-z", "--index-info", data=entries.encode())
    tree = git(tmp, "write-tree", "--missing-ok")
    if parent and git(tmp, "rev-parse", parent + "^{tree}") == tree:
        return "远端内容一致 · " + parent
    if pointers:
        new_blobs = set(hashes) - previous_objects
        # Existing LFS pointers already refer to stored objects. Only request new ones.
        new_pointers = {}
        for oid, source in pointers.items():
            size = source.stat().st_size
            pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {size}\n"
            blob = git(tmp, "hash-object", "--stdin", data=pointer.encode("ascii"))
            if blob in new_blobs:
                new_pointers[oid] = source
        if new_pointers:
            put_lfs(tmp, new_pointers, repo)
    rev = git(
        tmp,
        "commit-tree",
        tree,
        *(["-p", parent] if parent else []),
        "-m",
        "Update final delivery",
    )
    git(
        tmp,
        "push",
        "origin",
        rev + ":" + backup.BRANCH,
        timeout=7200,
    )
    if git(tmp, "ls-remote", "origin", backup.BRANCH).split()[0] != rev:
        raise backup.BackupError("远端版本未确认")
    return "已同步 jacob-publish 分支 · " + rev


def upload_many(packages, *, public_target=None, include_initial=None):
    repo = backup.configured()
    if include_initial is None:
        include_initial = backup.scope() == "selected"
    if public_target is not None and public_target != repo:
        raise backup.BackupError("指定仓库与当前配置不一致")
    with tempfile.TemporaryDirectory(prefix="jacob-full-") as temp:
        tmp = Path(temp) / "repo.git"
        tmp.mkdir()
        root = Path(temp) / "payload"
        all_lfs = {}
        ids = []
        for work, manifest, release, wid in packages:
            refs = stage(work, root, manifest, release, wid, include_initial=include_initial)
            ids.append(wid)
            all_lfs.update(refs)
        backup.inspect(tmp, repo)
        backup.git(tmp, "remote", "add", "origin", backup.remote(repo))
        return commit(tmp, root, repo, ids, pointers=all_lfs, public_target=public_target,
                      preserve_initial=not include_initial)
