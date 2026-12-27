# 粗剪 · 独立候选

需要 Python 3.11+、NumPy、FFmpeg、ffprobe。复制本目录即可使用，不依赖父工程或其他 Skill。示例会在当前目录生成三秒测试图、一条校准音和一条静音轨。已有 sample.mp4 时跳过生成步骤。

~~~sh
python3 examples/make_sample.py
python3 scripts/run.py validate examples/request.json
python3 scripts/run.py run examples/request.json out-001
python3 -m unittest discover -s tests
~~~

输入文件与媒体路径按当前工作目录解释。输出目录必须另取新名。时间使用秒，正文帧从 0 开始，区间含首不含尾。cuts 中 in 和 out 使用源秒，speed 是总倍速，reason 写实际理由。words 是 [起秒,止秒,原话]。删除已登记词时 removed 同时给 index、word、reason，必留序号在 required_words。

## 怎么看结果

底片.mp4、edits、words、source_clock、pacing 和 listen_windows。record.json 记录执行环境、输入、程序和实际文件摘要。request.json 是本次输入的只读对照。输入错误时返回 2 并说明位置，已进入检查的阻断可在 result.json 看原因。validate 不创建输出目录，涉及实片的 run 保留逐项报告。

执行 python3 scripts/run.py validate examples/invalid.json 应因缺 fps 失败。更多正反例见[处理规则](references/process.md)。测试生成的任何数据均无用户签收效力。

[输入](schemas/input.json) · [输出](schemas/output.json) · [模块复核](schemas/review.json)。用 python3 scripts/run.py check-review 复核.json 核对记录格式，再由总控核实运行 ID、文件摘要、复核主体和权限。此命令不授予正式通过。

## 独立复现

从[边界与反例](examples/edge/README.md)运行「剪口和必留原话」。仅需当前模块，可在新目录创建对照，并在下一次会话只读复验。
