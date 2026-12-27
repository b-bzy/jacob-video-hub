# 九镜三章回归

从根目录给定一个尚不存在的 OUT。只需要 Python 3.11 及标准库，不需要视频、Cut 或网络。

~~~sh
sh examples/regression/reproduce.sh "$OUT"
python3 examples/regression/compare.py "$OUT"
~~~

同一份输入按三画幅、预览和母版各跑两次。对照 expected/result.json 中的入点、构图、隐去导航的镜头和背景。每个目录保留输入、版式、结果和执行记录。原话为合成测试。负例将第二镜从第 90 帧改到第 91 帧，必须报告缺口。另见 接口测试。
