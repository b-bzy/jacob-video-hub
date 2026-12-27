"""Build a portable pause comparison from one project, outside the project. Never sign off."""

import argparse
import base64
import hashlib
import json
import subprocess
import wave
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from check_plan import ERRORS, require
from project_review import real_text
from project_source import sha256, verified
from source_pauses import RATE, check_words, project, sample, seconds, validate
from workflow_checks import media
from workflow_dependencies import BASE, fingerprint
from workflow_project import load

TEMPLATE = BASE / "references" / "source-pauses.html"


def clip(media_file, track, first, end):
    """Preserve original mono/stereo levels. The browser gets a local PCM WAV."""
    require(0 <= first < end, "空复听窗口")
    channels = int(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                f"a:{track}",
                "-show_entries",
                "stream=channels",
                "-of",
                "csv=p=0",
                media_file,
            ],
            text=True,
        ).strip()
    )
    require(channels in (1, 2), "试听页只接单声道和双声道，请先核对人声分轨")
    seek = max(0, first // RATE - 1)
    offset = seek * RATE
    pcm = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-ss",
            str(seek),
            "-i",
            media_file,
            "-map",
            f"0:a:{track}",
            "-af",
            f"aresample={RATE}:first_pts=0,atrim=start_sample={first - offset}:end_sample={end - offset},asetpts=N/SR/TB",
            "-f",
            "s16le",
            "-",
        ]
    )
    require(
        len(pcm) == (end - first) * channels * 2,
        "录音短于窗口，重新核对原片、人声与正文",
    )
    stream = BytesIO()
    with wave.open(stream, "wb") as target:
        target.setparams((channels, 2, RATE, end - first, "NONE", "not compressed"))
        target.writeframes(pcm)
    payload = stream.getvalue()
    return {
        "span": [first, end],
        "seconds": [seconds(first), seconds(end)],
        "sha256": hashlib.sha256(payload).hexdigest(),
        "channels": channels,
        "data": base64.b64encode(payload).decode("ascii"),
    }


def ranges(points, limits):
    """Join nearby appearances but keep a repeated editorial occurrence distinct if separated."""
    low, high = limits
    out = []
    for a, b in sorted(points):
        start, stop = max(low, a - RATE), min(high, b + RATE)
        require(start < stop, "剪后复听窗口不在正文内")
        if out and start <= out[-1][1]:
            out[-1][1] = max(stop, out[-1][1])
        else:
            out.append([start, stop])
    return out


def body_ranges(item, fps, count):
    positions = [
        tuple(sample(Fraction(f) / fps) for f in appearance["body_frames"])
        for appearance in item["body"]
    ]
    for f in item["joins"]:
        p = sample(Fraction(f) / fps)
        positions.append((p, p))
    return ranges(positions, (0, sample(Fraction(count) / fps)))


def bind(root):
    files = ["正文.json", "project.json", "人声.wav"]
    if (root / "versions.lock").is_file():
        files.append("versions.lock")
    if (root / "口播导入.json").is_file():
        files.extend(["口播导入.json", "备查/粗剪请求.json"])
    hashes = {}
    for file in files:
        path = root / file
        require(
            path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(root),
            "复听输入缺失或不是本工程文件 " + file,
        )
        hashes[file] = sha256(path)
    return hashes


