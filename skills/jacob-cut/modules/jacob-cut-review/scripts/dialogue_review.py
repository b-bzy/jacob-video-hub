"""逐窗复听原声或交付版。候选只定位风险，删留由实际听辨决定。"""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

import numpy as np

RATE = 48000
HOP = RATE // 100
WINDOW = 20 * RATE
CONTEXT = RATE
SCHEMA = 2


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, payload):
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def read_words(path, offset, duration):
    source = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(source, dict):
        rows = source.get("words")
        if rows is None:
            rows = [w for seg in source["segments"] for w in seg["words"]]
    else:
        rows = source
    words = []
    for row in rows:
        if isinstance(row, dict):
            a, b, word = row["start"], row["end"], row["word"]
        else:
            a, b, word = row
        a, b = float(a) + offset, float(b) + offset
        if not (
            math.isfinite(a)
            and math.isfinite(b)
            and 0 <= a <= b <= duration + 0.2
            and a < duration
        ):
            raise ValueError(f"词表时间无效或超出所选音轨：{word!r}，请核对版本和偏移")
        if not isinstance(word, str) or not word.strip():
            raise ValueError("词表含空词")
        words.append((a, min(duration, b), word.strip()))
    if not words:
        raise ValueError("未取得词级转写。仅听审音轨时省略 --words")
    return sorted(words, key=lambda w: w[0])


def restarts(words):
    """Locate corrections without turning estimated character positions into edits."""
    chars, owners = [], []
    for i, (a, b, word) in enumerate(words):
        if i and a - words[i - 1][1] > 0.95:
            chars.append("。")
            owners.append(i)
        for c in word:
            chars.append(c)
            owners.append(i)
    raw = "".join(chars)
    for segment in re.finditer(r"[\u3400-\u9fff，、, \t…-]+", raw):
        pos = [segment.start() + i for i, c in enumerate(segment[0]) if c.isalnum()]
        s = "".join(raw[k] for k in pos)
        used = 0
        for i in range(1, len(s)):
            if i < used:
                continue
            boundary = pos[i] != pos[i - 1] + 1 or (
                owners[pos[i]] != owners[pos[i - 1]]
                and words[owners[pos[i]]][0] - words[owners[pos[i - 1]]][1] >= 0.055
            )
            for size in range(min(i, len(s) - i, 9), 0, -1):
                first, second = s[i - size : i], s[i : i + size]
                expanded = s[i : i + size + 1]
                same = first == second and (
                    size >= 2 or boundary or first in "我这那想说"
                )
                inserted = len(expanded) == size + 1 and any(
                    expanded[:k] + expanded[k + 1 :] == first for k in range(1, size)
                )
                tail = s[i + size : i + size + 2]
                correction = (
                    size >= 2
                    and first[:-1] == second[:-1]
                    and first[-1] != second[-1]
                    and (boundary or size >= 3 or tail in ("一下", "一点", "一个"))
                )
                if not (same or inserted or correction):
                    continue
                # A word can span both takes. The full phrase must be heard before splitting it.
                stop = i + size + int(inserted)
                left, right = owners[pos[i - size]], owners[pos[stop - 1]]
                if words[right][1] - words[left][0] > 7:
                    continue
                prefix = s[max(0, i - size - 1) : i - size]
                suffix = (
                    "的"
                    if inserted and s[stop : stop + 1] == "的"
                    else tail
                    if correction and not inserted and tail in ("一下", "一点", "一个")
                    else ""
                )
                keep = prefix + s[i:stop] + suffix
                yield (
                    words[left][0],
                    words[right][1],
                    "疑似重复起句" if same else "疑似口误重启",
                    f"复听「{prefix}〔{first}〕{s[i:stop]}{suffix}」，若属改口可接「{keep}」。先核对强调、否定和指代",
                )
                used = stop
                break


