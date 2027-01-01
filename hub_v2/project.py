"""Append-only engineering records. A new decision retires all dependent approvals."""
import copy
import fcntl
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import uuid

from hub_v2 import intake
from hub_v2.common import (VIEWS, digest, external, fingerprint, keys, label, read, regular,
                           require, save)

ORDER = ("init", "pace", "cut", "story", "review", "framing", "render", "readback", "reading")
REVIEWS = {"cut": "pace", "review": "story", "render": "framing", "reading": "readback"}


def _inventory(folder):
    result = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            result[name] = [mode, None]
        elif name != "receipt.json":
            result[name] = [mode, digest(regular(path))]
    return result


def _history(root, package):
    history, active, prev = [], {}, None
    for n, folder in enumerate(sorted(root.iterdir())):
        require(folder.lstat().st_mode == stat.S_IFDIR | 0o700, "Unexpected project entry")
        record = read(regular(folder/"receipt.json"))
        stage = record["stage"]
        require(stage in ORDER and folder.name == f"{n:06d}-{stage}-{fingerprint(record)}"
                and record["previous"] == prev and record["inventory"] == _inventory(folder),
                f"Changed or incomplete project stage {n}")
        if n == 0:
            require(stage == "init" and read(folder/"package.json") == package
                    and read(folder/"origin.json")["root"] == str(root),
                    "Wrong engine, dependencies or project lock")
        else:
            require(stage != "init" and ORDER[ORDER.index(stage)-1] in active, "Broken stage order")
        active = {k: v for k, v in active.items() if ORDER.index(k) < ORDER.index(stage)}
        active[stage] = folder
        history.append(folder)
        prev = fingerprint(record)
    require(history, "No recognized project lock")
    return history, active


def _receipt(folder):
    return folder.name.split("-")[-1]


def _publish(root, temp, stage, history):
    info = dict(stage=stage, nonce=uuid.uuid4().hex, inventory=_inventory(temp),
                previous=_receipt(history[-1]) if history else None)
    save(temp/"receipt.json", info)
    target = root / f"{len(history):06d}-{stage}-{fingerprint(info)}"
    require(not target.exists(), "Stage collision")
    temp.rename(target)
    return target


def _summary(root, active):
    stage = next(reversed(active))
    folder = active[stage]
    return dict(stage=stage, project=str(root), path=str(folder), receipt=_receipt(folder),
                active={name: path.name for name, path in active.items()},
                approval_required=stage in REVIEWS.values(),
                reading="recorded" if "reading" in active else "pending", device="unverified")


def _create(root, doc, authorized, package):
    require(not root.exists() and not root.is_symlink(), "Use a new, unoccupied project")
    source = read(doc)
    stamp = digest(doc)
    require(authorized is None or stamp == authorized, "Source approval mismatch")
    _, reports = intake.load(doc.parent, source, authorized, inspect=True)
    require(digest(doc) == stamp and read(doc) == source, "Source changed during import")
    with TemporaryDirectory(dir=root.parent) as temp:
        fresh = Path(temp)
        folder = fresh/"initial"
        folder.mkdir(mode=0o700)
        save(folder/"origin.json", dict(root=str(root), document=str(doc), sha256=stamp,
                                        authorized=authorized))
        save(folder/"package.json", package)
        save(folder/"source.json", source)
        save(folder/"probe.json", reports)
        stage = _publish(fresh, folder, "init", [])
        # Create exclusively. Never replace a pre-existing project, even an empty one.
        root.mkdir(mode=0o700)
        stage.rename(root/stage.name)
    return _summary(root, {"init": root/stage.name})


def _source(folder):
    origin = read(folder/"origin.json")
    path = regular(external(origin["document"]))
    require(digest(path) == origin["sha256"], "Source index has changed")
    source = read(folder/"source.json")
    require(fingerprint(read(path)) == fingerprint(source), "Unbound source")
    media, _ = intake.load(path.parent, source, origin["authorized"])
    return source, media


def _preview(source, media, spec, folder):
    from hub_v2 import pace
    clock = pace.propose(source, media, spec)
    pace.preview(source, media, clock, folder)
    save(folder/"clock.json", clock)
    clips = {"original": "source.wav", "proposal": "voice.wav"}
    if spec["mode"] == "local" and clock["removed_frames"]:
        trim = copy.deepcopy(spec)
        trim["mode"] = "trim"
        for part in trim["sections"]:
            part["speed"] = 1
        other = pace.propose(source, media, trim)
        path = folder/"trim"
        path.mkdir()
        pace.preview(source, media, other, path)
        save(path/"clock.json", other)
        clips["trim"] = "trim/voice.wav"
    else:
        clips["trim"] = "voice.wav" if spec["mode"] == "trim" else "source.wav"
    return dict(clips=clips, mode=spec["mode"], audition=clock["listen"],
                frames=clock["frames"], samples=clock["samples"])


def _reading(doc, active):
    keys(doc, "schema", "receipt", "reviewer", "role", "checks")
    require(doc["schema"] == "reading-v1" and doc["role"] in ("agent", "human"),
            "Unrecognized software reading")
    expected = read(active["framing"]/"result.json")["views"]
    frames = read(active["readback"]/"result.json")["frames"]
    require(type(doc["checks"]) is list and len(doc["checks"]) == len(frames) > 0,
            "Review every requested frame")
    for check, row in zip(doc["checks"], frames):
        keys(check, "file", "sha256", "seen", "result", "observation", "fields")
        label(check["observation"])
        view, n = row["view"], row["frame"]
        require(check["file"] == row["file"] and check["sha256"] == row["sha256"]
                and check["seen"] is True and check["result"] == "pass"
                and check["fields"] == expected[view]["frames"][n].get("fields"),
                f"Recheck {view} shot {row['shot']} frame {n}")
    return dict(software_reading=doc["role"], reviewer=doc["reviewer"], count=len(frames),
                device="unverified", listening="not_certified", enhanced=False)


