# Jacob 视频制作系统

一套面向口播、录屏教程和产品演示的本地剪辑工作流。你提供素材和表达意图，系统把剪口、字幕、画面、声音和封面放在同一条正文时间轴上，分别排出横屏和两种竖屏。想单独校字幕、做封面或接着剪旧工程，也可以直接调用对应模块。

> **开源 · MIT**　[许可全文](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)。可用于个人和商业项目。已有独立许可的组件依各自条款使用。

[下载 v0.3.0 完整包](https://github.com/b-bzy/jacob-video-hub/releases/download/v0.3.0/jacob-video-hub-0.3.0.zip) · [稳定版本与变更记录](https://github.com/b-bzy/jacob-video-hub/releases) · [使用前准备](#开始前准备什么)

## V2 三画幅工作流

同一条口播可以在横屏、竖屏和 3∶4 里使用不同的镜头数。三幅共用原声、剪口和章节时点。默认保留作者开头的原话、原画和顺序。查看[输入格式和逐步命令](hub_v2/README.md)。

- **分镜**　按正文时钟分别安排三幅镜头，逐镜核对原片区间、原声和关键帧。只看导演方案时停在剪前。先审分镜时，未经本版确认不渲染。
- **节奏**　先审阅停顿和剪口。需要调速时，明确给出讲解段的倍速及依据。变动后重新核对词尾、字幕、操作和章节。
- **清晰度**　按原片和本期授权库核对素材。按原始有效像素计算裁区和放大倍数，逐幅核对编码后的实际画面。实录中的数字、单位、指针和回显需逐项核实。

准备带时码的原话、30 fps 视频、48 kHz 单声道主讲音轨及本期授权素材。助手可依据本期风格要求和已有的 Lemo-Opuscar 方案整理分镜。外部图解、录屏和动画要由你提供获准使用的文件。V2 输出三幅正文视频和读回材料。单独的封面、片头、发布准备和旧工程恢复仍可使用下列原有工具。按作品需要另行选择，不自动向平台发送内容。

## 先选你要做的事

| 需要 | 给支持 Skill 的助手的第一句话 |
| --- | --- |
| 体验一个示例 | 用内置测试画面演示文字片头，只输出本地预览。 |
| 剪一条完整视频 | 用 Jacob 视频制作系统处理我指定的录屏。保留我的开头，用三幅独立分镜展示操作过程。输出三种画幅、配套封面和文案，只保存在本机。 |
| 先看粗剪 | 只剪无意义的重复和长停顿，保留原声，给我剪辑表和底片就停。 |
| 继续旧工程 | 先检查这个工程上次用的版本，列出缺失素材和待办，保留已确认的剪口。 |

## 模块一览

```text
Jacob 视频制作系统 · jacob-video-production
├── hub_v2              分段节奏、独立分镜、清晰度与成片读回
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

下载 [发行 ZIP](https://github.com/b-bzy/jacob-video-hub/releases/tag/v0.3.0) 和随附的 `SHA256SUMS`，在包外核对 ZIP 摘要后解压到全新目录。使用独立环境安装依赖。V2 包会验证完整文件和目录集合，虚拟环境、工作工程、缓存、Git 元数据和额外文件都放在包外。

在解压目录运行以下命令。将 `HUB_LOCK_SHA` 设为从发行页单独取得的 `modules.lock.json` 文件 SHA-256。取值前先核对下载来源，不能用待核目录中的文件给自己签字。

~~~sh
python3 --version
ffmpeg -version
ffprobe -version
python3 -m venv ../hub-venv
. ../hub-venv/bin/activate
python -m pip install -r requirements.txt
python -I -B hub_v2/run.py --lock-sha256 "$HUB_LOCK_SHA" verify
python -B scripts/verify_package.py --lock-sha256 "$HUB_LOCK_SHA"
python -B scripts/hub.py doctor
python -B scripts/hub.py setup --demo
OUT="$(mktemp -d)"
python -B scripts/demo.py "$OUT/三画幅"
PYTHON=python sh skills/jacob-head/examples/choice/reproduce.sh "$OUT/片头"
python -B skills/jacob-head/examples/choice/compare.py "$OUT/片头"
printf '%s\n' "$OUT"
~~~

第一个示例用测试图和静音轨生成三个画幅，绘制四幅封面，复核首帧并写本地清单。第二个示例用测试图、英文词和低声级噪声重放同一片头。输出目录必须全新。两项技术试跑都不需要个人原片、平台账号或 API 密钥，也不会上传。这些试跑不代表实际口播已经听审。

### 安装到支持 SKILL.md 的助手

~~~sh
python -B scripts/install.py --lock-sha256 "$HUB_LOCK_SHA"
python -B scripts/install.py --lock-sha256 "$HUB_LOCK_SHA" --apply
python -B scripts/hub.py setup
~~~

第一行只预览，第二行将总控、五个主工具和七个内置工具链接到 `~/.agents/skills`。同名入口冲突会停止；已有开发版可以改用 `python -B scripts/install.py --entry-only --apply` 只安装独立 Hub 总入口。可加 `--dest 目录` 指定助手实际读取的位置。保持仓库路径不变，按宿主要求刷新 Skill 列表或新建会话。

也可直接请助手读本项目的 [SKILL.md](SKILL.md)。执行 `python -B scripts/hub.py setup --edit` 修改设置，`python -B scripts/install.py --uninstall` 预览卸载，明确解除本包管理的链接时再加 `--apply`。不会删除个人作品。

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

先用 [V2 三画幅工作流](hub_v2/README.md) 制作正文，按实际需要调用下列工具完成其它步骤。继续旧工程时沿用原版本的交接流程。

1. **建项与理解原片。** Publish 为本期建立目录。保留原声、转写和关键内容表，对齐背景、问题、原因、做法、结果与演示。开头由作者决定。正文重排须同步移动讲解、点击和画面响应。
2. **粗剪与声音。** Cut 逐段听原片，处理无意义的重复、长停顿和噪声。保住否定、数量、弱读与有效操作。粗剪后复听完整底片。
3. **字幕与分镜。** 校正专名，锁定正文时间轴。按原话选择人像、真实录屏、局部强调和图解。在允许范围内检索旧素材，确认后再复制到本期。
4. **排版与开场。** Layout 分别排三种画幅。Head 根据首句选款，第一秒就要看操作时可以直接进入正片。Enhance 提供低清区域处理建议，V2 检查实际裁区和编码结果。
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
python -B scripts/hub.py check-update
python -B scripts/hub.py check-update --offline
~~~

总控检查后，子命令带 `JACOB_HUB_UPDATE_CHECKED=1` 跳过本轮重复查询。设置 `JACOB_HUB_OFFLINE=1` 可离线执行。脚本单独使用时，可以运行 `python -B scripts/run.py skills/jacob-cut/scripts/workflow.py --help`，它会读取用户配置、设置作品和状态路径并执行版本提示。检查请求会向 GitHub 暴露通常的网络连接信息。

> 发现新版。可查看变更记录、稍后处理，或确认安装。当前工程继续使用原版本。

旧包与新版并排保留。升级工具只切换原包收据持有、身份和指向均未改变的入口。用 `OLD_HUB` 指定原 v0.2.0 安装目录，`HUB_LOCK_SHA` 使用新版本发行页上的摘要。自定义安装目录时，所有命令都要传相同的 `--dest`。

~~~sh
python -B scripts/upgrade.py --from "$OLD_HUB" --lock-sha256 "$HUB_LOCK_SHA"
python -B scripts/upgrade.py --from "$OLD_HUB" --lock-sha256 "$HUB_LOCK_SHA" --apply
~~~

先预览，再执行。要回到旧版，加入 `--rollback`，预览无误后再加 `--apply`。如切换被中断，使用 `--recover --apply` 恢复中断前状态。旧版目录必须与发行清单一致。发现缺件或外部改动时停止，核实本机原版与入口身份。软件升级不会改写作品的版本锁。

旧工程从原版本目录调用 `python -B skills/jacob-cut/scripts/resume.py 工程目录 --json`。版本锁不匹配时，先找回正确的安装包。网络不可用时也可离线核查和制作。

## 检查已下载的版本

先核对 ZIP 文件的 SHA-256，再核对解压包的 [modules.lock.json](modules.lock.json) 与发行页摘要。运行 `python -B scripts/verify_package.py --lock-sha256 "$HUB_LOCK_SHA"`，逐项检查内容、路径、权限及目录集合。V2 每次启动都要提供相同的已核摘要。

## 许可与隐私反馈

本项目自有代码按 [MIT](LICENSE) 授权，允许商用、修改和再分发。分发源码或实质部分时需保留版权和许可声明。请核对[第三方声明](THIRD_PARTY_NOTICES.md)。字体、商标、人物、贴图、音效和模型按各自授权使用。提交问题时请用合成样例复现，移除本地路径、账号、画面中的私人数据和日志中的凭据。