def waveform_hints(audio, db, duration):
    """Look inside phrases as well as gaps. Use the loudest channel, never L+R."""
    active = db >= max(-58.0, min(-32.0, float(np.percentile(db, 90)) - 22))

    def spans(mask):
        return np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)

    def cue(i, j, name):
        return {
            "start": int(i) / 100,
            "end": min(int(j) / 100, duration),
            "kind": name,
            "context": "只定位，核对前后发音和实际操作",
        }

    for i, j in spans(~active):
        if i and j < len(active) and j - i <= 3:
            active[i:j] = True
    islands = spans(active)
    for i, j in spans(~active):
        if i and j < len(active) and j - i > 30:
            yield cue(i, j, "停顿或操作等待")
    for idx, (i, j) in enumerate(islands):
        if j - i > 90:
            continue
        left = i - islands[idx - 1, 1] if idx else i
        right = (islands[idx + 1, 0] if idx + 1 < len(islands) else len(db)) - j
        x = np.asarray(audio[i * HOP : j * HOP], dtype=np.float32)
        if len(x) < 2:
            continue
        channel = x[:, int(np.argmax((x * x).sum(axis=0)))]
        crest = float(np.max(np.abs(channel))) / (
            float(np.sqrt(np.mean(channel * channel))) + 0.01
        )
        zero = np.mean(np.signbit(channel[:-1]) != np.signbit(channel[1:]))
        if j - i <= 7 and crest > 3.5 and max(left, right) >= 6:
            yield cue(i, j, "键鼠或口腔瞬态")
        elif j - i >= 6 and zero > 0.058 and min(left, right) >= 4:
            yield cue(i, j, "吸气或擦音")
        elif 6 <= j - i <= 64 and min(left, right) >= 5 and zero < 0.05:
            yield cue(i, j, "词内独立短声")


def combine_hints(primary, extra):
    """Do not merge dissimilar sounds into an unreviewable multi-second interval."""
    items = list(primary)
    for h in extra:
        if any(
            t["start"] <= h["start"] + 0.02
            and t["end"] >= h["end"] - 0.02
            and t["end"] - t["start"] <= 0.65
            and "孤立短声" in t["kind"]
            and h["kind"] == "词内独立短声"
            for t in primary
        ):
            continue
        items.append(h)
    return sorted(items, key=lambda t: (t["start"], t["end"]))


