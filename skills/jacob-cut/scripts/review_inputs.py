"""Validate a locked assignment, inspect local sketches and bind their content to the version."""
import hashlib
import json
import re
import subprocess
from xml.etree import ElementTree as ET


def task_version(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def image_check(f):
    suffix=f.suffix.lower()
    if suffix=='.svg':
        try:
            root=ET.parse(f).getroot()
        except ET.ParseError as err:
            raise ValueError(f'无法解析 {f.name}') from err
        tags=[el.tag.rsplit('}',1)[-1] for el in root.iter()]
        ok=tags[0]=='svg' and any(t in ('path','line','polyline','polygon','circle','ellipse','rect','text') for t in tags)
    elif suffix=='.excalidraw':
        ok=any(not e.get('isDeleted') and e.get('type') for e in json.loads(f.read_text())['elements'])
    elif suffix in ('.png','.jpg','.jpeg','.webp'):
        test=subprocess.run(['ffmpeg','-v','error','-xerror','-protocol_whitelist','file',
                             '-f','image2','-pattern_type','none','-i',str(f),'-frames:v','1',
                             '-f','null','-'],capture_output=True)
        ok=test.returncode==0
    else:
        ok=False
    if not ok:
        raise ValueError(f'无效草图 {f.name}')


def source_check(value):
    if not isinstance(value,str) or not re.search(
        r'\d+(?:\.\d+)?\s*(?:秒|s\b)|\d+:\d{2}|https?://\S+|\S+\.(?:png|jpg|jpeg|mp4|mov|webp)\b',value,re.I):
        raise ValueError('证据缺时间码、路径或链接')


def check_beats(task, op, file):
    sid=task['id']
    beats=op['beats']
    anchors=task['anchors']
    lo,hi=task['span']
    prev=-1
    for time,word in anchors:
        if not (type(time) in (int,float) and lo<=time<hi and time>prev):
            raise ValueError(sid+' 触发词越界或乱序')
        prev=time
    if len(anchors)!=len(beats) or len(set(x[0] for x in anchors))!=len(anchors):
        raise ValueError(sid+' 触发词与拍次必须逐一对应')
    for (time,word),(at,key,_) in zip(anchors,beats):
        if key!=word or not abs(time-at)<=.200001:
            raise ValueError(sid+' 错位或缺触发词 '+word)
    image_check(file(op['sketch']))
    frames=op.get('frames')
    if frames is not None:
        if len(frames)!=len(beats) or len(set(frames))!=len(frames):
            raise ValueError(sid+' 缺逐拍画格')
        hashes=set()
        for f in frames:
            path=file(f)
            if f!=op['sketch']:
                image_check(path)
            hashes.add(hashlib.sha256(path.read_bytes()).digest())
        if len(hashes)!=len(frames):
            raise ValueError(sid+' 逐拍画格内容重复')


def check_edits(clock, fps, frames):
    # Retained spans cover the body exactly once. The editor supplies absolute frames.
    cursor = 0
    for edit in clock.get('edits', []):
        start, stop = edit['body_frames']
        a, b, speed = edit['in'], edit['out'], edit['speed']
        if not (type(start) is int and type(stop) is int and start == cursor < stop <= frames
                and 0 <= a < b and speed > 0 and edit['source'].strip() and edit['reason'].strip()):
            raise ValueError(f'剪辑表缺段、重叠或缺依据，检查正文第 {cursor} 帧')
        if not abs((b-a)*float(fps)/speed - (stop-start)) <= 1.000001:
            raise ValueError(f'原片范围、倍速与正文时长不符，检查第 {cursor} 帧')
        cursor = stop
    if cursor != frames:
        raise ValueError('剪辑表未覆盖完整正文')


def check_timeline(spec, base, actual=None):
    """Check the locked body clock and independently timed transcript, if supplied."""
    from fractions import Fraction

    if 'timeline' not in spec:
        return
    ref = spec['timeline']
    path = (base / ref['file']).resolve()
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise ValueError('正文时间表必须是任务目录里的文件')
    data = path.read_bytes()
    clock = json.loads(data)
    if ref.get('scope') == 'speech-v1':
        from workflow_dependencies import timeline_slice, fingerprint
        actual_digest = fingerprint(timeline_slice(clock))
    else:
        actual_digest = hashlib.sha256(data).hexdigest()
    if actual_digest != ref['sha256']:
        raise ValueError('正文时间表变化，重新核对切点、触发词与分镜版本')
    fps = Fraction(str(clock['fps']))
    frames = clock['frames']
    if fps <= 0 or type(frames) is not int or frames <= 0:
        raise ValueError('正文帧率或帧数无效')
    duration = float(frames / fps)
    if spec['window'][0] != 0 or abs(spec['window'][1]-duration) > .001:
        raise ValueError('任务窗口与正文帧数不符，检查封面偏移')
    check_edits(clock, fps, frames)
    chapters = clock['chapters']
    starts = [c['start'] for c in chapters]
    if (not 3 <= len(starts) <= 7 or starts[0] != 0
            or not all(a < b for a,b in zip(starts, starts[1:]+[duration]))
            or not all(c['name'].strip() for c in chapters)):
        raise ValueError('正文时间表的章节无效')
    words = clock['words']
    last = -1
    if not words:
        raise ValueError('缺词级时间戳')
    for start,end,word in words:
        if not (last <= start < end <= duration+.001 and start >= 0 and word.strip()):
            raise ValueError('词级时间戳无效 '+str(word))
        last = end
    from spoken_quote import verify_quote
    measured = {row['id']:row['beat_times'] for row in actual or [] if row['kind']=='line_art'}
    for task in spec['segments']:
        sid = task['id']
        anchors = task.get('anchors', [])
        times = measured.get(sid)
        if times is not None and len(times) != len(anchors):
            raise ValueError(sid+' 缺实轨逐拍时间')
        indices = task.get("word_indices")
        if indices is not None and not (
            len(indices) == len(anchors) and all(type(k) is int and 0 <= k < len(words) for k in indices)
            and indices == sorted(set(indices))
        ):
            raise ValueError(sid+' 正文触发词索引重复、越界或拍数变化')
        verify_quote(task, words, fps)
        last_word = -1
        project_cue = (base/'versions.lock').is_file() and 'span' in task and 'cue' in task
        found = []
        for i,(t,key) in enumerate(anchors):
            at = times[i] if times is not None else t
            pool = [indices[i]] if indices is not None else range(last_word+1, len(words))
            options = [k for k in pool if words[k][2] == key
                       and abs(words[k][0]-t) <= .200001 and abs(words[k][0]-at) <= .200001
                       and (indices is None or round(words[k][0]*fps) == round(t*fps))]
            if not options:
                raise ValueError(f"{sid} 触发词与正文词表不符 {key} @ {at}s")
            if project_cue and len(options)>1:
                raise ValueError(f"{sid} 触发词 {key} @ {t}s 有多个位置，请指定 word_indices")
            last_word = options[0]
            found.append(last_word)
        if project_cue:
            from scene_words import evidence
            # Resolve a unique legacy index set without writing into the original task.
            explicit = task if indices is not None or not found else task | {"word_indices": found}
            evidence(clock, explicit)
    return fps, frames


if __name__ == '__main__':
    import sys
    from pathlib import Path
    path = Path(sys.argv[1])
    if (path.parent/'versions.lock').exists():
        from workflow_dependencies import timeline_slice, fingerprint
        ref={'file':path.name,'scope':'speech-v1','sha256':fingerprint(timeline_slice(json.loads(path.read_text())))}
    else:
        ref={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    print(json.dumps({'timeline':ref},ensure_ascii=False))
