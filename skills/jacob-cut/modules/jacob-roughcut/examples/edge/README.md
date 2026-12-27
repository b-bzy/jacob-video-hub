# 剪口和必留原话

用两段校准视频模拟词组的边界。原片首词为第 0 项，覆盖 0.10 至 1.10 秒。第二段按 1.1 倍处理。

从本模块根目录执行。输出路径必须是新目录。第二条命令只复查原记录。

~~~sh
sh examples/edge/reproduce.sh "$HOME/Temp-roughcut-01"
python3 examples/edge/compare.py "$HOME/Temp-roughcut-01"
~~~

| 输入 | 核对位置和预期 | 运行状态 |
| --- | --- | --- |
| [control](input/control.json) | 两刀分别为 36 和 38 帧，两处原话都保留 | awaiting_listen |
| [clipped](input/clipped.json) | 把第一刀提前至 1.09 秒，离词尾还差 10 毫秒。退回切点 | failed |
| [omission](input/omission.json) | 把必留项 0 误列为删除。恢复保留表并复听 | failed |

[输入差异](config/variants.json)和[预期字段](expected/results.json)与索引同时锁定。每个变体保留自己的 request.json 和 record.json。blocked 表示实测发现问题，failed 表示没有产生可交接结果。逐项与预期相符才写 comparison.json。所有案例均为合成技术样本。校准音不能证明原话真实，验收仍需本人按原片复核。
