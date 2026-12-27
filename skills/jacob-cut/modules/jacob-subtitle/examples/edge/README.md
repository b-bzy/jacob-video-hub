# 限定语、同词出现次数和时间误差

字幕从 0 秒开始，第一个词在 0.200 秒出现。刻意保留两个相同的词组检查漏词。

从本模块根目录执行。输出路径必须是新目录。第二条命令只复查原记录。

~~~sh
sh examples/edge/reproduce.sh "$HOME/Temp-subtitle-01"
python3 examples/edge/compare.py "$HOME/Temp-subtitle-01"
~~~

| 输入 | 核对位置和预期 | 运行状态 |
| --- | --- | --- |
| [control](input/control.json) | 误差恰为 200 毫秒，仍列入超过两帧的复核项 | awaiting_review |
| [late](input/late.json) | 只增加 1 毫秒，退回该句 | blocked |
| [lost](input/lost.json) | 删掉第二个售前，退回该句并对照原话 | blocked |
| [qualifier](input/qualifier.json) | 删掉可能，语义发生变化，应补回再审 | blocked |
| [sentence](input/sentence.json) | 改用句级来源，不能产生词级误差或宣布已对时 | needs_word_timing |
| [count](input/count.json) | 压缩口语，保留数量、约数和播放对象 | awaiting_review |
| [exact](input/exact.json) | 漏掉“多”会把约数误作精确数 | blocked |
| [sign](input/sign.json) | 忽略负号会颠倒方向 | blocked |
| [units](input/units.json) | 同一串数字的计量规模改变 | blocked |
| [negative](input/negative.json) | 动词中间的否定词不能删除 | blocked |
| [width](input/width.json) | 全角改半角，数值和单位相同 | awaiting_review |

[输入差异](config/variants.json)和[预期字段](expected/results.json)与索引同时锁定。每个变体保留自己的 request.json 和 record.json。blocked 表示实测发现问题，failed 表示没有产生可交接结果。逐项与预期相符才写 comparison.json。所有案例均为合成技术样本。校准音不能证明原话真实，验收仍需本人按原片复核。