def prepare(root, title=None):
    before = bind(root)
    doc = load(root / "project.json")
    clock = load(root / "正文.json")
    fps = Fraction(str(clock["fps"]))
    count = clock["frames"]
    source = verified(root, doc, sha256)
    voice = root / "人声.wav"
    media(voice, fps, count, video=False)
    report = project(root, clock)
    check_words(report)
    if (root / "口播导入.json").exists():
        imported = load(root / "口播导入.json")
        require(
            before["人声.wav"] == imported["files"]["人声.wav"]
            and before["正文.json"] == imported["files"]["正文.json"],
            "人声或时间表已偏离导入口播，先在新工程完成同版对源",
        )
    tool = {
        t.name: sha256(t)
        for t in [
            TEMPLATE,
            Path(__file__),
            Path(__file__).with_name("source_pauses.py"),
        ]
    }
    label = doc["name"] if title is None else title
    require(isinstance(label, str) and label.strip(), "请填写复听标题")
    evidence = {
        "title": label,
        "schema": 1,
        "project": doc["id"],
        "inputs": before,
        "tool": tool,
        "report": report,
        "voices": {},
        "approval": False,
        "delivery": False,
        "golden": False,
    }
    rows = []
    for key, item in report["items"].items():
        a, b = item["source_samples"]
        source_window = ranges([(a, b)], report["window"])[0]
        pairs = body_ranges(item, fps, count)
        require(pairs, "无法从剪辑记录定位剪后窗口，请手工核对原片与正文")
        original = clip(source, doc["audio_track"], *source_window)
        after = [clip(voice, 0, *span) for span in pairs]

        def ref(entry):
            return {k: v for k, v in entry.items() if k != "data"}

        evidence["voices"][key] = {
            "original": ref(original),
            "after": [ref(aud) for aud in after],
        }
        rows.append({"key": key, "point": item, "original": original, "after": after})
    require(
        bind(root) == before and sha256(source) == report["source"],
        "制作时输入变化，请重新生成复听",
    )
    identity = fingerprint(evidence)
    payload = {
        "binding": identity,
        "project": doc["id"],
        "name": label,
        "fps": str(fps),
        "basis": report["words_basis"],
        "track": doc["audio_track"],
        "items": rows,
    }
    serialized = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    serialized = (
        serialized.replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    template = TEMPLATE.read_text()
    require(template.count("__PAUSE_INPUT__") == 1, "复听模板有误")
    page = template.replace("__PAUSE_INPUT__", serialized).encode("utf-8")
    evidence.update(binding=identity, html=hashlib.sha256(page).hexdigest())
    return evidence, page


def package(root, folder, verify=False, notes=None, title=None):
    require(not folder.is_symlink(), "复听包不能是链接")
    root = root.resolve(strict=True)
    folder = folder.resolve()
    require(
        not folder.is_relative_to(root) and not root.is_relative_to(folder),
        "请另存到工程外独立目录",
    )
    require(not notes or verify, "核对复听意见须先指定 --verify")
    if verify:
        require(
            folder.is_dir()
            and {f.name for f in folder.iterdir()} == {"index.html", "manifest.json"}
            and all(f.is_file() and not f.is_symlink() for f in folder.iterdir()),
            "复听包缺文件或出现额外文件",
        )
    else:
        require(not folder.exists(), "复听包已存在，另存或用 --verify")
    manifest, page = prepare(root, title)
    doc = (
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    if verify:
        require(
            (folder / "manifest.json").read_bytes() == doc
            and (folder / "index.html").read_bytes() == page,
            "复听文件、原片、人声、规则或时间表变化，按原版本复核",
        )
    else:
        folder.parent.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=folder.parent) as name:
            dest = Path(name) / "ready"
            dest.mkdir()
            (dest / "index.html").write_bytes(page)
            (dest / "manifest.json").write_bytes(doc)
            require(not folder.exists(), "输出目录已存在")
            dest.rename(folder)
    if notes:
        from module_io import load as strict_load

        feedback = strict_load(notes)
        require(
            feedback.get("binding") == manifest["binding"]
            and feedback.get("project") == manifest["project"]
            and feedback.get("approval") is False
            and feedback.get("golden") is False
            and feedback.get("delivery") is False
            and feedback.get("schema") == 1
            and type(feedback.get("schema")) is int,
            "意见须对应这份录音，不能包含审批",
        )
        validate(feedback, manifest["report"], real_text)
    return {
        "binding": manifest["binding"],
        "items": len(manifest["voices"]),
        "status": "复核字段齐，待核实听审者和内容"
        if notes
        else "已重建核对，待听"
        if verify
        else "待听",
        "approval": False,
        "delivery": False,
        "golden": False,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--verify", action="store_true")
    p.add_argument("--title", help="可选的本期复听标题，验证时使用同一标题")
    p.add_argument("--notes", type=Path)
    a = p.parse_args()
    try:
        print(
            json.dumps(
                package(a.project, a.folder, a.verify, a.notes, a.title),
                ensure_ascii=False,
            )
        )
    except ERRORS as error:
        p.exit(2, "退回 " + str(error) + "\n")
