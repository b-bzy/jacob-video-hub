"""Continuous boxing footwork for the three Jacob portraits."""
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import secrets

from PIL import Image

CARD = Path(__file__).resolve().parents[1] / "assets" / "boxing"
CATALOG = CARD / "motions.json"
LIB = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.is_file() else {}
PEOPLE = tuple(LIB.get("styles", {}))
BASE = tuple(LIB.get("base", {}))


def work_seed(chapter_path, supplied=None):
    """One seed per timeline, shared even across parallel three-canvas invocations."""
    if supplied is not None:
        return str(supplied)
    path = chapter_path.with_suffix(".ip-seed")
    if not path.exists():
        # Publish an already complete file atomically without replacing another run.
        import os
        import tempfile
        with tempfile.NamedTemporaryFile(mode="w",dir=path.parent) as tmp:
            tmp.write(secrets.token_hex(12)+"\n")
            tmp.flush()
            try:
                os.link(tmp.name,path)
            except FileExistsError:
                pass
    seed=path.read_text(encoding="utf-8").strip()
    if not seed:
        raise ValueError("进度条种子文件为空，请指定 --seed")
    return seed


def choose_style(style, seed):
    return random.Random(str(seed)).choice(PEOPLE) if style=="auto" else style


def choreography(style, seed, chapters, duration, motion="auto", highlights=(), interactive=True):
    """Existing chapter overrides cannot bring retired clips back into the rail."""
    if style not in PEOPLE or motion not in ("auto","box"):
        raise ValueError("个人 IP 仅支持拳击步 box")
    return dict(style=style, seed=str(seed), motions=["box"]*len(chapters),
                events=[], interactive=False, skipped_highlights=list(highlights),
                fps=LIB["fps"], frames=LIB["frames"], period=LIB["frames"]/LIB["fps"])


def pose_at(plan, chapter, elapsed, time):
    # Independent from chapter boundaries to preserve the support-leg transfer.
    frame=math.floor(max(time,0)*plan["fps"]+1e-7)%plan["frames"]
    return "box",frame/plan["frames"]


@lru_cache(maxsize=6)
def _page(style,page,size):
    if style not in PEOPLE or not 0<=page<LIB['frames']//LIB['page']:
        raise ValueError("拳击步图集编号错误")
    path=CARD/'motions'/f'{style}-box-{page}.webp'
    with Image.open(path) as sheet:
        cols=LIB['columns']
        tile=sheet.width//cols
        if sheet.mode!="RGBA" or sheet.width!=tile*cols or sheet.height*cols!=tile*LIB["page"]:
            raise ValueError(f"动作图集尺寸错误 {path.name}")
        frames=[]
        for i in range(LIB['page']):
            x,y=i%cols*tile,i//cols*tile
            frame=sheet.crop((x,y,x+tile,y+tile)).resize((size,size),Image.Resampling.LANCZOS)
            frames.append(frame)
    return frames


def sprite_at(style,name,phase,size):
    if name!="box":
        raise ValueError("已停用该动作")
    page,index=divmod(min(LIB['frames']-1,max(0,int(phase*LIB['frames']+1e-7))),LIB['page'])
    return _page(style,page,size)[index]
