"""Rebuild the measured 30 fps curtain opening from local images or video clips.
python3 vlog_open.py demo.json -o preview.mp4 [--silent]
Dependencies: ffmpeg, Pillow, numpy. No external downloads or source audio.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

PRESET = Path(__file__).resolve().parents[1] / 'presets' / 'vlog-curtain.json'
FONTS = Path('/System/Library/Fonts/Supplemental')


def footage(item, count, size, root, fps):
    """Input file path relative to job JSON. y is the vertical crop fraction."""
    if isinstance(item, str):
        item = {'file': item}
    path = (root / item['file']).resolve(strict=True)
    w, h = size
    y = float(item.get('y', .5))
    zoom = float(item.get('zoom', 1))
    if not (0 <= y <= 1 and 1 <= zoom <= 4):
        raise ValueError('y 应在 0–1 之间，zoom 应在 1–4 之间。')
    if path.suffix.lower() in {'.webp', '.png', '.jpg', '.jpeg', '.tiff', '.bmp'}:
        with Image.open(path) as image:
            im = ImageOps.exif_transpose(image).convert('RGB')
        ratio = min(im.width / w, im.height / h) / zoom
        x0, y0 = (im.width - w * ratio) / 2, (im.height - h * ratio) * y
        cropped = im.resize(size, Image.Resampling.LANCZOS,
                            box=(x0, y0, min(im.width,x0+w*ratio), min(im.height,y0+h*ratio)))
        for _ in range(count):
            yield cropped
        return
    vf = (f'fps={fps},scale={math.ceil(w*zoom)}:{math.ceil(h*zoom)}:'
          f'force_original_aspect_ratio=increase,crop={w}:{h}:(iw-ow)/2:(ih-oh)*{y},setsar=1')
    cmd = ['ffmpeg', '-v', 'error', '-ss', str(item.get('start', 0)), '-i', str(path),
           '-an', '-vf', vf, '-frames:v', str(count), '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as dec:
        for _ in range(count):
            data = dec.stdout.read(w*h*3)
            if len(data) != w*h*3:
                raise ValueError(f'{path.name} 可用时长不足，需要 {count} 帧。')
            yield Image.frombytes('RGB', size, data)
        if dec.wait():
            raise RuntimeError(f'视频解码失败 {path}')


def text_layers(job, p, root):
    size = (p['width'], p['height'])
    regular = root / job.get('serif', str(FONTS / 'Times New Roman.ttf'))
    bold = root / job.get('bold', str(FONTS / 'Arial Bold.ttf'))
    layer = Image.new('RGBA', size)
    draw = ImageDraw.Draw(layer)
    for key, (cy, height, maxw) in p['typography'].items():
        value = job['text'][key]
        if not value:
            continue
        lines = value.splitlines()
        face = regular if key in ('label', 'caption') else bold
        font = ImageFont.truetype(str(face), 100)
        factor = min(height / max(1, font.getbbox('H')[3]-font.getbbox('H')[1]),
                     maxw / max(1, max(font.getlength(line) for line in lines)))
        font = ImageFont.truetype(str(face), max(1, round(100*factor)))
        if key == 'title':
            if len(lines) > 1:
                raise ValueError('主标题请用一行短句。')
            title = (font, value, cy)
            continue
        for j, line in enumerate(lines):
            center = cy + (j - (len(lines)-1)/2)*height*1.56
            draw.text((size[0]/2, center), line, font=font, fill='white', anchor='mm')
    if not job['text']['title'].strip():
        raise ValueError('主标题不能为空。')
    return layer, title


def type_title(im, title, fraction, n):
    """Lock final letter positions. The leading glyph cycles before settling."""
    font, value, cy = title
    draw = ImageDraw.Draw(im)
    x = (im.width - font.getlength(value))/2
    progress = min(1, fraction)*len(value)
    for i, letter in enumerate(value):
        if i > progress:
            break
        if not letter.isspace():
            glyph = letter if progress-i >= .68 else chr(65+(n*11+i*7)%26)
            px = x + font.getlength(value[:i+1]) - font.getlength(letter)
            draw.text((px, cy), glyph, font=font, fill='white', anchor='lm')


def burn(im, u):
    # A single soft exposure swell. Avoid the reference's repeated white flashes.
    y, x = np.ogrid[0:1:complex(im.height), 0:1:complex(im.width)]
    flare = np.exp(-((x-1.4*u+.2)**2+(y-.57)**2)/.22)
    strength = (math.sin(math.pi*u)**1.35) * (.57+.39*flare)
    tint = np.stack((255+0*x+0*y, 151+83*flare, 101+96*flare+48*y), axis=-1)
    data = np.asarray(im.filter(ImageFilter.GaussianBlur(5*math.sin(math.pi*u)**2)))
    return Image.fromarray(np.uint8(data*(1-strength[...,None]) + tint*strength[...,None]))


def frames(job, p, root):
    w, h, fps = p['width'], p['height'], p['fps']
    size, step = (w,h), p['cut_frames']
    if len(job['shots']) != p['shot_count']:
        raise ValueError('快速预览需要 9 个镜头。')
    use_titles = job.get('cover_has_title') is not True
    if not use_titles:
        from hero_candidates import check_artwork
        check_artwork(root, job, 'vlog-curtain')
    if use_titles:
        layers, title = text_layers(job,p,root)
    for shot in job['shots']:
        yield from footage(shot,step,size,root,fps)
    black = Image.new('RGB',size)
    for _ in range(p['black_frames']):
        yield black
    start = p['shot_count']*step+p['black_frames']
    keys, vals = zip(*p['mask_keys'])
    assert start == keys[0]
    a,b = p['typing']
    flash,cut,end = p['film']
    for role, first, stop in [('hero',start,cut),('next',cut,p['end_exclusive'])]:
        for n, raw in enumerate(footage(job[role],stop-first,size,root,fps),first):
            if role == 'hero':
                im = raw.point(lambda v: v*job.get('hero_gain',.77)) if use_titles else raw.copy()
                bar = round(h*(1-np.interp(n,keys,vals))/2)
                if bar:
                    im.paste('black',(0,0,w,bar))
                    im.paste('black',(0,h-bar,w,h))
                if use_titles and n>=p['labels_start']:
                    im.paste(layers,(0,0),layers)
                if use_titles and n>=a:
                    type_title(im,title,(n-a)/(b-a),n)
            else:
                im = raw
            if flash<=n<end:
                im=burn(im,(n-flash+.5)/(end-flash))
            yield im


def effects(path, p, *, use_titles=True):
    """Original mechanical foley mock-up: clicks, air, ratchet, ignition and keys."""
    rng = np.random.default_rng(2409)
    sr = 48000
    buf = np.zeros(round(p['end_exclusive']*sr/p['fps']))
    def sound(frame, seconds, gain, mode):
        i = round(frame*sr/p['fps'])
        t = np.arange(round(seconds*sr))/sr
        noise = rng.normal(size=len(t))
        if mode == 'air':
            env = np.sin(np.pi*t/seconds)**1.6
            wavelet = np.convolve(noise,np.ones(44)/7,'same')*.62 + noise*.13
        else:
            env = np.exp(-6*t/seconds)
            freq = rng.uniform(900,1500) if mode == 'key' else rng.uniform(2500,3700)
            wavelet = noise*.35 + .52*np.sin(2*np.pi*freq*t)+.28*np.sin(2*np.pi*freq*1.63*t)
        buf[i:i+len(t)] += (wavelet*env*gain)[:len(buf)-i]
    s=p['sfx_frames']
    for j,n in enumerate(s['tick']):
        sound(n,.055,.31 if j%2==0 else .21,'tick')
    r0,r1=s['rise']
    sound(r0,(r1-r0)/p['fps'],.057,'air')
    sound(s['whoosh'],.29,.17,'air')
    for n in s['gear']:
        for j in range(6):
            sound(n+j*1.42,.049,.23-.022*j,'tick')
        sound(n,.29,.058,'air')
    if use_titles:
        sound(s['ignition'],.08,.33,'key')
        sound(s['ignition']+.9,.20,.14,'air')
        for n in range(*s['keys'],3):
            sound(n,.08,.22,'key')
            sound(n+1,.043,.11,'tick')
    sound(s['projector'],.45,.17,'air')
    with wave.open(str(path),'wb') as out:
        out.setparams((1,2,sr,0,'NONE','NONE'))
        out.writeframes((np.clip(buf,-.96,.96)*32767).astype('<i2').tobytes())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('config',type=Path)
    parser.add_argument('-o','--output',type=Path,required=True)
    parser.add_argument('--silent', action='store_true')
    parser.add_argument('--preset',type=Path,default=PRESET)
    a=parser.parse_args()
    if a.output.exists():
        parser.error('输出路径已存在，请换文件名。')
    job=json.loads(a.config.read_text())
    p=json.loads(a.preset.read_text())
    a.output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
        target=Path(tmp)/'preview.mp4'
        cmd=['ffmpeg','-v','error','-f','rawvideo','-pix_fmt','rgb24','-s',
             f"{p['width']}x{p['height']}",'-r',str(p['fps']),'-i','-']
        if not a.silent:
            wav=Path(tmp)/'mechanical.wav'
            effects(wav,p,use_titles=job.get('cover_has_title') is not True)
            cmd += ['-i',str(wav),'-c:a','aac','-b:a','160k']
        cmd += ['-c:v','libx264','-pix_fmt','yuv420p','-crf','16','-movflags','+faststart',str(target)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            for count,im in enumerate(frames(job,p,a.config.parent),1):
                proc.stdin.write(im.tobytes())
            proc.stdin.close()
            if proc.wait() or count != p['end_exclusive']:
                raise RuntimeError('导出失败或帧数不符。')
        target.rename(a.output)
    print(a.output,count,'frames')


if __name__=='__main__':
    main()
