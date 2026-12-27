# 人声与混音 · 独立候选

需要 Python 3.11+、NumPy、FFmpeg、ffprobe。复制本目录即可使用，不依赖父工程或其他 Skill。示例会在当前目录生成三秒测试图、一条校准音和一条静音轨。已有 sample.mp4 时跳过生成步骤。

~~~sh
python3 examples/make_sample.py
python3 scripts/run.py validate examples/request.json
python3 scripts/run.py run examples/request.json out-001
python3 -m unittest discover -s tests
~~~

输入文件与媒体路径按当前工作目录解释。输出目录必须另取新名。时间使用秒，正文帧从 0 开始，区间含首不含尾。events 按顺序给声音文件 file、正文帧 start 和非正增益 gain_db。voice 不得包含音效。mix 校准后由复核者检查最终 AAC，验收按解码值。

## 逐刀复听

按[录屏延迟、剪后和删去段](examples/cuts/README.md)运行 cuts。保留声轨与画面原有的起点差。原片和变速后正文分别取样，返回复听清单，不自动移动剪口。

## 怎么看结果

人声.wav 或混音.wav、未校准.wav、停顿候选或响度与真峰值。record.json 记录执行环境、输入、程序和实际文件摘要。request.json 是本次输入的只读对照。输入错误时返回 2 并说明位置，已进入检查的阻断可在 result.json 看原因。validate 不创建输出目录，涉及实片的 run 保留逐项报告。

执行 python3 scripts/run.py validate examples/invalid.json 应因缺 fps 失败。更多正反例见[处理规则](references/process.md)。测试生成的任何数据均无用户签收效力。

[输入](schemas/input.json) · [输出](schemas/output.json) · [模块复核](schemas/review.json)。用 python3 scripts/run.py check-review 复核.json 核对记录格式，再由总控核实运行 ID、文件摘要、复核主体和权限。此命令不授予正式通过。

## 独立复现

从[边界与反例](examples/edge/README.md)运行「同一声响的复用和重复混入」。仅需当前模块，可在新目录创建对照，并在下一次会话只读复验。