def suggest(words, db, duration):
    """10 ms 分窗；宽松定位词缝、邻词起音及异常长短词，避免 ASR 把插话吞进词内。"""
    threshold = max(-55.0, min(-36.0, float(np.percentile(db, 90)) - 20))
    active = db >= threshold
    hints = []

    def add(start, stop, kind, context=""):
        hints.append(
            {
                "start": round(start, 7),
                "end": round(min(stop, duration), 7),
                "kind": kind,
                "context": context,
            }
        )

    def voiced(start, stop):
        return np.count_nonzero(active[round(start * 100) : round(stop * 100)]) >= 6

    # Short isolated sounds are a useful fallback even when no word map is available.
    indices = np.flatnonzero(active)
    if len(indices):
        for group in np.split(indices, np.flatnonzero(np.diff(indices) > 10) + 1):
            if len(group) >= 6 and group[-1] - group[0] < 45:
                add(float(group[0]) / 100, float(group[-1] + 1) / 100, "孤立短声")
    previous = 0.0
    last = ""
    letters, times = [], []
    for index, (start, end, word) in enumerate(words):
        previous_char = last[-1:] if start - previous < 0.12 else ""
        next_row = words[index + 1] if index + 1 < len(words) else None
        following = next_row[2][:1] if next_row and next_row[0] - end < 0.12 else ""
        token = re.sub(r"[^\w]", "", word)
        if (
            re.search(r"[嗯呃唔啊诶呐嘛]", token)
            or (
                "额" in token
                and re.search(
                    r"(?<![金余份配总限名定数全小巨差超高低满付交易销收款等退顶头])额(?![外头度定满角数前上手])",
                    previous_char.replace("额", " ")
                    + token
                    + following.replace("额", " "),
                )
            )
            or token in ("呣", "呜")
        ):
            add(start, end, "疑似语气音", word)
        # For wider gaps the transcript may shift the next onset onto the filler.
        # For normal short breaths, exclude the next word from the energy test.
        probe_end = start + 0.18 if start - previous >= 0.4 else start - 0.03
        if start - previous >= 0.22 and voiced(previous + 0.05, probe_end):
            add(previous, probe_end, "词缝或相邻起音有声", f"{last}｜{word}")
        if end - start >= 0.55 and 0 < len(token) <= 4 and voiced(start, end):
            add(start, end, "短词占时偏长", word)
        if token:
            letters.append(token)
            times.extend([(start, end)] * len(token))
        previous = max(previous, end)
        last = word
    if words and duration - previous >= 0.22 and voiced(previous + 0.05, duration):
        add(previous, duration, "词表末尾仍有声", last)
    text = "".join(letters)
    # Immediately repeated words, a short restart, or a repeat with one extra syllable.
    han = r"[\u4e00-\u9fff]"
    repeats = rf"({han}{{2,8}})\1|({han}{{2,6}}){han}{{1,3}}\2|({han})({han})\3{han}\4"
    for match in re.finditer(repeats, text):
        a, b = times[match.start()][0], times[match.end() - 1][1]
        if b - a <= 4:
            add(a, b, "疑似重复或重启", match.group())
    for a, b, kind, context in restarts(words):
        add(a, b, kind, context)
    merged = []
    for item in sorted(hints, key=lambda h: h["start"]):
        if (
            merged
            and item["start"] <= merged[-1]["end"]
            and max(merged[-1]["end"], item["end"]) - merged[-1]["start"] <= 3.5
        ):
            prev = merged[-1]
            prev["end"] = max(prev["end"], item["end"])
            if item["kind"] not in prev["kind"]:
                prev["kind"] += "、" + item["kind"]
            if item["context"]:
                prev["context"] = " / ".join(
                    filter(None, [prev["context"], item["context"]])
                )
        else:
            merged.append(item)
    return merged


def decode(media, track, pcm):
    selector = f"a:{track}"
    info = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            selector,
            "-show_entries",
            "stream=channels",
            "-of",
            "json",
            media,
        ]
    )
    streams = json.loads(info)["streams"]
    if len(streams) != 1:
        raise ValueError("所选人声音轨不存在")
    channels = streams[0]["channels"]
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-copyts",
            "-start_at_zero",
            "-i",
            media,
            "-map",
            "0:" + selector,
            "-af",
            f"aresample={RATE}:first_pts=0",
            "-f",
            "s16le",
            "-",
        ],
        stdout=pcm,
        check=True,
    )
    samples = pcm.tell() // (channels * 2)
    if samples == 0:
        raise ValueError("音轨为空")
    x = np.memmap(pcm, dtype="<i2", mode="r", shape=(samples, channels))
    levels = []
    for first in range(0, samples, WINDOW):
        block = x[first : first + WINDOW].astype("float32") / 32768
        block = np.pad(block, ((0, -len(block) % HOP), (0, 0)))
        # Check all channels before choosing the loudest; stereo phase may cancel in a downmix.
        powers = (block.reshape(-1, HOP, channels) ** 2).mean(axis=1).max(axis=1)
        levels.append(10 * np.log10(powers + 1e-12))
    db = np.concatenate(levels)
    if db.max() < -85:
        raise ValueError("所选音轨近乎全静音，核对 --track")
    return x, db


def review_form(index, fingerprint):
    windows = {}
    for row in index["windows"]:
        hints = {item["id"]: {"decision": "", "note": ""} for item in row["candidates"]}
        windows[row["id"]] = {
            "heard": False,
            "fixes": [],
            "result": "",
            "note": "",
            "candidates": hints,
        }
    return {"index_sha256": fingerprint, "reviewer": "", "windows": windows}


