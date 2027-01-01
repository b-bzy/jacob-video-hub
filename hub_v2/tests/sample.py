"""Generate original, disposable test patterns and timing documents for offline tests."""
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from hub_v2.common import VIEWS, digest, fingerprint, save


def fixture(root, local=False):
    root.mkdir()
    count = 160 if local else 115
    raw = root/"source.mov"
    pcm = (8500*np.sin(np.arange(count*1600)*2*np.pi*230/48000)).astype("<i2")
    if local:
        pcm[10*1600:20*1600] = 0
    (root/"tone.pcm").write_bytes(pcm.tobytes())
    args = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", "640x360", "-r", "30", "-i", "pipe:0", "-f", "s16le", "-ar", "48000",
            "-ac", "1", "-i", root/"tone.pcm", "-vf", "setsar=1", "-c:v", "libx264",
            "-crf", "0", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-n", raw]
    font = ImageFont.load_default(size=48)
    with subprocess.Popen(args, stdin=subprocess.PIPE) as process:
        for n in range(count):
            image = Image.new("RGB", (640, 360), (25, 36, 58))
            pen = ImageDraw.Draw(image)
            pen.rectangle((40, 116, 600, 244), fill=(245, 245, 240))
            pen.text((65, 148), "BOX   24 kg   MAX", font=font, fill="black")
            pen.rectangle((30+n*3, 273, 84+n*3, 320), fill=(250, 202, 36))
            pen.text((35, 23), f"{n:03d}", font=font, fill="white")
            process.stdin.write(image.tobytes())
        process.stdin.close()
        assert process.wait() == 0

    if local:
        points = [(0, 10, "opening", 1), (20, 129, "explanation", 1.09),
                  (129, 160, "operation", 1)]
        words = [(1, 9, "开场。"), (24, 68, "继续讲解"), (73, 125, "原理。"), (131, 154, "看结果。")]
        chapter, click, window = 129, 139, [129, 160]
        cuts = [[0, 10, 141], [0, 10, 110, 121, 141], [0, 10, 110, 141]]
    else:
        points = [(0, 43, "opening", 1), (83, 115, "explanation", 1), (43, 83, "operation", 1)]
        words = [(3, 42, "开场。"), (47, 79, "看结果。"), (85, 94, "先说"), (96, 111, "原理。")]
        chapter, click, window = 83, 62, [43, 115]
        cuts = [[0, 43, 115], [0, 43, 75, 95, 115], [0, 43, 75, 115]]

    asset_file = root/"screen.mp4"
    a, b = window
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", raw, "-an", "-vf",
                    f"trim=start_frame={a}:end_frame={b},setpts=PTS-STARTPTS",
                    "-c:v", "libx264", "-crf", "0", "-n", asset_file], check=True)
    area = [0, 0, 640, 360]
    asset = dict(id="recording", kind="screen", subject="weight", file=asset_file.name,
                 sha256=digest(asset_file), size=area[2:], frames=b-a, source_frames=window,
                 media_frames=[0, b-a], original=area, views=list(VIEWS),
                 purposes=["Read the label"], subjects=[dict(frames=[0, b-a], visible=["chart"])])
    grant = dict(schema="permit-v1", project="chart", scope="local-delivery", source_sha256=digest(raw),
                 asset=fingerprint(asset), reviewer="fixture creator", expires="2090-01-01T00:00:00Z",
                 provider="recording", handoff="Original test pattern generated in this directory")
    save(root/"permit.json", grant)
    asset["permit"] = dict(file="permit.json", sha256=digest(root/"permit.json"))
    event_box = [30+click*3, 270, 76, 60]
    data = dict(source_frames=[129 if local else 43, 160 if local else 83],
                region=[40, 116, 560, 128],
                fields=dict(object="BOX", value="24", unit="kg", constraint="MAX"))
    extra = [] if local else [dict(data, source_frames=[83, 115])]
    source = dict(data=[data, *extra], schema="source-v1", project="chart", file=raw.name, sha256=digest(raw),
                  frames=count, fps=30, size=area[2:], audio_track=0, audio_offset=0,
                  opening=[0, points[0][1]], assets=[asset],
                  words=[dict(text=t, samples=[x*1600, y*1600]) for x,y,t in words],
                  events=[dict(kind="click", id="tap", region=event_box, frames=[click, click+1]),
                          dict(kind="result", id="confirm", region=event_box, frames=[click+1, click+6])],
                  subjects=[dict(frames=[0, count], visible=["chart"])],
                  index=[dict(subject="weight", source_frames=[0, count], region=area)],
                  chapters=[dict(name="Start", frame=0), dict(name="Details", frame=chapter)])
    pace = dict(schema="pace-v1", mode="local" if local else "reorder",
                sections=[dict(id=str(i), source_frames=[x, y], purpose=p, speed=s,
                               reason="Preserve opening and demonstrate timing")
                          for i, (x, y, p, s) in enumerate(points)])
    story, framing = {}, {}
    for view, boundaries, size in zip(VIEWS, cuts, ([640, 360], [360, 640], [360, 480])):
        rows, items = [], []
        width = size[0]
        height = round(width*9/16)
        for i, (x,y) in enumerate(zip(boundaries, boundaries[1:])):
            name = f"{view[0].upper()}{i+1}"
            rows.append(dict(id=name, body=[x,y], purpose="Read the label" if i else "Opening",
                             asset="recording" if x >= (110 if local else 43) else "original"))
            item = dict(shot=name, crop=area, box=[0, (size[1]-height)//2, width, height],
                        regions=[[40, 116, 560, 128], [30, 270, 575, 60]], reason="Keep label and marker")
            if y > (110 if local else 43):
                item["fields"] = dict(object="BOX", value="24", unit="kg", constraint="MAX")
            items.append(item)
        story[view] = rows
        framing[view] = dict(size=size, avoid=[], items=items)
    save(root/"source.json", source)
    save(root/"pace.json", pace)
    save(root/"story.json", dict(schema="story-v1", views=story))
    save(root/"framing.json", dict(schema="framing-v1", views=framing))
    save(root/"query.json", dict(schema="query-v1", subject="weight", view="vertical",
                                 source_frames=window, purpose="Read the label", size=[360, 202]))


if __name__ == "__main__":
    fixture(Path(sys.argv[1]), local=len(sys.argv) > 2 and sys.argv[2] == "local")
