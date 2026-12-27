# 字幕校对 · 独立候选

需要 Python 3.11+。复制本目录即可使用，不依赖父工程或其他 Skill。示例只使用随包提供的文字与时间。

~~~sh
python3 scripts/run.py validate examples/request.json
python3 scripts/run.py run examples/request.json out-001
python3 -m unittest discover -s tests
~~~

输入文件与媒体路径按当前工作目录解释。输出目录必须另取新名。时间使用秒，正文帧从 0 开始，区间含首不含尾。cues 每条给 start、end 及 text。时间为正文秒。protect 仅列真正在原声出现的必留词。words 为 [起秒,止秒,原话]，glossary 是核对过的替换表。

## 怎么看结果

字幕.srt、changes、timing_review、issues 与时间偏差。record.json 记录执行环境、输入、程序和实际文件摘要。request.json 是本次输入的只读对照。输入错误时返回 2 并说明位置，已进入检查的阻断可在 result.json 看原因。validate 不创建输出目录，涉及实片的 run 保留逐项报告。

执行 python3 scripts/run.py validate examples/invalid.json 应因缺 fps 失败。更多正反例见[处理规则](references/process.md)。测试生成的任何数据均无用户签收效力。

[输入](schemas/input.json) · [输出](schemas/output.json) · [模块复核](schemas/review.json)。用 python3 scripts/run.py check-review 复核.json 核对记录格式，再由总控核实运行 ID、文件摘要、复核主体和权限。此命令不授予正式通过。

## 可选的跟词字幕

遇到句间停顿可另跑[连续版与跟词版对照](examples/pauses/README.md)。只支持 30 fps 且有词级时间的片段。保留原版、逐句差异和只读重放入口，仍需听审。

## 独立复现

从[边界与反例](examples/edge/README.md)运行「限定语、同词出现次数和时间误差」。仅需当前模块，可在新目录创建对照，并在下一次会话只读复验。
