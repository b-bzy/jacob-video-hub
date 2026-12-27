# Jacob B-roll 0.6 候选

需要逐章处理时，从[全片手写白板](references/whole-titles.md)读取命令与位置约定。批量模式需要 NumPy 和 ffprobe。单镜图解沿用下方入口。


本目录完整复制后即可使用。需要 Python 3.11 以上、Pillow 10 以上、带 qtrle 和 libx264 的 FFmpeg，以及用户有权使用的中文字体。无外部服务。

```sh
F="/System/Library/Fonts/Hiragino Sans GB.ttc"
D="$(mktemp -d)"
python3 scripts/run.py run examples/roles/input/shot.json "$D" --font "$F"
# R 为上一步输出的 run 编号，B 为重放后编号
python3 scripts/run.py verify "$D" "$R"
python3 scripts/run.py replay "$D" "$R"
python3 scripts/run.py compare "$D" "$R" "$B" --video "$D/compare.mp4"
python3 scripts/run.py activate "$D" "$R"
```

run 可加 --dialogue 本镜.wav，必须从本镜零点开始。每次生成 runs/编号 下的 preview.mp4、overlay.mov、keys.wav、paper.wav、events.json、still.png、input.json、run.json。字体和输入音频按摘要保存在本地 objects/，整个目录仅在有权的设备间迁移。运行记录包含依赖与来源，分享前检查权限。

replay 加 --input 新请求.json --reason 修改理由 可做局部改版。升级后用 --upgrade --reason 版本变化原因 并检查差异。旧版本必须恢复原脚本和依赖才能 verify 或 activate。activate 写 current.json，未选择时保留所有运行。工程接入必须走总控的 pilot 和 bind。

只升级音效可运行 python3 scripts/run.py replay "$D" "$R" --upgrade --sound-only --reason "复核纸声和口播轻声"。原运行与画面保留，旧声音复核结果不再沿用。

运行 python3 -m unittest discover -s tests 做离线回归。其他平台可通过 JACOB_FONT 指定中文字体。技术验证只覆盖程序生成的声画轨。
