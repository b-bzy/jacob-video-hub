"""Locate a verified physical original without changing the edit list or the project identity."""

import hashlib
from pathlib import Path
from check_plan import require
from workflow_project import load, save

MAP = "source.local.json"


def sha256(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def mapping(project, path):
    return {
        "schema": 1,
        "project": project["id"],
        "original": project["source"],
        "sha256": project["source_sha256"],
        "path": str(path),
    }


def locate(root, project):
    ref = root / MAP
    require(not ref.is_symlink(), "原片映射不能是链接")
    if not ref.exists():
        return root / project["source"]
    x = load(ref)
    path = Path(x["path"])
    require(
        path.is_absolute()
        and type(x.get("schema")) is int
        and x == mapping(project, path),
        "本机原片映射与工程或原片不符",
    )
    return path


def verified(root, project, digest):
    path = locate(root, project)
    require(
        path.is_file() and path.stat().st_size > 0,
        f"原片缺失或为空 {path}。用 link-source 指定同版原片，或从快照恢复时指定 --source",
    )
    require(
        digest(path) == project["source_sha256"],
        f"原片内容已变化 {path}。请找回同版原片，换片须另建工程",
    )
    return path


def rebind(flow, location, expected):
    path = Path(location).resolve(strict=True)
    require(
        expected == flow.project["source_sha256"] and flow.digest(path) == expected,
        "原片与快照不同，不可沿用旧剪辑和审核",
    )
    save(flow.root / MAP, mapping(flow.project, path))
    return str(path)


def link(flow, location):
    """Only the local pointer changes. The original logical source remains immutable."""
    from datetime import datetime, timezone
    from uuid import uuid4

    path = location.resolve(strict=True)
    before = locate(flow.root, flow.project)
    key = flow.project["source_sha256"]
    require(
        path.is_file() and flow.digest(path) == key,
        "原片内容不同，保留原映射。换片须另建工程",
    )
    require(not path.is_relative_to(flow.root), "原片单独存放，不能改指向本工程产物")
    prior = flow.root / MAP
    change = before != path
    history = flow.root / "runs" / "locations"
    receipt = None
    if change:
        require(
            not history.parent.is_symlink() and not history.is_symlink(),
            "保存路径不能是链接",
        )
        history.mkdir(parents=True, exist_ok=True)
        receipt = history / (uuid4().hex + ".json")
        save(
            receipt,
            dict(
                previous=str(before),
                target=str(path),
                project=flow.project["id"],
                sha256=key,
                time=datetime.now(timezone.utc).isoformat(),
                approval=False,
            ),
        )
        try:
            save(prior, mapping(flow.project, path))
        except OSError:
            receipt.unlink(missing_ok=True)
            raise
    return dict(
        changed=change,
        source=str(path),
        sha256=key,
        previous=str(before),
        history=str(receipt) if receipt else None,
        approval=False,
    )
