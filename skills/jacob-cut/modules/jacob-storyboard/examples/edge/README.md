# 两个相同触发词要分清第几次发音

第 0 和第 2 个正文词组同为售前，原话分别始于正文第 0、45 帧。动作允许与原声相差 0.2 秒，真实发音仍须绑定正确的词。

从本模块根目录执行。输出路径必须是新目录。第二条命令只复查原记录。

~~~sh
sh examples/edge/reproduce.sh "$HOME/Temp-storyboard-01"
python3 examples/edge/compare.py "$HOME/Temp-storyboard-01"
~~~

| 输入 | 核对位置和预期 | 运行状态 |
| --- | --- | --- |
| [control](input/control.json) | 第二拍在第 51 帧，距原声正好 6 帧，保留待审 | needs_review |
| [late](input/late.json) | 第 52 帧才动，超过 6 帧。退回分镜 | failed |
| [wrong](input/wrong.json) | 误用第 1 个词组，回查正文词序和真实发音 | failed |

[输入差异](config/variants.json)和[预期字段](expected/results.json)与索引同时锁定。每个变体保留自己的 request.json 和 record.json。blocked 表示实测发现问题，failed 表示没有产生可交接结果。逐项与预期相符才写 comparison.json。所有案例均为合成技术样本。校准音不能证明原话真实，验收仍需本人按原片复核。
