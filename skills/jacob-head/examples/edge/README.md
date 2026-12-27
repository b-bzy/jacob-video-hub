# 片头窗口与正文长度

从 Head 根目录执行 sh examples/edge/reproduce.sh "$OUT"。在新目录生成一段 3 秒、90 帧的合成测试图和校准音。执行 python3 examples/edge/compare.py "$OUT" 可以只读复查。查看[测试输入](input/plan.json)、[素材参数](config/sample.json)和[预期结果](expected/result.json)。

| 变体 | 应看到的结果 |
| --- | --- |
| control | 60 帧样片，正文仍为 90 帧。第 45 帧回到原画，声音取原片前段 |
| short | 44 帧在变焦完成前结束，退回 |
| mismatch | 误报正文 91 帧，退回 |
| replay | 独立运行编号，音视频摘要一致，未写入审批 |

这是合成测试，不能用来判断真实作品是否适宜变焦。
