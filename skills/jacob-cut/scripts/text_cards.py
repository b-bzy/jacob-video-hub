"""Build the approved text panels and track their picture and sound separately."""

import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from check_plan import require
from workflow_dependencies import BASE, fingerprint
from workflow_project import load, save

RENDERER = BASE / "modules/jacob-broll/scripts/run.py"


def folder_for(root, row, voice_hash, fps):
    key = fingerprint([row["id"], row["text_card"], voice_hash, str(fps)])[:20]
    folder = root / "手写白板" / key
    require(
        not folder.parent.is_symlink() and not folder.is_symlink(), "白板目录不能是链接"
    )
    return folder


def cards(root, project, spec, rows, fps, digest):
    for task, row in zip(spec["segments"], rows):
        if "text_card" not in row:
            continue
        card = row["text_card"]
        require(
            isinstance(card, dict) and isinstance(card.get("sizes"), dict),
            "请按画幅填写 text_card.sizes",
        )
        first, last = [round(Fraction(str(t)) * fps) for t in task["span"]]
        start, duration = card.get("start"), card.get("frames")
        require(
            type(start) is int
            and type(duration) is int
            and duration > 0
            and first <= start < start + duration <= last,
            "白板入出点超出镜头 " + row["id"],
        )
        require(set(project["canvases"]) == set(card["sizes"]), "各版须有文字板尺寸")
        require(
            set(card)
            <= {
                "header",
                "lines",
                "frames",
                "start",
                "sizes",
                "line_starts",
                "style",
                "char_frames",
                "mark",
                "underline",
                "key_db",
                "paper",
            },
            "请检查文字板字段",
        )
        common = {k: v for k, v in card.items() if k not in ("sizes", "start")}
        yield (
            row,
            folder_for(root, row, digest(root / "人声.wav"), fps),
            {
                view: dict(common, fps=str(fps), size=card["sizes"][view])
                for view in project["canvases"]
            },
        )


def verify_files(root, project, spec, rows, fps, digest):
    files = []
    for row, folder, variants in cards(root, project, spec, rows, fps, digest):
        record = folder / "tracks.json"
        require(
            record.is_file(), "缺少 " + row["id"] + " 的手写轨，请先运行 text-cards"
        )
        manifest = load(record)
        require(
            manifest["voice"] == digest(root / "人声.wav")
            and manifest["variants"] == variants,
            "本期文字板或口播已变更，请重做文字板",
        )
        files.append(str(record.relative_to(root)))
        hashes = manifest["sha256"]
        for view in variants:
            for name in ("overlay.mov", "keys.wav", "events.json"):
                path = folder / view / name
                require(
                    path.resolve().is_relative_to(root.resolve())
                    and digest(path) == hashes[f"{view}/{name}"],
                    "文字白板输出与审听版本不一致 " + str(path),
                )
                files.append(str(path.relative_to(root)))
    return files


def generate(flow, fonts):
    root = flow.root
    stages = flow.status()["stages"]
    for name in ("approval", "audio"):
        require(
            stages.get(name, {}).get("status") == "passed", "先核实本版分镜确认与人声"
        )
    spec, rows = load(root / "任务.json"), load(root / "分镜.json")
    fps = Fraction(flow.project["fps"])
    result = []
    for row, folder, variants in cards(
        root, flow.project, spec, rows, fps, flow.digest
    ):
        voice = root / "人声.wav"
        start = row["text_card"]["start"]
        if not folder.exists():
            folder.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
                out = Path(tmp)
                hashes = {}
                for view, request in variants.items():
                    path = out / (view + ".json")
                    save(path, request)
                    cmd = [
                        sys.executable,
                        "-B",
                        RENDERER,
                        "handwriting",
                        path,
                        out / view,
                        "--voice",
                        voice,
                        "--voice-start",
                        str(Fraction(start, 1) / fps),
                    ]
                    if fonts:
                        cmd += ["--fonts", fonts]
                    done = subprocess.run(
                        cmd, text=True, capture_output=True, check=False
                    )
                    require(done.returncode == 0, done.stderr)
                    for name in ("overlay.mov", "keys.wav", "events.json"):
                        hashes[f"{view}/{name}"] = flow.digest(out / view / name)
                require(
                    len({hashes[f"{view}/keys.wav"] for view in variants}) == 1,
                    "不同画幅的键声事件与起点须一致",
                )
                save(
                    out / "tracks.json",
                    {
                        "id": row["id"],
                        "start": start,
                        "variants": variants,
                        "voice": flow.digest(voice),
                        "sha256": hashes,
                    },
                )
                out.rename(folder)
        result.append(
            {
                "id": row["id"],
                "start": start,
                "folder": str(folder),
                "overlays": {
                    view: str(folder / view / "overlay.mov") for view in variants
                },
                "keys": str(folder / flow.project["canvases"][0] / "keys.wav"),
            }
        )
    verify_files(root, flow.project, spec, rows, fps, flow.digest)
    return result


