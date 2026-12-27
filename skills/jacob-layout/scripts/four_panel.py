"""Offline four-view rehearsal using synthetic art and the actual layout engines."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

import jacob_layout
import semantic_layout as semantic

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT.parent / "jacob-cover" / "styles" / "studio" / "font.ttf"
INK, TEAL, SAND = "#153348", "#087F77", "#FFE1A9"


def text(draw, pos, value, size, color=INK, anchor="lt"):
    draw.text(pos, value, font=ImageFont.truetype(str(FONT), size), fill=color, anchor=anchor)


def rect(box):
    return box["x"], box["y"], box["x"] + box["w"] - 1, box["y"] + box["h"] - 1


def illustration(draw, box):
    # The synthetic presenter stays entirely inside the real reserved window.
    x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
    art = Image.new("RGB", (400, 400), SAND)
    d = ImageDraw.Draw(art)
    d.ellipse((108, 50, 292, 222), fill=INK)
    d.ellipse((123, 77, 277, 253), fill="#EAA882")
    d.pieslice((97, 37, 262, 151), 8, 190, fill=INK)
    d.ellipse((151, 147, 163, 160), fill=INK)
    d.ellipse((236, 147, 248, 160), fill=INK)
    d.arc((165, 167, 236, 211), 20, 160, fill=INK, width=6)
    d.rounded_rectangle((60, 263, 340, 535), radius=97, fill=TEAL)
    size = min(w, h)
    draw.paste(art.resize((size, size), Image.Resampling.LANCZOS),
               (x + (w-size)//2, y + (h-size)//2))


def art(size, areas, presenter, nav, caption):
    frame = Image.new("RGB", size, "#F1F5F5")
    draw = ImageDraw.Draw(frame)
    if nav:
        x, y, w, h = (nav[k] for k in ("x", "y", "w", "h"))
        for i, color in enumerate((TEAL, "#76ABA9", "#BDD0D1")):
            a = x + i * w // 3
            draw.rounded_rectangle((a, y, a + w // 3 - 9, y + min(19, h - 1)), 6, color)
    for index, box in enumerate(areas):
        x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
        draw.rounded_rectangle(rect(box), 25, "white")
        if not index:
            text(draw, (x+26, y+31), "WEEK  01", 27, TEAL)
            text(draw, (x+26, y+88), "每周阅读", min(65, w//6), INK)
            bars = [0.35, 0.53, 0.42, 0.75, 0.48, 0.88, 0.68]
            step = (w-50)//7
            for i, scale in enumerate(bars):
                a = x + 26 + i*step
                base = y + h - 40
                draw.rounded_rectangle((a, base-int((h-228)*scale), a+step-13, base),
                                       radius=9, fill=TEAL if i==5 else "#A2D4CA")
        else:
            text(draw, (x+w//2, y+h//2), "周六阅读时间最长", min(42, h//3), TEAL, "mm")
    if presenter:
        illustration(frame, presenter)
    draw.rounded_rectangle(rect(caption), 18, INK)
    text(draw, (caption["x"]+caption["w"]//2, caption["y"]+caption["h"]//2),
         "比较同一周的阅读时间", min(42, caption["h"]//2), "white", "mm")
    return frame


def panels(mode):
    if mode not in ("fixed", "semantic"):
        raise ValueError("未知试排类型")
    for key, view in [("douyin","vertical"), ("xiaohongshu","xiaohongshu")]:
        if mode == "fixed":
            for variant in ("a","b"):
                p = jacob_layout.plan(key, variant, "preview")
                yield key, ("A" if variant=="a" else "A+B"), (p["canvas"]["w"],p["canvas"]["h"]), \
                    p["a"]["boxes"], p["b"], p["progress"], p["subtitle"]
        else:
            data = json.loads((ROOT/"examples/semantic/demo.json").read_text())
            style = json.loads((ROOT/"presets/style.json").read_text())
            settings = semantic.with_progress(style["layouts"][view],style["progress"])
            track = semantic.compile_track(data, data["scenes"], view, "preview", settings, data["presenter_size"])
            for cue in ("inspect", "point"):
                idx = next(i for i,s in enumerate(data["scenes"]) if s["mode"] == cue)
                scene = track["scenes"][idx]
                yield key,scene["mode"],tuple(map(int,track["canvas"].split("x"))),[scene["content"]], \
                    scene["presenter"],track["progress_bar"] if scene["show_nav"] else None,scene["subtitle"]


def render(out, mode):
    out = Path(out)
    if out.is_symlink() or out.exists() or out.resolve().is_relative_to(ROOT.parent.parent):
        raise ValueError("请选择工具包外尚不存在的输出目录")
    if not FONT.is_file():
        raise ValueError("请在完整工具包中运行，缺少 Studio 的开源字体")
    sheet = Image.new("RGB",(1240,2190),"#E3EBEB")
    draw = ImageDraw.Draw(sheet)
    text(draw,(63,45),"竖屏布局对照",52)
    text(draw,(65,123),"固定双区" if mode=="fixed" else "语义布局",35,TEAL)
    text(draw,(1174,128),"合成示例    仅供试排",29,INK,"rt")
    rows = []
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)
        for i,(key,label,size,boxes,presenter,nav,caption) in enumerate(panels(mode)):
            frame=art(size,boxes,presenter,nav,caption)
            name=f"{key}-{label}.png"
            frame.save(stage/name)
            left=64+576*(i%2)
            top=215 if i<2 else 1280
            ratio="9:16" if i<2 else "3:4"
            text(draw,(left,top),f"{ratio}    {label}",35,INK)
            sheet.paste(frame.resize((528,round(528*size[1]/size[0])),Image.Resampling.LANCZOS),(left,top+59))
            rows.append(dict(file=name,canvas=size,content=boxes,presenter=presenter,nav=nav,subtitle=caption))
        sheet.save(stage/"四格对照.png")
        (stage/"布局.json").write_text(json.dumps(dict(mode=mode,approval=False,synthetic=True,views=rows),
                                                   ensure_ascii=False,indent=2)+"\n")
        out.mkdir()
        for f in stage.iterdir():
            f.rename(out/f.name)
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--mode",choices=("fixed","semantic"),default="fixed")
    args=parser.parse_args()
    try:
        render(args.output,args.mode)
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
    print("已输出四格合成对照及画面坐标，真机效果待复核")
