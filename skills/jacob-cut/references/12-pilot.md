# P0.5 单镜试点与工程回退

对应 治理 PRD 第 6 至 13 节。稳定入口为 v9.0.0-p0。试点在 pilot/p0.5-broll，目标为验证单镜可移植性和整片依赖。旧工程保持旧版本，不迁移通过结论。只在新目录初始化 schema 2，versions.lock 保存引擎内容与提交号。所有示例在仓库根目录执行。

## 一套输入，两种调用

参阅 [jacob-broll](../modules/jacob-broll/SKILL.md) 和 [模块手册](../modules/jacob-broll/README.md)。复制整个模块后无需其他 Skill。试点做标题、单笔手绘和声音分轨，其他资产仍走原有步骤。场景不匹配时不套用两个试点的内容。

```sh
B=modules/jacob-broll
F="/System/Library/Fonts/Hiragino Sans GB.ttc"
Q="$B/examples/roles/input/shot.json"
python3 "$B/scripts/run.py" validate "$Q"
python3 "$B/scripts/run.py" select "$Q"
python3 "$B/scripts/run.py" run "$Q" "$STORE" --font "$F"
python3 scripts/workflow.py "$D" pilot "$Q" --font "$F"
```

STORE 是工程外的预览存储，D 是已建工程。真实试用先改成自己的请求并确认正文帧数。本镜正文窗口为 [start, start+frames)，其他时点均从本镜零点起算。两种调用都可加 --dialogue 本镜人声.wav。返回 run 编号。总控的存储目录为 D/pilot。试点不改整片登记，原片初案仍停在草图。

## 正式接入的条件

1. 用 python3 scripts/review_inputs.py "$D/正文.json" 取得 speech-v1 引用。它绑定切点、正文帧数与词表。旧的全文件引用继续严格检查，只有重新核对任务后才能换引用。
2. 使用关系段的实际逐拍草图，任务和分镜仍按 [分镜规则](05-broll.md)。将 pilot 输出中的 input、overlay、keys、paper、sample 五项完整放入对应分镜行的 pilot 对象。row.asset 填计划的 .mov 路径，row.sounds 依次为键音、纸声的两个 .wav 相对路径。新版本用新文件名。镜头必须对应同一 ID、原话、画面时点和时长。
3. 登记 storyboard，核对实际样片、style.json 的 broll 外观、预设和草图后取得对应版本的真实确认。执行 check_plan.py 和总控 approval 检查，登记通过后才能执行 python3 scripts/workflow.py "$D" bind "$RUN"。该命令不会写确认记录，未获批准不得接入。
4. 运行 check broll 并逐镜实看。确认声画后分别登记 broll 和 mix。音响事件通过 row.sounds、镜头区间与分拍进入混音。只调增益写 style.broll.sound 或 style.audio.mix。声音片段不得混入透明轨。逐画幅装配与验收仍遵循原规则。

## 修改预演与回退

准备工程外的候选目录 PROPOSAL，按照工程相对路径只放拟替换的完整文件。impact 在临时目录比较，不登记、不写入候选文件。它预测已登记结果的影响范围，尚未完成的步骤另列。修改前后分别做一次快照。

```sh
python3 scripts/workflow.py "$D" impact "$PROPOSAL"
python3 scripts/workflow.py "$D" snapshot --note "已核实的本次版本说明"
python3 scripts/workflow.py "$D" diff "$OLD" "$NEW"
python3 scripts/workflow.py "$D" restore "$OLD" "$NEW_DIR"
```

快照仅用于独立工程目录，保存工程非隐藏文件与依赖清单，原片按路径和摘要核对，须保留原片。禁止在工程中存储凭证。历史存在 runs/objects，恢复时校验摘要和待办，仅允许新目录。镜头运行保存在 pilot/，单独按模块手册执行 replay、compare 和 activate。整片快照不复制镜头试验历史。[试剪导入工程](17-trial-project.md)恢复时可从原工程取回导入的一个单镜。缺字体或素材先恢复相同资源。已有工程若版本不符，用 versions.lock 的 commit 创建独立 worktree。旧引擎需要保留原片和字体路径。本版新建的工程支持[按文件内容重定位原片](20-resume.md)，仍需核实字体和其他依赖。

文字修正先核词与分镜语义，时间未改不影响进度轨。章名和种子改变时重做相应进度轨。工程 seed 取正文 seed 或正文.ip-seed，使用命令行显式传种子时也应写入正文。单独改竖版不会重置另两版。撤回审核用 invalidate approval。补充同一产物的说明用 complete 追加依据。无关轨道沿用，失去授权不得交付。

## 对照测试

```sh
python3 -m unittest discover -s scripts
python3 -m unittest discover -s modules/jacob-broll/tests
python3 scripts/pilot_benchmark.py --roles "$ROLES" --posts "$POSTS" --font "$F" --v8 "$V8" --output "$NEW_REPORT_DIR"
```

ROLES 与 POSTS 分别是两个既有横版正文，V8 是冻结工作树。用锁定笔路运行两版各三次，并额外验证总控接入。只记录真实素材摘要，不将原片、字体、样片、私有运行记录上传。报告中的生成用时包含不同的封装与校验工作，不能直接推断人工效率或创意质量。
