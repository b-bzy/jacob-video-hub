"""Time-based allFDE pet clips. The progress line remains on the edit clock."""
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from PIL import Image

PET_CARD = Path(__file__).resolve().parents[1] / "assets" / "raccoon"


def plan_pet(starts, duration):
    # Reserve both sides of a cut; short chapters must still have a crawl.
    bounds = starts + [duration]
    events = []
    for i,at in enumerate(starts[1:],1):
        action = "roll" if i%2 else "blink"
        half = min(.82 if action == "roll" else .96,
                   .32*(at-bounds[i-1]), .32*(bounds[i+1]-at))
        if half >= .32:
            events.append(dict(name=action,start=at-half,end=at+half,marker=i))
    end_length = min(3.1,.55*(duration-starts[-1]))
    end_at = duration-end_length
    asleep = end_at+min(1.05,.40*end_length)
    events.extend([dict(name="lie", start=end_at,end=asleep,marker=len(starts)),
                   dict(name="sleep",start=asleep,end=duration,marker=len(starts))])
    windows = [[a,b] for a,b in zip(bounds,bounds[1:])]
    for event in events:
        if event["name"] in ("blink","lie"):
            i = event["marker"]
            windows[i-1][1] = event["start"]
            if i < len(starts):
                windows[i][0] = event["end"]
    return dict(style="raccoon",bounds=bounds,windows=windows,motions=["crawl"]*len(starts),events=events,
                skipped_highlights=[],interactive=True)


def pet_pose(plan, time, period):
    """Return action, global tile index, and optional stationary marker number."""
    for event in plan["events"]:
        if time < event["start"]:
            break
        name = event["name"]
        if time >= event["end"] and name != "sleep":
            continue
        u = (time-event["start"])/(event["end"]-event["start"])
        marker = event["marker"]
        if name == "roll":
            # Rise into the roll, then lower the front paws again.
            sequence = (8,9,10,16,17,18,19,20,21,22,23,10,9,8)
            marker = None
        elif name == "blink":
            sequence = (8,9,10,11,12,12,13,13,14,14,15,15,12,11,10,9,8)
        elif name == "lie":
            sequence = (8,9,10,24,25,26,27,27)
        else:
            # Slow, closed-eye breathing. Never wrap back to a walking frame.
            return name,28+int((time-event["start"])*4/1.65)%4,marker
        return name, sequence[min(len(sequence)-1,int(u*len(sequence)))], marker
    return "crawl",int(max(0,time)*8/period)%8,None


def pet_position(plan, time):
    """Move only during the active part of each chapter, easing into a stop."""
    bounds=plan["bounds"]
    n=len(bounds)-1
    i=max(0,min(n-1,bisect_right(bounds,time)-1))
    start,end=plan["windows"][i]
    u=max(0,min(1,(time-start)/(end-start)))
    ramp=.16
    # Integrate a trapezoidal speed curve with short ramps at seated poses.
    up=ramp if start>bounds[i] else 0
    down=ramp if end<bounds[i+1] else 0
    area=1-(up+down)/2
    if u<up:
        distance=u*u/(2*up)
    elif u>1-down:
        distance=area-(1-u)**2/(2*down)
    else:
        distance=u-up/2
    return (i+distance/area)/n


@lru_cache(maxsize=6)
def event_sprites(crawl_path,roll_path,height):
    """Tile 8–15 in crawl and 0–15 in roll, registered by contact line."""
    sprites={}
    for path,base,first,box,scale in [
        (crawl_path,0,8,(18,64,238,244),.90),
        (roll_path,16,0,(8,26,248,246),.74),
    ]:
        with Image.open(PET_CARD / path) as sheet:
            if sheet.size!=(1024,1024) or sheet.mode!="RGBA":
                raise ValueError(f"小浣熊图集尺寸或通道错误 {path}")
            # The roll sheet has a faint rectangular matte. Discard only
            # near-transparent pixels in memory, keeping the original files.
            if base:
                sheet.putalpha(sheet.getchannel("A").point(lambda v: 0 if v<32 else v))
            l,t,r,b=box
            target=(round((r-l)*height*scale/256),round((b-t)*height*scale/256))
            for i in range(first,16):
                x,y=i%4*256,i//4*256
                frame=sheet.crop((x+l,y+t,x+r,y+b))
                sprites[base+i]=frame.resize(target,Image.Resampling.LANCZOS)
    return sprites
