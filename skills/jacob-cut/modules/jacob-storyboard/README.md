# 分镜设计 · 独立候选

需要 Python 3.11+。复制本目录即可使用，不依赖父工程或其他 Skill。示例只使用随包提供的文字与时间。

~~~sh
python3 scripts/run.py validate examples/request.json
python3 scripts/run.py run examples/request.json out-001
python3 -m unittest discover -s tests
~~~

输入文件与媒体路径按当前工作目录解释。输出目录必须另取新名。时间使用秒，正文帧从 0 开始，区间含首不含尾。shot 只需 shot、fps、start、frames、beats 和 reason。beats 的 frame 为镜内动作帧，spoken 为镜内原话帧，word 必须来自 cue。可接收带笔路的候选作为现有输入。

## 分镜核稿

[原话与显示稿对照](references/quote.md)演示连续引文、重复触发词和一镜多句。缺原声词组可留下草案，补齐后才能核实。

## 怎么看结果

audit 的覆盖诊断与逐镜问题，或 propose 的 task、row 和 checks。record.json 记录执行环境、输入、程序和实际文件摘要。request.json 是本次输入的只读对照。输入错误时返回 2 并说明位置，已进入检查的阻断可在 result.json 看原因。validate 不创建输出目录，涉及实片的 run 保留逐项报告。

执行 python3 scripts/run.py validate examples/invalid.json 应因缺 fps 失败。更多正反例见[处理规则](references/process.md)。测试生成的任何数据均无用户签收效力。

[输入](schemas/input.json) · [输出](schemas/output.json) · [模块复核](schemas/review.json)。用 python3 scripts/run.py check-review 复核.json 核对记录格式，再由总控核实运行 ID、文件摘要、复核主体和权限。此命令不授予正式通过。

## 独立复现

从[边界与反例](examples/edge/README.md)运行「两个相同触发词要分清第几次发音」。仅需当前模块，可在新目录创建对照，并在下一次会话只读复验。
