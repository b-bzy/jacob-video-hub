# 换会话、找回原片和恢复工作

已有工程从这里开始。先定位锁定程序、上次动作、当前待办和复听片段，再决定是否重做。只读检查不改变旧目录，不拉取主分支，不写签收。使用 Python 3.11 以上，口播导入还需 FFmpeg、ffprobe 和 NumPy。所有例子在候选 Cut 根目录执行。

## 1　确认该用哪个版本

```sh
python3 scripts/resume.py "$D"
python3 scripts/resume.py "$D" --json
```

- schema 1 没有版本锁。P0 和后继提交 e0e9539 使用同一工程格式。带 semantic 策略的工程需要 e0e9539 及其配套依赖，缺失时退回。其他旧工程默认使用 5b459aa 做兼容检查，若知道采用的是后继提交，可用 --engine 指定对应的干净检出。version_locked 为 false，basis 会标明按配置识别、显式指定或默认兼容。这里能确认实际用于检查的版本，无法证明创建工程时用的版本。
- schema 2 优先使用 versions.lock 指定的干净 Git 工作树。同一仓库注册的检出目录可自动定位。主项目中的 Git 子模块先核对技能根目录本身。Git 有时只列出 .git/modules 下的管理目录，须由 Git 还原它指向的实际目录，再核对所属仓库、提交和未提交变更。不要把管理目录当成 --engine。若使用另一份已知可信的克隆，加 `--engine "$CUT"` 选择同一提交。程序不会从工程文件读取可执行入口。没有匹配的提交时，先另建工作树再重试。v8 用于历史方法对照，没有工程总控。
- 完整离线副本可从该副本执行 resume.py，按当前代码的 release 和 content 核对。结果标记 content，此时只证明运行内容匹配。代码、规则、总入口和交接规范一同锁定。复制时带齐 references、modules、assets 和 docs，不能单独带走启动脚本。
- 看 engine 和 command，用返回的实际引擎执行后续命令。last 是最后登记，passed 是当前仍匹配的步骤。先解决 source 和 resource_issues，再按 next 和 actions 处理。缺字体、样帧或声音时，问题须定位到具体字段和使用阶段，不能静默改用替代品。
- 原片有时只能确认文件存在。present_unverified 表示旧版未保存能查证的摘要。若有当次的单镜记录或项目快照，可显式提供 `--evidence "$PROOF"`。单镜须核对工程、运行编号、时间范围、原话片段和产物。快照须有相同工程与版本文件，且能核对快照索引。无对应证据时保留未核实。
- unavailable 会以 2 退出，提示先找回原片。命令只读。缺依赖、引擎不符或历史证据不符也会退回。识别了文件不等于听过内容。

## 2　原片移动，内容没有变

本版新工程在初始化时将原片 SHA-256 保存到 project.json。剪辑表继续对应原来的素材标识。物理路径变化时选下面一种。仅在明确要重新定位时执行。

```sh
python3 scripts/workflow.py "$D" link-source "$LOCAL_RAW"
python3 scripts/workflow.py "$D" status --json
```

这个命令只更改本机的 source.local.json，在 runs/locations 留原路径和新路径。逻辑原片、正文、状态和媒体不会改写。目标须在工程外。重复指向同一位置不重写。若原文件被替换，先恢复相同内容。确实要换另一条原片时另建工程并从粗剪复核，不能借重新定位沿用旧决定。

从快照另建副本时可直接提供新路径。

```sh
python3 scripts/workflow.py "$D" snapshot --note "记录本次版本及尚待复听的切口"
python3 scripts/workflow.py "$D" restore "$RID" "$NEW" --source "$LOCAL_RAW"
python3 scripts/resume.py "$NEW"
```

RID 取自原快照。源工程、runs、历史记录、所选运行和所需的原片都要保留。原片路径不变可省略 --source。恢复前核对索引、对象、工程身份、历史前缀、各阶段状态与待办。快照后的退回继续生效，返回 recheck 和 recheck_approval。即使退回后又核过新稿，也不能将新稿的结论倒填到已退回的旧快照。丢失原始记录时先恢复证据。跨设备需要同版依赖和可用资源，本命令只重定位原片。

以上写命令仅适用于支持它们的项目版本。旧版本不自动改锁。旧版试剪可按下一节另建新工程，保留原件。

## 3　把一段口播带到新工程

适用[原片口播试剪](18-dialogue.md)输出的单段目录。输入包括原片、试听记录、原始请求和五步运行资料。先用原试剪的锁定版本做独立核查，再用本版核对逐刀声画、原声词组和显示字幕。无需版式或图解产物。

```sh
python3 scripts/workflow.py "$NEW" stage-dialogue --source "$LOCAL_RAW" --voice "$VOICE" --visual-mode screen_plus --goal subtitle
python3 scripts/workflow.py "$NEW" dialogue-status
python3 scripts/resume.py "$NEW" --json
```

- VOICE 是含试听记录.json 的目录。原版引擎若在另一份可信检出中，加 --engine。默认采用原试剪字幕，若已有校正显示稿可加 --srt。仍要通过原保护词、限定语和时序检查。缺原始运行、被替换的文件、误删限定词或带入批准时，另建过程整体退回。
- 默认委托到字幕。按实际范围填写 --goal、--visual-mode 和 --canvas。工程采用 preview。复制底片、人声、正文和所选 SRT。备查中留试听原片段、原字幕和逐句依据。未复制旧签收、任务锁、已混音轨和成片。导入只检查资料，所有阶段从未登记状态开始。正文.json 始终是唯一编辑时间表。
- dialogue-status 复核初始导入版，逐刀重测画面、声音与当前原片。对新正文或校词修订，回到 status 和对应的 check。档案是旧版证据，禁止改写为修订结果。
- 听审时跟随 listening 的秒数。每个剪口前后各约 1 秒，并含开头和结尾。片尾时点等于时长，是不含尾区间的右端。正文、底片、人声或备查副本变了，旧复听点会被标为 stale。先为新稿重建试听，不把旧意见迁给新片。

要对照剪前和剪后，按[逐刀复听](21-audition.md)生成录音与删词清单。

## 4　复现错误和回退

```sh
python3 -m unittest discover -s scripts -p test_recovery.py
python3 -m unittest discover -s scripts -p test_dialogue_replay.py
python3 -m unittest discover -s scripts -p test_project_approval.py
```

使用临时合成片测试缺源、换盘、历史异常、字幕与音轨撤回、伪造签收和问题片段更新。没有用户决定。回退到原项目时使用原引擎及原始资料，保留新旧两份结果。其他快照和单镜说明见[试点操作](12-pilot.md)。
