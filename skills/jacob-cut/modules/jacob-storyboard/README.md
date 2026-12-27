# 分镜设计 · 独立候选

需要 Python 3.11+。复制本目录即可使用，不依赖父工程或其他 Skill。示例只使用随包提供的文字与时间。

~~~sh
python3 scripts/run.py validate examples/request.json
python3 scripts/run.py run examples/request.json out-001
python3 -m unittest discover -s tests
~~~

输入文件与媒体路径按当前工作目录解释。输出目录必须另取新名。时间使用秒，正文帧从 0 开始，区间含首不含尾。shot 只需 shot、fps、start、frames、beats 和 reason。beats 的 frame 为镜内动作帧，spoken 为镜内原话帧，word 必须来自 cue。可接收带笔路的候选作为现有输入。

## 标题交接

propose 支持两种来源。原有 shot.title 和 shot.title_frames 按本镜首帧起算。手写板可以放在 shot.text_card 或请求顶层 text_card。两处都填时需一致。若旧标题和新板同时存在，原文与起止必须一致。不要把 question、cue、未选备选或普通字幕复制成标题。输入片段如下。

~~~json
{
  "text_card": {
    "start": 0,
    "frames": 75,
    "lines": ["从左", "到右"],
    "line_starts": [5, 18],
    "key_db": -8,
    "boxes": {"horizontal": [120, 64, 500, 300]}
  }
}
~~~

start 为正文绝对帧，frames 为显示帧数。缺省时从镜头开始显示至镜头末尾。逐行或逐字时间相对文字板的入点。卡片应在本镜内，跨镜延续的标题放在独立的字效清单中。样式、尺寸与文字位置原样传递。标题太短、重叠或缺时间时查看待核原因，按口播调整，不截断原文。

输出的 task 与 row 同时保留定稿文字字段和正文时钟依据。安装配套 B-roll 时，可在 B-roll 目录运行 `python3 -B scripts/run.py handwriting-all 提案目录/result.json --scan-only` 检查标题和键音时间。完整工程需对照全片的任务、已选分镜、字效清单和旧版静态标题。明确清单只替换完整覆盖的旧区间，其他原有区间保留。覆盖不完整时按 pending 中的未覆盖帧补齐或明确关闭。提案与扫描均不构成作者签收。

## 分镜核稿

[原话与显示稿对照](references/quote.md)演示连续引文、重复触发词和一镜多句。缺原声词组可留下草案，补齐后才能核实。

## 怎么看结果

audit 的覆盖诊断与逐镜问题，或 propose 的 task、row 和 checks。record.json 记录执行环境、输入、程序和实际文件摘要。request.json 是本次输入的只读对照。输入错误时返回 2 并说明位置，已进入检查的阻断可在 result.json 看原因。validate 不创建输出目录，涉及实片的 run 保留逐项报告。

执行 python3 scripts/run.py validate examples/invalid.json 应因缺 fps 失败。更多正反例见[处理规则](references/process.md)。测试生成的任何数据均无用户签收效力。

[输入](schemas/input.json) · [输出](schemas/output.json) · [模块复核](schemas/review.json)。用 python3 scripts/run.py check-review 复核.json 核对记录格式，再由总控核实运行 ID、文件摘要、复核主体和权限。此命令不授予正式通过。

## 独立复现

从[边界与反例](examples/edge/README.md)运行「两个相同触发词要分清第几次发音」。仅需当前模块，可在新目录创建对照，并在下一次会话只读复验。
