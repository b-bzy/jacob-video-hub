# 口播精剪与三轮听审

## 先听录音，再读词表

工程内以 48 kHz 采样时间定位，核心窗口连续覆盖全片。每窗 20 秒，两端各保留最多 1 秒上下文。可用能接收音频的助手逐窗听，也可以戴耳机人工听。只读到了文字、音量曲线或候选表时，保留未听状态。录屏开头、结尾、句子中段和没有候选的窗口都要听完。

| 环节 | 查什么 | 怎么处理 |
| --- | --- | --- |
| 原声 | 转写省掉的嗯、啊、呃、额，邻词起音，异常长的短词，重复起句，空等、吸气和键响 | 先完整听句子。逐字核对 ASR 和原话，实际删段按原片秒写入保留表。 |
| 粗剪 | 漏剪、重复、卡顿，接缝的字尾与下一字起音 | 听底片全程，再听每刀及删除段。残留交给粗剪重做，旧时间表不继承审核。 |
| 实片 | 键声、纸声和系统回放遮盖弱读，压缩编码后是否仍有漏音 | 每个实际交付画幅单独听。键声过响只调整音效，误删先恢复原片。 |

「这一套、一整套的」可接成「这一整套的」。「去提心、提升一下」可接成「去提升一下」。听清共同前缀后在音节间试接。保护回应、引用、修辞重复、数量、程度、否定和条件。举例说，「嗯，对」「慢慢来」「可能只有两次」和「金额」「额度」都有实际意思。遇到「呃，Skill」要慢听 /s/，不能剪成 kill。屏幕操作的点击、结果、阅读时间与换气同样需要保留。

## 工程用法

从 Jacob Cut 根目录执行。已有工程沿用 versions.lock 的引擎。下列命令分阶段运行。

~~~sh
python3 scripts/workflow.py "$D" dialogue-scan source
python3 scripts/workflow.py "$D" dialogue-finish source
python3 scripts/workflow.py "$D" dialogue-scan rough
python3 scripts/workflow.py "$D" dialogue-finish rough
python3 scripts/workflow.py "$D" check roughcut
python3 scripts/workflow.py "$D" dialogue-scan final
python3 scripts/workflow.py "$D" dialogue-finish final --canvas vertical
python3 scripts/workflow.py "$D" check review:vertical
~~~

- source 在选定人声轨上运行，优先读取原片词表.json，其次用备查/粗剪请求.json。可用 words 数组或 segments[].words。若 ASR 以起音为零，在 source 阶段传 --offset 秒数。没有词表也要听全轨。已有录音和相关人工判断的先后次序不可颠倒。
- rough 对底片.mp4 扫描，按正文时钟听，不混键音和音乐。原声和粗剪未有同版记录时，正式母版的粗剪、合成与出片流程不能登记粗剪完成。只做技术预览的工程不取得正式验收。
- final 使用各画幅的审看.mp4。单个画幅可加 --canvas。正式交付另核编码成片和首帧增量。更换原片、声轨、词表、剪口或编码文件时，核对变化并用 --rescan 归档旧记录再重听。
- 全段听审/source、rough 和各画幅子目录中都有 index.json 与 review.json。默认提供分窗 WAV。--index-only 仅适用于能按 listen 区间直接播放对应媒体时。跨窗事件在后续窗口的 continued 提示。候选指向复听范围，实际切口不要采用 ASR 估算的字内位置。

## 怎样填记录

记录真实 reviewer。逐窗听完才填 heard 为 true。每窗 note 写下听到的内容、时点和处置。禁止统一填充。逐条填写 candidates 的 decision 和 note。原片可填 keep、cut，粗剪与实片通过只允许 keep。选择 cut 时在候选中写 cut 数组，给出删去的原片起止秒。已登记删除的区间仍出现在实轨时验收退回。

粗剪或实片中听出漏剪，哪怕没有对应文字，也在相应窗口写 result 为 fix，在 fixes 数组中逐条登记。只有当声音、字界、操作和应保留的部分都已核对后才设两个布尔值。时间从所听媒体零点计算，不从窗口起点算。下面是演示结构，数值仅适用于示例。

~~~json
{
  "kind": "filler",
  "in": 0.7,
  "out": 1.06,
  "heard": "嗯",
  "reason": "停顿里的垫音，保留上下文",
  "remove": [],
  "edges_heard": true,
  "operation_safe": true
}
~~~

kind 可为 filler、repeat、restart、pause、breath、click。remove 是确实被删的原声词序号，从零开始。ASR 漏了这段时留空。需要用更细的原片词表时先按实听标定，不能均分一整句猜测字界。自然口误连读只有逐音核对并填写 connected 为 true 和 slow_check 的慢听记录后才尝试更窄的接缝。响亮边界、跨刀、误剪、限定词冲突或操作缺失先退回。读音模糊时保留原声，并换更合适的切点。响度、瞬态和过零率只提供线索。

## 返工和交付

实听人或执行助手每轮完成听审即运行 dialogue-finish。有安全而且定位明确的残留时，从原片重新生成一轮底片，输出至本工程的口播返工目录。每轮重新计算帧数、词序、剪辑表和复听窗口。旧成片、原片与旧判断都保留。新一轮必须重新完整听，不允许自动填通过。更新字幕、章节、口型、进度条、图解、键音和混音，装配后再核实每个交付版。仅写 fix 而没有可靠边界时会停止出片，回听处理，避免猜切。重复使用同一份返工记录不会反复删除。

成片录音不同于底片，不能只凭一处 5–15 秒试听或一次响度合格就登记整片已复核。检查命令会按实际媒体重扫。独立执行脚本与正式验收相互区分，真实设备检查、分镜批准与发布权限保持独立。
