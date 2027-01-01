"""Evaluate native detail and protected regions independently for each approved shot."""
from contextlib import closing
from fractions import Fraction

from PIL import Image, ImageChops, ImageStat

from hub_v2.common import VIEWS, digest, fingerprint, integer, interval, keys, label, require
from hub_v2.story import read_frames, selection

PREVIEWS = {"horizontal": [640, 360], "vertical": [360, 640], "xiaohongshu": [360, 480]}


def _rect(rect, size, at):
    require(type(rect) is list and len(rect) == 4 and all(type(n) is int for n in rect),
            f"{at} expected an integer rectangle")
    x, y, w, h = rect
    require(0 <= x < x+w <= size[0] and 0 <= y < y+h <= size[1], f"{at} out of bounds")
    return x, y, x+w, y+h


def _screen_rect(source, asset):
    require(asset.get("kind") == "screen", "Expected a screen recording for a source region")
    rect = _rect(asset["original"], source["size"], asset["id"])
    w, h = asset["original"][2:]
    sw, sh = asset["size"]
    # Compare the smaller image to the ideal fit. Half a pixel of rounding
    # in the embedded window is magnified when projected back to a large capture.
    require(2*abs(sw*h-sh*w) <= max(w, h, sw, sh), f"{asset['id']} stretched recording")
    return rect


def map_region(source, asset, rect):
    """Convert a protected native rectangle into a complete outward-rounded media box."""
    l, t, r, b = _rect(rect, source["size"], "source region")
    if asset is source or asset == source:
        return rect
    x, y, end, base = _screen_rect(source, asset)
    require(x <= l < r <= end and y <= t < b <= base, "Recording omits a protected source region")
    w, h = end-x, base-y
    sw, sh = asset["size"]
    left, top = (l-x)*sw//w, (t-y)*sh//h
    right, bottom = ((r-x)*sw+w-1)//w, ((b-y)*sh+h-1)//h
    return [left, top, right-left, bottom-top]


def _operations(source, src):
    events = source["events"]
    for click, result in zip(events[::2], events[1::2], strict=True):
        if click["frames"][0] <= src < result["frames"][1]:
            # Retain both ends of the interaction during a delayed response.
            if src < result["frames"][0]:
                yield click.get("region")
            if src >= click["frames"][1]:
                yield result.get("region")


def _data(source, src):
    return [i for i, row in enumerate(source.get("data", []))
            if row["source_frames"][0] <= src < row["source_frames"][1]]


def required_regions(source, src, asset):
    """An editor's extra region may supplement, but never replace, source evidence."""
    require(0 <= integer(src) < source["frames"], "Invalid source frame")
    if asset is not source and asset != source:
        a, b = interval(asset.get("source_frames"), source["frames"])
        require(a <= src < b, f"Frame {src} outside licensed recording")
    regions = []
    required = list(_operations(source, src))
    required.extend(source["data"][i]["region"] for i in _data(source, src))
    for rect in required:
        mapped = map_region(source, asset, rect)
        if mapped not in regions:
            regions.append(mapped)
    return regions


