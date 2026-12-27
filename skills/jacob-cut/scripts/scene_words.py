"""The same body cue check is used before locking and when laying out a scene."""

from fractions import Fraction
from check_plan import require
from spoken_quote import spoken, verify_quote
from workflow_dependencies import fingerprint


def evidence(clock, task):
    """A phrase may cue the scene. Only words actually on screen belong in its layout."""
    fps = Fraction(str(clock["fps"]))
    a, b = (round(Fraction(str(t)) * fps) for t in task["span"])
    touched = [
        i
        for i, (lo, hi, _) in enumerate(clock["words"])
        if round(Fraction(str(lo)) * fps) < b and round(Fraction(str(hi)) * fps) > a
    ]
    name = task["id"]
    entry = {"id": name, "frames": [a, b], "quoted": task["cue"]}
    require(0 <= a < b <= clock["frames"], name + " 帧段无效")
    if not touched:
        chapter = any(
            round(Fraction(str(c["start"])) * fps) == a
            and task["cue"] in (c["name"], c.get("short_name"))
            for c in clock["chapters"]
        )
        require(
            chapter or task.get("cue_type") == "silent",
            name + " 无镜内台词，核实章名或显式记录无声画面",
        )
        return entry | {
            "kind": "chapter" if chapter else "silent",
            "word_range": [],
            "actual": task["cue"],
        }
    require(task.get("cue_type") != "silent", name + " 本镜有口播，不可标无声")
    first, last = touched[0], touched[-1] + 1
    words = clock["words"][first:last]
    text = "".join(w[2] for w in words)
    checked = verify_quote(task, clock["words"], fps)
    if checked is None:
        raw = [spoken(w[2]) for w in words]
        cue = spoken(task["cue"])
        # Retain the author's short spoken trigger if its full word boundaries occur in this scene.
        joined = "".join(raw)
        bounds = {0}
        offset = 0
        for word in raw:
            offset += len(word)
            bounds.add(offset)
        require(
            cue
            and any(
                i + len(cue) in bounds and joined.startswith(cue, i) for i in bounds
            ),
            name + " 引用与本镜原话不符，检查帧段及词界",
        )
    return entry | {
        "kind": "spoken",
        "word_range": [first, last],
        "actual": text,
        "timing": fingerprint(words),
    }