def _approve(stage, doc, active):
    prior = REVIEWS[stage]
    require(doc["receipt"] == _receipt(active[prior]), "Stale or foreign review")
    label(doc["reviewer"])
    if stage == "reading":
        return _reading(doc, active)
    keys(doc, "schema", "stage", "receipt", "reviewer", "decision", "evidence")
    require(doc["schema"] == "review-v1" and doc["stage"] == prior
            and doc["decision"] == "approve", "Missing explicit approval")
    label(doc["evidence"])
    return dict(reviewed=prior, receipt=doc["receipt"], reviewer=doc["reviewer"])


def _revisions(before, after):
    changes = []
    for view in VIEWS:
        old = {row["id"]: row for row in before["views"][view]}
        new = {row["id"]: row for row in after["views"][view]}
        for name in sorted(old.keys() | new.keys()):
            if old.get(name) != new.get(name):
                row = new.get(name, old.get(name))
                changes.append(dict(view=view, shot=name, body=row["body"]))
    return changes


def _retain(previous, current, changes):
    # A single shot correction must not also change unrelated approved geometry.
    if len(changes) != 1:
        return
    change = changes[0]
    for view in VIEWS:
        old, new = previous["views"][view], current["views"][view]
        require(old["size"] == new["size"] and old["avoid"] == new["avoid"],
                f"{view} unrelated canvas change")
        for item in old["items"]:
            if (view, item["shot"]) != (change["view"], change["shot"]):
                require(item in new["items"], f"{view} unrelated shot {item['shot']} changed")


def _work(stage, source, media, active, doc, folder):
    if stage == "pace":
        return _preview(source, media, doc, folder)
    if stage in REVIEWS:
        approval = _approve(stage, doc, active)
        if stage in ("review", "reading"):
            return approval
    if stage == "cut":
        from hub_v2 import pace
        clock = read(active["pace"]/"clock.json")
        result = pace.cut(source, media, clock, folder)
        require(digest(folder/"voice.wav") == digest(active["pace"]/"voice.wav"),
                "Voice changed after audition")
        save(folder/"clock.json", clock)
        return result
    clock = read(active["cut"]/"clock.json")
    if stage == "story":
        from hub_v2 import story
        result = story.plan(source, media, clock, active["cut"], doc, folder)
        if "story" in active:
            changes = _revisions(read(active["story"]/"result.json"), result)
            save(folder/"changes.json", changes)
            if "framing" in active and len(changes) == 1:
                save(folder/"preserve.json", read(active["framing"]/"input.json")["document"])
        return result
    if stage == "framing":
        from hub_v2 import framing
        board = read(active["story"]/"result.json")
        prior = active["story"]/"preserve.json"
        if prior.exists() and "framing" not in active:
            _retain(read(prior), doc, read(active["story"]/"changes.json"))
        result = framing.budget(source, media, clock, board, doc)
        for view in VIEWS:
            for row in result["views"][view]["frames"]:
                require(bool(row["fields"]) == bool(row["data"]),
                        f"{view} frame {row['frame']} unbound readout")
        return result
    from hub_v2 import render
    budget = read(active["framing"]/"result.json")
    if stage == "render":
        return render.render(source, media, clock, active["cut"], budget, folder)
    return render.extract(clock, budget, active["render"], folder)


def execute(args, package):
    root = external(args.project)
    stage = args.action
    doc_path = regular(external(args.document)) if getattr(args, "document", None) else None
    if stage == "init":
        return _create(root, doc_path, args.authorized, package)
    if stage == "readback" and doc_path:
        stage = "reading"
    require(root.is_dir() and root.lstat().st_mode == stat.S_IFDIR | 0o700,
            "Unrecognized project. Open older projects with the original installation")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        history, active = _history(root, package)
        source, media = _source(active["init"])
        if stage == "status":
            return _summary(root, active)
        doc = read(doc_path) if doc_path else None
        if stage == "query":
            return intake.query(source, doc)
        require(ORDER[ORDER.index(stage)-1] in active, f"Missing current prerequisite for {stage}")
        if stage in REVIEWS:
            require(digest(doc_path) == args.approved and read(doc_path) == doc,
                    "Incorrect review digest")
        elif stage == "readback":
            require(not args.approved, "Missing observation file")
        stamp = digest(doc_path) if doc_path else None
        if stage in active and read(active[stage]/"input.json")["sha256"] == stamp:
            return dict(_summary(root, active), reused=str(active[stage]),
                        reused_receipt=_receipt(active[stage]))
        with TemporaryDirectory(dir=root.parent) as temp:
            folder = Path(temp)
            result = _work(stage, source, media, active, doc, folder)
            save(folder/"result.json", result)
            if doc_path:
                require(digest(doc_path) == stamp and fingerprint(read(doc_path)) == fingerprint(doc),
                        "Input changed during processing")
            save(folder/"input.json", {"sha256": stamp, "document": doc})
            require(_history(root, package)[0] == history and _source(active["init"])[0] == source,
                    "Dependencies changed during processing")
            _publish(root, folder, stage, history)
        return _summary(root, _history(root, package)[1])
    finally:
        os.close(fd)
