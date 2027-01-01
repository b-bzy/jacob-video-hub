---
name: jacob-video-hub
description: Jacob 视频制作系统。调用本包的本地剪辑、分镜、声音、三画幅适配、片头、封面、复核和发布材料工作流。支持单项试验与旧工程续剪。
---

# Jacob 视频制作系统

从本文件的真实路径确定 Hub 根目录。开始本次工作时，在该目录执行 `python3 -B scripts/hub.py check-update --quiet`。只转达新版提醒，不自动合并、下载或替换。后续子步骤标记 `JACOB_HUB_UPDATE_CHECKED=1`，同一轮只检查一次。无网和只要求离线的任务继续本地执行。

1. 用户只问使用方法时读 [README](README.md)。试跑时使用合成素材，不初始化真实工作区。
2. 正式使用时先执行 `python3 -B scripts/hub.py doctor`。如果用户尚未设置，询问本期作品位置、范围、目标画幅和语言；已有回答直接沿用。按需询问品牌素材与风格，允许跳过。用户选择保存后运行 `python3 -B scripts/hub.py setup` 或按 README 将已确认的选项传入非交互配置。不要索要密码或密钥。
3. 从本地配置读取 content_root、state_root 和 preferences。传入本期明确路径；调用命令可使用 `python3 -B scripts/run.py` 将上述目录传给脚本。内容库与工具目录分开。
4. 新作进入 [制作总控](skills/jacob-video-production/SKILL.md) 的 V2 路径。使用 [公开命令与交接格式](hub_v2/README.md)，按用户要求在导演方案、分镜先审或本地交付停下。核对原片与许可，默认保留开头，逐幅核对镜表、节奏和实际可读性。旧作先读原锁并使用对应版本。发布、登录或备份需有独立委托。
