"""Shared file and JSON invariants. No project state is stored in the installation."""
import hashlib
import json
import os
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ("horizontal", "vertical", "xiaohongshu")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _unique(items):
    result = dict(items)
    require(len(items) == len(result), "Duplicate JSON key")
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def fingerprint(value):
    return hashlib.sha256(encode(value)).hexdigest()


def read(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique)
    encode(value)  # Reject non-finite numbers and lone surrogates.
    return value


def save(path, value):
    Path(path).write_bytes(encode(value) + b"\n")


def keys(obj, *names):
    require(type(obj) is dict and set(obj) == set(names), f"Expected fields {names}")


def label(value):
    require(isinstance(value, str) and value.strip() and value == value.strip()
            and value.isprintable(), "Expected non-empty plain text")
    return value


def integer(value):
    require(type(value) is int, "Expected integer")
    return value


def interval(value, limit):
    require(type(value) is list and len(value) == 2 and
            0 <= integer(value[0]) < integer(value[1]) <= limit, "Invalid interval")
    return value


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Expected unique regular file")
    return path


def local(base, name):
    label(name)
    require(not any(c in name for c in "\\:") and
            not any(part in ("", ".", "..") for part in name.split("/")), "Invalid relative path")
    path = base
    for part in name.split("/"):
        path /= part
        require(not path.is_symlink(), "Linked path")
    return regular(path)


def external(path):
    path = Path(os.path.abspath(path))
    require(path.resolve() == path and not path.is_relative_to(ROOT),
            "Use an external path without links")
    return path
