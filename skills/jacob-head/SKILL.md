---
name: jacob-head
description: 根据本期素材、画幅和第一句选择口播或横屏开场，支持独立预览、原声接缝检验、等长画面和分段开幕。
---

独立启动时，从本文件所在目录运行 `python3 ../../scripts/hub.py check-update --quiet`，只提醒，不修改源码。总控已检查则跳过。子流程继承 `JACOB_HUB_UPDATE_CHECKED=1`，离线用 `JACOB_HUB_OFFLINE=1`。无网络时继续本地工作，旧工程保留版本锁。

# Jacob Head · 片头

确认输入画幅、第一句时间和本次授权范围。开头必须看清操作时保留原片。横版三段开幕需要本期主景和九个预告镜头。竖屏按素材选择 07 九镜快切、06 闪现提示、05 文字先行、04 背后大标题、03 缩圈、02 节奏变形、01 缓慢放大。不要叠用。只有用户明确指定时才启用旧版锁场变焦。

按[八款选择表与操作说明](references/opening-tools.md)记录首句依据。首帧要展示操作时保留原画，首句先报数字时优先试 05。可用 scripts/select_opening.py 查看建议，scripts/sample_openings.py 离线复现八款。

- 用 scripts/hero_candidates.py 对照本期封面和抽帧，核实相对来源和时间点。07 与横版用已题字封面时设置 `cover_has_title` 为 true，首镜和开幕后均保持完整，不叠字，不加打字声。
- 默认保留原拍摄背景。如用户要求更换，可用 scripts/clean_presenter.py 和自备背景、可信模型或同步蒙版先生成独立试样。确认窗位、人物轮廓、字幕和原声再重新绑定。
- 取景和标题画面选自用户提供并授权的本期素材。正文稳定，镜头不能裁掉关键操作、人物或标题。若需浅色素墙，先按本期口播配置做独立背景处理，保留原封面构图、字幕与原声。
- 建议从[合成示例](examples/choice/README.md)验证安装，再读[选择、绑定、重放与复核](references/choices.md)。新结果写到工作区独立目录，缺少字体、模型或本期素材时只报告缺项。
- 变焦复验按[成片前复核](references/delivery.md)，试映优先用 [choices.py](scripts/choices.py)，单独变焦用 [run.py](scripts/run.py)。已有项目沿用确认过的开场和版本。确认时检查画面运动、字词可读性、声音衔接与口型。
- 仅交付本地试样和检查记录。延迟开场若改变时长，回到 Cut 重新核对字幕、音频和章点，不能在定稿后直接叠加。