def mix_cards(flow, panels, events_path):
    """Build one common mix from clean speech and exactly one keyboard stem per shot."""
    root = flow.root
    require(panels, "当前分镜没有 text_card")
    extra = load(events_path) if events_path else []
    require(isinstance(extra, list), "其他音效请传 jacob-audio 的 events 数组")
    events = [{"file": p["keys"], "start": p["start"], "gain_db": 0} for p in panels]
    request = {
        "schema": 1,
        "mode": "mix",
        "source": str(root / "人声.wav"),
        "track": 0,
        "fps": str(flow.project["fps"]),
        "frames": load(root / "正文.json")["frames"],
        "events": events + extra,
    }
    home = root / "手写白板"
    mixer = BASE / "modules/jacob-audio/scripts/run.py"
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        spec = Path(tmp) / "request.json"
        save(spec, request)
        out = Path(tmp) / "out"
        result = subprocess.run(
            [sys.executable, "-B", mixer, "run", spec, out],
            text=True,
            capture_output=True,
            check=False,
        )
        require(result.returncode == 0, result.stderr or result.stdout)
        sha = flow.digest(out / "混音.wav")
        folder = home / ("混音-" + sha)
        require(not folder.is_symlink(), "混音目录不能是链接")
        if not folder.exists():
            out.rename(folder)
    target = root / "混音.wav"
    if not target.exists() and not target.is_symlink():
        with target.open("xb") as dest, (folder / "混音.wav").open("rb") as src:
            shutil.copyfileobj(src, dest)
    active = not target.is_symlink() and target.is_file() and flow.digest(target) == sha
    return {
        "cards": panels,
        "mix": str(folder / "混音.wav"),
        "active": active,
        "note": "请复听本次混音" if active else "保留原混音，复听后再选用本次输出",
    }


def verify_mix(root, project, rows, fps, digest):
    """Bind the master WAV to the actual voice and approved, frame-aligned sound events."""
    expected = []
    for row in rows:
        if "text_card" not in row:
            continue
        panel = folder_for(root, row, digest(root / "人声.wav"), fps)
        keys = panel / project["canvases"][0] / "keys.wav"
        expected.append((digest(keys), row["text_card"]["start"], 0))
    if not expected:
        return []
    sha = digest(root / "混音.wav")
    folder = root / "手写白板" / ("混音-" + sha)
    require(
        folder.is_dir() and not folder.is_symlink(),
        "请用 text-cards --mix 合并键声，核对当前混音",
    )
    files = [folder / "record.json", folder / "request.json"]
    record, request = map(load, files)
    require(
        request["mode"] == "mix"
        and record["outputs"]["混音.wav"] == sha
        and record["request"] == digest(files[1])
        and record["sources"]["source"]["sha256"] == digest(root / "人声.wav")
        and Fraction(request["fps"]) == fps
        and record["status"] == "awaiting_listen",
        "混音与本期人声或执行记录不符",
    )
    actual = [
        (
            record["sources"][f"events[{i}].file"]["sha256"],
            event["start"],
            event["gain_db"],
        )
        for i, event in enumerate(request["events"])
    ]
    for sound, start, gain in expected:
        matches = [item for item in actual if item[:2] == (sound, start)]
        require(
            matches == [(sound, start, gain)], "手写键声漏加、叠加或时点和音量发生变化"
        )
    return [str(p.relative_to(root)) for p in files]
