# 三画幅版式的单独执行与交接

## 使用前

1. 整片的正文时钟和分镜由 Cut 维护。Layout 只计算一个画幅的一组坐标。已用固定 A、A+B 的旧稿继续走 [v1](fixed.md)。只试分镜或排版时直接使用下方命令，不需要其它技能。
2. 对照[案例索引](../examples/index.json)选取场景、原话关系、画幅和信息密度相近的一至三条，写明选择原因与不能沿用的部分。没有已确认的对应案例时只交待审样片。
3. 输入格式参考 [demo.json](../examples/semantic/demo.json)。明确帧率、正文帧数、章点、场景编号、原话、范围、观看任务、退出条件和需出镜的人像宽高。秒数可用有理数字符串，按最近的正文帧投影。起点从 0 算，区间左闭右开，连续覆盖。原话和语境在有原片的工程里核对，单独给一句文字无法证明说过这句话。
4. 先读[观看任务](semantic.md)再读[视觉规则](style.md)。用户给出固定排法或明确位置时以本期要求为准。预览实测人像保持原宽高比和轮廓。素材已带不可分离的人窗时，不要重复叠人。精看与转章收起真人窗，导航遵循本期显隐设置。不能把状态栏当作可放置字幕的额外区域。

## 复现一版

从技能根目录用 Python 3.11+ 运行。OUT 为已经存在的外部空目录。可用 --style 指定本期完整风格副本。先以示例跑通，再换成真实输入。

~~~sh
python3 scripts/run.py bind examples/semantic/demo.json "$OUT/request.json" --case seven-scenes --reason "同一段话检查字幕和人物在切换前后的位置" --view vertical --profile preview
python3 scripts/run.py validate "$OUT/request.json"
python3 scripts/run.py run "$OUT/request.json" "$OUT/a"
python3 scripts/run.py verify "$OUT/a"
python3 scripts/run.py replay "$OUT/a" "$OUT/b"
python3 scripts/run.py compare "$OUT/a" "$OUT/b"
python3 scripts/run.py check-review "$OUT/a" "$OPINION"
~~~

用 xiaohongshu、horizontal 分别检查另外两版。高清坐标用 master。只改一版的字幕槽或背景时仅重新绑定该版。首次安装也可用[六组完整回归](../examples/regression/README.md)。将本包与同级 Cut 配套使用时，沿用相同输入和脚本。仅 Cut 能在工程内接收版式。

## 看图和复验

对照版式.json 与 result.json 里的检查帧。record.json 绑定本次输入、Skill 版本、环境、输出摘要和父记录。单独复验会按请求重算坐标，不能只改文件摘要。模板、壁纸或规则与记录不一致时，按记录恢复到对应版本。需要比较新版本时另开目录，保留原图。

~~~sh
python3 scripts/layout_preview.py "$OUT/a/版式.json" --canvas vertical --frame 360 --presenter "$PERSON" --content "$SCREEN" --caption "打开桌面的项目" --font "$FONT" --guides --output "$OUT/frame-360.png"
~~~

静帧依赖 Pillow。原图、实际字幕字号、真实窗口和背景一同核对。缺人像或画面会输出占位符，只能用来核框。指定字体缺失时补回原字体。长字幕优先按原意拆句，再考虑本版独占字幕行。位置、颜色和留白都不改变正文时长。

[复核记录](../schemas/review.json)中的 run_id 和 result_sha256 从 record.json 的 id 与 outputs 取值。检查 presenter、captions、focus、navigation。实看首中尾、章点、换版两侧和最长台词。记录哪一帧错了、谁来改、怎样复验。reviewed 只表示本次查过，独立工具不登记整片通过。实际目标 App 的控件、播放模式和可读性还须真机检查。
