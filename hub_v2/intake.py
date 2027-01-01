"""Local, explicitly approved media. No search outside the delivered index."""
from datetime import datetime, timezone
from fractions import Fraction
import json
import subprocess

from hub_v2.common import (VIEWS, digest, fingerprint, integer, interval, keys, label,
                           local, read, require)


def _probe(path, info, voice):
    def probe(*options):
        result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                                 "-f", "mov", *options, "-of", "json", path],
                                capture_output=True, check=True)
        require(not result.stderr, "Damaged input")
        return json.loads(result.stdout)

    streams = probe("-show_streams")["streams"]
    pictures = [row for row in streams if row["codec_type"] == "video"]
    require(len(pictures) == 1, "Expected one video track")
    video = pictures[0]
    sar = video.get("sample_aspect_ratio")
    inferred = sar is None and video["codec_name"] == "h264"
    width, height = video["width"], video["height"]
    display = video.get("display_aspect_ratio")
    require((inferred or sar == "1:1") and
            (display is None or Fraction(display.replace(":", "/")) == Fraction(width, height)),
            "Unsupported non-square or ambiguous pixel aspect ratio")
    require([width, height] == info["size"]
            and Fraction(video["avg_frame_rate"]) == 30
            and not video.get("disposition", {}).get("attached_pic")
            and not any(row.get("rotation") for row in video.get("side_data_list", [])),
            "Check size, rotation, pixel aspect and frame rate")
    pts = probe("-select_streams", "v:0", "-show_frames", "-show_entries", "frame=pts")["frames"]
    tick = Fraction(video["time_base"])
    start = int(video["start_pts"])
    require(len(pts) == info["frames"] and all((frame["pts"]-start)*tick*30 == n
            for n, frame in enumerate(pts)), "Frame count or non-uniform video timestamps")
    if voice:
        audio = [s for s in streams if s["codec_type"] == "audio"]
        require(0 <= integer(info["audio_track"]) < len(audio), "Missing selected voice track")
        track = audio[info["audio_track"]]
        offset = int(track["start_pts"])*Fraction(track["time_base"]) - start*tick
        require(track["sample_rate"] == "48000" and track["channels"] == 1 and offset >= 0 and
                offset*48000 == integer(info["audio_offset"]), "Voice offset or rate mismatch")
    return {"size": info["size"], "frames": len(pts), "fps": 30, "sha256": info["sha256"],
            "pixel_aspect": "assumed-square-h264" if inferred else "1:1"}


def _box(rect, size):
    require(type(rect) is list and len(rect) == 4, "Expected pixel rectangle")
    x, y, w, h = map(integer, rect)
    require(0 <= x < x+w <= size[0] and 0 <= y < y+h <= size[1], "Outside source")


def _timing(source):
    frames = integer(source["frames"])
    require(source["schema"] == "source-v1" and integer(source["fps"]) == 30
            and interval(source["opening"], frames)[0] == 0, "Invalid source clock or opening")
    label(source["project"])
    require(type(source["words"]) is list and source["words"], "Missing transcript")
    last = 0
    for word in source["words"]:
        keys(word, "text", "samples")
        label(word["text"])
        a, b = interval(word["samples"], frames*1600)
        require(a >= last, "Overlapping transcript")
        last = b
    chapters = source["chapters"]
    require(type(chapters) is list and chapters and chapters[0]["frame"] == 0,
            "First chapter must start at zero")
    last = -1
    for row in chapters:
        keys(row, "name", "frame")
        label(row["name"])
        require(last < integer(row["frame"]) < frames, "Invalid chapter")
        last = row["frame"]
    events = source["events"]
    require(type(events) is list and len(events) % 2 == 0, "Expected click/result pairs")
    last = 0
    ids = set()
    for n, event in enumerate(events):
        keys(event, "kind", "id", "frames", "region")
        _box(event["region"], source["size"])
        a, b = interval(event["frames"], frames)
        require(label(event["id"]) not in ids and a >= last
                and event["kind"] == ("click", "result")[n % 2], "Invalid operation sequence")
        if n % 2:
            require((events[n-1]["frames"][0] < source["opening"][1]) ==
                    (b <= source["opening"][1]), "Opening cuts through an operation")
        last = b
        ids.add(event["id"])


def _permit(base, source, asset):
    keys(asset["permit"], "file", "sha256")
    path = local(base, asset["permit"]["file"])
    require(digest(path) == asset["permit"]["sha256"], "Permit bytes changed")
    grant = read(path)
    keys(grant, "schema", "scope", "project", "source_sha256", "asset", "reviewer",
         "expires", "provider", "handoff")
    label(grant["reviewer"])
    label(grant["handoff"])
    expiry = datetime.fromisoformat(grant["expires"])
    require(expiry.tzinfo and expiry > datetime.now(timezone.utc), "Expired authorization")
    require(grant["schema"] == "permit-v1" and grant["scope"] == "local-delivery"
            and grant["project"] == source["project"] and grant["source_sha256"] == source["sha256"]
            and grant["provider"] == {"screen": "recording", "visual": "lemo-opuscar"}[asset["kind"]]
            and grant["asset"] == fingerprint({k: v for k, v in asset.items() if k != "permit"}),
            "Authorization does not match project, material, view or interval")


