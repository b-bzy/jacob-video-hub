"""Generate a local, self-contained catalogue UI with relative links only."""
from html import escape
from pathlib import Path
from urllib.parse import quote

from project import write

PAGE = """<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' file:; media-src 'self' file:">
<title>本地剪辑素材库</title>
<style>
*{box-sizing:border-box}body{background:#f7f7f2;color:#192f31;margin:24px auto;max-width:1300px;padding:0 24px;font:15px/1.6 -apple-system,"PingFang SC",sans-serif}
h1{letter-spacing:-1px;margin:0}header{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px}
input,select{border:1px solid #acbdb7;background:white;padding:10px;border-radius:7px;color:inherit;font:inherit;max-width:100%}
section{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(272px,100%),1fr));gap:16px}
article{background:white;border-radius:10px;overflow:hidden;border:1px solid #dde4e0}img,video,aside{display:block;width:100%;aspect-ratio:16/9;object-fit:contain;background:#e6eee9}
aside{display:grid;place-items:center;font-size:30px;font-weight:600;color:#467264}a{color:inherit;text-decoration:none;overflow-wrap:anywhere}
article>div{padding:14px}b{display:block;margin:6px 0}small,p{color:#506461}span{font-weight:600;color:#006352}small{display:block;overflow-wrap:anywhere}
</style>
<header><h1>剪辑素材库</h1><input type="search" placeholder="搜标签、作品、文件" aria-label="关键词">
<select aria-label="素材范围"><option>全部素材</option><option>跨项目精选</option><option>图片</option><option>视频片段</option><option>线稿</option><option>参考文档</option></select></header>
<p><strong></strong>　·　本机浏览。候选只供原项目，精选可跨项目检索。</p><section>"""
END = r"""</section>
<script>
const input=document.querySelector('input'), select=document.querySelector('select'), cards=[...document.querySelectorAll('article')];
function filter(){
 let n=0;
 for(const c of cards){
 const match=(!select.selectedIndex || c.querySelector('span').textContent.includes(select.value)) && input.value.toLowerCase().trim().split(/\s+/).every(q=>c.textContent.toLowerCase().includes(q));
 c.hidden=!match;if(match)n++;
 }
 document.querySelector('strong').textContent=n+' / '+cards.length+' 份素材';
}
input.oninput=select.onchange=filter; filter();
</script></html>"""


def render(lib, records):
    cards = []
    for item in sorted(records.values(), key=lambda i: (not i["picked"], i["kind"], i["file"])):
        path = Path(item["file"])
        if path.is_absolute() or ".." in path.parts or len(path.parts) != 2:
            continue
        href = quote(str(path))
        name = escape(Path(item["sources"][0]["path"]).name)
        if item["kind"] == "图片" or path.suffix.lower() == ".svg":
            media = f'<img loading="lazy" src="{href}" alt="{name}">'
        elif item["kind"] == "视频片段":
            media = f'<video controls preload="metadata" src="{href}"></video>'
        else:
            media = f'<aside>{escape(path.suffix[1:].upper())}</aside>'
        label = "跨项目精选" if item["picked"] else "本期候选"
        source = " · ".join(dict.fromkeys(s["project"] for s in item["sources"]))
        tags = "　".join(item["tags"])
        cards.append(f'<article>{media}<div><span>{label} · {escape(item["kind"])}</span>'
                     f'<b><a href="{href}">{name} ↗</a></b><small>{escape(source)}</small>'
                     f'<small>{escape(tags)}</small></div></article>')
    write(lib / "素材册.html", PAGE + "\n".join(cards) + END)
