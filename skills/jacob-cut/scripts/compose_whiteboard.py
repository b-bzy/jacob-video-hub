#!/usr/bin/env python3
"""只叠加已确认版本中的一幕线稿，底片须提前按 layout_plan 预留白板区。"""
import argparse
from pathlib import Path
import subprocess
import sys
import json
from layout_plan import MASTER_CANVASES, PREVIEW_CANVASES, plan_layout
from check_plan import arguments, verify, require, ERRORS


def command(args):
    spec, rows, _, _ = verify(args.brief, args.plan, args.approval, True)
    row = next((r for r in rows if r['id']==args.scene),None)
    require(row and row['pick']=='line_art' and row['layout']=='inset','请选择白板窗线稿')
    start, end = row['range']
    board = args.plan.parent/row['asset']
    data = json.loads(subprocess.check_output([
        'ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=width,height,start_time,duration','-of','json',str(args.aroll)]))['streams'][0]
    require(spec['window'][0]==0 and abs(float(data['start_time']))<=.05 and
            abs(float(data['duration'])-spec['window'][1])<=.05,'底片时间基准不匹配')
    canvas = data['width'],data['height']
    profiles = {"master": MASTER_CANVASES, "preview": PREVIEW_CANVASES}
    layouts = {size: (name, profile) for profile, sizes in profiles.items() for name, size in sizes.items()}
    require(canvas in layouts, '先按目标尺寸排版，不能直接覆盖源录屏')
    name, profile = layouts[canvas]
    region = plan_layout(canvas, name, profile)["board"]
    w,h,x,y = (region[k] for k in ('w','h','x','y'))
    fx=(f'[1:v]settb=AVTB,setpts=PTS-STARTPTS+{start}/TB,'
        f'scale={w}:{h}:force_original_aspect_ratio=decrease,'
        f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0xF5EBD7,setsar=1[bd];'
        f"[0:v][bd]overlay=x={x}:y={y}:eof_action=pass:repeatlast=0:"
        f"enable='gte(t,{start})*lt(t,{end})'[v]")
    return ['ffmpeg','-n','-i',str(args.aroll),'-i',str(board),'-filter_complex',fx,
            '-map','[v]','-map','0:a?','-c:v','libx264','-crf','18','-preset','medium',
            '-c:a','aac','-b:a','192k','-movflags','+faststart',str(args.out)]


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    arguments(parser,True)
    parser.add_argument('--scene',required=True)
    parser.add_argument('--aroll',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    try:
        subprocess.run(command(parser.parse_args()),check=True)
    except ERRORS as e:
        print('退回',e,file=sys.stderr)
        sys.exit(2)
