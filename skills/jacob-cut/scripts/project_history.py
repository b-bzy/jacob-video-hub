"""Local, content-addressed checkpoints. Sources stay outside the archive and must still match."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import os
import shutil
import tempfile

from check_plan import require
from workflow_project import load, save
from workflow_state import Workflow
from workflow_dependencies import fingerprint


def checkpoint(flow, note):
    root = flow.root
    require(note.strip(), "记录这个版本的原因")
    result = flow.status()
    rid = (
        "run-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "-"
        + uuid4().hex[:6]
    )
    source = flow.source().resolve()
    store = root / "runs"
    require(
        not store.is_symlink() and not (store / "objects").is_symlink(),
        "快照目录不能是链接",
    )
    objects = store / "objects"
    objects.mkdir(exist_ok=True, parents=True)
    files = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if (
            rel.parts[0] in ("pilot", "runs", "current.json", ".git")
            or not path.is_file()
            or path.name.startswith(".")
        ):
            continue
        require(
            not path.is_symlink() and path.resolve().is_relative_to(root),
            "将需要的资源复制到本期工程内",
        )
        if path.resolve() == source:
            continue
        sha = flow.digest(path)
        target = objects / sha
        require(not target.is_symlink(), "快照对象必须是原始文件 " + sha)
        if not target.exists():
            tmp = objects / uuid4().hex
            shutil.copyfile(path, tmp)
            require(flow.digest(tmp) == sha, "快照期间文件有变化 " + str(rel))
            os.replace(tmp, target)
        require(flow.digest(target) == sha, "历史对象损坏 " + sha)
        files[str(rel)] = sha
    data = {
        "id": rid,
        "lock": flow.pin,
        "files": files,
        "source": flow.digest(source),
        "reason": note,
        "pending": result["next"],
        "complete": result["complete"],
        "steps": {k: row["status"] for k, row in result["stages"].items()},
        "command": ["restore", rid, "NEW_DIR"],
    }
    folder = store / rid
    folder.mkdir()
    save(folder / "index.json", data)
    stamp = {"run": rid, "digest": fingerprint(data)}
    save(folder / "receipt.json", stamp)
    save(root / "current.json", stamp)
    return {"snapshot": rid, "files": len(files), "pending": result["next"]}


def index(root, rid):
    require(Path(rid).name == rid and rid.startswith("run-"), "未知运行编号")
    folder = root / "runs" / rid
    require(
        not folder.is_symlink() and not folder.parent.is_symlink(), "快照目录不能是链接"
    )
    data = load(folder / "index.json")
    stamp = {"run": rid, "digest": fingerprint(data)}
    require(
        data["id"] == rid and load(folder / "receipt.json") == stamp,
        "快照记录与编号不符",
    )
    if (root / "current.json").exists():
        latest = load(root / "current.json")
        require(latest["run"] != rid or latest == stamp, "快照与当前记录不符")
    return data


def compare(flow, a, b):
    first, second = [index(flow.root, r) for r in (a, b)]
    files = first["files"]
    other = second["files"]
    return {
        "source_changed": first["source"] != second["source"],
        "lock_changed": first["lock"] != second["lock"],
        "changed": sorted(
            k for k in set(files) | set(other) if files.get(k) != other.get(k)
        ),
        "pending": [first["pending"], second["pending"]],
        "reasons": [first["reason"], second["reason"]],
    }


def restore(root, rid, target, include_trial_pilot=False, source=None, *, screen_reference=None):
    require(not target.is_symlink(), "恢复目标不能是链接")
    root = root.resolve()
    target = target.resolve()
    data = index(root, rid)
    require(
        not target.exists() and not target.is_relative_to(root),
        "请选择工程外的全新目录",
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        shadow = Path(tmp) / "copy"
        shadow.mkdir()
        for name, sha in data["files"].items():
            out = (shadow / name).resolve()
            require(
                out.is_relative_to(shadow.resolve())
                and out.relative_to(shadow.resolve()).as_posix() == name
                and len(sha) == 64
                and all(c in "0123456789abcdef" for c in sha),
                "快照路径无效",
            )
            obj = root / "runs/objects" / sha
            require(
                not obj.is_symlink() and not obj.parent.is_symlink() and obj.is_file(),
                "缺快照对象 " + name,
            )
            out.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(obj, out)
        flow = Workflow(shadow)
        for name, sha in data["files"].items():
            require(flow.digest(shadow / name) == sha, "快照已损坏 " + name)
        require(
            flow.project["id"] == load(root / "project.json")["id"],
            "快照与本期工程身份不同",
        )
        require(
            flow.pin == data["lock"]
            and flow.project["source_sha256"] == data["source"],
            "原片或依赖变化",
        )
        if source is not None:
            from project_source import rebind

            rebind(flow, source, data["source"])
        from screen_guard import POLICY, REFERENCE

        # Unredacted pixels never enter snapshots. Explicit opt-in is required to recover them.
        masks = load(shadow / POLICY) if POLICY in data["files"] else {}
        if screen_reference is not None:
            require(masks.get("masks") and not screen_reference.is_symlink()
                    and flow.digest(screen_reference) == masks["reference_sha256"],
                    "恢复参照与录屏保护记录不符")
            with screen_reference.open("rb") as src, (shadow / REFERENCE).open("xb") as dst:
                shutil.copyfileobj(src, dst)
            require(flow.digest(shadow / REFERENCE) == masks["reference_sha256"],
                    "恢复过程中录屏参照发生变化")
        elif masks.get("masks") and data["steps"].get("roughcut") == "passed":
            raise ValueError("快照未收录未遮挡底片。确认后用 --screen-reference 指定原参照")
        physical = flow.source()
        require(flow.digest(physical) == data["source"], "原片与快照不同")
        status = flow.status()
        require(
            status["next"] == data["pending"]
            and status["complete"] == data["complete"]
            and {k: row["status"] for k, row in status["stages"].items()}
            == data["steps"],
            "外部资源已变动，不能复用原结论",
        )
        # A snapshot is evidence of history. A later project withdrawal must survive restore.
        current_state = load(root / "state.json")
        history = flow.state["history"]
        require(
            current_state["history"][: len(history)] == history,
            "无法核对快照之后的工程历史，先找回原工程状态",
        )
        # A rollback can recover bytes, but cannot undo later review withdrawals.
        removed = {}
        for event in current_state["history"][len(history) :]:
            require(
                event["action"] in ("complete", "invalidate"),
                "无法识别快照后的处理记录",
            )
            if event["action"] == "invalidate":
                name = event["stage"]
                require(
                    name in flow.graph and name in event["affected"],
                    "快照后撤回的范围有变化，请单独核实 " + name,
                )
                removed[name] = event
        impacted = set()
        previous_passed = {
            k for k, v in status["stages"].items() if v["status"] == "passed"
        }
        for name in flow.graph:
            if name in removed and name not in impacted:
                event = removed[name]
                flow.change(
                    name,
                    f"从 {rid} 恢复。原工程在 {event['time']} 退回 {name}，请复核。原因为 {event['note']}",
                    reset=True,
                )
                impacted.update(flow.state["history"][-1]["affected"])
        if removed:
            status = flow.status()
        reset = "approval" in impacted
        recheck = sorted(impacted & previous_passed)
        require(
            all(status["stages"][name]["status"] != "passed" for name in recheck),
            "快照后退回的结论不得沿用",
        )
        for v in flow.project["canvases"]:
            (shadow / v).mkdir(exist_ok=True)
        if include_trial_pilot:
            from workflow_rehearsal import copy_pilot

            copy_pilot(root, flow)
        require(not target.exists() and not target.is_symlink(), "恢复目标已存在")
        shadow.rename(target)
    return {
        "restored": rid,
        "directory": str(target),
        "next": status["next"],
        "recheck_approval": reset,
        "recheck": recheck,
        "source": str(physical),
        "relinked": source is not None,
        "approval": False,
    }
