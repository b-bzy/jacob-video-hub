"""Launch with python3 -I -B. Verify the unpacked tree before loading its modules."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def unique(items):
    obj = dict(items)
    check(len(obj) == len(items), "Duplicate manifest member")
    return obj


def verify(root, expected):
    check(root == root.resolve(), "Linked package root")
    manifest = root / "modules.lock.json"
    info = manifest.lstat()
    check(info.st_mode == stat.S_IFREG | 0o644 and info.st_nlink == 1, "Unsafe manifest")
    data = manifest.read_bytes()
    check(hashlib.sha256(data).hexdigest() == expected, "Untrusted manifest")
    lock = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    check(set(lock) == {"version", "algorithm", "files", "modes"} and
          lock["version"] == "0.3.0" and lock["algorithm"] == "sha256", "Wrong package version")
    files, modes = lock["files"], lock["modes"]
    check(isinstance(files, dict) and isinstance(modes, dict) and files.keys() == modes.keys()
          and "modules.lock.json" not in files, "Invalid file set")
    required = {"VERSION", "LICENSE", "requirements.txt", "THIRD_PARTY_NOTICES.md"}
    required.update("hub_v2/" + name + ".py" for name in
                    ("run", "__init__", "common", "project", "intake", "pace", "story",
                     "framing", "render"))
    check(required <= files.keys(), "Missing required modules")
    dirs = {Path(".")}
    for name in files:
        path = Path(name)
        check(name == path.as_posix() and not path.is_absolute() and ".." not in path.parts
              and name not in ("", ".") and not set(name).intersection("\\:\x00")
              and name.isprintable() and modes[name] in ("100644", "100755")
              and re.fullmatch("[0-9a-f]{64}", files[name]), "Invalid manifest record")
        dirs.update(path.parents)
    found = set()
    todo = [root]
    while todo:
        folder = todo.pop()
        relative = folder.relative_to(root)
        check(folder.lstat().st_mode == stat.S_IFDIR | 0o755 and relative in dirs,
              f"Unexpected directory or directory mode {relative}")
        for path in folder.iterdir():
            if path == manifest:
                continue
            name = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                todo.append(path)
                continue
            check(name in files and info.st_mode == int(modes[name], 8)
                  and info.st_nlink == 1 and sha(path) == files[name],
                  f"Unexpected file, mode or content {name}")
            found.add(name)
    check(found == files.keys(), "Incomplete package")
    check((root / "VERSION").read_text().strip() == lock["version"], "VERSION mismatch")
    return {"version": lock["version"], "lock": expected, "files": len(files)}


def dependencies(root):
    import numpy
    import PIL
    from PIL import Image
    check(tuple(map(int, numpy.__version__.split(".")[:2])) >= (1, 24)
          and int(PIL.__version__.split(".")[0]) >= 10, "Update NumPy or Pillow")
    Image.new("L", (1, 1))
    result = {"python": sys.version.split()[0], "pillow": PIL.__version__,
              "numpy": numpy.__version__}
    for name in ("ffmpeg", "ffprobe"):
        exe = shutil.which(name)
        check(exe and Path(exe).is_absolute() and not Path(exe).resolve().is_relative_to(root),
              f"Missing external {name}")
        banner = subprocess.check_output([exe, "-version"], timeout=15)
        check(banner.startswith((name + " version ").encode()), f"Unexpected {name}")
        result[name] = sha(Path(exe))
    for option, names in (("-encoders", ("libx264", "aac", "alac", "mov_text")),
                          ("-filters", ("atempo",))):
        available = subprocess.check_output(["ffmpeg", "-hide_banner", option],
                                            text=True, timeout=15)
        for item in names:
            check(re.search(r"\s" + item + r"\s", available), f"Missing FFmpeg {item}")
    return result


def main():
    check(sys.version_info >= (3, 11) and sys.flags.isolated and sys.dont_write_bytecode,
          "Use Python >= 3.11 with -I -B")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--lock-sha256", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    for stage in ("verify", "init", "query", "pace", "cut", "story", "review", "framing",
                  "render", "readback", "status"):
        cmd = actions.add_parser(stage, allow_abbrev=False)
        if stage != "verify":
            cmd.add_argument("project", type=Path)
        if stage in ("init", "query", "pace", "story", "review", "framing"):
            cmd.add_argument("document", type=Path)
        if stage == "init":
            cmd.add_argument("--authorized", help="Approved source JSON SHA256 for external assets")
        if stage in ("cut", "render"):
            cmd.add_argument("--review", dest="document", type=Path, required=True)
        if stage == "readback":
            cmd.add_argument("--record", dest="document", type=Path)
        if stage in ("review", "cut", "render", "readback"):
            cmd.add_argument("--approved", required=stage != "readback")
    args = parser.parse_args()
    root = Path(os.path.abspath(__file__)).parents[1]
    package = verify(root, args.lock_sha256)
    package["dependencies"] = dependencies(root)
    if args.action == "verify":
        return package
    sys.path.insert(0, str(root))
    from hub_v2.project import execute
    return execute(args, package)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except Exception as error:
        print(json.dumps({"error": str(error) or type(error).__name__}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)
