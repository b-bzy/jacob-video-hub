# 风格与背景板

由 jacob-layout 统一管理视觉，jacob-cut 只保存本期选择。换风格先改工程 style.json 中 layouts 对应的 vertical、xiaohongshu、horizontal 配置，保留原时间表。新工程模板见 [style.json](../presets/style.json)。

| 设置 | 可选值与使用条件 |
|---|---|
| strategy | semantic 使用逐段构图。旧工程不自动迁移 |
| background | auto 按章累计讲解、桌面演示、手机演示画面占用帧数，最长者决定底板。P4 和 P5 不投票，同长优先白板，其次桌面。也可直接指定下表中的一种，固定该画幅全片 |
| wallpaper | 默认 waves-arctic。只在桌面背景生效。ID 必须来自[本地索引](../assets/oil-video/index.json) |
| palette | yellow-blue 用蓝色强调当前步骤或结果，淡黄只给待比较项或一个提示。黄底用深色字。native 沿用素材原色，外加注解跟随主色。勿给原截图改色 |
| caption | shared 在演示模式与竖版上下模式让人像贴左下，字幕排在旁边。长句、双语或单位太长先按语义拆句，仍拥挤改 separate，让字幕独占整行，人物上移。整版稳定，不能逐句跳位 |

## 先选一张底

- **freeform-canvas 无边白板**。知识解释、流程和复盘。白底浅点阵，预览点距约 40 px。关键词与图形共用一个对齐边。原图已有网格时别叠第二套。只在必要时出现一块白色面板，避免满屏卡片、厚阴影和第二个标题。
- **macos-desktop 桌面**。软件、代码和作品演示。默认冰蓝 waves-arctic，暖色材料可用潮汐 fold-tide，深色编辑器可用石墨 ribbon-graphite。壁纸居中等比铺满，窗口边缘轻阴影。原录屏已含标题栏或壁纸时只使用一次，不伪造系统按钮。细小操作优先放大，不能为了露出壁纸牺牲证据。
- **ios-mobile 手机通栏**。应用、消息和触控路径。白色底，保留原生界面，撤掉手机外壳和额外桌面。当前触点或目标行只强调一处。
- 通用版语义布局默认 `progress.style=slim` 和 `progress.visibility=scene`。可指定 `line` 为线稿和所有短章名保留独立区域，指定 `always` 让导航常驻。仅 `scene` 可在 P4、P5 局部收起，整片只有 P4、P5 时仍显示导航。只有明确要求无导航才设置 `progress.style=none`。在本期 `style.json` 顶层指定 `progress`。换款后重新生成版式，查看每个画幅的 `progress_bar` 和各镜 `show_nav`，确保人像、正文与导航互不遮挡。
- 一个章节保持一套背景。优先用版式变化引导注意力。章内只有短暂手机画面时，不需要连换两次底。字幕常规单行，深浅随背景，复杂纹理在字后局部加衬底。播放器原生白字也要检查。

## 资源来源

参考 [Oil Video 免费风格](https://github.com/oil-oil/oil-video/blob/main/README.zh-CN.md) 的[无边白板](https://github.com/oil-oil/oil-video/blob/main/skills/oil-video/styles/freeform-canvas/VIDEO_STYLE.md)、[桌面](https://github.com/oil-oil/oil-video/blob/main/skills/oil-video/styles/macos-desktop/VIDEO_STYLE.md)与[手机](https://github.com/oil-oil/oil-video/blob/main/skills/oil-video/styles/ios-mobile/VIDEO_STYLE.md)。本地只使用视觉规则与 12 张[原版程序化壁纸](https://github.com/oil-oil/oil-video/blob/main/skills/oil-video/kit/wallpapers/wallpapers.json)，无需另装 Oil Video。随壁纸保留 [MIT 许可](../assets/oil-video/LICENSE)和校验值，传播资源时带上许可。
