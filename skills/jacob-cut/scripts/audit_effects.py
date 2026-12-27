"""Check the actual premix against the matching voice in short windows. Listening remains required."""

import argparse
from fractions import Fraction
from pathlib import Path
import subprocess

import numpy as np

from check_plan import require
from shadow import sha
from workflow_project import load, save

RATE = 48000
HOP = RATE // 50
WINDOW = 2 * HOP


def decode(path):
    return np.frombuffer(
        subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                path,
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "f32le",
                "-",
            ]
        ),
        dtype="<f4",
    ).astype(float)


def level(x):
    return float(10 * np.log10(np.mean(x * x) + 1e-12))


def windows(speech, fx):
    require(len(speech) == len(fx) and len(speech) >= WINDOW, "音频样本未配对")
    rows = []
    for i in range(0, len(fx) - WINDOW + 1, HOP):
        add = level(fx[i : i + WINDOW])
        if add < -82:
            continue
        orig = level(speech[i : i + WINDOW])
        rows.append(
            dict(
                start=round(i / RATE, 3),
                voice_dbfs=round(orig, 2),
                fx_dbfs=round(add, 2),
                margin_db=round(orig - add, 2),
            )
        )
    active = [r for r in rows if r["voice_dbfs"] >= -54]
    active.sort(key=lambda r: r["margin_db"])
    return dict(
        window_ms=40,
        step_ms=20,
        active_windows=len(active),
        near_silent_windows=len(rows) - len(active),
        minimum=active[0] if active else None,
        caution=[r for r in active if r["margin_db"] < 12],
        fx_over_voice=sum(r["margin_db"] < 0 for r in active),
        measurements=rows,
        scope="同一零点的未校准混音减去人声。声轨缩为单声道，40 毫秒窗每 20 毫秒取一次。人声低于 −54 或新增效果低于 −82 dBFS 不作判断。差距低于 12 dB 为本试验复听提示。不能替代对成片听审。",
    )


def inspect(root):
    master = load(root / "runs.json")

    def run(name):
        return (
            root
            / ("broll" if name == "broll" else "candidate")
            / "runs"
            / Path(master[name]).name
        )

    d = run("mix")
    premix = d / "output/未校准.wav"
    voice = root / "speech.mp4"
    rec = load(d / "run.json")
    cfg = load(d / "request.json")
    require(
        cfg["mode"] == "mix"
        and cfg["track"] == 0
        and sha(d / "request.json") == rec["input"],
        "非本次混音请求或音轨",
    )
    require(
        rec["sources"]["source"] == sha(voice)
        and rec["artifacts"]["output/未校准.wav"] == sha(premix),
        "混音和底片版本不匹配",
    )
    v = decode(voice)
    mix = decode(premix)
    fps = Fraction(cfg["fps"])
    n = round(cfg["frames"] * RATE / fps)
    require(len(mix) == n and len(v) >= n, "声轨时长不足")
    speech = v[:n]
    fx = mix - speech
    expected = np.zeros(n)
    used = set()
    for event in cfg["events"]:
        name = event["file"]
        p = run("broll") / Path(name).name
        require(
            p.name in {"keys.wav", "paper.wav"}
            and p.name not in used
            and sha(p) == rec["sources"][name],
            "音效轨道身份不符",
        )
        used.add(p.name)
        clip = decode(p)
        start = round(event["start"] * RATE / fps)
        require(start >= 0 and start + len(clip) <= n, "音效越界")
        expected[start : start + len(clip)] += clip * 10 ** (event["gain_db"] / 20)
    require(
        used == {"keys.wav", "paper.wav"} and np.any(expected), "缺音效轨或纸声为空"
    )
    err = float(np.max(np.abs(fx - expected)))
    require(err < 0.00001, "实际加入的音效内容或时点不一致")
    return dict(
        windows(speech, fx),
        source=sha(voice),
        premix=sha(premix),
        run=d.name,
        effect_sample_error=round(err, 9),
        approval=False,
    )


def collect(root, out):
    require(not out.exists(), "请换用新报告路径")
    report = inspect(root)
    save(out, report)
    return {
        k: report[k]
        for k in ("run", "active_windows", "minimum", "fx_over_voice", "approval")
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    print(collect(a.root, a.out))