def window_at(i, samples):
    first, end = i * WINDOW, min((i + 1) * WINDOW, samples)
    a, b = max(0, first - CONTEXT), min(end + CONTEXT, samples)
    return {
        "id": f"{i + 1:04}",
        "core": [first / RATE, end / RATE],
        "listen": [a / RATE, b / RATE],
    }


def scan_media(
    media, directory, stage, track=0, *, words=None, offset=0.0, index_only=False
):
    if stage not in ("source", "rough", "final") or type(track) is not int or track < 0:
        raise ValueError("阶段或音轨无效")
    out = Path(directory)
    media = Path(media).resolve()
    word_path = Path(words).resolve() if words else None
    if out.exists() or out.is_symlink():
        raise ValueError("目标已存在，保留既有听审记录，请另建目录")
    if not math.isfinite(offset) or (offset and not word_path):
        raise ValueError("--offset 单位为秒，须与 --words 一起使用")
    out.parent.mkdir(parents=True, exist_ok=True)
    identity = {
        "schema": SCHEMA,
        "stage": stage,
        "track": track,
        "offset": offset,
        "media_sha256": digest(media),
        # Only package-owned words move together with the holding directory.
        "words_path": (
            os.path.relpath(word_path, out.resolve())
            if word_path
            and out.parent.name == "听审"
            and word_path.parent == out.resolve().parent.parent
            else str(word_path)
            if word_path
            else None
        ),
        "words_sha256": digest(word_path) if word_path else None,
    }
    with TemporaryDirectory(dir=out.parent) as tmpdir, TemporaryFile() as pcm:
        tmp = Path(tmpdir)
        audio, db = decode(media, track, pcm)
        duration = len(audio) / RATE
        words = read_words(word_path, offset, duration) if word_path else []
        hints = combine_hints(
            suggest(words, db, duration), waveform_hints(audio, db, duration)
        )
        windows = []
        for i in range(math.ceil(len(audio) / WINDOW)):
            row = window_at(i, len(audio))
            row["candidates"] = []
            if not index_only:
                a, b = (round(t * RATE) for t in row["listen"])
                name = row["id"] + ".wav"
                with wave.open(str(tmp / name), "wb") as f:
                    f.setparams((audio.shape[1], 2, RATE, 0, "NONE", ""))
                    f.writeframes(audio[a:b].tobytes())
                row.update(file=name, sha256=digest(tmp / name))
            windows.append(row)
        for i, item in enumerate(hints, 1):
            position = min(len(windows) - 1, int(item["start"] * RATE // WINDOW))
            windows[position]["candidates"].append(dict(id=f"C{i:04}", **item))
            # Cross-window cues remain one decision, with a visible continuation at
            # every affected window. Do not duplicate the edit or the candidate ID.
            while (
                position + 1 < len(windows)
                and windows[position]["core"][1] < item["end"]
            ):
                position += 1
                windows[position].setdefault("continued", []).append(
                    {
                        "id": f"C{i:04}",
                        "start": item["start"],
                        "end": item["end"],
                        "kind": item["kind"],
                    }
                )
        if identity["media_sha256"] != digest(media) or (
            word_path and identity["words_sha256"] != digest(word_path)
        ):
            raise ValueError("扫描期间输入已变更，请重新扫描")
        index = dict(
            identity,
            seconds=duration,
            index_only=index_only,
            candidate_count=len(hints),
            windows=windows,
        )
        save(tmp / "index.json", index)
        save(tmp / "review.json", review_form(index, digest(tmp / "index.json")))
        tmp.rename(out)
    return index


def has_note(value):
    return (
        isinstance(value, str)
        and any(c.isalpha() for c in value)
        and not re.search(
            r"未(?:完整|全片|实际)?(?:复听|听过|听完|听审)|没(?:有)?听|待[听审核补]|稍后|尚未|pending|not[ _-]?heard|todo",
            value,
            re.IGNORECASE,
        )
        and value.strip().casefold()
        not in {
            "",
            "待定",
            "待听",
            "待复核",
            "待复听",
            "待核",
            "未听",
            "未复听",
            "待修",
            "待返工",
            "无",
            "通过",
            "ok",
            "todo",
            "pass",
            "pending",
            "fix",
            "...",
            "已听",
            "已复听",
            "没有问题",
            "正常",
            "已完成",
        }
    )


def check_review(media, directory, stage, track=0, *, words=None, offset=None):
    """核对当前文件与逐窗记录，在项目总控中复用相同的检查。"""
    try:
        return _check(Path(media), Path(directory), stage, track, words, offset)
    except (
        TypeError,
        KeyError,
        IndexError,
        OSError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise ValueError(f"听审记录缺失或无效：{exc}") from exc


def _check(media, folder, stage, track, words, offset):
    path = folder / "index.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    review = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    if (index["schema"], index["stage"], index["track"]) != (SCHEMA, stage, track):
        raise ValueError("音轨、阶段或听审格式不匹配")
    if review["index_sha256"] != digest(path) or index["media_sha256"] != digest(media):
        raise ValueError("听审记录与媒体或索引版本不匹配，请重新扫描并复听")
    if offset is not None and not math.isclose(
        index["offset"], offset, abs_tol=1 / RATE
    ):
        raise ValueError("词表时间偏移已变化")
    word_path = (
        Path(words)
        if words is not None
        else (folder / index["words_path"] if index["words_path"] else None)
    )
    if word_path and digest(Path(word_path)) != index["words_sha256"]:
        raise ValueError("词表已变化，请重新扫描并复听")
    samples = round(index["seconds"] * RATE)
    if samples <= 0 or len(index["windows"]) != math.ceil(samples / WINDOW):
        raise ValueError("听审窗口未覆盖完整音频")
    decisions = review["windows"]
    if (
        not has_note(review["reviewer"])
        or not index["windows"]
        or set(decisions) != {row["id"] for row in index["windows"]}
    ):
        raise ValueError("缺少听审人或完整窗口记录")
    pending = []
    heard_notes = set()
    allowed = {"keep", "cut"} if stage == "source" else {"keep"}
    hint_count = 0
    for i, row in enumerate(index["windows"]):
        key = row["id"]
        if window_at(i, samples) != {k: row[k] for k in ("id", "core", "listen")}:
            raise ValueError(f"第 {key} 窗存在断档、重叠或定位变化")
        if not index["index_only"]:
            path = folder / (key + ".wav")
            if (
                row["file"] != path.name
                or path.is_symlink()
                or digest(path) != row["sha256"]
            ):
                raise ValueError(f"试听文件 {key} 已变化")
        for cue in row["candidates"]:
            hint_count += 1
            if (
                cue["id"] != f"C{hint_count:04}"
                or not row["core"][0] <= cue["start"] < row["core"][1]
                or not cue["start"] <= cue["end"] <= index["seconds"] + 0.001
            ):
                raise ValueError(f"第 {key} 窗的候选定位无效")
        result = decisions[key]
        if (
            result["heard"] is not True
            or result["result"] != "pass"
            or not has_note(result["note"])
            or result.get("fixes", []) != []
            or result["note"].strip() in heard_notes
        ):
            pending.append(key)
        elif isinstance(result["note"], str):
            heard_notes.add(result["note"].strip())
        candidates = result["candidates"]
        if set(candidates) != {c["id"] for c in row["candidates"]}:
            raise ValueError(f"第 {key} 窗候选缺失或多余")
        for cid, item in candidates.items():
            if item["decision"] not in allowed or not has_note(item["note"]):
                pending.append(f"{key}/{cid}")
    if hint_count != index["candidate_count"]:
        raise ValueError("候选总数与索引不符")
    if pending:
        raise ValueError("未复听或尚需返工：" + "、".join(pending))
    # Regenerate the schedule from the actual media. An edited index and a fresh hash
    # must not be sufficient to waive empty windows or drop candidates.
    with TemporaryDirectory() as tmp:
        again = scan_media(
            media,
            Path(tmp) / "check",
            stage,
            track,
            words=word_path,
            offset=index["offset"],
            index_only=index["index_only"],
        )
        if any(
            again.get(key) != index.get(key)
            for key in set(index) | set(again)
            if key != "words_path"
        ):
            raise ValueError("实片重扫不一致，核对整段时长、音频和候选清单")
    return index


def read_fixes(media, directory, stage, track=0, *, words=None, offset=0.0):
    """Only act on explicitly heard fixes. Never infer an edit from a detector hint."""
    folder = Path(directory)
    index_path = folder / "index.json"
    ref = json.loads(index_path.read_text(encoding="utf-8"))
    record = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    if not isinstance(record, dict) or not isinstance(record.get("windows"), dict):
        raise TypeError("听审表无效")
    if not all(isinstance(w, dict) for w in record["windows"].values()):
        raise TypeError("无效窗口")
    if not any(w.get("fixes") for w in record["windows"].values()):
        return []
    if (
        record.get("index_sha256") != digest(index_path)
        or not has_note(record.get("reviewer"))
        or not math.isclose(ref["offset"], offset, abs_tol=1 / RATE)
    ):
        raise ValueError("返工记录无听审人或版本、时间偏移不匹配")
    with TemporaryDirectory() as tmp:
        probe = scan_media(
            media,
            Path(tmp) / "check",
            stage,
            track,
            words=words,
            offset=ref["offset"],
            index_only=ref["index_only"],
        )
        if any(
            probe.get(k) != ref.get(k)
            for k in set(ref) | set(probe)
            if k != "words_path"
        ):
            raise ValueError("返工依据与当前录音、词表或区间不同")
    found = []
    for w in ref["windows"]:
        key = w["id"]
        row = record["windows"].get(key)
        if not isinstance(row, dict):
            raise TypeError("返工缺听审窗口 " + key)
        if "file" in w and digest(folder / w["file"]) != w["sha256"]:
            raise ValueError("试听文件已变更")
        fixes = row.get("fixes", [])
        if not fixes:
            if (
                row.get("heard") is not True
                or row.get("result") != "pass"
                or not has_note(row.get("note"))
            ):
                raise ValueError("返工前须全片复听，仍缺窗口 " + key)
            continue
        if (
            row["heard"] is not True
            or row["result"] != "fix"
            or type(fixes) is not list
            or not has_note(row["note"])
        ):
            raise ValueError("返工位置缺实听记录或未标记 fix " + key)
        for f in fixes:
            if (
                not isinstance(f, dict)
                or not all(
                    type(f.get(k)) in (int, float) and math.isfinite(f[k])
                    for k in ("in", "out")
                )
                or not w["core"][0] <= f["in"] < w["core"][1]
                or not f["in"] < f["out"] <= w["listen"][1]
            ):
                raise ValueError("返工时间超出实听窗口 " + key)
            found.append(f)
    return found


def listening_files(media, folder, stage, track, *, words=None, offset=0.0):
    """Portable module outputs contain listening windows but no generated judgments."""
    report = scan_media(media, folder, stage, track, words=words, offset=offset)
    return {
        "stage": stage,
        "media_sha256": report["media_sha256"],
        "windows": len(report["windows"]),
        "candidates": report["candidate_count"],
        "index_sha256": digest(folder / "index.json"),
        "status": "awaiting_listen",
    }


def protect_source_words(words, edits, offset=0.0):
    """Check full coverage, in source samples, even if body ASR omitted the required word."""
    if not words:
        return
    obj = json.loads(Path(words).read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        return
    rows = obj.get("words")
    if rows is None:
        rows = [w for seg in obj.get("segments", []) for w in seg["words"]]
    required = obj.get("required_words", [])
    dropped = obj.get("removed", [])
    missing = [item["index"] for item in dropped]
    if any(
        type(i) is not int or not 0 <= i < len(rows) for i in required + missing
    ) or len(set(required + missing)) != len(required) + len(missing):
        raise ValueError("原片必留词、删词序号重叠或越界")
    spans = sorted((round(e["in"] * RATE), round(e["out"] * RATE)) for e in edits)
    for i in required + missing:
        row = rows[i]
        u, v, term = (
            (row["start"], row["end"], row["word"]) if isinstance(row, dict) else row
        )
        left, right = round((u + offset) * RATE), round((v + offset) * RATE)
        if right <= left or left < 0:
            raise ValueError(f"原声词界 {i} 无效")
        if i in required:
            cursor = left
            for a, b in spans:
                if a <= cursor:
                    cursor = max(b, cursor)
                if cursor >= right:
                    break
            if cursor < right:
                raise ValueError(
                    f"原片必留词 {i}「{term}」被剪掉或切掉首尾，恢复原声再核"
                )
        else:
            item = dropped[missing.index(i)]
            if (
                term != item.get("word")
                or not str(item.get("reason", "")).strip()
                or any(a < right and b > left for a, b in spans)
            ):
                raise ValueError(f"原片删词 {i}「{term}」与实际保留表不一致")


def require_source_edits(index, folder, edits, words=None):
    """For a confirmed source cut, verify the removal is actually reflected in the EDL."""
    protect_source_words(words, edits, index["offset"])
    review = json.loads((Path(folder) / "review.json").read_text(encoding="utf-8"))
    for w in index["windows"]:
        records = review["windows"][w["id"]]["candidates"]
        for cue in w["candidates"]:
            item = records[cue["id"]]
            if item["decision"] != "cut":
                continue
            a, b = item.get("cut", [cue["start"], cue["end"]])
            if (
                type(a) not in (float, int)
                or type(b) not in (float, int)
                or not 0 <= a < b <= index["seconds"]
                or min(cue["end"], b) <= max(cue["start"], a)
            ):
                raise ValueError(cue["id"] + " 标记的删段与原声时点不对应")
            kept = sum(max(0, min(b, e["out"]) - max(a, e["in"])) for e in edits)
            if kept > 1 / RATE:
                raise ValueError(
                    cue["id"] + " 已标删除但原声仍保留，请给出实际删除区间 cut 或返工"
                )


def scan(args):
    index = scan_media(
        args.media,
        args.directory,
        args.stage,
        args.track,
        words=args.words,
        offset=args.offset,
        index_only=args.index_only,
    )
    windows = index["windows"]
    count = sum(len(row["candidates"]) for row in windows)
    print(
        f"待听审 {args.stage}，{index['seconds']:.3f} 秒，{len(windows)} 窗，{count} 个候选。"
        f"请听完全部窗口再填 {args.directory / 'review.json'}"
    )


def check(args):
    index = check_review(
        args.media,
        args.directory,
        args.stage,
        args.track,
        words=args.words,
        offset=args.offset,
    )
    print(
        f"{args.stage} 听审记录完整，覆盖 {len(index['windows'])} 窗。"
        "核对记录与输入一致性，实际听辨由记录人负责。"
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(required=True)
    for command in (scan, check):
        p = sub.add_parser(command.__name__)
        p.add_argument("media", type=Path)
        p.add_argument("directory", type=Path)
        p.add_argument("--track", type=int, default=0, help="人声音轨，从 0 开始")
        p.add_argument("--stage", choices=["source", "rough", "final"], required=True)
        p.add_argument("--words", type=Path, help="正文.json 或带词级时间戳的转写 JSON")
        p.add_argument(
            "--offset",
            type=float,
            default=0 if command is scan else None,
            help="词表相对于媒体的时间偏移，秒",
        )
        if command is scan:
            p.add_argument(
                "--index-only",
                action="store_true",
                help="只写索引和审核表，按 listen 从媒体原位复听",
            )
        p.set_defaults(command=command)
    args = cli.parse_args()
    if args.track < 0:
        cli.error("人声音轨序号须为非负整数")
    try:
        args.command(args)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        subprocess.CalledProcessError,
    ) as exc:
        cli.exit(2, "退回：" + str(exc) + "\n")


if __name__ == "__main__":
    main()
