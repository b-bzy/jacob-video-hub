"""Per-user destination and isolated Git transport."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zlib

BRANCH = "refs/heads/jacob-publish"
CONFIG = Path.home() / ".config" / "jacob-publish" / "github.json"
FORM = re.compile(r"(?:(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/))?"
                  r"([a-zA-Z0-9][a-zA-Z0-9-]{0,38})/([a-zA-Z0-9_.-]{1,104})/?")
SENSITIVE = re.compile(
    r"(?i)(?:github_pat_|gh[pousr]_|sk-[A-Za-z0-9_-]{12}|AKIA[A-Z0-9]{16}|BEGIN [A-Z ]*PRIVATE KEY"
    r"|(?:api[-_ ]?key|password|token|secret|authorization|密码|密钥)\s*[:=：]|bearer\s+\S+"
    r"|(?:/Users/|/home/|[a-z]:[\\/]Users[\\/]|file://)|https?://[^\s/]+@|[?&](?:key|signature|sig|access_token)="
    r"|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d))")


class BackupError(Exception):
    pass


def repository(value):
    match = FORM.fullmatch(value.strip())
    if match:
        owner, name = match.groups()
        name = name.removesuffix(".git")
        if name and name not in {".", ".."} and len(name) <= 100:
            return owner + "/" + name
    raise BackupError("只接受 GitHub 的 owner/repo、HTTPS 或 SSH 仓库地址。不要输入令牌、参数或网页子路径。")


def configured():
    if CONFIG.is_symlink() or CONFIG.parent.is_symlink():
        raise BackupError("本机配置不能是链接")
    if not CONFIG.exists():
        raise BackupError("首次使用请运行 backup.py setup 并提供自己的 GitHub 仓库链接")
    if (not CONFIG.is_file() or CONFIG.stat().st_mode & 0o077 or CONFIG.stat().st_uid != os.getuid()
            or CONFIG.parent.stat().st_uid != os.getuid() or CONFIG.parent.stat().st_mode & 0o077):
        raise BackupError("配置权限应为本人所有、0600")
    try:
        return repository(json.loads(CONFIG.read_text(encoding="utf-8"))["repository"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise BackupError("配置无效，请重新运行 setup") from None


def scope():
    configured()
    value = json.loads(CONFIG.read_text(encoding="utf-8")).get("scope", "selected")
    if value not in ("finals", "selected"):
        raise BackupError("未知备份范围")
    return value


def save(repo, scope="finals"):
    if scope not in ("finals", "selected"):
        raise BackupError("未知备份范围")
    repo = repository(repo)
    folder = CONFIG.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        raise BackupError("配置目录须为本人所有的真实目录")
    folder.chmod(0o700)
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as f:
        json.dump({"repository": repo, "scope": scope}, f)
    os.replace(f.name, CONFIG)


def git(folder, *args, data=None, timeout=180):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=12",
               GIT_AUTHOR_NAME="Jacob Publish", GIT_COMMITTER_NAME="Jacob Publish",
               GIT_AUTHOR_EMAIL="publish@localhost.invalid", GIT_COMMITTER_EMAIL="publish@localhost.invalid")
    try:
        r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=folder, env=env,
                           input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError("Git 无法运行或超时，请检查 Git、SSH 和网络") from None
    if r.returncode:
        raise BackupError(f"Git {args[0]} 失败，请检查 SSH、仓库权限或远端并发变更。没有强推。")
    return r.stdout.decode().strip()


def remote(repo):
    return "git@github.com:" + repository(repo) + ".git"


def inspect(folder, repo):
    git(folder, "init", "--bare", "--quiet")
    ref = git(folder, "ls-remote", remote(repo), BRANCH)
    return ref.split()[0] if ref else None


def sync(repo, work_id, files, *, dry_run=False):
    """Build a tree without ever reading or staging a workspace index."""
    if not re.fullmatch(r"[a-f0-9]{32}", work_id):
        raise BackupError("作品编号异常")
    with tempfile.TemporaryDirectory(prefix="jacob-sync-") as tmp:
        parent = inspect(tmp, repo)
        if parent:
            git(tmp, "fetch", "--no-tags", "--depth=1", "--filter=blob:none", remote(repo), BRANCH)
            if git(tmp, "rev-parse", "FETCH_HEAD") != parent:
                raise BackupError("检查期间远端有新提交，下次运行重试")
            git(tmp, "read-tree", parent)
        for name, content in files.items():
            dest = f"works/{work_id}/{name}"
            blob = git(tmp, "hash-object", "-w", "--stdin", data=content)
            git(tmp, "update-index", "--add", "--cacheinfo", "100644", blob, dest)
        # Parent blobs were intentionally filtered. Avoid a lazy fetch for each one.
        tree = git(tmp, "write-tree", "--missing-ok")
        if parent and git(tmp, "rev-parse", parent + "^{tree}") == tree and not dry_run:
            return "远端内容一致"
        commit = git(tmp, "commit-tree", tree, *(["-p", parent] if parent else []),
                     "-m", "Release " + datetime.date.today().isoformat())
        git(tmp, "push", *(["--dry-run"] if dry_run else []), remote(repo), commit + ":" + BRANCH)
        return "推送预检通过，未写远端" if dry_run else "已同步 jacob-publish 分支 · " + commit[:10]


def clean_png(path):
    """Strip metadata. Keep palette, transparency and color rendering chunks."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 20 * 1024**2:
        raise BackupError("封面为链接、缺失或超过 20 MiB")
    data = path.read_bytes()
    out = bytearray(data[:8])
    if out != b"\x89PNG\r\n\x1a\n":
        raise BackupError("封面不是 PNG")
    i = 8
    while i + 12 <= len(data):
        size = int.from_bytes(data[i:i+4], "big")
        chunk = data[i:i+size+12]
        tag = chunk[4:8]
        if len(chunk) != size + 12 or zlib.crc32(chunk[4:-4]) != int.from_bytes(chunk[-4:], "big"):
            break
        if tag in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"gAMA", b"sRGB", b"cHRM"):
            out.extend(chunk)
        if tag == b"IEND":
            return bytes(out)
        i += len(chunk)
    raise BackupError("封面校验失败")


def main():
    ap = argparse.ArgumentParser(description="仅在本机保存 GitHub 仓库地址，使用系统 SSH 认证")
    ap.add_argument("action", choices=["setup", "check", "status"])
    ap.add_argument("url", nargs="?")
    ap.add_argument("--scope", choices=("finals", "selected"), help="finals 仅定稿，selected 另含已选初始文件")
    a = ap.parse_args()
    if a.scope and a.action != "setup":
        ap.error("--scope 仅用于 setup")
    if a.action == "setup":
        url = a.url or input("GitHub 仓库链接（不含令牌） ")
        repo = repository(url)
        with tempfile.TemporaryDirectory() as tmp:
            inspect(tmp, repo)
        selected = a.scope or (scope() if CONFIG.exists() and configured() == repo else "finals")
        save(repo, selected)
        print("已保存本机仓库配置，SSH 可读")
    elif a.action == "check":
        print(sync(configured(), "0"*32, {}, dry_run=True))
    else:
        print("本机已配置仓库", configured(), "·", scope())


if __name__ == "__main__":
    try:
        main()
    except (BackupError, EOFError, OSError) as exc:
        raise SystemExit(str(exc) or "未录入仓库") from None
