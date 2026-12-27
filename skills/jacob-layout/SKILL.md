---
name: jacob-layout
description: Jacob 口播、录屏和知识视频的三画幅排版。根据台词切换 A-roll、B-roll 与真人小窗，选择无边白板、桌面壁纸或手机背景，计算抖音 9:16、小红书 3:4、YouTube 16:9 的位置和字幕避让。也支持旧 A / A+B 固定版式。
---

独立启动时，从本文件所在目录运行 `python3 ../../scripts/hub.py check-update --quiet`，只提醒，不修改源码。总控已检查则跳过。子流程继承 `JACOB_HUB_UPDATE_CHECKED=1`，离线用 `JACOB_HUB_OFFLINE=1`。无网络时继续本地工作，旧工程保留版本锁。

# Jacob-layout

新建知识口播与教程优先用 **semantic**。它将“看谁、何时换”和“背景、颜色、窗口位置”分开。只改风格不动台词和切点。已确认的项目保留原选择。用户指定固定 A 或 A+B、旧工程沿用单份竖版 JSON 时，只读 [v1 固定双区](references/fixed.md)。旧版的 432 方窗、固定右上和整片不换版仅适用于 v1。

## 选择和交接

1. 接到整条视频时由 Jacob-cut 管理原声、时钟、证据、确认与输出。单独做设计或试排时可在本目录独立运行，勿据此签收成片。
2. 选镜头先读[台词与交接](references/semantic.md)。同一任务可跨多句。每段写 mode、原话和退出条件。先确认有真实素材，别把软件名称自动当作操作。真人小窗沿用**输入比例与原轮廓**，同一任务不换角。提问、关系图、结论若属于同一任务，在相邻 P2 镜上显式填写相同的 group，按[连续对照](examples/semantic/group.json)试排。
3. 选视觉再读[风格与背景板](references/style.md)。默认整章稳定，黄蓝只分主次。优先看清主体，保留一处主要运动。不要在截图已有的界面、头像、字幕或桌面上重复套壳。
4. [三画幅位置](presets/geometry.json)按竖屏两版、常规横屏分别计算。拍摄画面与插入内容以真实窗口为准，确认鼠标轨迹、人脸、数字单位、标题和台词可读。各平台遮挡范围是试排假设。未在目标 App 核过首中尾、交接和最长字幕，标“真机待复核”。
5. 进入 Cut 工程时用[项目风格快照](presets/style.json)，按 Cut 的 01、04、05、06 步骤走。分镜的 composition 是观看任务，原 pick、layout、素材和审批规则继续有效。不要把位置框当成 B-roll 计时。
6. 通用版语义布局默认 `progress.style=slim` 和 `progress.visibility=scene`。可指定 `line` 为线稿和所有短章名保留独立区域，指定 `always` 让导航常驻。仅 `scene` 可在 P4、P5 局部收起，整片只有 P4、P5 时仍显示导航。只有明确要求无导航才设置 `progress.style=none`。

## 单独试排

### 一键查看四格示例

以下两条命令仅绘制合成示例，不读取真实作品。使用完整工具包内 Studio 的开源字体。选择包外已有父目录下两个尚不存在的输出目录。

~~~sh
python3 -B scripts/four_panel.py ~/layout-fixed --mode fixed
python3 -B scripts/four_panel.py ~/layout-semantic --mode semantic
~~~

分别查看 `四格对照.png`、四张单图和 `布局.json`。上排 9:16，下排 3:4。固定版左右比较 A 与 A+B，语义版按随包示例比较精看 P4 与讲解 P2R。两版均调用对应布局计算器，真机遮挡及本期视频需另行复核。

### 按本期内容试排

需要对照、重放、复核或接入 Cut 时用 [独立执行与交接](references/delivery.md) 的 [run.py](scripts/run.py)。按[案例索引](examples/index.json)先选观看任务，再看对应画幅。新结果交到包外新目录，遇到未核原话、素材或窗口时只记待审。下方命令只看位置。

使用 Python 3.11+。计算坐标仅需标准库，生成静帧需要 Pillow。以下从本 Skill 根目录执行。

```sh
python3 scripts/semantic_layout.py examples/semantic/demo.json --profile preview > /tmp/jacob-scenes.json
python3 scripts/layout_preview.py /tmp/jacob-scenes.json --canvas vertical --frame 360 --guides --output /tmp/jacob-shot.png
```

替换[示例](examples/semantic/demo.json)的时钟与分段，按需要指定 --style。静帧可传 --presenter、--content、--caption，缺素材的区域只画定位标记。加 --background-only 可单独生成底板。输出选择空闲路径。旧版计算器 jacob_layout.py 保持原接口。