def _screen_match(raw, selected, at, *, flat_allowed=False):
    # A mean over the canvas can miss a moved pointer or a single changed digit.
    grid = tuple(map(min, raw.size, selected.size))
    first, second = (pic.resize(grid, Image.Resampling.LANCZOS) for pic in (raw, selected))
    a, b = first.convert("L"), second.convert("L")
    require(flat_allowed or min(ImageStat.Stat(pic).stddev[0] for pic in (a, b)) >= 5,
            f"{at} insufficient source detail")
    diff = ImageChops.difference(a, b)
    mean = ImageStat.Stat(diff).mean[0]
    fine = diff.resize(tuple(max(1, n//2) for n in grid), Image.Resampling.BOX).getextrema()[1]
    coarse = tuple(max(1, n//8) for n in grid)
    rgb = ImageChops.difference(*(pic.resize(coarse, Image.Resampling.BOX) for pic in (first, second)))
    peak = max(r for _, r in rgb.getextrema())
    require(mean <= 6 and fine <= 34 and peak <= 40, f"{at} source or frame mismatch")
    return mean, fine, peak


def verify_screen(source, media, asset):
    """Compare the entire authorized clip to the embedded source in presentation order."""
    name = asset["id"]
    require(asset["kind"] == "screen" and name in media and name != "original",
            "Expected an indexed screen recording")
    a, b = interval(asset["source_frames"], source["frames"])
    u, v = interval(asset["media_frames"], asset["frames"])
    require(b-a == v-u, f"{name} incorrect media interval")
    rect = _screen_rect(source, asset)
    worst = [0., 0, 0]
    with closing(read_frames(media["original"], source["size"], range(a, b))) as original, \
            closing(read_frames(media[name], asset["size"], range(u, v))) as candidate:
        for n, raw, selected in zip(range(a, b), original, candidate, strict=True):
            flat = any(_operations(source, n)) and not _data(source, n)
            metrics = _screen_match(raw.crop(rect), selected, f"{name} source {n} media {u+n-a}",
                                    flat_allowed=flat)
            worst = list(map(max, worst, metrics))
    require(digest(media[name]) == asset["sha256"] and digest(media["original"]) == source["sha256"],
            f"{name} media changed during comparison")
    return dict(frames=b-a, source_frames=[a,b], media_frames=[u,v],
                max_mae=round(worst[0], 4), max_luma=worst[1], max_rgb=worst[2])


def _shape(value):
    return (type(value) is list and len(value) == 2 and
            all(type(d) is int and 0 < d <= 3840 for d in value))


def _geometry(view, config, shot, asset, item, pose, at, regions, data_boxes):
    canvas, preview = config["size"], PREVIEWS[view]
    crop, box, scales = pose["crop"], pose["box"], item.get("scales", [])
    x, y, right, bottom = _rect(crop, asset["size"], at)
    _rect(box, canvas, at)
    w, h = crop[2:]
    require(type(scales) is list and all(_shape(s) for s in scales), f"{at} invalid intermediate size")
    for sw, sh in [*scales, box[2:]]:
        require(abs(sw*h-sh*w) <= max(w, h), f"{at} aspect distortion")
    if not shot["body"][0]:
        fit = min(Fraction(c, d) for c, d in zip(canvas, (w,h)))
        require(crop == [0, 0, *asset["size"]] and not scales and not item.get("motion")
                and all(abs(box[i+2]-fit*crop[i+2]) <= 1 and
                        abs(2*box[i]+box[i+2]-canvas[i]) <= 2 for i in (0,1)),
                f"{at} opening must be complete and centered")
    # Intermediate enlargement cannot recover information lost to an earlier reduction.
    effective = list(map(min, zip(crop[2:], *scales)))
    scale = [n/d for n, d in zip(box[2:], effective)]
    projected = []
    for region in regions:
        l, t, r, b = _rect(region, asset["size"], at)
        require(x <= l < r <= right and y <= t < b <= bottom, f"{at} region clipped by crop")
        # Round outer edges away from the content before checking reserved areas.
        left = box[0] + (l-x)*box[2]//w
        top = box[1] + (t-y)*box[3]//h
        end = box[0] + ((r-x)*box[2]+w-1)//w
        base = box[1] + ((b-y)*box[3]+h-1)//h
        for ax, ay, aw, ah in config["avoid"]:
            require(end <= ax or base <= ay or ax+aw <= left or ay+ah <= top, f"{at} region obstructed")
        dimensions = [min(region[i+2]*effective[i]/crop[i+2],
                          region[i+2]*box[i+2]*preview[i]/(crop[i+2]*canvas[i])) for i in (0,1)]
        require(dimensions[0] >= 4 and dimensions[1] >= (8 if region in data_boxes else 4),
                f"{at} too few pixels at reading size")
        projected.append(dict(box=[left, top, end-left, base-top], reading_pixels=dimensions))
    return dict(crop=crop, box=box, scales=scales, effective_pixels=effective, scale=scale,
                regions=regions, projected=projected)


def _trace(view, config, shot, item, source, clock):
    a, b = shot["body"]
    at = f"{view} {shot['id']} frame {a}"
    required = {"shot", "crop", "box", "regions", "reason"}
    require(type(item) is dict and required <= item.keys() <= required | {"scales", "motion", "fields"}
            and item["shot"] == shot["id"] and type(item["regions"]) is list and item["regions"],
            f"{at} missing or mismatched shot geometry")
    label(item["reason"])
    if "fields" in item:
        keys(item["fields"], "object", "value", "unit", "constraint")
        for field in item["fields"].values():
            label(field)
    asset, numbers, visible = selection(source, clock, view, shot)
    require(asset["sha256"] == shot["asset_sha256"], f"{at} material changed")
    motion = item.get("motion", [])
    require(type(motion) is list, f"{at} expected keyframe array")
    poses = {a: item}
    for pose in motion:
        keys(pose, "frame", "crop", "box")
        require(next(reversed(poses)) < integer(pose["frame"]) < b, f"{at} invalid motion interval")
        poses[pose["frame"]] = pose
    rows = []
    times = clock["source_frames"][a:b]
    has_data = any(_data(source, src) for src in times)
    pose = item
    for frame, number in enumerate(numbers, a):
        pose = poses.get(frame, pose)
        at = f"{view} {shot['id']} frame {frame}"
        src = times[frame-a]
        data = _data(source, src)
        data_boxes = []
        fields = item.get("fields") if data or not has_data else None
        for index in data:
            record = source["data"][index]
            require(fields == record["fields"], f"{at} missing or changed source data")
            data_boxes.append(map_region(source, asset, record["region"]))
        protected = required_regions(source, src, asset)
        regions = item["regions"] + [region for region in protected if region not in item["regions"]]
        if fields and not data:
            data_boxes = item["regions"]
        geometry = _geometry(view, config, shot, asset, item, pose, at, regions, data_boxes)
        rows.append(dict(frame=frame, source_frame=src, media_frame=number, data=data,
                         fields=fields, data_boxes=data_boxes, operation=any(_operations(source, src)),
                         asset=shot["asset"], shot=shot["id"], visible=visible[frame-a], **geometry))
    peak = max(rows, key=lambda row: max(row["scale"]))
    small = min(rows, key=lambda row: min(p["reading_pixels"][1] for p in row["projected"]))
    for row in rows:
        row.update(max_frame=peak["frame"], smallest_frame=small["frame"])
    stats = dict(shot=shot["id"], reason=item["reason"], max_frame=peak["frame"],
                 max_scale=max(peak["scale"]), smallest_frame=small["frame"], frames=b-a,
                 inspect_enlargement=max(peak["scale"]) > 1)
    return rows, stats


def _sharp(region, at, *, flat_allowed=False):
    """Reject featureless or diffuse detail. Human legibility is checked separately."""
    gray = region.convert("L")
    w, h = gray.size
    lo, hi = gray.getextrema()
    if flat_allowed and hi-lo <= 12:
        return None

    def gradient(span):
        return max(ImageChops.difference(gray.crop((dx, dy, w, h)),
                                         gray.crop((0, 0, w-dx, h-dy))).getextrema()[1]
                   for dx, dy in ((span, 0), (0, span)))
    edge = gradient(1)
    require(edge >= 18 and edge >= .42*gradient(3), f"{at} blurred or blank critical region")
    return edge


def _inspect(source, media, views):
    # Each selected frame is decoded once across views, even across reordered shots.
    library = {a["id"]: a for a in source["assets"]}
    library["original"] = source
    requests = {}
    for view, output in views.items():
        for frame in output["frames"]:
            targets = requests.setdefault(frame["asset"], {}).setdefault(frame["media_frame"], {})
            for r in frame["regions"]:
                allow_flat = (frame["source_frame"] < source["opening"][1] or frame["operation"])
                allow_flat = allow_flat and r not in frame["data_boxes"]
                region = tuple(r)
                if region not in targets or not allow_flat:
                    targets[region] = (f"{view} {frame['shot']} frame {frame['frame']}", allow_flat)
    reports = {}
    for key, requested in requests.items():
        asset, numbers = library[key], sorted(requested)
        report = dict(frames=len(numbers), min_edge=None, flat_regions=0)
        if key != "original" and asset["kind"] == "screen":
            report["alignment"] = verify_screen(source, media, asset)
        with closing(read_frames(media[key], asset["size"], numbers)) as pictures:
            for n, image in zip(numbers, pictures, strict=True):
                for (x,y,w,h), (at, allow_flat) in requested[n].items():
                    edge = _sharp(image.crop((x,y,x+w,y+h)), at, flat_allowed=allow_flat)
                    if edge is None:
                        report["flat_regions"] += 1
                    elif report["min_edge"] is None or edge < report["min_edge"]:
                        report["min_edge"] = edge
        require(digest(media[key]) == asset["sha256"], f"{key} material changed during inspection")
        reports[key] = report
    return reports


def budget(source, media, clock, story, spec):
    keys(spec, "schema", "views")
    require(spec["schema"] == "framing-v1" and story["clock_sha256"] == fingerprint(clock)
            and story["source_sha256"] == fingerprint(source), "Stale story or unsupported framing")
    keys(spec["views"], *VIEWS)
    views = {}
    for view in VIEWS:
        config = spec["views"][view]
        keys(config, "size", "avoid", "items")
        size, preview = config["size"], PREVIEWS[view]
        require(_shape(size) and all(n >= p and n%2 == 0 for n,p in zip(size, preview))
                and size[0]*preview[1] == size[1]*preview[0], f"{view} invalid canvas")
        require(type(config["avoid"]) is list, f"{view} expected reserved areas")
        for rect in config["avoid"]:
            _rect(rect, size, view)
        items, shots = config["items"], story["views"][view]
        require(type(items) is list and len(items) == len(shots), f"{view} needs geometry per shot")
        frames, stats = [], []
        for item, shot in zip(items, shots, strict=True):
            rows, summary = _trace(view, config, shot, item, source, clock)
            frames.extend(rows)
            stats.append(summary)
        require([r["frame"] for r in frames] == list(range(clock["frames"])), f"{view} missing frames")
        views[view] = dict(size=size, frames=frames, shots=stats, preview=preview, avoid=config["avoid"])
    return dict(schema="budget-v1", story_sha256=fingerprint(story), views=views,
                materials=_inspect(source, media, views), reading="pending")
