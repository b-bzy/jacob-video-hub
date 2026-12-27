# 05 合成对照

从仓库根目录给定新路径 OUT。在具备 OpenCV、Pillow、NumPy、FFmpeg、ffprobe 的 Python 3.11+ 环境运行。需要 macOS 默认字体或 Linux 的 DejaVu Sans。样本只用本地测试图、英文单词与定种子的低声级噪声，试听时留意音量。

~~~sh
PYTHON=python3 sh examples/choice/reproduce.sh "$OUT"
python3 examples/choice/compare.py "$OUT"
~~~

对照首帧起的 60 帧、四段文字、5 个拟音事件和原声位置。复跑不依赖 Cut、桌面原片或分割模型。测试另注入 25 毫秒人声偏移、空开幕与错误接回。技术正确不表示真人取景获认可。
