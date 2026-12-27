"""P0.5 contract slices. The only editable clock is 正文.json."""

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from check_plan import require

BASE = Path(__file__).resolve().parents[1]


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def lock():
    # Code fingerprints also work in an offline export. Commits locate the matching checkout.
    files = {
        str(p.relative_to(BASE)): hashlib.sha256(p.read_bytes()).hexdigest()
        for glob in (
            "SKILL.md",
            "docs/module-contract.md",
            "scripts/*.py",
            "references/*.md",
            "modules/*/scripts/**/*.py",
            "modules/*/schemas/*.json",
            "modules/*/manifest.json",
            "modules/*/examples/index.json",
            "modules/*/examples/*/review.json",
            "modules/*/examples/*/case.json",
            "modules/*/examples/*/input/shot.json",
            "references/*.html",
            "modules/*/SKILL.md",
            "modules/*/references/*.md",
            "modules/*/presets/*.json",
        )
        for p in BASE.glob(glob)
        if not p.name.startswith("test_")
    }
    try:
        # An embedded Hub package uses its own content fingerprint. The Hub commit
        # identifies a different checkout root and is not a Cut worktree.
        if not (BASE / ".git").exists():
            raise OSError("embedded or ZIP package")
        subprocess.check_call(
            [
                "git",
                "-C",
                BASE,
                "ls-files",
                "--error-unmatch",
                "--",
                "SKILL.md",
                "scripts/workflow.py",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if subprocess.check_output(
            [
                "git",
                "-C",
                BASE,
                "status",
                "--porcelain",
                "--untracked-files=normal",
                "--",
                ".",
            ],
            stderr=subprocess.DEVNULL,
        ):
            raise OSError("uncommitted skill")
        git = subprocess.check_output(
            ["git", "-C", BASE, "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        git = None
    return {
        "release": "candidate-governance",
        "commit": git,
        "content": fingerprint(files),
    }


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def appearance(root):
    style = read(root / "style.json")["broll"]
    # No audio gain or explanatory notes in the creative approval.
    values = {k: v for k, v in style.items() if k not in ("sound", "notes", "presenter_size")}
    refs = {}
    for name in ("font", "sample", "palette_file"):
        if name in values:
            p = (root / values[name]).resolve()
            require(
                p.is_relative_to(root.resolve())
                and p.is_file()
                and p.stat().st_size > 0,
                "缺本期外观资源 " + name,
            )
            refs[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return [values, refs]


def clock_parts(clock):
    return [
        clock["fps"],
        clock["frames"],
        [{k: v for k, v in e.items() if k != "reason"} for e in clock["edits"]],
    ]


def timeline_slice(clock):
    return [*clock_parts(clock), clock["words"]]


def progress_inputs(root, bar, clock):
    if bar.get("style") == "slim":
        return {"seed": None, "highlights": [], "assets": {}}
    seed_path = root / "正文.ip-seed"
    seed = clock.get("seed")
    if seed is None and seed_path.exists():
        seed = seed_path.read_text().strip()
    ident = bar["style"]
    family = BASE / "assets" / ("raccoon" if ident == "raccoon" else "boxing")
    files = []
    if ident != "line":
        files = [
            f
            for f in family.rglob("*")
            if f.is_file()
            and (
                f.suffix == ".json"
                or (
                    f.suffix in (".webp", ".png")
                    and (
                        ident == "raccoon"
                        or f.name.startswith(ident)
                        or f.name == "profiles.png"
                    )
                )
            )
        ]
    return {
        "seed": str(seed) if seed is not None else None,
        "highlights": clock.get("highlights", []),
        "assets": {
            str(f.relative_to(BASE)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(files)
        },
    }


def external_files(root, settings, digest):
    values = {}

    def visit(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("font", "sample", "palette_file", "file") and isinstance(
                    v, str
                ):
                    path = (root / v).resolve()
                    require(path.is_relative_to(root), "外部资源须复制到本期工程 " + v)
                    values[v] = digest(path)
                else:
                    visit(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                visit(v)

    visit(settings)
    return values


def audio_inputs(root, digest):
    # Track absolute start, cue windows and actual isolated sounds, never the overlay's pixels.
    events = []
    for row in read(root / "分镜.json"):
        if "text_card" in row:
            from text_cards import folder_for

            project = read(root / "project.json")
            folder = folder_for(
                root, row, digest(root / "人声.wav"), Fraction(project["fps"])
            )
            keys = folder / project["canvases"][0] / "keys.wav"
            require(
                keys.resolve().is_relative_to(root.resolve()) and keys.is_file(),
                "请在混音前运行 text-cards 生成本期轻键声",
            )
            events.append([row["id"], row["text_card"]["start"], digest(keys)])
        if row["pick"] == "hold":
            continue
        tracks = row.get("sounds", [])
        if not tracks and row["pick"] != "line_art":
            continue
        cues = [
            b[0]
            for o in row["options"]
            if o["type"] == row["pick"]
            for b in o.get("beats", [])
        ]
        parts = []
        for name in tracks:
            path = (root / name).resolve()
            require(path.is_relative_to(root), "音效路径越界")
            parts.append([name, digest(path)])
        events.append([row["id"], row["range"], cues, parts])
    return events
