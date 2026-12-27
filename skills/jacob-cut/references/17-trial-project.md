# 从单镜试剪另建待核工程

用于总控候选版的单镜复验。原录屏或同版混音成片、[三画幅试剪](14-source-rehearsal.md)、同次 rehearsal_evidence 复核目录和字体都要保留。本入口只适用于三种画幅齐全、独立线稿、主板重排、未经批准的试剪。上下分区与右上试排仍按[专门说明](15-phone-study.md)独立比较。

## 准备素材

在锁定的候选目录执行。D 使用全新路径，TRIAL 是含 test.json 的试剪目录，PROOF 包含待审版本.json 与复验结果.json。ORIGINAL 对应当时的源视频，FONT 对应当时的字体。预览和高清分别建工程。

~~~sh
python3 scripts/workflow.py "$D" stage-trial --render "$TRIAL" --proof "$PROOF" --source "$ORIGINAL" --font "$FONT"
python3 scripts/workflow.py "$D" trial-status
python3 scripts/workflow.py "$D" status --json
~~~

- 按运行编号、原片摘要、试剪成片、逐句起止帧、底片、单镜输入、草图、动作和任务版本逐项核对。混音版按同版整镜处理，原稿句级字幕不能冒充逐词对齐。有独立人声才复制人声轨。
- 按正文重新生成三个进度轨。检查字体、种子、动作、字号模式、文件摘要，按章首、前一帧、章中和最后一帧解码比对。试剪回迁还要求与试剪的三个 MOV 各自逐字节一致。正式工程使用本引擎生成的进度轨，旧工程按原锁恢复。
- 总控在 pilot 内从单镜输入和原始资源重做样片。比对关键帧、笔路、声音、静帧、压缩音视频流和每包时间戳。只允许预览 MP4 的 btrt 平均码率字段变化及对应的事件附件摘要更新。若有其他差异，先检查输入、引擎和环境，保留两版重新测试。
- 查看试剪导入.json 中的来源、旧版与新草稿摘要、进度轨、单镜编号和封装差异。trial-status 按导入档案核对，修改之后用 status 查看实际待办。导入不带入任务锁、正式资产、验收、混音、成片或确认，不会代填阶段已完成。原始目录保持原样，失败不留下半份工程。

## 复核与恢复

按[工程说明](11-workflow.md)从 roughcut 核查。先核原话和删留，再决定是否锁定任务与送审。只有混音成片时，若不能取得人声原轨，应保留音频环节待办。试剪单镜只供预览，获真实授权后才能另行绑定。

~~~sh
python3 scripts/workflow.py "$D" snapshot --note "保存本轮试剪输入与待办"
python3 scripts/workflow.py "$D" restore "$SNAPSHOT" "$NEW" --include-trial-pilot
python3 scripts/workflow.py "$NEW" trial-status
python3 scripts/workflow.py "$NEW" status --json
~~~

快照仍按[原有机制](12-pilot.md)独立保存。默认恢复不带 pilot 历史。选项 --include-trial-pilot 从原工程的 pilot 单独核验并取回导入时的一个镜头和必需资源，不复制其他试验、运行指针或确认。源文件丢失、项目不符或材料损坏时停止恢复。若原试剪完整，也可重新 stage-trial 建立另一份未登记工程。
