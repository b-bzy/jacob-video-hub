# Jacob 视频制作系统

一套面向口播、录屏教程和产品演示的本地剪辑工作流。你提供素材和表达意图，系统把剪口、字幕、画面、声音和封面放在同一条正文时间轴上，分别排出横屏和两种竖屏。想单独校字幕、做封面或接着剪旧工程，也可以直接调用对应模块。

> **开源 · MIT**　[许可全文](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)。可用于个人和商业项目。已有独立许可的组件依各自条款使用。

[下载 v0.2.0 完整包](https://github.com/b-bzy/jacob-video-hub/releases/download/v0.2.0/jacob-video-hub-0.2.0.zip) · [稳定版本与变更记录](https://github.com/b-bzy/jacob-video-hub/releases) · [使用前准备](#开始前准备什么)

## 先选你要做的事

| 需要 | 给支持 Skill 的助手的第一句话 |
| --- | --- |
| 体验一个示例 | 用内置测试画面演示文字片头，只输出本地预览。 |
| 剪一条完整视频 | 用 Jacob 视频制作系统处理我指定的录屏。先展示操作结果，保留我为什么做它的背景。输出三种画幅、配套封面和文案，只保存在本机。 |
| 先看粗剪 | 只剪无意义的重复和长停顿，保留原声，给我剪辑表和底片就停。 |
| 继续旧工程 | 先检查这个工程上次用的版本，列出缺失素材和待办，保留已确认的剪口。 |

## 模块一览

```text
Jacob 视频制作系统 · jacob-video-production
├── Jacob-cut            剪辑总控
│   ├── Roughcut         粗剪
│   ├── Audio            声音处理
│   ├── Subtitle         字幕校对
│   ├── Storyboard       分镜设计
│   ├── B-roll           图解与辅助画面
│   ├── Enhance          清晰度增强规划（按需）
│   └── Cut-review       成片复核与验收检查
├── Jacob-layout         页面布局与三画幅适配
├── Jacob-head           片头设计
├── Jacob-cover          封面制作
└── Jacob-publish        建项与发布交付
```

[总控使用说明](skills/jacob-video-production/SKILL.md)负责串联各步骤。安装、使用和版本提醒均以同一份 Hub 包为准。第三列保留历史出处，部分链接仅对有权限的维护者可见，使用本包无需克隆旧仓库。

| 包内入口 | 主要产物 | 历史出处 |
| --- | --- | --- |
| [Jacob Cut](skills/jacob-cut/SKILL.md) | 正文时间轴、剪辑表、字幕、分镜、成片与复核记录 | [jacob-cut](https://github.com/b-bzy/jacob-cut) |
| [Jacob Layout](skills/jacob-layout/SKILL.md) | 每个画幅的排版与安全区 | [jacob-layout](https://github.com/b-bzy/jacob-layout) |
| [Jacob Head](skills/jacob-head/SKILL.md) | 与开头原话、画幅和素材匹配的片头 | [jacob-head](https://github.com/b-bzy/jacob-head) |
| [Jacob Cover](skills/jacob-cover/SKILL.md) | 三张独立封面和一张竖屏首帧图 | [jacob-cover](https://github.com/b-bzy/jacob-cover) |
| [Jacob Publish](skills/jacob-publish/SKILL.md) | 作品目录、首帧、交付清单和可选备份 | [jacob-publish](https://github.com/b-bzy/jacob-publish) |

Cut 的七个模块跟随 Cut 发版，可单独查阅 [Roughcut](skills/jacob-cut/modules/jacob-roughcut/SKILL.md) · [Audio](skills/jacob-cut/modules/jacob-audio/SKILL.md) · [Subtitle](skills/jacob-cut/modules/jacob-subtitle/SKILL.md) · [Storyboard](skills/jacob-cut/modules/jacob-storyboard/SKILL.md) · [B-roll](skills/jacob-cut/modules/jacob-broll/SKILL.md) · [Enhance](skills/jacob-cut/modules/jacob-enhance/SKILL.md) · [Cut-review](skills/jacob-cut/modules/jacob-cut-review/SKILL.md)。

## 本机试用入口

- [封面工具](skills/jacob-cover/SKILL.md)支持自备授权风格包、同稿对照、证据裁块和四幅验收。原图、图标与选款历史保留在包外。
- [八款片头](skills/jacob-head/references/opening-tools.md)提供选款、主图、已带字封面和人物窗处理说明。模型与素材按需自备。
- [录屏核验](skills/jacob-cut/references/screen-guard.md)可检查静默操作、变速和局部遮挡。旧工程先核对原有版本。
- [竖屏四格试排](skills/jacob-layout/SKILL.md)可比较固定双区与语义布局。示例不需要真人照片。
- [离线收料](skills/jacob-publish/references/离线收料.md)包含五平台虚构文案和定时检查示例。预检不会打开浏览器、保存草稿或提交内容。

## 开始前准备什么

| 用途 | 你需要准备 |
| --- | --- |
| 运行下方本地示例 | Python 3.11 或更高、Pillow 10 或更高、NumPy、OpenCV、FFmpeg（含 libx264 和 AAC）、ffprobe。示例使用 macOS 系统字体或 Linux 的 DejaVu Sans |
| 用自然语言驱动完整流程 | 支持本地 SKILL.md 的助手、可写的作品目录、自有或获准使用的原片和字体。录屏与人声分轨时请说明哪条是主讲音轨 |
| 更换人物背景或制作品牌封面 | 按所选功能准备分割模型、运行库、可用字体和有权使用的品牌图、人像及背景；没有素材时先做通用试排 |
| 可选的作品备份 | 自己的 GitHub 仓库、Git、SSH 读写权限及 Git LFS。没有仓库也可以完成本地制作 |
| 可选的草稿准备 | 对应平台账号。网页适配需要 Node.js 18+、Ego Lite 和本人登录。X 草稿另需本人 OAuth 授权及可用额度。网页账号不等于 API 授权 |

### 先跑一个离线示例

下载 ZIP 解压，或运行 `git clone https://github.com/b-bzy/jacob-video-hub.git`。以下命令从解压后的项目根目录执行。建议在 macOS 上用 Python 3.11 或 3.12；Linux 需另行检查字体。Windows 原生环境未验收。先安装支持 libx264 和 AAC 的 FFmpeg。

~~~sh
python3 --version
ffmpeg -version
ffprobe -version
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/verify_package.py
python scripts/hub.py doctor
python scripts/hub.py setup --demo
OUT="$(mktemp -d)"
python scripts/demo.py "$OUT/三画幅"
PYTHON=python sh skills/jacob-head/examples/choice/reproduce.sh "$OUT/片头"
python skills/jacob-head/examples/choice/compare.py "$OUT/片头"
printf '%s\n' "$OUT"
~~~

第一个示例用测试图和静音轨生成三个画幅，绘制四幅封面，复核首帧并写本地清单。第二个示例用测试图、英文词和低声级噪声重放同一片头。输出目录必须全新。两项技术试跑都不需要个人原片、平台账号或 API 密钥，也不会上传。这些试跑不代表实际口播已经听审。

### 安装到支持 SKILL.md 的助手

~~~sh
python scripts/install.py
python scripts/install.py --apply
python scripts/hub.py setup
~~~

第一行只预览，第二行将总控、五个主工具和七个内置工具链接到 `~/.agents/skills`。同名入口冲突会停止；已有开发版可以改用 `python scripts/install.py --entry-only --apply` 只安装独立 Hub 总入口。可加 `--dest 目录` 指定助手实际读取的位置。保持仓库路径不变，按宿主要求刷新 Skill 列表或新建会话。

也可直接请助手读本项目的 [SKILL.md](SKILL.md)。执行 `python scripts/hub.py setup --edit` 修改设置，`python scripts/install.py --uninstall` 预览卸载，明确解除本包管理的链接时再加 `--apply`。不会删除个人作品。

## 第一次使用会问你什么

示例可跳过个人配置。正式制作时，助手按需补问尚未提供的信息，当前这条视频的要求优先。

1. **作品在哪里？** 选择已有本地目录，或指定新目录。也可以把自己的私有仓库先克隆到本机，再选择它的目录。
2. **这次做到哪一步？** 选择粗剪、审看版或完整本地交付，指定所需画幅。
3. **这期要保留什么？** 提供主题、受众、必须保留的原话、关键操作和专名。只提供标题时先核实素材。
4. **要用自己的风格吗？** 字体、人物、标志、封面风格和常用字幕词表都可稍后补充。未提供定稿标题时使用工作标题，标明待确认。
5. **允许读取哪些历史素材？** 默认只读本期。可额外指定素材目录，逐项确认可跨项目使用的内容。
6. **需要外部备份或平台草稿吗？** 默认关闭。启用时再说明目标、账号与允许传输的文件范围。备份和创建草稿分别确认。

基础配置保存在本机的 `~/.config/jacob-video-hub/config.json`，权限为 0600。仓库里的 [config.example.json](config.example.json) 只作示意，运行 setup 建立真实路径。本期标题、剪辑决定和版本记录保存在本期工程。不需要在聊天中提供密码、验证码、Cookie、SSH 私钥或访问令牌。

## 从原片到交付

1. **建项与理解原片。** Publish 为本期建立目录。保留原声、转写和关键内容表，对齐背景、问题、原因、做法、结果与演示。需要提前展示效果时，同步移动讲解、点击和画面响应。
2. **粗剪与声音。** Cut 逐段听原片，处理无意义的重复、长停顿和噪声。保住否定、数量、弱读与有效操作。粗剪后复听完整底片。
3. **字幕与分镜。** 校正专名，锁定正文时间轴。按原话选择人像、真实录屏、局部强调和图解。在允许范围内检索旧素材，确认后再复制到本期。
4. **排版与开场。** Layout 分别排三种画幅。Head 根据首句选款，第一秒就要看操作时可以直接进入正片。Enhance 只为低清区域提出处理方案。
5. **封面与实片核验。** Cover 生成四种构图，Publish 编码对应首帧。逐版核对第二帧、字幕、音画、章节和遮挡，实际复听成片。技术检查和本人签收分别记录。
6. **交付。** 生成本地成片、封面、标题、正文、标签与清单。需要备份或草稿时再启用对应模块。最终提交由本人执行。

| 视频画幅 | 典型用途 | 封面与首帧 |
| --- | --- | --- |
| 16:9 | B 站、YouTube | 横屏首帧 16:9，另有 B 站首页 4:3 |
| 9:16 | 抖音、X 竖屏母版 | 首帧单独按 9:16 排版，平台上传副本按需生成 |
| 3:4 | 视频号、小红书本地交付 | 使用 3:4 构图，小红书由本人手动处理 |

## 自己的素材库怎样接入

工具仓只提供代码、通用规则和合成案例。将自己的本地目录配置成作品根。Publish 的本地采集与手动精选仍可按需使用。索引、备份地址和平台登录信息都不进入工具仓。

默认不推送作品。启用 GitHub 备份后，先核对仓库可见性。只备份定稿，或另选明确的初始素材目录。只有明确选择的文件才应进入备份，素材检索范围与上传范围各自独立。

## 发行版范围

本版提供通用 studio 几何封面与合成测试案例，不包含作者人像、历史作品、个人风格包、私人进度动画或账号。需要其他素材时由本人提供。手写字卡可使用自备字体，缺少专用字体时可使用随包 OFL 字体。语义版式使用细线进度条。音视频转写、人工听审、特定平台验证和第三方付费能力需另行准备，示例不会自动完成这些步骤。

## 版本提醒和旧工程

按 SKILL.md 的启动约定，每次开始一项工作时，联网检查 Hub 最新稳定发布。直接调用子 Skill 也使用相同规则。单次联动只提醒一次。版本检查仅请求公开版本信息，不上传项目名、文件路径或素材。可在本机关闭联网检查。

~~~sh
python scripts/hub.py check-update
python scripts/hub.py check-update --offline
~~~

总控检查后，子命令带 `JACOB_HUB_UPDATE_CHECKED=1` 跳过本轮重复查询。设置 `JACOB_HUB_OFFLINE=1` 可离线执行。脚本单独使用时，可以运行 `python scripts/run.py skills/jacob-cut/scripts/workflow.py --help`，它会读取用户配置、设置作品和状态路径并执行版本提示。检查请求会向 GitHub 暴露通常的网络连接信息。

> 发现新版。可查看变更记录、稍后处理，或确认安装。当前工程继续使用原版本。

更新由你决定。下载新版到独立目录，核对发行说明和包摘要，运行示例。保留旧目录与工程锁，确认后先用旧目录的卸载预览和解除命令，再从新版安装链接。失败可从旧目录重新安装。旧工程优先使用工程锁定的版本。网络不可用、接口限流或版本信息异常时继续本地工作。通过 ZIP 安装的用户同样可收到提醒，无需配置 Git 远端。

## 检查已下载的版本

`python scripts/verify_package.py` 按随包 [modules.lock.json](modules.lock.json) 逐项核对文件，识别缺失或变动，不检查新增的个人文件。它检查包内一致性。核对下载来源时请另行比对发布页记录的 SHA-256。维护者更新流程不在客户端执行。

## 许可与隐私反馈

本项目自有代码按 [MIT](LICENSE) 授权，允许商用、修改和再分发。分发源码或实质部分时需保留版权和许可声明。请核对[第三方声明](THIRD_PARTY_NOTICES.md)。字体、商标、人物、贴图、音效和模型按各自授权使用。提交问题时请用合成样例复现，移除本地路径、账号、画面中的私人数据和日志中的凭据。
