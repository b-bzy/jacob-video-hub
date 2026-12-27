#!/usr/bin/env python3
"""核对实际剪辑清单与已确认分镜。画面是否可见仍须查实片。"""
from pathlib import Path
from fractions import Fraction
import argparse
import hashlib
import subprocess
from review_inputs import check_timeline
import json
import math
import sys
from check_plan import verify, require, arguments, ERRORS


def media_info(path, clock, cover):
    data = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_type,avg_frame_rate,nb_frames,start_time,duration,width,height',
        '-of', 'json', str(path)]))['streams']
    video = next((s for s in data if s['codec_type']=='video'), None)
    audio = next((s for s in data if s['codec_type']=='audio'), None)
    require(video and audio, '审看文件需要视频和声音')
    fps = Fraction(video['avg_frame_rate'])
    frames = int(video['nb_frames']) - cover
    require(fps > 0 and frames > 0, '帧率或正文帧数无效')
    if clock:
        require(clock == (fps, frames), '实片与锁定的帧率或正文帧数不符')
    for stream in (video,audio):
        start = float(stream['start_time'])
        end = start + float(stream['duration'])
        require(abs(start) <= 1/fps and abs(end-float((frames+cover)/fps)) <= 1/fps,
                '音视频流首尾与输出帧数不符')
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    print(f"审看文件 {path} {video['width']}×{video['height']} {fps}fps 正文 {frames} 帧 封面 {cover} 帧 SHA256 {digest}")
    return float(frames/fps), fps, digest


def audit(table, duration, statics, plan, fps=None):
    require(math.isfinite(duration) and duration > 0, '无效时长')
    active = [r for r in plan if r['pick'] != 'hold']
    require(len(active) == len(table) == len(statics), '实轨、静态数据与分镜数量不一致')
    prev = -1
    added = marks = full = 0
    for row, actual, static in zip(active, table, statics):
        sid = row['id']
        a, b = actual['in'], actual['out']
        require(all(type(x) in (int,float) for x in (a,b)) and 0 <= a < b <= duration, '时间越界')
        require(a - prev >= .3 - 1e-7, '重叠或间隙不足')
        require(0 <= static < 3 and static <= b-a+1e-6, '静态值无效或过长')
        require(actual['id'] == sid and row['pick'] == actual['kind']
                and row['layout'] == actual['layout'], sid+' 顺序、类型或布局不符')
        require(actual['asset'] == row['asset'], sid+' 资产不符')
        require(max(abs(a-row['range'][0]),abs(b-row['range'][1])) <= (1/float(fps)+1e-6 if fps else .05), sid+' 与分镜时差过大')
        if actual['kind']=='annotation':
            marks += b-a
        else:
            added += b-a
        if actual['layout']=='full':
            full += b-a
        if fps and row['pick']=='line_art':
            beats = next(o['beats'] for o in row['options'] if o['type']=='line_art')
            times = actual.get('beat_times', [])
            require(len(times)==len(beats), sid+' 缺实轨逐拍时间')
            prev_time = -1
            for t,(expected,word,_) in zip(times, beats):
                require(type(t) in (int,float) and a<=t<b and t>prev_time
                        and abs(t-expected)<=1/float(fps)+1e-6, sid+' 实轨动作错位 '+word)
                prev_time = t
        prev = b
    require(full <= duration*.25+1e-7,'全屏超过 25%')
    ratio=added/duration*100
    print(f'实轨新增 {ratio:.1f}%  批注 {marks:.2f}s  全屏 {full/duration:.1%}')
    if not 65 <= ratio <= 70:
        print('偏离参考区间，请说明信息需求与留白')
    print('时间表核对完成，须另查实片可见性、语义和音频')


def review(path, identity):
    from project_review import blank,checklist,draft,validate_notes,validate_observations
    if not path.exists():
        with path.open('x') as f:
            json.dump(blank(identity),f,ensure_ascii=False,indent=2)
            f.write('\n')
        draft(path,identity)
        print('已生成核对表',path)
    record = json.loads(path.read_text())
    require(record['版本']==identity, '文件、分镜或实轨数据变化，请另建本版核对表')
    validate_notes(record['逐项依据'],checklist(),identity.get('review_points') if isinstance(identity,dict) else None)
    validate_observations(record)
    print('逐项依据已填写，仍须核实记录与实片并出具报告')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser,True)
    parser.add_argument('--table',required=True,type=Path)
    parser.add_argument('--review',type=Path,help='生成或核对当前实片的逐项依据 JSON')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--duration',type=float,help='旧表诊断，不能验收实片')
    mode.add_argument('--media',type=Path,help='本画幅实际审看文件')
    parser.add_argument('--cover-frames',type=int,choices=(0,1),default=0)
    parser.add_argument('--static',required=True,help='每镜实测最长静态秒数，逗号分隔')
    a=parser.parse_args()
    spec,rows,version,_=verify(a.brief,a.plan,a.approval,True)
    print('分镜版本',version)
    fps = None
    table = json.loads(a.table.read_text())
    if a.media:
        clock = check_timeline(spec, a.brief.parent, table)
        require(clock, '实片核对需要已锁定的正文时间表，旧表用 --duration 诊断')
        duration, fps, digest = media_info(a.media, clock, a.cover_frames)
    else:
        require(not a.review, '核对表需要 --media')
        require(not a.cover_frames, '封面帧只用于实片核对')
        duration = a.duration
        print('仅核对旧表，未验证当前实片')
    require(spec['window'][0]==0 and abs(spec['window'][1]-duration)<=.05,'成片时长与任务不一致')
    statics = [float(x) for x in a.static.split(',') if x]
    audit(table,duration,statics,rows,fps)
    if a.review:
        evidence = hashlib.sha256(json.dumps([table,statics],sort_keys=True).encode()).hexdigest()
        identity=dict(media_sha256=digest,plan=version,log=evidence)
        if (a.brief.parent/'versions.lock').exists():
            from project_review import project_context
            identity=project_context(a.brief.parent,a.media,a.approval,fps,a.cover_frames,identity,spec,rows,table)
        review(a.review,identity)
    else:
        print('未提供 --review，尚未核对逐项依据')

if __name__=='__main__':
    try:
        main()
    except ERRORS as e:
        print('退回',e,file=sys.stderr)
        sys.exit(2)
