# 独立复听一个剪口

适合检查误删、录屏音轨延迟和过快的衔接。这个例子只有一条校准信号，不能评价音色或字句。依赖 Python 3.11+、FFmpeg、ffprobe。只需本模块的目录。以下命令在模块根目录执行，工作目录要用新名字。

~~~sh
D="$HOME/Temp-audio-cuts-01"
python3 examples/cuts/make.py "$D"
python3 scripts/run.py validate "$D/request.json"
python3 scripts/run.py run "$D/request.json" "$D/first"
python3 scripts/run.py run "$D/request.json" "$D/second"
cmp "$D/first/result.json" "$D/second/result.json"
python3 -m unittest discover -s tests -p test_audition.py
~~~

看 first/复听.md 的第 1 刀。原片 1.200 秒到 1.700 秒已删去，剪后在第 36 帧衔接。首尾另有两处，共三处、七条 WAV。两次独立运行的录音与结果应该一致，record.json 运行编号不同。出现变动时先看输入摘要、原片时间、音轨编号与工具版本。样本词组只代表位置。

## 用自己核过的资料

把同一次粗剪的编辑表和原声词组、人声及原片按[生成范例](make.py)交到 request.json。[输入约定](../../schemas/input.json)列出类型。输入路径按执行时目录解释。校对时不引入混音、显示字幕或过往批准。

| 字段 | 内容 |
| --- | --- |
| source、track | 未剪原片及其音频流序号，从零开始。画面起点须为零，音轨延迟保留 |
| media | 剪后的 48 kHz、24 位单声道或双声道 PCM 人声，长度与正文总帧相符 |
| fps、frames | 正文帧率字符串和整数帧数。支持 30000/1001 等分数帧率 |
| edits | 已核定的源秒 in、out，speed，正文半开帧区间 body_frames 和删留理由 reason。按源时间排列，正文连续 |
| words | 正文秒数上的听辨词组。没有词组时给空数组，必须回听。禁止用精简字幕替代转写 |
| deletions | 原片时间上的已登记删词，只列本次内部间隙中的条目。保留原始词序 index、原词 word、删留理由 reason、原片秒数 in 和 out。无记录给空数组 |
| binding | 来源和剪后人声 SHA-256，以及 track、fps、frames、edits、words、deletions 的合并摘要。按示例使用 Python JSON 排序键名，默认空白，UTF-8 字节。不得从被替换的输入临时更新以绕过旧证据 |

接入时先核实工程和素材身份。独立运行只校验输入一致性，不能证明两段录音确实对应，需由总控另行对源。若已有工程，应使用总控从原版口播证据生成输入。不同工程即使音频相同也不沿用评价。

## 结果和退回

原声按原速保留删去段和两边各一秒，剪后按正文帧向两边各取约一秒。首尾取可用范围，邻近剪口可重叠。无间隙时没有删去段录音。全部窗口输出 48 kHz 双声道、24 位 PCM，单声道按 FFmpeg 默认声道映射转换。result.json 的 span 和 source_samples 以采样点计，左闭右开。记录另含 WAV 文件和 PCM 内容摘要。短片或源录音接近末尾时窗口会缩短。

删去段每 10 毫秒计算双声道 RMS，末尾不足 10 毫秒按实际长度。activity_ms 只累计超过 −30 dBFS 的时长。高值优先听原话和操作声，零值也要复听气口和轻声。剪完先听整段，再逐刀听前后，最后回到整句。若断字、限定词丢失或改口不完整，记下剪口、原话、原因和需要修改的区间，退回粗剪另建运行。不要在音频步骤移动剪口。

把音轨编号、删词时点、倍速或文件内容改掉，沿用旧摘要会被拒绝。即使重新准备同名输入，删词落入保留段、正文断档和时长不符仍会被拦截。检查旧运行要使用对应版本。生成包的状态为 awaiting_listen。
