# 同一声响的复用和重复混入

测试图包含两条音轨，第 0 轨有校准音，第 1 轨为静音。短音效及改名副本内容完全相同。

从本模块根目录执行。输出路径必须是新目录。第二条命令只复查原记录。

~~~sh
sh examples/edge/reproduce.sh "$HOME/Temp-audio-01"
python3 examples/edge/compare.py "$HOME/Temp-audio-01"
~~~

| 输入 | 核对位置和预期 | 运行状态 |
| --- | --- | --- |
| [control](input/control.json) | 第 10、25 帧分别触发，可以复用同一音效 | awaiting_listen |
| [double](input/double.json) | 改名副本也从第 10 帧开始，即使音量不同仍退回混音 | failed |
| [overrun](input/overrun.json) | 在第 89 帧开始播放 80 毫秒，越过第 90 帧。需重查出点 | failed |

[输入差异](config/variants.json)和[预期字段](expected/results.json)与索引同时锁定。每个变体保留自己的 request.json 和 record.json。blocked 表示实测发现问题，failed 表示没有产生可交接结果。逐项与预期相符才写 comparison.json。所有案例均为合成技术样本。校准音不能证明原话真实，验收仍需本人按原片复核。
