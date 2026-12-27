# 口播、字幕与单镜复验

只试一段口播时按这里走。口播结果可以单独交给校词和听审，图解等口播复核无阻断再做。试验只输出原片剪段、独立字幕、对照表和本镜试样，不生成带版式的整片。已有试听资料可以[另建待核工程](20-resume.md)并逐刀复听。最终登记仍由 [工程总控](11-workflow.md)执行。

## 先按问题挑对照

五个专业模块都能复制到别处单独跑。无需聊天记录、个人素材或父工程。先在本模块目录执行以下命令。OUT 使用包外的新目录。保留原报告后，第二条命令可在新会话中复核。

~~~sh
sh examples/edge/reproduce.sh "$OUT"
python3 examples/edge/compare.py "$OUT"
~~~

| 要检查的问题 | 同条件对照 | 出错时先找谁 |
| --- | --- | --- |
| 切进词尾或误删必留原话 | [差 10 毫秒的剪口](../modules/jacob-roughcut/examples/edge/README.md) | 粗剪查原片词序、边界和理由 |
| 同一个声音响两次 | [改过文件名的相同声音](../modules/jacob-audio/examples/edge/README.md) | 混音查原始文件和起始帧 |
| 漏限定、重复词丢失或字幕越时 | [200 与 201 毫秒](../modules/jacob-subtitle/examples/edge/README.md) | 校词查逐条原声、保护词和显示 |
| 同一个词出现两次 | [售前分两次发音](../modules/jacob-storyboard/examples/edge/README.md) | 分镜查词序、原话帧和动作帧 |
| 额外音轨或非等距视频帧 | [第 17 帧局部错位](../modules/jacob-cut-review/examples/edge/README.md) | 装配重出并由实片复核重测 |
| 试点案例适用范围不清 | [单镜案例筛选](../modules/jacob-broll/references/production.md) | 回查授权主体、原问题和同版文件 |

检查 comparison.json 的运行编号、状态和单项摘要。失败变体只有在按预期原因被拦下时才算测试通过。改输入或判断标准必须一起更新 case.json、索引里的摘要、版本与相应预期。维护者在 Cut 根目录执行 python3 scripts/package_modules.py 检查各包脚本。确认公共模板变化后才执行带 --sync 的命令。


实际口播按[本期试剪](14-source-rehearsal.md)进行。
