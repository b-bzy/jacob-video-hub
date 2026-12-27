---
name: jacob-cover
description: 给本地口播或录屏制作三张平台封面和一张独立竖版首帧，按标题、内容板和风格素材分层排版。
---

# Jacob Cover

首次进入本次任务时，在本目录运行 `python3 ../../scripts/hub.py check-update --quiet`。若总控已检查，沿用本次结果。离线继续。仅提示可用版本，不自动更新代码或替换旧工程。

## 本地试跑

Python 3.11+ 与 Pillow 10+。选择**不存在**的演示输出目录，避免覆盖上次结果。

```sh
python3 tools/studio_demo.py "封面试排"
```

示例默认使用 Studio 的几何摄像机占位图、四张合成背景和开源字体。展示构图，不使用私人照片、商标或联网生图。若需测试总控的复算，在首次生成时再传 `--video "测试母版.mp4"`，示例会调用总控的 draft-render 生成试排记录。随后在本目录执行 `python3 ../jacob-video-production/scripts/cover_contract.py draft-verify "封面试排"`。

## 制作自己的封面

1. 先核对本期自有或获准使用的原片、可见内容和标题。用户还没有定稿标题时沿用作品名，标记 `title_source=project`、`draft=true`。只有本人确定原文才使用 `title_source=author` 和 `draft=false`。标题可断为两行，连读后逐字一致。
2. 在作品的封面过程目录另建版本目录，以 [示例配置](config.example.json) 为模板写入 `config.json`。设置本期 video 的绝对路径和 video_sha256。使用 Studio 或作者自有的完整风格包，保留该包透明前景、背景、字体与配色。用户设置与真实素材放在个人环境，勿提交公共源码。轮播记录留在本机。已有工程以原版本和已选风格为准。
3. 采用两行标题、三点窗口栏、可读的内容板和右下前景。清单需要 2–6 行，每行包含编号、双字主词和不超过 12 字的说明。也可选择关系图或已获授权的本地图片。仅让背景铺满，标题、窗口和前景按各画幅重新布局。
4. 正式交付用 `python3 ../jacob-video-production/scripts/cover_contract.py render "本期封面目录"`，再改为 `verify` 复核。试排使用 `draft-render` 与 `draft-verify`。分别核对 16:9、4:3、3:4、9:16 的实际成图和缩略图，检查错字、遮挡、比例与标题来源。
5. 把四张同一版本的 PNG 交给 [Publish](../jacob-publish/SKILL.md)。横版、3:4、9:16 用各自 PNG 写入首帧，4:3 用于独立平台封面。核对第二帧和正文时间偏移，禁止用旧图冒充本期定稿。制作或验收封面不授权外部上传。
