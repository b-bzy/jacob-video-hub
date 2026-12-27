# 平均帧率正确时的逐帧核对

三秒校准视频，共 90 帧。插入局部时点错误或重复音轨，验证复核者可定位问题并退回装配。

从本模块根目录执行。输出路径必须是新目录。第二条命令只复查原记录。

~~~sh
sh examples/edge/reproduce.sh "$HOME/Temp-cut-review-01"
python3 examples/edge/compare.py "$HOME/Temp-cut-review-01"
~~~

| 输入 | 核对位置和预期 | 运行状态 |
| --- | --- | --- |
| [control](input/control.json) | 一条视频和一条音轨，按指定帧抽样，仍需人工复核 | awaiting_review |
| [extra](input/extra.json) | 额外混入第二条音轨，退回装配并复核实际轨道 | blocked |
| [shift](input/shift.json) | 只推迟第 17 帧约 13 毫秒，平均帧率仍为 30。回查该帧 | blocked |

[输入差异](config/variants.json)和[预期字段](expected/results.json)与索引同时锁定。每个变体保留自己的 request.json 和 record.json。blocked 表示实测发现问题，failed 表示没有产生可交接结果。逐项与预期相符才写 comparison.json。所有案例均为合成技术样本。校准音不能证明原话真实，验收仍需本人按原片复核。
