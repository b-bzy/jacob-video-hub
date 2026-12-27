"""Offline authorized packs. Only artwork, fonts and style data are imported."""
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageColor, ImageFont

from pick_style import SKILL, STATE, STYLES


RATIOS = ("4x3", "3x4", "16x9", "9x16")
REQUIRED = {"style.json", "font.ttf", "portrait.png", *(f"bg-{a}.png" for a in RATIOS[:3])}
OPTIONAL = {"bg-9x16.png", "font_board.ttf"}
LIBRARY = STATE.parent / "packs"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def external(path):
    path = Path(path).expanduser().resolve()
    require(not path.is_relative_to(SKILL.parents[1]), "输出和导入库需放在工具仓之外")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, sort_keys=True)
        stream.write("\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack_name(name):
    require(isinstance(name, str) and re.fullmatch(r"[\w][\w.-]{0,63}", name)
            and name not in ("auto", "random", "_placeholder"), "请指定有效的风格名")
    return name


def library():
    for root in (LIBRARY, LIBRARY.parent, LIBRARY.parent.parent):
        require(not root.is_symlink(), "授权风格库及状态目录不接受链接")
    return external(LIBRARY)


def location(name):
    pack_name(name)
    require(not STYLES.is_symlink(), "内置风格目录不能是链接")
    builtin = STYLES / name
    require(not builtin.is_symlink(), "风格目录不能是链接")
    if name == "studio":
        require(builtin.is_dir(), "缺少内置 Studio")
        return builtin
    require(not builtin.exists(), "仅 studio 可内置，其他风格请移到包外并授权导入")
    return library() / name


def directory(name):
    # Low-level layout and board checks must also authenticate imported packs.
    return location(name) if name == "studio" else checked(name)[0]


def inspect_pack(folder):
    """Report every missing item together. Ignore unrelated input files."""
    require(folder.is_dir() and not folder.is_symlink(), "风格目录不存在或是链接")
    names = REQUIRED | {f for f in OPTIONAL if (folder / f).exists() or (folder / f).is_symlink()}
    icons = folder / "icons"
    require(not icons.is_symlink(), "不接受链接的图标库")
    for file in icons.glob("*.png"):
        require(re.fullmatch(r"[\w.-]+\.png", file.name), "请使用简单图标文件名")
        names.add(f"icons/{file.name}")
    errors, hashes = [], {}
    for key in sorted(names):
        f = folder / key
        if f.is_symlink() or not f.is_file():
            errors.append(f"缺少普通文件 {key}")
            continue
        try:
            if key.endswith(".ttf"):
                ImageFont.truetype(str(f), 20)
            elif key.endswith(".png"):
                with Image.open(f) as im:
                    require(im.format == "PNG", "需要 PNG")
                    im.load()
                    if key == "portrait.png":
                        alpha = im.convert("RGBA").getchannel("A").getextrema()
                        require(alpha[0] == 0 and alpha[1] > 0, "前景需同时有透明与可见部分")
                    elif key.startswith("bg-"):
                        w, h = map(int, f.stem[3:].split("x"))
                        require(abs(im.width*h - im.height*w) <= max(w, h), "背景宽高比不符")
            else:
                style = read(f)
                require(isinstance(style, dict) and isinstance(style.get("theme", {}), dict), "主题格式不符")
                for field, value in style.get("theme", {}).items():
                    if field == "veil":
                        if value is not None:
                            require(isinstance(value, dict) and 1 <= int(value.get("steps", 60)) <= 240
                                    and 0 <= float(value.get("blur", 0.05)) <= 1
                                    and all(len(value[k]) == 4 and all(isinstance(x, (int, float))
                                             and -5 <= x <= 5 for x in value[k]) for k in ("outer", "inner")),
                                    "标题蒙版参数无效")
                        continue
                    if field == "board_dots":
                        require(isinstance(value, list) and len(value) == 3, "窗口栏需有三个色值")
                    for color in value if field == "board_dots" else [value]:
                        require(re.fullmatch(r"#[0-9a-fA-F]{6}", color), "颜色需为六位十六进制值")
                aliases = style.get("icon_keywords", {})
                require(isinstance(aliases, dict) and all(
                    "icons/" + n in names and isinstance(words, list)
                    and all(isinstance(w, str) and w.strip() for w in words)
                    for n, words in aliases.items()), "icon_keywords 必须指向包内已授权 PNG")
            hashes[key] = digest(f)
        except (OSError, TypeError, ValueError, KeyError) as exc:
            errors.append(f"{key} 无效：{exc}")
    require(not errors, "；".join(errors))
    return hashes


def compare(hashes, expected):
    require(isinstance(expected, dict), "清单需为相对文件名到 SHA-256 的 JSON 字典")
    diff = [k for k in sorted(hashes.keys() | expected.keys()) if hashes.get(k) != expected.get(k)]
    require(not diff, "风格素材发生变化，请另行核对：" + "、".join(diff))


def checked(name, pin=None):
    folder = location(name)
    hashes = inspect_pack(folder)
    if name == "studio":
        require(pin is None, "Studio 不接受外部清单")
        return folder, None
    index = folder / "授权清单.json"
    require(index.is_file() and not index.is_symlink(), "缺少导入时的授权清单")
    record = read(index)
    require(record.get("authorized") is True and record.get("name") == name, "授权清单归属不匹配")
    compare(hashes, record["files"])
    value = digest(index)
    require(pin is None or value == pin, "风格清单与制作时不同")
    return folder, value


def luminance(rgb):
    def linear(v):
        v /= 255
        return v/12.92 if v <= 0.04045 else ((v + 0.055)/1.055)**2.4
    return sum(linear(x)*k for x, k in zip(rgb, (.2126, .7152, .0722)))


def tone_copy(folder, minimum):
    """Adjust only the upper background. Report the worst sampled large-title contrast."""
    require(3 <= minimum <= 7, "大字对比目标需在 3 到 7 之间")
    ink = luminance(ImageColor.getrgb(read(folder/"style.json").get("theme", {}).get("ink", "#201C18")))
    color = "white" if 1.05/(ink+.05) >= (ink+.05)/.05 else "black"
    scores = {}
    for p in sorted(folder.glob("bg-*.png")):
        with Image.open(p) as im:
            src = im.convert("RGB")
        w, h = src.size
        mask = Image.new("L", (1, h))
        mask.putdata([round(255 * min(1, max(0, (.58-y/h)/.12))) for y in range(h)])
        high = Image.composite(Image.new("RGB", src.size, color), src, mask.resize(src.size))

        def contrast(image):
            sample = image.crop((0, 0, round(.92*w), round(.46*h))).resize((32, 16))
            return min((max(ink, v)+.05)/(min(ink, v)+.05)
                       for v in map(luminance, sample.getdata()))
        before = contrast(src)
        for level in range(0 if before >= minimum else 1, 11):
            changed = Image.blend(src, high, level/10)
            after = contrast(changed)
            if after >= minimum:
                break
        require(after >= minimum, f"{p.name} 无法达到标题对比目标，请更换标题颜色")
        changed.save(p)
        scores[p.name] = {"before": round(before, 3), "after": round(after, 3)}
    return scores


def add_pack(source, name, *, authorized=False, manifest=None, minimum=None, original=None):
    require(authorized, "请先核实背景、字体、人物和图标使用权，再加 --authorized")
    dest = location(name)
    require(not dest.exists() and not dest.is_symlink(), "请选择未使用的新款名")
    hashes = inspect_pack(source)
    if manifest:
        compare(hashes, read(manifest))
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"assets"
        stage.mkdir(mode=0o700)
        for f in hashes:
            (stage/f).parent.mkdir(exist_ok=True)
            shutil.copyfile(source/f, stage/f)
        compare(inspect_pack(stage), hashes)
        record = {"authorized": True, "name": name, "files": hashes}
        if minimum is not None:
            record.update(source=original, contrast=tone_copy(stage, minimum), files=inspect_pack(stage))
        write(stage/"授权清单.json", record)
        stage.rename(dest)
    return record