def _subjects(item):
    require(isinstance(item.get("subjects"), list), "Missing visible subject declaration")
    cursor = 0
    for span in item["subjects"]:
        keys(span, "frames", "visible")
        a, b = interval(span["frames"], item["frames"])
        names = span["visible"]
        require(a == cursor and isinstance(names, list) and 1 <= len(names) <= 2
                and len({label(n) for n in names}) == len(names),
                f"Check visible subjects at media frame {cursor}")
        cursor = b
    require(cursor == item["frames"], "Missing subject audit")


def load(base, source, authorized, *, inspect=False):
    optional = {"index", "subjects"}
    keys({k: v for k, v in source.items() if k not in optional}, "schema", "project", "file",
         "sha256", "frames", "fps", "size", "audio_track", "audio_offset", "opening", "words",
         "events", "chapters", "assets", "data")
    _timing(source)
    require(type(source["data"]) is list, "Declare the data intervals")
    last = 0
    for entry in source["data"]:
        keys(entry, "source_frames", "region", "fields")
        a, b = interval(entry["source_frames"], source["frames"])
        require(a >= last, "Overlapping data intervals")
        last = b
        _box(entry["region"], source["size"])
        keys(entry["fields"], "object", "value", "unit", "constraint")
        for field in entry["fields"].values():
            label(field)
    require(isinstance(source["assets"], list) and (not source["assets"] or authorized),
            "Supply the authorized source document digest with external media")
    media, reports = {}, {}
    for row in source.get("index", []):
        keys(row, "subject", "source_frames", "region")
        label(row["subject"])
        interval(row["source_frames"], source["frames"])
        _box(row["region"], source["size"])
    for item in [source, *source["assets"]]:
        original = item is source
        key = "original" if original else label(item["id"])
        require(key not in media, "Duplicate asset ID")
        _subjects(item)
        if not original:
            keys({k: v for k, v in item.items() if k != "subjects"}, "id", "kind", "file",
                 "sha256", "size", "frames", "source_frames", "media_frames", "original",
                 "views", "permit", "subject", "purposes")
            purposes = item["purposes"]
            require(isinstance(purposes, list) and purposes and
                    len({label(p) for p in purposes}) == len(purposes), "Invalid approved purposes")
            label(item["subject"])
            views = item["views"]
            require(type(views) is list and views and len(set(views)) == len(views)
                    and set(views) <= set(VIEWS), "Unlicensed view")
            a, b = interval(item["source_frames"], source["frames"])
            c, d = interval(item["media_frames"], integer(item["frames"]))
            require(b-a == d-c, "Mismatched licensed duration")
            if item["kind"] == "screen":
                _box(item["original"], source["size"])
            else:
                require(item["kind"] == "visual" and item["original"] is None, "Unknown provider")
            _permit(base, source, item)
        require(len(item["size"]) == 2 and all(integer(n) > 0 for n in item["size"]),
                "Expected positive pixel size")
        path = local(base, item["file"])
        require(path.suffix.lower() in (".mov", ".mp4") and digest(path) == item["sha256"],
                "Missing or changed media")
        media[key] = path
        if inspect:
            reports[key] = _probe(path, item, original)
            if item.get("kind") == "screen":
                from hub_v2.framing import verify_screen
                reports[key]["alignment"] = verify_screen(source, media, item)
    return media, reports


def query(source, request):
    keys(request, "schema", "subject", "view", "source_frames", "purpose", "size")
    require(request["schema"] == "query-v1" and request["view"] in VIEWS, "Invalid query")
    label(request["subject"])
    label(request["purpose"])
    require(len(request["size"]) == 2 and all(integer(n) > 0 for n in request["size"]),
            "Invalid display size")
    a, b = interval(request["source_frames"], source["frames"])
    result = dict(index=fingerprint(source), request=request, original=[], library=[], excluded=[])
    for pool, rows in (("original", source.get("index", [])), ("library", source["assets"])):
        for row in rows:
            start, end = row["source_frames"]
            reason = []
            if row["subject"] != request["subject"]:
                reason.append("subject")
            if not start <= a < b <= end:
                reason.append("window")
            if request["view"] not in row.get("views", VIEWS):
                reason.append("view")
            if pool == "library" and request["purpose"] not in row["purposes"]:
                reason.append("purpose")
            if reason:
                result["excluded"].append(dict(pool=pool, id=row.get("id"), reasons=reason))
            else:
                size = row["size"] if pool == "library" else row["region"][2:]
                result[pool].append(dict(item=row, pixels=size,
                                         sha256=row.get("sha256", source["sha256"]),
                                         scale=[n/s for n, s in zip(request["size"], size)]))
    return result
